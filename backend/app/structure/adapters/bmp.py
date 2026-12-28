"""BMP 结构适配器：按路径展开文件头、DIB 头、调色板与像素数据。

和 ``png`` / ``gif`` 同一套契约：mmap 只读映射 + 头部字段解析，一次只返回目标
节点的一层直接子项；子项只带名称、类型、值预览与字节区间，展开时再按路径取
下一层，字段与调色板项按需取值（hexdump），像素数据只给偏移与大小。

层级：

- 根 → File Header（BITMAPFILEHEADER）+ DIB Header + [Bit Masks] +
  [Color Table] + Pixel Data + [Trailing]；
- File Header → 类型、文件大小、两个保留字段、像素数据偏移；
- DIB Header → 头长度与版本名、宽高、位深、压缩方式、图像大小、分辨率、
  调色板项数等字段（BITMAPCOREHEADER / BITMAPINFOHEADER / V2~V5 各自补齐）；
- Color Table → 颜色项（每项 3 或 4 字节，显示 #RRGGBB）；
- Bit Masks → BI_BITFIELDS / BI_ALPHABITFIELDS 的 R/G/B/A 掩码与位移；
- Pixel Data → 数据节点，只给偏移与大小，内容由节点框按需读 Hex。

容错约定（不出现 Python 越界异常）：

- 文件头 / DIB 头被截断、DIB 头长度非法、像素偏移越界、声明大小与文件不符时
  照常产出节点并标 truncated，描述里给出可读原因；
- 内容不是 BMP（签名不是 ``BM``）时抛 ``BmpStructureError``，由路由转成可读的 400；
- 调色板项数与像素数据区间都夹在文件范围内，不越界读取。
"""

from __future__ import annotations

