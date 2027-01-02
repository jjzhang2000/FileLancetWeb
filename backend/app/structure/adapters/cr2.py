"""CR2（Canon RAW 2）结构适配器：TIFF 容器 + CR2 私有 IFD。

CR2 是 TIFF 变体：``II*\\0`` 头之后，偏移 8 处是 ``CR`` + 主/次版本标记，
偏移 12 处是 CR2 私有 IFD（RAW 数据所在）的绝对偏移。普通 IFD 链
（IFD0 / IFD1 …）与条目、Tag/Value、条带/瓦片完全复用 :mod:`tiff` 的实现，
本适配器只负责：

- 校验 CR2 版本标记，并给出 ``CR2 Header``（含 IFD0 与 RAW IFD 位置）；
- 把 IFD 链里偏移等于 RAW IFD 的那一页改名为 ``CR2 Private IFD``，描述里补
  「RAW 数据」的条带总量与内嵌 JPEG 缩略图/原图信息；RAW IFD 不在主链上时
  单独补一个节点，仍然可逐层展开条目。

容错与 TIFF 一致：所有偏移都夹在 ``[base, limit)`` 内，越界/截断只产出可读
说明或 truncated 节点，不抛原生越界异常。
"""

from __future__ import annotations

from pathlib import Path

from app import i18n
from app.services import bytes_view
from app.structure.adapters import lazy_common, tiff
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    jpeg_bytes,
    join_text as _join,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "小端": "Little endian",
    "大端": "Big endian",
    " · TIFF 6.0 · CR2 {}.{} · IFD0 @ 0x{:X} · RAW IFD @ 0x{:X}": (
        " · TIFF 6.0 · CR2 {}.{} · IFD0 @ 0x{:X} · RAW IFD @ 0x{:X}"
    ),
    "CR2 私有 IFD": "CR2 private IFD",
    "RAW 数据": "RAW data",
    "RAW 数据 {:,} B": "RAW data {:,} B",
    "内嵌 JPEG 缩略图 {:,} B": "Embedded JPEG thumbnail {:,} B",
    "内嵌 JPEG 原图 {:,} B": "Embedded JPEG preview {:,} B",
    "RAW IFD 偏移 0x{:X} 越界，已截断": "RAW IFD offset 0x{:X} out of range; truncated",
    "RAW IFD 头被截断": "RAW IFD header is truncated",
    "不是有效的 CR2 文件（字节序标记或魔数无效）": (
        "Not a valid CR2 file (invalid byte-order mark or magic number)"
    ),
    "TIFF 结构有效但缺少 CR2 版本标记（偏移 8 处应为 CR）": (
        "Valid TIFF structure but missing the CR2 version marker "
        "(CR expected at offset 8)"
    ),
    "文件为空，无法解析 CR2 结构": "File is empty; CR2 structure cannot be parsed",
    "未找到可用的内嵌 JPEG 预览": "No usable embedded JPEG preview was found",
})

CR2_REFERENCES = (
    StructureReference(
        label="CR2 格式说明（ExifTool CanonRaw）",
        label_en="CR2 format notes (ExifTool CanonRaw)",
        url="https://exiftool.org/TagNames/CanonRaw.html",
    ),
    StructureReference(
        label="TIFF 6.0", label_en="TIFF 6.0",
        url="https://download.osgeo.org/libtiff/doc/TIFF6.pdf",
    ),
)

# CR2 文件头在 TIFF 头之后固定再占 8 字节（CR 标记 + 版本 + RAW IFD 偏移）
CR2_HEADER_SIZE = 16
_CR_MARK = b"CR"

# 摘要里用到的标签：内嵌 JPEG 缩略图 / 原图与条带字节数
_TAG_JPEG_OFFSET = 0x0201
_TAG_JPEG_LENGTH = 0x0202
_TAG_STRIP_COUNTS = 0x0117
_TAG_STRIP_OFFSETS = 0x0111
_TAG_COMPRESSION = 0x0103

# JPEG 压缩（TIFF Compression=6）的条带可作为预览候选
_JPEG_COMPRESSION = 6

# 单次摘要最多累加的条带数，避免超长数组拖慢首屏
_MAX_STRIP_SUM = 4096

# 单次预览最多检查的条带数
_MAX_PREVIEW_STRIPS = 64


class Cr2StructureError(LazyStructureError):
    """CR2 结构无法解析（不是 CR2/TIFF 或路径不存在）。"""


def context(
    data, base: int, length: int, deadline: ProbeDeadline | None = None
) -> dict | None:
    """校验 TIFF 头与 CR2 版本标记；不是 CR2 时返回 None。"""
    ctx = tiff.context(data, base, length, deadline)
    if ctx is None:
        return None
    limit = ctx["limit"]
    if limit - base < CR2_HEADER_SIZE:
        return None
    if bytes(data[base + 8:base + 10]) != _CR_MARK:
        return None
    raw_offset = ctx["read32"](data, base + 12)
    return {
        **ctx,
        "cr2_major": data[base + 10],
        "cr2_minor": data[base + 11],
        "raw_ifd": base + raw_offset,
    }


