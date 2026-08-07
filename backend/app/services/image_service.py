"""Image file processing: EXIF extraction."""

import logging
from pathlib import Path

from PIL import Image
from PIL.ExifTags import TAGS, Base, GPS

logger = logging.getLogger(__name__)

# ComponentsConfiguration 字节值 → 通道名称映射
_COMPONENT_NAMES = {
    0: "(none)",
    1: "Y",
    2: "Cb",
    3: "Cr",
    4: "R",
    5: "G",
    6: "B",
}

# 标准化含义映射：tag_id → {raw_value: meaning}
_TAG_MEANINGS: dict[int, dict] = {
    # PhotometricInterpretation
    0x0106: {
        0: "WhiteIsZero", 1: "BlackIsZero", 2: "RGB", 3: "Palette",
        4: "Transparency Mask", 5: "CMYK", 6: "YCbCr", 8: "CIELab",
        9: "ICCLab", 10: "ITULab", 32803: "CFA", 32845: "LinearRaw",
    },
    # ResolutionUnit
    0x0128: {1: "无单位", 2: "英寸", 3: "厘米"},
    # Orientation
    0x0112: {
        1: "正常", 2: "水平翻转", 3: "旋转180°", 4: "垂直翻转",
        5: "水平翻转+逆时针90°", 6: "顺时针90°",
        7: "水平翻转+顺时针90°", 8: "逆时针90°",
    },
    # Compression
    0x0103: {1: "未压缩", 2: "CCITT Group3", 3: "CCITT Group4",
             4: "LZW", 5: "JPEG (old)", 6: "JPEG", 7: "JPEG",
             32773: "PackBits"},
    # ColorSpace
    0xA001: {1: "sRGB", 65535: "Uncalibrated"},
    # MeteringMode
    0x9207: {
        0: "未知", 1: "平均", 2: "中央重点平均", 3: "点测光",
        4: "多点", 5: "图案", 6: "局部", 255: "其他",
    },
    # LightSource
    0x9208: {
        0: "未知", 1: "日光", 2: "荧光灯", 3: "白炽灯",
        4: "闪光灯", 9: "晴天", 10: "阴天", 11: "阴影",
        12: "日光荧光灯(D5700-7100K)", 13: "昼白荧光灯(N4600-5400K)",
        14: "冷白荧光灯(W3900-4500K)", 15: "暖白荧光灯(WW3200-3700K)",
        17: "标准光A", 18: "标准光B", 19: "标准光C",
        20: "D55", 21: "D65", 22: "D75", 23: "D50",
        24: "ISO工作室钨丝灯", 255: "其他",
    },
    # Flash
    0x9209: {
        0: "未闪光", 1: "闪光", 5: "闪光(未检测到返回)",
        7: "闪光(检测到返回)", 9: "强制闪光",
        13: "强制闪光(未检测到返回)", 15: "强制闪光(检测到返回)",
        16: "禁止闪光", 24: "自动(未闪光)", 25: "自动(闪光)",
        29: "自动闪光(未检测到返回)", 31: "自动闪光(检测到返回)",
        32: "无自动", 65: "闪光(防红眼)",
        69: "闪光防红眼(未检测到返回)", 71: "闪光防红眼(检测到返回)",
        73: "自动闪光防红眼", 77: "自动闪光防红眼(未检测到返回)",
        79: "自动闪光防红眼(检测到返回)",
    },
    # SensingMethod
    0xA217: {
        1: "未定义", 2: "单片彩色区域", 3: "双片彩色区域",
        4: "三片彩色区域", 5: "彩色顺序区域", 7: "三线性",
        8: "彩色顺序线性",
    },
    # ExposureProgram
    0x8822: {
        0: "未定义", 1: "手动", 2: "正常程序", 3: "光圈优先",
        4: "快门优先", 5: "创意程序(景深)", 6: "运动程序",
        7: "肖像", 8: "风景",
    },
    # ExposureMode
    0xA402: {0: "自动", 1: "手动", 2: "自动包围"},
    # WhiteBalance
    0xA403: {0: "自动", 1: "手动"},
    # SceneCaptureType
    0xA406: {0: "标准", 1: "风景", 2: "肖像", 3: "夜景"},
    # GainControl
    0xA407: {0: "无", 1: "低增益", 2: "高增益", 3: "低减益", 4: "高减益"},
    # Contrast
    0xA408: {0: "标准", 1: "柔和", 2: "强烈"},
    # Saturation
    0xA409: {0: "标准", 1: "低饱和度", 2: "高饱和度"},
    # Sharpness
    0xA40A: {0: "标准", 1: "柔和", 2: "强烈"},
    # SubjectDistanceRange
    0xA40C: {0: "未知", 1: "微距", 2: "近景", 3: "远景"},
    # YCbCrPositioning
    0x0213: {1: "居中", 2: "同位"},
    # PlanarConfiguration
    0x011C: {1: "Chunky", 2: "Planar"},
    # GPSAltitudeRef (tag 5 in GPS IFD)
    5: {0: "海平面以上", 1: "海平面以下"},
    # GPSStatus (tag 9 in GPS IFD)
    9: {"A": "测量中", "V": "互操作"},
    # GPSMeasureMode (tag 10 in GPS IFD)
    10: {"2": "二维", "3": "三维"},
    # GPSSpeedRef / GPSTrackRef / GPSImgDirectionRef (tag 12, 14, 16)
    12: {"K": "km/h", "M": "mph", "N": "节"},
    14: {"T": "真北", "M": "磁北"},
    16: {"T": "真北", "M": "磁北"},
}


