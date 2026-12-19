"""惰性结构适配器的共享件：路径、预览与统一节点构建。

XML/HTML/CSS、JSON 与 JPEG/TIFF 一样，不能在请求里整文件解析，也不能一次把
整棵树传给前端。这里集中放置各适配器共用的分页常量、路径解析、节点构造与
取值上限，避免每个适配器重复实现同一套约定：

- 路径统一用「从根开始的子项序号」表示（``/0/2/1``），与 JSON Pointer 的
  转义规则一致；
- 每次只返回目标节点的一层直接子项，带名称、类型、值预览与字节区间；
- 值预览有上限，完整值按需取；单次探测有预算，超出即不再计算长度。
"""

from __future__ import annotations

import time

from app.services import bytes_view
from app.structure.model import NodeKind, StructureNode

# 单次返回的子项数量：默认一页 100 项，上限 500 项
DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 500

# 节点值预览的字符上限
PREVIEW_CHARS = 200
# 展开查看完整值时最多返回的字符数
VALUE_MAX_CHARS = 200_000
# 预览/取值时读取的字节上限（UTF-8 单字符最多 4 字节）
PREVIEW_MAX_BYTES = PREVIEW_CHARS * 4
VALUE_MAX_BYTES = VALUE_MAX_CHARS * 4

# 字节节点的 hexdump 预览字节数：统一在 1K 处截断，超出部分既不返回也不渲染
HEX_PREVIEW_BYTES = 1024
# 预览超出上限时节点描述里的提示（真实总长度另由描述前缀给出）
HEX_PREVIEW_NOTE = "仅显示前 1K"
# 字节节点按需取值同样夹在 1K 内：结构树的字节展示口径与预览一致
HEX_VALUE_MAX_BYTES = HEX_PREVIEW_BYTES

# 首屏探测预算：单个子项跳过超过该时长就放弃取长度，把大值交给「加载更多」
PROBE_SECONDS = 0.08
# 一次请求内所有子项探测的总预算
TOTAL_PROBE_SECONDS = 1.2

WS = b" \t\r\n"


class LazyStructureError(ValueError):
    """结构无法解析（格式错误或路径不存在）。"""


class ScanTimeout(Exception):
    """探测预算耗尽：超大子项不做完整扫描。"""


class ProbeDeadline:
    """单个子项的探测预算：请求方在每次取子项前刷新，扫描侧据此放弃。"""

    def __init__(self) -> None:
        self.at: float | None = None

    def due(self) -> bool:
        return self.at is not None and time.perf_counter() > self.at


def paced(source, deadline: ProbeDeadline, total_deadline: float):
    """在每次取子项前刷新单子项预算，让扫描侧能及时放弃。"""
    while True:
        deadline.at = min(time.perf_counter() + PROBE_SECONDS, total_deadline)
        item = next(source, None)
        if item is None:
            return
        yield item


def parse_indices(pointer: str) -> list[int]:
    """把 ``/0/2/1`` 解析成子项序号列表。"""
    if not pointer:
        return []
    if not pointer.startswith("/"):
        raise LazyStructureError("非法的节点路径")
    indices: list[int] = []
    for token in pointer[1:].split("/"):
        if not token.isdigit():
            raise LazyStructureError("非法的节点路径")
        indices.append(int(token))
    return indices


def child_pointer(parent: str, index: int) -> str:
    """拼接子项的路径。"""
    return f"{parent}/{index}"


def decode(data, start: int, end: int) -> str:
    """解码字节区间；非法字节统一替换，避免响应编码失败。"""
    if end <= start:
        return ""
    return bytes(data[start:end]).decode("utf-8", "replace")


def preview(text: str) -> tuple[str, bool]:
    """截断为预览文本，返回 (文本, 是否截断)。"""
    if len(text) <= PREVIEW_CHARS:
        return text, False
    return text[:PREVIEW_CHARS], True


def value_text(text: str) -> tuple[str, bool]:
    """完整值同样设上限，避免单个超大值撑爆浏览器渲染。"""
    if len(text) <= VALUE_MAX_CHARS:
        return text, False
    return text[:VALUE_MAX_CHARS], True


def hex_descriptor(length: int, description: str | None = None) -> tuple[str, bool]:
    """字节节点的描述与截断标记。

    hexdump 统一在 1K 处截断：超出部分既不返回也不渲染，描述里保留真实总长度
    并补「仅显示前 1K」，避免误以为数据只有这么长。
    """
    text = description or f"{length} B"
    if length > HEX_PREVIEW_BYTES:
        return f"{text}（{HEX_PREVIEW_NOTE}）", True
    return text, False


def make_node(
    *,
    node_type: str,
    label: str,
    path: str,
    offset: int,
    length: int,
    description: str,
    container: bool = False,
    has_children: bool = False,
    truncated: bool = False,
) -> StructureNode:
    """构建统一节点：类型、值预览与定位信息。"""
    return StructureNode(
        kind=NodeKind.TREE,
        name=node_type,
        label=label,
        offset=offset,
        length=length,
        description=description,
        extra={
            "tree_path": path,
            "tree_type": node_type,
            "tree_container": container,
            "tree_has_children": has_children,
            "tree_truncated": truncated,
        },
    )


def skip_ws(data, i: int, stop: int | None = None) -> int:
    """跳过空白，可指定上界。"""
    limit = len(data) if stop is None else min(stop, len(data))
    while i < limit and data[i] in WS:
        i += 1
    return i


def node_from(desc: dict, path: str) -> StructureNode:
    """把适配器描述符转成统一节点。

    描述符键：type / label / start / end / description，可选 container /
    has_children / truncated / preview。二进制格式（JPEG/TIFF）用它构造节点，
    与 JSON/XML/CSS 共用同一套 extra 字段与前台上限。
    """
    node = make_node(
        node_type=desc["type"],
        label=desc["label"],
        path=path,
        offset=desc["start"],
        length=max(0, desc["end"] - desc["start"]),
        description=desc.get("description", ""),
        container=bool(desc.get("container", False)),
        has_children=bool(desc.get("has_children", False)),
        truncated=bool(desc.get("truncated", False)),
    )
    if desc.get("preview"):
        node.preview = desc["preview"]
    return node


def resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """按描述符的 value 规格取完整值，返回 (文本, 是否截断)。

    spec 为 ``("text", start, end)``（解码为文本）或 ``("hex", start, end)``
    （格式化为 hexdump）；文本按字符上限、hexdump 按字节上限截断。
    """
    kind, start, end = spec[0], spec[1], spec[2]
    end = max(start, min(end, len(data)))
    if kind == "hex":
        truncated = end - start > HEX_VALUE_MAX_BYTES
        stop = min(end, start + HEX_VALUE_MAX_BYTES)
        return (
            bytes_view.format_range(data, start, stop - start, HEX_VALUE_MAX_BYTES),
            truncated,
        )
    return value_text(decode(data, start, end))


def page_descriptors(
    source, offset: int, limit: int
) -> tuple[list[dict], bool, int]:
    """从子项迭代器取一页描述符。

    先跳过前 offset 项，再取最多 limit 项；返回 (本页, 是否还有更多, 下一 offset)。
    取满一页时再取一项判断是否还有后续（该项被丢弃，翻页时重新计算）。
    """
    items: list[dict] = []
    index = 0
    while index < offset:
        if next(source, None) is None:
            break
        index += 1
    while True:
        item = next(source, None)
        if item is None:
            break
        if len(items) >= limit:
            return items, True, offset + len(items)
        items.append(item)
        index += 1
    return items, False, offset + len(items)
