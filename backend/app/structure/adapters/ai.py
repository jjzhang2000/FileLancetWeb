"""AI（Adobe Illustrator）结构适配器：PDF 兼容容器与 PostScript 版本两种形态。

Illustrator 9 起保存的 .ai 默认带「创建 PDF 兼容文件」，文件本身是一份完整 PDF
（文件头 ``%PDF``），Illustrator 的私有（PGF）数据以 ``/AIPrivateData`` 标记流嵌在
PDF 对象里；更早的版本（或关闭 PDF 兼容时）直接是 PostScript/EPS 文本（文件头
``%!PS-Adobe-3.x``）。

两种形态共用同一套惰性契约（``build_result(path, pointer, offset, limit, value)``，
每次只返回目标节点的一层直接子项）：

- PDF 兼容：Signature → AI 私有数据 → 文档信息（/Info）→ 完整的 PDF 结构
  （交叉引用表 / trailer / 对象 / 对象流 / 页面树 / 加密 / 文件尾）。PDF 部分直接
  复用 ``adapters.pdf`` 的解析与节点描述（xref、对象、流数据、页面树都走同一实现），
  不在本适配器里重写一套 PDF 解析器；PDF 自己的 Signature 节点被跳过，避免重复。
- PostScript 版：Signature → DSC 头注释（``%%Creator`` / ``%%BoundingBox`` /
  ``%%Pages`` …）→ 页面标记（``%%Page``）→ PostScript 数据（文本数据节点，内容由
  节点框按需预览 / Hex）→ 文件尾。

与 PDF 的区分：注册表在扩展名为 ``.ai`` 且内容检测为 PDF 时优先按 AI 解析，由本
适配器判定容器形态并把 AI 私有数据的位置写进结构；``.pdf`` 仍走 PDF 适配器，
两边不会互相误判（把普通 PDF 改名成 .ai 时，AI 私有数据节点会给出可读说明）。

容错：文件头既不是 ``%PDF``（前 1024 字节内，规范允许少量前导字节）也不是 ``%!``
时抛 ``AiStructureError``；私有数据标记只在有限窗口内检索，找不到时给出可读说明
而不是失败；PostScript 的 DSC 注释与页面标记同样有数量 / 字节上限，超出即标
截断，不抛原生异常。
"""

from __future__ import annotations

import re
from pathlib import Path

