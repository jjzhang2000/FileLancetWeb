"""CRW（Canon CIFF）结构适配器：目录与堆结构惰性展开。

CRW 是佳能早期 RAW 使用的 CIFF（Camera Image File Format）容器：

- 文件头 26 字节：``II`` + 头长度（u32，固定 26）+ ``HEAPCCDR`` 标记；
- 头之后是堆区，堆区最后 4 字节给出根目录相对堆起点的偏移；
- 目录由 2 字节条目数 + 每条 10 字节（标签 u16 / 长度 u32 / 偏移 u32）组成，
  偏移相对堆起点；标签高位表示「值内联在目录里」（0x4000）或「条目损坏」
  （0x8000），标签类型位 0x28 / 0x30 且非内联时表示子目录；
- 子目录本身也是一个堆区（末尾 4 字节给目录偏移），可继续展开。

结构树层级：CRW Header → 记录 / 子目录 → （子目录内）记录，数据记录只给
偏移与大小，内容由节点框按需读 Hex；内嵌 JPEG（0x2007 / 0x2008）声明图片
预览。所有偏移都夹在当前堆块内，越界、截断、损坏只产出可读说明或 truncated
节点；目录深度、单层记录数与探测预算都有上限。
"""

from __future__ import annotations

import math
import struct
from datetime import datetime, timezone
from pathlib import Path

from app import i18n
from app.services import bytes_view
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    data_descriptor,
    field_descriptor,
    jpeg_bytes,
    join_text as _join,
    u16le as _read_u16,
    u32le as _read_u32,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "CIFF 容器": "CIFF container",
    "头 {:,} B": "Header {:,} B",
    "目录 @ 0x{:X}": "Directory @ 0x{:X}",
    "{} 个记录": "records: {}",
    "{:,} B": "{:,} B",
    "（截断）": " (truncated)",
    "按需展开": "Expand on demand",
    "头长度": "Header length",
    "根目录": "Root directory",
    "目录": "Directory",
    "目录内联值": "Inline value",
    "8 位整数": "8-bit int",
    "16 位整数": "16-bit int",
    "32 位整数": "32-bit int",
    "字符串": "String",
    "未定义数据": "Undefined data",
    "数据": "Data",
    "RAW 数据": "RAW data",
    "未命名记录": "Unnamed record",
    "未命名目录": "Unnamed directory",
    "目录条目损坏（标签高位为 1）": "Corrupt directory entry (high tag bit set)",
    "偏移 0x{:X} 越界，已截断": "Offset 0x{:X} out of range; truncated",
    "目录不完整或偏移越界": "Directory is incomplete or out of range",
    "嵌套超过深度上限，不再展开": "Nesting exceeds the depth limit; not expanded",
    "声明 {:,} B，已截断": "declared {:,} B, truncated",
    "记录过多，已截断": "Too many records; truncated",
    "CRW 头被截断（不足 26 字节）": "CRW header is truncated (less than 26 bytes)",
    "不是有效的 CRW 文件（缺少 II / HEAPCCDR 文件头）": (
        "Not a valid CRW file (missing II / HEAPCCDR header)"
    ),
    "CIFF 头长度 {:,} B 不合理": "CIFF header length {:,} B is invalid",
    "文件为空，无法解析 CRW 结构": "File is empty; CRW structure cannot be parsed",
    "未找到可用的内嵌 JPEG 预览": "No usable embedded JPEG preview was found",
    # CIFF 标签名
    "空记录": "Null record",
    "空闲字节": "Free bytes",
    "用户注释": "User comment",
    "相机厂商与型号": "Camera make and model",
    "固件版本": "Firmware version",
    "组件版本": "Component version",
    "ROM 运行模式": "ROM operation mode",
    "所有者名称": "Owner name",
    "图像类型": "Image type",
    "原始文件名": "Original file name",
    "缩略图文件名": "Thumbnail file name",
    "目标图像类型": "Target image type",
    "快门释放方式": "Shutter release method",
    "快门释放时机": "Shutter release timing",
    "释放设置": "Release setting",
    "基础 ISO": "Base ISO",
    "闪光灯信息": "Flash info",
    "焦距信息": "Focal length info",
    "拍摄信息": "Shot info",
    "色彩信息 2": "Color info 2",
    "色彩信息 1": "Color info 1",
    "相机设置": "Camera settings",
    "白平衡采样": "White sample",
    "传感器信息": "Sensor info",
    "自定义功能": "Custom functions",
    "自动对焦信息": "AF info",
    "文件信息": "File info",
    "色彩平衡": "Color balance",
    "实测色彩": "Measured color",
    "色温": "Color temperature",
    "色彩空间": "Color space",
    "RAW JPEG 信息": "Raw JPEG info",
    "图像格式": "Image format",
    "记录 ID": "Record ID",
    "自拍延时": "Self-timer time",
    "目标距离": "Target distance",
    "序列号": "Serial number",
    "时间戳": "Timestamp",
    "图像信息": "Image info",
    "测光 EV": "Measured EV",
    "文件编号": "File number",
    "曝光信息": "Exposure info",
    "机型 ID": "Model ID",
    "解码表": "Decoder table",
    "序列号格式": "Serial number format",
    "内嵌 JPEG 原图": "Embedded JPEG preview",
    "缩略图": "Thumbnail",
    "图像描述": "Image description",
    "相机对象": "Camera object",
    "拍摄记录": "Shooting record",
    "测光信息": "Measured info",
    "相机规格": "Camera specification",
    "图像属性": "Image properties",
    "EXIF 信息": "EXIF information",
    # 字段级解析
    "已解析 {} 个字段": "fields parsed: {}",
    "图像宽度": "Image width",
    "图像高度": "Image height",
    "像素宽高比": "Pixel aspect ratio",
    "旋转": "Rotation",
    "组件位深": "Component bit depth",
    "色彩位深": "Color bit depth",
    "色彩/黑白标记": "Color/B&W flag",
    "文件格式": "File format",
    "目标压缩比": "Target compression ratio",
    "闪光指数": "Flash guide number",
    "闪光阈值": "Flash threshold",
    "曝光补偿": "Exposure compensation",
    "快门速度值": "Shutter speed value",
    "光圈值": "Aperture value",
    "拍摄时间（UTC）": "Capture time (UTC)",
    "时区偏移": "Time zone offset",
    "时区信息": "Time zone info",
    "相机厂商": "Camera make",
    "相机型号": "Camera model",
    "采样宽度": "Sample width",
    "采样高度": "Sample height",
    "左边框": "Left border",
    "上边框": "Top border",
    "采样位深": "Sample bit depth",
    "黑电平": "Black levels",
    "解码表编号": "Decoder table number",
    "压缩数据偏移": "Compressed data offset",
    "压缩数据长度": "Compressed data length",
    "自动 ISO": "Auto ISO",
    "目标光圈": "Target aperture",
    "目标快门": "Target exposure time",
    "白平衡": "White balance",
    "闪光曝光补偿": "Flash exposure compensation",
    "白平衡系数（自动）": "WB RGGB levels (auto)",
    "白平衡系数（日光）": "WB RGGB levels (daylight)",
    "白平衡系数（阴影）": "WB RGGB levels (shade)",
    "白平衡系数（阴天）": "WB RGGB levels (cloudy)",
    "白平衡系数（钨丝灯）": "WB RGGB levels (tungsten)",
    "白平衡系数（荧光灯）": "WB RGGB levels (fluorescent)",
    "白平衡系数（闪光灯）": "WB RGGB levels (flash)",
    "白平衡系数（自定义）": "WB RGGB levels (custom)",
    "白平衡系数（色温）": "WB RGGB levels (kelvin)",
    "白平衡黑电平": "WB RGGB black levels",
    "实测 R/G/G/B": "Measured RGGB",
    "快门半按时间": "Shutter half-press time",
    "拍摄耗时": "Capture time offset",
    "自定义白平衡": "Custom white balance",
    "闪光参数 1": "Flash parameter 1",
    "闪光参数 2": "Flash parameter 2",
    "闪光参数 3": "Flash parameter 3",
    "闪光参数 4": "Flash parameter 4",
    "JPEG 质量": "JPEG quality",
    "JPEG 尺寸": "JPEG size",
    "JPEG 宽度": "JPEG width",
    "JPEG 高度": "JPEG height",
    # 枚举值
    "JPEG（有损）": "JPEG (lossy)",
    "JPEG（无量化表）": "JPEG (no quantization table)",
    "JPEG（切换）": "JPEG (toggled)",
    "未知格式": "Unknown format",
    "自动": "Auto",
    "日光": "Daylight",
    "阴天": "Cloudy",
    "钨丝灯": "Tungsten",
    "荧光灯": "Fluorescent",
    "闪光灯": "Flash",
    "自定义": "Custom",
    "黑白": "Black & White",
    "阴影": "Shade",
    "手动色温": "Manual Temperature (Kelvin)",
    "未校准": "Uncalibrated",
    "实拍主体": "Real-world Subject",
    "文档": "Written Document",
    "单张": "Single Shot",
    "连拍": "Continuous",
    "快门优先": "Priority on shutter",
    "对焦优先": "Priority on focus",
    "关闭": "Off",
    "开启": "On",
    "厂商未定义": "Vendor-specific",
})

