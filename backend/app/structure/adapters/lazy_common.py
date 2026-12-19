"""惰性结构适配器的共享件：路径、预览与统一节点构建。

XML/HTML/CSS 与 JSON 一样，不能在请求里整文件解析，也不能一次把整棵树传给
前端。这里集中放置三者共用的分页常量、路径解析与节点构造，避免每个适配器
重复实现同一套约定：

- 路径统一用「从根开始的子项序号」表示（``/0/2/1``），与 JSON Pointer 的
  转义规则一致；
- 每次只返回目标节点的一层直接子项，带名称、类型、值预览与字节区间；
- 值预览有上限，完整值按需取；单次探测有预算，超出即不再计算长度。
"""

from __future__ import annotations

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

# 首屏探测预算：单个子项跳过超过该时长就放弃取长度，把大值交给「加载更多」
PROBE_SECONDS = 0.08
# 一次请求内所有子项探测的总预算
TOTAL_PROBE_SECONDS = 1.2

WS = b" \t\r\n"


class LazyStructureError(ValueError):
    """结构无法解析（格式错误或路径不存在）。"""


class ScanTimeout(Exception):
    """探测预算耗尽：超大子项不做完整扫描。"""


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
