"""JPEG 结构适配器：按路径展开段与扫描，每次只返回一层子项。

和 ``json_tree`` 同一套契约：mmap 只读映射 + 字节级扫描，一次只返回目标节点
的一层直接子项，子项只带名称、类型、值预览与字节区间；展开时再按路径取下一
层，段内字节按需取值（hexdump 或注释文本）。EXIF 段复用 TIFF 适配器展开 IFD，
所有读取都夹在 APP1 段边界内。

容错约定（不再出现 Python 越界异常）：

- 段头不足、段长非法、段长超出文件末尾时，节点照常产出并带 ``truncated`` 标记；
- 内容不是 JPEG（缺少 SOI）时抛 ``JpegStructureError``，由路由转成可读的 400；
- 单个扫描段跳过大小时受探测预算约束，超时则该段长度未知（显示「—」）。
"""

from __future__ import annotations

from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common, tiff
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    ScanTimeout,
    u16be as _read_be16,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "JFIF 格式标识": "JFIF format identifier",
    "EXIF 元数据": "EXIF metadata",
    "EXIF 元数据（TIFF 头无效）": "EXIF metadata (invalid TIFF header)",
    "ICC 色彩配置 / FPXR": "ICC color profile / FPXR",
    "Adobe 版权信息": "Adobe copyright info",
    "XMP 扩展数据": "XMP extension data",
    "FF D8 · 文件起始标记": "FF D8 · Start of image",
    "FF D9 · 文件结束标记": "FF D9 · End of image",
    "FF {:02X} · 临时标记": "FF {:02X} · Temporary marker",
    "FF {:02X} · 重启标记": "FF {:02X} · Restart marker",
    "FF {:02X} · 段头被截断": "FF {:02X} · Segment header truncated",
    "FF {:02X} · 段长非法（{}），已跳过": (
        "FF {:02X} · Invalid segment length ({}), skipped"
    ),
    "FF DA · 压缩数据过大，长度未计算": (
        "FF DA · Compressed data too large; length not computed"
    ),
    "FF DA · 扫描数据（{} B）": "FF DA · Scan data ({} B)",
    "{} 张量化表": "quantization tables: {}",
    "量化表": "Quantization table",
    "{} 量化表": "{} quantization table",
    "表 {}": "Table {}",
    "霍夫曼表": "Huffman table",
    "{} 张霍夫曼表": "Huffman tables: {}",
    "DC 表": "DC table",
    "AC 表": "AC table",
    "表类别 {}": "Table class {}",
    "表类别": "Table class",
    "表编号": "Table ID",
    "码字总数": "Symbol count",
    "精度": "Precision",
    "高度": "Height",
    "宽度": "Width",
    "分量数": "Components",
    "{} 个分量": "{} components",
    "{} 位": "{} bit",
    "分量 {}": "Component {}",
    "采样 {}×{} · 量化表 {}": "sampling {}×{} · quant table {}",
    "JFIF 版本": "JFIF version",
    "密度单位": "Density unit",
    "无单位（仅纵横比）": "No unit (aspect ratio only)",
    "X 密度": "X density",
    "Y 密度": "Y density",
    "缩略图尺寸": "Thumbnail size",
    "{} × {} px": "{} × {} px",
    "{} × {} dpi": "{} × {} dpi",
    "{} × {} dpcm": "{} × {} dpcm",
    "帧头长度不足，无法解析": "Frame header is too short to parse",
    "注释: {}": "Comment: {}",
    "注释": "Comment",
    "重启间隔 {} MCU": "Restart interval {} MCU",
    "SOS 头部（{} 个颜色分量）": "SOS header ({} color components)",
    "压缩图像数据（{} B）": "Compressed image data ({} B)",
    "不是有效的 JPEG 文件（缺少 SOI 标记）": (
        "Not a valid JPEG file (SOI marker missing)"
    ),
    "文件为空，无法解析 JPEG 结构": "File is empty; JPEG structure cannot be parsed",
})

JPEG_REFERENCES = (
    StructureReference(label="JFIF v1.02", url="https://www.w3.org/Graphics/JPEG/jfif3.pdf"),
    StructureReference(label="ITU-T T.81", url="https://www.itu.int/rec/T-REC-T.81"),
    StructureReference(
        label="EXIF 2.3",
        url="https://www.cipa.jp/std/documents/e/DC-008-2012_E.pdf",
    ),
)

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
_APP_DESCRIPTIONS: dict[int, object] = {
    0xE0: _M("JFIF 格式标识"),
    0xE1: _M("EXIF 元数据"),
    0xE2: _M("ICC 色彩配置 / FPXR"),
    0xE3: "Photoshop IRB",
    0xEB: "Adobe XMP",
    0xEC: "Adobe Photoshop",
    0xED: "Photoshop 3D / IPTC",
    0xEE: _M("Adobe 版权信息"),
}