from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    field_descriptor as _field,
    i32le as _read_i32,
    u16le as _read_le16,
    u32le as _read_le32,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "BMP 结构（Microsoft）": "BMP structure (Microsoft)",
    "BMP 变体测试集": "BMP variant test suite",
    "BITMAPCOREHEADER（OS/2 1.x）": "BITMAPCOREHEADER (OS/2 1.x)",
    "OS22XBITMAPHEADER（OS/2 2.x 短版）": "OS22XBITMAPHEADER (OS/2 2.x short)",
    "OS22XBITMAPHEADER（OS/2 2.x）": "OS22XBITMAPHEADER (OS/2 2.x)",
    "DIB 头": "DIB header",
    "{} B 头": "{} B header",
    "BI_RGB · 无压缩": "BI_RGB · uncompressed",
    "BI_RLE8 · 8 位 RLE": "BI_RLE8 · 8-bit RLE",
    "BI_RLE4 · 4 位 RLE": "BI_RLE4 · 4-bit RLE",
    "BI_BITFIELDS · 位域压缩": "BI_BITFIELDS · bitfields",
    "BI_JPEG · 内嵌 JPEG": "BI_JPEG · embedded JPEG",
    "BI_PNG · 内嵌 PNG": "BI_PNG · embedded PNG",
    "BI_ALPHABITFIELDS · 带 Alpha 的位域": "BI_ALPHABITFIELDS · bitfields with alpha",
    "1 位 · 2 色调色板": "1 bit · 2-color palette",
    "4 位 · 16 色调色板": "4 bit · 16-color palette",
    "8 位 · 256 色调色板": "8 bit · 256-color palette",
    "16 位 · 高彩色": "16 bit · high color",
    "24 位 · 真彩色": "24 bit · truecolor",
    "32 位 · 真彩色 + Alpha": "32 bit · truecolor + alpha",
    "{} 位": "{} bit",
    "压缩方式 {}（未知）": "Compression {} (unknown)",
    "校准 RGB（LCS_CALIBRATED_RGB）": "Calibrated RGB (LCS_CALIBRATED_RGB)",
    "sRGB（LCS_sRGB）": "sRGB (LCS_sRGB)",
    "Windows 色彩空间（LCS_WINDOWS_COLOR_SPACE）": (
        "Windows color space (LCS_WINDOWS_COLOR_SPACE)"
    ),
    "Macintosh（PROFILE_LINKED）": "Macintosh (PROFILE_LINKED)",
    "未使用": "Unused",
    "{} · 位移 {} · {} 位": "{} · shift {} · {} bits",
    "BM · Windows 位图": "BM · Windows bitmap",
    "0（未声明，按文件实际大小处理）": "0 (undeclared; using the actual file size)",
    "{:,} B（与文件实际大小 {:,} B 不一致）": (
        "{:,} B (differs from the actual file size {:,} B)"
    ),
    "0x{:X}（{:,}）": "0x{:X} ({:,})",
    "文件头被截断（只有 {} B，应为 14 B）": (
        "File header is truncated ({} B, expected 14 B)"
    ),
    "DIB 头长度字段被截断": "DIB header length field is truncated",
    "DIB 头长度 {} 非法，无法继续解析": (
        "DIB header length {} is invalid; cannot continue"
    ),
    "宽度": "Width",
    "高度": "Height",
    "面数": "Planes",
    "位深": "Bit depth",
    "压缩方式": "Compression",
    "图像大小": "Image size",
    "水平分辨率": "Horizontal resolution",
    "垂直分辨率": "Vertical resolution",
    "调色板项数": "Palette entries",
    "重要颜色数": "Important colors",
    "色彩空间": "Color space",
    "Gamma 红": "Gamma red",
    "Gamma 绿": "Gamma green",
    "Gamma 蓝": "Gamma blue",
    "红端点 X": "Red endpoint X",
    "红端点 Y": "Red endpoint Y",
    "红端点 Z": "Red endpoint Z",
    "绿端点 X": "Green endpoint X",
    "绿端点 Y": "Green endpoint Y",
    "绿端点 Z": "Green endpoint Z",
    "蓝端点 X": "Blue endpoint X",
    "蓝端点 Y": "Blue endpoint Y",
    "蓝端点 Z": "Blue endpoint Z",
    "内嵌 JPEG（可在节点框预览）": "Embedded JPEG (preview in the node panel)",
    "内嵌 PNG（可在节点框预览）": "Embedded PNG (preview in the node panel)",
    "渲染意图": "Rendering intent",
    "ICC 配置文件": "ICC profile",
    "{} px · 自上而下": "{} px · top-down",
    "0（未声明）": "0 (undeclared)",
    "{} 像素/米": "{} pixels/meter",
    "0（按位深推断）": "0 (inferred from bit depth)",
    "0（全部重要）": "0 (all important)",
    "偏移 {} · {} B": "offset {} · {} B",
    "无": "None",
    "DIB 头声明 {} B，超出文件末尾（剩余 {} B）": (
        "DIB header declares {} B, past end of file ({} B left)"
    ),
    "数据偏移 0x{:X} 越界，已按调色板之后解析": (
        "Data offset 0x{:X} is out of range; parsed after the palette"
    ),
    "（": " (",
    "）": ")",
    "位域掩码被截断": "Bit field masks are truncated",
    "{} 种颜色 · 每项 {} B": "{} colors · {} B each",
    "（声明 {} 项，文件内不足）": " (declared {} entries, not enough data in file)",
    "未知位深": "Unknown bit depth",
    "行 {} B 对齐": "rows aligned to {} B",
    "按 {} × {} 应为 {} B": "For {} × {}, expected {} B",
    "像素数据缺失（已截断）": "Pixel data is missing (truncated)",
    "声明大小之外的追加数据（可能为 ICC / 附加信息）": (
        "Extra data beyond the declared size (possibly ICC or additional info)"
    ),
    "颜色 {}": "Color {}",
    "掩码被截断": "Mask is truncated",
    "不是有效的 BMP 文件（文件签名不是 BM）": (
        "Not a valid BMP file (signature is not BM)"
    ),
    "按需展开": "Expand on demand",
    "文件为空，无法解析 BMP 结构": "File is empty; BMP structure cannot be parsed",
})

BMP_REFERENCES = (
    StructureReference(
        label="BMP 结构（Microsoft）",
        label_en="BMP structure (Microsoft)",
        url="https://learn.microsoft.com/windows/win32/gdi/bitmap-storage",
    ),
    StructureReference(
        label="BMP 变体测试集",
        label_en="BMP variant test suite",
        url="https://entropymine.com/jason/bmpsuite/",
    ),
)

