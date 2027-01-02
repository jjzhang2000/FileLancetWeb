"""RAR 结构适配器：按头部链逐块展开，每次只返回一层子项。

RAR 有两种互不兼容的容器：RAR 1.5–4.x 的「短块头」（7 字节定长前缀 + 各自的
定长正文）与 RAR 5.0 起的「vint 头」（CRC32 + 变长整数头）。适配器在 ``_context``
里按文件头签名分流，分别走 ``_rar5_header`` / ``_rar4_header``，其余部分共用同一套
节点拼装与分页逻辑。

层级：

- 根 → 签名 + 头部链上的每个块（主头部、文件/服务头部、结束头）；
- 文件条目 → 头部字段 + 数据区；数据区不在树里内联 hexdump，交给节点框按需
  读取（存储条目可直接预览 / 解压结构，压缩条目只给 Hex 与可读说明）；
- RAR 5.0 文件/服务头部的扩展区按记录类型拆开（加密、哈希、时间、版本、重定向、
  Unix 属主、服务数据），未知类型保留字节区间与 Hex。

事实来源（官方与权威实现）：

- RAR 5.0 的签名、vint 编码、通用块格式、各块字段与压缩信息位域：RARLAB 官方
  技术说明 https://www.rarlab.com/technote.htm；
- RAR 1.5–4.x 的块头、文件头字段顺序、``LONG_BLOCK`` 的数据区大小、结束头可选
  字段、扩展时间编码：UnRAR 源码 ``arcread.cpp`` / ``headers.hpp``（RARLAB 发布的
  官方实现）。

容错约定（不抛原生异常、不整包解压）：

- 头部大小越界、字段截断、名称越界、数据区越过文件末尾都产出 truncated 节点或
  可读说明，不越界读取；
- 头部链按「头部大小 + 数据区大小」前进，算出的下一块位置不大于当前位置即停止；
  单个文件最多扫描 ``MAX_BLOCKS`` 个块，避免损坏文件造成死循环；
- RAR 5.0 加密头之后的所有头部都是 AES 加密的，遇到即停止并给可读说明；
- 只有存储（未压缩）、非分卷、非加密的条目才提供解压数据，其余只给结构；
  解压输入上限 8 MB，输出上限由调用方给出（文本预览 256 KB / 结构 4 MB）。
"""

from __future__ import annotations

import datetime
import zlib
from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    join_text as _join,
    u16le as _read_u16,
    u32le as _read_u32,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "RAR 4.x 签名（7 字节）": "RAR 4.x signature (7 bytes)",
    "RAR 5.0 签名（8 字节）": "RAR 5.0 signature (8 bytes)",
    "不是有效的 RAR 文件（文件头签名不符）": (
        "Not a valid RAR file (header signature mismatch)"
    ),
    "文件为空，无法解析 RAR 结构": "File is empty; RAR structure cannot be parsed",
    "主头部": "Main archive header",
    "服务头 {}": "Service header {}",
    "结束头": "End of archive header",
    "加密头": "Archive encryption header",
    "未知块": "Unknown block",
    "头部被截断": "Header is truncated",
    "头部大小 {} 小于最小块长": "Header size {} is below the minimum block length",
    "头部越过文件末尾（已截断）": "Header runs past end of file (truncated)",
    "头部字段越界（已截断）": "Header field runs past end of file (truncated)",
    "名称长度 {} 越界（已截断）": "Name length {} is out of range (truncated)",
    "头部链断裂（下一块位置不大于当前位置）": (
        "Header chain is broken (next block does not advance)"
    ),
    "头部已加密，无法继续解析后续头部": (
        "Headers are encrypted; the rest of the archive cannot be parsed"
    ),
    "头部链未走完（已到扫描上限 {} 块）": (
        "Header chain stopped at the scan limit of {} blocks"
    ),
    "（无名条目）": "(unnamed entry)",
    "目录": "Directory",
    "存储（无压缩）": "Stored (no compression)",
    "压缩级别 {}": "Compression level {}",
    "压缩算法版本 {}（RAR {} 起可解）": (
        "Compression algorithm version {} (needs RAR {} or newer)"
    ),
    "字典大小 {} KB": "Dictionary size {} KB",
    "方法 0x{:02X}": "Method 0x{:02X}",
    "大小未知": "Unknown size",
    "加密": "Encrypted",
    "分卷": "Multivolume",
    "分卷续块": "Split across volumes",
    "固实": "Solid",
    "锁定": "Locked",
    "恢复记录": "Recovery record",
    "非最后一卷": "Not the last volume",
    "数据 CRC": "Archive data CRC",
    "保留空间": "Reserved space",
    "快速打开数据": "Quick open data",
    "CRC 不符": "CRC mismatch",
    "压缩条目暂不支持解压": "Compressed RAR entries cannot be extracted here",
    "分卷条目无法单独解压": "Split-volume entries cannot be extracted on their own",
    "条目已加密，无法解压": "Entry is encrypted and cannot be extracted",
    "压缩数据 {:,} B 超过解压上限": (
        "Packed data {:,} B exceeds the extraction limit"
    ),
    "数据区越过文件末尾（已截断）": "Data area runs past end of file (truncated)",
    "数据": "Data",
    "压缩数据 {:,} B": "Packed data {:,} B",
    "扩展区存在": "Extra area present",
    "数据区存在": "Data area present",
    "更新时跳过": "Skip when updating",
    "续前卷": "Continues from previous volume",
    "续后卷": "Continues in next volume",
    "依赖前一块": "Depends on previous block",
    "保留子块": "Preserve child block",
    "注释": "Comment",
    "大文件": "Large file",
    "Unicode 名称": "Unicode name",
    "盐值": "Salt",
    "版本": "Version",
    "扩展时间": "Extended time",
    "长块": "Long block",
    "跳过未知": "Skip if unknown",
    "其余位": "Other bits",
    "无标志": "no flags",
    "未定义位": "undefined bits",
    "保护记录": "Recovery record block",
    "AV 签名": "Authenticity verification",
    "首卷": "First volume",
    # 头部字段
    "头部 CRC32": "Header CRC32",
    "头部 CRC16": "Header CRC16",
    "头部大小": "Header size",
    "头部类型": "Header type",
    "头部标志": "Header flags",
    "扩展区大小": "Extra area size",
    "数据区大小": "Data area size",
    "归档标志": "Archive flags",
    "卷号": "Volume number",
    "文件标志": "File flags",
    "原始大小": "Unpacked size",
    "属性": "Attributes",
    "修改时间": "Modification time",
    "数据 CRC32": "Data CRC32",
    "压缩信息": "Compression information",
    "宿主系统": "Host OS",
    "名称长度": "Name length",
    "文件名": "File name",
    "压缩信息位": "Compression information bits",
    "结束标志": "End of archive flags",
    "扩展区": "Extra area",
    "{} 条记录": "{} records",
    "扩展记录 0x{:02X}（{:,} B）": "Extra record 0x{:02X} ({:,} B)",
    "扩展记录被截断": "Extra record is truncated",
    # RAR 5.0 扩展记录
    "文件加密": "File encryption",
    "文件哈希": "File hash",
    "文件时间": "File time",
    "文件版本": "File version",
    "文件系统重定向": "File system redirection",
    "Unix 属主": "Unix owner",
    "服务数据": "Service data",
    "加密版本": "Encryption version",
    "加密标志": "Encryption flags",
    "KDF 次数": "KDF count",
    "初始向量": "Initialisation vector",
    "校验值": "Check value",
    "密钥相关校验": "Key-dependent checksum",
    "哈希类型": "Hash type",
    "BLAKE2sp": "BLAKE2sp",
    "时间标志": "Time flags",
    "创建时间": "Creation time",
    "访问时间": "Access time",
    "归档时间": "Archive time",
    "版本号": "Version number",
    "重定向类型": "Redirection type",
    "链接目标": "Link target",
    "属主标志": "Owner flags",
    "用户名": "User name",
    "组名": "Group name",
    "用户 ID": "User ID",
    "组 ID": "Group ID",
    "标志": "Flags",
    "保留字段": "Reserved",
    "恢复记录偏移": "Recovery record offset",
    "恢复记录偏移 {:,}": "Recovery record offset {:,}",
    "卷号 {}": "Volume number {}",
    "压缩大小": "Packed size",
    "文件 CRC32": "File CRC32",
    "解压版本": "Unpack version",
    "结束记录 CRC": "Archive CRC",
    "卷号/保留": "Volume number / reserved",
    "旧式注释": "Old-style comment",
    "注释大小": "Comment size",
    "注释 CRC": "Comment CRC",
    "扩展时间标志": "Extended time flags",
    "时间精度": "Time precision",
})

