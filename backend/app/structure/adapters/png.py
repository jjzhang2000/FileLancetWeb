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

import zlib
from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common, tiff
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    PREVIEW_MAX_BYTES,
    VALUE_MAX_BYTES,
    LazyStructureError,
    ProbeDeadline,
    u16be as _read_be16,
    u32be as _read_be32,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "PNG 规范 (W3C)": "PNG specification (W3C)",
    "灰度": "Grayscale",
    "真彩色": "Truecolor",
    "索引色": "Indexed color",
    "灰度 + Alpha": "Grayscale + alpha",
    "真彩色 + Alpha": "Truecolor + alpha",
    "颜色类型 {}": "Color type {}",
    "自适应滤波": "Adaptive filtering",
    "无隔行": "No interlace",
    "Adam7 隔行": "Adam7 interlaced",
    "隔行方式 {}": "Interlace method {}",
    "感知": "Perceptual",
    "相对色度": "Relative colorimetric",
    "饱和": "Saturation",
    "绝对色度": "Absolute colorimetric",
    "渲染意图 {}": "Rendering intent {}",
    "文本块缺少关键字分隔符": "Text chunk has no keyword separator",
    "压缩文本块为空": "Compressed text chunk is empty",
    "未知压缩方法 {}": "Unknown compression method {}",
    "压缩文本无法解压": "Compressed text cannot be inflated",
    "iTXt 头部被截断": "iTXt header is truncated",
    "iTXt 缺少语言标签结束符": "iTXt is missing a language tag terminator",
    "iTXt 缺少译名结束符": "iTXt is missing a translated keyword terminator",
    " · CRC 校验值缺失": " · CRC value missing",
    " · CRC 错误": " · CRC mismatch",
    "宽度": "Width",
    "高度": "Height",
    "位深": "Bit depth",
    "{} 位": "{} bit",
    "颜色类型": "Color type",
    "压缩方式": "Compression",
    "方法 {}": "Method {}",
    "滤波方式": "Filter",
    "隔行方式": "Interlace",
    "方式 {}": "Method {}",
    "类型 {}": "Type {}",
    "伽马 {}": "Gamma {}",
    "白点 ({}, {}) · 8 项色度坐标": "White point ({}, {}) · 8 chromaticity values",
    "配置 {} · 压缩剖面": "Profile {} · compressed profile",
    "ICC 色彩配置": "ICC color profile",
    "像素/米": "pixels/meter",
    "未知单位": "unknown unit",
    # eXIf / tRNS / sBIT / bKGD / gAMA / cHRM / pHYs 字段
    "EXIF 元数据": "EXIF metadata",
    "EXIF 元数据（TIFF 头无效）": "EXIF metadata (invalid TIFF header)",
    "{} 项调色板 Alpha": "{} palette alpha entries",
    "Alpha {}": "Alpha {}",
    "透明灰度": "Transparent gray level",
    "透明灰度 {}": "Transparent gray level {}",
    "透明色 {}": "Transparent color {}",
    "透明 红": "Transparent red",
    "透明 绿": "Transparent green",
    "透明 蓝": "Transparent blue",
    "tRNS 长度不足（{} B）": "tRNS is too short ({} B)",
    "颜色类型 {} 不适用 tRNS": "Color type {} does not use tRNS",
    "有效位 灰度": "Significant gray bits",
    "有效位 红": "Significant red bits",
    "有效位 绿": "Significant green bits",
    "有效位 蓝": "Significant blue bits",
    "有效位 Alpha": "Significant alpha bits",
    "背景索引": "Background index",
    "背景灰度": "Background gray level",
    "背景 红": "Background red",
    "背景 绿": "Background green",
    "背景 蓝": "Background blue",
    "建议背景色 {}": "Suggested background {}",
    "{} 位 → {} 级": "{} bit → {} levels",
    "伽马值": "Gamma value",
    "白点 x": "White point x",
    "白点 y": "White point y",
    "红 x": "Red x",
    "红 y": "Red y",
    "绿 x": "Green x",
    "绿 y": "Green y",
    "蓝 x": "Blue x",
    "蓝 y": "Blue y",
    "X 轴像素密度": "Horizontal pixel density",
    "Y 轴像素密度": "Vertical pixel density",
    "单位": "Unit",
    "{} dpi": "{} dpi",
    "gAMA 长度不足（{} B）": "gAMA is too short ({} B)",
    "cHRM 长度不足（{} B）": "cHRM is too short ({} B)",
    "pHYs 长度不足（{} B）": "pHYs is too short ({} B)",
    "bKGD 长度不足（{} B）": "bKGD is too short ({} B)",
    "sBIT 长度不足（{} B）": "sBIT is too short ({} B)",
    "颜色类型 {} 不适用 sBIT": "Color type {} does not use sBIT",
    "颜色类型 {} 不适用 bKGD": "Color type {} does not use bKGD",
    "剩余 {} B 不足一个块头（已截断）": (
        "Remaining {} B is shorter than a chunk header (truncated)"
    ),
    " · 块长越界（剩余 {} B），已截断": (
        " · Chunk length overruns the file ({} B left), truncated"
    ),
    "{} 种颜色": "{} colors",
    "调色板长度 {} B 不是 3 的倍数": (
        "Palette length {} B is not a multiple of 3"
    ),
    "图像数据结束": "End of image data",
    "{} 个块，共 {} B（块过多，已停止聚合）": (
        "{} chunks, {} B total (too many chunks, aggregation stopped)"
    ),
    "{} 个块聚合，共 {} B": "{} chunks aggregated, {} B total",
    "89 50 4E 47 0D 0A 1A 0A · PNG 文件签名": (
        "89 50 4E 47 0D 0A 1A 0A · PNG file signature"
    ),
    "不是有效的 PNG 文件（文件签名不符）": (
        "Not a valid PNG file (signature mismatch)"
    ),
    "文件为空，无法解析 PNG 结构": "File is empty; PNG structure cannot be parsed",
})