SIGNATURE = b"BM"
SIGNATURE_LEN = len(SIGNATURE)

# BITMAPFILEHEADER 固定 14 字节
FILE_HEADER_SIZE = 14

_ROOT_TYPE = "bmp"
_ROOT_LABEL = "BMP"

# DIB 头长度 → 版本名（BMP 只有这几种常见取值）
_DIB_HEADERS: dict[int, object] = {
    12: _M("BITMAPCOREHEADER（OS/2 1.x）"),
    16: _M("OS22XBITMAPHEADER（OS/2 2.x 短版）"),
    40: "BITMAPINFOHEADER",
    52: "BITMAPV2INFOHEADER",
    56: "BITMAPV3INFOHEADER",
    64: _M("OS22XBITMAPHEADER（OS/2 2.x）"),
    108: "BITMAPV4HEADER",
    124: "BITMAPV5HEADER",
}

# biCompression
_COMPRESSIONS: dict[int, object] = {
    0: _M("BI_RGB · 无压缩"),
    1: _M("BI_RLE8 · 8 位 RLE"),
    2: _M("BI_RLE4 · 4 位 RLE"),
    3: _M("BI_BITFIELDS · 位域压缩"),
    4: _M("BI_JPEG · 内嵌 JPEG"),
    5: _M("BI_PNG · 内嵌 PNG"),
    6: _M("BI_ALPHABITFIELDS · 带 Alpha 的位域"),
    11: "BI_CMYK · CMYK",
    12: "BI_CMYKRLE8 · CMYK RLE8",
    13: "BI_CMYKRLE4 · CMYK RLE4",
}

# 位深 → 像素格式说明
_BIT_DEPTHS: dict[int, object] = {
    1: _M("1 位 · 2 色调色板"),
    4: _M("4 位 · 16 色调色板"),
    8: _M("8 位 · 256 色调色板"),
    16: _M("16 位 · 高彩色"),
    24: _M("24 位 · 真彩色"),
    32: _M("32 位 · 真彩色 + Alpha"),
}

# V4 / V5 头的色彩空间标识（其它取值按十六进制原样给出）
_COLOR_SPACES: dict[int, object] = {
    0: _M("校准 RGB（LCS_CALIBRATED_RGB）"),
    0x73524742: _M("sRGB（LCS_sRGB）"),
    0x57696E20: _M("Windows 色彩空间（LCS_WINDOWS_COLOR_SPACE）"),
    0x4D424544: _M("Macintosh（PROFILE_LINKED）"),
}

# DIB 头长度的合理上限：超过即视为非法，不再按字段解析
_MAX_DIB_SIZE = 4096

# V4/V5 的 CIEXYZ 端点字段（相对 DIB 头起点的偏移，每项 s15Fixed16）
_CIEXYZ_FIELDS: tuple[tuple[object, int], ...] = (
    (_M("红端点 X"), 60),
    (_M("红端点 Y"), 64),
    (_M("红端点 Z"), 68),
    (_M("绿端点 X"), 72),
    (_M("绿端点 Y"), 76),
    (_M("绿端点 Z"), 80),
    (_M("蓝端点 X"), 84),
    (_M("蓝端点 Y"), 88),
    (_M("蓝端点 Z"), 92),
)


class BmpStructureError(LazyStructureError):
    """BMP 结构无法解析（不是 BMP、格式错误或路径不存在）。"""


def _mask_text(value: int) -> object:
    """掩码的可读说明：十六进制值 + 位移 + 位宽。"""
    if value == 0:
        return _M("未使用")
    shift = (value & -value).bit_length() - 1
    return _M(
        "{} · 位移 {} · {} 位",
        f"0x{value:08X}",
        shift,
        bin(value).count("1"),
    )


def _bit_depth_text(bit_count: int) -> object:
    return _BIT_DEPTHS.get(bit_count, _M("{} 位", bit_count))


def _compression_text(compression: int) -> object:
    return _COMPRESSIONS.get(compression, _M("压缩方式 {}（未知）", compression))


# ---------------------------------------------------------------------------
# 布局：一次算出各段区间与字段
# ---------------------------------------------------------------------------


