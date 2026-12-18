"""File storage and basic operations."""

import codecs
import json
import mimetypes
import re
import uuid
from pathlib import Path
from xml.etree import ElementTree

import filetype
import httpx

from app.config import MAX_UPLOAD_BYTES, TEMP_DIR, UPLOAD_CHUNK_SIZE

# 内存中的文件注册表：id -> {path, filename, size, mime_type, mime_type_detected, mime_mismatch}
_file_registry: dict[str, dict] = {}


class FileTooLargeError(Exception):
    """上传文件超过大小上限。"""

    def __init__(self, limit: int):
        self.limit = limit
        super().__init__(f"文件大小超过上限 {limit} 字节")


def _generate_id() -> str:
    return uuid.uuid4().hex[:12]


def save_upload(upload_file) -> dict:
    """流式保存上传文件到临时目录，返回文件信息。"""
    file_id = _generate_id()
    ext = Path(upload_file.filename).suffix
    file_path = TEMP_DIR / f"{file_id}{ext}"
    size = 0

    try:
        with file_path.open("wb") as dest:
            while chunk := upload_file.file.read(UPLOAD_CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise FileTooLargeError(MAX_UPLOAD_BYTES)
                dest.write(chunk)
    except Exception:
        # 超限或读取失败时删除已写入的部分，避免残留
        file_path.unlink(missing_ok=True)
        raise

    info = {
        "id": file_id,
        "filename": upload_file.filename,
        "size": size,
        **_detect_type_info(file_path, upload_file.filename),
    }
    _file_registry[file_id] = {**info, "path": file_path}
    return info


def download_from_url(url: str) -> dict:
    """从 URL 下载文件并保存到临时目录。"""
    file_id = _generate_id()

    # 先用 HEAD 请求尝试获取文件名
    filename = ""
    try:
        head_resp = httpx.head(url, follow_redirects=True, timeout=10)
        content_disposition = head_resp.headers.get("content-disposition", "")
        if "filename=" in content_disposition:
            filename = content_disposition.split("filename=")[-1].strip("\"'")
    except Exception:
        pass

    # GET 下载文件
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as resp:
        resp.raise_for_status()
        if not filename:
            # 从 URL 路径提取文件名
            filename = Path(url.split("?")[0]).name or "downloaded"

        ext = Path(filename).suffix
        file_path = TEMP_DIR / f"{file_id}{ext}"

        content = resp.read()
        file_path.write_bytes(content)

    info = {
        "id": file_id,
        "filename": filename,
        "size": len(content),
        **_detect_type_info(file_path, filename),
    }
    _file_registry[file_id] = {**info, "path": file_path}
    return info


def get_file_path(file_id: str) -> Path:
    """根据 ID 获取文件路径。"""
    if file_id not in _file_registry:
        raise FileNotFoundError(f"文件 {file_id} 不存在")
    return _file_registry[file_id]["path"]


def get_file_info(file_id: str) -> dict:
    """获取文件基本信息。"""
    if file_id not in _file_registry:
        raise FileNotFoundError(f"文件 {file_id} 不存在")
    entry = _file_registry[file_id]
    return {
        "id": entry["id"],
        "filename": entry["filename"],
        "size": entry["size"],
        "mime_type": entry["mime_type"],
        "mime_type_detected": entry["mime_type_detected"],
        "mime_mismatch": entry["mime_mismatch"],
    }


# 内容检测时读取的最大字节数（只读开头一小段，不整文件入内存）
SNIFF_BYTES = 8192

# 纯文本扩展名的固定推导类型。
# mimetypes 会受平台与版本影响：.yaml/.toml/.jsonl 等未知扩展名退化为
# application/octet-stream（原先直接短路，不参与类型比较），Windows 还会按注册表
# 把 .csv 推成 application/vnd.ms-excel、.ts 推成 video/vnd.dlna.mpeg-tts。
TEXT_EXTENSION_MIMES = {
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "ts": "text/typescript",
    "yaml": "application/yaml",
    "yml": "application/yaml",
    "toml": "application/toml",
    "jsonl": "application/x-ndjson",
    "ndjson": "application/x-ndjson",
    "jsonc": "application/json",
    "geojson": "application/geo+json",
}

# 文本型 application 子类型：语义上属于文本，与 text/* 兼容
_TEXT_APPLICATION_SUBTYPES = frozenset({
    "json",
    "xml",
    "x-ndjson",
    "geo+json",
    "javascript",
    "x-javascript",
    "ecmascript",
    "typescript",
    "yaml",
    "x-yaml",
    "toml",
    "sql",
    "graphql",
    "x-httpd-php",
    "rtf",
})

# 二进制型 application 子类型：与文本内容互斥
_BINARY_APPLICATION_SUBTYPES = frozenset({
    "pdf",
    "zip",
    "gzip",
    "x-tar",
    "x-7z-compressed",
    "x-rar-compressed",
    "x-bzip2",
    "x-xz",
    "x-brotli",
    "vnd.rar",
    "octet-stream",
})

# 天生二进制的 MIME 主类型
_BINARY_MAJOR_TYPES = frozenset({"image", "audio", "video", "font", "model"})


def _guess_mime(filename: str) -> str:
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix in TEXT_EXTENSION_MIMES:
        return TEXT_EXTENSION_MIMES[suffix]
    mime, _ = mimetypes.guess_type(filename)
    return mime or "application/octet-stream"


def _detect_type_info(file_path: Path, filename: str) -> dict:
    """按扩展名和文件头分别推断类型，并标记两者是否不符。"""
    mime_type = _guess_mime(filename)
    mime_detected = _detect_mime(file_path)
    return {
        "mime_type": mime_type,
        "mime_type_detected": mime_detected,
        "mime_mismatch": _is_mime_mismatch(mime_type, mime_detected),
    }


def _detect_mime(file_path: Path) -> str | None:
    """读取文件头做内容级类型识别，只读开头一小段，不整文件入内存。"""
    kind = filetype.guess(str(file_path))
    if kind is not None:
        return kind.mime

    # filetype 不识别纯文本，用启发式兜底，便于发现「文本改成图片扩展名」这类伪装
    size = file_path.stat().st_size
    with file_path.open("rb") as f:
        head = f.read(SNIFF_BYTES)
    if not head or b"\x00" in head:
        return None
    complete = size <= len(head)
    text = _decode_head(head, final=complete)
    if text is None:
        return None
    return _sniff_text_mime(text, complete=complete)


def _decode_head(head: bytes, final: bool) -> str | None:
    """按 UTF-8 增量解码文件头；截断在多字节字符中间时忽略残尾。"""
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        return decoder.decode(head, final)
    except UnicodeDecodeError:
        return None


def _sniff_text_mime(text: str, complete: bool) -> str:
    """对纯文本再做结构化嗅探：能判定为 JSON / XML 时给出对应类型，否则 text/plain。"""
    stripped = text.lstrip()
    if not stripped:
        return "text/plain"
    if stripped[0] in "{[":
        if complete:
            try:
                json.loads(stripped)
                return "application/json"
            except ValueError:
                pass
        elif _looks_like_json_prefix(stripped):
            # 大文件只读到开头，按结构特征判断，避免整文件解析占内存
            return "application/json"
    if stripped[0] == "<":
        if complete:
            try:
                ElementTree.fromstring(stripped)
                return "application/xml"
            except ElementTree.ParseError:
                pass
        elif _looks_like_xml_prefix(stripped):
            return "application/xml"
    return "text/plain"


def _looks_like_json_prefix(text: str) -> bool:
    """被截断的 JSON 开头：以 { 或 [ 起始，且已出现键值分隔或字符串分隔。"""
    return '":' in text or '","' in text


def _looks_like_xml_prefix(text: str) -> bool:
    """被截断的 XML 开头：声明或元素起始。"""
    return text.startswith("<?xml") or re.match(r"<[A-Za-z_]", text) is not None


def _mime_family(mime: str) -> str:
    """把 MIME 归入 text / binary / other，用于跨「文本 vs 二进制」比较。"""
    major, _, subtype = mime.partition("/")
    if major == "text":
        return "text"
    # image/svg+xml、application/geo+json 等带结构化后缀的类型本质仍是文本
    if subtype.endswith("+json") or subtype.endswith("+xml"):
        return "text"
    if major == "application":
        if subtype in _TEXT_APPLICATION_SUBTYPES:
            return "text"
        if subtype in _BINARY_APPLICATION_SUBTYPES:
            return "binary"
        # 其余 application/*（vnd.*、x-*、wasm 等）按二进制处理
        return "binary"
    if major in _BINARY_MAJOR_TYPES:
        return "binary"
    return "other"


def _is_mime_mismatch(mime_type: str, mime_detected: str | None) -> bool:
    """扩展名类型与内容类型是否语义上不一致。

    只在「文本 / 二进制」两族之间比较：application/json、+json、+xml 等文本型
    application 子类型与 text/plain 视为兼容，合法 JSON 等纯文本不再误报。
    """
    if not mime_detected or mime_type == "application/octet-stream":
        return False
    ext_family = _mime_family(mime_type)
    detected_family = _mime_family(mime_detected)
    if "other" in (ext_family, detected_family):
        return False
    if ext_family != detected_family:
        return True
    # 同属图片但具体格式不同（如 PNG 改名成 .jpg）也算不符
    return (
        ext_family == "binary"
        and mime_type.startswith("image/")
        and mime_detected.startswith("image/")
        and mime_type != mime_detected
    )


def get_file_size(file_id: str) -> int:
    return get_file_path(file_id).stat().st_size