RAR_REFERENCES = (
    StructureReference(
        label="RAR 5.0 归档格式（RARLAB 官方技术说明）",
        label_en="RAR 5.0 archive format (RARLAB technical note)",
        url="https://www.rarlab.com/technote.htm",
    ),
    StructureReference(
        label="UnRAR 源码（RARLAB 官方实现，含 RAR 1.5–4.x 结构）",
        label_en="UnRAR source (RARLAB's own implementation, incl. RAR 1.5–4.x)",
        url="https://www.rarlab.com/rar_add.htm",
    ),
)

RAR4_SIGNATURE = b"Rar!\x1a\x07\x00"
RAR5_SIGNATURE = b"Rar!\x1a\x07\x01\x00"
SIGNATURES = (RAR4_SIGNATURE, RAR5_SIGNATURE)

# RAR 5.0 头部类型（技术说明 Archive blocks 一节）
HEAD5_MAIN = 1
HEAD5_FILE = 2
HEAD5_SERVICE = 3
HEAD5_CRYPT = 4
HEAD5_END = 5

# RAR 5.0 通用头部标志
HFL_EXTRA = 0x0001
HFL_DATA = 0x0002
HFL_SPLIT_BEFORE = 0x0008
HFL_SPLIT_AFTER = 0x0010
HFL_CHILD = 0x0020

# RAR 5.0 文件标志
FFL_DIRECTORY = 0x0001
FFL_TIME = 0x0002
FFL_CRC = 0x0004
FFL_UNKNOWN_SIZE = 0x0008

# RAR 1.5–4.x 头部类型（UnRAR headers.hpp 的 HEADER_TYPE）
HEAD4_MAIN = 0x73
HEAD4_FILE = 0x74
HEAD4_COMMENT = 0x75
HEAD4_AV = 0x76
HEAD4_OLDSERVICE = 0x77
HEAD4_PROTECT = 0x78
HEAD4_SIGN = 0x79
HEAD4_SERVICE = 0x7A
HEAD4_END = 0x7B

# RAR 1.5–4.x 主头部标志
MHD_VOLUME = 0x0001
MHD_COMMENT = 0x0002
MHD_LOCK = 0x0004
MHD_SOLID = 0x0008
MHD_PACK_COMMENT = 0x0010
MHD_AV = 0x0020
MHD_PROTECT = 0x0040
MHD_PASSWORD = 0x0080
MHD_FIRSTVOLUME = 0x0100

# RAR 1.5–4.x 文件头部标志
LHD_SPLIT_BEFORE = 0x0001
LHD_SPLIT_AFTER = 0x0002
LHD_PASSWORD = 0x0004
LHD_COMMENT = 0x0008
LHD_SOLID = 0x0010
LHD_WINDOWMASK = 0x00E0
LHD_DIRECTORY = 0x00E0
LHD_LARGE = 0x0100
LHD_UNICODE = 0x0200
LHD_SALT = 0x0400
LHD_VERSION = 0x0800
LHD_EXTTIME = 0x1000
SKIP_IF_UNKNOWN = 0x4000
LONG_BLOCK = 0x8000

# RAR 1.5–4.x 头部类型 → RAR 5.0 的通用类型（UnRAR ``ReadHeader15`` 同样做这个映射）
_RAR4_TYPE_MAP = {
    HEAD4_MAIN: HEAD5_MAIN,
    HEAD4_FILE: HEAD5_FILE,
    HEAD4_SERVICE: HEAD5_SERVICE,
    HEAD4_END: HEAD5_END,
}

# 宿主系统编号（UnRAR headers.hpp 的 HOST_SYSTEM）
_HOST4_NAMES: dict[int, str] = {
    0: "MS-DOS",
    1: "OS/2",
    2: "Windows",
    3: "Unix",
    4: "macOS",
    5: "BeOS",
}
_HOST5_NAMES: dict[int, str] = {0: "Windows", 1: "Unix"}

# 单个文件最多扫描的块数：损坏文件的头部链不会无限循环
MAX_BLOCKS = 100_000

# 解压读取的输入上限：单条目超过该值只给字节节点，绝不整包解压
MAX_INFLATE_INPUT = 8 * 1024 * 1024
# 列表阶段对存储条目做 CRC 校验的上限
STORED_CRC_MAX_BYTES = 4096

_RAR5_HEADER_FLAGS = (
    (HFL_EXTRA, _M("扩展区存在")),
    (HFL_DATA, _M("数据区存在")),
    (0x0004, _M("更新时跳过")),
    (HFL_SPLIT_BEFORE, _M("续前卷")),
    (HFL_SPLIT_AFTER, _M("续后卷")),
    (HFL_CHILD, _M("依赖前一块")),
    (0x0040, _M("保留子块")),
)

_RAR5_FILE_FLAGS = (
    (FFL_DIRECTORY, _M("目录")),
    (FFL_TIME, _M("修改时间")),
    (FFL_CRC, _M("数据 CRC32")),
    (FFL_UNKNOWN_SIZE, _M("大小未知")),
)

_RAR4_FILE_FLAGS = (
    (LHD_SPLIT_BEFORE, _M("续前卷")),
    (LHD_SPLIT_AFTER, _M("续后卷")),
    (LHD_PASSWORD, _M("加密")),
    (LHD_COMMENT, _M("注释")),
    (LHD_SOLID, _M("固实")),
    (LHD_LARGE, _M("大文件")),
    (LHD_UNICODE, _M("Unicode 名称")),
    (LHD_SALT, _M("盐值")),
    (LHD_VERSION, _M("版本")),
    (LHD_EXTTIME, _M("扩展时间")),
    (SKIP_IF_UNKNOWN, _M("跳过未知")),
    (LONG_BLOCK, _M("长块")),
)

_RAR4_MAIN_FLAGS = (
    (MHD_VOLUME, _M("分卷")),
    (MHD_COMMENT, _M("注释")),
    (MHD_LOCK, _M("锁定")),
    (MHD_SOLID, _M("固实")),
    (MHD_PACK_COMMENT, _M("快速打开数据")),
    (MHD_AV, _M("AV 签名")),
    (MHD_PROTECT, _M("恢复记录")),
    (MHD_PASSWORD, _M("加密")),
    (MHD_FIRSTVOLUME, _M("首卷")),
)

# 结束头的标志位（UnRAR headers.hpp 的 EARC_*）
_RAR4_END_FLAGS = (
    (0x0001, _M("非最后一卷")),
    (0x0002, _M("数据 CRC")),
    (0x0004, _M("保留空间")),
    (0x0008, _M("卷号")),
)

# 字典窗口位（LHD_WINDOWMASK）→ 字典大小，其中 0x00E0 表示目录
_RAR4_WINDOW_SIZES = {
    0x0000: 64,
    0x0020: 128,
    0x0040: 256,
    0x0060: 512,
    0x0080: 1024,
    0x00A0: 2048,
    0x00C0: 4096,
}

# RAR 5.0 扩展区记录类型（技术说明 File and service headers → Extra record types）
_EXTRA_TAGS: dict[int, object] = {
    0x01: _M("文件加密"),
    0x02: _M("文件哈希"),
    0x03: _M("文件时间"),
    0x04: _M("文件版本"),
    0x05: _M("文件系统重定向"),
    0x06: _M("Unix 属主"),
    0x07: _M("服务数据"),
}


