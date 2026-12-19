"""GIF 结构适配器：按路径展开块，每次只返回一层子项。

和 ``jpeg`` / ``png`` 同一套契约：mmap 只读映射 + 逐块扫描，一次只返回目标
节点的一层直接子项；展开时再按路径取下一层，字节按需取值（hexdump 或文本）。

层级：

- 根 → Header + Logical Screen Descriptor + Global Color Table + 逐块列出的
  Image Descriptor / Extension + Trailer；
- Image Descriptor → Local Color Table（若有）+ Image Data；
- Image Data → LZW 最小码长与子块（聚合长度，子块逐个列出）；
- 应用扩展解析 NETSCAPE2.0 的循环次数，注释扩展给出文本内容。

容错约定（不出现 Python 越界异常）：

- 头/LSD 被截断、子块越过文件末尾、缺少结束符时照常产出节点并标 truncated；
- 签名不是 GIF87a / GIF89a 时抛 ``GifStructureError``，由路由转成可读的 400；
- 子块扫描受单子项预算约束，超出则长度未知并停止后续解析。
"""

from __future__ import annotations

import time
from pathlib import Path

from app.services import bytes_view
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    PREVIEW_MAX_BYTES,
    TOTAL_PROBE_SECONDS,
    VALUE_MAX_BYTES,
    LazyStructureError,
    ProbeDeadline,
    ScanTimeout,
)
from app.structure.model import (
    NodeKind,
    StructureReference,
    StructureResult,
)

GIF_REFERENCES = (
    StructureReference(
        label="GIF89a 规范",
        url="https://www.w3.org/Graphics/GIF/spec-gif89a.txt",
    ),
)

SIGNATURES = (b"GIF87a", b"GIF89a")

_ROOT_TYPE = "gif"
_ROOT_LABEL = "GIF"

# 扩展块标签
_EXTENSION_LABELS: dict[int, str] = {
    0xF9: "Graphic Control Extension",
    0x01: "Plain Text Extension",
    0xFE: "Comment Extension",
    0xFF: "Application Extension",
}

# 图像描述符里的处置方式
_DISPOSALS = {
    0: "未指定",
    1: "不处置",
    2: "恢复背景色",
    3: "恢复前一帧",
}


class GifStructureError(LazyStructureError):
    """GIF 结构无法解析（不是 GIF、格式错误或路径不存在）。"""


def _read_le16(data, offset: int) -> int:
    return data[offset] | (data[offset + 1] << 8)


def _data_descriptor(data, label: str, start: int, end: int, node_type: str = "data"):
    """字节节点描述符：统一 hexdump 预览 + 按需取值区间（预览上限 1K）。"""
    length = max(0, end - start)
    text, truncated = lazy_common.hex_descriptor(length)
    return {
        "type": node_type,
        "label": label,
        "start": start,
        "end": end,
        "description": text,
        "preview": bytes_view.format_range(
            data, start, length, lazy_common.HEX_PREVIEW_BYTES
        ),
        "truncated": truncated,
        "value": ("hex", start, end),
    }