CRW_REFERENCES = (
    StructureReference(
        label="CIFF 格式说明（ExifTool CanonRaw）",
        label_en="CIFF format notes (ExifTool CanonRaw)",
        url="https://exiftool.org/TagNames/CanonRaw.html",
    ),
)

# 文件头签名：II + 头长度 26 + HEAPCCDR（HEAPJPGM 是 CIFF 的 JPEG 变体）
SIGNATURES = (
    b"II\x1a\x00\x00\x00HEAPCCDR",
    b"II\x1a\x00\x00\x00HEAPJPGM",
)
HEADER_SIZE = 26

# 目录扫描上限：单层记录数、嵌套深度
MAX_RECORDS = 2000
MAX_DEPTH = 8

# CIFF 标签名（标签号已去掉类型位与位置位）
_TAG_NAMES: dict[int, object] = {
    0x0032: _M("色彩信息 1"),
    0x0000: _M("空记录"),
    0x0001: _M("空闲字节"),
    0x0805: _M("用户注释"),
    0x080a: _M("相机厂商与型号"),
    0x080b: _M("固件版本"),
    0x080c: _M("组件版本"),
    0x080d: _M("ROM 运行模式"),
    0x0810: _M("所有者名称"),
    0x0815: _M("图像类型"),
    0x0816: _M("原始文件名"),
    0x0817: _M("缩略图文件名"),
    0x100a: _M("目标图像类型"),
    0x1010: _M("快门释放方式"),
    0x1011: _M("快门释放时机"),
    0x1016: _M("释放设置"),
    0x101c: _M("基础 ISO"),
    0x1028: _M("闪光灯信息"),
    0x1029: _M("焦距信息"),
    0x102a: _M("拍摄信息"),
    0x102c: _M("色彩信息 2"),
    0x102d: _M("相机设置"),
    0x1030: _M("白平衡采样"),
    0x1031: _M("传感器信息"),
    0x1033: _M("自定义功能"),
    0x1038: _M("自动对焦信息"),
    0x1093: _M("文件信息"),
    0x10a9: _M("色彩平衡"),
    0x10aa: _M("实测色彩"),
    0x10ae: _M("色温"),
    0x10b4: _M("色彩空间"),
    0x10b5: _M("RAW JPEG 信息"),
    0x1803: _M("图像格式"),
    0x1804: _M("记录 ID"),
    0x1806: _M("自拍延时"),
    0x1807: _M("目标距离"),
    0x180b: _M("序列号"),
    0x180e: _M("时间戳"),
    0x1810: _M("图像信息"),
    0x1813: _M("闪光灯信息"),
    0x1814: _M("测光 EV"),
    0x1817: _M("文件编号"),
    0x1818: _M("曝光信息"),
    0x1834: _M("机型 ID"),
    0x1835: _M("解码表"),
    0x183b: _M("序列号格式"),
    0x2005: _M("RAW 数据"),
    0x2007: _M("内嵌 JPEG 原图"),
    0x2008: _M("缩略图"),
    0x2804: _M("图像描述"),
    0x2807: _M("相机对象"),
    0x3002: _M("拍摄记录"),
    0x3003: _M("测光信息"),
    0x3004: _M("相机规格"),
    0x300a: _M("图像属性"),
    0x300b: _M("EXIF 信息"),
}

