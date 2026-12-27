"""JSON 结构适配器：按 JSON Pointer 惰性展开，不整文件解析。

大 JSON 不能在请求里整篇 ``json.loads``，也不能一次把整棵树传给前端。这里在
mmap 上做字节级扫描：每次只定位目标节点并解析它的一层直接子项，子项只带名称/
索引、类型、值预览与字节区间；展开时再按路径取下一层，长字符串按需单独取值。

子项按「先产出、后跳过」的顺序处理：返回一页时不需要跳过页内最后一项，因此
即使容器尾部是几十 MB 的大值，首屏也只需付出一次有上限的探测成本。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from app import i18n
from app.services import bytes_view
from app.structure.adapters.lazy_common import (
    BOM,
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    PREVIEW_CHARS,
    PREVIEW_MAX_BYTES,
    PROBE_SECONDS,
    TOTAL_PROBE_SECONDS,
    VALUE_MAX_BYTES,
    VALUE_MAX_CHARS,
    LazyStructureError,
)
from app.structure.model import (
    NodeKind,
    StructureNode,
    StructureReference,
    StructureResult,
)

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "JSON 字符串未闭合": "Unterminated JSON string",
    "JSON 意外结束": "Unexpected end of JSON",
    "JSON 缺少键值分隔符": "JSON lacks the colon between key and value",
    "JSON 存在无效值": "JSON contains an invalid value",
    "JSON 结构不匹配": "JSON structure does not match",
    "节点不是对象或数组": "Node is not an object or array",
    "非法的节点路径": "Invalid node path",
    "节点路径不存在": "Node path does not exist",
    "文件为空，无法解析 JSON 结构": (
        "File is empty; JSON structure cannot be parsed"
    ),
    "文件内容为空，无法解析 JSON 结构": (
        "File content is empty; JSON structure cannot be parsed"
    ),
    "数值区间过大，无法一次性返回完整值": (
        "Value range is too large to return in one response"
    ),
    "对象或数组没有内联值": "Objects and arrays have no inline value",
})

JSON_REFERENCES = (
    StructureReference(
        label="RFC 8259",
        url="https://www.rfc-editor.org/rfc/rfc8259",
    ),
    StructureReference(
        label="RFC 6901 JSON Pointer",
        url="https://www.rfc-editor.org/rfc/rfc6901",
    ),
)

_WS = b" \t\r\n"


# JSON 转义字符
_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}

_CONTAINER_TYPES = ("object", "array")


class JsonStructureError(LazyStructureError):
    """JSON 结构无法解析（非法 JSON 或路径不存在）。"""


class _SkipTimeout(Exception):
    """探测预算耗尽：超大子项不做完整跳过。"""


# ---------------------------------------------------------------------------
# 字节级扫描
# ---------------------------------------------------------------------------


def _skip_ws(data, i: int) -> int:
    size = len(data)
    while i < size and data[i] in _WS:
        i += 1
    return i


def _scan_string(data, i: int) -> int:
    """i 指向起始引号，返回闭合引号之后的索引（跳过转义引号）。"""
    j = i + 1
    while True:
        q = data.find(b'"', j)
        if q == -1:
            raise JsonStructureError(_M("JSON 字符串未闭合"))
        # 统计引号前连续反斜杠数量：奇数说明该引号被转义
        backslashes = 0
        k = q - 1
        while k > i and data[k] == 0x5C:
            backslashes += 1
            k -= 1
        if backslashes % 2 == 0:
            return q + 1
        j = q + 1


def _skip_value(data, i: int, deadline: float | None = None) -> int:
    """跳过从 i 开始的一个完整 JSON 值，返回其后的索引（不构造任何对象）。"""
    size = len(data)
    stack: list[int] = []
    need_value = True
    steps = 0

    while True:
        i = _skip_ws(data, i)
        if deadline is not None:
            steps += 1
            if steps & 0x7FF == 0 and time.perf_counter() > deadline:
                raise _SkipTimeout
        if need_value:
            if i >= size:
                raise JsonStructureError(_M("JSON 意外结束"))
            c = data[i]
            if c == 0x7B or c == 0x5B:  # { [
                close = 0x7D if c == 0x7B else 0x5D
                i = _skip_ws(data, i + 1)
                if i < size and data[i] == close:
                    i += 1  # 空容器
                    need_value = False
                    continue
                stack.append(close)
                if close == 0x7D:  # 对象：先读键与冒号，再解析值
                    i = _skip_ws(data, _scan_string(data, i))
                    if i >= size or data[i] != 0x3A:
                        raise JsonStructureError(_M("JSON 缺少键值分隔符"))
                    i += 1
                need_value = True
                continue
            if c == 0x22:  # 字符串
                i = _scan_string(data, i)
            else:  # 数字 / true / false / null：扫描到分隔符
                start = i
                while i < size and data[i] not in b",]} \t\r\n":
                    i += 1
                if i == start:
                    raise JsonStructureError(_M("JSON 存在无效值"))
            need_value = False
            continue

        i = _skip_ws(data, i)
        if not stack:
            return i
        if i >= size:
            raise JsonStructureError(_M("JSON 意外结束"))
        c = data[i]
        if c == 0x2C:  # 逗号：对象还需要读下一个键
            i = _skip_ws(data, i + 1)
            if stack[-1] == 0x7D:
                i = _skip_ws(data, _scan_string(data, i))
                if i >= size or data[i] != 0x3A:
                    raise JsonStructureError(_M("JSON 缺少键值分隔符"))
                i += 1
            need_value = True
            continue
        if c == stack[-1]:
            i += 1
            stack.pop()
            continue
        raise JsonStructureError(_M("JSON 结构不匹配"))


class _ChildCursor:
    """容器子项游标：先产出子项起点，前进时才跳过该项字节。"""

    def __init__(self, data, start: int):
        self.data = data
        self.open = data[start]
        if self.open not in (0x7B, 0x5B):
            raise JsonStructureError(_M("节点不是对象或数组"))
        self.close = 0x7D if self.open == 0x7B else 0x5D
        self.index = 0
        self.pos = _skip_ws(data, start + 1)
        self.done = self.pos >= len(data) or data[self.pos] == self.close

    def peek(self) -> tuple[str, int] | None:
        """返回下一个子项的 (名称或索引, 值起点)；已到容器末尾时返回 None。"""
        if self.done:
            return None
        data = self.data
        if self.open == 0x7B:
            key_start = self.pos
            pos = _scan_string(data, key_start)
            key = _decode_string(bytes(data[key_start:pos]))
            pos = _skip_ws(data, pos)
            if pos >= len(data) or data[pos] != 0x3A:
                raise JsonStructureError(_M("JSON 缺少键值分隔符"))
            self.pos = _skip_ws(data, pos + 1)
        else:
            key = str(self.index)
        return key, self.pos

    def advance(self, deadline: float | None = None) -> int:
        """跳过当前子项并推进到下一个兄弟，返回当前子项终点。"""
        end = _skip_value(self.data, self.pos, deadline)
        self.index += 1
        pos = _skip_ws(self.data, end)
        if pos < len(self.data) and self.data[pos] == 0x2C:
            self.pos = _skip_ws(self.data, pos + 1)
        else:
            self.done = True
        return end


def _decode_string(raw: bytes) -> str:
    """解码带引号的 JSON 字符串原始字节。"""
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return raw[1:-1].decode("utf-8", "replace")


def _unescape_common(text: str) -> str:
    """还原常见转义；截断在多字节转义中间时直接结束，避免产生半个字符。"""
    if "\\" not in text:
        return text
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c != "\\" or i + 1 >= n:
            out.append(c)
            i += 1
            continue
        e = text[i + 1]
        if e == "u":
            hex_part = text[i + 2:i + 6]
            if len(hex_part) != 4 or any(
                ch not in "0123456789abcdefABCDEF" for ch in hex_part
            ):
                break
            code = int(hex_part, 16)
            i += 6
            if 0xD800 <= code <= 0xDBFF:
                # 代理对：合并成完整字符，落单的代理统一替换，避免响应编码失败
                low_part = text[i + 2:i + 6] if text[i:i + 2] == "\\u" else ""
                if len(low_part) == 4 and all(
                    ch in "0123456789abcdefABCDEF" for ch in low_part
                ):
                    low = int(low_part, 16)
                    if 0xDC00 <= low <= 0xDFFF:
                        code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                        i += 6
                    else:
                        code = 0xFFFD
                else:
                    code = 0xFFFD
            elif 0xDC00 <= code <= 0xDFFF:
                code = 0xFFFD
            out.append(chr(code))
            continue
        out.append(_ESCAPES.get(e, e))
        i += 2
    return "".join(out)


# ---------------------------------------------------------------------------
# 指针与节点构建
# ---------------------------------------------------------------------------


def parse_pointer(pointer: str) -> list[str]:
    """把 JSON Pointer 解析成路径段列表（RFC 6901）。"""
    if not pointer:
        return []
    if not pointer.startswith("/"):
        raise JsonStructureError(_M("非法的节点路径"))
    return [
        token.replace("~1", "/").replace("~0", "~")
        for token in pointer[1:].split("/")
    ]


def child_pointer(parent: str, key: str) -> str:
    """拼接子项的 JSON Pointer。"""
    escaped = key.replace("~", "~0").replace("/", "~1")
    return f"{parent}/{escaped}"


def _value_type(data, i: int) -> str:
    c = data[i]
    if c == 0x7B:
        return "object"
    if c == 0x5B:
        return "array"
    if c == 0x22:
        return "string"
    if c == 0x74 or c == 0x66:
        return "boolean"
    if c == 0x6E:
        return "null"
    return "number"


def _container_has_children(data, start: int) -> bool:
    close = 0x7D if data[start] == 0x7B else 0x5D
    i = _skip_ws(data, start + 1)
    return i < len(data) and data[i] != close


def _string_preview(data, start: int, end: int) -> tuple[str, bool]:
    """长字符串只解码前缀，返回 (预览文本, 是否截断)。"""
    inner_len = max(0, end - start - 2)
    stop = min(end - 1, start + 1 + PREVIEW_MAX_BYTES)
    sample = bytes(data[start + 1:stop])
    text = _unescape_common(sample.decode("utf-8", "replace"))
    truncated = len(text) > PREVIEW_CHARS or inner_len > len(sample)
    if len(text) > PREVIEW_CHARS:
        text = text[:PREVIEW_CHARS]
    return text, truncated


def _describe(
    data, start: int, end: int, value_type: str, has_children: bool
) -> tuple[str, bool]:
    """节点值的展示文本（值列）。"""
    if value_type == "object":
        return ("{ … }" if has_children else "{}"), False
    if value_type == "array":
        return ("[ … ]" if has_children else "[]"), False
    if value_type == "string":
        text, truncated = _string_preview(data, start, end)
        return f'"{text}"', truncated
    return bytes(data[start:end]).decode("utf-8", "replace"), False


def _make_node(
    data, key: str, path: str, start: int, end: int | None
) -> StructureNode:
    """由字节区间构建子项节点：只带类型、值预览与定位信息。

    end 为 None 表示超大子项未做完整跳过（长度未知，按 0 返回）。
    """
    value_type = _value_type(data, start)
    is_container = value_type in _CONTAINER_TYPES
    has_children = _container_has_children(data, start) if is_container else False
    desc_end = end if end is not None else start + PREVIEW_MAX_BYTES + 2
    description, truncated = _describe(data, start, desc_end, value_type, has_children)
    if end is None:
        truncated = True
    return StructureNode(
        kind=NodeKind.TREE,
        name=value_type,
        label=key,
        offset=start,
        length=max(0, (end if end is not None else start) - start),
        description=description,
        extra={
            "json_path": path,
            "json_type": value_type,
            "json_container": is_container,
            "json_has_children": has_children,
            "json_truncated": truncated,
        },
    )


def _full_string_value(data, start: int, end: int) -> tuple[str, bool]:
    """展开时取完整字符串值；超过上限部分截断并标记。"""
    inner_len = max(0, end - start - 2)
    truncated = inner_len > VALUE_MAX_BYTES
    stop = end - 1 if not truncated else start + 1 + VALUE_MAX_BYTES
    text = _unescape_common(bytes(data[start + 1:stop]).decode("utf-8", "replace"))
    if len(text) > VALUE_MAX_CHARS:
        text = text[:VALUE_MAX_CHARS]
        truncated = True
    return text, truncated


def _root_offset(data, size: int) -> int:
    """跳过 BOM 与前导空白，返回 JSON 根值起点。"""
    start = 0
    if size >= len(BOM) and bytes(data[:len(BOM)]) == BOM:
        start = len(BOM)
    return _skip_ws(data, start)


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）JSON 结构：每次只返回目标节点的一层子项。"""
    total_size = path.stat().st_size
    if total_size == 0:
        raise JsonStructureError(_M("文件为空，无法解析 JSON 结构"))

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS

    with bytes_view.mapped(path) as data:
        value_start = _root_offset(data, total_size)
        if value_start >= total_size:
            raise JsonStructureError(_M("文件内容为空，无法解析 JSON 结构"))

        name = "JSON"
        is_root = True
        # 按路径逐层定位：只跳过不匹配的兄弟，不构建中间结构
        for token in parse_pointer(pointer):
            is_root = False
            cursor = _ChildCursor(data, value_start)
            matched: int | None = None
            while True:
                item = cursor.peek()
                if item is None:
                    break
                key, child_start = item
                if key == token:
                    matched = child_start
                    break
                cursor.advance()
            if matched is None:
                raise JsonStructureError(_M("节点路径不存在"))
            value_start = matched
            name = token

        value_type = _value_type(data, value_start)
        is_container = value_type in _CONTAINER_TYPES
        has_children = (
            _container_has_children(data, value_start) if is_container else False
        )

        # 目标节点长度：根节点直接取文件末尾；标量子节点做有预算的跳过；
        # 容器子节点的长度不在界面展示，跳过反而可能扫过整棵大树，因此不计算
        value_end: int | None = None
        if is_root:
            value_end = total_size
        elif not is_container:
            try:
                value_end = _skip_value(
                    data,
                    value_start,
                    min(time.perf_counter() + PROBE_SECONDS, total_deadline),
                )
            except _SkipTimeout:
                value_end = None

        desc_end = value_end if value_end is not None else value_start + PREVIEW_MAX_BYTES + 2
        description, truncated = _describe(
            data, value_start, desc_end, value_type, has_children
        )

        children: list[StructureNode] = []
        has_more = False
        if is_container:
            cursor = _ChildCursor(data, value_start)
            index = 0
            # 翻页：先跳过前面的子项（用户显式翻页，不做预算截断）
            while index < offset:
                if cursor.peek() is None:
                    break
                cursor.advance()
                index += 1

            while True:
                item = cursor.peek()
                if item is None:
                    break
                if len(children) >= limit:
                    # 一页已满：不再探测后续，交给「加载更多」
                    has_more = True
                    break
                key, child_start = item
                try:
                    child_end = cursor.advance(
                        min(time.perf_counter() + PROBE_SECONDS, total_deadline)
                    )
                except _SkipTimeout:
                    # 超大子项：先返回节点本身（长度未知），后续按需继续
                    children.append(
                        _make_node(
                            data, key, child_pointer(pointer, key), child_start, None
                        )
                    )
                    has_more = True
                    break
                children.append(
                    _make_node(
                        data, key, child_pointer(pointer, key), child_start, child_end
                    )
                )
                index += 1

        value: str | None = None
        value_truncated = False
        if want_value:
            if value_type == "string":
                if value_end is None:
                    raise JsonStructureError(_M("数值区间过大，无法一次性返回完整值"))
                value, value_truncated = _full_string_value(data, value_start, value_end)
            elif not is_container:
                if value_end is None:
                    raise JsonStructureError(_M("数值区间过大，无法一次性返回完整值"))
                value = bytes(data[value_start:value_end]).decode("utf-8", "replace")
            else:
                raise JsonStructureError(_M("对象或数组没有内联值"))

        root = StructureNode(
            kind=NodeKind.TREE,
            name=name,
            offset=value_start,
            length=max(0, (value_end if value_end is not None else value_start) - value_start),
            description=description,
            children=children,
            extra={
                "json_path": pointer,
                "json_type": value_type,
                "json_container": is_container,
                "json_has_children": has_children,
                "json_truncated": truncated,
            },
        )

    return StructureResult(
        format="json",
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(JSON_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=offset + len(children),
        value=value,
        value_truncated=value_truncated,
    )
