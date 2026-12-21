"""TIFF / IFD 内部结构适配器（惰性）。

被 JPEG 的 APP1(EXIF) 段复用，也可独立解析 ``.tif`` / ``.tiff``：字节序 II/MM、
多页 IFD 链（IFD0 / IFD1 …）、Exif/GPS/Interop 子 IFD、条带与瓦片数据区都能按
路径逐层展开。输出统一节点模型的描述符：IFD、条目为 tree，Tag/Value 与数据区
的字节区间为 bytes。

所有读取都夹在 ``[base, base + length)`` 之内：EXIF 的 IFD 或值偏移指向段外时
不会读到相邻的 JPEG 段，而是产出 truncated 节点；独立 TIFF 的越界偏移同样只标
截断。任何畸形输入都只抛 :class:`TiffStructureError`，不出现原生越界异常。
"""

from __future__ import annotations

import time
from pathlib import Path

from app.services import bytes_view, exif_tags
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    TOTAL_PROBE_SECONDS,
    LazyStructureError,
    ProbeDeadline,
)
from app.structure.model import (
    NodeKind,
    StructureReference,
    StructureResult,
)

TIFF_REFERENCES = (
    StructureReference(
        label="TIFF 6.0", url="https://www.adobe.io/open/standards/TIFF.html"
    ),
    StructureReference(
        label="EXIF 2.3",
        url="https://www.cipa.jp/std/documents/e/DC-008-2012_E.pdf",
    ),
)

# 子 IFD 指针标签 → 子 IFD 名称（Makernote 为厂商私有数据，不按 IFD 展开）
_SUB_IFD_TAGS: dict[int, str] = {
    0x8769: "ExifIFD",
    0x8825: "GPS IFD",
    0xA005: "Interop IFD",
}

# 结构树中的 IFD 名称 → exif_tags 使用的标签表名
_IFD_LABELS: dict[str, str] = {
    "IFD0": "Image",
    "ExifIFD": "Exif",
    "GPS IFD": "GPS",
    "Interop IFD": "Interop",
}

# 数据区标签 → (节点类型, 名称前缀, 对应的字节数标签)
_DATA_AREA_TAGS: dict[int, tuple[str, str, int]] = {
    0x0111: ("strip", "Strip", 0x0117),
    0x0144: ("tile", "Tile", 0x0145),
}

# 摘要里用到的关键标签
_TAG_WIDTH = 0x0100
_TAG_HEIGHT = 0x0101
_TAG_COMPRESSION = 0x0103
_TAG_STRIP_OFFSETS = 0x0111
_TAG_TILE_OFFSETS = 0x0144

# TIFF 数据类型名称（13 = IFD，BigTIFF 里用作子 IFD 指针）
_TYPE_NAMES: dict[int, str] = {
    1: "BYTE", 2: "ASCII", 3: "SHORT", 4: "LONG",
    5: "RATIONAL", 6: "SBYTE", 7: "UNDEFINED", 8: "SSHORT",
    9: "SLONG", 10: "SRATIONAL", 11: "FLOAT", 12: "DFLOAT",
    13: "IFD",
}

# 各数据类型单个元素占用的字节数
_TYPE_SIZES: dict[int, int] = {
    1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8,
    13: 4,
}

# 单条目值预览里最多列出的元素数（超出以 … 结尾，完整值按需取）
_PREVIEW_ITEMS = 8

# 取完整值时最多格式化的元素数：最终文本还会按 VALUE_MAX_CHARS 截断，
# 这里再兜一层，避免恶意 count 让格式化循环与列表无限膨胀
_MAX_VALUE_ITEMS = lazy_common.VALUE_MAX_CHARS // 2

# 根节点类型与标签
_ROOT_TYPE = "tiff"
_ROOT_LABEL = "TIFF"

# TIFF 6.0 的魔数；BigTIFF 用 43，这里只做识别不做 64 位偏移解析
_MAGIC_TIFF = 42
_MAGIC_BIGTIFF = 43


class TiffStructureError(LazyStructureError):
    """TIFF / IFD 结构无法解析（格式错误或路径不存在）。"""


