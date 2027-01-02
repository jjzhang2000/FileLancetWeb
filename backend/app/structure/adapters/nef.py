"""NEF（Nikon Electronic Format）结构适配器：TIFF 容器 + 尼康私有 IFD。

NEF 同样是 TIFF 6.0：IFD0 记录相机厂商「NIKON CORPORATION」、机型与内嵌 JPEG
预览（0x0201 / 0x0202），RAW 传感器数据挂在 SubIFD（0x014A）上，尼康自己的
拍摄参数、镜头数据与降噪信息再放在 MakerNote（0x927C）里。

结构树、SubIFD 展开与内嵌 JPEG 预览复用 :mod:`raw_tiff`；本模块只负责按 IFD0
的相机厂商标签确认「这确实是尼康 RAW」，厂商不符时给出可读说明。
"""

from __future__ import annotations

from pathlib import Path

from app import i18n
from app.structure.adapters import raw_tiff
from app.structure.adapters.lazy_common import DEFAULT_PAGE_SIZE, LazyStructureError
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "尼康 NEF（TIFF 容器）": "Nikon NEF (TIFF container)",
    "不是有效的 NEF 文件（字节序标记或魔数无效）": (
        "Not a valid NEF file (invalid byte-order mark or magic number)"
    ),
    "TIFF 结构有效，但相机厂商记录为 {}，不是 NIKON": (
        "Valid TIFF structure, but the camera make is recorded as {}, not NIKON"
    ),
    "文件为空，无法解析 NEF 结构": "File is empty; NEF structure cannot be parsed",
})

NEF_REFERENCES = (
    StructureReference(
        label="尼康标签表（ExifTool）",
        label_en="Nikon tag list (ExifTool)",
        url="https://exiftool.org/TagNames/Nikon.html",
    ),
    StructureReference(
        label="TIFF 6.0", label_en="TIFF 6.0",
        url="https://download.osgeo.org/libtiff/doc/TIFF6.pdf",
    ),
)

# Nikon 的 Make 标签：NEF 里固定写成 NIKON CORPORATION
_EXPECTED_MAKE = "NIKON"


class NefStructureError(LazyStructureError):
    """NEF 结构无法解析（不是 TIFF 容器、厂商不符或路径不存在）。"""


def _validate(ctx: dict):
    """按 IFD0 的相机厂商确认这是尼康 RAW；厂商标签缺失时不拦，交给结构树说明。"""
    count = ctx.get("ifd0_count") or 0
    if count <= 0:
        return None
    make = raw_tiff.tag_text(ctx, ctx["ifd0"], count, 0x010F)
    if make and _EXPECTED_MAKE not in make.upper():
        return _M("TIFF 结构有效，但相机厂商记录为 {}，不是 NIKON", make)
    return None


KIND = raw_tiff.RawKind(
    id="nef",
    family=_M("尼康 NEF（TIFF 容器）"),
    header_label="NEF Header",
    error_cls=NefStructureError,
    references=NEF_REFERENCES,
    empty_message=_M("文件为空，无法解析 NEF 结构"),
    invalid_message=_M("不是有效的 NEF 文件（字节序标记或魔数无效）"),
    validate=_validate,
)


def preview_jpeg(path: Path) -> tuple[bytes, str]:
    """取最大的内嵌 JPEG 预览（IFD0 的内嵌 JPEG 标签或 JPEG 压缩条带）。"""
    return raw_tiff.preview_jpeg(path, KIND)


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）NEF 结构：每次只返回目标节点的一层子项。"""
    return raw_tiff.build_tree(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        kind=KIND,
    )
