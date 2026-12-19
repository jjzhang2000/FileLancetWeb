"""PNG 结构适配器：按路径展开块，每次只返回一层子项。

和 ``jpeg`` / ``tiff`` 同一套契约：mmap 只读映射 + 块头扫描，一次只返回目标
节点的一层直接子项；子项只带名称、类型、值预览与字节区间，展开时再按路径取
下一层，块内字节按需取值（hexdump 或文本内容）。

层级：

- 根 → Signature + 块（IHDR / PLTE / IDAT / tEXt / … / IEND）；
- IHDR → 宽高、位深、颜色类型、压缩/滤波/隔行等字段；
- PLTE → 调色板颜色项；
- IDAT → 连续 IDAT 块聚合成一个节点（给出块数与总字节数），展开后逐个列出；
- 其余块 → Data / CRC 两个字节节点。

容错约定（不出现 Python 越界异常）：

- 剩余字节不足一个块头、块长超出文件末尾、CRC 缺失时照常产出节点并标 truncated；
- 内容不是 PNG（签名不符）时抛 ``PngStructureError``，由路由转成可读的 400；
- CRC 只做可选校验（大块跳过），校验失败仅写入描述，不拒绝解析。
"""

from __future__ import annotations

import time
import zlib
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
)
from app.structure.model import (
    NodeKind,
    StructureReference,
    StructureResult,
)

PNG_REFERENCES = (
    StructureReference(label="PNG 规范 (W3C)", url="https://www.w3.org/TR/png-3/"),
    StructureReference(
        label="ISO/IEC 15948", url="https://www.iso.org/standard/29581.html"
    ),
)

SIGNATURE = b"\x89PNG\r\n\x1a\n"
SIGNATURE_LEN = len(SIGNATURE)

_ROOT_TYPE = "png"
_ROOT_LABEL = "PNG"

# IHDR 颜色类型
_COLOR_TYPES: dict[int, str] = {
    0: "灰度",
    2: "真彩色",
    3: "索引色",
    4: "灰度 + Alpha",
    6: "真彩色 + Alpha",
}

# IHDR 压缩方式 / 滤波方式（PNG 只定义了 0）
_COMPRESSIONS: dict[int, str] = {0: "deflate"}
_FILTERS: dict[int, str] = {0: "自适应滤波"}
_INTERLACE: dict[int, str] = {0: "无隔行", 1: "Adam7 隔行"}

# sRGB 渲染意图
_SRGB_INTENTS: dict[int, str] = {
    0: "感知",
    1: "相对色度",
    2: "饱和",
    3: "绝对色度",
}

_TEXT_CHUNKS = frozenset({b"tEXt", b"zTXt", b"iTXt"})

# 参与 CRC 校验的块数据上限：更大的块跳过校验，避免首屏为单个大块算整块 CRC
_CRC_CHECK_MAX_BYTES = 256 * 1024


class PngStructureError(LazyStructureError):
    """PNG 结构无法解析（不是 PNG、格式错误或路径不存在）。"""


def _read_be32(data, offset: int) -> int:
    return (
        (data[offset] << 24)
        | (data[offset + 1] << 16)
        | (data[offset + 2] << 8)
        | data[offset + 3]
    )