class RarStructureError(LazyStructureError):
    """RAR 结构无法解析（不是 RAR、格式错误或路径不存在）。"""


def _hex_head(raw: bytes) -> str:
    return " ".join(f"{byte:02X}" for byte in raw)


def _vint(data, pos: int, end: int) -> tuple[int, int] | None:
    """RAR 5.0 变长整数：低 7 位存数据、最高位是续读标志；越界返回 None。"""
    value = 0
    shift = 0
    cursor = pos
    while cursor < end and shift <= 63:
        byte = data[cursor]
        cursor += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, cursor
        shift += 7
    return None


def _unix_time_text(timestamp: int) -> str:
    """Unix 秒 → UTC 文本；越界时退回原始数值。"""
    try:
        stamp = datetime.datetime.fromtimestamp(timestamp, datetime.timezone.utc)
    except (OverflowError, OSError, ValueError):
        return f"{timestamp}"
    return stamp.strftime("%Y-%m-%d %H:%M:%S UTC")


def _dos_datetime(date: int, time_value: int) -> str:
    """MS-DOS 日期/时间 → ``YYYY-MM-DD HH:MM:SS``；非法组合返回空串。"""
    if not date:
        return ""
    year = 1980 + (date >> 9)
    month = (date >> 5) & 0x0F
    day = date & 0x1F
    hour = time_value >> 11
    minute = (time_value >> 5) & 0x3F
    second = (time_value & 0x1F) * 2
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60):
        return ""
    return f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}:{second:02d}"


def _field(data, label: object, pos: int, length: int, text: object) -> dict:
    return lazy_common.field_descriptor(data, label, pos, length, text)


def _flag_text(mask: int, table) -> object:
    """标志位 → ``0x0007（扩展区 · 数据区 · …）``；没有已知位时只给十六进制。"""
    parts = [label for bit, label in table if mask & bit]
    prefix = f"0x{mask:04X}"
    if not parts:
        return i18n.join("", prefix, "（", _M("无标志") if mask == 0 else _M("未定义位"), "）")
    return i18n.join("", prefix, "（", i18n.join(" · ", *parts), "）")


def _rar4_file_flag_text(flags: int) -> object:
    """RAR 1.5–4.x 文件头标志：窗口位 0x00E0 单独表示目录，其余取值是字典大小。"""
    window = flags & LHD_WINDOWMASK
    if window == LHD_DIRECTORY:
        window_text: object = _M("目录")
    else:
        window_text = _M("字典大小 {} KB", _RAR4_WINDOW_SIZES.get(window, 0))
    parts: list[object] = [
        label for bit, label in _RAR4_FILE_FLAGS if flags & bit
    ]
    parts.insert(0, window_text)
    return i18n.join("", f"0x{flags:04X}", "（", i18n.join(" · ", *parts), "）")


def _emit(info: dict, data, label: object, pos: int, end: int, text: object) -> None:
    info["fields"].append(_field(data, label, pos, max(0, end - pos), text))


# ---------------------------------------------------------------------------
# RAR 5.0 头部
# ---------------------------------------------------------------------------


def _rar5_compression(value: int) -> dict:
    """压缩信息位域（技术说明 File header → Compression information）。"""
    return {
        "version": value & 0x003F,
        "solid": bool(value & 0x0040),
        "method": (value & 0x0380) >> 7,
        "dict_bits": (value & 0x7C00) >> 11,
    }


