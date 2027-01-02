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

import re
from pathlib import Path

from app import i18n
from app.services import exif_tags
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    u16be as _read_be16,
    u16le as _read_le16,
    u32be as _read_be32,
    u32le as _read_le32,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "小端": "Little endian",
    "大端": "Big endian",
    " · TIFF 6.0，IFD0 @ 0x{:X}": " · TIFF 6.0, IFD0 @ 0x{:X}",
    "压缩 {}": "Compression {}",
    "{} 条带": "strips: {}",
    "{} 瓦片": "tiles: {}",
    "IFD 指针重复或循环，已跳过": "IFD pointer is duplicated or cyclic; skipped",
    "IFD 偏移 0x{:X} 越界，已截断": "IFD offset 0x{:X} out of range; truncated",
    "IFD 头被截断": "IFD header is truncated",
    "{} 个条目": "entries: {}",
    "（截断）": " (truncated)",
    "未知类型 0x{:02X}": "Unknown type 0x{:02X}",
    " ×{}（无法计算长度）": " ×{} (length cannot be computed)",
    "（越界）": " (out of range)",
    "偏移 0x{:X} · 缺少字节数标签，长度未知": (
        "Offset 0x{:X} · byte-count tag missing; length unknown"
    ),
    "偏移 0x{:X} 越界，已截断": "Offset 0x{:X} out of range; truncated",
    "条目头被截断": "Entry header is truncated",
    "BigTIFF（64 位偏移）暂不支持，仅支持 TIFF 6.0": (
        "BigTIFF (64-bit offsets) is not supported; only TIFF 6.0"
    ),
    "不是有效的 TIFF 文件（字节序标记或魔数无效）": (
        "Not a valid TIFF file (invalid byte-order mark or magic number)"
    ),
    "文件为空，无法解析 TIFF 结构": "File is empty; TIFF structure cannot be parsed",
    # Windows XP* 文本标签
    "标题": "Title",
    "主题": "Subject",
    "作者": "Author",
    "关键词": "Keywords",
    "注释": "Comments",
})