def _header_descriptor(ctx: dict) -> dict:
    """CR2 文件头：TIFF 6.0 + CR2 版本 + IFD0 / RAW IFD 位置。"""
    base, limit = ctx["base"], ctx["limit"]
    end = min(base + CR2_HEADER_SIZE, limit)
    return {
        "type": "header",
        "label": "CR2 Header",
        "start": base,
        "end": end,
        "description": (
            (_M("小端") if ctx["little"] else _M("大端"))
            + _M(
                " · TIFF 6.0 · CR2 {}.{} · IFD0 @ 0x{:X} · RAW IFD @ 0x{:X}",
                ctx["cr2_major"],
                ctx["cr2_minor"],
                ctx["ifd0"],
                ctx["raw_ifd"],
            )
        ),
        "value": ("hex", base, end),
    }


def _entry_value(ctx: dict, pos: int, count: int, tag_id: int) -> tuple[int, int] | None:
    """按标签号取一个数值与它的元素数；标签缺失或不可读时返回 None。"""
    layout = tiff._find_entry(ctx, pos, count, tag_id)
    if layout is None or layout["unknown"]:
        return None
    if not tiff._numeric_span(layout["value_len"], layout["type"], layout["count"]):
        return None
    return tiff._numeric_at(ctx, layout["value_pos"], layout["type"], 0), layout["count"]


def _jpeg_hint(ctx: dict, pos: int, count: int, raw: bool = False) -> object:
    """内嵌 JPEG 缩略图/原图的长度说明；偏移越界时不给出（数据不可用）。"""
    offset = _entry_value(ctx, pos, count, _TAG_JPEG_OFFSET)
    length = _entry_value(ctx, pos, count, _TAG_JPEG_LENGTH)
    if offset is None or length is None:
        return ""
    start, size = offset[0], length[0]
    if size <= 0 or not (ctx["base"] <= start < ctx["limit"]):
        return ""
    if start + size > ctx["limit"]:
        return ""
    if raw:
        return _M("内嵌 JPEG 原图 {:,} B", size)
    return _M("内嵌 JPEG 缩略图 {:,} B", size)


def _raw_hint(ctx: dict, pos: int, count: int) -> object:
    """RAW 数据的条带总量：按条带字节数数组累加，单次摘要不超过 4096 项。"""
    layout = tiff._find_entry(ctx, pos, count, _TAG_STRIP_COUNTS)
    if layout is None or layout["unknown"]:
        return ""
    span = tiff._numeric_span(layout["value_len"], layout["type"], layout["count"])
    if span <= 0:
        return ""
    total = sum(
        tiff._numeric_at(ctx, layout["value_pos"], layout["type"], index)
        for index in range(min(span, _MAX_STRIP_SUM))
    )
    return _M("RAW 数据 {:,} B", total) if total else ""


def _enhance_ifd(ctx: dict, desc: dict, raw_ifd: int) -> tuple[dict, bool]:
    """给 IFD 描述补 CR2 信息；命中 RAW IFD 时改名并返回 (描述符, 是否命中)。"""
    pos = desc.get("start")
    child = desc.get("child")
    if desc.get("type") != "ifd" or not isinstance(child, tuple) or len(child) < 3:
        return desc, False
    count = child[2]
    is_raw = pos == raw_ifd
    extras: list[object] = []
    if is_raw:
        extras.append(_raw_hint(ctx, pos, count) or _M("RAW 数据"))
    extras.append(_jpeg_hint(ctx, pos, count, is_raw))
    extras = [item for item in extras if item]
    if not extras:
        return desc, is_raw
    description = desc.get("description", "")
    for item in extras:
        description = description + " · " + item
    if is_raw:
        return {**desc, "label": _M("CR2 私有 IFD"), "description": description}, True
    return {**desc, "description": description}, False


def _private_descriptor(ctx: dict) -> dict:
    """RAW IFD 不在主链上时单独补的节点（结构正确、条目仍可展开）。"""
    pos = ctx["raw_ifd"]
    base, limit = ctx["base"], ctx["limit"]
    if pos < base + 8 or pos >= limit:
        return {
            "type": "ifd",
            "label": _M("CR2 私有 IFD"),
            "start": limit,
            "end": limit,
            "description": _M("RAW IFD 偏移 0x{:X} 越界，已截断", pos),
            "truncated": True,
        }
    info = tiff._ifd_info(ctx, pos)
    if info is None:
        return {
            "type": "ifd",
            "label": _M("CR2 私有 IFD"),
            "start": pos,
            "end": limit,
            "description": _M("RAW IFD 头被截断"),
            "truncated": True,
        }
    count, _next, _subs, truncated, span = info
    summary = tiff._ifd_summary(ctx, pos, count)
    description = _join(
        _M("{} 个条目", count),
        summary,
        _raw_hint(ctx, pos, count) or _M("RAW 数据"),
        _jpeg_hint(ctx, pos, count, True),
    )
    if truncated:
        description = description + _M("（截断）")
    return {
        "type": "ifd",
        "label": _M("CR2 私有 IFD"),
        "start": pos,
        "end": min(pos + span, limit),
        "description": description,
        "container": True,
        "has_children": count > 0,
        "truncated": truncated,
        "ctx": ctx,
        "child": ("ifd", pos, count, tiff._ifd_table_label("IFD0")),
    }


