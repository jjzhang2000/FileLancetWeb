"""CDR（CorelDRAW）结构适配器：RIFF 容器 + 表单类型 + 记录块惰性展开。

CorelDRAW 3.0–X5 的 .cdr 是 RIFF 容器：``RIFF`` + 4 字节小端长度 + 表单类型
（``CDR`` + 版本字符，如 ``CDR9`` / ``CDRA`` / ``CDRE``），偏移 12 起是记录块
（4 字节标识 + 4 字节小端长度 + 数据）。``LIST`` 记录额外带 4 字节列表类型并可嵌套
（``page`` / ``layr`` / ``obj `` / ``grp `` …）。偏移 12 的第一条记录是版本块：
CorelDRAW 15 及更早是 ``vrsn``（2 字节，主版本 × 100 + 次版本），16 起是 ``fver``
（16 字节，倒数第 2 字节主版本、倒数第 3 字节次版本）。

X6 及以后的 .cdr 改为 ZIP 容器（内嵌 content/root.dat），按 ZIP 解析，不在本适配器
范围内——那类文件的内容检测是 ZIP，注册表会先命中压缩包格式。

层级：

- 根 → File Header（RIFF / 声明长度 / 表单类型与版本）+ 顶层记录块；
- ``LIST`` 记录 → 列表类型说明 + 内部记录块（按需展开，深度与数量有上限）；
- 其余记录（``vrsn`` / ``doc `` / ``ppdt`` / ``page`` / ``obj `` / ``bmp `` / ``fill`` /
  ``outl`` / ``font`` / ``stlt`` …）给出中文含义，作为数据节点只保留偏移与大小，
  内容由节点框按需读取 Hex。

``cmpr`` 压缩列表按 libcdr 的 ``CDRParser`` 处理（CDR 5–15 同一套结构，自
``CDR_FOURCC_cmpr`` 引入起未按版本分叉；旧版本样本里通常不出现该列表）：

- 列表内容依次是 4 字节压缩数据长度、12 字节保留、``CPng``、版本 1、类型 4；
- 紧跟一条 zlib 流（带 zlib 头，不是裸 deflate）压缩的记录块；
- 列表剩余字节是第二条 zlib 流，解压后是 u32 块长度表：压缩记录里的长度字段是
  该表的下标，实际长度取表项（下标越界时按 libcdr 退回原值并夹到剩余字节）。

解压在节点框里按需进行（结构树只给偏移、大小与 ``tree_data.cmpr`` 标记），偏移
沿用「节点数据在文件中的起始偏移 + 解压内容相对偏移」的参照地址；解压上限按块
声明长度、单条流与一次请求的总量三重限制，超限或数据损坏都降级为可读说明。

容错：RIFF 或表单类型不符时抛 ``CdrStructureError``；记录长度越界、标签不是可读
ASCII（说明后面是压缩数据或已损坏）、嵌套过深都产出可读说明并标截断，不抛原生
异常，也不越界读取。
"""

from __future__ import annotations

