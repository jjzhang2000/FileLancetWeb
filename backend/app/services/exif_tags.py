"""EXIF 标签的共享查找表：标签名与标准化含义。

属性面板（image_service）与结构树（structure/adapters/tiff）共用这一份数据，
避免两套标签名解析出现不一致。
"""

from PIL.ExifTags import TAGS, Base, GPS

from app import i18n

# 本模块的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    # ResolutionUnit
    "无单位": "None",
    "英寸": "Inch",
    "厘米": "Centimeter",
    # Orientation
    "正常": "Normal",
    "水平翻转": "Mirror horizontal",
    "旋转180°": "Rotate 180°",
    "垂直翻转": "Mirror vertical",
    "水平翻转+逆时针90°": "Mirror horizontal and rotate 270° CW",
    "顺时针90°": "Rotate 90° CW",
    "水平翻转+顺时针90°": "Mirror horizontal and rotate 90° CW",
    "逆时针90°": "Rotate 270° CW",
    # Compression
    "未压缩": "Uncompressed",
    # MeteringMode
    "未知": "Unknown",
    "平均": "Average",
    "中央重点平均": "Center-weighted average",
    "点测光": "Spot",
    "多点": "Multi-spot",
    "图案": "Pattern",
    "局部": "Partial",
    "其他": "Other",
    # LightSource
    "日光": "Daylight",
    "荧光灯": "Fluorescent",
    "白炽灯": "Tungsten (incandescent)",
    "闪光灯": "Flash",
    "晴天": "Fine weather",
    "阴天": "Cloudy weather",
    "阴影": "Shade",
    "日光荧光灯(D5700-7100K)": "Daylight fluorescent (D 5700-7100K)",
    "昼白荧光灯(N4600-5400K)": "Day white fluorescent (N 4600-5400K)",
    "冷白荧光灯(W3900-4500K)": "Cool white fluorescent (W 3900-4500K)",
    "暖白荧光灯(WW3200-3700K)": "Warm white fluorescent (WW 3200-3700K)",
    "标准光A": "Standard light A",
    "标准光B": "Standard light B",
    "标准光C": "Standard light C",
    "ISO工作室钨丝灯": "ISO studio tungsten",
    # Flash
    "未闪光": "Flash did not fire",
    "闪光": "Flash fired",
    "闪光(未检测到返回)": "Flash fired, no return detected",
    "闪光(检测到返回)": "Flash fired, return detected",
    "强制闪光": "Flash fired, compulsory flash mode",
    "强制闪光(未检测到返回)": "Compulsory flash mode, no return detected",
    "强制闪光(检测到返回)": "Compulsory flash mode, return detected",
    "禁止闪光": "Flash did not fire, compulsory flash suppression",
    "自动(未闪光)": "Auto, did not fire",
    "自动(闪光)": "Auto, fired",
    "自动闪光(未检测到返回)": "Auto, fired, no return detected",
    "自动闪光(检测到返回)": "Auto, fired, return detected",
    "无自动": "No flash function",
    "闪光(防红眼)": "Flash fired, red-eye reduction",
    "闪光防红眼(未检测到返回)": "Red-eye reduction, no return detected",
    "闪光防红眼(检测到返回)": "Red-eye reduction, return detected",
    "自动闪光防红眼": "Auto, red-eye reduction",
    "自动闪光防红眼(未检测到返回)": (
        "Auto, red-eye reduction, no return detected"
    ),
    "自动闪光防红眼(检测到返回)": (
        "Auto, red-eye reduction, return detected"
    ),
    # SensingMethod
    "未定义": "Not defined",
    "单片彩色区域": "One-chip color area",
    "双片彩色区域": "Two-chip color area",
    "三片彩色区域": "Three-chip color area",
    "彩色顺序区域": "Color sequential area",
    "三线性": "Trilinear",
    "彩色顺序线性": "Color sequential linear",
    # ExposureProgram
    "手动": "Manual",
    "正常程序": "Normal program",
    "光圈优先": "Aperture priority",
    "快门优先": "Shutter priority",
    "创意程序(景深)": "Creative program (depth of field)",
    "运动程序": "Action program",
    "肖像": "Portrait",
    "风景": "Landscape",
    # ExposureMode / WhiteBalance
    "自动": "Auto",
    "自动包围": "Auto bracket",
    # SceneCaptureType / Contrast / Sharpness
    "标准": "Standard",
    "夜景": "Night scene",
    # GainControl
    "无": "None",
    "低增益": "Low gain up",
    "高增益": "High gain up",
    "低减益": "Low gain down",
    "高减益": "High gain down",
    # Contrast / Sharpness
    "柔和": "Soft",
    "强烈": "Hard",
    # Saturation
    "低饱和度": "Low saturation",
    "高饱和度": "High saturation",
    # SubjectDistanceRange
    "微距": "Macro",
    "近景": "Close view",
    "远景": "Distant view",
    # YCbCrPositioning
    "居中": "Centered",
    "同位": "Co-sited",
    # GPSAltitudeRef
    "海平面以上": "Above sea level",
    "海平面以下": "Below sea level",
    # GPSStatus
    "测量中": "Measurement in progress",
    "互操作": "Measurement void",
    # GPSMeasureMode
    "二维": "2-dimensional",
    "三维": "3-dimensional",
    # GPSSpeedRef / GPSTrackRef / GPSImgDirectionRef
    "节": "knots",
    "真北": "True north",
    "磁北": "Magnetic north",
})