# DQT 采样精度
_DQT_PRECISIONS = {0: "8-bit", 1: "16-bit"}

# DQT 每张表的数据字节数：8-bit 为 64，16-bit 为 128
_DQT_PAYLOAD_BYTES = {0: 64, 1: 128}

class JpegStructureError(LazyStructureError):
    """JPEG 结构无法解析（不是 JPEG、格式错误或路径不存在）。"""


def _marker_name(marker: int) -> str:
    return _MARKER_NAMES.get(marker, f"0x{marker:02X}")


# ---------------------------------------------------------------------------
# 段扫描
# ---------------------------------------------------------------------------


def _scan_end(ctx: dict, start: int) -> int:
    """从 start 起扫描熵编码数据，返回下一个非 RST/填充标记的位置。

    找不到结束标记时返回文件末尾（不为截断文件少算最后一个字节）；
    超过单次探测预算时抛 ``ScanTimeout``，由调用方把长度标为未知。
    """
    data, size, deadline = ctx["data"], ctx["size"], ctx["deadline"]
    pos = start
    steps = 0
    while pos < size:
        idx = data.find(b"\xff", pos, size)
        if idx == -1 or idx + 1 >= size:
            return size
        nxt = data[idx + 1]
        # 0x00 为字节填充，RST 标记紧随数据，均不结束扫描
        if nxt != 0x00 and not 0xD0 <= nxt <= 0xD7:
            return idx
        pos = idx + 2
        steps += 1
        if steps & 0xFFF == 0 and deadline.due():
            raise ScanTimeout
    return size


def _iter_segments(ctx: dict):
    """惰性枚举 JPEG 段：每产出一段时才计算该段结束位置。"""
    data, size = ctx["data"], ctx["size"]
    yield {
        "type": "segment",
        "label": "SOI",
        "start": 0,
        "end": 2,
        "description": _M("FF D8 · 文件起始标记"),
        "value": ("hex", 0, 2),
    }

    pos = 2
    while pos < size - 1:
        marker_pos = data.find(b"\xff", pos, size - 1)
        if marker_pos == -1:
            return
        marker = data[marker_pos + 1]

        # 跳过填充的 0xFF 字节
        if marker == 0xFF:
            pos = marker_pos + 1
            continue

        # TEM 与 RST 均无长度字段
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            name = _marker_name(marker)
            note = (
                _M("FF {:02X} · 临时标记", marker)
                if marker == 0x01
                else _M("FF {:02X} · 重启标记", marker)
            )
            end = min(marker_pos + 2, size)
            yield {
                "type": "segment",
                "label": name,
                "start": marker_pos,
                "end": end,
                "description": note,
                "value": ("hex", marker_pos, end),
            }
            pos = end
            continue

        # EOI
        if marker == 0xD9:
            end = min(marker_pos + 2, size)
            yield {
                "type": "segment",
                "label": "EOI",
                "start": marker_pos,
                "end": end,
                "description": _M("FF D9 · 文件结束标记"),
                "value": ("hex", marker_pos, end),
            }
            return

        # 长度字段不完整：文件在段头处结束
        if marker_pos + 4 > size:
            yield {
                "type": "segment",
                "label": _marker_name(marker),
                "start": marker_pos,
                "end": size,
                "description": _M("FF {:02X} · 段头被截断", marker),
                "truncated": True,
                "value": ("hex", marker_pos, size),
            }
            return

        seg_length = _read_be16(data, marker_pos + 2)
        if seg_length < 2:
            end = min(marker_pos + 2, size)
            yield {
                "type": "segment",
                "label": _marker_name(marker),
                "start": marker_pos,
                "end": end,
                "description": _M(
                    "FF {:02X} · 段长非法（{}），已跳过", marker, seg_length
                ),
                "truncated": True,
                "value": ("hex", marker_pos, end),
            }
            pos = end
            continue

        payload_start = marker_pos + 4
        declared_end = marker_pos + 2 + seg_length
        payload_end = min(declared_end, size)
        truncated = declared_end > size

        # SOS：头部之后是熵编码数据，需要扫描到下一个非 RST 标记
        if marker == 0xDA:
            header_len = max(0, payload_end - payload_start)
            try:
                scan_end = size if truncated else _scan_end(ctx, payload_end)
            except ScanTimeout:
                yield {
                    "type": "segment",
                    "label": "SOS",
                    "start": marker_pos,
                    "end": payload_end,
                    "description": _M("FF DA · 压缩数据过大，长度未计算"),
                    "container": True,
                    "has_children": header_len > 0,
                    "truncated": True,
                    "child": ("sos", payload_start, header_len, payload_end, 0),
                }
                return
            data_len = max(0, scan_end - payload_end)
            yield {
                "type": "segment",
                "label": "SOS",
                "start": marker_pos,
                "end": max(scan_end, payload_end),
                "description": _M("FF DA · 扫描数据（{} B）", data_len),
                "container": True,
                "has_children": header_len > 0 or data_len > 0,
                "truncated": truncated,
                "child": ("sos", payload_start, header_len, payload_end, data_len),
            }
            pos = max(scan_end, payload_end)
            continue

        yield _segment_descriptor(
            ctx, marker_pos, marker, payload_start, payload_end, truncated
        )
        pos = payload_end