# 标签类型位 → 值类型说明
_TYPE_NAMES: dict[int, object] = {
    0x00: _M("8 位整数"),
    0x08: _M("字符串"),
    0x10: _M("16 位整数"),
    0x18: _M("32 位整数"),
    0x20: _M("未定义数据"),
    0x28: _M("目录"),
    0x30: _M("目录"),
}

# 内嵌 JPEG 标签：声明图片预览
_JPEG_TAGS = frozenset({0x2007, 0x2008})

# 文件格式（ImageFormat.FileFormat）
_IMAGE_FORMATS: dict[int, object] = {
    0x00010000: _M("JPEG（有损）"),
    0x00010002: _M("JPEG（无量化表）"),
    0x00010003: _M("JPEG（切换）"),
    0x00020001: "CRW",
}

# 白平衡（Canon WhiteBalance 的子集）
_WHITE_BALANCE: dict[int, object] = {
    0: _M("自动"),
    1: _M("日光"),
    2: _M("阴天"),
    3: _M("钨丝灯"),
    4: _M("荧光灯"),
    5: _M("闪光灯"),
    6: _M("自定义"),
    7: _M("黑白"),
    8: _M("阴影"),
    9: _M("手动色温"),
    15: _M("自定义"),
}

_COLOR_SPACES: dict[int, object] = {
    1: "sRGB",
    2: "Adobe RGB",
    0xFFFF: _M("未校准"),
}

_TARGET_IMAGE_TYPES: dict[int, object] = {
    0: _M("实拍主体"),
    1: _M("文档"),
}

_SHUTTER_RELEASE_METHODS: dict[int, object] = {
    0: _M("单张"),
    2: _M("连拍"),
}

_SHUTTER_RELEASE_TIMINGS: dict[int, object] = {
    0: _M("快门优先"),
    1: _M("对焦优先"),
}

# 常见 CRW 时代的机型 ID（Canon.pm canonModelID 子集）
_MODEL_IDS: dict[int, str] = {
    0x01100000: "PowerShot G2",
    0x01110000: "PowerShot S40",
    0x01120000: "PowerShot S30",
    0x01140000: "EOS D30",
    0x01190000: "PowerShot G3",
    0x01210000: "PowerShot S45",
    0x01290000: "PowerShot G5",
    0x01310000: "PowerShot S50",
    0x01370000: "PowerShot Pro1",
    0x01380000: "PowerShot S70",
    0x01390000: "PowerShot S60",
    0x01668000: "EOS D60",
    0x04040000: "PowerShot G1",
    0x80000168: "EOS 10D",
    0x80000175: "EOS 20D",
    0x80000213: "EOS 5D",
    0x80000234: "EOS 30D",
}

# ColorBalance（0x10a9）的 RGGB 分组：(起始下标, 字段名)
_WB_LEVELS = (
    (1, _M("白平衡系数（自动）")),
    (5, _M("白平衡系数（日光）")),
    (9, _M("白平衡系数（阴影）")),
    (13, _M("白平衡系数（阴天）")),
    (17, _M("白平衡系数（钨丝灯）")),
    (21, _M("白平衡系数（荧光灯）")),
    (25, _M("白平衡系数（闪光灯）")),
    (29, _M("白平衡系数（自定义）")),
    (33, _M("白平衡系数（色温）")),
    (37, _M("白平衡黑电平")),
)


class CrwStructureError(LazyStructureError):
    """CRW 结构无法解析（不是 CIFF 容器或路径不存在）。"""