PNG_REFERENCES = (
    StructureReference(
        label="PNG 规范 (W3C)",
        label_en="PNG specification (W3C)",
        url="https://www.w3.org/TR/png-3/",
    ),
    StructureReference(
        label="ISO/IEC 15948", url="https://www.iso.org/standard/29581.html"
    ),
)

SIGNATURE = b"\x89PNG\r\n\x1a\n"
SIGNATURE_LEN = len(SIGNATURE)

# IHDR 颜色类型
_COLOR_TYPES: dict[int, object] = {
    0: _M("灰度"),
    2: _M("真彩色"),
    3: _M("索引色"),
    4: _M("灰度 + Alpha"),
    6: _M("真彩色 + Alpha"),
}

# IHDR 压缩方式 / 滤波方式（PNG 只定义了 0）
_COMPRESSIONS: dict[int, str] = {0: "deflate"}
_FILTERS: dict[int, object] = {0: _M("自适应滤波")}
_INTERLACE: dict[int, object] = {0: _M("无隔行"), 1: _M("Adam7 隔行")}

# sRGB 渲染意图
_SRGB_INTENTS: dict[int, object] = {
    0: _M("感知"),
    1: _M("相对色度"),
    2: _M("饱和"),
    3: _M("绝对色度"),
}

_TEXT_CHUNKS = frozenset({b"tEXt", b"zTXt", b"iTXt"})

# 参与 CRC 校验的块数据上限：更大的块跳过校验，避免首屏为单个大块算整块 CRC
_CRC_CHECK_MAX_BYTES = 256 * 1024


class PngStructureError(LazyStructureError):
    """PNG 结构无法解析（不是 PNG、格式错误或路径不存在）。"""


