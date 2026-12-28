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

from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    PREVIEW_MAX_BYTES,
    VALUE_MAX_BYTES,
    LazyStructureError,
    ProbeDeadline,
    ScanTimeout,
    u16le as _read_le16,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "未指定": "Not specified",
    "不处置": "Do not dispose",
    "恢复背景色": "Restore background color",
    "恢复前一帧": "Restore previous frame",
    "{} 种颜色": "colors: {}",
    "（调色板被截断）": " (palette truncated)",
    "子块过多，长度未计算（已截断）": (
        "Too many sub-blocks; length not computed (truncated)"
    ),
    "图像描述符被截断": "Image descriptor is truncated",
    "（局部调色板被截断）": " (local color table truncated)",
    "缺少 LZW 最小码长（已截断）": (
        "LZW minimum code size is missing (truncated)"
    ),
    "（图像数据未扫描）": " (image data not scanned)",
    "LZW 最小码长 {} · {} 个子块，共 {} B": (
        "LZW minimum code size {} · sub-blocks: {}, {} B total"
    ),
    " · 隔行": " · Interlaced",
    " · 局部调色板": " · Local color table",
    "扩展块头被截断": "Extension header is truncated",
    "注释: {}": "Comment: {}",
    "注释（空）": "Comment (empty)",
    " · 循环 无限": " · Loops: infinite",
    " · 循环 {} 次": " · Loops: {}",
    "{} × {} 文本网格": "{} × {} text grid",
    " · {} 个子块，共 {} B": " · sub-blocks: {}, {} B total",
    "空扩展块": "Empty extension block",
    "图形控制扩展被截断": "Graphic control extension is truncated",
    "图形控制扩展": "Graphic control extension",
    "未知": "unknown",
    "延迟 {:.2f} 秒": "Delay {:.2f} s",
    " · 处置方式 ": " · Disposal method ",
    " · 透明色索引 {}": " · Transparent color index {}",
    " · GIF 文件头": " · GIF header",
    "逻辑屏幕描述符被截断": "Logical screen descriptor is truncated",
    "{} × {} · 背景色索引 {}": "{} × {} · Background color index {}",
    " · 全局调色板 {} 色": " · Global color table: {} colors",
    " · 无全局调色板": " · No global color table",
    "0x3B · GIF 结束符": "0x3B · GIF trailer",
    "0x{:02X} · 未知块标识（已截断）": "0x{:02X} · Unknown block marker (truncated)",
    "子块 {}": "Sub-block {}",
    # 位域拆字段
    "宽度": "Width",
    "高度": "Height",
    "左边": "Left",
    "顶部": "Top",
    "像素纵横比": "Pixel aspect ratio",
    "背景色索引": "Background color index",
    "全局调色板": "Global color table",
    "色彩分辨率": "Color resolution",
    "排列顺序": "Sort order",
    "调色板大小": "Color table size",
    "{} 色": "{} colors",
    "有（{} 色）": "Yes ({} colors)",
    "无": "No",
    "有": "Yes",
    "按重要度降序": "Decreasing importance",
    "不排序": "Not sorted",
    "比例 {:.3f}": "Aspect ratio {:.3f}",
    "{} 位/通道": "{} bits/channel",
    "局部调色板": "Local color table",
    "隔行": "Interlaced",
    "处置方式": "Disposal method",
    "用户输入": "User input",
    "透明色标志": "Transparency flag",
    "延迟": "Delay",
    "{} 秒": "{} s",
    "透明色索引": "Transparent color index",
    "不是有效的 GIF 文件（文件头不是 GIF87a/89a）": (
        "Not a valid GIF file (header is not GIF87a/89a)"
    ),
    "文件为空，无法解析 GIF 结构": "File is empty; GIF structure cannot be parsed",
})

GIF_REFERENCES = (
    StructureReference(
        label="GIF89a 规范",
        label_en="GIF89a specification",
        url="https://www.w3.org/Graphics/GIF/spec-gif89a.txt",
    ),
)

SIGNATURES = (b"GIF87a", b"GIF89a")

# 扩展块标签
_EXTENSION_LABELS: dict[int, str] = {
    0xF9: "Graphic Control Extension",
    0x01: "Plain Text Extension",
    0xFE: "Comment Extension",
    0xFF: "Application Extension",
}

# 图像描述符里的处置方式
_DISPOSALS: dict[int, object] = {
    0: _M("未指定"),
    1: _M("不处置"),
    2: _M("恢复背景色"),
    3: _M("恢复前一帧"),
}


class GifStructureError(LazyStructureError):
    """GIF 结构无法解析（不是 GIF、格式错误或路径不存在）。"""


# ---------------------------------------------------------------------------
# 位域字段：逻辑屏幕 / 图像描述符 / 图形控制扩展
# ---------------------------------------------------------------------------


