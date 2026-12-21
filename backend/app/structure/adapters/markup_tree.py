"""XML / HTML 惰性结构适配器：按节点路径逐层展开，不整文件解析。

和 ``json_tree`` 同一套契约：mmap 只读映射 + 字节级扫描，每次只定位目标节点
并解析它的一层直接子项；子项只带名称、类型、值预览与字节区间，展开时再按
路径取下一层，长属性值/长文本按需单独取值。

XML 与 HTML 复用同一个扫描器，差异只在容错策略：

- 严格 XML：只认显式闭合标签；
- HTML：忽略大小写、识别空元素（``br``/``img`` 等）、``script``/``style`` 走
  原始文本、``p``/``li``/``td`` 等可选闭合标签遇到同名兄弟即隐式闭合、EOF
  未闭合时内容延伸到文件末尾、多余的闭合标签直接跳过。

文件开头的 UTF-8 BOM（EF BB BF）是编码标记而非文档内容，单独作为一个
``bom`` 节点返回（偏移 0、长度 3），不并入文本节点；文档级的纯空白文本节点
不单独成行。

即使 HTML 极不严格，也只会多出/少掉子项，不会因为找不到闭合标签而抛错。
"""

from __future__ import annotations

import time
from pathlib import Path

from app.services import bytes_view
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    PROBE_SECONDS,
    TOTAL_PROBE_SECONDS,
    LazyStructureError,
    ScanTimeout,
)
from app.structure.model import (
    NodeKind,
    StructureNode,
    StructureReference,
    StructureResult,
)

XML_REFERENCES = (
    StructureReference(label="XML 1.0", url="https://www.w3.org/TR/xml/"),
    StructureReference(
        label="XML Namespaces", url="https://www.w3.org/TR/xml-names/"
    ),
)

HTML_REFERENCES = (
    StructureReference(
        label="HTML Standard", url="https://html.spec.whatwg.org/multipage/"
    ),
)

# HTML 空元素：不产生内容，也不参与嵌套
_HTML_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
})

# 内容为原始文本的元素：内部不再按标签解析
_HTML_RAW_TEXT = frozenset({"script", "style", "textarea", "title"})

# 可选闭合标签：遇到同名兄弟时隐式闭合
_HTML_AUTO_CLOSE = frozenset({
    "p", "li", "td", "th", "tr", "dt", "dd", "option", "optgroup",
    "thead", "tbody", "tfoot", "colgroup",
})

# 块级元素起始标签会隐式闭合未结束的 p（浏览器行为）
_HTML_CLOSES_P = frozenset({
    "address", "article", "aside", "blockquote", "div", "dl", "fieldset",
    "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
    "main", "nav", "ol", "pre", "section", "table", "ul",
})

# 节点类型（展示在「类型」列）
_TYPE_ELEMENT = "element"
_TYPE_ATTRIBUTE = "attribute"
_TYPE_TEXT = "text"
_TYPE_COMMENT = "comment"
_TYPE_DOCTYPE = "doctype"
_TYPE_PI = "processing-instruction"
_TYPE_CDATA = "cdata"
_TYPE_BOM = "bom"

# UTF-8 BOM：文件开头的 EF BB BF，属于编码标记而不是文档内容
_BOM = b"\xef\xbb\xbf"

_ROOT_NAMES = {"xml": "XML", "html": "HTML"}


class MarkupStructureError(LazyStructureError):
    """XML / HTML 结构无法解析。"""


# ---------------------------------------------------------------------------
# 标签扫描
# ---------------------------------------------------------------------------


def _tag_end(data, i: int) -> int:
    """从 '<' 开始找到标签结束的 '>'（跳过引号内的 '>'），找不到返回文件末尾。"""
    n = len(data)
    quote = 0
    j = i + 1
    while j < n:
        c = data[j]
        if quote:
            if c == quote:
                quote = 0
        elif c == 0x22 or c == 0x27:
            quote = c
        elif c == 0x3E:
            return j + 1
        j += 1
    return n


def _read_name(data, i: int) -> tuple[str, int]:
    """读取标签名（已跳过 '<'、'</' 或 '<!'/'<?'）。"""
    n = len(data)
    i = lazy_common.skip_ws(data, i)
    end = i
    while end < n and data[end] not in b" \t\r\n/>=":
        end += 1
    return lazy_common.decode(data, i, end), end


