"""JPEG file binary structure parser."""

from pathlib import Path

# 标记名称映射
_MARKER_NAMES: dict[int, str] = {
    0xD8: "SOI",
    0xD9: "EOI",
    0xDA: "SOS",
    0xDB: "DQT",
    0xDC: "DNL",
    0xDD: "DRI",
    0xDE: "DHP",
    0xDF: "EXP",
    0xC0: "SOF0",
    0xC1: "SOF1",
    0xC2: "SOF2",
    0xC3: "SOF3",
    0xC4: "DHT",
    0xC5: "SOF5",
    0xC6: "SOF6",
    0xC7: "SOF7",
    0xC8: "JPG",
    0xC9: "SOF9",
    0xCA: "SOF10",
    0xCB: "SOF11",
    0xCC: "DAC",
    0xCD: "SOF13",
    0xCE: "SOF14",
    0xCF: "SOF15",
    0xE0: "APP0",
    0xE1: "APP1",
    0xE2: "APP2",
    0xE3: "APP3",
    0xE4: "APP4",
    0xE5: "APP5",
    0xE6: "APP6",
    0xE7: "APP7",
    0xE8: "APP8",
    0xE9: "APP9",
    0xEA: "APP10",
    0xEB: "APP11",
    0xEC: "APP12",
    0xED: "APP13",
    0xEE: "APP14",
    0xEF: "APP15",
    0xFE: "COM",
    0x01: "TEM",
    0xD0: "RST0",
    0xD1: "RST1",
    0xD2: "RST2",
    0xD3: "RST3",
    0xD4: "RST4",
    0xD5: "RST5",
    0xD6: "RST6",
    0xD7: "RST7",
}

# APP 标记描述
_APP_DESCRIPTIONS: dict[int, str] = {
    0xE0: "JFIF 格式标识",
    0xE1: "EXIF 元数据",
    0xE2: "ICC 色彩配置 / FPXR",
    0xE3: "Photoshop IRB",
    0xEB: "Adobe XMP",
    0xEC: "Adobe Photoshop",
    0xED: "Photoshop 3D / IPTC",
    0xEE: "Adobe 版权信息",
}

# DQT 子描述
_DQT_PRECISIONS = {0: "8-bit", 1: "16-bit"}


def _marker_name(marker: int) -> str:
    return _MARKER_NAMES.get(marker, f"0x{marker:02X}")