import zlib
from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    data_descriptor as _data_descriptor,
    field_descriptor as _field,
    join_text as _join,
    u16le as _read_u16,
    u32le as _read_u32,
)
from app.structure.model import NodeKind, StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "CorelDRAW 文件格式（Just Solve the File Format Problem）": (
        "CorelDRAW file format (Just Solve the File Format Problem)"
    ),
    "libcdr（CorelDRAW 解析库）": "libcdr (CorelDRAW parsing library)",
    # 记录 / 列表类型
    "版本": "Version",
    "版本（16 字节）": "Version (16 bytes)",
    "文档": "Document",
    "页面": "Page",
    "图层": "Layer",
    "对象": "Object",
    "图层组": "Layer group",
    "链接组": "Linked group",
    "矢量图形": "Vector graphic",
    "裁剪路径": "Clipping path",
    "文本样式": "Text style",
    "样式定义": "Style definition",
    "文本内容": "Text content",
    "用户数据": "User data",
    "字体": "Font",
    "填充": "Fill",
    "填充定义": "Fill definition",
    "轮廓": "Outline",
    "箭头": "Arrow",
    "位图": "Bitmap",
    "位图字段": "Bitmap field",
    "填充平铺": "Fill tile",
    "ICC 色彩配置": "ICC color profile",
    "边界框": "Bounding box",
    "标志": "Flags",
    "配置": "Configuration",
    "页面尺寸": "Page size",
    "唯一标识": "Unique ID",
    "矢量图案": "Vector pattern",
    "嵌入对象（OLE）": "Embedded object (OLE)",
    "压缩列表": "Compressed list",
    "摘要": "Summary",
    "符号定义": "Symbol definition",
    # 表单类型与版本
    "CorelDRAW 8.0（双向文本）": "CorelDRAW 8.0 (bidirectional text)",
    "CorelDRAW 4.4 模板": "CorelDRAW 4.4 template",
    "CorelDRAW 模板": "CorelDRAW template",
    "CorelDRAW 12.5 模板": "CorelDRAW 12.5 template",
    "CorelDRAW {}（{}.{}）": "CorelDRAW {} ({}.{})",
    "未知表单类型 {}": "Unknown form type {}",
    "vrsn · 主版本 {} × 100 + 次版本 {} = {}": (
        "vrsn · major {} × 100 + minor {} = {}"
    ),
    "fver · 16 B · 主版本 {} · 次版本 {}": "fver · 16 B · major {} · minor {}",
    # cmpr 压缩列表
    "记录流": "Record stream",
    "块长度表": "Chunk length table",
    "超过解压总量上限（{} MB）": (
        " exceeds the total decompression limit ({} MB)"
    ),
    "压缩数据损坏，无法解压": " compressed data is corrupt and cannot be inflated",
    "解压超过上限（{} MB），已降级": (
        " decompressed size exceeds the {} MB limit; degraded"
    ),
    "压缩数据不完整或长度越界，无法解压": (
        " compressed data is incomplete or overruns its length; cannot inflate"
    ),
    "压缩列表头不是 cmpr / CPng / 1 / 4，无法解压": (
        "Compressed list header is not cmpr / CPng / 1 / 4; cannot decompress"
    ),
    "压缩长度 {:,} B 超出列表范围（块声明长度越界）": (
        "Compressed length {:,} B overruns the list (chunk length out of range)"
    ),
    "压缩数据 {:,} B 超过解压输入上限（{} MB）": (
        "Compressed data {:,} B exceeds the {} MB input limit"
    ),
    "块长度表长度不是 4 的倍数，无法解析记录边界": (
        "Chunk length table size is not a multiple of 4; record boundaries "
        "cannot be resolved"
    ),
    "块长度表 {:,} 项超过上限（{:,}）": (
        "Chunk length table has {:,} entries, above the {:,} limit"
    ),
    "CDR 压缩列表": "CDR compressed list",
    "zlib（CPng）· 压缩 {:,} B": "zlib (CPng) · {:,} B compressed",
    "压缩长度越界（已截断）": "Compressed length out of range (truncated)",
    "节点框可解压查看记录": "Decompress in the node panel to view records",
    # 记录与文件头
    "列表类型字段被截断": "List type field is truncated",
    "嵌套超过深度上限，不再展开": "Nesting exceeds the depth limit; not expanded",
    "列表类型 {}": "List type {}",
    "长度越界（已截断）": "Length out of range (truncated)",
    "声明 {:,} B，已截断": "{:,} B declared, truncated",
    "RIFF 容器": "RIFF container",
    "声明长度": "Declared length",
    "表单类型": "Form type",
    "声明 {:,} B（含头共 {:,} B）": "{:,} B declared ({:,} B including header)",
    " · 文件实际 {:,} B": " · Actual file size {:,} B",
    "剩余记录": "Remaining records",
    "记录无法继续解析或超过扫描上限（已截断）": (
        "Records cannot be parsed further or the scan limit was reached (truncated)"
    ),
    # ppdt / font / txsm 载荷
    "封套点": "Envelope points",
    "{} 点": "{} points",
    "{} 结点": "{} knots",
    "点 {} X": "Point {} X",
    "点 {} Y": "Point {} Y",
    "结点 {}": "Knot {}",
    "仅显示前 {} 个": "showing the first {}",
    "点数据被截断": "Point data is truncated",
    "封套点坐标为英寸：16 位精度 ÷1000，32 位精度 ÷254000": (
        "Envelope coordinates are inches: 16-bit ÷1000, 32-bit ÷254000"
    ),
    "字体 ID": "Font ID",
    "字符集编码": "Character set",
    "名称": "Name",
    "字体名称为空": "Font name is empty",
    "字体记录被截断": "Font record is truncated",
    "txsm 文本帧结构随版本变化（libcdr 分 5/6/16 三套解析），此处保留 Hex": (
        "txsm text frames vary by version (libcdr has 5/6/16 parsers); kept as hex"
    ),
    "（未扫描完）": " (scan incomplete)",
    "{} 个记录块": "{} record blocks",
    "{} 个顶层记录块": "{} top-level record blocks",
    "解压后的 CDR 记录": "Decompressed CDR records",
    "按需展开": "Expand on demand",
    # 异常与空文件
    "不是有效的 CorelDRAW 文件（缺少 RIFF 文件头）": (
        "Not a valid CorelDRAW file (missing RIFF header)"
    ),
    "RIFF 表单类型 {} 不是 CDR，仅支持 RIFF 容器的 CorelDRAW 文件": (
        "RIFF form type {} is not CDR; only RIFF-based CorelDRAW files are supported"
    ),
    "文件为空，无法解析 CDR 结构": "File is empty; CDR structure cannot be parsed",
    "解压结果为空，无法解析 CDR 记录": (
        "Decompressed result is empty; CDR records cannot be parsed"
    ),
})

CDR_REFERENCES = (
    StructureReference(
        label="CorelDRAW 文件格式（Just Solve the File Format Problem）",
        label_en="CorelDRAW file format (Just Solve the File Format Problem)",
        url="http://fileformats.archiveteam.org/wiki/CorelDRAW",
    ),
    StructureReference(
        label="libcdr（CorelDRAW 解析库）",
        label_en="libcdr (CorelDRAW parsing library)",
        url="https://wiki.documentfoundation.org/DLP/Libraries/libcdr",
    ),
)

