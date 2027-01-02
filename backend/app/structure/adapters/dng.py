"""DNG（Digital Negative）结构适配器：TIFF/EP 容器 + DNG 私有标签。

DNG 是 Adobe 公开的 TIFF/EP 子集，容器与 TIFF 6.0 完全一致，额外的语义都在标签里：

- IFD0 的 0xC612（DNGVersion）标明这是一份 DNG，0xC614 给出唯一机型；
- 预览图通常是一个 NewSubfileType=1 的 IFD（内嵌 JPEG，标签 0x0201 / 0x0202）；
- RAW 传感器数据放在 SubIFD（0x014A）里，光度解释为 CFA 或 LinearRaw，
  压缩方式决定它是无损 JPEG、未压缩还是 Deflate。

结构树、SubIFD 展开与内嵌 JPEG 预览全部复用 :mod:`raw_tiff`；本模块只负责
校验 DNG 版本标签，并给出 DNG 自己的文件头字段。
"""

from __future__ import annotations

from pathlib import Path

from app import i18n
from app.structure.adapters import raw_tiff
from app.structure.adapters.lazy_common import DEFAULT_PAGE_SIZE, LazyStructureError
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "DNG（TIFF/EP）容器": "DNG (TIFF/EP) container",
    "DNG 版本": "DNG version",
    "唯一机型": "Unique camera model",
    "不是有效的 DNG 文件（字节序标记或魔数无效）": (
        "Not a valid DNG file (invalid byte-order mark or magic number)"
    ),
    "TIFF 结构有效，但 IFD0 缺少 DNG 版本标签（0xC612）": (
        "Valid TIFF structure, but IFD0 has no DNG version tag (0xC612)"
    ),
    "文件为空，无法解析 DNG 结构": "File is empty; DNG structure cannot be parsed",
})

DNG_REFERENCES = (
    StructureReference(
        label="DNG 1.4 规范（Adobe，Wayback 存档）",
        label_en="DNG 1.4 specification (Adobe, Wayback copy)",
        # Adobe 的下载链接对非浏览器请求返回 403，这里给出实测可访问的存档副本
        url="https://web.archive.org/web/20220130173101/https://www.adobe.com/content/dam/acom/en/products/photoshop/pdfs/dng_spec_1.4.0.0.pdf",
    ),
    StructureReference(
        label="DNG 标签表（ExifTool）",
        label_en="DNG tag list (ExifTool)",
        url="https://exiftool.org/TagNames/DNG.html",
    ),
    StructureReference(
        label="TIFF 6.0", label_en="TIFF 6.0",
        url="https://download.osgeo.org/libtiff/doc/TIFF6.pdf",
    ),
)

# DNGVersion（4 个 BYTE，形如 1.4.0.0）与 UniqueCameraModel
_TAG_DNG_VERSION = 0xC612
_TAG_UNIQUE_MODEL = 0xC614


class DngStructureError(LazyStructureError):
    """DNG 结构无法解析（不是 TIFF 容器、缺少 DNG 版本标签或路径不存在）。"""


def _validate(ctx: dict):
    """DNG 的判定依据是 IFD0 的 DNGVersion；没有它就不是 DNG，只回退 Hex。"""
    count = ctx.get("ifd0_count") or 0
    if count <= 0:
        # IFD0 本身已损坏：交给展开阶段的截断节点说明，不在这里重复报错
        return None
    layout = raw_tiff.tag_layout(ctx, ctx["ifd0"], count, _TAG_DNG_VERSION)
    if layout is None or layout["unknown"] or layout["value_len"] <= 0:
        return _M("TIFF 结构有效，但 IFD0 缺少 DNG 版本标签（0xC612）")
    return None


KIND = raw_tiff.RawKind(
    id="dng",
    family=_M("DNG（TIFF/EP）容器"),
    header_label="DNG Header",
    error_cls=DngStructureError,
    references=DNG_REFERENCES,
    empty_message=_M("文件为空，无法解析 DNG 结构"),
    invalid_message=_M("不是有效的 DNG 文件（字节序标记或魔数无效）"),
    header_tags=(
        (_TAG_DNG_VERSION, _M("DNG 版本")),
        (_TAG_UNIQUE_MODEL, _M("唯一机型")),
    ),
    validate=_validate,
)


def preview_jpeg(path: Path) -> tuple[bytes, str]:
    """取最大的内嵌 JPEG 预览（DNG 的预览 IFD 或 JPEG 压缩条带）。"""
    return raw_tiff.preview_jpeg(path, KIND)


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）DNG 结构：每次只返回目标节点的一层子项。"""
    return raw_tiff.build_tree(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        kind=KIND,
    )