def _lookup_meaning(tag_id: int, raw_value) -> str | None:
    """查找标签值的标准化含义。"""
    mapping = _TAG_MEANINGS.get(tag_id)
    if not mapping:
        return None
    # 统一 key 类型：int 值直接查，str 值取第一个字符
    if isinstance(raw_value, int):
        return mapping.get(raw_value)
    if isinstance(raw_value, str) and raw_value:
        return mapping.get(raw_value) or mapping.get(raw_value[0])
    return None


def _tag_name(tag_id: int, ifd: str) -> str:
    """将 EXIF 标签 ID 转为可读名称。"""
    if ifd == "Exif":
        try:
            return Base(tag_id).name
        except (ValueError, TypeError):
            pass
    elif ifd == "GPS":
        try:
            return GPS(tag_id).name
        except (ValueError, TypeError):
            pass
    return TAGS.get(tag_id, f"0x{tag_id:04X}")


def _decode_exif_encoded(raw: bytes) -> str | None:
    """解码 EXIF 编码前缀格式（前8字节=编码标识，后续=实际内容）。"""
    prefix = raw[:8]
    payload = raw[8:]
    try:
        prefix_str = prefix.rstrip(b"\x00").decode("ascii").upper()
    except UnicodeDecodeError:
        return None
    if prefix_str == "ASCII":
        return payload.rstrip(b"\x00").decode("ascii")
    if prefix_str in ("UNICODE", "UCS-2"):
        return payload.rstrip(b"\x00").decode("utf-16-be")
    if prefix_str == "JIS":
        try:
            return payload.rstrip(b"\x00").decode("shift_jis")
        except UnicodeDecodeError:
            return None
    return None


def _parse_value(value, tag_id: int = 0, tag_name: str = "") -> str:
    """将任意 EXIF 值转为可读字符串，遵循'原始值 [解释]'格式。"""
    note: str | None = None  # 解释文本

    # ── 1. 尝试提取原始字节 ──
    raw = _to_bytes(value)

    if raw is not None:
        # 1a. ComponentsConfiguration：hex + 通道名称
        if tag_id in (0x9101, 37121) or tag_name == "ComponentsConfiguration":
            parts = [_COMPONENT_NAMES.get(b, str(b)) for b in raw]
            note = ", ".join(parts)
            return _fmt(raw.hex(" "), note)

        # 1b. EXIF 编码前缀格式（UserComment、GPSProcessingMethod、GPSAreaInformation）
        if tag_id in (0x9286, 27, 28) and len(raw) > 8:
            content = _decode_exif_encoded(raw)
            if content:
                return _with_date_or_meaning_note(content, tag_id)

        # 1c. ASCII 解码，不可打印则转 hex
        try:
            decoded = raw.decode("ascii").rstrip("\x00")
            if decoded and not any(
                ord(c) < 32 and ord(c) not in (9, 10, 13) for c in decoded
            ):
                return _with_date_or_meaning_note(decoded, tag_id)
        except UnicodeDecodeError:
            pass
        return raw.hex(" ")

    # ── 2. 数值类型 ──
    if isinstance(value, bool):
        return _fmt(str(value), _lookup_meaning(tag_id, bool(value)))
    if isinstance(value, int):
        return _fmt(str(value), _lookup_meaning(tag_id, value))
    if isinstance(value, float):
        return str(value)

    # ── 3. 序列 / 复合类型 ──
    if isinstance(value, (tuple, list)):
        raw_str = ", ".join(_raw_val(v) for v in value)
        # GPS 经纬度：度分秒解释
        if tag_id in (2, 4) and len(value) >= 3:
            try:
                parts = [float(v) for v in value[:3]]
                note = f"{parts[0]:.0f}°{parts[1]:.0f}′{parts[2]:.2f}″"
            except (ValueError, TypeError):
                pass
        # GPSTimeStamp：HH:MM:SS UTC 解释
        elif tag_id == 7 and len(value) >= 3:
            try:
                parts = [float(v) for v in value[:3]]
                note = f"{parts[0]:02.0f}:{parts[1]:02.0f}:{parts[2]:05.2f} UTC"
            except (ValueError, TypeError):
                pass
        return _fmt(raw_str, note)

    # ── 4. 其他（IFDRational 等）──
    s = str(value)
    if s:
        return s
    r = repr(value)
    if r:
        return r
    return f"<{type(value).__name__}>"