def _rar5_compression_text(info: dict) -> object:
    """压缩信息的可读摘要：存储 / 压缩级别 N + 算法版本 + 字典大小。"""
    if info["method"] == 0:
        return _M("存储（无压缩）")
    parts: list[object] = [
        _M("压缩级别 {}", info["method"]),
        _M(
            "压缩算法版本 {}（RAR {} 起可解）",
            info["version"],
            5 + info["version"],
        ),
    ]
    if info["dict_bits"]:
        parts.append(_M("字典大小 {} KB", (128 * 1024 * (2 ** min(info["dict_bits"], 23))) // 1024))
    if info["solid"]:
        parts.append(_M("固实"))
    return _join(*parts)


def _rar5_header(data, size: int, pos: int) -> dict:
    """解析一个 RAR 5.0 头部；任何越界都只标记截断，不抛异常。

    布局（技术说明 General archive block format）：头部 CRC32（4 B）之后是
    「头部大小」vint，再往后 ``头部大小`` 字节才是头部数据；数据区在头部之后。
    """
    info: dict = {
        "pos": pos,
        "next": pos,
        "type": 0,
        "flags": 0,
        "fields": [],
        "truncated": False,
        "note": "",
        "data_start": pos,
        "data_end": pos,
        "data_size": 0,
        "extra_start": pos,
        "extra_end": pos,
        "extra_records": [],
        "encrypted": False,
        "split": False,
    }
    if pos + 5 > size:
        info["truncated"] = True
        info["note"] = _M("头部越过文件末尾（已截断）")
        info["next"] = size
        return info

    info["crc"] = _read_u32(data, pos)
    _emit(info, data, _M("头部 CRC32"), pos, pos + 4, f"0x{info['crc']:08X}")

    parsed = _vint(data, pos + 4, size)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _M("头部字段越界（已截断）")
        info["next"] = size
        return info
    header_size, cursor = parsed
    info["header_size"] = header_size
    _emit(info, data, _M("头部大小"), pos + 4, cursor, f"{header_size:,} B")

    header_end = cursor + header_size
    info["header_end"] = min(header_end, size)
    if header_end > size:
        info["truncated"] = True
        info["note"] = _M("头部越过文件末尾（已截断）")
        info["next"] = size
        return info
    if header_size < 2:
        info["truncated"] = True
        info["note"] = _M("头部大小 {} 小于最小块长", header_size)
        info["next"] = header_end
        return info

    body = cursor
    parsed = _vint(data, body, header_end)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _M("头部字段越界（已截断）")
        info["next"] = header_end
        return info
    info["type"], body = parsed
    _emit(info, data, _M("头部类型"), cursor, body, _rar5_type_text(info["type"]))

    parsed = _vint(data, body, header_end)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _M("头部字段越界（已截断）")
        info["next"] = header_end
        return info
    flags_start = body
    info["flags"], body = parsed
    _emit(info, data, _M("头部标志"), flags_start, body, _flag_text(info["flags"], _RAR5_HEADER_FLAGS))

    info["extra_size"] = 0
    info["data_size"] = 0
    if info["flags"] & HFL_EXTRA:
        parsed = _vint(data, body, header_end)
        if parsed is None:
            info["truncated"] = True
            info["note"] = _M("头部字段越界（已截断）")
            info["next"] = header_end
            return info
        start = body
        info["extra_size"], body = parsed
        _emit(info, data, _M("扩展区大小"), start, body, f"{info['extra_size']:,} B")
    if info["flags"] & HFL_DATA:
        parsed = _vint(data, body, header_end)
        if parsed is None:
            info["truncated"] = True
            info["note"] = _M("头部字段越界（已截断）")
            info["next"] = header_end
            return info
        start = body
        info["data_size"], body = parsed
        _emit(info, data, _M("数据区大小"), start, body, f"{info['data_size']:,} B")

    # 扩展区占据头部末尾的 Extra area size 字节
    info["extra_end"] = header_end
    info["extra_start"] = max(body, header_end - info["extra_size"])
    info["data_start"] = header_end
    info["data_end"] = min(header_end + info["data_size"], size)
    if header_end + info["data_size"] > size:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("数据区越过文件末尾（已截断）"))
    info["next"] = info["data_end"]

    if info["extra_size"]:
        info["extra_records"] = _scan_extras(data, info["extra_start"], info["extra_end"])
        info["encrypted"] = any(record["type"] == 0x01 for record in info["extra_records"])

    if info["type"] in (HEAD5_FILE, HEAD5_SERVICE):
        _rar5_file_fields(data, info, body, info["extra_start"])
    elif info["type"] == HEAD5_MAIN:
        _rar5_main_fields(data, info, body, info["extra_start"])
    elif info["type"] == HEAD5_END:
        parsed = _vint(data, body, info["extra_start"])
        if parsed is not None:
            start = body
            info["end_flags"], body = parsed
            _emit(
                info,
                data,
                _M("结束标志"),
                start,
                body,
                _M("非最后一卷") if info["end_flags"] & 0x0001 else f"0x{info['end_flags']:04X}",
            )
    elif info["type"] == HEAD5_CRYPT:
        _rar5_crypt_fields(data, info, body, info["extra_start"])

    info["split"] = bool(info["flags"] & (HFL_SPLIT_BEFORE | HFL_SPLIT_AFTER))
    return info


def _rar5_type_text(value: int) -> object:
    names = {
        HEAD5_MAIN: _M("主头部"),
        HEAD5_FILE: _M("文件条目"),
        HEAD5_SERVICE: _M("服务头"),
        HEAD5_CRYPT: _M("加密头"),
        HEAD5_END: _M("结束头"),
    }
    name = names.get(value)
    return i18n.join(" · ", f"{value}", name) if name is not None else f"{value}"


def _rar5_main_fields(data, info: dict, cursor: int, limit: int) -> None:
    parsed = _vint(data, cursor, limit)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
        return
    start = cursor
    info["archive_flags"], cursor = parsed
    _emit(
        info,
        data,
        _M("归档标志"),
        start,
        cursor,
        _flag_text(
            info["archive_flags"],
            (
                (0x0001, _M("分卷")),
                (0x0002, _M("卷号")),
                (0x0004, _M("固实")),
                (0x0008, _M("恢复记录")),
                (0x0010, _M("锁定")),
            ),
        ),
    )
    if info["archive_flags"] & 0x0002:
        parsed = _vint(data, cursor, limit)
        if parsed is None:
            info["truncated"] = True
            info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
            return
        start = cursor
        info["volume"], cursor = parsed
        _emit(info, data, _M("卷号"), start, cursor, f"{info['volume']}")


def _rar5_crypt_fields(data, info: dict, cursor: int, limit: int) -> None:
    """加密头：加密版本 / 标志 / KDF 次数 / 盐值 / 校验值（技术说明）。"""
    parsed = _vint(data, cursor, limit)
    if parsed is None:
        info["truncated"] = True
        return
    start = cursor
    info["enc_version"], cursor = parsed
    _emit(info, data, _M("加密版本"), start, cursor, f"{info['enc_version']}（AES-256）")
    parsed = _vint(data, cursor, limit)
    if parsed is None:
        info["truncated"] = True
        return
    start = cursor
    info["enc_flags"], cursor = parsed
    _emit(
        info,
        data,
        _M("加密标志"),
        start,
        cursor,
        _flag_text(info["enc_flags"], ((0x0001, _M("校验值")),)),
    )
    if cursor < limit:
        _emit(info, data, _M("KDF 次数"), cursor, cursor + 1, f"2^{data[cursor]}")
        cursor += 1
    if cursor + 16 <= limit:
        _emit(info, data, _M("盐值"), cursor, cursor + 16, _hex_head(bytes(data[cursor:cursor + 16])))
        cursor += 16
    if info["enc_flags"] & 0x0001 and cursor + 12 <= limit:
        _emit(info, data, _M("校验值"), cursor, cursor + 12, _hex_head(bytes(data[cursor:cursor + 12])))


def _rar5_file_fields(data, info: dict, cursor: int, limit: int) -> None:
    """文件/服务头正文：标志、大小、属性、时间、CRC、压缩信息、宿主、名称。"""
    parsed = _vint(data, cursor, limit)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
        return
    start = cursor
    info["file_flags"], cursor = parsed
    _emit(
        info,
        data,
        _M("文件标志"),
        start,
        cursor,
        _flag_text(info["file_flags"], _RAR5_FILE_FLAGS),
    )

    parsed = _vint(data, cursor, limit)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
        return
    start = cursor
    info["unpacked"], cursor = parsed
    text = (
        _M("大小未知")
        if info["file_flags"] & FFL_UNKNOWN_SIZE
        else f"{info['unpacked']:,} B"
    )
    _emit(info, data, _M("原始大小"), start, cursor, text)

    parsed = _vint(data, cursor, limit)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
        return
    start = cursor
    info["attributes"], cursor = parsed
    _emit(info, data, _M("属性"), start, cursor, f"0x{info['attributes']:08X}")

    if info["file_flags"] & FFL_TIME:
        if cursor + 4 > limit:
            info["truncated"] = True
            info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
            return
        info["mtime"] = _read_u32(data, cursor)
        _emit(info, data, _M("修改时间"), cursor, cursor + 4, _unix_time_text(info["mtime"]))
        cursor += 4
    if info["file_flags"] & FFL_CRC:
        if cursor + 4 > limit:
            info["truncated"] = True
            info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
            return
        info["crc"] = _read_u32(data, cursor)
        _emit(info, data, _M("数据 CRC32"), cursor, cursor + 4, f"0x{info['crc']:08X}")
        cursor += 4

    parsed = _vint(data, cursor, limit)
    if parsed is None:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
        return
    start = cursor
    info["compression"], cursor = parsed
    info["comp"] = _rar5_compression(info["compression"])
    _emit(
        info,
        data,
        _M("压缩信息"),
        start,
        cursor,
        _join(
            f"0x{info['compression']:06X}",
            _rar5_compression_text(info["comp"]),
        ),
    )

    for key, label, formatter in (
        ("host_os", _M("宿主系统"), lambda value: _HOST5_NAMES.get(value, f"{value}")),
        ("name_len", _M("名称长度"), lambda value: f"{value:,} B"),
    ):
        parsed = _vint(data, cursor, limit)
        if parsed is None:
            info["truncated"] = True
            info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
            return
        start = cursor
        info[key], cursor = parsed
        _emit(info, data, label, start, cursor, formatter(info[key]))

    name_end = cursor + info["name_len"]
    if name_end > limit:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("名称长度 {} 越界（已截断）", info["name_len"]))
        name_end = limit
    info["name"] = bytes(data[cursor:name_end]).decode("utf-8", "replace")
    _emit(info, data, _M("文件名"), cursor, name_end, f'"{info["name"]}"')
    info["dir"] = bool(info["file_flags"] & FFL_DIRECTORY)


# ---------------------------------------------------------------------------
# RAR 1.5–4.x 头部
# ---------------------------------------------------------------------------


def _rar4_type_text(value: int) -> object:
    names: dict[int, object] = {
        HEAD4_MAIN: _M("主头部"),
        HEAD4_FILE: _M("文件条目"),
        HEAD4_COMMENT: _M("旧式注释"),
        HEAD4_AV: _M("AV 签名"),
        HEAD4_OLDSERVICE: _M("服务数据"),
        HEAD4_PROTECT: _M("保护记录"),
        HEAD4_SIGN: _M("AV 签名"),
        HEAD4_SERVICE: _M("服务头"),
        HEAD4_END: _M("结束头"),
    }
    name = names.get(value)
    return (
        i18n.join(" · ", f"0x{value:02X}", name) if name is not None else f"0x{value:02X}"
    )


