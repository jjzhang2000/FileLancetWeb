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


class HexData(BaseModel):
    offset: int
    total_size: int
    bytes: list[int]
    ascii: str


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


class EncodingResult(BaseModel):
    encoding: str
    confidence: float


class ExifEntry(BaseModel):
    tag_id: int
    tag_name: str
    value: str
    ifd: str


class ExifData(BaseModel):
    entries: list[ExifEntry]


class JpegSegment(BaseModel):
    marker: str
    marker_name: str
    offset: int
    length: int
    description: str = ""
    children: list["JpegSegment"] = []


class JpegStructure(BaseModel):
    file_size: int
    segments: list[JpegSegment]


class SiteStats(BaseModel):
    analyzed_files: int