def _tag_name(tag_id: int) -> object:
    return _TAG_NAMES.get(tag_id, "")


def _type_name(tag_type: int) -> object:
    return _TYPE_NAMES.get(tag_type, _M("数据"))


# ---------------------------------------------------------------------------
# 已知二进制记录的字段级解析（参照 ExifTool CanonRaw / Canon 标签定义）
# ---------------------------------------------------------------------------


def _read_u16(data, pos: int) -> int:
    return struct.unpack_from("<H", data, pos)[0]


def _read_s16(data, pos: int) -> int:
    return struct.unpack_from("<h", data, pos)[0]


def _read_u32(data, pos: int) -> int:
    return struct.unpack_from("<I", data, pos)[0]


def _read_s32(data, pos: int) -> int:
    return struct.unpack_from("<i", data, pos)[0]


def _read_f32(data, pos: int) -> float:
    return struct.unpack_from("<f", data, pos)[0]


def _cstring(data, start: int, end: int) -> str:
    raw = bytes(data[start:end])
    raw = raw.split(b"\x00", 1)[0]
    return raw.decode("utf-8", "replace").strip()


def _add_field(
    fields: list[dict],
    data,
    label: object,
    record_start: int,
    record_end: int,
    offset: int,
    size: int,
    text: object,
) -> None:
    """仅在字段完整落在记录区间内时添加，避免截断记录读到相邻数据。"""
    pos = record_start + offset
    if offset < 0 or size <= 0 or pos + size > record_end:
        return
    fields.append(field_descriptor(data, label, pos, size, text))


def _canon_ev(raw: int) -> float:
    """Canon 的 1/32 EV 编码（与 ExifTool CanonEv 一致）。"""
    sign = 1
    if raw < 0:
        raw = -raw
        sign = -1
    fraction = raw & 0x1F
    raw -= fraction
    if fraction == 0x0C:
        fraction = 0x20 / 3
    elif fraction == 0x14:
        fraction = 0x40 / 3
    return sign * (raw + fraction) / 0x20


def _aperture_from_ev(value: float) -> float:
    return math.exp(value * math.log(2) / 2)


def _format_exposure_time(seconds: float) -> str:
    if seconds <= 0:
        return "0 s"
    if seconds >= 1:
        return f"{seconds:.1f} s" if abs(seconds - round(seconds)) > 0.05 else f"{int(round(seconds))} s"
    return f"1/{round(1 / seconds)} s"