def _raw_val(value) -> str:
    """只输出原始值，不做任何格式化解释。"""
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, bytes):
        return value.hex(" ")
    return str(value)


def _fmt(raw: str, note: str | None) -> str:
    """组合原始值 + 解释。"""
    if note:
        return f"{raw} [{note}]"
    return raw


def _with_date_or_meaning_note(raw: str, tag_id: int) -> str:
    """对字符串值添加日期格式或含义解释。"""
    # 优先日期格式
    if tag_id in (0x0132, 0x9003, 0x9004, 29):
        s = raw.strip()
        if len(s) >= 10:
            formatted = s.replace(":", "-", 2)
            return _fmt(raw, formatted)
    # 再查标准化含义（如 ExifVersion、GPSStatus 等）
    meaning = _lookup_meaning(tag_id, raw)
    return _fmt(raw, meaning)


def _to_bytes(value) -> bytes | None:
    """将值安全转为 bytes，无法转换返回 None。"""
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("latin-1")
    if isinstance(value, (tuple, list)):
        try:
            return bytes(value)
        except (ValueError, TypeError):
            return None
    # int/float 不转 bytes，保留为数值类型走含义查找
    return None


def _resolve_ifd(tag_id: int, ifd_name: str) -> str:
    """解析主 IFD 中标签所属的实际子 IFD。"""
    if ifd_name == "IFD":
        exif_tags = {271, 272, 305, 306, 33432, 33434, 33437, 34850, 34855,
                     36864, 36867, 36868, 37121, 37122, 37377, 37378, 37379,
                     37380, 37381, 37382, 37383, 37384, 37385, 37386, 37500,
                     37510, 40960, 40961, 40962, 40963, 41495, 41728, 41729,
                     41730, 41985, 41986, 41987, 41988, 41989, 41990, 41991,
                     41992, 41993, 41994, 41995, 41996, 42016, 42032, 42033,
                     42034, 42035, 42036, 42037}
        if tag_id in exif_tags:
            return "Exif"
    mapping = {"IFD": "Image", "Exif": "Exif", "GPS": "GPS",
               "Interop": "Interop", "Makernote": "Makernote"}
    return mapping.get(ifd_name, ifd_name)


def _iter_ifd(exif_obj, ifd_id: int, ifd_name: str) -> list[dict]:
    """迭代一个 IFD，返回条目列表。"""
    entries: list[dict] = []
    try:
        if ifd_id == 0:
            items = exif_obj.items()
        else:
            ifd = exif_obj.get_ifd(ifd_id)
            if not ifd:
                return []
            items = ifd.items()
    except Exception as e:
        logger.debug("Failed to read IFD %s: %s", ifd_name, e)
        return []

    for tag_id, value in items:
        if tag_id is None:
            continue
        ifd_label = ifd_name if ifd_name != "IFD" else _resolve_ifd(tag_id, "IFD")
        tag_name = _tag_name(tag_id, ifd_label)
        parsed = _parse_value(value, tag_id, tag_name)
        logger.debug(
            "EXIF tag=%d name=%s type=%s ifd=%s value=%s",
            tag_id, tag_name, type(value).__name__, ifd_label, parsed[:80],
        )
        entries.append({
            "tag_id": tag_id,
            "tag_name": tag_name,
            "value": parsed,
            "ifd": ifd_label,
        })

    return entries


def extract_exif(file_path: Path) -> list[dict]:
    """提取 JPEG 文件的 EXIF 数据，返回标签列表。"""
    try:
        img = Image.open(file_path)
        exif_obj = img.getexif()
    except Exception:
        return []

    if not exif_obj:
        return []

    entries: list[dict] = []

    for ifd_id, ifd_name in [(0, "IFD"), (0x8769, "Exif"), (0x8825, "GPS"), (0xA005, "Interop")]:
        entries.extend(_iter_ifd(exif_obj, ifd_id, ifd_name))

    return entries