def _read_be16(data, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def _read_le16(data, offset: int) -> int:
    return data[offset] | (data[offset + 1] << 8)


def _read_le32(data, offset: int) -> int:
    return (data[offset] | (data[offset + 1] << 8) |
            (data[offset + 2] << 16) | (data[offset + 3] << 24))


def _read_be32(data, offset: int) -> int:
    return (data[offset + 3] | (data[offset + 2] << 8) |
            (data[offset + 1] << 16) | (data[offset] << 24))


# ---------------------------------------------------------------------------
# 上下文与描述符
# ---------------------------------------------------------------------------


def _byte_order(data, base: int):
    """按字节序标记返回 (是否小端, read16, read32)；标记无效时返回 None。"""
    mark = data[base:base + 2]
    if mark == b"II":
        return True, _read_le16, _read_le32
    if mark == b"MM":
        return False, _read_be16, _read_be32
    return None


def is_bigtiff(data, base: int = 0, length: int | None = None) -> bool:
    """文件头是否为 BigTIFF（64 位偏移，本适配器只识别、不解析）。"""
    limit = len(data) if length is None else min(base + length, len(data))
    if limit - base < 8:
        return False
    order = _byte_order(data, base)
    if order is None:
        return False
    _, read16, _ = order
    return read16(data, base + 2) == _MAGIC_BIGTIFF


def context(
    data,
    base: int,
    length: int,
    deadline: ProbeDeadline | None = None,
) -> dict | None:
    """校验 TIFF 头并返回解析上下文；不是合法 TIFF 时返回 None。

    上下文的 ``limit`` 是硬边界：后续所有 IFD/值偏移都夹在 ``[base, limit)``
    内，既不会读到段外字节，也不会读到文件末尾之外。
    """
    limit = min(base + length, len(data))
    if limit - base < 8:
        return None
    order = _byte_order(data, base)
    if order is None:
        return None
    little, read16, read32 = order
    if read16(data, base + 2) != _MAGIC_TIFF:
        return None
    return {
        "data": data,
        "base": base,
        "limit": limit,
        "little": little,
        "read16": read16,
        "read32": read32,
        "ifd0": base + read32(data, base + 4),
        # 解析预算：与 PNG/GIF 一致，单子项 80ms、整次请求 1.2s
        "deadline": deadline if deadline is not None else ProbeDeadline(),
    }


def _data_descriptor(
    data,
    label: str,
    start: int,
    end: int,
    value: tuple,
    description: str | None = None,
    node_type: str = "data",
) -> dict:
    """字节节点描述符：统一 hexdump 预览 + 按需取值区间（预览上限 1K）。"""
    length = max(0, end - start)
    text, truncated = lazy_common.hex_descriptor(length, description)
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
        "value": value,
    }