def _chunk_name(ctype: bytes) -> str:
    """块类型名：四个 ASCII 字母原样显示，其余按十六进制列出。"""
    if len(ctype) == 4 and all(65 <= b <= 90 or 97 <= b <= 122 for b in ctype):
        return ctype.decode("ascii")
    return ctype.hex().upper()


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
        return "", "", _M("文本块缺少关键字分隔符")
    keyword = body[:split].decode("latin-1").strip()
    rest = body[split + 1:]

    if ctype == b"tEXt":
        return keyword, rest.decode("latin-1"), None

    if ctype == b"zTXt":
        if not rest:
            return keyword, "", _M("压缩文本块为空")
        if rest[0] != 0:
            return keyword, "", _M("未知压缩方法 {}", rest[0])
        raw = _inflate(rest[1:], limit)
        if raw is None:
            return keyword, "", _M("压缩文本无法解压")
        return keyword, raw.decode("latin-1"), None

    # iTXt：压缩标志 + 压缩方法 + 语言标签 + 译名 + 正文
    if len(rest) < 2:
        return keyword, "", _M("iTXt 头部被截断")
    compressed, method = rest[0], rest[1]
    tail = rest[2:]
    lang_end = tail.find(b"\x00")
    if lang_end < 0:
        return keyword, "", _M("iTXt 缺少语言标签结束符")
    tail = tail[lang_end + 1:]
    trans_end = tail.find(b"\x00")
    if trans_end < 0:
        return keyword, "", _M("iTXt 缺少译名结束符")
    raw = tail[trans_end + 1:]
    if compressed:
        if method != 0:
            return keyword, "", _M("未知压缩方法 {}", method)
        raw = _inflate(raw, limit)
        if raw is None:
            return keyword, "", _M("压缩文本无法解压")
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
        return _M(" · CRC 校验值缺失"), True
    if payload > _CRC_CHECK_MAX_BYTES or ctx["deadline"].due():
        return "", False
    stored = _read_be32(data, data_end)
    actual = zlib.crc32(bytes(data[type_start:data_end])) & 0xFFFFFFFF
    return (_M(" · CRC 错误") if actual != stored else "", False)


