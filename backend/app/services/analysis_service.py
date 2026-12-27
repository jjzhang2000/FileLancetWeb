"""文件分析入口：按格式注册表判定结构种类与可用能力。"""

from pathlib import Path

from app import i18n
from app.services import bytes_view, text_service
from app.structure import registry
from app.structure.adapters import ai
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    LazyStructureError,
)
from app.structure.model import Analysis, NodeKind, StructureResult

# 内容签名只读文件头：16 字节可覆盖 CR2 / CRW 的头部签名（12 / 14 字节）
_SNIFF_BYTES = 16


def _content_matches(spec: registry.FormatSpec, path: Path) -> bool:
    """结构格式的内容签名校验：扩展名与内容不符时不给结构能力。

    例如 PNG 内容命名为 .jpg（内容检测未识别为图片时），不把结构标签页亮出来，
    直接回退到 Hex 兜底。
    """
    if not spec.signatures:
        return True
    head = bytes_view.read_range(path, 0, _SNIFF_BYTES)
    return any(head.startswith(signature) for signature in spec.signatures)


def analyze(
    path: Path, filename: str, mime_type: str, mime_detected: str | None
) -> Analysis:
    """判定文件的结构种类与展示能力；文本类同时给出检测编码。"""
    spec = registry.match_path(path, filename, mime_type, mime_detected)
    structure_available = spec.paged_builder is not None and _content_matches(spec, path)

    encoding = None
    if spec.kind is NodeKind.LIST:
        encoding = text_service.detect_encoding(path)["encoding"]

    preview = None
    if spec.image_preview:
        preview = "image"
    elif spec.markdown_preview:
        preview = "markdown"
    elif spec.epub_book_preview and structure_available:
        # EPUB 的整体预览：按阅读顺序逐章渲染，与结构能力共用同一份签名校验
        preview = "epub"
    elif spec.pdf_book_preview and structure_available:
        # PDF 的整体预览：按页渲染，与结构能力共用同一份签名校验。
        # AI 只在 PDF 兼容版本（%PDF 文件头）下复用 PDF 的按页渲染；PostScript 版
        # 没有可用的渲染组件，不给出预览标签页。
        if spec.id != "ai" or ai.is_pdf_compatible(path):
            preview = "pdf"

    return Analysis(
        structure_kind=spec.kind,
        format=spec.id,
        format_label=spec.label,
        format_label_en=spec.label_en,
        preview=preview,
        encoding=encoding,
        structure_available=structure_available,
    )


def build_structure(
    spec: registry.FormatSpec,
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """按格式适配器构建结构树：只返回目标节点的一层子项。

    路径、分页与取值参数由惰性适配器统一处理；不支持结构的格式直接报错。
    """
    if spec.paged_builder is None:
        raise LazyStructureError(
            i18n.Msg((
                (
                    f"{spec.label}不支持结构解析",
                    f"Structure parsing is not supported for {spec.label_en or spec.label}",
                ),
            ))
        )

    return spec.paged_builder(
        path,
        pointer,
        max(0, offset),
        min(max(1, limit), MAX_PAGE_SIZE),
        want_value,
    )