from app import i18n
from app.services import bytes_view
from app.structure.adapters import lazy_common, pdf
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    data_descriptor as _data_descriptor,
    join_text as _join,
    leaf as _leaf,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "PRONOM fmt/558（Adobe Illustrator 9.0）": (
        "PRONOM fmt/558 (Adobe Illustrator 9.0)"
    ),
    "AI 私有数据": "AI private data",
    "仅在文件前 {} MB 内检索": "Searched only the first {} MB of the file",
    "未找到 /AIPrivateData 标记": "/AIPrivateData marker not found",
    "可能是未勾选「创建 PDF 兼容文件」的旧版本，或由其他程序转出的 PDF": (
        "Possibly an older version saved without \"Create PDF Compatible File\", "
        "or a PDF written by another program"
    ),
    "已定位至少 {} 处 /AIPrivateData 标记（首个偏移 {:,}）": (
        "At least {} /AIPrivateData markers, first at offset {:,}"
    ),
    "已定位 {} 处 /AIPrivateData 标记（首个偏移 {:,}）": (
        "{} /AIPrivateData markers, first at offset {:,}"
    ),
    "Illustrator 私有（PGF）数据，内容不公开，暂不解码": (
        "Illustrator private (PGF) data; the format is undocumented, so it is not decoded"
    ),
    "文档信息": "Document info",
    "trailer 没有 /Info，无法读取标题与生成程序": (
        "Trailer has no /Info; title and producer are unavailable"
    ),
    "确认由 Illustrator 生成": "Produced by Illustrator",
    "未在 /Creator 与 /Producer 里发现 Illustrator": (
        "No Illustrator in /Creator or /Producer"
    ),
    "{} 个字段": "{} fields",
    "PDF 兼容的 Illustrator 文件（%PDF 文件头）": (
        "PDF-compatible Illustrator file (%PDF header)"
    ),
    "文件头": "Header",
    "注释": "Comment",
    "DSC 注释": "DSC comments",
    "没有可读的 DSC 头注释": "No readable DSC header comments",
    "{} 条头注释（%%Creator · %%BoundingBox · %%Pages …）": (
        "{} header comments (%%Creator · %%BoundingBox · %%Pages …)"
    ),
    " · 超过 {} 条，已截断": " · More than {} comments, truncated",
    "页面标记": "Page marks",
    "没有找到 %%Page 标记（可能是单页结构）": (
        "No %%Page marker found (possibly a single-page document)"
    ),
    "{} 个 %%Page 标记": "{} %%Page markers",
    "按文档顺序排列": "In document order",
    "仅扫描文件前 4 MB，可能有遗漏": (
        "Only the first 4 MB was scanned; entries may be missing"
    ),
    "PostScript 数据": "PostScript data",
    "没有可读的正文数据": "No readable body data",
    "PostScript 指令（按需预览 / Hex）": (
        "PostScript instructions (preview / hex on demand)"
    ),
    "文件尾": "End of file",
    "未找到 %%EOF（文件可能被截断）": "%%EOF not found (file may be truncated)",
    "%%EOF 位于 {:,}": "%%EOF at {:,}",
    "PostScript 版 Illustrator 文件": "PostScript Illustrator file",
    "不是有效的 Illustrator 文件（文件头既不是 %PDF 也不是 PostScript）": (
        "Not a valid Illustrator file (header is neither %PDF nor PostScript)"
    ),
    "PDF 兼容 · {}": "PDF-compatible · {}",
    "共 {:,} 页": "{:,} pages in total",
    "AI 私有数据与 PDF 结构按需展开": (
        "AI private data and PDF structure expand on demand"
    ),
    "PostScript 版": "PostScript version",
    "{} 页": "{} pages",
    "声明 {} 页": "{} pages declared",
    "DSC 注释与 PostScript 数据按需展开": (
        "DSC comments and PostScript data expand on demand"
    ),
    "文件为空，无法解析 AI 结构": "File is empty; AI structure cannot be parsed",
    # DSC 值拆字段
    "左": "Left",
    "下": "Bottom",
    "右": "Right",
    "上": "Top",
    "值": "Value",
    "创建日期": "Creation date",
    "时间": "Time",
    "字体": "Font",
    "字体 {}": "Font {}",
    "ProcSet {}": "ProcSet {}",
    "{} × {} pt": "{} × {} pt",
    "{} 项": "{} items",
})

AI_REFERENCES = (
    StructureReference(
        label="PRONOM fmt/558（Adobe Illustrator 9.0）",
        label_en="PRONOM fmt/558 (Adobe Illustrator 9.0)",
        url="https://pronom.nationalarchives.gov.uk/fmt/558",
    ),
    *pdf.PDF_REFERENCES,
)

# PDF 兼容版本的签名：规范允许文件头出现在前 1024 字节内（前面可能有少量垃圾字节）
SIGNATURE_PDF = b"%PDF"
PDF_WINDOW = 1024
# PostScript 版本的签名（EPS 同样是 %! 开头，AI 的 PostScript 版以 %!PS-Adobe- 起）
SIGNATURE_PS = b"%!"

# AI 私有数据标记：只做定位与说明，不解码（PGF 是未公开的私有格式）
AI_MARKERS = (b"AIPrivateData", b"Adobe Illustrator")
MARKER_SCAN_BYTES = 4 * 1024 * 1024
MAX_AI_MARKERS = 50

# DSC 头注释：只读文件开头有限字节，条数与字节数都有上限
MAX_DSC_COMMENTS = 200
DSC_SCAN_BYTES = 256 * 1024
# %%Page 标记的扫描窗口与条数上限
PAGE_SCAN_BYTES = 4 * 1024 * 1024
MAX_PS_PAGES = 500
# 文件尾扫描窗口
EOF_WINDOW = 2048


class AiStructureError(LazyStructureError):
    """AI 结构无法解析（不是 AI、文件为空或节点路径不存在）。"""