def _rar4_header(data, size: int, pos: int) -> dict:
    """解析一个 RAR 1.5–4.x 块头（UnRAR ``ReadHeader15`` 的字段顺序）。"""
    info: dict = {
        "pos": pos,
        "next": pos,
        "type": 0,
        "flags": 0,
        "fields": [],
        "truncated": False,
        "note": "",
        "data_start": pos,
        "data_end": pos,
        "data_size": 0,
        "encrypted": False,
        "split": False,
    }
    if pos + 7 > size:
        info["truncated"] = True
        info["note"] = _M("头部越过文件末尾（已截断）")
        info["next"] = size
        return info

    info["crc"] = _read_u16(data, pos)
    # 与 UnRAR 一致：把 RAR 1.5–4.x 的头部类型归一化成 RAR 5.0 的取值，
    # 其余旧类型（旧式注释 / AV / 保护记录等）保留原始字节值
    info["raw_type"] = data[pos + 2]
    info["type"] = _RAR4_TYPE_MAP.get(info["raw_type"], info["raw_type"])
    info["flags"] = _read_u16(data, pos + 3)
    info["header_size"] = _read_u16(data, pos + 5)
    header_end = pos + info["header_size"]
    info["header_end"] = min(header_end, size)
    if info["header_size"] < 7 or header_end > size:
        info["truncated"] = True
        info["note"] = (
            _M("头部越过文件末尾（已截断）")
            if header_end > size
            else _M("头部大小 {} 小于最小块长", info["header_size"])
        )
        info["next"] = min(max(pos + 7, header_end), size)
        return info

    _emit(info, data, _M("头部 CRC16"), pos, pos + 2, f"0x{info['crc']:04X}")
    _emit(info, data, _M("头部类型"), pos + 2, pos + 3, _rar4_type_text(info["raw_type"]))
    if info["type"] in (HEAD5_FILE, HEAD5_SERVICE):
        flag_text: object = _rar4_file_flag_text(info["flags"])
    elif info["type"] == HEAD5_MAIN:
        flag_text = _flag_text(info["flags"], _RAR4_MAIN_FLAGS)
    elif info["type"] == HEAD5_END:
        flag_text = _flag_text(info["flags"], _RAR4_END_FLAGS)
    else:
        flag_text = _flag_text(
            info["flags"], ((SKIP_IF_UNKNOWN, _M("跳过未知")), (LONG_BLOCK, _M("长块")))
        )
    _emit(
        info,
        data,
        _M("头部标志"),
        pos + 3,
        pos + 5,
        flag_text,
    )
    _emit(info, data, _M("头部大小"), pos + 5, pos + 7, f"{info['header_size']:,} B")

    if info["type"] in (HEAD5_FILE, HEAD5_SERVICE):
        _rar4_file_fields(data, info, pos, header_end)
    elif info["type"] == HEAD5_MAIN:
        if info["header_size"] >= 13:
            info["high_pos_av"] = _read_u16(data, pos + 7)
            info["pos_av"] = _read_u32(data, pos + 9)
            _emit(info, data, _M("保留字段"), pos + 7, pos + 9, f"{info['high_pos_av']}")
            _emit(
                info,
                data,
                _M("恢复记录偏移"),
                pos + 9,
                pos + 13,
                f"{info['pos_av']:,}",
            )
    elif info["type"] == HEAD5_END:
        cursor = pos + 7
        if info["flags"] & 0x0002 and cursor + 4 <= header_end:
            info["arc_crc"] = _read_u32(data, cursor)
            _emit(info, data, _M("结束记录 CRC"), cursor, cursor + 4, f"0x{info['arc_crc']:08X}")
            cursor += 4
        if info["flags"] & 0x0008 and cursor + 2 <= header_end:
            info["vol_number"] = _read_u16(data, cursor)
            _emit(info, data, _M("卷号/保留"), cursor, cursor + 2, f"{info['vol_number']}")
    elif info["type"] == HEAD4_COMMENT:
        if info["header_size"] >= 13:
            info["comment_size"] = _read_u16(data, pos + 7)
            info["comment_version"] = data[pos + 9]
            info["comment_method"] = data[pos + 10]
            info["comment_crc"] = _read_u16(data, pos + 11)
            _emit(info, data, _M("注释大小"), pos + 7, pos + 9, f"{info['comment_size']:,} B")
            _emit(info, data, _M("解压版本"), pos + 9, pos + 10, f"{info['comment_version']}")
            _emit(
                info,
                data,
                _M("压缩方法"),
                pos + 10,
                pos + 11,
                _M("存储（无压缩）")
                if info["comment_method"] == 0x30
                else _M("方法 0x{:02X}", info["comment_method"]),
            )
            _emit(info, data, _M("注释 CRC"), pos + 11, pos + 13, f"0x{info['comment_crc']:04X}")
            info["data_size"] = info["comment_size"]
    else:
        # 保护记录 / AV / 签名等块：数据区大小在 LONG_BLOCK 时紧跟块头（4 B）
        if info["flags"] & LONG_BLOCK and pos + 11 <= header_end:
            info["data_size"] = _read_u32(data, pos + 7)
            _emit(info, data, _M("数据区大小"), pos + 7, pos + 11, f"{info['data_size']:,} B")

    info["data_start"] = header_end
    info["data_end"] = min(header_end + info["data_size"], size)
    if header_end + info["data_size"] > size:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("数据区越过文件末尾（已截断）"))
    info["next"] = info["data_end"]
    info["split"] = bool(info["flags"] & (LHD_SPLIT_BEFORE | LHD_SPLIT_AFTER))
    info["encrypted"] = bool(info["flags"] & LHD_PASSWORD)
    return info


def _rar4_file_fields(data, info: dict, pos: int, header_end: int) -> None:
    """RAR 1.5–4.x 文件/服务头：25 字节定长正文 + 名称 + 可选盐值与扩展时间。"""
    if header_end - pos < 32:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
        return

    info["pack_low"] = _read_u32(data, pos + 7)
    info["unp_low"] = _read_u32(data, pos + 11)
    info["host_os"] = data[pos + 15]
    info["crc"] = _read_u32(data, pos + 16)
    info["ftime"] = _read_u32(data, pos + 20)
    info["unp_ver"] = data[pos + 24]
    info["method_raw"] = data[pos + 25]
    info["name_len"] = _read_u16(data, pos + 26)
    info["attributes"] = _read_u32(data, pos + 28)

    time_value = info["ftime"] & 0xFFFF
    date_value = info["ftime"] >> 16
    _emit(
        info,
        data,
        _M("压缩大小"),
        pos + 7,
        pos + 11,
        f"{info['pack_low']:,} B",
    )
    _emit(
        info,
        data,
        _M("原始大小"),
        pos + 11,
        pos + 15,
        _M("大小未知") if info["unp_low"] == 0xFFFFFFFF else f"{info['unp_low']:,} B",
    )
    _emit(
        info,
        data,
        _M("宿主系统"),
        pos + 15,
        pos + 16,
        _HOST4_NAMES.get(info["host_os"], f"{info['host_os']}"),
    )
    _emit(info, data, _M("文件 CRC32"), pos + 16, pos + 20, f"0x{info['crc']:08X}")
    _emit(
        info,
        data,
        _M("修改时间"),
        pos + 20,
        pos + 24,
        _join(_dos_datetime(date_value, time_value), f"0x{info['ftime']:08X}"),
    )
    _emit(info, data, _M("解压版本"), pos + 24, pos + 25, f"{info['unp_ver']}")
    _emit(
        info,
        data,
        _M("压缩方法"),
        pos + 25,
        pos + 26,
        _M("存储（无压缩）")
        if info["method_raw"] == 0x30
        else _M("压缩级别 {}", info["method_raw"] - 0x30),
    )
    _emit(info, data, _M("名称长度"), pos + 26, pos + 28, f"{info['name_len']:,} B")
    _emit(info, data, _M("属性"), pos + 28, pos + 32, f"0x{info['attributes']:08X}")

    cursor = pos + 32
    if info["flags"] & LHD_LARGE:
        if cursor + 8 > header_end:
            info["truncated"] = True
            info["note"] = _join(info["note"], _M("头部字段越界（已截断）"))
            return
        high_pack = _read_u32(data, cursor)
        high_unp = _read_u32(data, cursor + 4)
        _emit(
            info,
            data,
            _M("压缩大小"),
            cursor,
            cursor + 8,
            f"高 32 位 {high_pack:,} / {high_unp:,}",
        )
        cursor += 8
    else:
        high_pack = high_unp = 0

    info["pack_size"] = (high_pack << 32) | info["pack_low"]
    info["unp_size"] = (high_unp << 32) | info["unp_low"]
    info["data_size"] = info["pack_size"]

    name_end = cursor + info["name_len"]
    if name_end > header_end:
        info["truncated"] = True
        info["note"] = _join(info["note"], _M("名称长度 {} 越界（已截断）", info["name_len"]))
        name_end = header_end
    # LHD_UNICODE 的名称前半段是 ANSI、后半段是 RAR 自己的编码表，本适配器不解这
    # 套编码，统一按 UTF-8 尽力解码（非法字节替换），页面的「解析边界」里写明
    info["name"] = bytes(data[cursor:name_end]).decode("utf-8", "replace")
    _emit(info, data, _M("文件名"), cursor, name_end, f'"{info["name"]}"')
    cursor = name_end

    if info["flags"] & LHD_SALT and cursor + 8 <= header_end:
        _emit(
            info,
            data,
            _M("盐值"),
            cursor,
            cursor + 8,
            _head_hex(data, cursor, cursor + 8),
        )
        cursor += 8
    if info["flags"] & LHD_EXTTIME:
        info["fields"].extend(_rar4_ext_time_fields(data, cursor, header_end))

    info["dir"] = (info["flags"] & LHD_WINDOWMASK) == LHD_DIRECTORY
    if info["unp_ver"] < 20 and info["attributes"] & 0x10:
        info["dir"] = True


