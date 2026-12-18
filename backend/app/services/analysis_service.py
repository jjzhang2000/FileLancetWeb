"""文件分析入口：按格式注册表判定结构种类与可用能力。"""

from pathlib import Path

from app.services import text_service
from app.structure import registry
from app.structure.model import Analysis, NodeKind, StructureResult


def analyze(
    path: Path, filename: str, mime_type: str, mime_detected: str | None
) -> Analysis:
    """判定文件的结构种类与展示能力；文本类同时给出检测编码。"""
    spec = registry.match(filename, mime_type, mime_detected)

    encoding = None
    if spec.kind is NodeKind.LIST:
        encoding = text_service.detect_encoding(path)["encoding"]

    if spec.image_preview:
        preview = "image"
    elif spec.markdown_preview:
        preview = "markdown"
    else:
        preview = None

    return Analysis(
        structure_kind=spec.kind,
        format=spec.id,
        format_label=spec.label,
        preview=preview,
        encoding=encoding,
        structure_available=spec.builder is not None
        or spec.paged_builder is not None,
    )


def build_structure(
    spec: registry.FormatSpec,
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = 100,
    want_value: bool = False,
) -> StructureResult:
    """按格式适配器构建结构树，返回统一的结构结果。

    惰性格式（如 JSON）按节点路径与子项分页返回，其余格式忽略分页参数。
    """
    if spec.paged_builder is not None:
        return spec.paged_builder(path, pointer, offset, limit, want_value)

    if spec.builder is None:
        raise ValueError(f"{spec.label}不支持结构解析")

    root = spec.builder(path)
    return StructureResult(
        format=spec.id,
        kind=spec.kind,
        total_size=path.stat().st_size,
        root=root,
        references=list(spec.references),
    )
