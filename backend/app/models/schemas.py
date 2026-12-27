"""Pydantic schemas for request/response models."""

from __future__ import annotations

from pydantic import BaseModel


class FileInfo(BaseModel):
    id: str
    filename: str
    size: int
    mime_type: str = ""
    mime_type_detected: str | None = None
    mime_mismatch: bool = False
    md5: str = ""
    sha256: str = ""


class FileUploadResponse(BaseModel):
    id: str
    filename: str
    size: int


class URLRequest(BaseModel):
    url: str


class TextContent(BaseModel):
    content: str
    encoding: str


class TextLine(BaseModel):
    line: int
    text: str
    truncated: bool = False


class TextPage(BaseModel):
    encoding: str
    start_line: int
    lines: list[TextLine]
    has_more: bool
    truncated_lines: int = 0


class HexData(BaseModel):
    offset: int
    total_size: int
    bytes: list[int]
    ascii: str
    # 统一格式的 hexdump 文本（与结构树字节节点预览共用同一实现）
    dump: str


class NodePreviewCapability(BaseModel):
    """数据节点的预览能力：图片 / 文本 / HTML。"""
    kind: str
    mime: str = ""
    note: str = ""
    note_en: str = ""


class NodeStructureCapability(BaseModel):
    """压缩条目解压后可用于结构分析的格式。"""
    format: str
    label: str
    label_en: str = ""
    page_size: int = 100


class NodeInfo(BaseModel):
    """数据节点信息：字节区间与节点框可用的标签页能力。"""
    path: str = ""
    name: str = ""
    offset: int = 0
    length: int = 0
    page_size: int = 256
    preview: NodePreviewCapability | None = None
    structure: NodeStructureCapability | None = None
    note: str = ""
    note_en: str = ""


class NodeHexData(BaseModel):
    """节点内的 Hex 分页：offset 相对节点起点，地址列取文件绝对偏移。"""
    offset: int
    absolute_offset: int
    total_size: int
    page_size: int
    bytes: list[int]
    ascii: str
    dump: str


class NodeTextPreview(BaseModel):
    """数据节点的文本/HTML 预览。"""
    kind: str
    mime: str = ""
    text: str = ""
    truncated: bool = False
    note: str = ""
    note_en: str = ""


class EpubChapterRef(BaseModel):
    """书籍目录里的一章：阅读顺序里的序号、标题与原始 href。"""
    index: int
    title: str = ""
    href: str = ""


class EpubOutline(BaseModel):
    """EPUB 书籍目录：按 OPF spine 串起的章节表与体积提示。"""
    title: str = ""
    chapters: list[EpubChapterRef] = []
    chapter_count: int = 0
    declared_bytes: int = 0
    note: str = ""
    note_en: str = ""


class EpubChapter(BaseModel):
    """EPUB 章节内容：已净化的 HTML（图片走 data-epub-path）与可读提示。"""
    index: int = 0
    title: str = ""
    html: str = ""
    chapter_count: int = 0
    truncated: bool = False
    note: str = ""
    note_en: str = ""


class PdfOutline(BaseModel):
    """PDF 书籍目录：书名、页数与可读提示。"""
    title: str = ""
    page_count: int = 0
    encrypted: bool = False
    note: str = ""
    note_en: str = ""


class TextStats(BaseModel):
    lines: int
    chars: int
    words: int


class SearchMatch(BaseModel):
    line: int
    col: int
    text: str


class SearchRequest(BaseModel):
    query: str
    regex: bool = False


class SearchResult(BaseModel):
    matches: list[SearchMatch]
    truncated: bool = False


class ExifDetailNode(BaseModel):
    """大段字节属性展开后的一层节点：标签 + 值，可继续带子节点。"""
    label: str
    label_en: str = ""
    value: str = ""
    value_en: str = ""
    children: list["ExifDetailNode"] = []


class ExifDetail(BaseModel):
    """属性展开详情：XMP 树、ICC 头部 + tag 表、MakerNote 的 IFD。"""
    kind: str
    note: str = ""
    note_en: str = ""
    nodes: list[ExifDetailNode] = []


class ExifEntry(BaseModel):
    tag_id: int
    tag_name: str
    value: str
    value_en: str = ""
    ifd: str
    detail: ExifDetail | None = None


class ExifData(BaseModel):
    entries: list[ExifEntry]


# ExifDetailNode 自引用：在模块加载末尾显式重建，保证前向引用可解析
ExifDetailNode.model_rebuild()


class SiteStats(BaseModel):
    analyzed_files: int