def _ihdr_fields(data, start: int, payload: int) -> tuple[list[dict], object]:
    """IHDR 的字段描述符与一行摘要。"""
    fields: list[dict] = []
    parts: list[object] = []

    if payload >= 8:
        width = _read_be32(data, start)
        height = _read_be32(data, start + 4)
        parts.append(f"{width} × {height} px")
    else:
        width = height = 0

    specs: list[tuple[object, int, int, object]] = []
    if payload >= 8:
        specs.append((_M("宽度"), 0, 4, f"{width} px"))
        specs.append((_M("高度"), 4, 4, f"{height} px"))
    if payload >= 13:
        depth = data[start + 8]
        color = data[start + 9]
        compression = data[start + 10]
        filter_method = data[start + 11]
        interlace = data[start + 12]
        parts.append(_M("{} 位", depth))
        parts.append(_COLOR_TYPES.get(color, _M("颜色类型 {}", color)))
        parts.append(_INTERLACE.get(interlace, _M("隔行方式 {}", interlace)))
        specs.extend((
            (_M("位深"), 8, 1, _M("{} 位", depth)),
            (_M("颜色类型"), 9, 1, _COLOR_TYPES.get(color, _M("类型 {}", color))),
            (
                _M("压缩方式"),
                10,
                1,
                _COMPRESSIONS.get(compression, _M("方法 {}", compression)),
            ),
            (
                _M("滤波方式"),
                11,
                1,
                _FILTERS.get(filter_method, _M("方法 {}", filter_method)),
            ),
            (_M("隔行方式"), 12, 1, _INTERLACE.get(interlace, _M("方式 {}", interlace))),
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
    return fields, i18n.join(" · ", *parts)


def _describe_chunk(data, name: str, start: int, payload: int) -> object:
    """已知辅助块的文字说明；未知块返回空串（由调用方补长度）。"""
    if name == "tIME" and payload >= 7:
        return (
            f"{_read_be16(data, start):04d}-{data[start + 2]:02d}-{data[start + 3]:02d} "
            f"{data[start + 4]:02d}:{data[start + 5]:02d}:{data[start + 6]:02d}"
        )
    if name == "gAMA" and payload >= 4:
        return _M("伽马 {}", f"{_read_be32(data, start) / 100000:.5f}")
    if name == "cHRM" and payload >= 32:
        white_x = _read_be32(data, start) / 100000
        white_y = _read_be32(data, start + 4) / 100000
        return _M(
            "白点 ({}, {}) · 8 项色度坐标",
            f"{white_x:.4f}",
            f"{white_y:.4f}",
        )
    if name == "iCCP":
        window = bytes(data[start:start + min(payload, 256)])
        split = window.find(b"\x00")
        if split > 0:
            profile = window[:split].decode("latin-1")
            return _M("配置 {} · 压缩剖面", profile)
        return _M("ICC 色彩配置")
    if name == "sRGB" and payload >= 1:
        return _SRGB_INTENTS.get(data[start], _M("渲染意图 {}", data[start]))
    if name == "pHYs" and payload >= 9:
        unit = _M("像素/米") if data[start + 8] == 1 else _M("未知单位")
        return f"{_read_be32(data, start)} × {_read_be32(data, start + 4)} " + unit
    return ""


# ---------------------------------------------------------------------------
# 辅助块字段：tRNS / sBIT / bKGD / gAMA / cHRM / pHYs
# ---------------------------------------------------------------------------


def _ihdr_params(data, size: int) -> dict:
    """读 IHDR 的颜色类型与位深（IHDR 必须是首块）；缺失时颜色类型为 -1。"""
    info = {"color": -1, "depth": 0}
    head = SIGNATURE_LEN + 8
    if size >= head + 13 and bytes(
        data[SIGNATURE_LEN + 4:SIGNATURE_LEN + 8]
    ) == b"IHDR":
        info["depth"] = data[head + 8]
        info["color"] = data[head + 9]
    return info


def _plte_entry(data, size: int, index: int) -> str:
    """在 IHDR 之后、IDAT 之前找 PLTE，取第 index 个颜色（#RRGGBB）；否则空串。"""
    pos = SIGNATURE_LEN
    for _ in range(64):
        if pos + 8 > size:
            return ""
        length = _read_be32(data, pos)
        ctype = bytes(data[pos + 4:pos + 8])
        data_start = pos + 8
        if ctype == b"PLTE":
            offset = data_start + index * 3
            if index >= 0 and offset + 3 <= min(data_start + length, size):
                return (
                    f"#{data[offset]:02X}{data[offset + 1]:02X}{data[offset + 2]:02X}"
                )
            return ""
        if ctype in (b"IDAT", b"IEND"):
            return ""
        pos = data_start + length + 4
    return ""


def _trns_fields(data, start: int, payload: int, header: dict):
    """tRNS：索引色给逐项 Alpha，灰度/真彩给透明色（16 位样本）。"""
    fields: list[dict] = []
    color = header["color"]
    parts: list[object] = []
    if color == 3:
        parts.append(_M("{} 项调色板 Alpha", payload))
        for index in range(min(payload, 256)):
            alpha = data[start + index]
            text = f"{alpha} / 255"
            swatch = _plte_entry(data, len(data), index)
            if swatch:
                text += f" · {swatch}"
            fields.append(
                lazy_common.field_descriptor(
                    data, _M("Alpha {}", index), start + index, 1, text
                )
            )
        return fields, i18n.join(" · ", *parts)
    if color == 0:
        if payload >= 2:
            gray = _read_be16(data, start)
            parts.append(_M("透明灰度 {}", gray))
            fields.append(
                lazy_common.field_descriptor(
                    data, _M("透明灰度"), start, 2, f"{gray}"
                )
            )
        else:
            parts.append(_M("tRNS 长度不足（{} B）", payload))
    elif color == 2:
        if payload >= 6:
            red = _read_be16(data, start)
            green = _read_be16(data, start + 2)
            blue = _read_be16(data, start + 4)
            parts.append(
                _M("透明色 {}", f"#{red:04X}{green:04X}{blue:04X}")
            )
            for label, offset in (
                (_M("透明 红"), 0),
                (_M("透明 绿"), 2),
                (_M("透明 蓝"), 4),
            ):
                value = _read_be16(data, start + offset)
                fields.append(
                    lazy_common.field_descriptor(
                        data, label, start + offset, 2, f"{value}"
                    )
                )
        else:
            parts.append(_M("tRNS 长度不足（{} B）", payload))
    else:
        parts.append(_M("颜色类型 {} 不适用 tRNS", color))
    return fields, i18n.join(" · ", *parts)


_SBIT_CHANNELS: dict[int, tuple[object, ...]] = {
    0: (_M("有效位 灰度"),),
    2: (_M("有效位 红"), _M("有效位 绿"), _M("有效位 蓝")),
    3: (_M("有效位 红"), _M("有效位 绿"), _M("有效位 蓝")),
    4: (_M("有效位 灰度"), _M("有效位 Alpha")),
    6: (_M("有效位 红"), _M("有效位 绿"), _M("有效位 蓝"), _M("有效位 Alpha")),
}


def _sbit_fields(data, start: int, payload: int, header: dict):
    """sBIT：每通道 1 字节有效位数。"""
    channels = _SBIT_CHANNELS.get(header["color"], ())
    fields: list[dict] = []
    parts: list[object] = []
    for index, label in enumerate(channels):
        if index >= payload:
            parts.append(_M("sBIT 长度不足（{} B）", payload))
            break
        bits = data[start + index]
        levels = 1 << min(bits, 16) if bits else 1
        text = _M("{} 位 → {} 级", bits, f"{levels:,}")
        fields.append(
            lazy_common.field_descriptor(data, label, start + index, 1, text)
        )
        parts.append(text)
    if not channels:
        parts.append(_M("颜色类型 {} 不适用 sBIT", header["color"]))
    return fields, i18n.join(" · ", *parts)


def _bkgd_fields(data, start: int, payload: int, header: dict):
    """bKGD：索引 1 B / 灰度 2 B / 真彩 6 B（每通道 16 位）。"""
    fields: list[dict] = []
    color = header["color"]
    if color == 3:
        if payload >= 1:
            index = data[start]
            swatch = _plte_entry(data, len(data), index)
            text = f"{index}" + (f" · {swatch}" if swatch else "")
            fields.append(
                lazy_common.field_descriptor(
                    data, _M("背景索引"), start, 1, text
                )
            )
            return fields, _M("建议背景色 {}", text)
        return fields, _M("bKGD 长度不足（{} B）", payload)
    if color in (0, 4):
        if payload >= 2:
            gray = _read_be16(data, start)
            fields.append(
                lazy_common.field_descriptor(
                    data, _M("背景灰度"), start, 2, f"{gray}"
                )
            )
            return fields, _M("建议背景色 {}", f"{gray}")
        return fields, _M("bKGD 长度不足（{} B）", payload)
    if color in (2, 6):
        if payload >= 6:
            red = _read_be16(data, start)
            green = _read_be16(data, start + 2)
            blue = _read_be16(data, start + 4)
            for label, offset in (
                (_M("背景 红"), 0),
                (_M("背景 绿"), 2),
                (_M("背景 蓝"), 4),
            ):
                value = _read_be16(data, start + offset)
                fields.append(
                    lazy_common.field_descriptor(
                        data, label, start + offset, 2, f"{value}"
                    )
                )
            return fields, _M(
                "建议背景色 {}", f"#{red:04X}{green:04X}{blue:04X}"
            )
        return fields, _M("bKGD 长度不足（{} B）", payload)
    return fields, _M("颜色类型 {} 不适用 bKGD", color)


def _gama_fields(data, start: int, payload: int, _header: dict):
    if payload < 4:
        return [], _M("gAMA 长度不足（{} B）", payload)
    gamma = _read_be32(data, start) / 100000
    return [
        lazy_common.field_descriptor(
            data, _M("伽马值"), start, 4, f"{gamma:.5f}"
        )
    ], ""


_CHRM_FIELDS: tuple[tuple[object, int], ...] = (
    (_M("白点 x"), 0),
    (_M("白点 y"), 4),
    (_M("红 x"), 8),
    (_M("红 y"), 12),
    (_M("绿 x"), 16),
    (_M("绿 y"), 20),
    (_M("蓝 x"), 24),
    (_M("蓝 y"), 28),
)


def _chrm_fields(data, start: int, payload: int, _header: dict):
    """cHRM：白点与三原色的 x/y 色度坐标（各为 u32 定点 / 100000）。"""
    fields: list[dict] = []
    for label, offset in _CHRM_FIELDS:
        if offset + 4 > payload:
            return fields, _M("cHRM 长度不足（{} B）", payload)
        value = _read_be32(data, start + offset) / 100000
        fields.append(
            lazy_common.field_descriptor(
                data, label, start + offset, 4, f"{value:.4f}"
            )
        )
    return fields, ""


def _phys_fields(data, start: int, payload: int, _header: dict):
    """pHYs：X/Y 像素密度与单位（1 = 像素/米，0 = 未知比例）。"""
    if payload < 9:
        return [], _M("pHYs 长度不足（{} B）", payload)
    x = _read_be32(data, start)
    y = _read_be32(data, start + 4)
    unit = data[start + 8]
    unit_text = _M("像素/米") if unit == 1 else _M("未知单位")
    fields = [
        lazy_common.field_descriptor(
            data,
            _M("X 轴像素密度"),
            start,
            4,
            _M("{} dpi", f"{x * 0.0254:.1f}") if unit == 1 else f"{x}",
        ),
        lazy_common.field_descriptor(
            data,
            _M("Y 轴像素密度"),
            start + 4,
            4,
            _M("{} dpi", f"{y * 0.0254:.1f}") if unit == 1 else f"{y}",
        ),
        lazy_common.field_descriptor(
            data, _M("单位"), start + 8, 1, unit_text
        ),
    ]
    return fields, ""


_AUX_FIELD_BUILDERS = {
    "tRNS": _trns_fields,
    "sBIT": _sbit_fields,
    "bKGD": _bkgd_fields,
    "gAMA": _gama_fields,
    "cHRM": _chrm_fields,
    "pHYs": _phys_fields,
}


def _aux_chunk(
    data,
    name: str,
    pos: int,
    data_start: int,
    payload: int,
    next_pos: int,
    truncated: bool,
    crc_note: object,
) -> dict | None:
    """已知辅助块 → 字段节点；无法解析时返回 None（退回 Data/CRC 字节节点）。"""
    builder = _AUX_FIELD_BUILDERS.get(name)
    if builder is None:
        return None
    fields, detail = builder(data, data_start, payload, _ihdr_params(data, len(data)))
    if not fields:
        return None
    desc = i18n.join(" · ", detail, f"{payload} B")
    return {
        "type": "chunk",
        "label": name,
        "start": pos,
        "end": next_pos,
        "description": desc + crc_note,
        "container": True,
        "has_children": True,
        "truncated": truncated,
        "child": ("fields", fields),
    }


def _chunk_descriptor(ctx: dict, pos: int) -> tuple[dict, int, bool]:
    """解析 pos 处的块：返回 (描述符, 下一个块位置, 是否终止迭代)。"""
    data, size = ctx["data"], ctx["size"]

    if pos + 8 > size:
        return {
            "type": "chunk",
            "label": "Trailing",
            "start": pos,
            "end": size,
            "description": _M(
                "剩余 {} B 不足一个块头（已截断）", size - pos
            ),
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
        crc_note = _M(" · 块长越界（剩余 {} B），已截断", size - data_start)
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
            desc = _M("{} 种颜色", entries)
        else:
            desc = _M("调色板长度 {} B 不是 3 的倍数", payload)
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
            "description": _M("图像数据结束") + crc_note,
            "truncated": truncated,
            "value": ("hex", pos, next_pos),
        }, next_pos, True

    if name == "eXIf":
        tctx = tiff.context(data, data_start, payload)
        if tctx is not None:
            return {
                "type": "chunk",
                "label": name,
                "start": pos,
                "end": next_pos,
                "description": i18n.join(
                    " · ", _M("EXIF 元数据"), f"{payload} B"
                ) + crc_note,
                "container": True,
                "has_children": True,
                "truncated": truncated,
                "child": ("tiff", tctx),
            }, next_pos, overrun
        # TIFF 头无效：保留字节节点，只把原因写进描述
        return {
            "type": "chunk",
            "label": name,
            "start": pos,
            "end": next_pos,
            "description": i18n.join(
                " · ", _M("EXIF 元数据（TIFF 头无效）"), f"{payload} B"
            ) + crc_note,
            "truncated": True,
            "value": ("hex", pos, next_pos),
        }, next_pos, overrun

    aux = _aux_chunk(
        data, name, pos, data_start, payload, next_pos, truncated, crc_note
    )
    if aux is not None:
        return aux, next_pos, overrun

    detail = _describe_chunk(data, name, data_start, payload)
    desc = i18n.join(" · ", detail, f"{payload} B")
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
                "description": _M(
                    "{} 个块，共 {} B（块过多，已停止聚合）", len(chunks), total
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
        "description": _M("{} 个块聚合，共 {} B", len(chunks), total),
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
        "description": _M("89 50 4E 47 0D 0A 1A 0A · PNG 文件签名"),
        "value": ("hex", 0, min(SIGNATURE_LEN, size)),
    }

    pos = SIGNATURE_LEN
    while pos < size:
        desc, pos, stop = _chunk_descriptor(ctx, pos)
        yield desc
        if stop:
            return


def _chunk_children(data_start: int, data_end: int, crc_end: int):
    if data_end > data_start:
        yield lazy_common.data_descriptor("Data", data_start, data_end)
    if crc_end > data_end:
        yield lazy_common.data_descriptor("CRC", data_end, crc_end, node_type="crc")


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
    # eXIf 展开出的 TIFF 节点：交给 TIFF 适配器（它自带 ctx 与 child 规格）
    if desc.get("ctx") is not None:
        return tiff.children(desc)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    data = ctx["data"]
    if kind == "fields":
        return iter(child[1])
    if kind == "palette":
        return lazy_common.palette_descriptors(data, child[1], child[2])
    if kind == "idat":
        return _idat_chunk_descriptors(child[1])
    if kind == "chunk":
        return _chunk_children(child[1], child[2], child[3])
    if kind == "tiff":
        return tiff.iter_children(child[1])
    return iter(())


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """取目标节点的完整值：文本块按块内格式解析，字节区间按 hexdump。"""
    if spec[0] == "png_text":
        _, start, end, ctype = spec
        _, text, error = _parse_text(data, start, end, ctype)
        if error:
            return str(error), False
        return lazy_common.value_text(text)
    if spec[0] == "tag":
        return tiff.format_entry_value(
            data, spec[1], spec[2], spec[3], spec[4], spec[5]
        )
    return lazy_common.resolve_value(data, spec)


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < SIGNATURE_LEN or bytes(data[:SIGNATURE_LEN]) != SIGNATURE:
        raise PngStructureError(_M("不是有效的 PNG 文件（文件签名不符）"))
    return {"data": data, "size": size, "deadline": deadline}


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）PNG 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=PngStructureError,
        format="png",
        references=PNG_REFERENCES,
        empty_message=_M("文件为空，无法解析 PNG 结构"),
        ctx_factory=_context,
        children=_children,
        resolve=_resolve_value,
    )