def _read_attrs(data, i: int):
    """读取属性列表，返回 (属性, 标签结束位置, 是否自闭合)。"""
    n = len(data)
    attrs: list[tuple[str, int, int, int | None]] = []
    while i < n:
        while i < n and data[i] in lazy_common.WS:
            i += 1
        if i >= n:
            return attrs, n, False
        c = data[i]
        if c == 0x3E:  # '>'
            return attrs, i + 1, False
        if c == 0x2F:  # '/'
            j = i + 1
            while j < n and data[j] in lazy_common.WS:
                j += 1
            if j < n and data[j] == 0x3E:
                return attrs, j + 1, True
            i += 1
            continue
        name_start = i
        while i < n and data[i] not in b" \t\r\n=>/":
            i += 1
        name = lazy_common.decode(data, name_start, i)
        while i < n and data[i] in lazy_common.WS:
            i += 1
        vstart: int | None = None
        vend: int | None = None
        if i < n and data[i] == 0x3D:  # '='
            i += 1
            while i < n and data[i] in lazy_common.WS:
                i += 1
            if i < n and (data[i] == 0x22 or data[i] == 0x27):
                quote = data[i]
                i += 1
                vstart = i
                closing = data.find(bytes([quote]), i)
                if closing == -1:
                    vend = n
                    i = n
                else:
                    vend = closing
                    i = closing + 1
            else:
                vstart = i
                while i < n and data[i] not in b" \t\r\n>":
                    i += 1
                vend = i
        if name:
            attrs.append((name, name_start, vstart if vstart is not None else name_start,
                          vend if vend is not None else name_start))
        else:
            i += 1
    return attrs, n, False


def _parse_tag(data, i: int):
    """解析 i 处的标签，返回 (种类, 名称, 结束位置, 属性, 是否自闭合)。"""
    n = len(data)
    if data[i:i + 4] == b"<!--":
        closing = data.find(b"-->", i + 4)
        return _TYPE_COMMENT, "", (n if closing == -1 else closing + 3), [], False
    if data[i:i + 9].upper() == b"<![CDATA[":
        closing = data.find(b"]]>", i + 9)
        return _TYPE_CDATA, "", (n if closing == -1 else closing + 3), [], False
    if data[i + 1:i + 2] == b"!":
        name, _ = _read_name(data, i + 2)
        return _TYPE_DOCTYPE, name.lower(), _tag_end(data, i), [], False
    if data[i + 1:i + 2] == b"?":
        name, _ = _read_name(data, i + 2)
        closing = data.find(b"?>", i + 2)
        return _TYPE_PI, name, (n if closing == -1 else closing + 2), [], False

    closing_tag = data[i + 1:i + 2] == b"/"
    name, pos = _read_name(data, i + 2 if closing_tag else i + 1)
    if closing_tag:
        return "end", name, _tag_end(data, i), [], False
    attrs, end, self_closing = _read_attrs(data, pos)
    return "start", name, end, attrs, self_closing


def _find_raw_close(data, start: int, name: str) -> int:
    """在原始文本元素内找到 ``</name>``，返回其后的位置（找不到返回文件末尾）。"""
    n = len(data)
    target = name.lower().encode("ascii", "ignore")
    j = start
    while j < n:
        k = data.find(b"</", j)
        if k == -1:
            return n
        name_end = k + 2 + len(target)
        if data[k + 2:name_end].lower() == target:
            return _tag_end(data, k)
        j = k + 2
    return n