def _root_children(ctx: dict):
    """CR2 一层子项：CR2 Header + IFD 链（RAW IFD 改名/补齐）。"""
    yield _header_descriptor(ctx)
    raw_ifd = ctx["raw_ifd"]
    found = False
    for desc in tiff.iter_ifd_nodes(ctx):
        desc, is_raw = _enhance_ifd(ctx, desc, raw_ifd)
        found = found or is_raw
        yield desc
    if raw_ifd and not found:
        yield _private_descriptor(ctx)


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _root_children(ctx)
    return tiff.children(desc)


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    return tiff._resolve_value(data, spec)


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    ctx = context(data, 0, size, deadline)
    if ctx is not None:
        return ctx
    if tiff.context(data, 0, size, deadline) is not None:
        raise Cr2StructureError(
            _M("TIFF 结构有效但缺少 CR2 版本标记（偏移 8 处应为 CR）")
        )
    raise Cr2StructureError(_M("不是有效的 CR2 文件（字节序标记或魔数无效）"))


def _entry_values(
    ctx: dict, pos: int, count: int, tag_id: int, max_items: int = _MAX_PREVIEW_STRIPS
) -> list[int]:
    """按标签号取数值数组（条带偏移/字节数）；缺失或不可读时返回空列表。"""
    layout = tiff._find_entry(ctx, pos, count, tag_id)
    if layout is None or layout["unknown"]:
        return []
    span = tiff._numeric_span(layout["value_len"], layout["type"], layout["count"])
    return [
        tiff._numeric_at(ctx, layout["value_pos"], layout["type"], index)
        for index in range(min(span, max_items))
    ]


def _ifd_jpeg_candidates(ctx: dict, pos: int, count: int):
    """一个 IFD 里的 JPEG 候选区间：内嵌 JPEG 标签 + JPEG 压缩条带。"""
    offset = _entry_value(ctx, pos, count, _TAG_JPEG_OFFSET)
    length = _entry_value(ctx, pos, count, _TAG_JPEG_LENGTH)
    if offset is not None and length is not None:
        yield offset[0], length[0]

    compression = _entry_value(ctx, pos, count, _TAG_COMPRESSION)
    if compression is None or compression[0] != _JPEG_COMPRESSION:
        return
    offsets = _entry_values(ctx, pos, count, _TAG_STRIP_OFFSETS)
    lengths = _entry_values(ctx, pos, count, _TAG_STRIP_COUNTS)
    for start, size in zip(offsets, lengths):
        yield start, size


def preview_jpeg(path: Path) -> tuple[bytes, str]:
    """取 CR2 里最大的完整内嵌 JPEG（IFD 预览/缩略图或 JPEG 压缩条带）。

    ``/raw`` 下发的是 CR2 容器本身，浏览器无法解码；这里按 IFD 里的真实
    偏移与长度取候选，校验 SOI/EOI 后再返回 image/jpeg，避免断链图片。
    """
    with bytes_view.mapped(path) as data:
        ctx = _context(data, len(data), ProbeDeadline())
        best = b""
        for desc in tiff.iter_ifd_nodes(ctx):
            # CR2 私有 IFD 的条带是原始传感器数据（无损 JPEG / 未压缩），
            # 不能作为预览图；只从 IFD0 / IFD1 等预览 IFD 取候选
            if desc.get("start") == ctx["raw_ifd"]:
                continue
            child = desc.get("child")
            if desc.get("type") != "ifd" or not child or len(child) < 3:
                continue
            for start, size in _ifd_jpeg_candidates(ctx, desc["start"], child[2]):
                raw = jpeg_bytes(data, start, start + size)
                if raw and len(raw) > len(best):
                    best = raw
    if not best:
        raise Cr2StructureError(_M("未找到可用的内嵌 JPEG 预览"))
    return best, "image/jpeg"


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）CR2 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=Cr2StructureError,
        format="cr2",
        references=CR2_REFERENCES,
        empty_message=_M("文件为空，无法解析 CR2 结构"),
        ctx_factory=_context,
        children=_children,
        resolve=_resolve_value,
    )
