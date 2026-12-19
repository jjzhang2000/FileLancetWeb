"""TIFF / IFD 内部结构适配器（惰性）。

被 JPEG 的 APP1(EXIF) 段复用，也可独立用于 TIFF 文件的结构解析。输出统一节点
模型的描述符：IFD、条目为 tree，Tag/Value 的字节区间为 bytes。

所有读取都夹在 ``[base, base + length)`` 之内：EXIF 的 IFD 或值偏移指向段外时
不会读到相邻的 JPEG 段，越界部分带 truncated 标记或被跳过。
"""

from __future__ import annotations

from pathlib import Path

from app.services import bytes_view, exif_tags
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    LazyStructureError,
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

# EXIF 数据类型名称
_TYPE_NAMES: dict[int, str] = {
    1: "BYTE", 2: "ASCII", 3: "SHORT", 4: "LONG",
    5: "RATIONAL", 6: "SBYTE", 7: "UNDEFINED", 8: "SSHORT",
    9: "SLONG", 10: "SRATIONAL", 11: "FLOAT", 12: "DFLOAT",
}

# 各数据类型单个元素占用的字节数
_TYPE_SIZES: dict[int, int] = {
    1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8,
}

# 单条目值预览里最多列出的元素数（超出以 … 结尾，完整值按需取）
_PREVIEW_ITEMS = 8

# 根节点类型与标签
_ROOT_TYPE = "tiff"
_ROOT_LABEL = "TIFF"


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


def context(data, base: int, length: int) -> dict | None:
    """校验 TIFF 头并返回解析上下文；不是合法 TIFF 时返回 None。

    上下文的 ``limit`` 是硬边界：后续所有 IFD/值偏移都夹在 ``[base, limit)``
    内，既不会读到段外字节，也不会读到文件末尾之外。
    """
    limit = min(base + length, len(data))
    if limit - base < 8:
        return None
    byte_order = data[base:base + 2]
    if byte_order == b"II":
        little = True
        read16, read32 = _read_le16, _read_le32
    elif byte_order == b"MM":
        little = False
        read16, read32 = _read_be16, _read_be32
    else:
        return None
    if read16(data, base + 2) != 0x002A:
        return None
    return {
        "data": data,
        "base": base,
        "limit": limit,
        "little": little,
        "read16": read16,
        "read32": read32,
        "ifd0": base + read32(data, base + 4),
    }