def _read_be16(data, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def _chunk_name(ctype: bytes) -> str:
    """块类型名：四个 ASCII 字母原样显示，其余按十六进制列出。"""
    if len(ctype) == 4 and all(65 <= b <= 90 or 97 <= b <= 122 for b in ctype):
        return ctype.decode("ascii")
    return ctype.hex().upper()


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


# ---------------------------------------------------------------------------
# 文本块
# ---------------------------------------------------------------------------


def _inflate(raw: bytes, limit: int) -> bytes | None:
    """解压 zlib 流，最多产出 limit 字节；数据损坏时返回 None。"""
    try:
        return zlib.decompressobj().decompress(raw, limit)
    except zlib.error:
        return None


def _parse_text(
    data,
    start: int,
    end: int,
    ctype: bytes,
    limit: int = VALUE_MAX_BYTES,
) -> tuple[str, str, str | None]:
    """解析 tEXt / zTXt / iTXt，返回 (关键字, 文本, 错误说明)。"""
    body = bytes(data[start:end])
    split = body.find(b"\x00")
    if split < 0:
        return "", "", "文本块缺少关键字分隔符"
    keyword = body[:split].decode("latin-1").strip()
    rest = body[split + 1:]

    if ctype == b"tEXt":
        return keyword, rest.decode("latin-1"), None

    if ctype == b"zTXt":
        if not rest:
            return keyword, "", "压缩文本块为空"
        if rest[0] != 0:
            return keyword, "", f"未知压缩方法 {rest[0]}"
        raw = _inflate(rest[1:], limit)
        if raw is None:
            return keyword, "", "压缩文本无法解压"
        return keyword, raw.decode("latin-1"), None

    # iTXt：压缩标志 + 压缩方法 + 语言标签 + 译名 + 正文
    if len(rest) < 2:
        return keyword, "", "iTXt 头部被截断"
    compressed, method = rest[0], rest[1]
    tail = rest[2:]
    lang_end = tail.find(b"\x00")
    if lang_end < 0:
        return keyword, "", "iTXt 缺少语言标签结束符"
    tail = tail[lang_end + 1:]
    trans_end = tail.find(b"\x00")
    if trans_end < 0:
        return keyword, "", "iTXt 缺少译名结束符"
    raw = tail[trans_end + 1:]
    if compressed:
        if method != 0:
            return keyword, "", f"未知压缩方法 {method}"
        raw = _inflate(raw, limit)
        if raw is None:
            return keyword, "", "压缩文本无法解压"
    return keyword, raw.decode("utf-8", "replace"), None


# ---------------------------------------------------------------------------
# 块描述
# ---------------------------------------------------------------------------


def _crc_note(
    ctx: dict, type_start: int, data_end: int, payload: int
) -> tuple[str, bool]:
    """校验块的 CRC（可选）：返回 (描述后缀, CRC 是否缺失)。

    CRC 覆盖「类型 + 数据」；数据量超过上限或探测预算已耗尽时跳过校验，
    校验失败只写进描述，不拒绝解析。
    """
    data, size = ctx["data"], ctx["size"]
    if data_end + 4 > size:
        return " · CRC 校验值缺失", True
    if payload > _CRC_CHECK_MAX_BYTES or ctx["deadline"].due():
        return "", False
    stored = _read_be32(data, data_end)
    actual = zlib.crc32(bytes(data[type_start:data_end])) & 0xFFFFFFFF
    return (" · CRC 错误" if actual != stored else "", False)


def _ihdr_fields(data, start: int, payload: int) -> tuple[list[dict], str]:
    """IHDR 的字段描述符与一行摘要。"""
    fields: list[dict] = []
    parts: list[str] = []

    if payload >= 8:
        width = _read_be32(data, start)
        height = _read_be32(data, start + 4)
        parts.append(f"{width} × {height} px")
    else:
        width = height = 0

    specs: list[tuple[str, int, int, str]] = []
    if payload >= 8:
        specs.append(("宽度", 0, 4, f"{width} px"))
        specs.append(("高度", 4, 4, f"{height} px"))
    if payload >= 13:
        depth = data[start + 8]
        color = data[start + 9]
        compression = data[start + 10]
        filter_method = data[start + 11]
        interlace = data[start + 12]
        parts.append(f"{depth} 位")
        parts.append(_COLOR_TYPES.get(color, f"颜色类型 {color}"))
        parts.append(_INTERLACE.get(interlace, f"隔行方式 {interlace}"))
        specs.extend((
            ("位深", 8, 1, f"{depth} 位"),
            ("颜色类型", 9, 1, _COLOR_TYPES.get(color, f"类型 {color}")),
            ("压缩方式", 10, 1, _COMPRESSIONS.get(compression, f"方法 {compression}")),
            ("滤波方式", 11, 1, _FILTERS.get(filter_method, f"方法 {filter_method}")),
            ("隔行方式", 12, 1, _INTERLACE.get(interlace, f"方式 {interlace}")),
        ))

    for label, offset, length, text in specs:
        if offset + length > payload:
            continue
        pos = start + offset
        fields.append({
            "type": "field",
            "label": label,
            "start": pos,
            "end": pos + length,
            "description": text,
            "value": ("hex", pos, pos + length),
        })
    return fields, " · ".join(parts)


def _describe_chunk(data, name: str, start: int, payload: int) -> str:
    """已知辅助块的文字说明；未知块返回空串（由调用方补长度）。"""
    if name == "tIME" and payload >= 7:
        return (
            f"{_read_be16(data, start):04d}-{data[start + 2]:02d}-{data[start + 3]:02d} "
            f"{data[start + 4]:02d}:{data[start + 5]:02d}:{data[start + 6]:02d}"
        )
    if name == "gAMA" and payload >= 4:
        return f"伽马 {_read_be32(data, start) / 100000:.5f}"
    if name == "cHRM" and payload >= 32:
        white_x = _read_be32(data, start) / 100000
        white_y = _read_be32(data, start + 4) / 100000
        return f"白点 ({white_x:.4f}, {white_y:.4f}) · 8 项色度坐标"
    if name == "iCCP":
        window = bytes(data[start:start + min(payload, 256)])
        split = window.find(b"\x00")
        if split > 0:
            profile = window[:split].decode("latin-1")
            return f"配置 {profile} · 压缩剖面"
        return "ICC 色彩配置"
    if name == "sRGB" and payload >= 1:
        return _SRGB_INTENTS.get(data[start], f"渲染意图 {data[start]}")
    if name == "pHYs" and payload >= 9:
        unit = "像素/米" if data[start + 8] == 1 else "未知单位"
        return f"{_read_be32(data, start)} × {_read_be32(data, start + 4)} {unit}"
    return ""


def _chunk_descriptor(ctx: dict, pos: int) -> tuple[dict, int, bool]:
    """解析 pos 处的块：返回 (描述符, 下一个块位置, 是否终止迭代)。"""
    data, size = ctx["data"], ctx["size"]

    if pos + 8 > size:
        return {
            "type": "chunk",
            "label": "Trailing",
            "start": pos,
            "end": size,
            "description": f"剩余 {size - pos} B 不足一个块头（已截断）",
            "truncated": True,
            "value": ("hex", pos, size),
        }, size, True

    length = _read_be32(data, pos)
    ctype = bytes(data[pos + 4:pos + 8])
    name = _chunk_name(ctype)
    data_start = pos + 8
    declared_end = data_start + length
    data_end = min(declared_end, size)
    overrun = declared_end > size
    truncated = overrun
    payload = max(0, data_end - data_start)

    crc_end = data_end
    crc_note = ""
    if overrun:
        crc_note = f" · 块长越界（剩余 {size - data_start} B），已截断"
    else:
        crc_note, crc_missing = _crc_note(ctx, pos + 4, data_end, payload)
        truncated = crc_missing
        crc_end = min(data_end + 4, size)

    next_pos = crc_end

    if name == "IHDR":
        fields, summary = _ihdr_fields(data, data_start, payload)
        if summary:
            desc = summary
        else:
            desc = f"{payload} B"
        return {
            "type": "chunk",
            "label": name,
            "start": pos,
            "end": next_pos,
            "description": desc + crc_note,
            "container": bool(fields),
            "has_children": bool(fields),
            "truncated": truncated,
            "child": ("fields", fields) if fields else None,
        }, next_pos, overrun

    if name == "PLTE":
        entries = payload // 3
        aligned = entries > 0 and payload % 3 == 0
        if aligned:
            desc = f"{entries} 种颜色"
        else:
            desc = f"调色板长度 {payload} B 不是 3 的倍数"
        return {
            "type": "chunk",
            "label": name,
            "start": pos,
            "end": next_pos,
            "description": desc + crc_note,
            "container": aligned,
            "has_children": aligned,
            "truncated": truncated,
            "child": ("palette", data_start, entries) if aligned else None,
        }, next_pos, overrun

    if name == "IDAT":
        group, group_end, stop = _idat_group(
            ctx, pos, crc_end, data_end - data_start, truncated
        )
        group["description"] += crc_note
        return group, group_end, stop

    if ctype in _TEXT_CHUNKS:
        keyword, text, error = _parse_text(
            data, data_start, data_end, ctype, PREVIEW_MAX_BYTES
        )
        if error:
            desc = error
            value = None
            cut = truncated
        else:
            shown, cut = lazy_common.preview(text)
            desc = f"{keyword}: {shown}" if keyword else shown
            cut = cut or truncated
            value = ("png_text", data_start, data_end, ctype)
        return {
            "type": "text",
            "label": name,
            "start": pos,
            "end": next_pos,
            "description": desc + crc_note,
            "truncated": cut,
            "value": value,
        }, next_pos, overrun

    if name == "IEND":
        return {
            "type": "chunk",
            "label": name,
            "start": pos,
            "end": next_pos,
            "description": "图像数据结束" + crc_note,
            "truncated": truncated,
            "value": ("hex", pos, next_pos),
        }, next_pos, True

    detail = _describe_chunk(data, name, data_start, payload)
    desc = f"{detail} · {payload} B" if detail else f"{payload} B"
    has_children = payload > 0 or crc_end > data_end
    return {
        "type": "chunk",
        "label": name,
        "start": pos,
        "end": next_pos,
        "description": desc + crc_note,
        "container": has_children,
        "has_children": has_children,
        "truncated": truncated,
        "child": ("chunk", data_start, data_end, crc_end) if has_children else None,
    }, next_pos, overrun


def _idat_group(
    ctx: dict, pos: int, crc_end: int, first_payload: int, first_cut: bool
) -> tuple[dict, int, bool]:
    """把连续的 IDAT 块聚合成一个节点：给出块数与总字节数，展开后逐个列出。"""
    data, size, deadline = ctx["data"], ctx["size"], ctx["deadline"]
    chunks: list[tuple[int, int, int, int, bool]] = [
        (pos, pos + 8, pos + 8 + first_payload, crc_end, first_cut)
    ]
    total = first_payload
    cursor = crc_end
    truncated = first_cut

    while cursor + 8 <= size:
        if bytes(data[cursor + 4:cursor + 8]) != b"IDAT":
            break
        if deadline.due():
            return {
                "type": "chunk",
                "label": "IDAT",
                "start": pos,
                "end": cursor,
                "description": (
                    f"{len(chunks)} 个块，共 {total} B（块过多，已停止聚合）"
                ),
                "truncated": True,
            }, size, True
        length = _read_be32(data, cursor)
        data_start = cursor + 8
        declared_end = data_start + length
        data_end = min(declared_end, size)
        cut = declared_end + 4 > size
        chunk_end = min(declared_end + 4, size)
        chunks.append((cursor, data_start, data_end, chunk_end, cut))
        total += data_end - data_start
        cursor = chunk_end
        if cut:
            truncated = True
            break

    return {
        "type": "chunk",
        "label": "IDAT",
        "start": pos,
        "end": cursor,
        "description": f"{len(chunks)} 个块聚合，共 {total} B",
        "container": True,
        "has_children": True,
        "truncated": truncated,
        "child": ("idat", tuple(chunks)),
    }, cursor, truncated


# ---------------------------------------------------------------------------
# 子项枚举
# ---------------------------------------------------------------------------


def _iter_chunks(ctx: dict):
    """惰性枚举 PNG 块：每产出一块时才计算该块结束位置。"""
    size = ctx["size"]
    yield {
        "type": "signature",
        "label": "Signature",
        "start": 0,
        "end": min(SIGNATURE_LEN, size),
        "description": "89 50 4E 47 0D 0A 1A 0A · PNG 文件签名",
        "value": ("hex", 0, min(SIGNATURE_LEN, size)),
    }

    pos = SIGNATURE_LEN
    while pos < size:
        desc, pos, stop = _chunk_descriptor(ctx, pos)
        yield desc
        if stop:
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


def _chunk_children(data, data_start: int, data_end: int, crc_end: int):
    if data_end > data_start:
        yield _data_descriptor(data, "Data", data_start, data_end)
    if crc_end > data_end:
        yield _data_descriptor(data, "CRC", data_end, crc_end, "crc")


def _idat_chunk_descriptors(chunks: tuple):
    for pos, data_start, data_end, chunk_end, truncated in chunks:
        yield {
            "type": "chunk",
            "label": "IDAT",
            "start": pos,
            "end": chunk_end,
            "description": f"{max(0, data_end - data_start)} B",
            "container": True,
            "has_children": True,
            "truncated": truncated,
            "child": ("chunk", data_start, data_end, chunk_end),
        }


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _iter_chunks(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    data = ctx["data"]
    if kind == "fields":
        return iter(child[1])
    if kind == "palette":
        return _palette_descriptors(data, child[1], child[2])
    if kind == "idat":
        return _idat_chunk_descriptors(child[1])
    if kind == "chunk":
        return _chunk_children(data, child[1], child[2], child[3])
    return iter(())


def _locate(ctx: dict, indices: list[int]) -> dict:
    """按子项序号逐层定位目标节点。"""
    node: dict | None = None
    for index in indices:
        if node is not None and not node.get("has_children"):
            raise PngStructureError("节点路径不存在")
        found: dict | None = None
        for position, child in enumerate(_children(ctx, node)):
            if position == index:
                found = child
                break
        if found is None:
            raise PngStructureError("节点路径不存在")
        node = found
    return node


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """取目标节点的完整值：文本块按块内格式解析，字节区间按 hexdump。"""
    if spec[0] == "png_text":
        _, start, end, ctype = spec
        _, text, error = _parse_text(data, start, end, ctype)
        if error:
            return error, False
        return lazy_common.value_text(text)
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
    """构建（或按路径展开）PNG 结构：每次只返回目标节点的一层子项。"""
    total_size = path.stat().st_size
    if total_size == 0:
        raise PngStructureError("文件为空，无法解析 PNG 结构")

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    indices = lazy_common.parse_indices(pointer)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    deadline = ProbeDeadline()
    value: str | None = None
    value_truncated = False

    with bytes_view.mapped(path) as data:
        if total_size < SIGNATURE_LEN or bytes(data[:SIGNATURE_LEN]) != SIGNATURE:
            raise PngStructureError("不是有效的 PNG 文件（文件签名不符）")

        ctx = {"data": data, "size": total_size, "deadline": deadline}
        target = _locate(ctx, indices) if indices else None

        if want_value:
            spec = (target or {}).get("value")
            if spec is None:
                raise PngStructureError("该节点没有可展开的值")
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
        format="png",
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(PNG_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=next_offset,
        value=value,
        value_truncated=value_truncated,
    )