def _segment_descriptor(
    ctx: dict,
    marker_pos: int,
    marker: int,
    payload_start: int,
    payload_end: int,
    truncated: bool,
) -> dict:
    """普通段（APPn / DQT / DHT / SOF / COM / DRI 等）的描述符。"""
    data = ctx["data"]
    payload_len = max(0, payload_end - payload_start)
    desc: object = ""
    child: tuple | None = None
    has_children = False
    value: tuple | None = None
    cut = truncated

    if 0xE0 <= marker <= 0xEF:
        desc = _APP_DESCRIPTIONS.get(marker, "")
        if (
            marker == 0xE0
            and payload_len >= 8
            and data[payload_start:payload_start + 5] == b"JFIF\x00"
        ):
            fields, summary = _jfif_fields(data, payload_start, payload_len)
            desc = summary or _M("JFIF 格式标识")
            if fields:
                child = ("fields", fields)
                has_children = True
        elif marker == 0xE1 and payload_len >= 6:
            ident = data[payload_start:payload_start + 6]
            if ident == b"Exif\x00\x00":
                tctx = tiff.context(data, payload_start + 6, payload_len - 6)
                if tctx is None:
                    desc = _M("EXIF 元数据（TIFF 头无效）")
                else:
                    desc = _M("EXIF 元数据")
                    child = ("tiff", tctx)
                    has_children = True
            elif ident == b"http:/":
                desc = _M("XMP 扩展数据")
                # XMP 是已知的 XML 文本资源：显式声明预览类型，不做内容嗅探
                child = (
                    "raw",
                    payload_start,
                    payload_end,
                    "text",
                    "application/xml",
                )
                has_children = True
        if child is None and payload_len > 0:
            child = ("raw", payload_start, payload_end)
            has_children = True
    elif marker in _FRAME_MARKERS:  # SOF0/1/2/…：帧头字段
        fields, summary = _sof_fields(data, payload_start, payload_len)
        desc = summary
        cut = cut or payload_len < 6
        if fields:
            child = ("fields", fields)
            has_children = True
        elif payload_len > 0:
            child = ("raw", payload_start, payload_end)
            has_children = True
    elif marker == 0xDB:  # DQT
        tables = _dqt_tables(data, payload_start, payload_len)
        desc = _M("{} 张量化表", len(tables)) if tables else _M("量化表")
        if tables:
            child = ("tables", tables)
            has_children = True
    elif marker == 0xC4:  # DHT
        tables = _dht_tables(data, payload_start, payload_len)
        desc = _M("{} 张霍夫曼表", len(tables)) if tables else _M("霍夫曼表")
        if tables:
            child = ("dhtables", tables)
            has_children = True
        elif payload_len > 0:
            child = ("raw", payload_start, payload_end)
            has_children = True
    elif marker == 0xFE:  # COM
        text = lazy_common.decode(
            data,
            payload_start,
            min(payload_end, payload_start + lazy_common.PREVIEW_MAX_BYTES),
        ).rstrip("\x00")
        shown, cut = lazy_common.preview(text) if text else ("", False)
        desc = _M("注释: {}", shown) if shown else _M("注释")
        value = ("text", payload_start, payload_end)
    elif marker == 0xDD:  # DRI
        if payload_len >= 2:
            desc = _M("重启间隔 {} MCU", _read_be16(data, payload_start))
        child = ("raw", payload_start, payload_end)
        has_children = True
    elif payload_len > 0:
        child = ("raw", payload_start, payload_end)
        has_children = True

    head = f"FF {marker:02X}"
    return {
        "type": "segment",
        "label": _marker_name(marker),
        "start": marker_pos,
        "end": payload_end,
        "description": (head + " · " + desc) if desc else head,
        "container": has_children,
        "has_children": has_children,
        "truncated": cut,
        "child": child,
        "value": value,
    }


