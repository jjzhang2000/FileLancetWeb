"""文件结构的三类抽象与统一节点模型。

任何文件在结构上都可归为三类之一，且可嵌套：

- tree：树状结构（epub / html / xml / jpeg 等），子节点可以是任意一类；
- list：列表结构（md / txt 等），按项（行）寻址；
- bytes：字节序列（纯文本的物理形态，或尚未支持格式的兜底）。

每个节点都携带 offset/length，指向文件中的字节区间，使结构树与 Hex 视图
可以落在同一套寻址上。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class NodeKind(str, Enum):
    """结构种类。"""

    TREE = "tree"
    LIST = "list"
    BYTES = "bytes"


class StructureNode(BaseModel):
    """统一的结构节点。"""

    kind: NodeKind = NodeKind.TREE
    # 节点名：段名（SOI）、IFD 名（IFD0）、行号等
    name: str = ""
    # 标记/短标识：JPEG 标记（FF D8）、标签号等
    label: str = ""
    # label 的英文版；为空时前端回退中文（纯标识符本身即双语，留空即可）
    label_en: str = ""
    # 在文件中的起始字节与跨度
    offset: int = 0
    length: int = 0
    # 说明文字（结构化解释）
    description: str = ""
    # description 的英文版；为空时前端回退中文
    description_en: str = ""
    children: list[StructureNode] = Field(default_factory=list)
    # 格式专属字段（如 EXIF 的 tag_id），不污染通用模型
    extra: dict[str, Any] = Field(default_factory=dict)


class StructureReference(BaseModel):
    """结构规范链接，由格式适配器提供，前端统一渲染。"""

    label: str
    # label 的英文版；为空时回退中文
    label_en: str = ""
    url: str


class StructureResult(BaseModel):
    """结构解析结果。"""

    format: str
    kind: NodeKind
    total_size: int
    # 结构根节点：自身不展示，前端渲染 root.children
    root: StructureNode
    references: list[StructureReference] = Field(default_factory=list)
    # 惰性结构（如 JSON）：当前节点路径与子项分页状态
    path: str = ""
    has_more: bool = False
    next_offset: int = 0
    # 按需展开的完整值（仅 value=1 请求时返回，超长部分截断并标记）
    value: str | None = None
    value_truncated: bool = False


class Analysis(BaseModel):
    """文件分析结果：由后端单点判定结构种类与可用能力。"""

    structure_kind: NodeKind
    format: str
    format_label: str
    # format_label 的英文版；为空时前端回退中文
    format_label_en: str = ""
    # 附加预览能力：图片预览 / Markdown 渲染 / EPUB、PDF 书籍预览
    preview: Literal["image", "markdown", "epub", "pdf"] | None = None
    # 文本类文件的检测编码，非文本为 None
    encoding: str | None = None
    # 是否可给出结构树
    structure_available: bool = False