def _parse_image_info(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 28:
        return fields
    width, height = _read_u32(data, start), _read_u32(data, start + 4)
    _add_field(fields, data, _M("图像宽度"), start, end, 0, 4, f"{width} px")
    _add_field(fields, data, _M("图像高度"), start, end, 4, 4, f"{height} px")
    _add_field(
        fields, data, _M("像素宽高比"), start, end, 8, 4,
        f"{_read_f32(data, start + 8):.3f}",
    )
    _add_field(
        fields, data, _M("旋转"), start, end, 12, 4,
        f"{_read_s32(data, start + 12)}°",
    )
    _add_field(
        fields, data, _M("组件位深"), start, end, 16, 4,
        f"{_read_u32(data, start + 16)} bit",
    )
    _add_field(
        fields, data, _M("色彩位深"), start, end, 20, 4,
        f"{_read_u32(data, start + 20)} bit",
    )
    _add_field(
        fields, data, _M("色彩/黑白标记"), start, end, 24, 4,
        f"0x{_read_u32(data, start + 24):04X}",
    )
    return fields


def _parse_image_format(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 8:
        return fields
    code = _read_u32(data, start)
    _add_field(
        fields, data, _M("文件格式"), start, end, 0, 4,
        _IMAGE_FORMATS.get(code, f"{_M('未知格式')} 0x{code:08X}"),
    )
    _add_field(
        fields, data, _M("目标压缩比"), start, end, 4, 4,
        f"{_read_f32(data, start + 4):g}",
    )
    return fields


def _parse_exposure_info(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 12:
        return fields
    compensation = _read_f32(data, start)
    shutter_raw = _read_f32(data, start + 4)
    aperture_raw = _read_f32(data, start + 8)
    seconds = 1 / (2 ** shutter_raw) if abs(shutter_raw) < 100 else 0
    _add_field(
        fields, data, _M("曝光补偿"), start, end, 0, 4,
        f"{compensation:+.2f} EV",
    )
    _add_field(
        fields, data, _M("快门速度值"), start, end, 4, 4,
        _format_exposure_time(seconds),
    )
    _add_field(
        fields, data, _M("光圈值"), start, end, 8, 4,
        f"f/{2 ** (aperture_raw / 2):.1f}",
    )
    return fields


def _parse_flash_info(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 8:
        return fields
    _add_field(
        fields, data, _M("闪光指数"), start, end, 0, 4,
        f"{_read_f32(data, start):g}",
    )
    _add_field(
        fields, data, _M("闪光阈值"), start, end, 4, 4,
        f"{_read_f32(data, start + 4):g}",
    )
    return fields


def _parse_measured_ev(data, start: int, end: int) -> list[dict]:
    if end - start < 4:
        return []
    value = _read_f32(data, start) + 5
    return [field_descriptor(data, _M("测光 EV"), start, start + 4, f"{value:.2f} EV")]


def _parse_timestamp(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 4:
        return fields
    seconds = _read_u32(data, start)
    try:
        text = datetime.fromtimestamp(seconds, timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )
    except (OverflowError, OSError, ValueError):
        text = f"{seconds} (Unix)"
    _add_field(fields, data, _M("拍摄时间（UTC）"), start, end, 0, 4, text)
    if end - start >= 8:
        _add_field(
            fields, data, _M("时区偏移"), start, end, 4, 4,
            f"{_read_s32(data, start + 4) / 3600:+g} h",
        )
    if end - start >= 12:
        _add_field(
            fields, data, _M("时区信息"), start, end, 8, 4,
            f"0x{_read_u32(data, start + 8):08X}",
        )
    return fields


def _parse_make_model(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 6:
        return fields
    _add_field(
        fields, data, _M("相机厂商"), start, end, 0, 6,
        _cstring(data, start, start + 6),
    )
    if end - start > 6:
        _add_field(
            fields, data, _M("相机型号"), start, end, 6, end - start - 6,
            _cstring(data, start + 6, end),
        )
    return fields


def _parse_white_sample(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 12:
        return fields
    labels = (
        (2, _M("采样宽度")),
        (4, _M("采样高度")),
        (6, _M("左边框")),
        (8, _M("上边框")),
        (10, _M("采样位深")),
    )
    for offset, label in labels:
        _add_field(
            fields, data, label, start, end, offset, 2,
            f"{_read_u16(data, start + offset)}",
        )
    # 0x37 是 int16u 下标，BlackLevels 为 4 个 int16u
    black_offset = 0x37 * 2
    if black_offset + 8 <= end - start:
        levels = [
            _read_u16(data, start + black_offset + index * 2)
            for index in range(4)
        ]
        _add_field(
            fields, data, _M("黑电平"), start, end, black_offset, 8,
            ", ".join(str(value) for value in levels),
        )
    return fields


def _parse_decoder_table(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 16:
        return fields
    _add_field(
        fields, data, _M("解码表编号"), start, end, 0, 4,
        f"{_read_u32(data, start)}",
    )
    _add_field(
        fields, data, _M("压缩数据偏移"), start, end, 8, 4,
        f"0x{_read_u32(data, start + 8):08X}",
    )
    _add_field(
        fields, data, _M("压缩数据长度"), start, end, 12, 4,
        f"{_read_u32(data, start + 12):,} B",
    )
    return fields


def _parse_raw_jpg_info(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 10:
        return fields
    quality = _read_u16(data, start + 2)
    size = _read_u16(data, start + 4)
    quality_text = {1: "Economy", 2: "Normal", 3: "Fine", 5: "Superfine"}.get(
        quality, f"{quality}"
    )
    size_text = {0: "Large", 1: "Medium", 2: "Small"}.get(size, f"{size}")
    _add_field(fields, data, _M("JPEG 质量"), start, end, 2, 2, quality_text)
    _add_field(fields, data, _M("JPEG 尺寸"), start, end, 4, 2, size_text)
    _add_field(
        fields, data, _M("JPEG 宽度"), start, end, 6, 2,
        f"{_read_u16(data, start + 6)} px",
    )
    _add_field(
        fields, data, _M("JPEG 高度"), start, end, 8, 2,
        f"{_read_u16(data, start + 8)} px",
    )
    return fields


def _parse_shot_info(data, start: int, end: int) -> list[dict]:
    """CanonShotInfo（0x102a）：int16s 数组，取曝光/闪光常用项。"""
    fields: list[dict] = []

    def value(index: int) -> int | None:
        offset = index * 2
        if offset + 2 > end - start:
            return None
        return _read_s16(data, start + offset)

    auto_iso = value(1)
    if auto_iso is not None:
        _add_field(
            fields, data, _M("自动 ISO"), start, end, 2, 2,
            f"{round(math.exp(auto_iso / 32 * math.log(2)) * 100)}",
        )
    base_iso = value(2)
    if base_iso is not None:
        _add_field(
            fields, data, _M("基础 ISO"), start, end, 4, 2,
            f"ISO {round(math.exp(base_iso / 32 * math.log(2)) * 100 / 32)}",
        )
    measured = value(3)
    if measured is not None:
        _add_field(
            fields, data, _M("测光 EV"), start, end, 6, 2,
            f"{measured / 32 + 5:.2f} EV",
        )
    aperture = value(4)
    if aperture is not None and aperture > 0:
        _add_field(
            fields, data, _M("目标光圈"), start, end, 8, 2,
            f"f/{_aperture_from_ev(_canon_ev(aperture)):.2g}",
        )
    shutter = value(5)
    if shutter is not None:
        seconds = math.exp(-_canon_ev(shutter) * math.log(2))
        _add_field(
            fields, data, _M("目标快门"), start, end, 10, 2,
            _format_exposure_time(seconds),
        )
    compensation = value(6)
    if compensation is not None:
        _add_field(
            fields, data, _M("曝光补偿"), start, end, 12, 2,
            f"{_canon_ev(compensation):+.2f} EV",
        )
    white_balance = value(7)
    if white_balance is not None:
        _add_field(
            fields, data, _M("白平衡"), start, end, 14, 2,
            _WHITE_BALANCE.get(white_balance, f"{white_balance}"),
        )
    guide = value(13)
    if guide is not None and guide != -1:
        _add_field(
            fields, data, _M("闪光指数"), start, end, 26, 2,
            f"{guide / 32:g}",
        )
    flash_comp = value(15)
    if flash_comp is not None:
        _add_field(
            fields, data, _M("闪光曝光补偿"), start, end, 30, 2,
            f"{_canon_ev(flash_comp):+.2f} EV",
        )
    return fields


def _parse_color_balance(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    for index, label in _WB_LEVELS:
        offset = index * 2
        if offset + 8 > end - start:
            continue
        levels = [
            _read_s16(data, start + offset + item * 2) for item in range(4)
        ]
        _add_field(
            fields, data, label, start, end, offset, 8,
            ", ".join(str(value) for value in levels),
        )
    return fields


def _parse_measured_color(data, start: int, end: int) -> list[dict]:
    if end - start < 10:
        return []
    levels = [_read_u16(data, start + 2 + index * 2) for index in range(4)]
    return [
        field_descriptor(
            data, _M("实测 R/G/G/B"), start + 2, start + 10,
            ", ".join(str(value) for value in levels),
        )
    ]


def _parse_color_info2(data, start: int, end: int) -> list[dict]:
    """ColorInfo2（0x102c）里 ExifTool 注释已明确的 3 个字段。"""
    fields: list[dict] = []
    if end - start >= 78:
        _add_field(
            fields, data, _M("快门半按时间"), start, end, 66, 4,
            f"{_read_u32(data, start + 66)} ms",
        )
        _add_field(
            fields, data, _M("拍摄耗时"), start, end, 70, 4,
            f"{_read_u32(data, start + 70)} ms",
        )
        flag = _read_u16(data, start + 74)
        _add_field(
            fields, data, _M("自定义白平衡"), start, end, 74, 2,
            _M("开启") if flag else _M("关闭"),
        )
    return fields


def _parse_flash_parameters(data, start: int, end: int) -> list[dict]:
    fields: list[dict] = []
    if end - start < 8:
        return fields
    for index in range(4):
        _add_field(
            fields, data, _M(f"闪光参数 {index + 1}"), start, end,
            index * 2, 2, f"{_read_u16(data, start + index * 2)}",
        )
    return fields


def _simple_parser(label: object, kind: str, convert):
    size = 2 if kind in ("u16", "s16") else 4
    reader = {
        "u16": _read_u16,
        "s16": _read_s16,
        "u32": _read_u32,
        "s32": _read_s32,
        "f32": _read_f32,
    }[kind]

    def parse(data, start: int, end: int) -> list[dict]:
        if end - start < size:
            return []
        return [
            field_descriptor(
                data, label, start, start + size,
                convert(reader(data, start)),
            )
        ]

    return parse


def _string_parser(label: object):
    def parse(data, start: int, end: int) -> list[dict]:
        text = _cstring(data, start, end)
        if not text:
            return []
        return [field_descriptor(data, label, start, end, text)]

    return parse


def _model_id_text(value: int) -> str:
    return _MODEL_IDS.get(value, f"0x{value:08X}")


# 标签号 → 字段解析器；未列出的记录保留 Hex 与类型说明
_RECORD_PARSERS = {
    0x0805: _string_parser(_M("用户注释")),
    0x080B: _string_parser(_M("固件版本")),
    0x080C: _string_parser(_M("组件版本")),
    0x080D: _string_parser(_M("ROM 运行模式")),
    0x0810: _string_parser(_M("所有者名称")),
    0x0815: _string_parser(_M("图像类型")),
    0x0816: _string_parser(_M("原始文件名")),
    0x0817: _string_parser(_M("缩略图文件名")),
    0x080A: _parse_make_model,
    0x100A: _simple_parser(
        _M("目标图像类型"), "u16",
        lambda value: _TARGET_IMAGE_TYPES.get(value, f"0x{value:04X}"),
    ),
    0x1010: _simple_parser(
        _M("快门释放方式"), "u16",
        lambda value: _SHUTTER_RELEASE_METHODS.get(value, f"{value}"),
    ),
    0x1011: _simple_parser(
        _M("快门释放时机"), "u16",
        lambda value: _SHUTTER_RELEASE_TIMINGS.get(value, f"{value}"),
    ),
    0x101C: _simple_parser(_M("基础 ISO"), "u16", lambda value: f"ISO {value}"),
    0x1028: _parse_flash_parameters,
    0x102A: _parse_shot_info,
    0x102C: _parse_color_info2,
    0x1030: _parse_white_sample,
    0x10A9: _parse_color_balance,
    0x10AA: _parse_measured_color,
    0x10AE: _simple_parser(_M("色温"), "u16", lambda value: f"{value} K"),
    0x10B4: _simple_parser(
        _M("色彩空间"), "u16",
        lambda value: _COLOR_SPACES.get(value, f"0x{value:04X}"),
    ),
    0x10B5: _parse_raw_jpg_info,
    0x1803: _parse_image_format,
    0x1804: _simple_parser(_M("记录 ID"), "u32", lambda value: f"0x{value:08X}"),
    0x1806: _simple_parser(
        _M("自拍延时"), "u32", lambda value: f"{value / 1000:g} s"
    ),
    0x1807: _simple_parser(
        _M("目标距离"), "f32", lambda value: f"{value:g} mm"
    ),
    0x180B: _simple_parser(
        _M("序列号"), "u32",
        lambda value: f"{value} (0x{value:08X})",
    ),
    0x180E: _parse_timestamp,
    0x1810: _parse_image_info,
    0x1813: _parse_flash_info,
    0x1814: _parse_measured_ev,
    0x1817: _simple_parser(
        _M("文件编号"), "u32",
        lambda value: f"{value // 10000}-{value % 10000:04d}",
    ),
    0x1818: _parse_exposure_info,
    0x1834: _simple_parser(_M("机型 ID"), "u32", _model_id_text),
    0x1835: _parse_decoder_table,
    0x183B: _simple_parser(
        _M("序列号格式"), "u32",
        lambda value: {
            0x90000000: "Format 1",
            0xA0000000: "Format 2",
        }.get(value, f"0x{value:08X}"),
    ),
}


def _directory(
    ctx: dict, start: int, end: int
) -> tuple[int, int, bool] | None:
    """读取一个 CIFF 堆块末尾的目录：返回 (目录位置, 可用条目数, 是否截断)。"""
    data, size = ctx["data"], ctx["size"]
    start = max(0, start)
    end = min(end, size)
    if end - start < 6:
        return None
    position = start + _read_u32(data, end - 4)
    if position < start or position + 2 > end:
        return None
    declared = _read_u16(data, position)
    fits = max(0, (end - position - 2) // 10)
    return position, min(declared, fits), declared > fits


def _truncated(
    node_type: str, label: object, start: int, end: int, description: object
) -> dict:
    return {
        "type": node_type,
        "label": label,
        "start": start,
        "end": end,
        "description": description,
        "truncated": True,
    }


def _record_descriptor(
    ctx: dict, entry_pos: int, block_start: int, block_end: int, depth: int
) -> dict:
    """一条目录记录：子目录可展开，数据记录只给字节区间。"""
    data = ctx["data"]
    tag = _read_u16(data, entry_pos)
    size = _read_u32(data, entry_pos + 2)
    pointer = _read_u32(data, entry_pos + 6)
    label = f"0x{tag & 0x3FFF:04X}"

    if tag & 0x8000:
        return _truncated(
            "record", label, entry_pos, min(entry_pos + 10, block_end),
            _M("目录条目损坏（标签高位为 1）"),
        )

    tag_id = tag & 0x3FFF
    tag_type = (tag >> 8) & 0x38
    in_directory = bool(tag & 0x4000)
    name = _tag_name(tag_id)

    if in_directory:
        # 值内联在目录条目里（标签之后的 8 字节，即长度/偏移字段位置）
        start = min(entry_pos + 2, block_end)
        end = min(entry_pos + 10, block_end)
        parser = _RECORD_PARSERS.get(tag_id)
        fields = parser(data, start, end) if parser is not None else []
        description = _join(
            name or _M("未命名记录"),
            _M("已解析 {} 个字段", len(fields)) if fields else _type_name(tag_type),
            _M("目录内联值"),
        )
        node = data_descriptor(label, start, end, description, "record")
        if fields:
            node["container"] = True
            node["has_children"] = True
            node["child"] = ("fields", fields)
        return node

    if tag_type in (0x28, 0x30):
        start = block_start + pointer
        if start < block_start or start >= block_end:
            return _truncated(
                "folder", label, block_end, block_end,
                _M("偏移 0x{:X} 越界，已截断", pointer),
            )
        end = min(start + size, block_end)
        overrun = start + size > block_end
        if depth + 1 > MAX_DEPTH:
            node = data_descriptor(
                label, start, end,
                _join(name or _M("未命名目录"), _M("目录"),
                      _M("嵌套超过深度上限，不再展开")),
                "folder",
            )
            node["truncated"] = True
            return node
        table = _directory(ctx, start, end)
        if table is None:
            node = data_descriptor(
                label, start, end,
                _join(name or _M("未命名目录"), _M("目录不完整或偏移越界")),
                "folder",
            )
            node["truncated"] = True
            return node
        _position, count, cut = table
        description = _join(
            name or _M("未命名目录"),
            _M("目录"),
            _M("{} 个记录", count),
            _M("声明 {:,} B，已截断", size) if overrun else "",
            _M("（截断）") if cut else "",
        )
        return {
            "type": "folder",
            "label": label,
            "start": start,
            "end": end,
            "description": description,
            "container": count > 0,
            "has_children": count > 0,
            "truncated": overrun or cut,
            "child": ("records", start, end, depth + 1),
        }

    start = block_start + pointer
    if start < block_start or start >= block_end:
        return _truncated(
            "record", label, block_end, block_end,
            _M("偏移 0x{:X} 越界，已截断", pointer),
        )
    end = min(start + size, block_end)
    overrun = start + size > block_end
    parser = _RECORD_PARSERS.get(tag_id)
    fields = parser(data, start, end) if parser is not None else []
    description = _join(
        name or _M("未命名记录"),
        _M("已解析 {} 个字段", len(fields)) if fields else _type_name(tag_type),
        _M("{:,} B", size),
        _M("声明 {:,} B，已截断", size) if overrun else "",
    )
    preview = mime = ""
    if (
        tag_id in _JPEG_TAGS
        and end - start >= 2
        and bytes(data[start:start + 2]) == b"\xff\xd8"
    ):
        preview, mime = "image", "image/jpeg"
    node = data_descriptor(
        label, start, end, description, "record", preview=preview, mime=mime
    )
    if fields:
        node["container"] = True
        node["has_children"] = True
        node["child"] = ("fields", fields)
    if overrun:
        node["truncated"] = True
    return node


def _records(ctx: dict, start: int, end: int, depth: int):
    """枚举一个堆块目录里的记录（惰性）；损坏/超限只补一个截断节点。"""
    table = _directory(ctx, start, end)
    if table is None:
        yield _truncated(
            "record", _M("目录"), min(start, ctx["size"]), min(end, ctx["size"]),
            _M("目录不完整或偏移越界"),
        )
        return
    position, count, truncated = table
    limit = min(end, ctx["size"])
    scanned = 0
    for index in range(count):
        if scanned >= MAX_RECORDS or ctx["deadline"].due():
            truncated = True
            break
        entry_pos = position + 2 + index * 10
        if entry_pos + 10 > limit:
            truncated = True
            break
        scanned += 1
        yield _record_descriptor(ctx, entry_pos, start, limit, depth)
    if truncated:
        yield _truncated(
            "record", _M("记录过多，已截断"), limit, limit,
            _M("记录过多，已截断"),
        )


def _header_descriptor(ctx: dict) -> dict:
    """CRW 文件头：头长度、签名与根目录位置。"""
    data, size = ctx["data"], ctx["size"]
    header_len = ctx["header_len"]
    table = _directory(ctx, header_len, size)
    position = table[0] if table else header_len
    count = table[1] if table else 0
    cut = table[2] if table else True
    fields = [
        field_descriptor(data, "Signature", 0, 2, "II · CIFF"),
        field_descriptor(data, _M("头长度"), 2, 4, _M("{:,} B", header_len)),
        field_descriptor(data, "Signature", 6, 8, ctx["signature"].decode("ascii", "replace")),
        field_descriptor(data, _M("根目录"), max(0, size - 4), 4, _M("目录 @ 0x{:X}", position)),
    ]
    description = _join(
        _M("CIFF 容器"),
        _M("头 {:,} B", header_len),
        _M("目录 @ 0x{:X}", position),
        _M("{} 个记录", count),
        _M("（截断）") if cut else "",
    )
    return {
        "type": "header",
        "label": "CRW Header",
        "start": 0,
        "end": min(header_len, size),
        "description": description,
        "container": True,
        "has_children": True,
        "child": ("fields", fields),
    }


def _root_children(ctx: dict):
    yield _header_descriptor(ctx)
    yield from _records(ctx, ctx["header_len"], ctx["size"], 0)


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _root_children(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    if child[0] == "fields":
        return iter(child[1])
    if child[0] == "records":
        return _records(ctx, child[1], child[2], child[3])
    return iter(())


def _root_descriptor(ctx: dict, size: int) -> dict:
    table = _directory(ctx, ctx["header_len"], size)
    count = table[1] if table else 0
    description = _join(
        _M("CIFF 容器"),
        _M("{} 个记录", count),
        _M("按需展开"),
        _M("（截断）") if table is None or table[2] else "",
    )
    return {
        "type": "crw",
        "label": "CRW",
        "start": 0,
        "end": size,
        "description": description,
        "container": True,
        "has_children": True,
    }


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < HEADER_SIZE:
        raise CrwStructureError(_M("CRW 头被截断（不足 26 字节）"))
    signature = bytes(data[6:14])
    if bytes(data[:2]) != b"II" or signature not in (b"HEAPCCDR", b"HEAPJPGM"):
        raise CrwStructureError(
            _M("不是有效的 CRW 文件（缺少 II / HEAPCCDR 文件头）")
        )
    header_len = _read_u32(data, 2)
    if header_len < HEADER_SIZE or header_len >= size:
        raise CrwStructureError(_M("CIFF 头长度 {:,} B 不合理", header_len))
    return {
        "data": data,
        "size": size,
        "deadline": deadline,
        "header_len": header_len,
        "signature": signature,
    }


def _iter_preview_records(ctx: dict, start: int, end: int, depth: int):
    """递归找声明为图片预览的记录（0x2007 原图 / 0x2008 缩略图）。"""
    for desc in _records(ctx, start, end, depth):
        meta = desc.get("data")
        if isinstance(meta, dict) and meta.get("preview") == "image":
            yield desc
        child = desc.get("child")
        if desc.get("type") == "folder" and child and child[0] == "records":
            yield from _iter_preview_records(ctx, child[1], child[2], child[3])


def preview_jpeg(path: Path) -> tuple[bytes, str]:
    """从 CIFF 记录里取最大的完整内嵌 JPEG，供图片预览 Tab 直接出图。

    ``/raw`` 下发的是 CRW 容器本身，浏览器无法解码；这里按目录记录的真实
    偏移与长度取 0x2007 / 0x2008 的字节，校验 SOI/EOI 后再返回 image/jpeg。
    """
    with bytes_view.mapped(path) as data:
        ctx = _context(data, len(data), ProbeDeadline())
        best = b""
        for desc in _iter_preview_records(ctx, ctx["header_len"], ctx["size"], 0):
            raw = jpeg_bytes(data, desc["start"], desc["end"])
            if raw and len(raw) > len(best):
                best = raw
    if not best:
        raise CrwStructureError(_M("未找到可用的内嵌 JPEG 预览"))
    return best, "image/jpeg"


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）CRW 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=CrwStructureError,
        format="crw",
        references=CRW_REFERENCES,
        empty_message=_M("文件为空，无法解析 CRW 结构"),
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
        value_supported=False,
    )