def _dqt_tables(data, start: int, length: int) -> list[dict]:
    """按真实精度切分量化表：8-bit 表 65 字节，16-bit 表 129 字节。"""
    tables: list[dict] = []
    pos = start
    end = start + length
    while pos < end:
        precision = (data[pos] >> 4) & 0x0F
        table_id = data[pos] & 0x0F
        body = _DQT_PAYLOAD_BYTES.get(precision)
        if body is None or pos + 1 + body > end:
            # 精度未知或表不完整：不构造半个表
            break
        tables.append({
            "type": "table",
            "label": _M("表 {}", table_id),
            "start": pos,
            "end": pos + 1 + body,
            "description": _M("{} 量化表", _DQT_PRECISIONS[precision]),
            "container": True,
            "has_children": True,
            "child": ("raw", pos + 1, pos + 1 + body),
        })
        pos += 1 + body
    return tables


# ---------------------------------------------------------------------------
# 帧头（SOFn）/ 霍夫曼表（DHT）/ JFIF 的字段级解析
# ---------------------------------------------------------------------------

# 帧头标记：除 DHT(0xC4)、JPG(0xC8)、DAC(0xCC) 之外的 0xC0–0xCF
_FRAME_MARKERS = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)

# JFIF 密度单位
_JFIF_UNITS: dict[int, object] = {
    0: _M("无单位（仅纵横比）"),
    1: "dpi",
    2: "dpcm",
}


def _sof_fields(data, start: int, payload: int):
    """SOF 帧头：精度 / 高 / 宽 / 分量数 / 每分量的采样与量化表。"""
    fields: list[dict] = []
    parts: list[object] = []
    if payload < 6:
        return fields, _M("帧头长度不足，无法解析")
    precision = data[start]
    height = _read_be16(data, start + 1)
    width = _read_be16(data, start + 3)
    count = data[start + 5]
    parts.extend((
        f"{width} × {height} px",
        _M("{} 位", precision),
        _M("{} 个分量", count),
    ))
    fields.extend((
        lazy_common.field_descriptor(data, _M("精度"), start, 1, _M("{} 位", precision)),
        lazy_common.field_descriptor(data, _M("高度"), start + 1, 2, f"{height} px"),
        lazy_common.field_descriptor(data, _M("宽度"), start + 3, 2, f"{width} px"),
        lazy_common.field_descriptor(data, _M("分量数"), start + 5, 1, f"{count}"),
    ))
    cursor = start + 6
    for index in range(count):
        pos = cursor + index * 3
        if pos + 3 > start + payload:
            parts.append(_M("帧头长度不足，无法解析"))
            break
        component = data[pos]
        sampling = data[pos + 1]
        table = data[pos + 2]
        fields.append(
            lazy_common.field_descriptor(
                data,
                _M("分量 {}", component),
                pos,
                3,
                _M("采样 {}×{} · 量化表 {}", sampling >> 4, sampling & 0x0F, table),
            )
        )
    return fields, i18n.join(" · ", *parts)


def _jfif_fields(data, start: int, payload: int):
    """APP0 JFIF：版本、密度单位、X/Y 密度与缩略图尺寸。"""
    fields: list[dict] = []
    parts: list[object] = []
    if payload >= 7:
        version = f"{data[start + 5]}.{data[start + 6]:02d}"
        parts.append(f"JFIF v{version}")
        fields.append(
            lazy_common.field_descriptor(
                data, _M("JFIF 版本"), start + 5, 2, version
            )
        )
    if payload >= 12:
        unit = data[start + 7]
        x_density = _read_be16(data, start + 8)
        y_density = _read_be16(data, start + 10)
        unit_text = _JFIF_UNITS.get(unit, f"{unit}")
        fields.append(
            lazy_common.field_descriptor(
                data, _M("密度单位"), start + 7, 1, unit_text
            )
        )
        if unit in (1, 2):
            template = "{} × {} dpi" if unit == 1 else "{} × {} dpcm"
            parts.append(_M(template, x_density, y_density))
        else:
            parts.append(f"{x_density} × {y_density}")
        density_text = (
            f"{x_density} {unit_text}" if unit in (1, 2) else f"{x_density}"
        )
        fields.append(
            lazy_common.field_descriptor(
                data, _M("X 密度"), start + 8, 2, density_text
            )
        )
        fields.append(
            lazy_common.field_descriptor(
                data, _M("Y 密度"), start + 10, 2, density_text
            )
        )
    if payload >= 14:
        thumb_w = data[start + 12]
        thumb_h = data[start + 13]
        parts.append(_M("{} × {} px", thumb_w, thumb_h))
        fields.append(
            lazy_common.field_descriptor(
                data,
                _M("缩略图尺寸"),
                start + 12,
                2,
                _M("{} × {} px", thumb_w, thumb_h),
            )
        )
    return fields, i18n.join(" · ", *parts)