def _read_be16(data: bytes, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def parse_jpeg(file_path: Path) -> list[dict]:
    """解析 JPEG 文件结构，返回段列表。"""
    data = file_path.read_bytes()
    size = len(data)
    segments: list[dict] = []
    pos = 0

    # SOI
    if size < 2 or data[0] != 0xFF or data[1] != 0xD8:
        return []
    segments.append({
        "marker": "FF D8",
        "marker_name": "SOI",
        "offset": 0,
        "length": 2,
        "description": "文件起始标记",
        "children": [],
    })
    pos = 2

    while pos < size - 1:
        if data[pos] != 0xFF:
            pos += 1
            continue

        marker = data[pos + 1]

        # 跳过填充的 0xFF 字节
        if marker == 0xFF:
            pos += 1
            continue
        # RST 标记 (0xD0-0xD7)，无长度字段
        if 0xD0 <= marker <= 0xD7:
            name = _marker_name(marker)
            segments.append({
                "marker": f"FF {marker:02X}",
                "marker_name": name,
                "offset": pos,
                "length": 2,
                "description": "重启标记",
                "children": [],
            })
            pos += 2
            continue

        # EOI
        if marker == 0xD9:
            segments.append({
                "marker": "FF D9",
                "marker_name": "EOI",
                "offset": pos,
                "length": 2,
                "description": "文件结束标记",
                "children": [],
            })
            break

        # 检查是否有足够数据读取长度
        if pos + 4 > size:
            break

        seg_length = _read_be16(data, pos + 2)

        # SOS (0xDA): 特殊处理，压缩数据直到下一个标记
        if marker == 0xDA:
            header_len = seg_length
            data_start = pos + 2 + header_len
            # 扫描到下一个非 RST 标记
            scan_pos = data_start
            while scan_pos < size - 1:
                if data[scan_pos] == 0xFF and data[scan_pos + 1] != 0x00:
                    nxt = data[scan_pos + 1]
                    if 0xD0 <= nxt <= 0xD7:
                        scan_pos += 2
                        continue
                    break
                scan_pos += 1
            compressed_len = scan_pos - data_start
            total_len = header_len + compressed_len + 2  # +2 = 自身2字节长度字段

            children: list[dict] = []
            # 解析 SOS 头部
            if header_len >= 2 and data_start <= size:
                num_components = data[pos + 4]  # SOS 头部第 5 字节 = 颜色组件数
                children.append({
                    "marker": "",
                    "marker_name": "Header",
                    "offset": pos + 2,
                    "length": header_len,
                    "description": f"SOS 头部 ({num_components} 个颜色组件)",
                    "children": [],
                })
            children.append({
                "marker": "",
                "marker_name": "Data",
                "offset": data_start,
                "length": compressed_len,
                "description": f"压缩图像数据 ({compressed_len} bytes)",
                "children": [],
            })

            segments.append({
                "marker": f"FF {marker:02X}",
                "marker_name": "SOS",
                "offset": pos,
                "length": total_len,
                "description": "扫描数据开始",
                "children": children,
            })
            pos = scan_pos
            continue

        # 普通段
        if seg_length < 2 or pos + 2 + seg_length > size:
            pos += 2
            continue

        desc = ""
        children: list[dict] = []
        payload_start = pos + 4
        payload_len = seg_length - 2

        if 0xE0 <= marker <= 0xEF:
            desc = _APP_DESCRIPTIONS.get(marker, "")
            if marker == 0xE0 and payload_len >= 5:
                ident = data[payload_start:payload_start + 5]
                if ident == b"JFIF\x00":
                    ver_major = data[payload_start + 5]
                    ver_minor = data[payload_start + 6]
                    unit = data[payload_start + 7]
                    desc = f"JFIF v{ver_major}.{ver_minor}"
                    if unit == 1:
                        desc += " (dpi)"
                    elif unit == 2:
                        desc += " (dpcm)"
            elif marker == 0xE1 and payload_len >= 6:
                ident = data[payload_start:payload_start + 6]
                if ident == b"Exif\x00\x00":
                    desc = "EXIF 元数据"
                    exif_data_start = payload_start + 6
                    exif_data_len = payload_len - 6
                    children = _parse_tiff_structure(data, exif_data_start, exif_data_len)
                elif ident == b"http:/":
                    desc = "XMP 扩展数据"
            # 未特殊处理的 APP 段：追加 hex 数据子节点
            if not children:
                children = _build_raw_data_child(data, payload_start, payload_len, desc)
        elif marker == 0xDB:  # DQT
            desc = _parse_dqt_detail(data, payload_start, payload_len)
            children = _build_raw_data_child(data, payload_start, payload_len, desc)
        elif marker == 0xFE:  # COM
            comment = data[payload_start:payload_start + min(payload_len, 80)]
            desc = comment.decode("ascii", errors="replace").rstrip("\x00") or "注释"
            children = _build_raw_data_child(data, payload_start, payload_len, desc)
        elif marker == 0xDD:  # DRI
            if payload_len >= 2:
                interval = _read_be16(data, payload_start)
                desc = f"重启间隔: {interval} MCU"
            children = _build_raw_data_child(data, payload_start, payload_len, desc)
        else:
            # 其他有 payload 但无特殊结构的段：显示 hex
            if payload_len > 0:
                children = _build_raw_data_child(data, payload_start, payload_len, desc)

        segments.append({
            "marker": f"FF {marker:02X}",
            "marker_name": _marker_name(marker),
            "offset": pos,
            "length": seg_length + 2,
            "description": desc,
            "children": children,
        })

        pos += 2 + seg_length

    return segments


def _parse_dqt_detail(data: bytes, start: int, length: int) -> str:
    """解析 DQT 段的详细信息。"""
    parts: list[str] = []
    offset = start
    while offset < start + length and offset + 1 < len(data):
        byte0 = data[offset]
        table_id = byte0 & 0x0F
        precision = (byte0 >> 4) & 0x0F
        prec_label = _DQT_PRECISIONS.get(precision, f"{precision}")
        if offset + 65 <= len(data):
            parts.append(f"表 {table_id} ({prec_label})")
            offset += 65
        else:
            break
    return ", ".join(parts) if parts else "量化表"


# ── TIFF / EXIF 内部结构解析 ──

from PIL.ExifTags import TAGS, Base, GPS as GPS_TAGS

_IFD_NAMES: dict[int, str] = {
    0x8769: "ExifIFD",
    0x8825: "GPS IFD",
    0xA005: "Interop IFD",
    0x927C: "Makernote",
}

# EXIF 数据类型名称
_TYPE_NAMES: dict[int, str] = {
    1: "BYTE", 2: "ASCII", 3: "SHORT", 4: "LONG",
    5: "RATIONAL", 6: "SBYTE", 7: "UNDEFINED", 8: "SSHORT",
    9: "SLONG", 10: "SRATIONAL", 11: "FLOAT", 12: "DFLOAT",
}

_IFD_TAG_TABLES: dict[str, dict | type] = {
    "IFD0": TAGS,
    "ExifIFD": Base,
    "GPS IFD": GPS_TAGS,
    "Interop IFD": Base,
    "Makernote": {},
}


def _ifd_tag_name(tag_id: int, ifd_name: str) -> str:
    """根据 IFD 类型查找标签名称。"""
    table = _IFD_TAG_TABLES.get(ifd_name, {})
    if isinstance(table, dict):
        return table.get(tag_id, f"0x{tag_id:04X}")
    try:
        return table(tag_id).name
    except (ValueError, TypeError):
        return f"0x{tag_id:04X}"


def _read_le16(data: bytes, offset: int) -> int:
    return data[offset] | (data[offset + 1] << 8)


def _read_le32(data: bytes, offset: int) -> int:
    return (data[offset] | (data[offset + 1] << 8) |
            (data[offset + 2] << 16) | (data[offset + 3] << 24))


def _read_be32(data: bytes, offset: int) -> int:
    return (data[offset + 3] | (data[offset + 2] << 8) |
            (data[offset + 1] << 16) | (data[offset] << 24))


def _parse_tiff_structure(data: bytes, base: int, length: int) -> list[dict]:
    """解析 TIFF 内部结构，返回 IFD 子节点列表。"""
    if length < 8:
        return []

    byte_order = data[base:base + 2]
    if byte_order == b"II":
        little = True
        read16 = _read_le16
        read32 = _read_le32
    elif byte_order == b"MM":
        little = False
        read16 = _read_be16
        read32 = _read_be32
    else:
        return []

    magic = read16(data, base + 2)
    if magic != 0x002A:
        return []

    children: list[dict] = []

    # TIFF Header
    ifd0_offset = read32(data, base + 4)
    children.append({
        "marker": "",
        "marker_name": "Header",
        "offset": base,
        "length": 8,
        "description": f"TIFF {'小端' if little else '大端'}，IFD0 @ 0x{base + ifd0_offset:X}",
        "children": [],
    })

    # 解析 IFD 链
    ifd_offsets: list[tuple[str, int]] = [("IFD0", base + ifd0_offset)]
    while ifd_offsets:
        ifd_name, ifd_pos = ifd_offsets.pop(0)
        ifd_result = _parse_ifd(data, ifd_pos, base, read16, read32, ifd_name, little)
        if ifd_result is None:
            continue
        entry_count, entry_children, next_ifd = ifd_result
        # 收集子 IFD 指针
        sub_ifds: list[tuple[str, int]] = []
        for child in entry_children:
            tag_id = child.get("tag_id", 0)
            if tag_id in _IFD_NAMES:
                sub_name = _IFD_NAMES[tag_id]
                # 从原始数据中读取子 IFD 偏移
                offset_val = child.get("_offset_val", 0)
                if offset_val:
                    sub_ifds.append((sub_name, base + offset_val))
        if next_ifd != 0:
            ifd_offsets.append((f"IFD (next)", base + next_ifd))
        children.append({
            "marker": "",
            "marker_name": ifd_name,
            "offset": ifd_pos,
            "length": 2 + entry_count * 12 + 4,
            "description": f"{entry_count} 个条目",
            "children": entry_children,
        })
        ifd_offsets = sub_ifds + ifd_offsets

    return children


def _parse_ifd(data: bytes, pos: int, base: int, read16, read32, ifd_name: str, little: bool) -> tuple | None:
    """解析一个 IFD，返回 (条目数, 子条目列表, next_ifd_offset)。"""
    if pos + 2 > len(data):
        return None
    count = read16(data, pos)
    entry_size = 12
    if pos + 2 + count * entry_size + 4 > len(data):
        return None
    entries: list[dict] = []
    for i in range(count):
        ep = pos + 2 + i * entry_size
        tag_id = read16(data, ep)
        tag_type = read16(data, ep + 2)
        tag_count = read32(data, ep + 4)
        value_or_offset = read32(data, ep + 8)
        type_name = _TYPE_NAMES.get(tag_type, f"TYPE{tag_type}")
        tag_label = _ifd_tag_name(tag_id, ifd_name)

        # 判断值是内联还是偏移
        type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
        elem_size = type_sizes.get(tag_type, 1)
        total_size = elem_size * tag_count
        if total_size <= 4:
            value_preview = _read_ifd_value(data, ep + 8, tag_type, tag_count, little)
            desc = f"{type_name} ×{tag_count}"
            if value_preview:
                desc += f" = {value_preview}"
            value_children = _build_entry_children(data, ep, ep + 8, total_size, little)
        else:
            data_offset = base + value_or_offset
            value_preview = _read_ifd_value(data, data_offset, tag_type, tag_count, little)
            desc = f"{type_name} ×{tag_count} @ 0x{data_offset:X}"
            if value_preview:
                desc += f" = {value_preview}"
            value_children = _build_entry_children(data, ep, data_offset, min(total_size, len(data) - data_offset), little)

        entries.append({
            "marker": "",
            "marker_name": f"0x{tag_id:04X}",
            "offset": ep,
            "length": entry_size,
            "description": f"{tag_label}: {desc}",
            "children": value_children,
            "tag_id": tag_id,
            "_offset_val": value_or_offset if total_size > 4 else 0,
        })
    next_ifd = read32(data, pos + 2 + count * entry_size)
    return (count, entries, next_ifd)


def _read_ifd_value(data: bytes, offset: int, tag_type: int, count: int, little: bool) -> str | None:
    """读取 IFD 条目的实际值并返回可读预览。"""
    if count == 0:
        return None
    max_display = 8
    read16ler = _read_le16 if little else _read_be16
    read32ler = _read_le32 if little else _read_be32

    try:
        if tag_type == 2:  # ASCII
            raw = data[offset:offset + min(count, 128)]
            s = raw.decode("ascii", errors="replace").rstrip("\x00")
            if not s:
                return None
            if len(s) > 40:
                s = s[:40] + "…"
            return f'"{s}"'
        if tag_type in (1, 6):  # BYTE, SBYTE
            vals = [str(data[offset + j]) for j in range(min(count, max_display))]
            s = ", ".join(vals)
            if count > max_display:
                s += ", …"
            return s
        if tag_type in (3, 8):  # SHORT, SSHORT
            vals = [str(read16ler(data, offset + j * 2)) for j in range(min(count, max_display))]
            s = ", ".join(vals)
            if count > max_display:
                s += ", …"
            return s
        if tag_type in (4, 9):  # LONG, SLONG
            vals = [str(read32ler(data, offset + j * 4)) for j in range(min(count, max_display))]
            s = ", ".join(vals)
            if count > max_display:
                s += ", …"
            return s
        if tag_type in (5, 10):  # RATIONAL, SRATIONAL
            vals = []
            for j in range(min(count, max_display)):
                num = read32ler(data, offset + j * 8)
                den = read32ler(data, offset + j * 8 + 4)
                if den != 0:
                    vals.append(f"{num/den:.2f}")
                else:
                    vals.append(f"{num}/0")
            s = ", ".join(vals)
            if count > max_display:
                s += ", …"
            return s
        if tag_type == 7:  # UNDEFINED
            raw = data[offset:offset + min(count, 16)]
            return raw.hex(" ").upper()
    except (IndexError, UnicodeDecodeError):
        pass
    return None


def _build_entry_children(data: bytes, entry_pos: int, value_pos: int,
                          value_len: int, little: bool) -> list[dict]:
    """为 IFD 条目构建 标签/值 子节点。"""
    children: list[dict] = []
    tag_bytes = data[entry_pos:entry_pos + 8]
    children.append({
        "marker": "",
        "marker_name": "Tag",
        "offset": entry_pos,
        "length": 8,
        "description": _hexdump_compact(tag_bytes),
        "children": [],
    })
    display_len = min(value_len, 32)
    value_bytes = data[value_pos:value_pos + display_len]
    desc = _hexdump_compact(value_bytes)
    if value_len > 32:
        desc += " …"
    children.append({
        "marker": "",
        "marker_name": "Value",
        "offset": value_pos,
        "length": value_len,
        "description": desc,
        "children": [],
    })
    return children


def _hexdump_compact(raw: bytes) -> str:
    """紧凑十六进制 dump，每行 8 字节。"""
    lines: list[str] = []
    for i in range(0, len(raw), 8):
        chunk = raw[i:i + 8]
        hex_part = chunk.hex(" ").upper()
        # 补齐8字节长度
        hex_part = hex_part.ljust(23)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{hex_part} |{ascii_part}|")
    return "\n".join(lines)


def _build_raw_data_child(data: bytes, start: int, length: int, _desc: str) -> list[dict]:
    """为无内部结构的段创建 Data 子节点（hex dump）。"""
    display_len = min(length, 64)
    raw_bytes = data[start:start + display_len]
    d = _hexdump_compact(raw_bytes)
    if length > 64:
        d += " …"
    return [{
        "marker": "",
        "marker_name": "Data",
        "offset": start,
        "length": length,
        "description": d,
        "children": [],
    }]