# RIFF 文件头：签名 + 声明长度 + 4 字节表单类型
SIGNATURE = b"RIFF"
FORM_OFFSET = 8
FORM_SIZE = 4
VERSION_OFFSET = 12

# 记录扫描上限：单层记录数、嵌套深度、记录间 0 字节对齐的跳过量
MAX_CHUNKS = 2000
MAX_DEPTH = 24
MAX_ZERO_FILL = 4096

# cmpr 压缩列表：LIST 头 28 字节（列表类型 + 压缩长度 + 12 字节保留 + CPng + 1 + 4）
CMPR_MAGIC = b"CPng"
CMPR_HEADER_SIZE = 28

# 解压上限（双重限制：先看块声明长度，再看实际解压量）
# - 单条流：记录流 4 MB（与节点框结构分析上限一致）、块长度表 1 MB；
# - 一次请求的总解压量 4 MB（记录流与长度表共享），防多条流叠加。
# 输入侧另设上限：deflate 的 stored 块只会略微放大，因此输入超过
# 「输出上限 + 64 KB」时输出必然已经超限，直接降级而不整段读入内存。
CMPR_MAX_INPUT = 8 * 1024 * 1024
CMPR_MAX_OUTPUT = 4 * 1024 * 1024
CMPR_MAX_TABLE_OUTPUT = 1024 * 1024
CMPR_MAX_TOTAL = 4 * 1024 * 1024
CMPR_MAX_ENTRIES = 100_000
CMPR_INPUT_SLACK = 64 * 1024

# 记录 / 列表类型的中文含义（取自 libcdr 的四字符标识；未列出的按原样显示）
_CHUNK_NAMES: dict[bytes, object] = {
    b"vrsn": _M("版本"),
    b"fver": _M("版本（16 字节）"),
    b"doc ": _M("文档"),
    b"page": _M("页面"),
    b"layr": _M("图层"),
    b"obj ": _M("对象"),
    b"grp ": _M("图层组"),
    b"lnkg": _M("链接组"),
    b"vect": _M("矢量图形"),
    b"clpt": _M("裁剪路径"),
    b"stlt": _M("文本样式"),
    b"styd": _M("样式定义"),
    b"txsm": _M("文本内容"),
    b"udta": _M("用户数据"),
    b"font": _M("字体"),
    b"fill": _M("填充"),
    b"fild": _M("填充定义"),
    b"outl": _M("轮廓"),
    b"arrw": _M("箭头"),
    b"bmp ": _M("位图"),
    b"bmpt": _M("位图"),
    b"bmpx": _M("位图"),
    b"bmpf": _M("位图字段"),
    b"ftil": _M("填充平铺"),
    b"iccd": _M("ICC 色彩配置"),
    b"iccp": _M("ICC 色彩配置"),
    b"bbox": _M("边界框"),
    b"flgs": _M("标志"),
    b"mcfg": _M("配置"),
    b"ppdt": _M("封套点"),
    b"uidr": _M("唯一标识"),
    b"vpat": _M("矢量图案"),
    b"ole2": _M("嵌入对象（OLE）"),
    b"olel": _M("嵌入对象（OLE）"),
    b"cmpr": _M("压缩列表"),
    b"summ": _M("摘要"),
    b"sytr": _M("符号定义"),
}

# 表单类型的特殊取值（其余按第四字节的版本字符换算）
_FORM_SPECIALS: dict[bytes, object] = {
    b"CDR ": "CorelDRAW 3.0",
    b"cdr8": _M("CorelDRAW 8.0（双向文本）"),
    b"CDT ": _M("CorelDRAW 4.4 模板"),
    b"CDST": _M("CorelDRAW 模板"),
    b"DESC": _M("CorelDRAW 12.5 模板"),
}

# 13 起改用 X 系列 / 年份命名（版本号仍是主版本 × 100 + 次版本）
_SERIES_NAMES: dict[int, str] = {
    13: "X3",
    14: "X4",
    15: "X5",
    16: "X6",
    17: "X7",
    18: "X8",
    19: "2017",
    20: "2018",
    21: "2019",
    22: "2020",
    23: "2021",
    24: "2022",
    25: "2023",
}


class CdrStructureError(LazyStructureError):
    """CDR 结构无法解析（不是 CorelDRAW 的 RIFF 容器或路径不存在）。"""


def _version_name(major: int, minor: int) -> str:
    series = _SERIES_NAMES.get(major)
    if series:
        return _M("CorelDRAW {}（{}.{}）", series, major, minor)
    return f"CorelDRAW {major}.{minor}"


def _form_version(char: int) -> int:
    """表单类型第 4 字节 → 版本号（主版本 × 100 + 次版本），与 libcdr 一致。"""
    if char == 0x20:  # 3.0 用空格占位
        return 300
    if 0x30 < char < 0x3A:  # '1'..'9'
        return 100 * (char - 0x30)
    if char >= 0x41:  # 'A' 起按 10 递增
        return 100 * (char - 0x37)
    return 0


def _form_text(form: bytes) -> str:
    return form.decode("latin-1", "replace").strip() or "????"