def _layout(ctx: dict) -> dict:
    """解析文件头与 DIB 头，返回各段区间、字段与截断说明（结果按请求缓存）。"""
    cached = ctx.get("layout")
    if cached is not None:
        return cached

    data, size = ctx["data"], ctx["size"]
    lay: dict = {
        "size": size,
        "truncated": False,
        "summary": "",
        "header": {"start": 0, "end": min(FILE_HEADER_SIZE, size), "fields": [], "note": ""},
        "dib": None,
        "masks": None,
        "palette": None,
        "pixel": None,
        "trailing": None,
    }
    ctx["layout"] = lay
    fields: list[dict] = lay["header"]["fields"]

    if size >= 2:
        fields.append(_field(data, "Type", 0, 2, _M("BM · Windows 位图")))
    declared = 0
    if size >= 6:
        declared = _read_le32(data, 2)
        if declared == 0:
            note = _M("0（未声明，按文件实际大小处理）")
        elif declared != size:
            note = _M("{:,} B（与文件实际大小 {:,} B 不一致）", declared, size)
        else:
            note = f"{declared:,} B"
        fields.append(_field(data, "File Size", 2, 4, note))
    if size >= 8:
        fields.append(_field(data, "Reserved 1", 6, 2, f"0x{_read_le16(data, 6):04X}"))
    if size >= 10:
        fields.append(_field(data, "Reserved 2", 8, 2, f"0x{_read_le16(data, 8):04X}"))
    offset_bits = 0
    if size >= FILE_HEADER_SIZE:
        offset_bits = _read_le32(data, 10)
        fields.append(
            _field(
                data, "Data Offset", 10, 4, _M("0x{:X}（{:,}）", offset_bits, offset_bits)
            )
        )

    if size < FILE_HEADER_SIZE:
        lay["truncated"] = True
        lay["header"]["note"] = _M("文件头被截断（只有 {} B，应为 14 B）", size)
        return lay

    dib_pos = FILE_HEADER_SIZE
    if size < dib_pos + 4:
        lay["truncated"] = True
        lay["dib"] = {
            "start": dib_pos,
            "end": size,
            "fields": [],
            "note": _M("DIB 头长度字段被截断"),
        }
        return lay

    dib_size = _read_le32(data, dib_pos)
    if dib_size < 12 or dib_size > _MAX_DIB_SIZE:
        # 头长度非法：无法定位后续区段，只给可读的截断节点
        lay["truncated"] = True
        lay["dib"] = {
            "start": dib_pos,
            "end": size,
            "fields": [],
            "note": _M("DIB 头长度 {} 非法，无法继续解析", dib_size),
        }
        return lay

    declared_dib_end = dib_pos + dib_size
    dib_end = min(declared_dib_end, size)
    truncated = declared_dib_end > size
    dib_fields: list[dict] = []
    name = _DIB_HEADERS.get(dib_size, _M("{} B 头", dib_size))

    width = height = 0
    bit_count = compression = clr_used = 0
    avail = dib_end - dib_pos

    dib_fields.append(
        _field(data, "Header Size", dib_pos, 4, i18n.join(" · ", f"{dib_size} B", name))
    )

    if dib_size == 12:
        if avail >= 8:
            width = _read_le16(data, dib_pos + 4)
            height = _read_le16(data, dib_pos + 6)
            dib_fields.append(_field(data, _M("宽度"), dib_pos + 4, 2, f"{width} px"))
            dib_fields.append(_field(data, _M("高度"), dib_pos + 6, 2, f"{height} px"))
        if avail >= 12:
            planes = _read_le16(data, dib_pos + 8)
            bit_count = _read_le16(data, dib_pos + 10)
            dib_fields.append(_field(data, _M("面数"), dib_pos + 8, 2, f"{planes}"))
            dib_fields.append(
                _field(data, _M("位深"), dib_pos + 10, 2, _bit_depth_text(bit_count))
            )
    elif dib_size >= 40:
        if avail >= 8:
            width = _read_i32(data, dib_pos + 4)
            height = _read_i32(data, dib_pos + 8)
            height_note = (
                _M("{} px · 自上而下", abs(height))
                if height < 0
                else f"{height} px"
            )
            dib_fields.append(_field(data, _M("宽度"), dib_pos + 4, 4, f"{width} px"))
            dib_fields.append(_field(data, _M("高度"), dib_pos + 8, 4, height_note))
        if avail >= 16:
            planes = _read_le16(data, dib_pos + 12)
            bit_count = _read_le16(data, dib_pos + 14)
            dib_fields.append(_field(data, _M("面数"), dib_pos + 12, 2, f"{planes}"))
            dib_fields.append(
                _field(data, _M("位深"), dib_pos + 14, 2, _bit_depth_text(bit_count))
            )
        if avail >= 20:
            compression = _read_le32(data, dib_pos + 16)
            dib_fields.append(
                _field(
                    data, _M("压缩方式"), dib_pos + 16, 4,
                    _compression_text(compression),
                )
            )
        if avail >= 24:
            image_size = _read_le32(data, dib_pos + 20)
            dib_fields.append(
                _field(
                    data, _M("图像大小"), dib_pos + 20, 4,
                    f"{image_size:,} B" if image_size else _M("0（未声明）"),
                )
            )
        if avail >= 32:
            xppm = _read_i32(data, dib_pos + 24)
            yppm = _read_i32(data, dib_pos + 28)
            dib_fields.append(
                _field(data, _M("水平分辨率"), dib_pos + 24, 4, _M("{} 像素/米", xppm))
            )
            dib_fields.append(
                _field(data, _M("垂直分辨率"), dib_pos + 28, 4, _M("{} 像素/米", yppm))
            )
        if avail >= 40:
            clr_used = _read_le32(data, dib_pos + 32)
            clr_important = _read_le32(data, dib_pos + 36)
            dib_fields.append(
                _field(
                    data, _M("调色板项数"), dib_pos + 32, 4,
                    f"{clr_used:,}" if clr_used else _M("0（按位深推断）"),
                )
            )
            dib_fields.append(
                _field(
                    data, _M("重要颜色数"), dib_pos + 36, 4,
                    f"{clr_important:,}" if clr_important else _M("0（全部重要）"),
                )
            )
    else:
        # OS/2 的 16 / 64 字节头：字段顺序与 40 字节头前段一致
        if avail >= 12:
            width = _read_le32(data, dib_pos + 4)
            height = _read_le32(data, dib_pos + 8)
            dib_fields.append(_field(data, _M("宽度"), dib_pos + 4, 4, f"{width} px"))
            dib_fields.append(_field(data, _M("高度"), dib_pos + 8, 4, f"{height} px"))
        if avail >= 16:
            planes = _read_le16(data, dib_pos + 12)
            bit_count = _read_le16(data, dib_pos + 14)
            dib_fields.append(_field(data, _M("面数"), dib_pos + 12, 2, f"{planes}"))
            dib_fields.append(
                _field(data, _M("位深"), dib_pos + 14, 2, _bit_depth_text(bit_count))
            )
        if avail >= 20:
            compression = _read_le32(data, dib_pos + 16)
            dib_fields.append(
                _field(
                    data, _M("压缩方式"), dib_pos + 16, 4,
                    _compression_text(compression),
                )
            )

    # V2 / V3 的掩码在头内；V1 的掩码紧随头之后
    masks: list[tuple[str, int, int]] = []
    if dib_size >= 52 and avail >= 52:
        masks = [
            ("Red Mask", dib_pos + 40, 4),
            ("Green Mask", dib_pos + 44, 4),
            ("Blue Mask", dib_pos + 48, 4),
        ]
        if dib_size >= 56 and avail >= 56:
            masks.append(("Alpha Mask", dib_pos + 52, 4))
    mask_extra = 0
    if dib_size == 40 and compression in (3, 6):
        mask_extra = 12 if compression == 3 else 16

    if dib_size >= 108 and avail >= 60:
        space = _read_le32(data, dib_pos + 56)
        dib_fields.append(
            _field(
                data, _M("色彩空间"), dib_pos + 56, 4,
                _COLOR_SPACES.get(space, f"0x{space:08X}"),
            )
        )
    if dib_size >= 108 and avail >= 96:
        # V4/V5 的 CIEXYZ 端点：3×CIEXYZ，每项 3×s15Fixed16（+60..+96）
        for label, delta in _CIEXYZ_FIELDS:
            pos = dib_pos + delta
            value = _read_i32(data, pos) / 65536
            dib_fields.append(_field(data, label, pos, 4, f"{value:.5f}"))
    if dib_size >= 108 and avail >= 108:
        for label, pos in (
            (_M("Gamma 红"), dib_pos + 96),
            (_M("Gamma 绿"), dib_pos + 100),
            (_M("Gamma 蓝"), dib_pos + 104),
        ):
            raw = _read_le32(data, pos)
            dib_fields.append(_field(data, label, pos, 4, f"{raw / 10000:.4f}"))
    if dib_size >= 124 and avail >= 120:
        intent = _read_le32(data, dib_pos + 108)
        profile = _read_le32(data, dib_pos + 112)
        profile_size = _read_le32(data, dib_pos + 116)
        dib_fields.append(_field(data, _M("渲染意图"), dib_pos + 108, 4, f"{intent}"))
        dib_fields.append(
            _field(
                data, _M("ICC 配置文件"), dib_pos + 112, 4,
                _M("偏移 {} · {} B", f"{profile:,}", f"{profile_size:,}")
                if profile_size
                else _M("无"),
            )
        )

    dib_note = ""
    if truncated:
        dib_note = _M("DIB 头声明 {} B，超出文件末尾（剩余 {} B）", dib_size, avail)
        lay["truncated"] = True
    lay["dib"] = {
        "start": dib_pos,
        "end": dib_end,
        "size": dib_size,
        "name": name,
        "fields": dib_fields,
        "note": dib_note,
        "bit_count": bit_count,
        "compression": compression,
    }

    # 位置：头之后的掩码区 → 调色板 → 像素数据
    masks_start = dib_end if mask_extra else 0
    if mask_extra:
        mask_end = min(masks_start + mask_extra, size)
        cut = masks_start + mask_extra > size
        masks = [
            (label, masks_start + i * 4, 4)
            for i, label in enumerate(("Red Mask", "Green Mask", "Blue Mask", "Alpha Mask")[: mask_extra // 4])
        ]
        lay["masks"] = {
            "start": masks_start,
            "end": mask_end,
            "masks": masks,
            "truncated": cut,
        }
        if cut:
            lay["truncated"] = True
    elif masks:
        lay["masks"] = {
            "start": min(pos for _label, pos, _len in masks),
            "end": min(masks[-1][1] + 4, size),
            "masks": masks,
            "truncated": False,
        }

    unit = 3 if dib_size == 12 else 4
    palette_start = (lay["masks"]["end"] if lay["masks"] else dib_end)
    entries = 0
    if bit_count in (1, 4, 8):
        entries = clr_used or (1 << bit_count)
    elif clr_used:
        entries = clr_used
    available = max(0, size - palette_start)
    declared_entries = entries
    entries = min(entries, available // unit)
    palette_truncated = entries < declared_entries
    if palette_start > size:
        palette_start = size
    palette_end = palette_start + entries * unit
    if declared_entries:
        if palette_truncated:
            lay["truncated"] = True
        lay["palette"] = {
            "start": palette_start,
            "end": palette_end,
            "entries": entries,
            "unit": unit,
            "declared": declared_entries,
            "truncated": palette_truncated,
        }

    # 像素数据：优先用 bfOffBits，非法时接着调色板往后排
    pixel_start = palette_end
    pixel_note = ""
    if FILE_HEADER_SIZE <= offset_bits <= size and offset_bits >= palette_end:
        pixel_start = offset_bits
    else:
        pixel_note = _M("数据偏移 0x{:X} 越界，已按调色板之后解析", offset_bits)
        lay["truncated"] = True
    declared_end = declared if 0 < declared <= size else size
    if declared_end < pixel_start:
        declared_end = pixel_start
    lay["pixel"] = {
        "start": pixel_start,
        "end": min(declared_end, size),
        "bit_count": bit_count,
        "compression": compression,
        "width": width,
        "height": height,
        "unit": unit,
        "note": pixel_note,
    }
    # 声明大小小于文件大小时，多出来的字节单独给出尾部节点
    if 0 < declared < size:
        lay["trailing"] = {"start": declared, "end": size}

    # 根节点摘要：尺寸、位深与压缩方式
    parts: list[object] = []
    if width or height:
        parts.append(f"{abs(width)} × {abs(height)} px")
    if bit_count:
        parts.append(_bit_depth_text(bit_count))
    if compression or dib_size >= 40:
        parts.append(_compression_text(compression))
    lay["summary"] = i18n.join(" · ", *[part for part in parts if part])
    if truncated:
        lay["truncated"] = True
    ctx["layout"] = lay
    return lay


# ---------------------------------------------------------------------------
# 子项枚举
# ---------------------------------------------------------------------------


def _header_descriptor(lay: dict) -> dict:
    header = lay["header"]
    fields = header["fields"]
    desc = header["note"] or f"{FILE_HEADER_SIZE} B · BITMAPFILEHEADER"
    return {
        "type": "header",
        "label": "File Header",
        "start": header["start"],
        "end": header["end"],
        "description": desc,
        "container": bool(fields),
        "has_children": bool(fields),
        "truncated": bool(header["note"]),
        "child": ("fields", fields) if fields else None,
    }


def _dib_descriptor(lay: dict) -> dict:
    dib = lay["dib"]
    fields = dib["fields"]
    parts = [dib.get("name", _M("DIB 头"))]
    if dib.get("bit_count"):
        parts.append(_bit_depth_text(dib["bit_count"]))
    if "compression" in dib:
        parts.append(_compression_text(dib["compression"]))
    desc = i18n.join(" · ", *[part for part in parts if part])
    if dib["note"]:
        desc = (
            dib["note"]
            if not fields
            else i18n.join("", desc, _M("（"), dib["note"], _M("）"))
        )
    return {
        "type": "dib",
        "label": "DIB Header",
        "start": dib["start"],
        "end": dib["end"],
        "description": desc,
        "container": bool(fields),
        "has_children": bool(fields),
        "truncated": bool(dib["note"]),
        "child": ("fields", fields) if fields else None,
    }


def _masks_descriptor(data, lay: dict) -> dict:
    masks = lay["masks"]
    parts = [
        label[0] + " " + _mask_text(_read_le32(data, pos))
        for label, pos, _length in masks["masks"]
        if pos + 4 <= len(data)
    ]
    return {
        "type": "bit-masks",
        "label": "Bit Masks",
        "start": masks["start"],
        "end": masks["end"],
        "description": i18n.join(" · ", *parts) or _M("位域掩码被截断"),
        "container": True,
        "has_children": True,
        "truncated": masks["truncated"],
        "child": ("masks", masks["masks"]),
    }


def _palette_descriptor(lay: dict) -> dict:
    palette = lay["palette"]
    desc = _M("{} 种颜色 · 每项 {} B", palette["entries"], palette["unit"])
    if palette["truncated"]:
        desc = desc + _M("（声明 {} 项，文件内不足）", palette["declared"])
    return {
        "type": "palette",
        "label": "Color Table",
        "start": palette["start"],
        "end": palette["end"],
        "description": desc,
        "container": palette["entries"] > 0,
        "has_children": palette["entries"] > 0,
        "truncated": palette["truncated"],
        "child": ("palette", palette["start"], palette["entries"], palette["unit"])
        if palette["entries"]
        else None,
    }


def _embedded_preview(data, pixel: dict) -> tuple[str, str]:
    """BI_JPEG / BI_PNG：像素区本身就是完整图片时声明预览类型。"""
    start, end = pixel["start"], pixel["end"]
    compression = pixel["compression"]
    if compression == 4:
        if lazy_common.jpeg_bytes(data, start, end) is not None:
            return "image", "image/jpeg"
    elif compression == 5:
        if bytes(data[start:start + 8]) == b"\x89PNG\r\n\x1a\n":
            return "image", "image/png"
    return "", ""


def _pixel_descriptor(data, lay: dict) -> dict:
    pixel = lay["pixel"]
    length = max(0, pixel["end"] - pixel["start"])
    parts: list[object] = [
        _bit_depth_text(pixel["bit_count"]) if pixel["bit_count"] else _M("未知位深")
    ]
    parts.append(_compression_text(pixel["compression"]))
    width, height = abs(pixel["width"]), abs(pixel["height"])
    if pixel["compression"] == 0 and width and height and pixel["bit_count"]:
        # BI_RGB：每行按 4 字节对齐
        stride = ((width * pixel["bit_count"] + 31) // 32) * 4
        parts.append(_M("行 {} B 对齐", f"{stride:,}"))
        expected = stride * height
        if expected != length:
            parts.append(_M("按 {} × {} 应为 {} B", width, height, f"{expected:,}"))
    if not length:
        parts.append(_M("像素数据缺失（已截断）"))
    if pixel.get("note"):
        parts.append(pixel["note"])
    preview, mime = _embedded_preview(data, pixel)
    if preview == "image":
        parts.append(
            _M("内嵌 JPEG（可在节点框预览）")
            if mime == "image/jpeg"
            else _M("内嵌 PNG（可在节点框预览）")
        )
    desc = i18n.join(" · ", *[part for part in parts if part])
    node = lazy_common.data_descriptor(
        "Pixel Data",
        pixel["start"],
        pixel["end"],
        desc,
        "pixel-data",
        preview=preview,
        mime=mime,
    )
    if not length or pixel.get("note"):
        node["truncated"] = True
    return node


def _trailing_descriptor(lay: dict) -> dict:
    trailing = lay["trailing"]
    note = _M("声明大小之外的追加数据（可能为 ICC / 附加信息）")
    return lazy_common.data_descriptor(
        "Trailing", trailing["start"], trailing["end"], note, "trailing"
    )


def _iter_sections(ctx: dict):
    """惰性枚举 BMP 顶层区段：头 → DIB → 掩码 → 调色板 → 像素 → 尾部。"""
    lay = _layout(ctx)
    data = ctx["data"]
    yield _header_descriptor(lay)
    if lay["dib"] is not None:
        yield _dib_descriptor(lay)
    if lay["masks"] is not None:
        yield _masks_descriptor(data, lay)
    if lay["palette"] is not None:
        yield _palette_descriptor(lay)
    if lay["pixel"] is not None:
        yield _pixel_descriptor(data, lay)
    if lay["trailing"] is not None:
        yield _trailing_descriptor(lay)


def _palette_descriptors(data, start: int, entries: int, unit: int):
    for index in range(entries):
        pos = start + index * unit
        end = min(pos + unit, len(data))
        # 调色板项按 B、G、R 存放，显示时还原成 #RRGGBB
        text = f"#{data[pos + 2]:02X}{data[pos + 1]:02X}{data[pos]:02X}"
        yield {
            "type": "color",
            "label": _M("颜色 {}", index),
            "start": pos,
            "end": end,
            "description": text,
            "value": ("hex", pos, end),
        }


def _mask_descriptors(data, masks: list[tuple[str, int, int]]):
    for label, pos, length in masks:
        end = min(pos + length, len(data))
        text = (
            _mask_text(_read_le32(data, pos))
            if end - pos >= 4
            else _M("掩码被截断")
        )
        yield {
            "type": "field",
            "label": label,
            "start": pos,
            "end": end,
            "description": text,
            "truncated": end - pos < 4,
            "value": ("hex", pos, end),
        }


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _iter_sections(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    data = ctx["data"]
    if kind == "fields":
        return iter(child[1])
    if kind == "masks":
        return _mask_descriptors(data, child[1])
    if kind == "palette":
        return _palette_descriptors(data, child[1], child[2], child[3])
    return iter(())


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < SIGNATURE_LEN or bytes(data[:SIGNATURE_LEN]) != SIGNATURE:
        raise BmpStructureError(_M("不是有效的 BMP 文件（文件签名不是 BM）"))
    return {"data": data, "size": size, "deadline": deadline}


def _root_descriptor(ctx: dict, size: int) -> dict:
    # 根节点摘要（尺寸 / 位深 / 压缩方式）由布局一次算出
    return {
        "type": _ROOT_TYPE,
        "label": _ROOT_LABEL,
        "start": 0,
        "end": size,
        "description": _layout(ctx)["summary"] or _M("按需展开"),
        "container": True,
        "has_children": True,
    }


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）BMP 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=BmpStructureError,
        format="bmp",
        references=BMP_REFERENCES,
        empty_message=_M("文件为空，无法解析 BMP 结构"),
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
    )