def _container_kind(data, size: int) -> str | None:
    """容器形态：pdf（PDF 兼容） / postscript（老版本） / None（不是 AI）。"""
    if size >= len(SIGNATURE_PDF):
        if SIGNATURE_PDF in bytes(data[: min(size, PDF_WINDOW)]):
            return "pdf"
    if size >= len(SIGNATURE_PS) and bytes(data[: len(SIGNATURE_PS)]) == SIGNATURE_PS:
        return "postscript"
    return None


def is_pdf_compatible(path: Path) -> bool:
    """文件是否是 PDF 兼容的 AI（供分析服务判断 PDF 预览能力与 /pdf 路由）。"""
    try:
        head = bytes_view.read_range(path, 0, PDF_WINDOW)
    except OSError:
        return False
    return SIGNATURE_PDF in head


# ---------------------------------------------------------------------------
# PDF 兼容版本：私有数据、文档信息与公共签名
# ---------------------------------------------------------------------------


def _marker_hits(ctx: dict) -> tuple[list[tuple[int, bytes]], bool]:
    """AI 私有数据标记：返回 ([(偏移, 标记)], 是否因窗口上限未扫完)。"""
    cached = ctx.get("markers")
    if cached is not None:
        return cached
    data, size = ctx["data"], ctx["size"]
    window = min(size, MARKER_SCAN_BYTES)
    head = bytes(data[:window])
    hits: list[tuple[int, bytes]] = []
    for marker in AI_MARKERS:
        start = 0
        while len(hits) < MAX_AI_MARKERS:
            index = head.find(marker, start)
            if index < 0:
                break
            hits.append((index, marker))
            start = index + 1
    hits.sort()
    result = (hits, window < size)
    ctx["markers"] = result
    return result


