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
from pathlib import Path

from app import i18n
from app.services import bytes_view
from app.structure.model import NodeKind, StructureNode, StructureResult

# 本模块自有的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "按需展开": "Expand on demand",
    "颜色 {}": "Color {}",
    "UTF-8 字节序标记（EF BB BF）": "UTF-8 byte order mark (EF BB BF)",
    "非法的节点路径": "Invalid node path",
    "节点路径不存在": "Node path does not exist",
    "该节点没有可展开的值": "This node has no expandable value",
})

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

# 节点值（完整文本/字节）按需返回时的字符与字节上限
HEX_VALUE_MAX_BYTES = 1024

# 首屏探测预算：单个子项跳过超过该时长就放弃取长度，把大值交给「加载更多」
PROBE_SECONDS = 0.08
# 一次请求内所有子项探测的总预算
TOTAL_PROBE_SECONDS = 1.2

WS = b" \t\r\n"

# 显式预览类型：只按条目名 / 资源名判断，绝不拿字节内容猜「像不像文本」。
# 量化表、扫描数据、条带、块、图层通道这类没有名字或名字无类型的节点因此
# 不再出现预览 Tab，只保留 Hex（以及确实适用的解压结构）。
IMAGE_SUFFIX_MIMES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jpe": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
}

HTML_SUFFIXES = frozenset({".html", ".htm", ".xhtml", ".svg"})

TEXT_SUFFIX_MIMES = {
    ".txt": "text/plain",
    ".css": "text/css",
    ".csv": "text/csv",
    ".js": "text/javascript",
    ".json": "application/json",
    ".md": "text/markdown",
    ".xml": "application/xml",
    ".opf": "application/oebps-package+xml",
    ".ncx": "application/x-dtbncx+xml",
    ".html": "text/html",
    ".htm": "text/html",
    ".xhtml": "application/xhtml+xml",
    ".svg": "image/svg+xml",
}


def declared_preview(name: str) -> tuple[str, str]:
    """按名字声明的类型返回 (preview, mime)；没有明确类型时返回空串。

    HTML 优先于图片（``.svg`` 归入 HTML 走安全渲染），其次图片、文本。
    EPUB 的 ``mimetype`` 条目没有扩展名，但它是规范里的文本声明，单独认。
    """
    name = (name or "").strip()
    if not name:
        return "", ""
    if name.lower() == "mimetype":
        return "text", "text/plain"
    suffix = Path(name).suffix.lower()
    if suffix in HTML_SUFFIXES:
        return "html", TEXT_SUFFIX_MIMES.get(suffix, "text/html")
    if suffix in IMAGE_SUFFIX_MIMES:
        return "image", IMAGE_SUFFIX_MIMES[suffix]
    if suffix in TEXT_SUFFIX_MIMES:
        return "text", TEXT_SUFFIX_MIMES[suffix]
    return "", ""



class LazyStructureError(i18n.MessageError):
    """结构无法解析（格式错误或路径不存在）。

    消息可以是 ``i18n.Msg``（同时带中英两份），路由据此下发双语 detail；
    传普通字符串时英文为空，前端回退中文。
    """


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
        raise LazyStructureError(_M("非法的节点路径"))
    indices: list[int] = []
    for token in pointer[1:].split("/"):
        if not token.isdigit():
            raise LazyStructureError(_M("非法的节点路径"))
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


def data_text(length: int, description: str | None = None) -> str:
    """数据节点的描述：只给真实字节数，不再附带 1K hexdump 提示。

    字节内容由前端点击节点后在节点框里按需分页读取（Hex / 预览 / 解压结构），
    结构树本身只保留偏移与大小，避免同一份数据在树里再渲染一份。
    """
    return description or f"{length:,} B"


