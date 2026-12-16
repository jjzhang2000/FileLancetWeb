"""EXIF 标签的共享查找表：标签名与标准化含义。

属性面板（image_service）与结构树（structure/adapters/tiff）共用这一份数据，
避免两套标签名解析出现不一致。
"""

from PIL.ExifTags import TAGS, Base, GPS

# 标准化含义映射：tag_id → {raw_value: meaning}
TAG_MEANINGS: dict[int, dict] = {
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

# IFD 名称 → 标签名称表
_IFD_TABLES: dict[str, dict | type] = {
    "Image": TAGS,
    "IFD": TAGS,
    "Exif": Base,
    "GPS": GPS,
    "Interop": Base,
}


def lookup_meaning(tag_id: int, raw_value) -> str | None:
    """查找标签值的标准化含义。"""
    mapping = TAG_MEANINGS.get(tag_id)
    if not mapping:
        return None
    # 统一 key 类型：int 值直接查，str 值取第一个字符
    if isinstance(raw_value, int):
        return mapping.get(raw_value)
    if isinstance(raw_value, str) and raw_value:
        return mapping.get(raw_value) or mapping.get(raw_value[0])
    return None


def tag_name(tag_id: int, ifd: str = "Image") -> str:
    """将 EXIF 标签 ID 转为可读名称；未知 IFD（如 Makernote）退回十六进制。"""
    table = _IFD_TABLES.get(ifd)
    if table is None:
        return f"0x{tag_id:04X}"
    if isinstance(table, dict):
        return table.get(tag_id, f"0x{tag_id:04X}")
    try:
        return table(tag_id).name
    except (ValueError, TypeError):
        return f"0x{tag_id:04X}"
