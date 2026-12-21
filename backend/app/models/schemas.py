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
    value: str = ""
    children: list["ExifDetailNode"] = []


class ExifDetail(BaseModel):
    """属性展开详情：XMP 树、ICC 头部 + tag 表、MakerNote 的 IFD。"""
    kind: str
    note: str = ""
    nodes: list[ExifDetailNode] = []


class ExifEntry(BaseModel):
    tag_id: int
    tag_name: str
    value: str
    ifd: str
    detail: ExifDetail | None = None


class ExifData(BaseModel):
    entries: list[ExifEntry]


# ExifDetailNode 自引用：在模块加载末尾显式重建，保证前向引用可解析
ExifDetailNode.model_rebuild()


class SiteStats(BaseModel):
    analyzed_files: int
