"""TIFF / IFD 内部结构适配器。

被 JPEG 的 APP1(EXIF) 段复用，也可独立用于 TIFF 文件的结构解析。
输出统一的三类节点模型：IFD 与条目为 tree，Tag/Value 的字节区间为 bytes。
"""

from app.services import bytes_view, exif_tags
from app.structure.model import NodeKind, StructureNode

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

_MAX_VALUE_PREVIEW = 32
_MAX_PREVIEW_ITEMS = 8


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


def build(data, base: int, length: int) -> list[StructureNode]:
    """解析 base 起、长度为 length 的 TIFF 数据，返回 IFD 子节点列表。"""
    if length < 8:
        return []

    byte_order = data[base:base + 2]
    if byte_order == b"II":
        little = True
        read16, read32 = _read_le16, _read_le32
    elif byte_order == b"MM":
        little = False
        read16, read32 = _read_be16, _read_be32
    else:
        return []

    if read16(data, base + 2) != 0x002A:
        return []

    children: list[StructureNode] = []
    ifd0_offset = read32(data, base + 4)
    children.append(StructureNode(
        kind=NodeKind.TREE,
        name="Header",
        offset=base,
        length=8,
        description=f"TIFF {'小端' if little else '大端'}，IFD0 @ 0x{base + ifd0_offset:X}",
    ))

    # 待解析的 IFD 队列：子 IFD 优先，其次 IFD 链
    queue: list[tuple[str, int]] = [("IFD0", base + ifd0_offset)]
    visited: set[int] = set()

    while queue:
        ifd_name, ifd_pos = queue.pop(0)
        # 防御异常偏移与自引用，避免死循环
        if ifd_pos in visited or ifd_pos < base or ifd_pos >= len(data):
            continue
        visited.add(ifd_pos)

        result = _parse_ifd(data, ifd_pos, base, read16, read32, ifd_name, little)
        if result is None:
            continue
        entry_count, entries, next_ifd, sub_ifds = result

        children.append(StructureNode(
            kind=NodeKind.TREE,
            name=ifd_name,
            offset=ifd_pos,
            length=2 + entry_count * 12 + 4,
            description=f"{entry_count} 个条目",
            children=entries,
        ))

        queue = sub_ifds + queue
        if next_ifd:
            queue.append(("IFD (next)", base + next_ifd))

    return children


def _parse_ifd(
    data, pos: int, base: int, read16, read32, ifd_name: str, little: bool
) -> tuple[int, list[StructureNode], int, list[tuple[str, int]]] | None:
    """解析一个 IFD，返回 (条目数, 条目节点, 下一个 IFD 偏移, 子 IFD 列表)。"""
    if pos + 2 > len(data):
        return None
    count = read16(data, pos)
    entry_size = 12
    if pos + 2 + count * entry_size + 4 > len(data):
        return None

    ifd_label = _IFD_LABELS.get(ifd_name, "")
    entries: list[StructureNode] = []
    sub_ifds: list[tuple[str, int]] = []

    for i in range(count):
        ep = pos + 2 + i * entry_size
        tag_id = read16(data, ep)
        tag_type = read16(data, ep + 2)
        tag_count = read32(data, ep + 4)
        value_or_offset = read32(data, ep + 8)
        type_name = _TYPE_NAMES.get(tag_type, f"TYPE{tag_type}")
        tag_label = exif_tags.tag_name(tag_id, ifd_label)

        total_size = _TYPE_SIZES.get(tag_type, 1) * tag_count
        if total_size <= 4:
            # 值内联存储在条目自身的 4 字节里
            value_pos = ep + 8
            value_len = total_size
            value_preview = _read_ifd_value(data, value_pos, tag_type, tag_count, little)
            desc = f"{type_name} ×{tag_count}"
            if value_preview:
                desc += f" = {value_preview}"
        else:
            value_pos = base + value_or_offset
            value_len = min(total_size, max(0, len(data) - value_pos))
            value_preview = _read_ifd_value(data, value_pos, tag_type, tag_count, little)
            desc = f"{type_name} ×{tag_count} @ 0x{value_pos:X}"
            if value_preview:
                desc += f" = {value_preview}"

        # 子 IFD 指针：LONG ×1，值内联即偏移
        if tag_id in _SUB_IFD_TAGS and value_or_offset:
            sub_ifds.append((_SUB_IFD_TAGS[tag_id], base + value_or_offset))

        entries.append(StructureNode(
            kind=NodeKind.TREE,
            name=f"0x{tag_id:04X}",
            offset=ep,
            length=entry_size,
            description=f"{tag_label}: {desc}",
            children=_entry_children(data, ep, value_pos, value_len),
            extra={"tag_id": tag_id},
        ))

    next_ifd = read32(data, pos + 2 + count * entry_size)
    return count, entries, next_ifd, sub_ifds


def _entry_children(data, entry_pos: int, value_pos: int, value_len: int) -> list[StructureNode]:
    """为 IFD 条目构建 Tag/Value 两个字节节点。"""
    return [
        StructureNode(
            kind=NodeKind.BYTES,
            name="Tag",
            offset=entry_pos,
            length=8,
            preview=bytes_view.format_range(data, entry_pos, 8, 8),
        ),
        StructureNode(
            kind=NodeKind.BYTES,
            name="Value",
            offset=value_pos,
            length=value_len,
            preview=bytes_view.format_range(
                data, value_pos, value_len, _MAX_VALUE_PREVIEW
            ),
        ),
    ]


def _read_ifd_value(data, offset: int, tag_type: int, count: int, little: bool) -> str | None:
    """读取 IFD 条目的实际值并返回可读预览。"""
    if count == 0:
        return None
    read16ler = _read_le16 if little else _read_be16
    read32ler = _read_le32 if little else _read_be32

    def join(vals: list[str]) -> str:
        s = ", ".join(vals)
        if count > _MAX_PREVIEW_ITEMS:
            s += ", …"
        return s

    try:
        if tag_type == 2:  # ASCII
            raw = bytes(data[offset:offset + min(count, 128)])
            s = raw.decode("ascii", errors="replace").rstrip("\x00")
            if not s:
                return None
            if len(s) > 40:
                s = s[:40] + "…"
            return f'"{s}"'
        if tag_type in (1, 6):  # BYTE, SBYTE
            span = min(count, _MAX_PREVIEW_ITEMS)
            return join([str(data[offset + j]) for j in range(span)])
        if tag_type in (3, 8):  # SHORT, SSHORT
            span = min(count, _MAX_PREVIEW_ITEMS)
            return join([str(read16ler(data, offset + j * 2)) for j in range(span)])
        if tag_type in (4, 9):  # LONG, SLONG
            span = min(count, _MAX_PREVIEW_ITEMS)
            return join([str(read32ler(data, offset + j * 4)) for j in range(span)])
        if tag_type in (5, 10):  # RATIONAL, SRATIONAL
            vals = []
            for j in range(min(count, _MAX_PREVIEW_ITEMS)):
                num = read32ler(data, offset + j * 8)
                den = read32ler(data, offset + j * 8 + 4)
                vals.append(f"{num / den:.2f}" if den != 0 else f"{num}/0")
            return join(vals)
        if tag_type == 7:  # UNDEFINED
            raw = bytes(data[offset:offset + min(count, 16)])
            return raw.hex(" ").upper()
    except (IndexError, UnicodeDecodeError):
        pass
    return None