def _head_hex(data, start: int, end: int) -> str:
    return _hex_head(bytes(data[start:end]))


def _rar4_ext_time_fields(data, start: int, end: int) -> list[dict]:
    """LHD_EXTTIME 扩展时间（UnRAR ``ReadHeader15`` 的读法）：标志 + 各时间精度。"""
    if end - start < 2:
        return []
    flags = _read_u16(data, start)
    items: list[dict] = [
        _field(data, _M("扩展时间标志"), start, 2, f"0x{flags:04X}")
    ]
    cursor = start + 2
    labels = (_M("修改时间"), _M("创建时间"), _M("访问时间"), _M("归档时间"))
    for index in range(4):
        mode = (flags >> ((3 - index) * 4)) & 0x0F
        if not mode & 8:
            continue
        if index != 0:
            if cursor + 4 > end:
                break
            stamp = _read_u32(data, cursor)
            items.append(
                _field(
                    data,
                    labels[index],
                    cursor,
                    4,
                    _dos_datetime(stamp >> 16, stamp & 0xFFFF),
                )
            )
            cursor += 4
        count = mode & 3
        if cursor + count > end:
            break
        if count:
            items.append(
                _field(
                    data,
                    _join(labels[index], _M("时间精度")),
                    cursor,
                    count,
                    _head_hex(data, cursor, cursor + count),
                )
            )
            cursor += count
    return items


# ---------------------------------------------------------------------------
# RAR 5.0 扩展区记录
# ---------------------------------------------------------------------------


def _scan_extras(data, start: int, end: int) -> list[dict]:
    """扫描扩展区记录（每条的 Size 从 Type 字段起算），只记录区间不解释。"""
    records: list[dict] = []
    pos = start
    while pos < end:
        parsed = _vint(data, pos, end)
        if parsed is None:
            break
        size, body = parsed
        if size <= 0:
            break
        record_end = min(body + size, end)
        parsed = _vint(data, body, record_end)
        if parsed is None:
            break
        type_, data_start = parsed
        records.append(
            {
                "pos": pos,
                "type": type_,
                "data": data_start,
                "end": record_end,
                "truncated": record_end < body + size,
            }
        )
        if record_end <= pos:
            break
        pos = record_end
    return records


def _extra_record_fields(data, record: dict) -> list[dict]:
    """已知扩展记录拆字段；未知类型返回空列表（调用方按 Hex 展示）。"""
    start, end = record["data"], record["end"]
    type_ = record["type"]
    items: list[dict] = []

    if type_ == 0x01:
        parsed = _vint(data, start, end)
        if parsed is None:
            return items
        version, cursor = parsed
        items.append(_field(data, _M("加密版本"), start, cursor - start, f"{version}（AES-256）"))
        parsed = _vint(data, cursor, end)
        if parsed is None:
            return items
        flags, cursor = parsed
        items.append(
            _field(
                data,
                _M("加密标志"),
                start,
                cursor - start,
                _flag_text(flags, ((0x0001, _M("校验值")), (0x0002, _M("密钥相关校验")))),
            )
        )
        if cursor + 1 <= end:
            items.append(_field(data, _M("KDF 次数"), cursor, 1, f"2^{data[cursor]}"))
            cursor += 1
        if cursor + 16 <= end:
            items.append(_field(data, _M("盐值"), cursor, 16, _head_hex(data, cursor, cursor + 16)))
            cursor += 16
        if cursor + 16 <= end:
            items.append(
                _field(data, _M("初始向量"), cursor, 16, _head_hex(data, cursor, cursor + 16))
            )
            cursor += 16
        if flags & 0x0001 and cursor + 12 <= end:
            items.append(
                _field(data, _M("校验值"), cursor, 12, _head_hex(data, cursor, cursor + 12))
            )
    elif type_ == 0x02:
        parsed = _vint(data, start, end)
        if parsed is None:
            return items
        hash_type, cursor = parsed
        items.append(
            _field(
                data,
                _M("哈希类型"),
                start,
                cursor - start,
                _M("BLAKE2sp") if hash_type == 0 else f"0x{hash_type:02X}",
            )
        )
        if cursor < end:
            items.append(
                _field(
                    data,
                    _M("BLAKE2sp") if hash_type == 0 else _M("哈希类型"),
                    cursor,
                    end - cursor,
                    _head_hex(data, cursor, end),
                )
            )
    elif type_ == 0x03:
        parsed = _vint(data, start, end)
        if parsed is None:
            return items
        flags, cursor = parsed
        items.append(_field(data, _M("时间标志"), start, cursor - start, f"0x{flags:04X}"))
        unix_time = bool(flags & 0x0001)
        nanos = bool(flags & 0x0010)
        times: list[tuple[object, int, int]] = []
        for bit, label in (
            (0x0002, _M("修改时间")),
            (0x0004, _M("创建时间")),
            (0x0008, _M("访问时间")),
        ):
            if not flags & bit:
                continue
            width = 4 if unix_time else 8
            if cursor + width > end:
                return items
            value = int.from_bytes(bytes(data[cursor:cursor + width]), "little")
            text = _unix_time_text(value) if unix_time else f"0x{value:016X}"
            items.append(_field(data, label, cursor, width, text))
            times.append((label, cursor, width))
            cursor += width
        # 纳秒部分紧跟全部时间值之后，每项 4 字节（技术说明 File time record）
        if unix_time and nanos:
            for label, _, _ in times:
                if cursor + 4 > end:
                    break
                value = _read_u32(data, cursor)
                items.append(
                    _field(data, _join(label, _M("时间精度")), cursor, 4, f"{value} ns")
                )
                cursor += 4
    elif type_ == 0x04:
        parsed = _vint(data, start, end)
        if parsed is not None:
            flags, cursor = parsed
            items.append(_field(data, _M("标志"), start, cursor - start, f"0x{flags:02X}"))
            parsed = _vint(data, cursor, end)
            if parsed is not None:
                version, cursor = parsed
                items.append(_field(data, _M("版本号"), start, cursor - start, f"{version}"))
    elif type_ == 0x05:
        parsed = _vint(data, start, end)
        if parsed is None:
            return items
        redir, cursor = parsed
        items.append(
            _field(
                data,
                _M("重定向类型"),
                start,
                cursor - start,
                {
                    1: "Unix symlink",
                    2: "Windows symlink",
                    3: "Windows junction",
                    4: "Hard link",
                    5: "File copy",
                }.get(redir, f"0x{redir:02X}"),
            )
        )
        parsed = _vint(data, cursor, end)
        if parsed is not None:
            flags, cursor = parsed
            items.append(_field(data, _M("标志"), start, cursor - start, f"0x{flags:02X}"))
            parsed = _vint(data, cursor, end)
            if parsed is not None:
                name_len, cursor = parsed
                name_end = min(cursor + name_len, end)
                name = bytes(data[cursor:name_end]).decode("utf-8", "replace")
                items.append(
                    _field(data, _M("链接目标"), start, name_end - start, f'"{name}"')
                )
    elif type_ == 0x06:
        parsed = _vint(data, start, end)
        if parsed is None:
            return items
        flags, cursor = parsed
        items.append(
            _field(
                data,
                _M("属主标志"),
                start,
                cursor - start,
                _flag_text(
                    flags,
                    (
                        (0x0001, _M("用户名")),
                        (0x0002, _M("组名")),
                        (0x0004, _M("用户 ID")),
                        (0x0008, _M("组 ID")),
                    ),
                ),
            )
        )
        for bit, label in ((0x0001, _M("用户名")), (0x0002, _M("组名"))):
            if not flags & bit:
                continue
            parsed = _vint(data, cursor, end)
            if parsed is None:
                return items
            length, cursor = parsed
            value_end = min(cursor + length, end)
            text = bytes(data[cursor:value_end]).decode("utf-8", "replace")
            items.append(_field(data, label, start, value_end - start, f'"{text}"'))
            cursor = value_end
        for bit, label in ((0x0004, _M("用户 ID")), (0x0008, _M("组 ID"))):
            if not flags & bit:
                continue
            parsed = _vint(data, cursor, end)
            if parsed is None:
                return items
            value, cursor = parsed
            items.append(_field(data, label, start, cursor - start, f"{value}"))
    elif type_ == 0x07:
        if end > start:
            items.append(
                _field(data, _M("服务数据"), start, end - start, _head_hex(data, start, end))
            )
    return items


