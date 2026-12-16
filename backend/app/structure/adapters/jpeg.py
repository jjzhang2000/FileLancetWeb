"""JPEG 结构适配器：解析段结构，EXIF 段复用 TIFF/IFD 适配器展开嵌套。"""

from pathlib import Path

from app.services import bytes_view
from app.structure.adapters import tiff
from app.structure.model import NodeKind, StructureNode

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

# DQT 采样精度
_DQT_PRECISIONS = {0: "8-bit", 1: "16-bit"}

# 段内原始数据的 hexdump 预览上限
_RAW_PREVIEW_LIMIT = 64


def _marker_name(marker: int) -> str:
    return _MARKER_NAMES.get(marker, f"0x{marker:02X}")


def build_structure(path: Path) -> StructureNode:
    """解析 JPEG 文件，返回以段列表为子节点的结构根。"""
    with bytes_view.mapped(path) as data:
        size = len(data)
        segments = parse(data)
    return StructureNode(
        kind=NodeKind.TREE,
        name="JPEG",
        offset=0,
        length=size,
        description=f"{len(segments)} 个段",
        children=segments,
    )


def parse(data) -> list[StructureNode]:
    """解析字节序列中的 JPEG 段结构，返回段节点列表。"""
    size = len(data)
    segments: list[StructureNode] = []
    pos = 0

    # SOI
    if size < 2 or data[0] != 0xFF or data[1] != 0xD8:
        return []
    segments.append(StructureNode(
        kind=NodeKind.TREE,
        name="SOI",
        label="FF D8",
        offset=0,
        length=2,
        description="文件起始标记",
    ))
    pos = 2

    while pos < size - 1:
        # 跳到下一个标记起点，避免逐字节扫描整个压缩数据
        marker_pos = data.find(b"\xff", pos, size - 1)
        if marker_pos == -1:
            break
        pos = marker_pos

        marker = data[pos + 1]

        # 跳过填充的 0xFF 字节
        if marker == 0xFF:
            pos += 1
            continue

        # RST 标记 (0xD0-0xD7)，无长度字段
        if 0xD0 <= marker <= 0xD7:
            segments.append(StructureNode(
                kind=NodeKind.TREE,
                name=_marker_name(marker),
                label=f"FF {marker:02X}",
                offset=pos,
                length=2,
                description="重启标记",
            ))
            pos += 2
            continue

        # EOI
        if marker == 0xD9:
            segments.append(StructureNode(
                kind=NodeKind.TREE,
                name="EOI",
                label="FF D9",
                offset=pos,
                length=2,
                description="文件结束标记",
            ))
            break

        # 检查是否有足够数据读取长度
        if pos + 4 > size:
            break

        seg_length = _read_be16(data, pos + 2)

        # SOS (0xDA): 扫描数据直到下一个非 RST 标记
        if marker == 0xDA:
            sos, scan_pos = _build_sos(data, pos, seg_length, size)
            segments.append(sos)
            pos = scan_pos
            continue

        # 普通段
        if seg_length < 2 or pos + 2 + seg_length > size:
            pos += 2
            continue

        segments.append(_build_segment(data, pos, marker, seg_length))
        pos += 2 + seg_length

    return segments


def _build_sos(data, pos: int, seg_length: int, size: int) -> tuple[StructureNode, int]:
    """构建 SOS 段节点：头部与压缩数据作为字节子节点，并返回扫描结束位置。"""
    data_start = pos + 2 + seg_length
    scan_pos = _sos_end(data, data_start, size)
    compressed_len = scan_pos - data_start

    children: list[StructureNode] = []
    if seg_length >= 2 and data_start <= size:
        num_components = data[pos + 4]  # SOS 头部第 5 字节 = 颜色组件数
        children.append(StructureNode(
            kind=NodeKind.BYTES,
            name="Header",
            offset=pos + 2,
            length=seg_length,
            description=f"SOS 头部 ({num_components} 个颜色组件)",
        ))
    children.append(StructureNode(
        kind=NodeKind.BYTES,
        name="Data",
        offset=data_start,
        length=compressed_len,
        description=f"压缩图像数据 ({compressed_len} bytes)",
    ))

    return StructureNode(
        kind=NodeKind.TREE,
        name="SOS",
        label=f"FF {0xDA:02X}",
        offset=pos,
        length=seg_length + compressed_len + 2,
        description="扫描数据开始",
        children=children,
    ), scan_pos


def _sos_end(data, start: int, size: int) -> int:
    """从 start 起扫描到下一个非 RST 标记，返回该标记位置。"""
    pos = start
    end = size - 1
    while pos < end:
        idx = data.find(b"\xff", pos, end)
        if idx == -1:
            return end
        nxt = data[idx + 1]
        # 0x00 为字节填充，RST 标记紧随数据，均不结束扫描
        if nxt != 0x00 and not 0xD0 <= nxt <= 0xD7:
            return idx
        pos = idx + 2
    return pos


def _build_segment(data, pos: int, marker: int, seg_length: int) -> StructureNode:
    """构建普通段节点，按需附加字节子节点或嵌套 TIFF 结构。"""
    desc = ""
    children: list[StructureNode] = []
    payload_start = pos + 4
    payload_len = seg_length - 2

    if 0xE0 <= marker <= 0xEF:
        desc = _APP_DESCRIPTIONS.get(marker, "")
        if marker == 0xE0 and payload_len >= 5:
            if data[payload_start:payload_start + 5] == b"JFIF\x00":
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
                children = tiff.build(data, payload_start + 6, payload_len - 6)
            elif ident == b"http:/":
                desc = "XMP 扩展数据"
        # 未特殊处理的 APP 段：追加原始数据子节点
        if not children:
            children = _raw_data_children(data, payload_start, payload_len)
    elif marker == 0xDB:  # DQT
        desc = _parse_dqt_detail(data, payload_start, payload_len)
        children = _raw_data_children(data, payload_start, payload_len)
    elif marker == 0xFE:  # COM
        comment = data[payload_start:payload_start + min(payload_len, 80)]
        desc = comment.decode("ascii", errors="replace").rstrip("\x00") or "注释"
        children = _raw_data_children(data, payload_start, payload_len)
    elif marker == 0xDD:  # DRI
        if payload_len >= 2:
            desc = f"重启间隔: {_read_be16(data, payload_start)} MCU"
        children = _raw_data_children(data, payload_start, payload_len)
    elif payload_len > 0:
        # 其他有 payload 但无特殊结构的段：显示 hex
        children = _raw_data_children(data, payload_start, payload_len)

    return StructureNode(
        kind=NodeKind.TREE,
        name=_marker_name(marker),
        label=f"FF {marker:02X}",
        offset=pos,
        length=seg_length + 2,
        description=desc,
        children=children,
    )


def _raw_data_children(data, start: int, length: int) -> list[StructureNode]:
    """为无内部结构的段创建 Data 字节子节点。"""
    return [StructureNode(
        kind=NodeKind.BYTES,
        name="Data",
        offset=start,
        length=length,
        preview=bytes_view.format_range(data, start, length, _RAW_PREVIEW_LIMIT),
    )]


def _parse_dqt_detail(data, start: int, length: int) -> str:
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


def _read_be16(data, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]