def _element_end(
    data, i: int, tag_end: int, name: str, html: bool, deadline: float | None
) -> int:
    """计算元素结束位置（闭合标签之后）；HTML 不闭合时延伸到文件末尾。"""
    if html:
        lowered = name.lower()
        if lowered in _HTML_RAW_TEXT:
            return _find_raw_close(data, tag_end, lowered)
    n = len(data)
    depth = 1
    j = tag_end
    steps = 0
    while j < n:
        k = data.find(b"<", j)
        if k == -1:
            return n
        kind, tag_name, end, _, self_closing = _parse_tag(data, k)
        steps += 1
        if deadline is not None and (steps & 0xFF) == 0:
            if time.perf_counter() > deadline:
                raise ScanTimeout
        if kind == "start":
            if self_closing or (html and tag_name.lower() in _HTML_VOID):
                j = end
                continue
            if tag_name.lower() != name.lower():
                # 块级元素起始处隐式闭合未结束的 p（浏览器行为）
                if (
                    html
                    and name.lower() == "p"
                    and tag_name.lower() in _HTML_CLOSES_P
                ):
                    return k
                # 不同名的子元素不影响本元素的匹配闭合
                j = end
                continue
            if html and name.lower() in _HTML_AUTO_CLOSE:
                # 同名可选闭合标签：当前元素在兄弟处隐式结束
                return k
            depth += 1
        elif kind == "end":
            if tag_name.lower() == name.lower():
                depth -= 1
                if depth == 0:
                    return end
        j = end
    return n


def _has_children(data, content_start: int, content_end: int) -> bool:
    """内容区是否还有子项：跳过空白后不是闭合标签即视为有子项。"""
    j = lazy_common.skip_ws(data, content_start, content_end)
    if j >= content_end:
        return False
    return data[j:j + 2] != b"</"


# ---------------------------------------------------------------------------
# 子项枚举（一层）
# ---------------------------------------------------------------------------


def _descriptor(node_type: str, label: str, start: int, end: int, **kwargs) -> dict:
    desc = {
        "type": node_type,
        "label": label,
        "start": start,
        "end": end,
        "vstart": kwargs.get("vstart"),
        "vend": kwargs.get("vend"),
        "content_start": kwargs.get("content_start", -1),
        "content_end": kwargs.get("content_end", -1),
        "has_children": kwargs.get("has_children", False),
        "truncated": kwargs.get("truncated", False),
        "unresolved": kwargs.get("unresolved", False),
        "description": kwargs.get("description", ""),
        "attrs": kwargs.get("attrs") or [],
    }
    return desc


def _text_descriptor(data, start: int, end: int) -> dict:
    text = lazy_common.decode(data, start, end)
    stripped = text.strip()
    if stripped:
        lead = len(text) - len(text.lstrip())
        vstart = start + len(text[:lead].encode("utf-8"))
        vend = vstart + len(stripped.encode("utf-8"))
    else:
        vstart, vend = start, start
    shown, truncated = lazy_common.preview(stripped)
    return _descriptor(
        _TYPE_TEXT, "(text)", start, end,
        vstart=vstart, vend=vend, truncated=truncated, description=shown,
    )


def _attribute_descriptors(data, attrs) -> list[dict]:
    nodes: list[dict] = []
    for name, name_start, vstart, vend in attrs:
        if vend is None or vend <= vstart:
            shown, truncated = "", False
        else:
            shown, truncated = lazy_common.preview(
                lazy_common.decode(data, vstart, vend)
            )
        nodes.append(
            _descriptor(
                _TYPE_ATTRIBUTE, name, name_start, vend,
                vstart=vstart, vend=vend, truncated=truncated, description=shown,
            )
        )
    return nodes


def _element_descriptor(
    data,
    name: str,
    start: int,
    tag_end: int,
    end: int,
    attrs,
    content_start: int,
    content_end: int,
    has_children: bool | None = None,
    truncated: bool = False,
) -> dict:
    """元素节点：区间、内容范围与是否可展开。"""
    has_kids = (
        bool(attrs) or _has_children(data, content_start, content_end)
        if has_children is None
        else has_children
    )
    shown, shown_truncated = lazy_common.preview(
        lazy_common.decode(data, start, min(tag_end, start + lazy_common.PREVIEW_MAX_BYTES))
    )
    return _descriptor(
        _TYPE_ELEMENT,
        name,
        start,
        end,
        content_start=content_start,
        content_end=content_end,
        has_children=has_kids,
        truncated=truncated or shown_truncated,
        unresolved=truncated,
        description=shown,
        attrs=attrs,
    )