def _palette_descriptor(
    data, label: str, start: int, declared_entries: int
) -> tuple[dict, int, bool]:
    """调色板节点：返回 (描述符, 下一个位置, 是否被截断)。"""
    size = len(data)
    available = max(0, size - start)
    entries = min(declared_entries, available // 3)
    truncated = entries < declared_entries
    end = start + entries * 3
    return {
        "type": "palette",
        "label": label,
        "start": start,
        "end": end,
        "description": (
            f"{entries} 种颜色" + ("（调色板被截断）" if truncated else "")
        ),
        "container": entries > 0,
        "has_children": entries > 0,
        "truncated": truncated,
        "child": ("palette", start, entries) if entries else None,
    }, end, truncated


def _scan_subblocks(
    data, pos: int, deadline: ProbeDeadline
) -> tuple[int, list[tuple[int, int, int]], bool, int]:
    """扫描数据子块链：返回 (结束位置, 子块区间列表, 是否截断, 数据总字节)。

    每个子块区间为 (长度字节位置, 数据起点, 数据终点)；遇到 0 长度块即结束。
    探测预算耗尽时抛 ``ScanTimeout``，由调用方按「长度未知」处理。
    """
    size = len(data)
    blocks: list[tuple[int, int, int]] = []
    total = 0
    while pos < size:
        length = data[pos]
        if length == 0:
            return pos + 1, blocks, False, total
        data_start = pos + 1
        data_end = min(data_start + length, size)
        blocks.append((pos, data_start, data_end))
        total += data_end - data_start
        if data_end < data_start + length:
            return size, blocks, True, total
        pos = data_end
        if len(blocks) & 0xFFF == 0 and deadline.due():
            raise ScanTimeout
    # 到文件末尾仍没有 0 长度结束块
    return size, blocks, True, total


def _subblock_timeout(ctx: dict, node_type: str, label: str, start: int) -> dict:
    """子块过多、探测预算耗尽时的占位节点：长度未知，后续不再解析。"""
    return {
        "type": node_type,
        "label": label,
        "start": start,
        "end": ctx["size"],
        "description": "子块过多，长度未计算（已截断）",
        "truncated": True,
    }


# ---------------------------------------------------------------------------
# 图像块
# ---------------------------------------------------------------------------


def _image_descriptor(ctx: dict, pos: int, index: int) -> tuple[dict, int, bool]:
    """解析图像描述符 + 局部调色板 + 图像数据：返回 (描述符, 下一位置, 是否终止)。"""
    data, size = ctx["data"], ctx["size"]
    if pos + 10 > size:
        return {
            "type": "image",
            "label": f"Image {index}",
            "start": pos,
            "end": size,
            "description": "图像描述符被截断",
            "truncated": True,
            "value": ("hex", pos, size),
        }, size, True

    left = _read_le16(data, pos + 1)
    top = _read_le16(data, pos + 3)
    width = _read_le16(data, pos + 5)
    height = _read_le16(data, pos + 7)
    packed = data[pos + 9]
    has_lct = bool(packed & 0x80)
    interlace = bool(packed & 0x40)
    cursor = pos + 10
    children: list[dict] = []
    truncated = False

    if has_lct:
        declared = 2 << (packed & 0x07)
        palette, cursor, cut = _palette_descriptor(
            data, "Local Color Table", cursor, declared
        )
        children.append(palette)
        truncated = truncated or cut
        if cut:
            return {
                "type": "image",
                "label": f"Image {index}",
                "start": pos,
                "end": size,
                "description": f"{left},{top} · {width} × {height}（局部调色板被截断）",
                "container": True,
                "has_children": True,
                "truncated": True,
                "child": ("children", children),
            }, size, True

    if cursor >= size:
        children.append({
            "type": "image-data",
            "label": "Image Data",
            "start": cursor,
            "end": size,
            "description": "缺少 LZW 最小码长（已截断）",
            "truncated": True,
        })
        return {
            "type": "image",
            "label": f"Image {index}",
            "start": pos,
            "end": size,
            "description": f"{left},{top} · {width} × {height}",
            "container": True,
            "has_children": True,
            "truncated": True,
            "child": ("children", children),
        }, size, True

    lzw_min = data[cursor]
    cursor += 1
    try:
        end_pos, blocks, cut, total = _scan_subblocks(data, cursor, ctx["deadline"])
    except ScanTimeout:
        children.append(
            _subblock_timeout(ctx, "image-data", "Image Data", cursor)
        )
        return {
            "type": "image",
            "label": f"Image {index}",
            "start": pos,
            "end": size,
            "description": f"{left},{top} · {width} × {height}（图像数据未扫描）",
            "container": True,
            "has_children": True,
            "truncated": True,
            "child": ("children", children),
        }, size, True

    truncated = truncated or cut
    children.append({
        "type": "image-data",
        "label": "Image Data",
        "start": cursor,
        "end": end_pos,
        "description": (
            f"LZW 最小码长 {lzw_min} · {len(blocks)} 个子块，共 {total} B"
        ),
        "container": bool(blocks),
        "has_children": bool(blocks),
        "truncated": cut,
        "child": ("subblocks", tuple(blocks)) if blocks else None,
    })

    desc = f"{left},{top} · {width} × {height}"
    if interlace:
        desc += " · 隔行"
    if has_lct:
        desc += " · 局部调色板"
    return {
        "type": "image",
        "label": f"Image {index}",
        "start": pos,
        "end": end_pos,
        "description": desc,
        "container": True,
        "has_children": True,
        "truncated": truncated,
        "child": ("children", children),
    }, end_pos, truncated


# ---------------------------------------------------------------------------
# 扩展块
# ---------------------------------------------------------------------------


def _extension_descriptor(ctx: dict, pos: int) -> tuple[dict, int, bool]:
    """解析 0x21 扩展块：返回 (描述符, 下一位置, 是否终止)。"""
    data, size = ctx["data"], ctx["size"]
    if pos + 2 > size:
        return {
            "type": "extension",
            "label": "Extension",
            "start": pos,
            "end": size,
            "description": "扩展块头被截断",
            "truncated": True,
            "value": ("hex", pos, size),
        }, size, True

    label = data[pos + 1]
    name = _EXTENSION_LABELS.get(label, f"Extension 0x{label:02X}")
    body_start = pos + 2

    if label == 0xF9:
        return _graphic_control(ctx, pos, name, body_start)

    try:
        end_pos, blocks, cut, total = _scan_subblocks(
            data, body_start, ctx["deadline"]
        )
    except ScanTimeout:
        return _subblock_timeout(ctx, "extension", name, pos), size, True

    if label == 0xFE:
        text = ""
        if blocks:
            raw = b"".join(
                bytes(data[start:end]) for _, start, end in blocks
            )[:PREVIEW_MAX_BYTES]
            text = raw.decode("latin-1", "replace")
        shown, preview_cut = lazy_common.preview(text)
        return {
            "type": "comment",
            "label": name,
            "start": pos,
            "end": end_pos,
            "description": f'注释: {shown}' if shown else "注释（空）",
            "truncated": cut or preview_cut,
            "value": ("gif_text", tuple(blocks)),
        }, end_pos, cut

    desc = ""
    if label == 0xFF and blocks:
        _, start, end = blocks[0]
        raw = bytes(data[start:end])
        identifier = raw[:8].decode("latin-1").strip("\x00 ")
        auth = raw[8:11].decode("latin-1").strip("\x00 ")
        desc = identifier
        if auth:
            desc += f" / {auth}"
        for block_start, block_data_start, block_data_end in blocks[1:]:
            if block_data_end - block_data_start >= 3 and data[block_data_start] == 1:
                loops = _read_le16(data, block_data_start + 1)
                desc += " · 循环 无限" if loops == 0 else f" · 循环 {loops} 次"
                break
    elif label == 0x01 and blocks:
        _, start, end = blocks[0]
        if end - start >= 12:
            desc = (
                f"{_read_le16(data, start + 4)} × {_read_le16(data, start + 6)} "
                "文本网格"
            )

    if blocks:
        desc += f" · {len(blocks)} 个子块，共 {total} B"
    else:
        desc = desc or "空扩展块"

    return {
        "type": "application" if label == 0xFF else "extension",
        "label": name,
        "start": pos,
        "end": end_pos,
        "description": desc,
        "container": bool(blocks),
        "has_children": bool(blocks),
        "truncated": cut,
        "child": ("subblocks", tuple(blocks)) if blocks else None,
    }, end_pos, cut


def _graphic_control(
    ctx: dict, pos: int, name: str, body_start: int
) -> tuple[dict, int, bool]:
    """图形控制扩展：延迟、处置方式、透明色。"""
    data, size = ctx["data"], ctx["size"]
    if body_start >= size:
        return {
            "type": "extension",
            "label": name,
            "start": pos,
            "end": size,
            "description": "图形控制扩展被截断",
            "truncated": True,
            "value": ("hex", pos, size),
        }, size, True

    block_size = data[body_start]
    body_end = min(body_start + 1 + block_size, size)
    truncated = body_start + 1 + block_size > size
    desc = "图形控制扩展"
    if block_size >= 4 and not truncated:
        packed = data[body_start + 1]
        delay = _read_le16(data, body_start + 2)
        transparent = data[body_start + 4]
        disposal = _DISPOSALS.get((packed >> 2) & 0x07, "未知")
        desc = f"延迟 {delay / 100:.2f} 秒 · 处置方式 {disposal}"
        if packed & 0x01:
            desc += f" · 透明色索引 {transparent}"
    next_pos = min(body_end + 1, size) if not truncated else size
    return {
        "type": "extension",
        "label": name,
        "start": pos,
        "end": min(body_end + 1, size),
        "description": desc,
        "truncated": truncated,
        "value": ("hex", pos, body_end),
    }, next_pos, truncated


# ---------------------------------------------------------------------------
# 块枚举
# ---------------------------------------------------------------------------


def _iter_blocks(ctx: dict):
    """惰性枚举 GIF 块：每产出一块时才计算该块结束位置。"""
    data, size = ctx["data"], ctx["size"]
    version = bytes(data[0:6]).decode("ascii", "replace")
    yield {
        "type": "header",
        "label": "Header",
        "start": 0,
        "end": 6,
        "description": f"{version} · GIF 文件头",
        "value": ("hex", 0, 6),
    }

    if size < 13:
        yield {
            "type": "screen",
            "label": "Logical Screen Descriptor",
            "start": 6,
            "end": size,
            "description": "逻辑屏幕描述符被截断",
            "truncated": True,
            "value": ("hex", 6, size),
        }
        return

    width = _read_le16(data, 6)
    height = _read_le16(data, 8)
    packed = data[10]
    has_gct = bool(packed & 0x80)
    gct_entries = 2 << (packed & 0x07) if has_gct else 0
    desc = f"{width} × {height} · 背景色索引 {data[11]}"
    desc += f" · 全局调色板 {gct_entries} 色" if has_gct else " · 无全局调色板"
    yield {
        "type": "screen",
        "label": "Logical Screen Descriptor",
        "start": 6,
        "end": 13,
        "description": desc,
        "value": ("hex", 6, 13),
    }

    pos = 13
    if has_gct:
        palette, pos, cut = _palette_descriptor(
            data, "Global Color Table", pos, gct_entries
        )
        yield palette
        if cut:
            return

    index = 0
    while pos < size:
        marker = data[pos]
        if marker == 0x3B:
            yield {
                "type": "trailer",
                "label": "Trailer",
                "start": pos,
                "end": pos + 1,
                "description": "0x3B · GIF 结束符",
                "value": ("hex", pos, pos + 1),
            }
            return
        if marker == 0x2C:
            index += 1
            desc, pos, stop = _image_descriptor(ctx, pos, index)
            yield desc
            if stop:
                return
            continue
        if marker == 0x21:
            desc, pos, stop = _extension_descriptor(ctx, pos)
            yield desc
            if stop:
                return
            continue

        yield {
            "type": "chunk",
            "label": "Unknown",
            "start": pos,
            "end": size,
            "description": f"0x{marker:02X} · 未知块标识（已截断）",
            "truncated": True,
            "value": ("hex", pos, size),
        }
        return


def _palette_descriptors(data, start: int, entries: int):
    for index in range(entries):
        pos = start + index * 3
        yield {
            "type": "color",
            "label": f"颜色 {index}",
            "start": pos,
            "end": pos + 3,
            "description": (
                f"#{data[pos]:02X}{data[pos + 1]:02X}{data[pos + 2]:02X}"
            ),
            "value": ("hex", pos, pos + 3),
        }


def _subblock_descriptors(data, blocks: tuple):
    for index, (start, data_start, data_end) in enumerate(blocks):
        # 节点区间含 1 字节长度前缀，描述按节点实际字节数给，与大小列一致
        yield _data_descriptor(data, f"子块 {index}", start, data_end, "subblock")


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _iter_blocks(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    data = ctx["data"]
    if kind == "children":
        return iter(child[1])
    if kind == "palette":
        return _palette_descriptors(data, child[1], child[2])
    if kind == "subblocks":
        return _subblock_descriptors(data, child[1])
    return iter(())


def _locate(ctx: dict, indices: list[int]) -> dict:
    """按子项序号逐层定位目标节点。"""
    node: dict | None = None
    for index in indices:
        if node is not None and not node.get("has_children"):
            raise GifStructureError("节点路径不存在")
        found: dict | None = None
        for position, child in enumerate(_children(ctx, node)):
            if position == index:
                found = child
                break
        if found is None:
            raise GifStructureError("节点路径不存在")
        node = found
    return node


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """取目标节点的完整值：注释文本按子块拼接解码，字节区间按 hexdump。"""
    if spec[0] == "gif_text":
        blocks = spec[1]
        raw = b"".join(bytes(data[start:end]) for _, start, end in blocks)
        raw = raw[:VALUE_MAX_BYTES]
        return lazy_common.value_text(raw.decode("latin-1", "replace"))
    return lazy_common.resolve_value(data, spec)


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）GIF 结构：每次只返回目标节点的一层子项。"""
    total_size = path.stat().st_size
    if total_size == 0:
        raise GifStructureError("文件为空，无法解析 GIF 结构")

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    indices = lazy_common.parse_indices(pointer)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    deadline = ProbeDeadline()
    value: str | None = None
    value_truncated = False

    with bytes_view.mapped(path) as data:
        if total_size < 6 or bytes(data[0:6]) not in SIGNATURES:
            raise GifStructureError("不是有效的 GIF 文件（文件头不是 GIF87a/89a）")

        ctx = {"data": data, "size": total_size, "deadline": deadline}
        target = _locate(ctx, indices) if indices else None

        if want_value:
            spec = (target or {}).get("value")
            if spec is None:
                raise GifStructureError("该节点没有可展开的值")
            value, value_truncated = _resolve_value(data, spec)

        descriptors: list[dict] = []
        has_more = False
        next_offset = offset
        if not want_value:
            descriptors, has_more, next_offset = lazy_common.page_descriptors(
                lazy_common.paced(_children(ctx, target), deadline, total_deadline),
                offset,
                limit,
            )
        child_nodes = [
            lazy_common.node_from(
                desc, lazy_common.child_pointer(pointer, offset + i)
            )
            for i, desc in enumerate(descriptors)
        ]

    if target is None:
        root_desc = {
            "type": _ROOT_TYPE,
            "label": _ROOT_LABEL,
            "start": 0,
            "end": total_size,
            "description": "按需展开",
            "container": True,
            "has_children": True,
        }
    else:
        root_desc = target

    root = lazy_common.node_from(root_desc, pointer)
    root.children = child_nodes

    return StructureResult(
        format="gif",
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(GIF_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=next_offset,
        value=value,
        value_truncated=value_truncated,
    )
