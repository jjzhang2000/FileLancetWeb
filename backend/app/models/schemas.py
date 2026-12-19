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


class ExifEntry(BaseModel):
    tag_id: int
    tag_name: str
    value: str
    ifd: str


class ExifData(BaseModel):
    entries: list[ExifEntry]


class SiteStats(BaseModel):
    analyzed_files: int