def _iter_children(
    data,
    pos: int,
    stop_at: int,
    stop_name: str | None,
    html: bool,
    deadline: float | None,
    eager_end: bool = True,
):
    """惰性枚举 [pos, stop_at) 内的直接子项，遇到 stop_name 的闭合标签即止。"""
    n = min(stop_at, len(data))
    i = pos
    while i < n:
        k = data.find(b"<", i)
        if k == -1 or k >= n:
            if lazy_common.decode(data, i, n).strip():
                yield _text_descriptor(data, i, n)
            return
        if k > i and data[i:k].strip():
            yield _text_descriptor(data, i, k)
        kind, name, tag_end, attrs, self_closing = _parse_tag(data, k)
        if kind == "end":
            if stop_name is not None and name.lower() == stop_name.lower():
                return
            i = tag_end
            continue
        if kind in (_TYPE_COMMENT, _TYPE_DOCTYPE, _TYPE_PI, _TYPE_CDATA):
            shown, truncated = lazy_common.preview(lazy_common.decode(data, k, tag_end))
            yield _descriptor(
                kind, name or kind, k, tag_end,
                vstart=k, vend=tag_end, truncated=truncated, description=shown,
            )
            i = tag_end
            continue

        # 起始标签：扫描整个元素以确定区间，超出探测预算则放弃长度
        if self_closing or (html and name.lower() in _HTML_VOID):
            yield _element_descriptor(
                data, name, k, tag_end, tag_end, attrs, tag_end, tag_end
            )
            i = tag_end
            continue

        if not eager_end:
            # 仅定位时不必先算出区间：先产出节点，需要跳过它时才扫描。
            # 但可选闭合标签与原始文本元素的内容边界很便宜（就近找到边界或闭合标签），
            # 不先算出来会导致子项越过自身范围，这类元素仍然先算区间。
            cheap = html and (
                name.lower() in _HTML_AUTO_CLOSE
                or name.lower() in _HTML_RAW_TEXT
            )
            end = _element_end(data, k, tag_end, name, html, None) if cheap else k
            end = min(end, n) if end > k else k
            content_end = end if end > k else n
            has_kids = bool(attrs) or _has_children(data, tag_end, content_end)
            yield _element_descriptor(
                data, name, k, tag_end, end, attrs, tag_end, content_end, has_kids
            )
            if end <= k:
                end = min(_element_end(data, k, tag_end, name, html, None), n)
            i = end if end > k else n
            continue

        truncated = False
        try:
            end = _element_end(
                data, k, tag_end, name, html,
                min(time.perf_counter() + PROBE_SECONDS, deadline)
                if deadline is not None else None,
            )
        except ScanTimeout:
            # 超大子元素：放弃计算区间（长度未知），但仍保留内容起点，
            # 使该节点可以继续向下展开，子项枚举到本层末尾即止
            end = k
            truncated = True
            content_end = n
        else:
            # 不闭合的元素可能扫到父级之外，区间一律截到本层末尾
            end = min(end, n)
            content_end = end
        yield _element_descriptor(
            data, name, k, tag_end, end, attrs, tag_end, content_end, None, truncated
        )
        if truncated:
            # 位置未知，无法继续枚举后续兄弟
            return
        i = end if end > k else n


def _element_children(
    data, desc: dict, html: bool, deadline: float | None, eager_end: bool = True
):
    """元素的直接子项：属性在前，内容（文本/注释/子元素）在后。"""
    yield from _attribute_descriptors(data, desc["attrs"])
    content_start = desc["content_start"]
    content_end = desc["content_end"]
    if content_start < 0 or content_start >= content_end:
        return
    if html and desc["label"].lower() in _HTML_RAW_TEXT:
        # script/style 等原始文本元素：内部整体当一个文本节点，不再解析标签
        yield _text_descriptor(data, content_start, content_end)
        return
    yield from _iter_children(
        data, content_start, content_end, desc["label"], html, deadline, eager_end
    )


def _bom_descriptor(length: int) -> dict:
    """UTF-8 BOM 节点：标注来源偏移，不参与文本内容。"""
    return _descriptor(
        _TYPE_BOM,
        "BOM",
        0,
        length,
        vstart=0,
        vend=0,
        description="UTF-8 字节序标记（EF BB BF）",
    )


def _document_children(data, html: bool, deadline: float | None, eager_end: bool = True):
    """文档级子项：开头的 UTF-8 BOM 单独成项，其余按标签枚举。"""
    start = 0
    if data[:len(_BOM)] == _BOM:
        yield _bom_descriptor(len(_BOM))
        start = len(_BOM)
    yield from _iter_children(data, start, len(data), None, html, deadline, eager_end)