def _extra_descriptors(data, records: list[dict]):
    """扩展区记录 → 节点：已知类型拆字段，未知类型保留字节区间与 Hex。"""
    for record in records:
        label = _EXTRA_TAGS.get(record["type"], f"0x{record['type']:02X}")
        items = _extra_record_fields(data, record)
        note = _M("扩展记录被截断") if record["truncated"] else ""
        if items:
            yield {
                "type": "extra",
                "label": label,
                "start": record["pos"],
                "end": record["end"],
                "description": note,
                "container": True,
                "has_children": True,
                "truncated": record["truncated"],
                "child": ("fields", items),
            }
        else:
            yield {
                "type": "extra",
                "label": label,
                "start": record["pos"],
                "end": record["end"],
                "description": _join(
                    _M("扩展记录 0x{:02X}（{:,} B）", record["type"], record["end"] - record["data"]),
                    note,
                ),
                "truncated": record["truncated"],
                "value": ("hex", record["pos"], record["end"]),
            }


# ---------------------------------------------------------------------------
# 节点描述
# ---------------------------------------------------------------------------


def _signature_descriptor(ctx: dict) -> dict:
    data, size = ctx["data"], ctx["size"]
    length = ctx["sig_len"]
    note = _M("RAR 5.0 签名（8 字节）") if ctx["version"] == 5 else _M("RAR 4.x 签名（7 字节）")
    end = min(length, size)
    return {
        "type": "signature",
        "label": "Signature",
        "start": 0,
        "end": end,
        "description": _join(_hex_head(bytes(data[0:end])), note),
        "value": ("hex", 0, end),
    }


def _is_stored(info: dict, version: int) -> bool:
    if version == 5:
        return info.get("comp", {}).get("method") == 0
    return info.get("method_raw") == 0x30


def _is_encrypted(info: dict) -> bool:
    return bool(info.get("encrypted"))


def _archive_meta(ctx: dict, info: dict) -> dict | None:
    """可解压条目的元信息：只有存储、非加密、非分卷且有数据区的条目才给。"""
    if info.get("dir") or _is_encrypted(info) or info.get("split"):
        return None
    if info["data_end"] <= info["data_start"]:
        return None
    if not _is_stored(info, ctx["version"]):
        return None
    declared = info.get("unp_size") if ctx["version"] == 4 else info.get("unpacked")
    if declared in (None, 0xFFFFFFFF):
        declared = None
    return {
        "format": "rar",
        "codec": "store",
        "start": info["data_start"],
        "end": info["data_end"],
        "declared": declared,
        "crc": info.get("crc"),
        "version": ctx["version"],
    }


def _data_note(ctx: dict, info: dict) -> object:
    """数据区不能解压时的原因（能解压时为空）。"""
    if info.get("dir"):
        return ""
    if _is_encrypted(info):
        return _M("条目已加密，无法解压")
    if info.get("split"):
        return _M("分卷条目无法单独解压")
    if not _is_stored(info, ctx["version"]):
        return _M("压缩条目暂不支持解压")
    return ""


def _stored_crc_note(ctx: dict, info: dict) -> object:
    """存储条目在预算内做一次 CRC32 校验：只标记，不拒绝解析。"""
    start, end = info["data_start"], info["data_end"]
    if end <= start or end - start > STORED_CRC_MAX_BYTES or ctx["deadline"].due():
        return ""
    crc = info.get("crc")
    declared = info.get("unp_size") if ctx["version"] == 4 else info.get("unpacked")
    if crc is None or declared != end - start:
        return ""
    if (zlib.crc32(bytes(ctx["data"][start:end])) & 0xFFFFFFFF) != crc:
        return _M("CRC 不符")
    return ""


def _data_descriptor(ctx: dict, info: dict) -> dict:
    """数据区节点：只给偏移与大小，内容由节点框按需读取。"""
    start, end = info["data_start"], info["data_end"]
    length = max(0, end - start)
    meta: dict = {"name": info.get("name", "")}
    archive = _archive_meta(ctx, info)
    if archive is not None:
        meta["archive"] = archive
        preview, mime = lazy_common.declared_preview(info.get("name", ""))
        if preview:
            meta["preview"] = preview
            meta["mime"] = mime
    return {
        "type": "data",
        "label": _M("数据"),
        "start": start,
        "end": end,
        "description": _join(
            lazy_common.data_text(length, _M("压缩数据 {:,} B", length)),
            _data_note(ctx, info),
            _stored_crc_note(ctx, info),
        ),
        "data": meta,
    }


def _entry_description(ctx: dict, info: dict) -> object:
    parts: list[object] = [_M("目录") if info.get("dir") else ""]
    if ctx["version"] == 5:
        parts.append(_rar5_compression_text(info.get("comp") or _rar5_compression(0)))
        if info.get("file_flags", 0) & FFL_UNKNOWN_SIZE:
            parts.append(_M("大小未知"))
        else:
            parts.append(
                f"{info.get('data_size', 0):,} B → {info.get('unpacked', 0):,} B"
            )
    else:
        parts.append(
            _M("存储（无压缩）")
            if info.get("method_raw") == 0x30
            else _M("压缩级别 {}", info.get("method_raw", 0x30) - 0x30)
        )
        parts.append(
            _M("大小未知")
            if info.get("unp_low") == 0xFFFFFFFF
            else f"{info.get('pack_size', 0):,} B → {info.get('unp_size', 0):,} B"
        )
    if "crc" in info:
        parts.append(f"CRC {info['crc']:08X}")
    if "mtime" in info:
        parts.append(_unix_time_text(info["mtime"]))
    elif "ftime" in info:
        stamp = _dos_datetime(info["ftime"] >> 16, info["ftime"] & 0xFFFF)
        if stamp:
            parts.append(stamp)
    if info.get("encrypted"):
        parts.append(_M("加密"))
    if info.get("split"):
        parts.append(_M("分卷续块"))
    if ctx["version"] == 5 and info.get("comp", {}).get("solid"):
        parts.append(_M("固实"))
    if info.get("truncated"):
        parts.append(info["note"])
    return _join(*parts)