def _data_descriptor(data, label: str, start: int, end: int, value: tuple) -> dict:
    """字节节点描述符：统一 hexdump 预览 + 按需取值区间（预览上限 1K）。"""
    length = max(0, end - start)
    text, truncated = lazy_common.hex_descriptor(length)
    return {
        "type": "data",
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

    def join(step: int, read) -> str:
        span = count if max_items is None else min(count, max_items)
        values: list[str] = []
        for j in range(span):
            pos = start + j * step
            if pos + step > stop:
                break
            values.append(str(read(data, pos)))
        text = ", ".join(values)
        if span < count:
            text += ", …"
        return text

    if tag_type == 2:  # ASCII
        raw = bytes(data[start:stop])
        text = raw.decode("ascii", errors="replace").rstrip("\x00")
        return f'"{text}"' if text else ""
    if tag_type in (1, 6):  # BYTE, SBYTE
        span = count if max_items is None else min(count, max_items)
        values = [str(data[start + j]) for j in range(span) if start + j < stop]
        text = ", ".join(values)
        return text + (", …" if span < count else "")
    if tag_type in (3, 8):  # SHORT, SSHORT
        return join(2, read16)
    if tag_type in (4, 9):  # LONG, SLONG
        return join(4, read32)
    if tag_type in (5, 10):  # RATIONAL, SRATIONAL
        span = count if max_items is None else min(count, max_items)
        values = []
        for j in range(span):
            pos = start + j * 8
            if pos + 8 > stop:
                break
            num = read32(data, pos)
            den = read32(data, pos + 4)
            values.append(f"{num / den:.2f}" if den else f"{num}/0")
        text = ", ".join(values)
        return text + (", …" if span < count else "")
    if tag_type == 7:  # UNDEFINED
        span = min(count, stop - start)
        return bytes(data[start:start + span]).hex(" ").upper()
    return ""


def format_entry_value(
    data, start: int, length: int, tag_type: int, count: int, little: bool
) -> tuple[str, bool]:
    """按需取条目完整值：不做条目数截断，只按字符上限截断。"""
    return lazy_common.value_text(
        _format_value(data, start, length, tag_type, count, little, None)
    )


def _ifd_info(ctx: dict, pos: int) -> tuple[int, int, list[tuple[str, int]], bool] | None:
    """读取 IFD 头，返回 (条目数, 下一个 IFD 偏移, 子 IFD, 是否截断)。"""
    data, limit = ctx["data"], ctx["limit"]
    base = ctx["base"]
    if pos < base or pos + 2 > limit:
        return None
    read16, read32 = ctx["read16"], ctx["read32"]
    count = read16(data, pos)
    # 条目区 + next 指针必须落在段内；越界部分按 truncated 截断，不读段外
    fits = max(0, (limit - pos - 6) // 12)
    truncated = count > fits
    count = min(count, fits)
    entries_end = pos + 2 + count * 12
    next_ifd = read32(data, entries_end) if entries_end + 4 <= limit else 0

    subs: list[tuple[str, int]] = []
    for i in range(count):
        ep = pos + 2 + i * 12
        tag_id = read16(data, ep)
        if tag_id in _SUB_IFD_TAGS:
            offset = read32(data, ep + 8)
            if offset:
                subs.append((_SUB_IFD_TAGS[tag_id], base + offset))
    return count, next_ifd, subs, truncated


def iter_children(ctx: dict):
    """枚举 TIFF 一层子项：Header + IFD 链（含子 IFD），全部夹在段边界内。"""
    data, base, limit = ctx["data"], ctx["base"], ctx["limit"]
    little = ctx["little"]
    yield {
        "type": "header",
        "label": "TIFF Header",
        "start": base,
        "end": min(base + 8, limit),
        "description": (
            f"{'小端' if little else '大端'}，IFD0 @ 0x{ctx['ifd0']:X}"
        ),
        "value": ("hex", base, min(base + 8, limit)),
    }

    queue: list[tuple[str, int]] = [("IFD0", ctx["ifd0"])]
    visited: set[int] = set()
    while queue:
        name, pos = queue.pop(0)
        # 防御异常偏移与自引用，避免死循环
        if pos in visited or pos < base or pos >= limit:
            continue
        visited.add(pos)
        info = _ifd_info(ctx, pos)
        if info is None:
            continue
        count, next_ifd, subs, truncated = info
        span = 2 + count * 12 + (4 if pos + 2 + count * 12 + 4 <= limit else 0)
        yield {
            "type": "ifd",
            "label": name,
            "start": pos,
            "end": min(pos + span, limit),
            "description": f"{count} 个条目" + ("（截断）" if truncated else ""),
            "container": True,
            "has_children": count > 0,
            "truncated": truncated,
            "ctx": ctx,
            "child": ("ifd", pos, count, _IFD_LABELS.get(name, "")),
        }
        queue = subs + queue
        if next_ifd:
            queue.append(("IFD (next)", base + next_ifd))


def iter_entries(ctx: dict, pos: int, count: int, ifd_label: str):
    """枚举一个 IFD 的条目，全部夹在段边界内。"""
    data, base, limit = ctx["data"], ctx["base"], ctx["limit"]
    little = ctx["little"]
    read16, read32 = ctx["read16"], ctx["read32"]
    for i in range(count):
        ep = pos + 2 + i * 12
        if ep + 12 > limit:
            return
        tag_id = read16(data, ep)
        tag_type = read16(data, ep + 2)
        tag_count = read32(data, ep + 4)
        value_or_offset = read32(data, ep + 8)
        type_name = _TYPE_NAMES.get(tag_type, f"TYPE{tag_type}")
        tag_label = exif_tags.tag_name(tag_id, ifd_label)

        total = _TYPE_SIZES.get(tag_type, 1) * tag_count
        if total <= 4:
            # 值内联存储在条目自身的 4 字节里
            value_pos = ep + 8
            value_len = min(total, max(0, limit - value_pos))
            desc = f"{type_name} ×{tag_count}"
        else:
            value_pos = base + value_or_offset
            if value_pos >= limit:
                # 值指针越出当前段：不读段外字节，标记截断
                value_pos = limit
                value_len = 0
            else:
                value_len = min(total, limit - value_pos)
            desc = f"{type_name} ×{tag_count} @ 0x{value_pos:X}"

        out_of_range = value_len < total
        preview_text = _format_value(
            data, value_pos, value_len, tag_type, tag_count, little
        )
        shown, preview_cut = (
            lazy_common.preview(preview_text) if preview_text else ("", False)
        )
        if shown:
            desc += f" = {shown}"
        if out_of_range:
            desc += "（越界）"

        yield {
            "type": "entry",
            "label": f"0x{tag_id:04X}",
            "start": ep,
            "end": ep + 12,
            "description": f"{tag_label}: {desc}",
            "has_children": True,
            "truncated": out_of_range or preview_cut,
            "ctx": ctx,
            "child": ("entry", ep, value_pos, value_len),
            "value": ("tag", value_pos, value_len, tag_type, tag_count, little),
        }


def entry_children(ctx: dict, entry_pos: int, value_pos: int, value_len: int):
    """条目的 Tag/Value 两个字节节点。"""
    data, limit = ctx["data"], ctx["limit"]
    tag_end = min(entry_pos + 8, limit)
    yield _data_descriptor(
        data, "Tag", entry_pos, tag_end, ("hex", entry_pos, tag_end)
    )
    if value_len <= 0:
        return
    yield _data_descriptor(
        data, "Value", value_pos, value_pos + value_len,
        ("hex", value_pos, value_pos + value_len),
    )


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
        return entry_children(ctx, child[1], child[2], child[3])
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
    value: str | None = None
    value_truncated = False

    with bytes_view.mapped(path) as data:
        ctx = context(data, 0, total_size)
        if ctx is None:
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
                _children_of(target, ctx), offset, limit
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
