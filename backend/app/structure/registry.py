"""格式注册表：以结构种类为核心描述每种格式的分析与展示能力。

匹配顺序即优先级：先按扩展名，再按扩展名推断的 MIME，最后按内容检测的 MIME。
新增格式只需在 FORMATS 中登记，并（可选）提供结构构建函数。
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.structure.adapters import jpeg, json_tree
from app.structure.model import (
    NodeKind,
    StructureNode,
    StructureReference,
    StructureResult,
)


# 结构构建函数：输入文件路径，返回结构根节点
StructureBuilder = Callable[[Path], StructureNode]

# 惰性结构构建函数：按节点路径与子项分页返回，避免一次性解析整份大文件
PagedStructureBuilder = Callable[..., StructureResult]


@dataclass(frozen=True)
class FormatSpec:
    """一种格式的结构种类与分析能力描述。"""

    id: str
    label: str
    kind: NodeKind
    extensions: frozenset[str] = frozenset()
    mimes: frozenset[str] = frozenset()
    mime_prefixes: tuple[str, ...] = ()
    # 内容检测出的 MIME 也算命中（用于纠正错误扩展名）
    detected_mimes: frozenset[str] = frozenset()
    image_preview: bool = False
    markdown_preview: bool = False
    builder: StructureBuilder | None = None
    # 惰性构建：结构很大、需要按节点分页展开时使用（如 JSON）
    paged_builder: PagedStructureBuilder | None = None
    references: tuple[StructureReference, ...] = ()


# 图片扩展名（与原前端 IMAGE_EXTS 保持一致）
IMAGE_EXTS = frozenset({
    "jpg", "jpeg", "tiff", "tif", "webp", "heic", "heif", "png",
    "cr2", "nef", "arw", "dng", "orf", "rw2", "raf", "pef",
})

JPEG_REFERENCES = (
    StructureReference(label="JFIF v1.02", url="https://www.w3.org/Graphics/JPEG/jfif3.pdf"),
    StructureReference(label="ITU-T T.81", url="https://www.itu.int/rec/T-REC-T.81"),
    StructureReference(
        label="EXIF 2.3",
        url="https://www.cipa.jp/std/documents/e/DC-008-2012_E.pdf",
    ),
)


JPEG_FORMAT = FormatSpec(
    id="jpeg",
    label="JPEG 图片",
    kind=NodeKind.TREE,
    extensions=frozenset({"jpg", "jpeg"}),
    mimes=frozenset({"image/jpeg"}),
    detected_mimes=frozenset({"image/jpeg"}),
    image_preview=True,
    builder=jpeg.build_structure,
    references=JPEG_REFERENCES,
)

IMAGE_FORMAT = FormatSpec(
    id="image",
    label="图片",
    kind=NodeKind.BYTES,
    extensions=IMAGE_EXTS,
    image_preview=True,
)

MARKDOWN_FORMAT = FormatSpec(
    id="markdown",
    label="Markdown 文本",
    kind=NodeKind.LIST,
    extensions=frozenset({"md", "markdown"}),
    mimes=frozenset({"text/markdown"}),
    markdown_preview=True,
)

# JSON 仍是文本（list），源文按行分页；结构由惰性适配器按节点展开成 tree
JSON_FORMAT = FormatSpec(
    id="json",
    label="JSON 数据",
    kind=NodeKind.LIST,
    extensions=frozenset({"json", "jsonc", "geojson"}),
    mimes=frozenset({"application/json", "application/geo+json"}),
    detected_mimes=frozenset({"application/json"}),
    paged_builder=json_tree.build_result,
    references=json_tree.JSON_REFERENCES,
)

TEXT_FORMAT = FormatSpec(
    id="text",
    label="纯文本",
    kind=NodeKind.LIST,
    extensions=frozenset({"txt"}),
    mimes=frozenset({"application/json", "application/xml"}),
    mime_prefixes=("text/",),
    # 内容检测出的结构化文本同样按文本展示
    detected_mimes=frozenset(
        {"text/plain", "application/json", "application/xml"}
    ),
)

BINARY_FORMAT = FormatSpec(
    id="binary",
    label="二进制文件",
    kind=NodeKind.BYTES,
)

# 顺序即匹配优先级
FORMATS: tuple[FormatSpec, ...] = (
    JPEG_FORMAT,
    IMAGE_FORMAT,
    MARKDOWN_FORMAT,
    JSON_FORMAT,
    TEXT_FORMAT,
)


def match(filename: str, mime_type: str, mime_detected: str | None) -> FormatSpec:
    """按文件名与 MIME 判定格式，未命中任何格式时归入字节序列兜底。"""
    ext = Path(filename).suffix.lower().lstrip(".")

    for spec in FORMATS:
        if ext and ext in spec.extensions:
            return spec
        if mime_type and (
            mime_type in spec.mimes
            or any(mime_type.startswith(prefix) for prefix in spec.mime_prefixes)
        ):
            return spec
        if mime_detected and mime_detected in spec.detected_mimes:
            return spec

    return BINARY_FORMAT