def _form_label(form: bytes) -> str:
    """表单类型的中文/版本说明。"""
    special = _FORM_SPECIALS.get(form)
    if special:
        return special
    if len(form) == 4 and form[:3].upper() == b"CDR":
        version = _form_version(form[3])
        if version:
            return _version_name(version // 100, version % 100)
    return _M("未知表单类型 {}", _form_text(form))


def _version_info(ctx: dict) -> dict:
    """版本块（vrsn / fver）：返回 {text, detail}，按请求缓存。"""
    cached = ctx.get("version")
    if cached is not None:
        return cached
    data, size = ctx["data"], ctx["size"]
    info = {"text": "", "detail": ""}
    if size >= 20:
        tag = bytes(data[VERSION_OFFSET:VERSION_OFFSET + 4])
        declared = _read_u32(data, VERSION_OFFSET + 4)
        if tag == b"vrsn" and declared >= 2 and size >= 22:
            value = _read_u16(data, VERSION_OFFSET + 8)
            major, minor = divmod(value, 100)
            info["text"] = _version_name(major, minor)
            info["detail"] = _M(
                "vrsn · 主版本 {} × 100 + 次版本 {} = {}", major, minor, value
            )
        elif tag == b"fver" and declared >= 16 and size >= VERSION_OFFSET + 8 + 16:
            # 16 字节内容：倒数第 2 字节主版本、倒数第 3 字节次版本
            minor = data[VERSION_OFFSET + 8 + 13]
            major = data[VERSION_OFFSET + 8 + 14]
            info["text"] = _version_name(major, minor)
            info["detail"] = _M(
                "fver · 16 B · 主版本 {} · 次版本 {}", major, minor
            )
    if not info["text"] and size >= FORM_OFFSET + FORM_SIZE:
        info["text"] = _form_label(bytes(data[FORM_OFFSET:FORM_OFFSET + FORM_SIZE]))
    ctx["version"] = info
    return info


def _printable_tag(tag: bytes) -> bool:
    """记录标识必须是可读 ASCII（压缩数据或损坏时会出现非可读字节）。"""
    return all(0x20 <= byte <= 0x7E for byte in tag)


# ---------------------------------------------------------------------------
# cmpr 压缩列表：解压、块长度表与解压上限
# ---------------------------------------------------------------------------


class _CmprBudget:
    """一次解码的累计上限：记录流与块长度表共享。"""

    def __init__(self, total: int) -> None:
        self.left = max(0, total)

    def take(self, limit: int) -> int:
        return max(0, min(limit, self.left))

    def spend(self, size: int) -> None:
        self.left = max(0, self.left - size)


def _cmpr_header(data, start: int, end: int) -> dict | None:
    """解析 cmpr 列表头；不是 ``cmpr`` + ``CPng``/1/4 时返回 None。"""
    if end - start < CMPR_HEADER_SIZE:
        return None
    if bytes(data[start:start + 4]) != b"cmpr":
        return None
    if bytes(data[start + 20:start + 24]) != CMPR_MAGIC:
        return None
    if _read_u16(data, start + 24) != 1 or _read_u16(data, start + 26) != 4:
        return None
    size = _read_u32(data, start + 4)
    stream_start = start + CMPR_HEADER_SIZE
    declared_end = stream_start + size
    return {
        "size": size,
        "start": stream_start,
        "end": min(declared_end, end),
        "table_start": min(declared_end, end),
        "table_end": end,
        "overrun": declared_end > end,
    }


def _inflate_zlib(
    data, start: int, end: int, limit: int, budget: _CmprBudget, what: object
) -> tuple[bytes, str]:
    """解压一条 zlib 流：输出不超过 limit，并与预算共享总上限。

    返回 ``(字节, 说明)``；说明非空表示降级原因（损坏、不完整或超限）。
    """
    if end <= start:
        return b"", ""
    cap = budget.take(limit)
    if cap <= 0:
        return b"", what + _M(
            "超过解压总量上限（{} MB）", CMPR_MAX_TOTAL // (1024 * 1024)
        )
    span = min(end - start, cap + CMPR_INPUT_SLACK)
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(bytes(data[start:start + span]), cap + 1)
    except zlib.error:
        return b"", what + _M("压缩数据损坏，无法解压")
    if len(raw) > cap:
        if cap < limit:
            return b"", what + _M(
                "超过解压总量上限（{} MB）", CMPR_MAX_TOTAL // (1024 * 1024)
            )
        return b"", what + _M(
            "解压超过上限（{} MB），已降级", limit // (1024 * 1024)
        )
    if not stream.eof:
        return b"", what + _M("压缩数据不完整或长度越界，无法解压")
    budget.spend(len(raw))
    return raw, ""


def decode_cmpr(
    data,
    start: int,
    end: int,
    limit: int = CMPR_MAX_OUTPUT,
    total: int = CMPR_MAX_TOTAL,
) -> tuple[bytes, list[int], str]:
    """解压 cmpr 列表，返回 ``(记录流, 块长度表, 说明)``。

    ``[start, end)`` 是文件里的 cmpr 列表内容（列表类型到块末尾）。说明非空表示
    头不符、长度越界、zlib 损坏或超过上限，调用方应展示说明并停止展开；此时前
    两项为空，不抛原生异常。
    """
    header = _cmpr_header(data, start, end)
    if header is None:
        return b"", [], _M("压缩列表头不是 cmpr / CPng / 1 / 4，无法解压")
    if header["overrun"]:
        return b"", [], _M(
            "压缩长度 {:,} B 超出列表范围（块声明长度越界）", header["size"]
        )
    if header["size"] > CMPR_MAX_INPUT:
        return b"", [], _M(
            "压缩数据 {:,} B 超过解压输入上限（{} MB）",
            header["size"],
            CMPR_MAX_INPUT // (1024 * 1024),
        )
    budget = _CmprBudget(total)
    records, note = _inflate_zlib(
        data, header["start"], header["end"], limit, budget, _M("记录流")
    )
    if note:
        return b"", [], note
    table_raw, note = _inflate_zlib(
        data,
        header["table_start"],
        header["table_end"],
        CMPR_MAX_TABLE_OUTPUT,
        budget,
        _M("块长度表"),
    )
    if note:
        return b"", [], note
    if len(table_raw) % 4:
        return b"", [], _M("块长度表长度不是 4 的倍数，无法解析记录边界")
    count = len(table_raw) // 4
    if count > CMPR_MAX_ENTRIES:
        return b"", [], _M(
            "块长度表 {:,} 项超过上限（{:,}）", count, CMPR_MAX_ENTRIES
        )
    lengths = [_read_u32(table_raw, index * 4) for index in range(count)]
    return records, lengths, ""


def build_cmpr_notice(note: object, total_size: int) -> StructureResult:
    """解压失败或超限时的可读降级：只给一个说明节点，不抛异常。"""
    child = lazy_common.make_node(
        node_type="chunk",
        label=_M("压缩列表"),
        path="/0",
        offset=0,
        length=0,
        description=note,
        truncated=True,
    )
    root = lazy_common.make_node(
        node_type="cdr",
        label=_M("CDR 压缩列表"),
        path="",
        offset=0,
        length=max(0, total_size),
        description=note,
        container=True,
        has_children=True,
    )
    root.children = [child]
    return StructureResult(
        format="cdr",
        kind=NodeKind.TREE,
        total_size=max(0, total_size),
        root=root,
        references=list(CDR_REFERENCES),
    )


# ---------------------------------------------------------------------------
# 记录扫描与节点构造
# ---------------------------------------------------------------------------


def _record_length(ctx: dict, raw: int, available: int) -> tuple[int, bool]:
    """记录的实际长度与是否越界。

    压缩列表里的长度字段是块长度表下标（与 libcdr 一致），表项有效时取表项；
    没有长度表或下标越界时退回原值，再夹到剩余字节。
    """
    lengths = ctx.get("lengths")
    length = lengths[raw] if lengths is not None and raw < len(lengths) else raw
    return min(length, available), length > available


def _scan_records(
    ctx: dict, start: int, limit: int
) -> tuple[list[dict], int, bool]:
    """顺序扫描一层记录块：返回 (记录列表, 停止位置, 是否截断)。

    记录之间允许用 0 字节对齐（libcdr 同样跳过 0 字节）；长度越界、标识不可读、
    条数或时间超限即停止，并把剩余区间标成截断。
    """
    data = ctx["data"]
    pos = max(0, start)
    limit = min(limit, ctx["size"])
    records: list[dict] = []
    cut = False
    while pos + 8 <= limit:
        if len(records) >= MAX_CHUNKS or ctx["deadline"].due():
            cut = True
            break
        skipped = 0
        while pos < limit and skipped < MAX_ZERO_FILL and data[pos] == 0:
            pos += 1
            skipped += 1
        if skipped >= MAX_ZERO_FILL or pos + 8 > limit:
            cut = True
            break
        tag = bytes(data[pos:pos + 4])
        if not _printable_tag(tag):
            cut = True
            break
        data_start = pos + 8
        available = limit - data_start
        declared, overrun = _record_length(ctx, _read_u32(data, pos + 4), available)
        end = data_start + declared
        records.append(
            {
                "tag": tag,
                "start": pos,
                "data_start": data_start,
                "end": end,
                "declared": declared,
                "truncated": overrun,
            }
        )
        if overrun:
            cut = True
            break
        pos = end
    return records, pos, cut


def _top_records(ctx: dict) -> tuple[list[dict], int, bool]:
    """顶层记录块（普通文件从偏移 12 起，解压内容从 0 起）。"""
    cached = ctx.get("top")
    if cached is not None:
        return cached
    result = _scan_records(ctx, ctx["start"], ctx["size"])
    ctx["top"] = result
    return result


def _version_record_descriptor(ctx: dict, rec: dict) -> dict:
    info = _version_info(ctx)
    length = max(0, rec["end"] - rec["data_start"])
    return {
        "type": "chunk",
        "label": _form_text(rec["tag"]),
        "start": rec["start"],
        "end": rec["end"],
        "description": _join(
            info["text"], info["detail"], f"{length:,} B"
        ),
        "truncated": rec["truncated"],
    }


def _cmpr_descriptor(ctx: dict, rec: dict, label: str, description: object) -> dict:
    """cmpr 压缩列表：数据节点 + ``tree_data.cmpr`` 标记，由节点框按需解压。

    解压后记录流里的偏移没有对应的真实文件位置；结构树这里只保留压缩后的字节
    区间，节点框解压后再按「节点起点 + 相对偏移」换算参照地址。
    """
    header = _cmpr_header(ctx["data"], rec["data_start"], rec["end"])
    if header is None:
        node = _data_descriptor(
            label,
            rec["data_start"],
            rec["end"],
            description
            + " · "
            + _M("压缩列表头不是 cmpr / CPng / 1 / 4，无法解压"),
            "chunk",
        )
        node["truncated"] = True
        return node
    parts = [description, _M("zlib（CPng）· 压缩 {:,} B", header["size"])]
    if header["overrun"]:
        parts.append(_M("压缩长度越界（已截断）"))
    elif not ctx.get("bare"):
        parts.append(_M("节点框可解压查看记录"))
    node = _data_descriptor(
        label, rec["data_start"], rec["end"], _join(*parts), "chunk"
    )
    if not ctx.get("bare") and not header["overrun"] and not rec["truncated"]:
        node["data"]["cmpr"] = {
            "start": header["start"],
            "end": header["end"],
        }
    if rec["truncated"] or header["overrun"]:
        node["truncated"] = True
    return node


def _list_descriptor(ctx: dict, rec: dict, depth: int) -> dict:
    """LIST / RIFF 记录：列表类型 + 内部记录（压缩列表与超深嵌套降级为数据节点）。"""
    data = ctx["data"]
    tag_text = _form_text(rec["tag"])
    length = max(0, rec["end"] - rec["data_start"])
    if length < 4:
        return {
            "type": "chunk",
            "label": tag_text,
            "start": rec["start"],
            "end": rec["end"],
            "description": _M("列表类型字段被截断"),
            "truncated": True,
        }
    list_type = bytes(data[rec["data_start"]:rec["data_start"] + 4])
    list_text = _form_text(list_type)
    list_name = _CHUNK_NAMES.get(list_type, "")
    label = f"{tag_text} {list_text}"
    description = _join(
        _M("列表类型 {}", list_text),
        list_name,
        f"{length:,} B",
        _M("长度越界（已截断）") if rec["truncated"] else "",
    )
    if list_type == b"cmpr":
        return _cmpr_descriptor(ctx, rec, label, description)
    if depth + 1 > MAX_DEPTH:
        return {
            "type": "chunk",
            "label": label,
            "start": rec["start"],
            "end": rec["end"],
            "description": description + " · " + _M("嵌套超过深度上限，不再展开"),
            "truncated": True,
        }
    return {
        "type": "chunk",
        "label": label,
        "start": rec["start"],
        "end": rec["end"],
        "description": description,
        "container": True,
        "has_children": True,
        "truncated": rec["truncated"],
        "child": ("records", rec["data_start"] + 4, rec["end"], depth + 1),
    }


# ppdt / font / txsm 的字段上限
MAX_PPDT_POINTS = 8
MAX_PPDT_KNOTS = 8


def _cdr_version_number(ctx: dict) -> int:
    """当前记录的版本号（主版本 × 100 + 次版本），与 libcdr 的 m_version 一致。"""
    data, size = ctx["data"], ctx["size"]
    if size >= 22:
        tag = bytes(data[VERSION_OFFSET:VERSION_OFFSET + 4])
        if tag == b"vrsn":
            return _read_u16(data, VERSION_OFFSET + 8)
        if tag == b"fver" and size >= VERSION_OFFSET + 8 + 16:
            return (
                data[VERSION_OFFSET + 8 + 14] * 100
                + data[VERSION_OFFSET + 8 + 13]
            )
    if size >= FORM_OFFSET + FORM_SIZE:
        form = bytes(data[FORM_OFFSET:FORM_OFFSET + FORM_SIZE])
        if len(form) == 4 and form[:3].upper() in (b"CDR", b"CDT"):
            return _form_version(form[3])
    return 0


def _read_coordinate(data, pos: int, step: int) -> float:
    """libcdr 的 readCoordinate：16 位精度 ÷1000，32 位精度 ÷254000（英寸）。"""
    if step == 2:
        raw = _read_u16(data, pos)
        return (raw - 0x10000 if raw & 0x8000 else raw) / 1000.0
    raw = _read_u32(data, pos)
    return (raw - 0x100000000 if raw & 0x80000000 else raw) / 254000.0


def _ppdt_descriptor(ctx: dict, rec: dict) -> dict:
    """``ppdt``：封套点（不是页面尺寸）——u16 点数 + 4 B 跳过 + 坐标对 + u32 结点。"""
    data = ctx["data"]
    start, end = rec["data_start"], rec["end"]
    version = _cdr_version_number(ctx)
    step = 4 if version >= 600 else 2
    if end - start < 6:
        node = _data_descriptor(
            _form_text(rec["tag"]), start, end,
            _join(_M("封套点"), _M("点数据被截断")), "chunk",
        )
        node["truncated"] = True
        return node

    declared = _read_u16(data, start)
    cursor = start + 6
    point_size = step * 2 + 4
    available = max(0, (end - cursor) // point_size)
    points = min(declared, available, MAX_PPDT_POINTS)
    fields: list[dict] = []
    for index in range(points):
        base = cursor + index * step * 2
        x = _read_coordinate(data, base, step)
        y = _read_coordinate(data, base + step, step)
        fields.append(_field(data, _M("点 {} X", index), base, step, f"{x:.4f}"))
        fields.append(_field(data, _M("点 {} Y", index), base + step, step, f"{y:.4f}"))
    knot_start = cursor + min(declared, available) * step * 2
    knots = min(declared, max(0, (end - knot_start) // 4), MAX_PPDT_KNOTS)
    for index in range(knots):
        pos = knot_start + index * 4
        fields.append(_field(data, _M("结点 {}", index), pos, 4, f"{_read_u32(data, pos)}"))
    if not fields:
        node = _data_descriptor(
            _form_text(rec["tag"]), start, end,
            _join(_M("封套点"), _M("点数据被截断")), "chunk",
        )
        node["truncated"] = True
        return node

    parts: list[object] = [
        _M("封套点"),
        _M("{} 点", declared),
        _M("封套点坐标为英寸：16 位精度 ÷1000，32 位精度 ÷254000"),
    ]
    if declared > MAX_PPDT_POINTS:
        parts.append(_M("仅显示前 {} 个", MAX_PPDT_POINTS))
    if declared > available:
        parts.append(_M("点数据被截断"))
    return {
        "type": "chunk",
        "label": _form_text(rec["tag"]),
        "start": rec["start"],
        "end": end,
        "description": _join(*parts),
        "container": True,
        "has_children": True,
        "truncated": bool(rec["truncated"] or declared > available),
        "child": ("fields", fields),
    }


def _font_descriptor(ctx: dict, rec: dict) -> dict:
    """``font``：字体 ID + 字符集编码（v5 起）+ 名称（v12 起 UTF-16LE）。"""
    data = ctx["data"]
    start, end = rec["data_start"], rec["end"]
    version = _cdr_version_number(ctx)
    fallback = _data_descriptor(
        _form_text(rec["tag"]), start, end, _M("字体"), "chunk"
    )
    if end - start < 2:
        fallback["description"] = _join(_M("字体"), _M("字体记录被截断"))
        fallback["truncated"] = True
        return fallback

    font_id = _read_u16(data, start)
    cursor = start + 2
    fields: list[dict] = [_field(data, _M("字体 ID"), start, 2, f"{font_id}")]
    encoding = None
    if version >= 500:
        if cursor + 2 > end:
            fallback["description"] = _join(_M("字体"), _M("字体记录被截断"))
            fallback["truncated"] = True
            return fallback
        encoding = _read_u16(data, cursor)
        fields.append(
            _field(data, _M("字符集编码"), cursor, 2, f"0x{encoding:04X}")
        )
        cursor = min(cursor + 2 + 14, end)

    name = ""
    name_start = cursor
    name_end = cursor
    if version >= 1200:
        raw = bytearray()
        while cursor + 2 <= end:
            code = _read_u16(data, cursor)
            cursor += 2
            if code == 0:
                break
            raw += code.to_bytes(2, "little")
        name_end = cursor - 2 if cursor >= 2 else cursor
        name = bytes(raw).decode("utf-16-le", "replace")
    else:
        raw = bytearray()
        while cursor < end:
            byte = data[cursor]
            cursor += 1
            if byte == 0:
                break
            raw.append(byte)
        name_end = cursor - 1
        name = bytes(raw).decode("latin-1", "replace")
    if name_end > name_start:
        fields.append(
            _field(
                data, _M("名称"), name_start, name_end - name_start, f'"{name}"'
            )
        )
    parts: list[object] = [
        _M("字体"),
        f"ID {font_id}",
        f'"{name}"' if name else _M("字体名称为空"),
        f"0x{encoding:04X}" if encoding is not None else "",
    ]
    return {
        "type": "chunk",
        "label": _form_text(rec["tag"]),
        "start": rec["start"],
        "end": end,
        "description": _join(*parts),
        "container": True,
        "has_children": True,
        "truncated": bool(rec["truncated"]),
        "child": ("fields", fields),
    }


def _record_descriptor(ctx: dict, rec: dict, depth: int) -> dict:
    tag = rec["tag"]
    if tag in (b"RIFF", b"LIST"):
        return _list_descriptor(ctx, rec, depth)
    if tag in (b"vrsn", b"fver") and not ctx.get("bare"):
        return _version_record_descriptor(ctx, rec)
    if tag == b"ppdt":
        return _ppdt_descriptor(ctx, rec)
    if tag == b"font":
        return _font_descriptor(ctx, rec)
    tag_text = _form_text(tag)
    name = _CHUNK_NAMES.get(tag, "")
    length = max(0, rec["end"] - rec["data_start"])
    description = _join(
        name,
        f"{length:,} B"
        if not rec["truncated"]
        else _M("声明 {:,} B，已截断", rec["declared"]),
    )
    if tag == b"txsm":
        # 文本帧结构随版本变化（libcdr 分 5/6/16 三套解析），不做猜测
        description = _join(
            description,
            _M("txsm 文本帧结构随版本变化（libcdr 分 5/6/16 三套解析），此处保留 Hex"),
        )
    node = _data_descriptor(tag_text, rec["data_start"], rec["end"], description, "chunk")
    if rec["truncated"]:
        node["truncated"] = True
    return node


def _header_descriptor(ctx: dict) -> dict:
    """RIFF 文件头：签名、声明长度与表单类型（版本字符换算成 CorelDRAW 版本）。"""
    data, size = ctx["data"], ctx["size"]
    fields = [_field(data, "Signature", 0, 4, "RIFF · " + _M("RIFF 容器"))]
    if size >= 8:
        declared = _read_u32(data, 4)
        total = declared + 8
        text = _M("声明 {:,} B（含头共 {:,} B）", declared, total)
        if total != size:
            text = text + _M(" · 文件实际 {:,} B", size)
        fields.append(_field(data, _M("声明长度"), 4, 4, text))
    if size >= FORM_OFFSET + FORM_SIZE:
        form = bytes(data[FORM_OFFSET:FORM_OFFSET + FORM_SIZE])
        fields.append(
            _field(
                data, _M("表单类型"), FORM_OFFSET, FORM_SIZE,
                _form_text(form) + " · " + _form_label(form),
            )
        )
    version = _version_info(ctx)
    return {
        "type": "header",
        "label": "File Header",
        "start": 0,
        "end": min(12, size),
        "description": _join(version["text"], _M("RIFF 容器")),
        "container": True,
        "has_children": True,
        "child": ("fields", fields),
    }


# ---------------------------------------------------------------------------
# 子项分发与对外入口
# ---------------------------------------------------------------------------


def _root_children(ctx: dict):
    if not ctx.get("bare"):
        yield _header_descriptor(ctx)
    records, stop, cut = _top_records(ctx)
    for rec in records:
        yield _record_descriptor(ctx, rec, 0)
    if cut:
        yield {
            "type": "chunk",
            "label": _M("剩余记录"),
            "start": min(stop, ctx["size"]),
            "end": ctx["size"],
            "description": _M("记录无法继续解析或超过扫描上限（已截断）"),
            "truncated": True,
        }


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _root_children(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    if kind == "fields":
        return iter(child[1])
    if kind == "records":
        records, stop, cut = _scan_records(ctx, child[1], child[2])

        def generate():
            for rec in records:
                yield _record_descriptor(ctx, rec, child[3])
            if cut:
                yield {
                    "type": "chunk",
                    "label": _M("剩余记录"),
                    "start": min(stop, ctx["size"]),
                    "end": min(child[2], ctx["size"]),
                    "description": _M("记录无法继续解析或超过扫描上限（已截断）"),
                    "truncated": True,
                }

        return generate()
    return iter(())


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < 12 or bytes(data[:4]) != SIGNATURE:
        raise CdrStructureError(_M("不是有效的 CorelDRAW 文件（缺少 RIFF 文件头）"))
    form = bytes(data[FORM_OFFSET:FORM_OFFSET + FORM_SIZE])
    if not (form.startswith(b"CDR") or form.startswith(b"cdr") or form.startswith(b"CDT")):
        raise CdrStructureError(
            _M(
                "RIFF 表单类型 {} 不是 CDR，仅支持 RIFF 容器的 CorelDRAW 文件",
                _form_text(form),
            )
        )
    return {
        "data": data,
        "size": size,
        "deadline": deadline,
        "start": VERSION_OFFSET,
    }


def _records_context(
    data, size: int, deadline: ProbeDeadline, lengths: list[int]
) -> dict:
    """解压后的裸记录流：从 0 开始扫描，长度字段按块长度表换算。"""
    return {
        "data": data,
        "size": size,
        "deadline": deadline,
        "start": 0,
        "bare": True,
        "lengths": lengths,
    }


def _records_root_descriptor(ctx: dict, size: int) -> dict:
    records, _stop, cut = _top_records(ctx)
    count = _M("{} 个记录块", len(records))
    if cut:
        count = count + _M("（未扫描完）")
    return {
        "type": "cdr",
        "label": _M("CDR 压缩列表"),
        "start": 0,
        "end": size,
        "description": _join(_M("解压后的 CDR 记录"), count, _M("按需展开")),
        "container": True,
        "has_children": True,
    }


def _root_descriptor(ctx: dict, size: int) -> dict:
    version = _version_info(ctx)
    records, _stop, cut = _top_records(ctx)
    count = _M("{} 个顶层记录块", len(records))
    if cut:
        count = count + _M("（未扫描完）")
    return {
        "type": "cdr",
        "label": "CDR",
        "start": 0,
        "end": size,
        "description": _join(version["text"], count, _M("按需展开")),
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
    """构建（或按路径展开）CDR 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=CdrStructureError,
        format="cdr",
        references=CDR_REFERENCES,
        empty_message=_M("文件为空，无法解析 CDR 结构"),
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
        value_supported=False,
    )


def build_records_result(
    path: Path,
    lengths: list[int],
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """解析解压后的 CDR 记录流（节点框的「解压结构」）。

    ``lengths`` 是 cmpr 列表里的块长度表；记录的长度字段按下标取表项。返回的
    偏移是解压内容里的相对值，由调用方按「节点起点 + 相对偏移」换算。
    """
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=CdrStructureError,
        format="cdr",
        references=CDR_REFERENCES,
        empty_message=_M("解压结果为空，无法解析 CDR 记录"),
        ctx_factory=lambda data, size, deadline: _records_context(
            data, size, deadline, lengths
        ),
        children=_children,
        root_factory=_records_root_descriptor,
        value_supported=False,
    )