def _dht_tables(data, start: int, length: int) -> list[dict]:
    """按真实长度切分霍夫曼表：1B 类别/编号 + 16B 码数 + 符号表。"""
    tables: list[dict] = []
    pos = start
    end = start + length
    while pos + 17 <= end:
        info = data[pos]
        klass = info >> 4
        table_id = info & 0x0F
        symbols = sum(data[pos + 1:pos + 17])
        table_end = pos + 17 + symbols
        tables.append({
            "start": pos,
            "end": min(table_end, end),
            "class": klass,
            "id": table_id,
            "symbols": symbols,
            "truncated": table_end > end,
        })
        pos = table_end
        if len(tables) >= 64:
            break
    return tables


def _dht_table_descriptors(tables: list[dict]):
    for table in tables:
        klass_text = (
            _M("DC 表")
            if table["class"] == 0
            else _M("AC 表")
            if table["class"] == 1
            else _M("表类别 {}", table["class"])
        )
        yield {
            "type": "table",
            "label": _M("表 {}", table["id"]),
            "start": table["start"],
            "end": table["end"],
            "description": i18n.join(
                " · ", klass_text, _M("码字总数") + f": {table['symbols']}"
            ),
            "container": not table["truncated"],
            "has_children": not table["truncated"],
            "truncated": table["truncated"],
            "child": ("dht-fields", table) if not table["truncated"] else None,
        }


def _dht_field_descriptors(data, table: dict):
    """单张霍夫曼表的字段：类别、编号与码字总数。"""
    klass_text = _M("DC 表") if table["class"] == 0 else _M("AC 表")
    yield lazy_common.field_descriptor(
        data, _M("表类别"), table["start"], 1, klass_text
    )
    yield lazy_common.field_descriptor(
        data, _M("表编号"), table["start"], 1, f"{table['id']}"
    )
    yield lazy_common.field_descriptor(
        data, _M("码字总数"), table["start"] + 1, 16, f"{table['symbols']}"
    )


# ---------------------------------------------------------------------------
# 子项枚举
# ---------------------------------------------------------------------------


def _raw_descriptors(start: int, end: int, preview: str = "", mime: str = ""):
    yield lazy_common.data_descriptor(
        "Data", start, end, preview=preview, mime=mime
    )


def _sos_descriptors(
    data, header_start: int, header_len: int, data_start: int, data_len: int
):
    if header_len > 0:
        components = data[header_start] if header_len >= 1 else 0
        yield lazy_common.data_descriptor(
            "Header",
            header_start,
            header_start + header_len,
            _M("SOS 头部（{} 个颜色分量）", components),
        )
    if data_len > 0:
        yield lazy_common.data_descriptor(
            "Data",
            data_start,
            data_start + data_len,
            _M("压缩图像数据（{} B）", data_len),
        )


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _iter_segments(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    data = ctx["data"]
    if kind == "raw":
        return _raw_descriptors(*child[1:])
    if kind == "fields":
        return iter(child[1])
    if kind == "sos":
        return _sos_descriptors(data, child[1], child[2], child[3], child[4])
    if kind == "tables":
        return iter(child[1])
    if kind == "dhtables":
        return _dht_table_descriptors(child[1])
    if kind == "dht-fields":
        return _dht_field_descriptors(data, child[1])
    if kind == "tiff":
        return tiff.iter_children(child[1])
    if kind in ("ifd", "entry"):
        # TIFF 内部节点交给 TIFF 适配器展开
        return tiff.children(desc)
    return iter(())


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """取目标节点的完整值：条目值按标签类型格式化，字节区间按 hexdump。"""
    if spec[0] == "tag":
        return tiff.format_entry_value(
            data, spec[1], spec[2], spec[3], spec[4], spec[5]
        )
    return lazy_common.resolve_value(data, spec)


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < 2 or data[0] != 0xFF or data[1] != 0xD8:
        raise JpegStructureError(_M("不是有效的 JPEG 文件（缺少 SOI 标记）"))
    return {"data": data, "size": size, "deadline": deadline}


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）JPEG 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=JpegStructureError,
        format="jpeg",
        references=JPEG_REFERENCES,
        empty_message=_M("文件为空，无法解析 JPEG 结构"),
        ctx_factory=_context,
        children=_children,
        resolve=_resolve_value,
    )