# 标准化含义映射：tag_id → {raw_value: meaning}
TAG_MEANINGS: dict[int, dict] = {
    # PhotometricInterpretation（ExifTool 列表：32845 是 Pixar LogLuv，34892 才是 LinearRaw）
    0x0106: {
        0: "WhiteIsZero", 1: "BlackIsZero", 2: "RGB", 3: "Palette",
        4: "Transparency Mask", 5: "CMYK", 6: "YCbCr", 8: "CIELab",
        9: "ICCLab", 10: "ITULab", 32803: "CFA", 32845: "PixarLogLuv",
        34892: "LinearRaw",
    },
    # ResolutionUnit
    0x0128: {1: _M("无单位"), 2: _M("英寸"), 3: _M("厘米")},
    # Orientation
    0x0112: {
        1: _M("正常"), 2: _M("水平翻转"), 3: _M("旋转180°"), 4: _M("垂直翻转"),
        5: _M("水平翻转+逆时针90°"), 6: _M("顺时针90°"),
        7: _M("水平翻转+顺时针90°"), 8: _M("逆时针90°"),
    },
    # Compression
    0x0103: {1: _M("未压缩"), 2: "CCITT Group3", 3: "CCITT Group4",
             4: "LZW", 5: "JPEG (old)", 6: "JPEG", 7: "JPEG",
             32773: "PackBits"},
    # ColorSpace
    0xA001: {1: "sRGB", 65535: "Uncalibrated"},
    # MeteringMode
    0x9207: {
        0: _M("未知"), 1: _M("平均"), 2: _M("中央重点平均"), 3: _M("点测光"),
        4: _M("多点"), 5: _M("图案"), 6: _M("局部"), 255: _M("其他"),
    },
    # LightSource
    0x9208: {
        0: _M("未知"), 1: _M("日光"), 2: _M("荧光灯"), 3: _M("白炽灯"),
        4: _M("闪光灯"), 9: _M("晴天"), 10: _M("阴天"), 11: _M("阴影"),
        12: _M("日光荧光灯(D5700-7100K)"), 13: _M("昼白荧光灯(N4600-5400K)"),
        14: _M("冷白荧光灯(W3900-4500K)"), 15: _M("暖白荧光灯(WW3200-3700K)"),
        17: _M("标准光A"), 18: _M("标准光B"), 19: _M("标准光C"),
        20: "D55", 21: "D65", 22: "D75", 23: "D50",
        24: _M("ISO工作室钨丝灯"), 255: _M("其他"),
    },
    # Flash
    0x9209: {
        0: _M("未闪光"), 1: _M("闪光"), 5: _M("闪光(未检测到返回)"),
        7: _M("闪光(检测到返回)"), 9: _M("强制闪光"),
        13: _M("强制闪光(未检测到返回)"), 15: _M("强制闪光(检测到返回)"),
        16: _M("禁止闪光"), 24: _M("自动(未闪光)"), 25: _M("自动(闪光)"),
        29: _M("自动闪光(未检测到返回)"), 31: _M("自动闪光(检测到返回)"),
        32: _M("无自动"), 65: _M("闪光(防红眼)"),
        69: _M("闪光防红眼(未检测到返回)"), 71: _M("闪光防红眼(检测到返回)"),
        73: _M("自动闪光防红眼"), 77: _M("自动闪光防红眼(未检测到返回)"),
        79: _M("自动闪光防红眼(检测到返回)"),
    },
    # SensingMethod
    0xA217: {
        1: _M("未定义"), 2: _M("单片彩色区域"), 3: _M("双片彩色区域"),
        4: _M("三片彩色区域"), 5: _M("彩色顺序区域"), 7: _M("三线性"),
        8: _M("彩色顺序线性"),
    },
    # ExposureProgram
    0x8822: {
        0: _M("未定义"), 1: _M("手动"), 2: _M("正常程序"), 3: _M("光圈优先"),
        4: _M("快门优先"), 5: _M("创意程序(景深)"), 6: _M("运动程序"),
        7: _M("肖像"), 8: _M("风景"),
    },
    # ExposureMode
    0xA402: {0: _M("自动"), 1: _M("手动"), 2: _M("自动包围")},
    # WhiteBalance
    0xA403: {0: _M("自动"), 1: _M("手动")},
    # SceneCaptureType
    0xA406: {0: _M("标准"), 1: _M("风景"), 2: _M("肖像"), 3: _M("夜景")},
    # GainControl
    0xA407: {
        0: _M("无"), 1: _M("低增益"), 2: _M("高增益"),
        3: _M("低减益"), 4: _M("高减益"),
    },
    # Contrast
    0xA408: {0: _M("标准"), 1: _M("柔和"), 2: _M("强烈")},
    # Saturation
    0xA409: {0: _M("标准"), 1: _M("低饱和度"), 2: _M("高饱和度")},
    # Sharpness
    0xA40A: {0: _M("标准"), 1: _M("柔和"), 2: _M("强烈")},
    # SubjectDistanceRange
    0xA40C: {
        0: _M("未知"), 1: _M("微距"), 2: _M("近景"), 3: _M("远景"),
    },
    # YCbCrPositioning
    0x0213: {1: _M("居中"), 2: _M("同位")},
    # PlanarConfiguration
    0x011C: {1: "Chunky", 2: "Planar"},
    # GPSAltitudeRef (tag 5 in GPS IFD)
    5: {0: _M("海平面以上"), 1: _M("海平面以下")},
    # GPSStatus (tag 9 in GPS IFD)
    9: {"A": _M("测量中"), "V": _M("互操作")},
    # GPSMeasureMode (tag 10 in GPS IFD)
    10: {"2": _M("二维"), "3": _M("三维")},
    # GPSSpeedRef / GPSTrackRef / GPSImgDirectionRef (tag 12, 14, 16)
    12: {"K": "km/h", "M": "mph", "N": _M("节")},
    14: {"T": _M("真北"), "M": _M("磁北")},
    16: {"T": _M("真北"), "M": _M("磁北")},
}

# IFD 名称 → 标签名称表
_IFD_TABLES: dict[str, dict | type] = {
    "Image": TAGS,
    "IFD": TAGS,
    "Exif": Base,
    "GPS": GPS,
    "Interop": Base,
}


def lookup_meaning(tag_id: int, raw_value) -> object | None:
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