TIFF_REFERENCES = (
    StructureReference(
        label="TIFF 6.0", url="https://download.osgeo.org/libtiff/doc/TIFF6.pdf"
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

# TIFF 6.0 的魔数；BigTIFF 用 43，这里只做识别不做 64 位偏移解析
_MAGIC_TIFF = 42
_MAGIC_BIGTIFF = 43


class TiffStructureError(LazyStructureError):
    """TIFF / IFD 结构无法解析（格式错误或路径不存在）。"""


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


# ---------------------------------------------------------------------------
# 取值含义：枚举查表、GPS 换算、EXIF 日期与 XP* UTF-16 文本
# ---------------------------------------------------------------------------

# GPS 专用标签编号：它们在 Image/Exif IFD 里没有对应枚举含义
_GPS_ONLY_TAGS = frozenset({5, 9, 10, 12, 14, 16})

# Windows XP* 文本标签（BYTE 数组，UTF-16LE 编码）
_XP_TAGS: dict[int, object] = {
    0x9C9B: _M("标题"),
    0x9C9C: _M("主题"),
    0x9C9D: _M("作者"),
    0x9C9E: _M("关键词"),
    0x9C9F: _M("注释"),
}

# EXIF 日期/时间标签（ASCII「YYYY:MM:DD HH:MM:SS」）
_DATE_TAGS = frozenset({0x0132, 0x9003, 0x9004})
_DATE_PATTERN = re.compile(
    r"(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})"
)


def _first_scalar(ctx: dict, layout: dict | None):
    """条目第一个元素的原始值：数值（按类型转有符号）或 ASCII 首个字段。"""
    if layout is None or layout["unknown"] or layout["count"] <= 0:
        return None
    data = ctx["data"]
    if layout["type"] == 2:
        if layout["value_len"] <= 0:
            return None
        raw = bytes(
            data[
                layout["value_pos"]:
                layout["value_pos"] + min(layout["value_len"], 8)
            ]
        )
        text = raw.split(b"\x00", 1)[0].decode("ascii", "replace")
        return text or None
    step = _NUMERIC_STEPS.get(layout["type"])
    if step is None or layout["value_len"] < step:
        return None
    value = _numeric_at(ctx, layout["value_pos"], layout["type"], 0)
    if layout["type"] in (6, 8, 9, 10):
        bits = step * 8
        if value >= 1 << (bits - 1):
            value -= 1 << bits
    return value


def _rational_list(ctx: dict, layout: dict, limit: int) -> list[float]:
    """按 RATIONAL/SRATIONAL 读取前 limit 个值（供 GPS 度分秒与海拔使用）。"""
    if layout["unknown"] or layout["type"] not in (5, 10):
        return []
    span = min(layout["count"], layout["value_len"] // 8, limit)
    values: list[float] = []
    for index in range(span):
        pos = layout["value_pos"] + index * 8
        numerator = ctx["read32"](ctx["data"], pos)
        denominator = ctx["read32"](ctx["data"], pos + 4)
        values.append(numerator / denominator if denominator else 0.0)
    return values


def _dms_text(values: list[float]) -> str:
    """度分秒：``31°14'12.30"``。"""
    return f"{values[0]:.0f}°{values[1]:02.0f}'{values[2]:05.2f}\""


def _ascii_ref(ctx: dict, ifd_pos: int, ifd_count: int, tag_id: int) -> str:
    layout = _find_entry(ctx, ifd_pos, ifd_count, tag_id)
    value = _first_scalar(ctx, layout)
    return str(value).strip() if value is not None else ""


def _xp_text(ctx: dict, layout: dict) -> str:
    """XP* 标签：BYTE 数组按 UTF-16LE 解码（上限 1 KB）。"""
    if layout["unknown"] or layout["value_len"] <= 0:
        return ""
    raw = bytes(
        ctx["data"][
            layout["value_pos"]:layout["value_pos"] + min(layout["value_len"], 1024)
        ]
    )
    return raw.decode("utf-16-le", "replace").rstrip("\x00").strip()


def _tag_semantics(
    ctx: dict,
    layout: dict,
    ifd_label: str,
    ifd_pos: int,
    ifd_count: int,
    preview_text: str,
) -> tuple[str, object | None]:
    """条目的取值含义：返回 (预览文本, 附注)；附注为 None 表示没有额外含义。"""
    tag = layout["tag"]
    if ifd_label == "GPS":
        if tag in (1, 2):
            values = _rational_list(ctx, layout, 3)
            if len(values) == 3:
                ref = _ascii_ref(ctx, ifd_pos, ifd_count, 3 if tag == 1 else 4)
                return preview_text, _dms_text(values) + (f" {ref}" if ref else "")
            return preview_text, None
        if tag == 4:
            values = _rational_list(ctx, layout, 1)
            if values:
                ref = _first_scalar(
                    ctx, _find_entry(ctx, ifd_pos, ifd_count, 5)
                )
                unit = exif_tags.lookup_meaning(5, ref) if ref is not None else None
                text = f"{values[0]:.2f} m"
                return preview_text, (
                    i18n.join(" ", text, unit) if unit else text
                )
            return preview_text, None
        if tag == 6:
            values = _rational_list(ctx, layout, 3)
            if len(values) == 3:
                return preview_text, (
                    f"{values[0]:02.0f}:{values[1]:02.0f}:{values[2]:05.2f}"
                )
            return preview_text, None
        return preview_text, exif_tags.lookup_meaning(
            tag, _first_scalar(ctx, layout)
        )

    if tag in _XP_TAGS:
        text = _xp_text(ctx, layout)
        if text:
            return f'"{text}"', _XP_TAGS[tag]
        return preview_text, None
    if tag in _DATE_TAGS:
        match = _DATE_PATTERN.search(preview_text or "")
        if match:
            year, month, day, hour, minute, second = match.groups()
            return preview_text, f"{year}-{month}-{day} {hour}:{minute}:{second}"
        return preview_text, None
    if tag in _GPS_ONLY_TAGS:
        return preview_text, None
    return preview_text, exif_tags.lookup_meaning(
        tag, _first_scalar(ctx, layout)
    )


def _ifd_summary(ctx: dict, pos: int, count: int) -> object:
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

    parts: list[object] = []
    width, height = values.get(_TAG_WIDTH), values.get(_TAG_HEIGHT)
    if width and height:
        parts.append(f"{width} × {height}")
    compression = values.get(_TAG_COMPRESSION)
    if compression is not None:
        meaning = exif_tags.lookup_meaning(_TAG_COMPRESSION, compression)
        parts.append(meaning or _M("压缩 {}", compression))
    if data_counts.get(_TAG_STRIP_OFFSETS):
        parts.append(_M("{} 条带", data_counts[_TAG_STRIP_OFFSETS]))
    if data_counts.get(_TAG_TILE_OFFSETS):
        parts.append(_M("{} 瓦片", data_counts[_TAG_TILE_OFFSETS]))
    return i18n.join(" · ", *parts)


def _broken_ifd(
    ctx: dict, name: str, pos: int, note: object, end: int | None = None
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


def iter_ifd_nodes(ctx: dict):
    """枚举 IFD 链（含子 IFD），不含文件头；CR2 适配器复用这一层。"""
    base, limit = ctx["base"], ctx["limit"]

    # 队列项：(名称, 位置, 是否主链上的下一页)
    queue: list[tuple[str, int, bool]] = [("IFD0", ctx["ifd0"], True)]
    visited: set[int] = set()
    page = 0
    while queue:
        name, pos, chained = queue.pop(0)
        if pos in visited:
            # 循环指针或重复指向：产出截断节点，避免死循环
            yield _broken_ifd(
                ctx, name, pos, _M("IFD 指针重复或循环，已跳过")
            )
            continue
        visited.add(pos)
        if pos < base + 8 or pos >= limit:
            yield _broken_ifd(
                ctx, name, pos, _M("IFD 偏移 0x{:X} 越界，已截断", pos)
            )
            continue
        info = _ifd_info(ctx, pos)
        if info is None:
            yield _broken_ifd(
                ctx, name, pos, _M("IFD 头被截断"), end=limit
            )
            continue

        count, next_ifd, subs, truncated, span = info
        summary = _ifd_summary(ctx, pos, count)
        description = _M("{} 个条目", count) + ((" · " + summary) if summary else "")
        if truncated:
            description += _M("（截断）")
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
            (_M("小端") if little else _M("大端"))
            + _M(" · TIFF 6.0，IFD0 @ 0x{:X}", ctx["ifd0"])
        ),
        "value": ("hex", base, header_end),
    }
    yield from iter_ifd_nodes(ctx)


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
        type_name = _TYPE_NAMES.get(
            layout["type"], _M("未知类型 0x{:02X}", layout["type"])
        )
        tag_label = exif_tags.tag_name(tag_id, ifd_label)
        inline = layout["total"] <= 4 and not layout["unknown"]
        if layout["unknown"]:
            desc = type_name + _M(" ×{}（无法计算长度）", layout["count"])
        elif inline:
            desc = type_name + f" ×{layout['count']}"
        else:
            desc = type_name + f" ×{layout['count']} @ 0x{layout['value_pos']:X}"

        preview_text, note = _tag_semantics(
            ctx, layout, ifd_label, pos, count, _format_value(
                ctx["data"], layout["value_pos"], layout["value_len"],
                layout["type"], layout["count"], ctx["little"],
            )
        )
        shown, preview_cut = (
            lazy_common.preview(preview_text) if preview_text else ("", False)
        )
        description: object = tag_label + ": " + desc
        if shown:
            description = i18n.join("", description, f" = {shown}")
        if note:
            description = i18n.join("", description, " (", note, ")")
        out_of_range = not layout["unknown"] and layout["value_len"] < layout["total"]
        if out_of_range:
            description = description + _M("（越界）")

        yield {
            "type": "entry",
            "label": f"0x{tag_id:04X}",
            "start": ep,
            "end": ep + 12,
            "description": description,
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
                "description": _M(
                    "偏移 0x{:X} · 缺少字节数标签，长度未知", offset
                ),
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
                "description": _M("偏移 0x{:X} 越界，已截断", offset),
                "truncated": True,
                "value": ("hex", limit, limit),
            }
            continue
        end = min(start + declared, limit)
        overrun = start + declared > limit
        note = f"{max(0, end - start)} B" + (_M("（越界）") if overrun else "")
        node = lazy_common.data_descriptor(
            label, start, end, description=note, node_type=node_type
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
    limit = ctx["limit"]
    layout = _entry_layout(ctx, entry_pos)
    if layout is None:
        tag_desc: object = _M("条目头被截断")
    else:
        type_name = _TYPE_NAMES.get(
            layout["type"], _M("未知类型 0x{:02X}", layout["type"])
        )
        tag_desc = (
            exif_tags.tag_name(layout["tag"], ifd_label)
            + " · "
            + type_name
            + f" ×{layout['count']}"
        )
    tag_end = min(entry_pos + 8, limit)
    yield lazy_common.data_descriptor(
        "Tag", entry_pos, tag_end, description=tag_desc
    )
    if value_len <= 0:
        return
    # XMP（tag 700）是已知 XML 文本资源；其余 Value 字节不猜类型，只给 Hex
    preview, mime = ("text", "application/xml") if (
        layout is not None and layout["tag"] == 700
    ) else ("", "")
    yield lazy_common.data_descriptor(
        "Value", value_pos, value_pos + value_len, preview=preview, mime=mime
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


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return iter_children(ctx)
    return children(desc)


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """取目标节点的完整值：条目值按标签类型格式化，字节区间按 hexdump。"""
    if spec[0] == "tag":
        return format_entry_value(
            data, spec[1], spec[2], spec[3], spec[4], spec[5]
        )
    return lazy_common.resolve_value(data, spec)


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    ctx = context(data, 0, size, deadline)
    if ctx is not None:
        return ctx
    if is_bigtiff(data, 0, size):
        raise TiffStructureError(
            _M("BigTIFF（64 位偏移）暂不支持，仅支持 TIFF 6.0")
        )
    raise TiffStructureError(_M("不是有效的 TIFF 文件（字节序标记或魔数无效）"))


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）TIFF 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=TiffStructureError,
        format="tiff",
        references=TIFF_REFERENCES,
        empty_message=_M("文件为空，无法解析 TIFF 结构"),
        ctx_factory=_context,
        children=_children,
        resolve=_resolve_value,
    )
