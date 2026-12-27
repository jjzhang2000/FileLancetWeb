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
  内容由节点框按需读取 Hex；``cmpr`` 压缩列表不解压，给出可读说明。

容错：RIFF 或表单类型不符时抛 ``CdrStructureError``；记录长度越界、标签不是可读
ASCII（说明后面是压缩数据或已损坏）、嵌套过深都产出可读说明并标截断，不抛原生
异常，也不越界读取。
"""

from __future__ import annotations

from pathlib import Path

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
from app.structure.model import StructureReference, StructureResult

CDR_REFERENCES = (
    StructureReference(
        label="CorelDRAW 文件格式（Just Solve the File Format Problem）",
        url="http://fileformats.archiveteam.org/wiki/CorelDRAW",
    ),
    StructureReference(
        label="libcdr（CorelDRAW 解析库）",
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

# 记录 / 列表类型的中文含义（取自 libcdr 的四字符标识；未列出的按原样显示）
_CHUNK_NAMES: dict[bytes, str] = {
    b"vrsn": "版本",
    b"fver": "版本（16 字节）",
    b"doc ": "文档",
    b"page": "页面",
    b"layr": "图层",
    b"obj ": "对象",
    b"grp ": "图层组",
    b"lnkg": "链接组",
    b"vect": "矢量图形",
    b"clpt": "裁剪路径",
    b"stlt": "文本样式",
    b"styd": "样式定义",
    b"txsm": "文本内容",
    b"udta": "用户数据",
    b"font": "字体",
    b"fill": "填充",
    b"fild": "填充定义",
    b"outl": "轮廓",
    b"arrw": "箭头",
    b"bmp ": "位图",
    b"bmpt": "位图",
    b"bmpx": "位图",
    b"bmpf": "位图字段",
    b"ftil": "填充平铺",
    b"iccd": "ICC 色彩配置",
    b"iccp": "ICC 色彩配置",
    b"bbox": "边界框",
    b"flgs": "标志",
    b"mcfg": "配置",
    b"ppdt": "页面尺寸",
    b"uidr": "唯一标识",
    b"vpat": "矢量图案",
    b"ole2": "嵌入对象（OLE）",
    b"olel": "嵌入对象（OLE）",
    b"cmpr": "压缩列表",
    b"summ": "摘要",
    b"sytr": "符号定义",
}

# 表单类型的特殊取值（其余按第四字节的版本字符换算）
_FORM_SPECIALS: dict[bytes, str] = {
    b"CDR ": "CorelDRAW 3.0",
    b"cdr8": "CorelDRAW 8.0（双向文本）",
    b"CDT ": "CorelDRAW 4.4 模板",
    b"CDST": "CorelDRAW 模板",
    b"DESC": "CorelDRAW 12.5 模板",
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
        return f"CorelDRAW {series}（{major}.{minor}）"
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
    return f"未知表单类型 {_form_text(form)}"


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
            info["detail"] = f"vrsn · 主版本 {major} × 100 + 次版本 {minor} = {value}"
        elif tag == b"fver" and declared >= 16 and size >= VERSION_OFFSET + 8 + 16:
            # 16 字节内容：倒数第 2 字节主版本、倒数第 3 字节次版本
            minor = data[VERSION_OFFSET + 8 + 13]
            major = data[VERSION_OFFSET + 8 + 14]
            info["text"] = _version_name(major, minor)
            info["detail"] = f"fver · 16 B · 主版本 {major} · 次版本 {minor}"
    if not info["text"] and size >= FORM_OFFSET + FORM_SIZE:
        info["text"] = _form_label(bytes(data[FORM_OFFSET:FORM_OFFSET + FORM_SIZE]))
    ctx["version"] = info
    return info


def _printable_tag(tag: bytes) -> bool:
    """记录标识必须是可读 ASCII（压缩数据或损坏时会出现非可读字节）。"""
    return all(0x20 <= byte <= 0x7E for byte in tag)


# ---------------------------------------------------------------------------
# 记录扫描与节点构造
# ---------------------------------------------------------------------------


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
        declared = _read_u32(data, pos + 4)
        data_start = pos + 8
        available = limit - data_start
        end = data_start + min(declared, available)
        overrun = declared > available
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
    """顶层记录块（偏移 12 起）：根层摘要与子项共用一次扫描结果。"""
    cached = ctx.get("top")
    if cached is not None:
        return cached
    result = _scan_records(ctx, VERSION_OFFSET, ctx["size"])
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
            "description": "列表类型字段被截断",
            "truncated": True,
        }
    list_type = bytes(data[rec["data_start"]:rec["data_start"] + 4])
    list_text = _form_text(list_type)
    list_name = _CHUNK_NAMES.get(list_type, "")
    label = f"{tag_text} {list_text}"
    description = _join(
        f"列表类型 {list_text}",
        list_name,
        f"{length:,} B",
        "长度越界（已截断）" if rec["truncated"] else "",
    )
    if list_type == b"cmpr":
        node = _data_descriptor(
            label, rec["data_start"], rec["end"], description + " · 压缩列表暂不支持解压",
            "chunk",
        )
        node["truncated"] = True
        return node
    if depth + 1 > MAX_DEPTH:
        return {
            "type": "chunk",
            "label": label,
            "start": rec["start"],
            "end": rec["end"],
            "description": description + " · 嵌套超过深度上限，不再展开",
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


def _record_descriptor(ctx: dict, rec: dict, depth: int) -> dict:
    tag = rec["tag"]
    if tag in (b"RIFF", b"LIST"):
        return _list_descriptor(ctx, rec, depth)
    if tag in (b"vrsn", b"fver"):
        return _version_record_descriptor(ctx, rec)
    tag_text = _form_text(tag)
    name = _CHUNK_NAMES.get(tag, "")
    length = max(0, rec["end"] - rec["data_start"])
    description = _join(
        name,
        f"{length:,} B" if not rec["truncated"] else f"声明 {rec['declared']:,} B，已截断",
    )
    node = _data_descriptor(tag_text, rec["data_start"], rec["end"], description, "chunk")
    if rec["truncated"]:
        node["truncated"] = True
    return node


def _header_descriptor(ctx: dict) -> dict:
    """RIFF 文件头：签名、声明长度与表单类型（版本字符换算成 CorelDRAW 版本）。"""
    data, size = ctx["data"], ctx["size"]
    fields = [_field(data, "Signature", 0, 4, "RIFF · RIFF 容器")]
    if size >= 8:
        declared = _read_u32(data, 4)
        total = declared + 8
        text = f"声明 {declared:,} B（含头共 {total:,} B）"
        if total != size:
            text += f" · 文件实际 {size:,} B"
        fields.append(_field(data, "声明长度", 4, 4, text))
    if size >= FORM_OFFSET + FORM_SIZE:
        form = bytes(data[FORM_OFFSET:FORM_OFFSET + FORM_SIZE])
        fields.append(
            _field(
                data, "表单类型", FORM_OFFSET, FORM_SIZE,
                f"{_form_text(form)} · {_form_label(form)}",
            )
        )
    version = _version_info(ctx)
    return {
        "type": "header",
        "label": "File Header",
        "start": 0,
        "end": min(12, size),
        "description": _join(version["text"], "RIFF 容器"),
        "container": True,
        "has_children": True,
        "child": ("fields", fields),
    }


# ---------------------------------------------------------------------------
# 子项分发与对外入口
# ---------------------------------------------------------------------------


def _root_children(ctx: dict):
    yield _header_descriptor(ctx)
    records, stop, cut = _top_records(ctx)
    for rec in records:
        yield _record_descriptor(ctx, rec, 0)
    if cut:
        yield {
            "type": "chunk",
            "label": "剩余记录",
            "start": min(stop, ctx["size"]),
            "end": ctx["size"],
            "description": "记录无法继续解析或超过扫描上限（已截断）",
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
                    "label": "剩余记录",
                    "start": min(stop, ctx["size"]),
                    "end": min(child[2], ctx["size"]),
                    "description": "记录无法继续解析或超过扫描上限（已截断）",
                    "truncated": True,
                }

        return generate()
    return iter(())


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < 12 or bytes(data[:4]) != SIGNATURE:
        raise CdrStructureError("不是有效的 CorelDRAW 文件（缺少 RIFF 文件头）")
    form = bytes(data[FORM_OFFSET:FORM_OFFSET + FORM_SIZE])
    if not (form.startswith(b"CDR") or form.startswith(b"cdr") or form.startswith(b"CDT")):
        raise CdrStructureError(
            f"RIFF 表单类型 {_form_text(form)} 不是 CDR，"
            "仅支持 RIFF 容器的 CorelDRAW 文件"
        )
    return {"data": data, "size": size, "deadline": deadline}


def _root_descriptor(ctx: dict, size: int) -> dict:
    version = _version_info(ctx)
    records, _stop, cut = _top_records(ctx)
    count = f"{len(records)} 个顶层记录块"
    if cut:
        count += "（未扫描完）"
    return {
        "type": "cdr",
        "label": "CDR",
        "start": 0,
        "end": size,
        "description": _join(version["text"], count, "按需展开"),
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
        empty_message="文件为空，无法解析 CDR 结构",
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
        value_supported=False,
    )
