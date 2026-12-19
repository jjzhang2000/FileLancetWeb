"""CSS 惰性结构适配器：按节点路径逐层展开，不整文件解析。

契约与 ``json_tree`` 一致：mmap 只读映射 + 字节级扫描，每次只返回目标节点的
一层子项；展开规则块时才继续解析它内部的声明与嵌套规则。

层级关系：样式表 → 规则块（选择器）/ @media 等嵌套规则 → 声明（属性/值）。
块内同时存在声明与嵌套规则时，按出现顺序混合列出；``url(...)`` 里的括号、
字符串与注释都会被跳过，不会把其中的 ``;`` / ``{`` 当成结构分隔。

文件开头的 UTF-8 BOM（EF BB BF）是编码标记而非样式表内容，单独作为一个
``bom`` 节点返回（偏移 0、长度 3），不计入首个选择器。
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

CSS_REFERENCES = (
    StructureReference(
        label="CSS Syntax Level 3",
        url="https://www.w3.org/TR/css-syntax-3/",
    ),
    StructureReference(
        label="CSS Nesting",
        url="https://www.w3.org/TR/css-nesting-1/",
    ),
    StructureReference(
        label="MDN @media",
        url="https://developer.mozilla.org/docs/Web/CSS/@media",
    ),
)

_TYPE_RULE = "rule"
_TYPE_AT_RULE = "at-rule"
_TYPE_DECLARATION = "declaration"
_TYPE_BOM = "bom"

# UTF-8 BOM：文件开头的 EF BB BF，属于编码标记而不是样式表内容
_BOM = b"\xef\xbb\xbf"

_OPEN_BRACE = 0x7B
_CLOSE_BRACE = 0x7D
_SEMICOLON = 0x3B
_COLON = 0x3A
_AT = 0x40


class CssStructureError(LazyStructureError):
    """CSS 结构无法解析。"""


# ---------------------------------------------------------------------------
# 字节级扫描
# ---------------------------------------------------------------------------


def _skip_trivia(data, i: int, stop: int) -> int:
    """跳过空白与注释。"""
    n = min(stop, len(data))
    while i < n:
        c = data[i]
        if c in lazy_common.WS:
            i += 1
            continue
        if c == 0x2F and data[i + 1:i + 2] == b"*":
            closing = data.find(b"*/", i + 2)
            if closing == -1 or closing + 2 > n:
                return n
            i = closing + 2
            continue
        break
    return i


def _scan(data, i: int, stop: int) -> tuple[int, int]:
    """扫描到本层的分隔符（``;`` / ``{`` / ``}``），返回 (位置, 字符)。"""
    n = min(stop, len(data))
    depth = 0
    while i < n:
        c = data[i]
        if c == 0x2F and data[i + 1:i + 2] == b"*":
            closing = data.find(b"*/", i + 2)
            i = n if closing == -1 or closing + 2 > n else closing + 2
            continue
        if c == 0x22 or c == 0x27:
            quote = c
            i += 1
            while i < n:
                if data[i] == 0x5C:
                    i += 2
                    continue
                if data[i] == quote:
                    i += 1
                    break
                i += 1
            continue
        if c == 0x28:
            depth += 1
        elif c == 0x29:
            if depth:
                depth -= 1
        elif depth == 0 and c in (_SEMICOLON, _OPEN_BRACE, _CLOSE_BRACE):
            return i, c
        i += 1
    return n, 0


def _block_end(data, i: int, stop: int, deadline: float | None) -> int:
    """i 指向 '{'，返回匹配 '}' 之后的位置；未闭合时返回块结尾。"""
    n = min(stop, len(data))
    depth = 0
    steps = 0
    while i < n:
        c = data[i]
        if c == 0x2F and data[i + 1:i + 2] == b"*":
            closing = data.find(b"*/", i + 2)
            i = n if closing == -1 or closing + 2 > n else closing + 2
            continue
        if c == 0x22 or c == 0x27:
            quote = c
            i += 1
            while i < n:
                if data[i] == 0x5C:
                    i += 2
                    continue
                if data[i] == quote:
                    i += 1
                    break
                i += 1
            continue
        steps += 1
        if deadline is not None and (steps & 0x3FF) == 0:
            if time.perf_counter() > deadline:
                raise ScanTimeout
        if c == _OPEN_BRACE:
            depth += 1
        elif c == _CLOSE_BRACE:
            depth -= 1
            if depth <= 0:
                return i + 1
        i += 1
    return n


def _split_colon(data, start: int, end: int) -> int:
    """找到声明中分隔属性与值的冒号，找不到返回 -1。"""
    n = min(end, len(data))
    i = start
    depth = 0
    while i < n:
        c = data[i]
        if c == 0x2F and data[i + 1:i + 2] == b"*":
            closing = data.find(b"*/", i + 2)
            i = n if closing == -1 or closing + 2 > n else closing + 2
            continue
        if c == 0x22 or c == 0x27:
            quote = c
            i += 1
            while i < n:
                if data[i] == 0x5C:
                    i += 2
                    continue
                if data[i] == quote:
                    i += 1
                    break
                i += 1
            continue
        if c == 0x28:
            depth += 1
        elif c == 0x29:
            if depth:
                depth -= 1
        elif depth == 0 and c == _COLON:
            return i
        i += 1
    return -1


def _trim(text: str) -> tuple[str, int, int]:
    """去掉首尾空白，返回 (文本, 前导字符数, 尾随截断位置)。"""
    stripped = text.strip()
    if not stripped:
        return "", 0, 0
    lead = len(text) - len(text.lstrip())
    return stripped, lead, lead + len(stripped)


# ---------------------------------------------------------------------------
# 子项枚举（一层）
# ---------------------------------------------------------------------------


def _prelude(data, start: int, end: int) -> tuple[str, int, int]:
    """取 [start, end) 的文本并去掉首尾空白，返回 (文本, 起点, 终点) 字节位置。"""
    raw = lazy_common.decode(data, start, end)
    text, lead, tail = _trim(raw)
    if not text:
        return "", start, start
    lead_bytes = len(raw[:lead].encode("utf-8"))
    tail_bytes = len(raw[:tail].encode("utf-8"))
    return text, start + lead_bytes, start + tail_bytes


def _label(data, start: int, end: int) -> str:
    """节点标题：去首尾空白并把内部换行/连续空白压成单个空格，便于单行展示。"""
    text, _, _ = _prelude(data, start, end)
    return " ".join(text.split())


def _declaration_descriptor(data, start: int, end: int) -> dict:
    """声明或语句型 at-rule（``@import ...;``）。"""
    colon = _split_colon(data, start, end)
    if colon == -1:
        label = _label(data, start, end)
        shown, truncated = lazy_common.preview(label)
        is_at = label.startswith("@")
        return {
            "type": _TYPE_AT_RULE if is_at else _TYPE_DECLARATION,
            "label": shown,
            "start": start,
            "end": end,
            "vstart": None,
            "vend": None,
            "content_start": -1,
            "content_end": -1,
            "has_children": False,
            "truncated": truncated,
            "unresolved": False,
            "description": "",
        }

    prop = _label(data, start, colon)
    value_text, vstart, vend = _prelude(data, colon + 1, end)
    shown, truncated = lazy_common.preview(value_text)
    return {
        "type": _TYPE_DECLARATION,
        "label": prop,
        "start": start,
        "end": end,
        "vstart": vstart,
        "vend": vend,
        "content_start": -1,
        "content_end": -1,
        "has_children": False,
        "truncated": truncated,
        "unresolved": False,
        "description": shown,
    }


def _rule_descriptor(
    data, start: int, brace: int, block_end: int, truncated: bool
) -> dict:
    """规则块：选择器或 @media 等 at-rule 前导。"""
    prelude = _label(data, start, brace)
    shown, prelude_truncated = lazy_common.preview(prelude)
    content_start = brace + 1
    # 有闭合花括号时内容区止于 '}' 之前，未闭合则到文件末尾
    closed = block_end > content_start and data[block_end - 1] == _CLOSE_BRACE
    content_end = block_end - 1 if closed else block_end
    has_children = _skip_trivia(data, content_start, content_end) < content_end
    return {
        "type": _TYPE_AT_RULE if prelude.startswith("@") else _TYPE_RULE,
        "label": shown,
        "start": start,
        "end": block_end,
        "vstart": None,
        "vend": None,
        "content_start": content_start,
        "content_end": content_end,
        "has_children": has_children,
        "truncated": prelude_truncated or truncated,
        "unresolved": truncated,
        "description": "",
    }


def _iter_children(data, start: int, end: int, deadline: float | None):
    """惰性枚举 [start, end) 内的一层子项（规则块或声明）。"""
    i = start
    while True:
        i = _skip_trivia(data, i, end)
        if i >= end:
            return
        if data[i] == _CLOSE_BRACE:
            return
        boundary, char = _scan(data, i, end)
        if boundary >= end:
            if lazy_common.decode(data, i, end).strip():
                yield _declaration_descriptor(data, i, end)
            return
        if char == _SEMICOLON:
            yield _declaration_descriptor(data, i, boundary)
            i = boundary + 1
            continue
        if char == _OPEN_BRACE:
            try:
                block_end = _block_end(
                    data,
                    boundary,
                    end,
                    min(time.perf_counter() + PROBE_SECONDS, deadline)
                    if deadline is not None
                    else None,
                )
                truncated = False
            except ScanTimeout:
                block_end = boundary
                truncated = True
            yield _rule_descriptor(data, i, boundary, block_end, truncated)
            if truncated:
                return
            i = block_end
            continue
        # 遇到 '}'：本层结束，先产出前面的尾段
        if lazy_common.decode(data, i, boundary).strip():
            yield _declaration_descriptor(data, i, boundary)
        return


def _bom_descriptor(length: int) -> dict:
    """UTF-8 BOM 节点：标注来源偏移，不参与样式表内容。"""
    return {
        "type": _TYPE_BOM,
        "label": "BOM",
        "start": 0,
        "end": length,
        "vstart": 0,
        "vend": 0,
        "content_start": -1,
        "content_end": -1,
        "has_children": False,
        "truncated": False,
        "unresolved": False,
        "description": "UTF-8 字节序标记（EF BB BF）",
    }


def _document_children(data, deadline: float | None):
    """样式表顶层子项：开头的 UTF-8 BOM 单独成项，其余按规则/声明枚举。"""
    start = 0
    if data[:len(_BOM)] == _BOM:
        yield _bom_descriptor(len(_BOM))
        start = len(_BOM)
    yield from _iter_children(data, start, len(data), deadline)


def _locate(data, indices: list[int]) -> dict:
    """按子项序号逐层定位目标节点。"""
    node: dict | None = None
    for index in indices:
        if node is not None and not node["has_children"]:
            raise CssStructureError("节点路径不存在")
        if node is None:
            source = _document_children(data, None)
        else:
            source = _iter_children(
                data, node["content_start"], node["content_end"], None
            )
        found: dict | None = None
        for position, child in enumerate(source):
            if position == index:
                found = child
                break
        if found is None:
            raise CssStructureError("节点路径不存在")
        node = found
    return node


# ---------------------------------------------------------------------------
# 结果构建
# ---------------------------------------------------------------------------


def _to_node(desc: dict, path: str) -> StructureNode:
    return lazy_common.make_node(
        node_type=desc["type"],
        label=desc["label"],
        path=path,
        offset=desc["start"],
        length=max(0, desc["end"] - desc["start"]),
        description=desc["description"],
        container=desc["type"] in (_TYPE_RULE, _TYPE_AT_RULE),
        has_children=desc["has_children"],
        truncated=desc["truncated"],
    )


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）CSS 结构：每次只返回目标节点的一层子项。"""
    total_size = path.stat().st_size
    if total_size == 0:
        raise CssStructureError("文件为空，无法解析结构")

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    indices = lazy_common.parse_indices(pointer)

    value: str | None = None
    value_truncated = False
    has_more = False
    children: list[StructureNode] = []

    with bytes_view.mapped(path) as data:
        target = _locate(data, indices) if indices else None

        if target is not None and want_value:
            if target["vstart"] is None or target["vend"] is None:
                raise CssStructureError("该节点没有可展开的值")
            text = lazy_common.decode(data, target["vstart"], target["vend"])
            value, value_truncated = lazy_common.value_text(text)
        elif target is not None and not target["has_children"]:
            raise CssStructureError("该节点没有子项")

        if want_value and target is not None:
            source = iter(())
        elif target is None:
            source = _document_children(data, total_deadline)
        else:
            source = _iter_children(
                data, target["content_start"], target["content_end"], total_deadline
            )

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
            root_label = "CSS"
            root_description = "按需展开"
            root_offset = 0
            root_length = total_size
            root_type = "stylesheet"
            root_container = True
            root_has_children = True
        else:
            root_label = target["label"]
            root_offset = target["start"]
            root_length = max(0, target["end"] - target["start"])
            root_type = target["type"]
            root_container = target["type"] in (_TYPE_RULE, _TYPE_AT_RULE)
            root_has_children = target["has_children"]
            root_description = target["description"]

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
        format="css",
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(CSS_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=offset + len(children),
        value=value,
        value_truncated=value_truncated,
    )