def make_node(
    *,
    node_type: str,
    label: object,
    path: str,
    offset: int,
    length: int,
    description: object,
    container: bool = False,
    has_children: bool = False,
    truncated: bool = False,
) -> StructureNode:
    """构建统一节点：类型、值预览与定位信息。

    ``label`` / ``description`` 可以是 ``i18n.Msg``（双语），也可以是普通字符串
    （纯标识符或数据，英文留空由前端回退）。
    """
    label_zh, label_en = i18n.split(label)
    desc_zh, desc_en = i18n.split(description)
    return StructureNode(
        kind=NodeKind.TREE,
        name=node_type,
        label=label_zh,
        label_en=label_en,
        offset=offset,
        length=length,
        description=desc_zh,
        description_en=desc_en,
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
    has_children / truncated / data。二进制格式（JPEG/TIFF）用它构造节点，
    与 JSON/XML/CSS 共用同一套 extra 字段与前台上限。

    ``data`` 表示该节点是「数据类节点」：结构树只展示偏移与大小，字节内容由
    前端在节点框里按需请求（Hex / 预览 / 解压结构）；具体元信息（条目名、
    解压参数）随 extra 一起下发，前端只当作可点击标记。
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
    if desc.get("data") is not None:
        node.extra["tree_data"] = desc["data"]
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


def _to_nodes(
    descriptors: list[dict], pointer: str, offset: int
) -> list[StructureNode]:
    """描述符 → 兄弟节点，路径按「父路径 + 绝对子项序号」拼接。"""
    return [
        node_from(desc, child_pointer(pointer, offset + index))
        for index, desc in enumerate(descriptors)
    ]


def locate_tree(ctx: dict, indices: list[int], children, error_cls):
    """按子项序号逐层定位目标描述符。

    ``children`` 与适配器里的子项枚举同签名 ``(ctx, desc)``；路径下钻到没有子项
    的节点或序号越界时抛 ``error_cls``。
    """
    node: dict | None = None
    for index in indices:
        if node is not None and not node.get("has_children"):
            raise error_cls(_M("节点路径不存在"))
        found: dict | None = None
        for position, child in enumerate(children(ctx, node)):
            if position == index:
                found = child
                break
        if found is None:
            raise error_cls(_M("节点路径不存在"))
        node = found
    return node


def build_tree_result(
    *,
    path: Path,
    pointer: str,
    offset: int,
    limit: int,
    want_value: bool,
    error_cls,
    format: str,
    references,
    empty_message: str,
    ctx_factory,
    children,
    root_factory=None,
    resolve=None,
    value_supported: bool = True,
) -> StructureResult:
    """惰性结构适配器的统一入口。

    各格式只提供上下文校验（``ctx_factory``）、子项枚举（``children``）与可选的
    根节点摘要 / 取值实现；分页、路径定位、节点构造与结果装配在这里统一处理，
    所有格式的 path / offset / limit / value 契约保持一致。
    """
    total_size = path.stat().st_size
    if total_size == 0:
        raise error_cls(empty_message)

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    indices = parse_indices(pointer)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    deadline = ProbeDeadline()
    value: str | None = None
    value_truncated = False
    root_summary: dict | None = None

    with bytes_view.mapped(path) as data:
        ctx = ctx_factory(data, total_size, deadline)
        target = locate_tree(ctx, indices, children, error_cls) if indices else None
        if root_factory is not None:
            root_summary = root_factory(ctx, total_size)

        if want_value:
            if not value_supported:
                raise error_cls(_M("该节点没有可展开的值"))
            spec = (target or {}).get("value")
            if spec is None:
                raise error_cls(_M("该节点没有可展开的值"))
            value, value_truncated = (resolve or resolve_value)(data, spec)

        child_nodes: list[StructureNode] = []
        has_more = False
        next_offset = offset
        if not want_value:
            descriptors, has_more, next_offset = page_descriptors(
                paced(children(ctx, target), deadline, total_deadline),
                offset,
                limit,
            )
            child_nodes = _to_nodes(descriptors, pointer, offset)

    root_desc = target or root_summary or {
        "type": format,
        "label": format.upper(),
        "start": 0,
        "end": total_size,
        "description": _M("按需展开"),
        "container": True,
        "has_children": True,
    }
    root = node_from(root_desc, pointer)
    root.children = child_nodes

    return StructureResult(
        format=format,
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(references),
        path=pointer,
        has_more=has_more,
        next_offset=next_offset,
        value=value,
        value_truncated=value_truncated,
    )


def page_markup_nodes(
    source, offset: int, limit: int, pointer: str, to_node
) -> tuple[list[StructureNode], bool, int]:
    """CSS / XML / HTML 的一页子项：遇到未闭合块（``unresolved``）即停。

    与 ``page_descriptors`` 的差别在于不再多取一项试探：未闭合块的扫描代价不可
    预估，直接按「还有后续」交给用户继续翻页。
    """
    nodes: list[StructureNode] = []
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
        if len(nodes) >= limit:
            return nodes, True, offset + len(nodes)
        nodes.append(to_node(child, child_pointer(pointer, index)))
        if child["unresolved"]:
            return nodes, True, offset + len(nodes)
        index += 1
    return nodes, False, offset + len(nodes)


def descriptor_node(desc: dict, path: str, *, container: bool) -> StructureNode:
    """CSS / XML / HTML 描述符 → 统一节点（容器判定由调用方给出）。"""
    return make_node(
        node_type=desc["type"],
        label=desc["label"],
        path=path,
        offset=desc["start"],
        length=max(0, desc["end"] - desc["start"]),
        description=desc["description"],
        container=container,
        has_children=desc["has_children"],
        truncated=desc["truncated"],
    )


def data_descriptor(
    label: object,
    start: int,
    end: int,
    description: object | None = None,
    node_type: str = "data",
    preview: str = "",
    mime: str = "",
) -> dict:
    """数据节点描述符：只给字节区间，hexdump 由节点框按需分页读取。

    ``preview`` / ``mime`` 是调用方给出的显式预览类型（text / html / image）。
    没有显式类型的字节节点不给预览，节点框只提供 Hex。

    ``label`` 可以是双语 ``Msg``：节点自身保留双语，``extra['tree_data']['name']``
    必须是纯字符串（要进 JSON），取中文那一份。
    """
    data = {"name": i18n.split(label)[0]}
    if preview:
        data["preview"] = preview
        data["mime"] = mime or "text/plain"
    return {
        "type": node_type,
        "label": label,
        "start": start,
        "end": end,
        "description": data_text(max(0, end - start), description),
        "data": data,
    }


def _jpeg_has_frame(raw: bytes) -> bool:
    """轻量校验 JPEG 标记链：SOI 之后、SOS 之前必须出现 SOF0/1/2（可解码）。

    CR2 私有 IFD 的条带也可能以 SOI 开头并以 EOI 结尾，但那是无损 JPEG
    （SOF3）或原始传感器数据，浏览器/Pillow 解不开；据此排除，避免把 RAW
    条带当成预览图。
    """
    index = 2
    frame = False
    while index + 1 < len(raw):
        if raw[index] != 0xFF:
            return False
        marker = raw[index + 1]
        if marker == 0xFF:  # 填充字节
            index += 1
            continue
        if marker == 0xD9:  # 还没到 SOS 就遇到 EOI
            return False
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:
            index += 2
            continue
        if index + 4 > len(raw):
            return False
        length = (raw[index + 2] << 8) | raw[index + 3]
        if length < 2 or index + 2 + length > len(raw):
            return False
        if marker in (0xC0, 0xC1, 0xC2):  # baseline / extended / progressive
            frame = True
        if marker == 0xDA:  # SOS
            return frame
        index += 2 + length
    return False


def jpeg_bytes(
    data, start: int, end: int, limit: int = 32 * 1024 * 1024
) -> bytes | None:
    """取区间内的完整 JPEG：校验 SOI/EOI 与帧标记，去掉 EOI 之后的填充字节。

    RAW 容器（CR2 / CRW）的原图/缩略图记录偶有尾部填充，直接按记录长度下发
    会把填充也塞进 ``<img>``；这里以最后一个 EOI 截断。没有 SOI/EOI、不是
    可解码的 SOF0/1/2 JPEG、或区间超过 ``limit`` 时返回 None，调用方据此跳过
    该候选，避免出现断链图片。
    """
    size = len(data)
    start = max(0, start)
    end = min(end, size)
    if end - start < 4 or end - start > limit:
        return None
    raw = bytes(data[start:end])
    if not raw.startswith(b"\xff\xd8"):
        return None
    eoi = raw.rfind(b"\xff\xd9")
    if eoi < 2:
        return None
    raw = raw[:eoi + 2]
    return raw if _jpeg_has_frame(raw) else None


def field_descriptor(data, label: str, pos: int, length: int, text: str) -> dict:
    """头部字段节点：区间夹在文件内，值按需 hexdump。"""
    end = min(pos + length, len(data))
    return {
        "type": "field",
        "label": label,
        "start": pos,
        "end": end,
        "description": text,
        "value": ("hex", pos, end),
    }


def palette_descriptors(data, start: int, entries: int):
    """调色板颜色项（RGB 三项连续存放）。"""
    for index in range(entries):
        pos = start + index * 3
        yield {
            "type": "color",
            "label": _M("颜色 {}", index),
            "start": pos,
            "end": pos + 3,
            "description": f"#{data[pos]:02X}{data[pos + 1]:02X}{data[pos + 2]:02X}",
            "value": ("hex", pos, pos + 3),
        }


def join_text(*parts: object) -> str:
    """用「 · 」拼接非空片段（各片段可以是双语消息）。"""
    return i18n.join(" · ", *parts)


def leaf(
    node_type: str,
    label: str,
    description: str,
    start: int = 0,
    end: int = 0,
    truncated: bool = False,
) -> dict:
    """叶子节点描述符（无子项）。"""
    return {
        "type": node_type,
        "label": label,
        "start": start,
        "end": end,
        "description": description,
        "truncated": truncated,
    }


def section(
    node_type: str,
    label: str,
    items: list[dict],
    description: str,
    start: int = 0,
    end: int = 0,
    truncated: bool = False,
) -> dict:
    """容器节点描述符：子项非空时才可展开。"""
    return {
        "type": node_type,
        "label": label,
        "start": start,
        "end": end,
        "description": description,
        "container": bool(items),
        "has_children": bool(items),
        "truncated": truncated,
        "child": ("list", items) if items else None,
    }


# 二进制字段读取：统一在这里实现，各适配器按需引入对应字节序的版本。
def u16le(data, offset: int) -> int:
    return data[offset] | (data[offset + 1] << 8)


def u32le(data, offset: int) -> int:
    return (
        data[offset]
        | (data[offset + 1] << 8)
        | (data[offset + 2] << 16)
        | (data[offset + 3] << 24)
    )


def i16le(data, offset: int) -> int:
    value = u16le(data, offset)
    return value - 0x1_0000 if value & 0x8000 else value


def i32le(data, offset: int) -> int:
    value = u32le(data, offset)
    return value - 0x1_0000_0000 if value & 0x8000_0000 else value


def u64le(data, offset: int) -> int:
    return int.from_bytes(bytes(data[offset:offset + 8]), "little")


def u16be(data, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def u32be(data, offset: int) -> int:
    return (
        (data[offset] << 24)
        | (data[offset + 1] << 16)
        | (data[offset + 2] << 8)
        | data[offset + 3]
    )


def i16be(data, offset: int) -> int:
    value = u16be(data, offset)
    return value - 0x1_0000 if value & 0x8000 else value


def i32be(data, offset: int) -> int:
    value = u32be(data, offset)
    return value - 0x1_0000_0000 if value & 0x8000_0000 else value


def u64be(data, offset: int) -> int:
    return (u32be(data, offset) << 32) | u32be(data, offset + 4)


# UTF-8 BOM：文件开头的 EF BB BF，属于编码标记而不是内容
BOM = b"\xef\xbb\xbf"


def bom_descriptor(length: int) -> dict:
    """UTF-8 BOM 节点：偏移 0、不含内容，不参与首个结构项。"""
    return {
        "type": "bom",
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
        "description": _M("UTF-8 字节序标记（EF BB BF）"),
        "attrs": [],
    }