def _entry_children(ctx: dict, info: dict):
    """文件条目子项：头部字段（可带扩展区） + 数据区。"""
    yield from info["fields"]
    if info.get("extra_records"):
        yield {
            "type": "extra",
            "label": _M("扩展区"),
            "start": info["extra_start"],
            "end": info["extra_end"],
            "description": _M("{} 条记录", len(info["extra_records"])),
            "container": True,
            "has_children": True,
            "truncated": info.get("truncated", False),
            "child": ("extras", info["extra_records"]),
        }
    if info["data_end"] > info["data_start"]:
        yield _data_descriptor(ctx, info)


def _block_descriptor(ctx: dict, info: dict) -> dict:
    """一个块（头部链上的一项）→ 节点。

    RAR 1.5–4.x 的头部类型在解析时已归一化成 RAR 5.0 的取值（1–5），
    其余旧类型保留原始字节值，因此这里可以只按归一化后的类型分支。
    """
    if "crc" not in info:
        end = min(max(info["next"], info["pos"]), ctx["size"])
        return {
            "type": "record",
            "label": _M("头部被截断"),
            "start": info["pos"],
            "end": end,
            "description": info["note"],
            "truncated": True,
            "value": ("hex", info["pos"], end),
        }

    start = info["pos"]
    end = max(info["data_end"], info["header_end"])
    truncated = bool(info.get("truncated"))
    type_ = info["type"]

    if type_ == HEAD5_FILE:
        is_dir = bool(info.get("dir"))
        return {
            "type": "folder" if is_dir else "entry",
            "label": info.get("name") or _M("（无名条目）"),
            "start": start,
            "end": end,
            "description": _entry_description(ctx, info),
            "container": not is_dir,
            "has_children": not is_dir,
            "truncated": truncated,
            "child": ("entry", info) if not is_dir else None,
        }
    if type_ == HEAD5_SERVICE:
        return {
            "type": "service",
            "label": _M("服务头 {}", info.get("name") or ""),
            "start": start,
            "end": end,
            "description": _entry_description(ctx, info),
            "container": True,
            "has_children": True,
            "truncated": truncated,
            "child": ("entry", info),
        }

    label: object = _M("未知块")
    description: object = _join(f"0x{info['type']:02X}", info["note"])
    if type_ == HEAD5_MAIN:
        label = _M("主头部")
        if ctx["version"] == 5:
            description = _join(
                _flag_text(
                    info.get("archive_flags", 0),
                    (
                        (0x0001, _M("分卷")),
                        (0x0002, _M("卷号")),
                        (0x0004, _M("固实")),
                        (0x0008, _M("恢复记录")),
                        (0x0010, _M("锁定")),
                    ),
                ),
                _M("卷号 {}", info["volume"]) if "volume" in info else "",
                info["note"],
            )
        else:
            description = _join(
                _flag_text(info["flags"], _RAR4_MAIN_FLAGS),
                _M("恢复记录偏移 {:,}", info["pos_av"]) if info.get("pos_av") else "",
                info["note"],
            )
    elif type_ == HEAD5_END:
        label = _M("结束头")
        description = _join(
            _M("非最后一卷") if info.get("end_flags", 0) & 0x0001 else "",
            info["note"],
        )
    elif type_ == HEAD5_CRYPT:
        label = _M("加密头")
        description = _join("AES-256", info["note"])
    elif type_ == HEAD4_COMMENT:
        label = _M("旧式注释")
        description = _join(f"{info.get('comment_size', 0):,} B", info["note"])

    node = {
        "type": "header",
        "label": label,
        "start": start,
        "end": end,
        "description": description,
        "container": bool(info["fields"]),
        "has_children": bool(info["fields"]),
        "truncated": truncated,
        "child": ("fields", info["fields"]) if info["fields"] else None,
    }
    if not info["fields"]:
        node["value"] = ("hex", start, info["header_end"])
    return node


# ---------------------------------------------------------------------------
# 根节点与子项分发
# ---------------------------------------------------------------------------


def _header(ctx: dict, pos: int) -> dict:
    if ctx["version"] == 5:
        return _rar5_header(ctx["data"], ctx["size"], pos)
    return _rar4_header(ctx["data"], ctx["size"], pos)


def _iter_root(ctx: dict):
    data, size = ctx["data"], ctx["size"]
    yield _signature_descriptor(ctx)
    pos = ctx["sig_len"]
    count = 0
    while pos < size:
        if count >= MAX_BLOCKS:
            yield {
                "type": "record",
                "label": _M("头部链未走完（已到扫描上限 {} 块）", MAX_BLOCKS),
                "start": pos,
                "end": size,
                "description": _M("头部链未走完（已到扫描上限 {} 块）", MAX_BLOCKS),
                "truncated": True,
                "value": ("hex", pos, min(pos + 64, size)),
            }
            return
        count += 1
        info = _header(ctx, pos)
        yield _block_descriptor(ctx, info)
        if ctx["version"] == 5 and info["type"] == HEAD5_CRYPT:
            # 加密头之后的每个头部都以 16 字节 IV 开头并被加密，无法继续解析
            if info["next"] < size:
                yield {
                    "type": "record",
                    "label": _M("头部已加密，无法继续解析后续头部"),
                    "start": info["next"],
                    "end": size,
                    "description": _M("头部已加密，无法继续解析后续头部"),
                    "truncated": True,
                    "value": ("hex", info["next"], min(info["next"] + 64, size)),
                }
            return
        if info["next"] <= pos:
            if pos < size and info["header_end"] > pos:
                yield {
                    "type": "record",
                    "label": _M("头部链断裂（下一块位置不大于当前位置）"),
                    "start": pos,
                    "end": min(info["header_end"], size),
                    "description": _M("头部链断裂（下一块位置不大于当前位置）"),
                    "truncated": True,
                    "value": ("hex", pos, min(info["header_end"], size)),
                }
            return
        pos = info["next"]
        if info["type"] in (HEAD5_END, HEAD4_END):
            return


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _iter_root(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    if kind == "fields":
        return iter(child[1])
    if kind == "entry":
        return _entry_children(ctx, child[1])
    if kind == "extras":
        return _extra_descriptors(ctx["data"], child[1])
    return iter(())


# ---------------------------------------------------------------------------
# 解压
# ---------------------------------------------------------------------------


def extract_bytes(data, archive: dict, limit: int = 256 * 1024) -> tuple[bytes, object]:
    """按需取存储条目的数据：返回 (字节, 错误说明)，输出夹在 limit 内。"""
    if archive.get("codec") != "store":
        return b"", _M("压缩条目暂不支持解压")
    if archive.get("encrypted"):
        return b"", _M("条目已加密，无法解压")
    if archive.get("split"):
        return b"", _M("分卷条目无法单独解压")
    start = max(0, int(archive.get("start") or 0))
    end = max(start, int(archive.get("end") or 0))
    if end - start > MAX_INFLATE_INPUT:
        return b"", _M("压缩数据 {:,} B 超过解压上限", end - start)
    return bytes(data[start:min(end, start + limit)]), ""


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    head = bytes(data[0:8])
    if head.startswith(RAR5_SIGNATURE):
        version, sig_len = 5, len(RAR5_SIGNATURE)
    elif head.startswith(RAR4_SIGNATURE):
        version, sig_len = 4, len(RAR4_SIGNATURE)
    else:
        raise RarStructureError(_M("不是有效的 RAR 文件（文件头签名不符）"))
    return {
        "data": data,
        "size": size,
        "deadline": deadline,
        "version": version,
        "sig_len": sig_len,
    }


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）RAR 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=RarStructureError,
        format="rar",
        references=RAR_REFERENCES,
        empty_message=_M("文件为空，无法解析 RAR 结构"),
        ctx_factory=_context,
        children=_children,
    )