def scan_children(data, start: int, end: int):
    """按一层枚举 [start, end) 内的子项描述（供内嵌 XML 片段复用）。

    属性面板的 XMP 包解析直接复用这套标签扫描：不构建 StructureNode，只产出
    与结构树一致的描述符（类型、名称、区间、内容范围）。严格 XML 模式、无预算，
    标签不闭合时区间延伸到片段末尾，不会抛错。
    """
    yield from _iter_children(data, start, end, None, False, None)


# ---------------------------------------------------------------------------
# 定位与结果构建
# ---------------------------------------------------------------------------


def _locate(data, indices: list[int], html: bool) -> dict:
    """按子项序号逐层定位目标节点；不构建中间结构。"""
    node: dict | None = None
    for index in indices:
        if node is not None and node["type"] != _TYPE_ELEMENT:
            raise MarkupStructureError("节点路径不存在")
        source = (
            _document_children(data, html, None, eager_end=False)
            if node is None
            else _element_children(data, node, html, None, eager_end=False)
        )
        found: dict | None = None
        for position, child in enumerate(source):
            if position == index:
                found = child
                break
        if found is None:
            raise MarkupStructureError("节点路径不存在")
        node = found
    return node


def _to_node(desc: dict, path: str) -> StructureNode:
    return lazy_common.make_node(
        node_type=desc["type"],
        label=desc["label"],
        path=path,
        offset=desc["start"],
        length=max(0, desc["end"] - desc["start"]),
        description=desc["description"],
        container=desc["type"] == _TYPE_ELEMENT,
        has_children=desc["has_children"],
        truncated=desc["truncated"],
    )


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
    *,
    mode: str = "xml",
) -> StructureResult:
    """构建（或按路径展开）XML/HTML 结构：每次只返回目标节点的一层子项。"""
    html = mode == "html"
    total_size = path.stat().st_size
    if total_size == 0:
        raise MarkupStructureError("文件为空，无法解析结构")

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    indices = lazy_common.parse_indices(pointer)

    value: str | None = None
    value_truncated = False
    has_more = False

    with bytes_view.mapped(path) as data:
        target = _locate(data, indices, html) if indices else None

        if target is not None and target["type"] != _TYPE_ELEMENT:
            if not want_value:
                raise MarkupStructureError("该节点没有子项")
            text = lazy_common.decode(data, target["vstart"], target["vend"])
            value, value_truncated = lazy_common.value_text(text)

        children: list[StructureNode] = []
        if want_value and target is not None:
            source = iter(())
        elif target is None:
            source = _document_children(data, html, total_deadline)
        else:
            source = _element_children(data, target, html, total_deadline)

        index = 0
        while index < offset:
            if next(source, None) is None:
                break
            index += 1

        while True:
            try:
                child = next(source)
            except StopIteration:
                break
            if len(children) >= limit:
                has_more = True
                break
            children.append(
                _to_node(child, lazy_common.child_pointer(pointer, index))
            )
            if child["unresolved"]:
                has_more = True
                break
            index += 1

        if target is None:
            root_label = _ROOT_NAMES.get(mode, mode.upper())
            root_description = "按需展开"
            root_offset = 0
            root_length = total_size
            root_type = mode
            root_container = True
            root_has_children = True
        else:
            root_label = target["label"]
            root_offset = target["start"]
            root_length = max(0, target["end"] - target["start"])
            root_type = target["type"]
            root_container = target["type"] == _TYPE_ELEMENT
            root_has_children = target["has_children"]
            root_description = target["description"]
            if root_container:
                root_description, _ = lazy_common.preview(
                    lazy_common.decode(
                        data,
                        target["start"],
                        min(target["end"], target["start"] + lazy_common.PREVIEW_MAX_BYTES),
                    )
                )

    root = StructureNode(
        kind=NodeKind.TREE,
        name=root_type,
        label=root_label,
        offset=root_offset,
        length=root_length,
        description=root_description,
        children=children,
        extra={
            "tree_path": pointer,
            "tree_type": root_type,
            "tree_container": root_container,
            "tree_has_children": root_has_children,
            "tree_truncated": False,
        },
    )

    return StructureResult(
        format=mode,
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(HTML_REFERENCES if html else XML_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=offset + len(children),
        value=value,
        value_truncated=value_truncated,
    )