def _format_value(
    data,
    start: int,
    length: int,
    tag_type: int,
    count: int,
    little: bool,
    max_items: int | None = _PREVIEW_ITEMS,
) -> str:
    """把条目的值格式化成可读文本；读取全部夹在 [start, start+length) 内。"""
    if length <= 0 or count <= 0:
        return ""
    stop = start + length
    read16 = _read_le16 if little else _read_be16
    read32 = _read_le32 if little else _read_be32

    def span_of(step: int) -> int:
        """可读元素数：受声明个数、字节长度、预览上限与取值上限四重约束。"""
        available = max(0, length // step)
        shown = min(count, available)
        if max_items is not None:
            return min(shown, max_items)
        return min(shown, _MAX_VALUE_ITEMS)

    if tag_type == 2:  # ASCII
        raw = bytes(data[start:stop])
        text = raw.decode("ascii", errors="replace").rstrip("\x00")
        return f'"{text}"' if text else ""
    if tag_type in (1, 6):  # BYTE, SBYTE
        span = span_of(1)
        values = [str(data[start + j]) for j in range(span)]
        text = ", ".join(values)
        return text + (", …" if span < count else "")
    if tag_type in (3, 8):  # SHORT, SSHORT
        span = span_of(2)
        values = [str(read16(data, start + j * 2)) for j in range(span)]
        text = ", ".join(values)
        return text + (", …" if span < count else "")
    if tag_type in (4, 9, 13):  # LONG, SLONG, IFD
        span = span_of(4)
        values = [str(read32(data, start + j * 4)) for j in range(span)]
        text = ", ".join(values)
        return text + (", …" if span < count else "")
    if tag_type in (5, 10):  # RATIONAL, SRATIONAL
        span = span_of(8)
        values = []
        for j in range(span):
            pos = start + j * 8
            num = read32(data, pos)
            den = read32(data, pos + 4)
            values.append(f"{num / den:.2f}" if den else f"{num}/0")
        text = ", ".join(values)
        return text + (", …" if span < count else "")
    if tag_type == 7:  # UNDEFINED
        span = min(count, stop - start, _MAX_VALUE_ITEMS)
        return bytes(data[start:start + span]).hex(" ").upper()
    return ""


def format_entry_value(
    data, start: int, length: int, tag_type: int, count: int, little: bool
) -> tuple[str, bool]:
    """按需取条目完整值：不做条目数截断，只按字符上限截断。"""
    return lazy_common.value_text(
        _format_value(data, start, length, tag_type, count, little, None)
    )


def _entry_layout(ctx: dict, entry_pos: int) -> dict | None:
    """读取一个 12 字节条目的布局：标签、类型、数量与值区间。

    值内联在条目自身的 4 字节里；值指针越界时返回长度为 0 的区间并标记越界，
    不读取段外字节。类型未知（不在 TIFF 6.0 的 1–13）时只保留内联的 4 字节，
    由调用方标 truncated。
    """
    data, base, limit = ctx["data"], ctx["base"], ctx["limit"]
    if entry_pos < 0 or entry_pos + 12 > limit:
        return None
    tag_id = ctx["read16"](data, entry_pos)
    tag_type = ctx["read16"](data, entry_pos + 2)
    tag_count = ctx["read32"](data, entry_pos + 4)
    value_or_offset = ctx["read32"](data, entry_pos + 8)
    unit = _TYPE_SIZES.get(tag_type)
    if unit is None:
        # 非法/未知类型：无法计算长度，只暴露条目内联的 4 字节
        value_pos = entry_pos + 8
        return {
            "tag": tag_id,
            "type": tag_type,
            "count": tag_count,
            "value_pos": value_pos,
            "value_len": min(4, max(0, limit - value_pos)),
            "total": 0,
            "unknown": True,
        }

    total = unit * tag_count
    if total <= 4:
        # 值内联存储在条目自身的 4 字节里
        value_pos = entry_pos + 8
        value_len = min(total, max(0, limit - value_pos))
    else:
        value_pos = base + value_or_offset
        if value_pos >= limit:
            # 值指针越出当前段：不读段外字节，标记截断
            value_pos = limit
            value_len = 0
        else:
            value_len = min(total, limit - value_pos)
    return {
        "tag": tag_id,
        "type": tag_type,
        "count": tag_count,
        "value_pos": value_pos,
        "value_len": value_len,
        "total": total,
        "unknown": False,
    }


def _ifd_info(
    ctx: dict, pos: int
) -> tuple[int, int, list[tuple[str, int]], bool, int] | None:
    """读取 IFD 头，返回 (条目数, 下一个 IFD 偏移, 子 IFD, 是否截断, 字节跨度)。"""
    data, limit = ctx["data"], ctx["limit"]
    base = ctx["base"]
    if pos < base or pos + 2 > limit:
        return None
    read16, read32 = ctx["read16"], ctx["read32"]
    count = read16(data, pos)
    # 条目区 + next 指针必须落在段内；越界部分按 truncated 截断，不读段外
    fits = max(0, (limit - pos - 6) // 12)
    entries_truncated = count > fits
    count = min(count, fits)
    entries_end = pos + 2 + count * 12
    next_present = entries_end + 4 <= limit
    next_ifd = read32(data, entries_end) if next_present else 0
    truncated = entries_truncated or not next_present
    span = 2 + count * 12 + (4 if next_present else 0)

    subs: list[tuple[str, int]] = []
    for i in range(count):
        ep = pos + 2 + i * 12
        tag_id = read16(data, ep)
        if tag_id in _SUB_IFD_TAGS:
            offset = read32(data, ep + 8)
            if offset:
                subs.append((_SUB_IFD_TAGS[tag_id], base + offset))
    return count, next_ifd, subs, truncated, span


def _ifd_table_label(name: str) -> str:
    """结构树里的 IFD 名称 → exif_tags 的标签表名；IFDn 都按 Image 表。"""
    if name.startswith("IFD"):
        return "Image"
    return _IFD_LABELS.get(name, "")


# 数值型标签类型 → 单元素字节数；用于偏移/字节数数组的按索引读取
_NUMERIC_STEPS: dict[int, int] = {1: 1, 3: 2, 4: 4, 6: 1, 8: 2, 9: 4, 13: 4}


def _numeric_span(length: int, tag_type: int, count: int) -> int:
    """值数组里可安全读取的元素数：受声明个数与字节长度双重约束。"""
    step = _NUMERIC_STEPS.get(tag_type)
    if step is None or length <= 0 or count <= 0:
        return 0
    return min(count, length // step)


def _numeric_at(ctx: dict, start: int, tag_type: int, index: int) -> int:
    """按索引读取一个数值，不做整体数组展开（长数组也不会撑大内存）。"""
    data = ctx["data"]
    if tag_type in (1, 6):
        return data[start + index]
    if tag_type in (3, 8):
        return ctx["read16"](data, start + index * 2)
    return ctx["read32"](data, start + index * 4)


def _find_entry(ctx: dict, ifd_pos: int, ifd_count: int, tag_id: int) -> dict | None:
    """在一个 IFD 里按标签号查找条目布局。"""
    for i in range(ifd_count):
        layout = _entry_layout(ctx, ifd_pos + 2 + i * 12)
        if layout is not None and layout["tag"] == tag_id:
            return layout
    return None


def _ifd_summary(ctx: dict, pos: int, count: int) -> str:
    """IFD 的一行摘要：尺寸、压缩方式、条带/瓦片数（单次扫描条目）。"""
    values: dict[int, int] = {}
    data_counts: dict[int, int] = {}
    for i in range(count):
        layout = _entry_layout(ctx, pos + 2 + i * 12)
        if layout is None:
            continue
        tag = layout["tag"]
        if tag in (_TAG_WIDTH, _TAG_HEIGHT, _TAG_COMPRESSION) and tag not in values:
            if _numeric_span(
                layout["value_len"], layout["type"], layout["count"]
            ):
                values[tag] = _numeric_at(
                    ctx, layout["value_pos"], layout["type"], 0
                )
            continue
        if tag in (_TAG_STRIP_OFFSETS, _TAG_TILE_OFFSETS) and layout["count"]:
            data_counts[tag] = layout["count"]

    parts: list[str] = []
    width, height = values.get(_TAG_WIDTH), values.get(_TAG_HEIGHT)
    if width and height:
        parts.append(f"{width} × {height}")
    compression = values.get(_TAG_COMPRESSION)
    if compression is not None:
        meaning = exif_tags.lookup_meaning(_TAG_COMPRESSION, compression)
        parts.append(meaning or f"压缩 {compression}")
    if data_counts.get(_TAG_STRIP_OFFSETS):
        parts.append(f"{data_counts[_TAG_STRIP_OFFSETS]} 条带")
    if data_counts.get(_TAG_TILE_OFFSETS):
        parts.append(f"{data_counts[_TAG_TILE_OFFSETS]} 瓦片")
    return " · ".join(parts)


def _broken_ifd(
    ctx: dict, name: str, pos: int, note: str, end: int | None = None
) -> dict:
    """无法展开的 IFD：给出 truncated 节点（区间夹在段内），不再继续下钻。"""
    base, limit = ctx["base"], ctx["limit"]
    start = pos if base <= pos < limit else limit
    stop = start if end is None else min(end, limit)
    return {
        "type": "ifd",
        "label": name,
        "start": start,
        "end": stop,
        "description": note,
        "truncated": True,
    }


def iter_children(ctx: dict):
    """枚举 TIFF 一层子项：Header + IFD 链（含子 IFD），全部夹在段边界内。"""
    base, limit = ctx["base"], ctx["limit"]
    little = ctx["little"]
    header_end = min(base + 8, limit)
    yield {
        "type": "header",
        "label": "TIFF Header",
        "start": base,
        "end": header_end,
        "description": (
            f"{'小端' if little else '大端'} · TIFF 6.0，IFD0 @ 0x{ctx['ifd0']:X}"
        ),
        "value": ("hex", base, header_end),
    }

    # 队列项：(名称, 位置, 是否主链上的下一页)
    queue: list[tuple[str, int, bool]] = [("IFD0", ctx["ifd0"], True)]
    visited: set[int] = set()
    page = 0
    while queue:
        name, pos, chained = queue.pop(0)
        if pos in visited:
            # 循环指针或重复指向：产出截断节点，避免死循环
            yield _broken_ifd(ctx, name, pos, "IFD 指针重复或循环，已跳过")
            continue
        visited.add(pos)
        if pos < base + 8 or pos >= limit:
            yield _broken_ifd(
                ctx, name, pos, f"IFD 偏移 0x{pos:X} 越界，已截断"
            )
            continue
        info = _ifd_info(ctx, pos)
        if info is None:
            yield _broken_ifd(ctx, name, pos, "IFD 头被截断", end=limit)
            continue

        count, next_ifd, subs, truncated, span = info
        summary = _ifd_summary(ctx, pos, count)
        description = f"{count} 个条目" + (f" · {summary}" if summary else "")
        if truncated:
            description += "（截断）"
        yield {
            "type": "ifd",
            "label": name,
            "start": pos,
            "end": min(pos + span, limit),
            "description": description,
            "container": True,
            "has_children": count > 0,
            "truncated": truncated,
            "ctx": ctx,
            "child": ("ifd", pos, count, _ifd_table_label(name)),
        }

        # 子 IFD 先展开，再走主链的下一页；子 IFD 的 next 只按「(next)」命名
        queue = [(sub_name, sub_pos, False) for sub_name, sub_pos in subs] + queue
        if next_ifd:
            if chained:
                page += 1
                queue.append((f"IFD{page}", base + next_ifd, True))
            else:
                queue.append((f"{name} (next)", base + next_ifd, False))


def iter_entries(ctx: dict, pos: int, count: int, ifd_label: str):
    """枚举一个 IFD 的条目，全部夹在段边界内。"""
    limit = ctx["limit"]
    for i in range(count):
        ep = pos + 2 + i * 12
        if ep + 12 > limit:
            return
        layout = _entry_layout(ctx, ep)
        if layout is None:
            return
        tag_id = layout["tag"]
        type_name = _TYPE_NAMES.get(layout["type"], f"未知类型 0x{layout['type']:02X}")
        tag_label = exif_tags.tag_name(tag_id, ifd_label)
        inline = layout["total"] <= 4 and not layout["unknown"]
        if layout["unknown"]:
            desc = f"{type_name} ×{layout['count']}（无法计算长度）"
        elif inline:
            desc = f"{type_name} ×{layout['count']}"
        else:
            desc = f"{type_name} ×{layout['count']} @ 0x{layout['value_pos']:X}"

        preview_text = _format_value(
            ctx["data"], layout["value_pos"], layout["value_len"],
            layout["type"], layout["count"], ctx["little"],
        )
        shown, preview_cut = (
            lazy_common.preview(preview_text) if preview_text else ("", False)
        )
        if shown:
            desc += f" = {shown}"
        out_of_range = not layout["unknown"] and layout["value_len"] < layout["total"]
        if out_of_range:
            desc += "（越界）"

        yield {
            "type": "entry",
            "label": f"0x{tag_id:04X}",
            "start": ep,
            "end": ep + 12,
            "description": f"{tag_label}: {desc}",
            "has_children": True,
            "truncated": out_of_range or preview_cut or layout["unknown"],
            "ctx": ctx,
            "child": (
                "entry", ep, layout["value_pos"], layout["value_len"],
                pos, count, ifd_label,
            ),
            "value": (
                "tag", layout["value_pos"], layout["value_len"],
                layout["type"], layout["count"], ctx["little"],
            ),
        }


def _data_area_descriptors(
    ctx: dict, layout: dict, ifd_pos: int, ifd_count: int
):
    """条带/瓦片偏移指向的数据区：按配套的字节数标签切成字节节点。

    惰性产出，偏移数组很长时也只构造当前页用到的节点与 1K 预览。
    """
    node_type, prefix, count_tag = _DATA_AREA_TAGS[layout["tag"]]
    base, limit = ctx["base"], ctx["limit"]
    span = _numeric_span(layout["value_len"], layout["type"], layout["count"])
    if span <= 0:
        return

    count_layout = _find_entry(ctx, ifd_pos, ifd_count, count_tag)
    sizes_span = (
        _numeric_span(
            count_layout["value_len"], count_layout["type"],
            count_layout["count"],
        )
        if count_layout is not None
        else 0
    )

    for index in range(span):
        offset = _numeric_at(
            ctx, layout["value_pos"], layout["type"], index
        )
        label = f"{prefix} {index}"
        declared = (
            _numeric_at(
                ctx, count_layout["value_pos"], count_layout["type"], index
            )
            if index < sizes_span
            else None
        )
        if declared is None:
            yield {
                "type": node_type,
                "label": label,
                "start": limit,
                "end": limit,
                "description": f"偏移 0x{offset:X} · 缺少字节数标签，长度未知",
                "truncated": True,
                "value": ("hex", limit, limit),
            }
            continue
        start = base + offset
        if start >= limit:
            yield {
                "type": node_type,
                "label": label,
                "start": limit,
                "end": limit,
                "description": f"偏移 0x{offset:X} 越界，已截断",
                "truncated": True,
                "value": ("hex", limit, limit),
            }
            continue
        end = min(start + declared, limit)
        overrun = start + declared > limit
        note = f"{max(0, end - start)} B" + ("（越界）" if overrun else "")
        node = _data_descriptor(
            ctx["data"], label, start, end, ("hex", start, end),
            description=note, node_type=node_type,
        )
        if overrun:
            node["truncated"] = True
        yield node


def entry_children(
    ctx: dict,
    entry_pos: int,
    value_pos: int,
    value_len: int,
    ifd_pos: int,
    ifd_count: int,
    ifd_label: str,
):
    """条目的 Tag / Value 字节节点；条带与瓦片偏移再展开出数据区。"""
    data, limit = ctx["data"], ctx["limit"]
    layout = _entry_layout(ctx, entry_pos)
    if layout is None:
        tag_desc = "条目头被截断"
    else:
        type_name = _TYPE_NAMES.get(
            layout["type"], f"未知类型 0x{layout['type']:02X}"
        )
        tag_desc = (
            f"{exif_tags.tag_name(layout['tag'], ifd_label)} · "
            f"{type_name} ×{layout['count']}"
        )
    tag_end = min(entry_pos + 8, limit)
    yield _data_descriptor(
        data, "Tag", entry_pos, tag_end, ("hex", entry_pos, tag_end),
        description=tag_desc,
    )
    if value_len <= 0:
        return
    yield _data_descriptor(
        data, "Value", value_pos, value_pos + value_len,
        ("hex", value_pos, value_pos + value_len),
    )
    if layout is None or layout["tag"] not in _DATA_AREA_TAGS:
        return
    for node in _data_area_descriptors(ctx, layout, ifd_pos, ifd_count):
        yield node


def children(desc: dict):
    """按描述符枚举其子项（惰性）；不可展开时返回空迭代。"""
    child = desc.get("child")
    ctx = desc.get("ctx")
    if not child or not ctx:
        return iter(())
    kind = child[0]
    if kind == "ifd":
        return iter_entries(ctx, child[1], child[2], child[3])
    if kind == "entry":
        return entry_children(ctx, *child[1:])
    return iter(())


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _children_of(desc: dict | None, ctx: dict):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return iter_children(ctx)
    return children(desc)


def _locate(ctx: dict, indices: list[int]) -> dict:
    """按子项序号逐层定位目标节点。"""
    node: dict | None = None
    for index in indices:
        if node is not None and not node.get("has_children"):
            raise TiffStructureError("节点路径不存在")
        found: dict | None = None
        for position, child in enumerate(_children_of(node, ctx)):
            if position == index:
                found = child
                break
        if found is None:
            raise TiffStructureError("节点路径不存在")
        node = found
    return node


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """取目标节点的完整值：条目值按标签类型格式化，字节区间按 hexdump。"""
    if spec[0] == "tag":
        return format_entry_value(
            data, spec[1], spec[2], spec[3], spec[4], spec[5]
        )
    return lazy_common.resolve_value(data, spec)


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）TIFF 结构：每次只返回目标节点的一层子项。"""
    total_size = path.stat().st_size
    if total_size == 0:
        raise TiffStructureError("文件为空，无法解析 TIFF 结构")

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    indices = lazy_common.parse_indices(pointer)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    deadline = ProbeDeadline()
    value: str | None = None
    value_truncated = False

    with bytes_view.mapped(path) as data:
        ctx = context(data, 0, total_size, deadline)
        if ctx is None:
            if is_bigtiff(data, 0, total_size):
                raise TiffStructureError(
                    "BigTIFF（64 位偏移）暂不支持，仅支持 TIFF 6.0"
                )
            raise TiffStructureError("不是有效的 TIFF 文件（字节序标记或魔数无效）")
        target = _locate(ctx, indices) if indices else None

        if want_value:
            spec = (target or {}).get("value")
            if spec is None:
                raise TiffStructureError("该节点没有可展开的值")
            value, value_truncated = _resolve_value(data, spec)

        descriptors: list[dict] = []
        has_more = False
        next_offset = offset
        if not want_value:
            descriptors, has_more, next_offset = lazy_common.page_descriptors(
                lazy_common.paced(
                    _children_of(target, ctx), deadline, total_deadline
                ),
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
        format="tiff",
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(TIFF_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=next_offset,
        value=value,
        value_truncated=value_truncated,
    )