def _private_descriptor(ctx: dict) -> dict:
    """AI 私有数据：只给标记位置与可读说明，内容不公开也无需解码。"""
    hits, clipped = _marker_hits(ctx)
    scope = (
        _M("仅在文件前 {} MB 内检索", MARKER_SCAN_BYTES // (1024 * 1024))
        if clipped
        else ""
    )
    if not hits:
        return _leaf(
            "ai-private",
            _M("AI 私有数据"),
            _join(
                _M("未找到 /AIPrivateData 标记"),
                _M(
                    "可能是未勾选「创建 PDF 兼容文件」的旧版本，或由其他程序转出的 PDF"
                ),
                scope,
            ),
        )
    first = hits[0][0]
    located = (
        _M("已定位至少 {} 处 /AIPrivateData 标记（首个偏移 {:,}）", len(hits), first)
        if len(hits) >= MAX_AI_MARKERS
        else _M("已定位 {} 处 /AIPrivateData 标记（首个偏移 {:,}）", len(hits), first)
    )
    return {
        "type": "ai-private",
        "label": _M("AI 私有数据"),
        "start": first,
        "end": first,
        "description": _join(
            located,
            _M("Illustrator 私有（PGF）数据，内容不公开，暂不解码"),
            scope,
        ),
    }


def _info_text(value) -> str:
    """Info 字典里的字符串值转可读文本（复用 PDF 适配器的解码规则）。"""
    if isinstance(value, bytes):
        return pdf._decode_text_string(value)
    if value is None:
        return ""
    return str(value)[:200]


def _info_descriptor(ctx: dict) -> dict:
    """文档信息（/Info）：Creator / Producer 是判定「是否 Illustrator」的关键字段。"""
    doc = ctx["pdf"]["doc"]
    info = doc.value(doc.trailer.get("Info"))
    if not isinstance(info, dict) or not info:
        return _leaf(
            "metadata",
            _M("文档信息"),
            _M("trailer 没有 /Info，无法读取标题与生成程序"),
        )
    fields = pdf._info_items(doc, info)
    creator = _info_text(doc.value(info.get("Creator")))
    producer = _info_text(doc.value(info.get("Producer")))
    illustrator = "Illustrator" in creator or "Illustrator" in producer
    return {
        "type": "metadata",
        "label": _M("文档信息"),
        "start": 0,
        "end": 0,
        "description": _join(
            f"/Creator {creator}" if creator else "",
            f"/Producer {producer}" if producer else "",
            _M("确认由 Illustrator 生成")
            if illustrator
            else _M("未在 /Creator 与 /Producer 里发现 Illustrator"),
            _M("{} 个字段", len(fields)),
        ),
        "container": bool(fields),
        "has_children": bool(fields),
        "child": ("list", fields) if fields else None,
    }


def _pdf_signature_descriptor(ctx: dict) -> dict:
    """PDF 兼容版本的签名节点：文件头 + 说明它是 AI 而不是普通 PDF。"""
    # 只取第一行：PDF 第二行常是二进制标记，直接解码会带出不可读字符
    header = (
        bytes(ctx["data"][:16]).split(b"\n", 1)[0].decode("latin-1", "replace").strip()
    )
    return {
        "type": "signature",
        "label": "Signature",
        "start": 0,
        "end": min(8, ctx["size"]),
        "description": _join(
            header, _M("PDF 兼容的 Illustrator 文件（%PDF 文件头）")
        ),
    }


def _pdf_root_children(ctx: dict):
    """AI 专属子项 + PDF 适配器的根子项（跳过它自己的 Signature）。"""
    yield _pdf_signature_descriptor(ctx)
    yield _private_descriptor(ctx)
    yield _info_descriptor(ctx)
    for index, desc in enumerate(pdf._children(ctx["pdf"], None)):
        if index == 0:
            # PDF 的 Signature 已由 AI 版签名节点替代
            continue
        yield desc


# ---------------------------------------------------------------------------
# PostScript 版本：DSC 头注释、页面标记、数据段与文件尾
# ---------------------------------------------------------------------------


def _dsc_lines(ctx: dict) -> tuple[list[tuple[int, int, str]], bool]:
    """DSC 头注释：返回 ([(偏移, 长度, 文本)], 是否因上限停止)。

    头注释是从文件开头连续以 ``%`` 起始的行，遇到 ``%%EndComments`` 或第一条
    非注释行（正文开始）即停；只在有限字节与条数内扫描。
    """
    cached = ctx.get("dsc")
    if cached is not None:
        return cached
    data, size = ctx["data"], ctx["size"]
    window = min(size, DSC_SCAN_BYTES)
    head = bytes(data[:window])
    lines: list[tuple[int, int, str]] = []
    pos = 0
    cut = False
    while pos < len(head):
        end = head.find(b"\n", pos)
        if end < 0:
            end = len(head)
        raw = head[pos:end].rstrip(b"\r")
        if not raw.startswith(b"%"):
            break
        if len(lines) >= MAX_DSC_COMMENTS:
            cut = True
            break
        text = raw.decode("latin-1", "replace")
        lines.append((pos, len(raw), text))
        pos = end + 1
        if text.startswith("%%EndComments"):
            break
    result = (lines, cut)
    ctx["dsc"] = result
    return result


# ---------------------------------------------------------------------------
# DSC 头注释的值拆字段
# ---------------------------------------------------------------------------

# BoundingBox 系列：4 个数值（HiRes 版本是浮点数）
_BBOX_KEYS = frozenset({
    "BoundingBox",
    "HiResBoundingBox",
    "PageBoundingBox",
    "HiResPageBoundingBox",
    "DocumentBoundingBox",
    "EPSBoundingBox",
})

# 字体清单：逗号或空白分隔的 PostScript 字体名
_FONT_KEYS = frozenset({
    "DocumentFonts",
    "DocumentNeededFonts",
    "DocumentSuppliedFonts",
    "DocumentNeededResources",
    "DocumentSuppliedResources",
})

# ProcSet 清单：形如 Adobe_level2_AI5 1.0 的成对项
_PROCSET_KEYS = frozenset({"DocumentProcSets"})

_PS_MONTHS = {
    "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04",
    "May": "05", "Jun": "06", "Jul": "07", "Aug": "08",
    "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12",
}

# DSC 日期：Fri Dec 19 10:30:00 2025
_PS_DATE_RE = re.compile(
    r"^[A-Za-z]{3}\s+([A-Za-z]{3})\s+(\d{1,2})\s+"
    r"(\d{2}):(\d{2}):(\d{2})\s+(\d{4})$"
)


def _ps_date(text: str) -> str:
    """DSC 的 CreationDate → ``YYYY-MM-DD HH:MM:SS``；无法识别返回空串。"""
    match = _PS_DATE_RE.match(text.strip())
    if match is None:
        return ""
    month, day, hour, minute, second, year = match.groups()
    month_text = _PS_MONTHS.get(month.capitalize())
    if month_text is None:
        return ""
    return f"{year}-{month_text}-{int(day):02d} {hour}:{minute}:{second}"


def _value_fields(data, offset: int, text: str) -> tuple[list[dict], object]:
    """把一条 DSC 注释的值拆成字段：返回 (字段, 附加说明)。

    位置按值在原始行里的实际偏移计算，字段的 Hex 区间与文本一一对应；
    无法识别的关键字只给一个「值」字段，不做猜测。
    """
    colon = text.find(":")
    if colon < 0:
        return [], ""
    raw = text[colon + 1:]
    value = raw.strip()
    if not value or value in ("(atend)", "(null)"):
        return [], ""
    value_start = offset + colon + 1 + (len(raw) - len(raw.lstrip()))
    key = text[:colon].strip().lstrip("%")
    items: list[dict] = []
    note: object = ""

    if key in _BBOX_KEYS:
        parts = value.split()
        labels = (_M("左"), _M("下"), _M("右"), _M("上"))
        if len(parts) == 4 and all(_is_number(part) for part in parts):
            cursor = value_start
            for label_, token in zip(labels, parts):
                position = text.find(token, cursor - offset)
                if position < 0:
                    position = cursor - offset
                items.append(
                    lazy_common.field_descriptor(
                        data, label_, offset + position, len(token), token
                    )
                )
                cursor = offset + position + len(token)
            try:
                width = float(parts[2]) - float(parts[0])
                height = float(parts[3]) - float(parts[1])
                note = _M("{} × {} pt", f"{width:g}", f"{height:g}")
            except ValueError:
                note = ""
        return items, note

    if key == "CreationDate":
        stamp = _ps_date(value)
        items = [
            lazy_common.field_descriptor(
                data, _M("创建日期"), value_start, len(value), value
            )
        ]
        if stamp:
            note = i18n.join(" ", _M("时间"), stamp)
        return items, note

    if key in _FONT_KEYS or key in _PROCSET_KEYS:
        tokens = value.replace(",", " ").split()
        if key in _PROCSET_KEYS:
            pairs = (
                [f"{tokens[i]} {tokens[i + 1]}" for i in range(0, len(tokens) - 1, 2)]
                if len(tokens) % 2 == 0
                else tokens
            )
            labels = [_M("ProcSet {}", index + 1) for index in range(len(pairs))]
        else:
            pairs = tokens
            labels = [_M("字体 {}", index + 1) for index in range(len(pairs))]
        cursor = value_start - offset
        for label_, token in zip(labels, pairs):
            position = text.find(token, cursor)
            if position < 0:
                position = cursor
            items.append(
                lazy_common.field_descriptor(
                    data, label_, offset + position, len(token), token
                )
            )
            cursor = position + len(token)
        return items, _M("{} 项", len(items))

    return [
        lazy_common.field_descriptor(
            data, _M("值"), value_start, len(value), value
        )
    ], ""


def _is_number(text: str) -> bool:
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def _dsc_comment_descriptor(data, offset: int, length: int, text: str) -> dict:
    """一条 DSC 注释：标签取冒号前的关键字，值拆成可展开字段。"""
    key = text.partition(":")[0]
    name = key.strip().lstrip("%")
    if text.startswith("%!"):
        label = _M("文件头")
    elif name:
        label = name[:40]
    else:
        label = _M("注释")
    description = " ".join(text.split())
    if len(description) > 200:
        description = description[:200] + "…"
    node = {
        "type": "dsc-comment",
        "label": label,
        "start": offset,
        "end": offset + length,
        "description": description,
    }
    if text.startswith("%!"):
        return node
    fields, note = _value_fields(data, offset, text)
    if fields:
        node["description"] = _join(description, note)
        node["container"] = True
        node["has_children"] = True
        node["child"] = ("fields", fields)
    return node


def _dsc_descriptor(ctx: dict) -> dict:
    lines, cut = _dsc_lines(ctx)
    if not lines:
        return _leaf("dsc", _M("DSC 注释"), _M("没有可读的 DSC 头注释"))
    items = [_dsc_comment_descriptor(ctx["data"], *line) for line in lines]
    start = lines[0][0]
    last_offset, last_length, _text = lines[-1]
    description = _M(
        "{} 条头注释（%%Creator · %%BoundingBox · %%Pages …）", len(items)
    )
    if cut:
        description = description + _M(" · 超过 {} 条，已截断", MAX_DSC_COMMENTS)
    return {
        "type": "dsc",
        "label": _M("DSC 注释"),
        "start": start,
        "end": last_offset + last_length,
        "description": description,
        "container": True,
        "has_children": True,
        "truncated": cut,
        "child": ("list", items),
    }


def _page_hits(ctx: dict) -> tuple[list[tuple[int, int, str]], bool]:
    """``%%Page`` 标记：返回 ([(行起点, 行终点, 行文本)], 是否因窗口上限未扫完)。"""
    cached = ctx.get("pages")
    if cached is not None:
        return cached
    data, size = ctx["data"], ctx["size"]
    window = min(size, PAGE_SCAN_BYTES)
    head = bytes(data[:window])
    needle = b"%%Page:"
    hits: list[tuple[int, int, str]] = []
    start = 0
    while len(hits) < MAX_PS_PAGES:
        index = head.find(needle, start)
        if index < 0:
            break
        end = head.find(b"\n", index)
        if end < 0:
            end = window
        text = head[index:end].decode("latin-1", "replace").rstrip()
        hits.append((index, end, text))
        start = end + 1
    result = (hits, window < size)
    ctx["pages"] = result
    return result


def _ps_page_descriptor(index: int, offset: int, end: int, text: str) -> dict:
    description = " ".join(text.split())
    if len(description) > 200:
        description = description[:200] + "…"
    return {
        "type": "page",
        "label": f"Page {index + 1}",
        "start": offset,
        "end": end,
        "description": description,
    }


def _ps_pages_descriptor(ctx: dict) -> dict:
    hits, clipped = _page_hits(ctx)
    if not hits:
        return _leaf(
            "ps-pages",
            _M("页面标记"),
            _M("没有找到 %%Page 标记（可能是单页结构）"),
        )
    return {
        "type": "ps-pages",
        "label": _M("页面标记"),
        "start": hits[0][0],
        "end": hits[-1][1],
        "description": _join(
            _M("{} 个 %%Page 标记", len(hits)),
            _M("按文档顺序排列")
            if not clipped
            else _M("仅扫描文件前 4 MB，可能有遗漏"),
        ),
        "container": True,
        "has_children": True,
        "child": ("ps-pages",),
    }


def _body_start(ctx: dict) -> int:
    """PostScript 数据段起点：DSC 头注释结束后的第一行。"""
    lines, _cut = _dsc_lines(ctx)
    if not lines:
        return 0
    offset, length, _text = lines[-1]
    return min(offset + length + 1, ctx["size"])


def _body_descriptor(ctx: dict) -> dict:
    """PostScript 指令数据：文本可直接预览，字节交给节点框按需读取。"""
    start = _body_start(ctx)
    end = ctx["size"]
    if start >= end:
        return _leaf("data", _M("PostScript 数据"), _M("没有可读的正文数据"))
    node = _data_descriptor(
        _M("PostScript 数据"),
        start,
        end,
        _M("PostScript 指令（按需预览 / Hex）"),
        "data",
        preview="text",
        mime="application/postscript",
    )
    # tree_data 会随 extra 原样序列化，只放纯文本；双语由节点 label 承担
    node["data"]["name"] = str(node["label"])
    return node


def _ps_eof_descriptor(ctx: dict) -> dict:
    data, size = ctx["data"], ctx["size"]
    window = min(size, EOF_WINDOW)
    tail = bytes(data[size - window: size])
    index = tail.rfind(b"%%EOF")
    if index < 0:
        return _leaf("eof", _M("文件尾"), _M("未找到 %%EOF（文件可能被截断）"))
    offset = size - window + index
    return _leaf(
        "eof",
        _M("文件尾"),
        _M("%%EOF 位于 {:,}", offset),
        offset,
        min(offset + 5, size),
    )


def _ps_signature_descriptor(ctx: dict) -> dict:
    header = bytes(ctx["data"][:16]).decode("latin-1", "replace").strip()
    return {
        "type": "signature",
        "label": "Signature",
        "start": 0,
        "end": min(16, ctx["size"]),
        "description": _join(header, _M("PostScript 版 Illustrator 文件")),
    }


def _ps_root_children(ctx: dict):
    yield _ps_signature_descriptor(ctx)
    yield _dsc_descriptor(ctx)
    yield _ps_pages_descriptor(ctx)
    yield _body_descriptor(ctx)
    yield _ps_eof_descriptor(ctx)


# ---------------------------------------------------------------------------
# 子项分发与对外入口
# ---------------------------------------------------------------------------


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _pdf_root_children(ctx) if ctx["kind"] == "pdf" else _ps_root_children(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    if ctx["kind"] == "pdf":
        # PDF 部分（xref / 对象 / 对象流 / 页面树 / 文档信息字段）全部交给 PDF 适配器
        return pdf._children(ctx["pdf"], desc)
    kind = child[0]
    if kind == "list":
        return iter(child[1])
    if kind == "fields":
        return iter(child[1])
    if kind == "ps-pages":
        hits, _clipped = _page_hits(ctx)
        return iter(
            _ps_page_descriptor(index, offset, end, text)
            for index, (offset, end, text) in enumerate(hits)
        )
    return iter(())


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    kind = _container_kind(data, size)
    if kind is None:
        raise AiStructureError(
            _M("不是有效的 Illustrator 文件（文件头既不是 %PDF 也不是 PostScript）")
        )
    ctx = {"data": data, "size": size, "deadline": deadline, "kind": kind}
    if kind == "pdf":
        ctx["pdf"] = pdf._context(data, size, deadline)
    return ctx


def _pdf_root_descriptor(ctx: dict, size: int) -> dict:
    doc = ctx["pdf"]["doc"]
    header = bytes(ctx["data"][:8]).decode("latin-1", "replace").strip()
    pages = doc.page_count()
    return {
        "type": "ai",
        "label": "AI",
        "start": 0,
        "end": size,
        "description": _join(
            _M("PDF 兼容 · {}", header),
            _M("共 {:,} 页", pages) if pages else "",
            _M("AI 私有数据与 PDF 结构按需展开"),
        ),
        "container": True,
        "has_children": True,
    }


def _ps_root_descriptor(ctx: dict, size: int) -> dict:
    lines, _cut = _dsc_lines(ctx)
    creator = ""
    declared_pages = ""
    for _offset, _length, text in lines:
        if text.startswith("%%Creator:"):
            creator = text.partition(":")[2].strip()
        elif text.startswith("%%Pages:"):
            declared_pages = text.partition(":")[2].strip()
    hits, _clipped = _page_hits(ctx)
    page_text = (
        _M("{} 页", len(hits))
        if hits
        else (_M("声明 {} 页", declared_pages) if declared_pages else "")
    )
    return {
        "type": "ai",
        "label": "AI",
        "start": 0,
        "end": size,
        "description": _join(
            _M("PostScript 版"),
            creator,
            page_text,
            _M("DSC 注释与 PostScript 数据按需展开"),
        ),
        "container": True,
        "has_children": True,
    }


def _root_descriptor(ctx: dict, size: int) -> dict:
    if ctx["kind"] == "pdf":
        return _pdf_root_descriptor(ctx, size)
    return _ps_root_descriptor(ctx, size)


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）AI 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=AiStructureError,
        format="ai",
        references=AI_REFERENCES,
        empty_message=_M("文件为空，无法解析 AI 结构"),
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
        value_supported=False,
    )