def _lsd_fields(data) -> list[dict]:
    """逻辑屏幕描述符：画布尺寸、调色板规模、色深、排序、背景与纵横比。"""
    width = _read_le16(data, 6)
    height = _read_le16(data, 8)
    packed = data[10]
    has_gct = bool(packed & 0x80)
    entries = 2 << (packed & 0x07) if has_gct else 0
    resolution = ((packed >> 4) & 0x07) + 1
    aspect = data[12]
    aspect_text = (
        _M("未指定") if aspect == 0 else _M("比例 {:.3f}", (aspect + 15) / 64)
    )
    return [
        lazy_common.field_descriptor(data, _M("宽度"), 6, 2, f"{width} px"),
        lazy_common.field_descriptor(data, _M("高度"), 8, 2, f"{height} px"),
        lazy_common.field_descriptor(
            data,
            _M("全局调色板"),
            10,
            1,
            _M("有（{} 色）", entries) if has_gct else _M("无"),
        ),
        lazy_common.field_descriptor(
            data, _M("色彩分辨率"), 10, 1, _M("{} 位/通道", resolution)
        ),
        lazy_common.field_descriptor(
            data,
            _M("排列顺序"),
            10,
            1,
            _M("按重要度降序") if packed & 0x08 else _M("不排序"),
        ),
        lazy_common.field_descriptor(
            data, _M("调色板大小"), 10, 1, _M("{} 色", entries)
        ),
        lazy_common.field_descriptor(
            data, _M("背景色索引"), 11, 1, f"{data[11]}"
        ),
        lazy_common.field_descriptor(
            data, _M("像素纵横比"), 12, 1, aspect_text
        ),
    ]


def _image_fields(
    data, pos: int, packed: int, left: int, top: int, width: int, height: int
) -> list[dict]:
    """图像描述符：帧位置与尺寸、局部调色板、隔行与调色板大小。"""
    has_lct = bool(packed & 0x80)
    entries = 2 << (packed & 0x07)
    return [
        lazy_common.field_descriptor(data, _M("左边"), pos + 1, 2, f"{left}"),
        lazy_common.field_descriptor(data, _M("顶部"), pos + 3, 2, f"{top}"),
        lazy_common.field_descriptor(data, _M("宽度"), pos + 5, 2, f"{width} px"),
        lazy_common.field_descriptor(data, _M("高度"), pos + 7, 2, f"{height} px"),
        lazy_common.field_descriptor(
            data,
            _M("局部调色板"),
            pos + 9,
            1,
            _M("有（{} 色）", entries) if has_lct else _M("无"),
        ),
        lazy_common.field_descriptor(
            data,
            _M("隔行"),
            pos + 9,
            1,
            _M("有") if packed & 0x40 else _M("无"),
        ),
        lazy_common.field_descriptor(
            data, _M("调色板大小"), pos + 9, 1, _M("{} 色", entries)
        ),
    ]


def _gce_fields(
    data, body_start: int, packed: int, delay: int, transparent: int
) -> list[dict]:
    """图形控制扩展：处置方式、用户输入、透明标志、延迟与透明色索引。"""
    disposal = _DISPOSALS.get((packed >> 2) & 0x07, _M("未知"))
    return [
        lazy_common.field_descriptor(
            data, _M("处置方式"), body_start + 1, 1, disposal
        ),
        lazy_common.field_descriptor(
            data, _M("用户输入"), body_start + 1, 1, _M("有") if packed & 0x02 else _M("无")
        ),
        lazy_common.field_descriptor(
            data,
            _M("透明色标志"),
            body_start + 1,
            1,
            _M("有") if packed & 0x01 else _M("无"),
        ),
        lazy_common.field_descriptor(
            data, _M("延迟"), body_start + 2, 2, _M("{} 秒", f"{delay / 100:.2f}")
        ),
        lazy_common.field_descriptor(
            data, _M("透明色索引"), body_start + 4, 1, f"{transparent}"
        ),
    ]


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
        "description": _M("{} 种颜色", entries)
        + (_M("（调色板被截断）") if truncated else ""),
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
        "description": _M("子块过多，长度未计算（已截断）"),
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
            "description": _M("图像描述符被截断"),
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
    children: list[dict] = list(
        _image_fields(data, pos, packed, left, top, width, height)
    )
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
                "description": f"{left},{top} · {width} × {height}"
                + _M("（局部调色板被截断）"),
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
            "description": _M("缺少 LZW 最小码长（已截断）"),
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
            "description": f"{left},{top} · {width} × {height}"
            + _M("（图像数据未扫描）"),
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
        "description": _M(
            "LZW 最小码长 {} · {} 个子块，共 {} B", lzw_min, len(blocks), total
        ),
        "container": bool(blocks),
        "has_children": bool(blocks),
        "truncated": cut,
        "child": ("subblocks", tuple(blocks)) if blocks else None,
    })

    desc = f"{left},{top} · {width} × {height}"
    if interlace:
        desc += _M(" · 隔行")
    if has_lct:
        desc += _M(" · 局部调色板")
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
            "description": _M("扩展块头被截断"),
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
            "description": _M("注释: {}", shown) if shown else _M("注释（空）"),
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
                desc += (
                    _M(" · 循环 无限") if loops == 0 else _M(" · 循环 {} 次", loops)
                )
                break
    elif label == 0x01 and blocks:
        _, start, end = blocks[0]
        if end - start >= 12:
            desc = _M(
                "{} × {} 文本网格",
                _read_le16(data, start + 4),
                _read_le16(data, start + 6),
            )

    if blocks:
        desc += _M(" · {} 个子块，共 {} B", len(blocks), total)
    else:
        desc = desc or _M("空扩展块")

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
            "description": _M("图形控制扩展被截断"),
            "truncated": True,
            "value": ("hex", pos, size),
        }, size, True

    block_size = data[body_start]
    body_end = min(body_start + 1 + block_size, size)
    truncated = body_start + 1 + block_size > size
    desc = _M("图形控制扩展")
    if block_size >= 4 and not truncated:
        packed = data[body_start + 1]
        delay = _read_le16(data, body_start + 2)
        transparent = data[body_start + 4]
        disposal = _DISPOSALS.get((packed >> 2) & 0x07, _M("未知"))
        desc = (
            _M("延迟 {:.2f} 秒", delay / 100)
            + _M(" · 处置方式 ")
            + disposal
        )
        if packed & 0x01:
            desc += _M(" · 透明色索引 {}", transparent)
    next_pos = min(body_end + 1, size) if not truncated else size
    node = {
        "type": "extension",
        "label": name,
        "start": pos,
        "end": min(body_end + 1, size),
        "description": desc,
        "truncated": truncated,
        "value": ("hex", pos, body_end),
    }
    if block_size >= 4 and not truncated:
        node["container"] = True
        node["has_children"] = True
        node["child"] = (
            "fields",
            _gce_fields(data, body_start, packed, delay, transparent),
        )
    return node, next_pos, truncated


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
        "description": version + _M(" · GIF 文件头"),
        "value": ("hex", 0, 6),
    }

    if size < 13:
        yield {
            "type": "screen",
            "label": "Logical Screen Descriptor",
            "start": 6,
            "end": size,
            "description": _M("逻辑屏幕描述符被截断"),
            "truncated": True,
            "value": ("hex", 6, size),
        }
        return

    width = _read_le16(data, 6)
    height = _read_le16(data, 8)
    packed = data[10]
    has_gct = bool(packed & 0x80)
    gct_entries = 2 << (packed & 0x07) if has_gct else 0
    desc = _M("{} × {} · 背景色索引 {}", width, height, data[11])
    desc += (
        _M(" · 全局调色板 {} 色", gct_entries) if has_gct else _M(" · 无全局调色板")
    )
    yield {
        "type": "screen",
        "label": "Logical Screen Descriptor",
        "start": 6,
        "end": 13,
        "description": desc,
        "container": True,
        "has_children": True,
        "child": ("fields", _lsd_fields(data)),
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
                "description": _M("0x3B · GIF 结束符"),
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
            "description": _M("0x{:02X} · 未知块标识（已截断）", marker),
            "truncated": True,
            "value": ("hex", pos, size),
        }
        return


def _subblock_descriptors(blocks: tuple):
    for index, (start, _data_start, data_end) in enumerate(blocks):
        # 节点区间含 1 字节长度前缀，描述按节点实际字节数给，与大小列一致
        label = _M("子块 {}", index)
        node = lazy_common.data_descriptor(
            str(label), start, data_end, node_type="subblock"
        )
        node["label"] = label
        yield node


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
    if kind == "fields":
        return iter(child[1])
    if kind == "palette":
        return lazy_common.palette_descriptors(data, child[1], child[2])
    if kind == "subblocks":
        return _subblock_descriptors(child[1])
    return iter(())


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


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < 6 or bytes(data[0:6]) not in SIGNATURES:
        raise GifStructureError(_M("不是有效的 GIF 文件（文件头不是 GIF87a/89a）"))
    return {"data": data, "size": size, "deadline": deadline}


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）GIF 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=GifStructureError,
        format="gif",
        references=GIF_REFERENCES,
        empty_message=_M("文件为空，无法解析 GIF 结构"),
        ctx_factory=_context,
        children=_children,
        resolve=_resolve_value,
    )
