"""File storage and basic operations."""

import mimetypes
import uuid
from pathlib import Path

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


def _guess_mime(filename: str) -> str:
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
    with file_path.open("rb") as f:
        head = f.read(8192)
    if not head or b"\x00" in head:
        return None
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return "text/plain"


def _is_mime_mismatch(mime_type: str, mime_detected: str | None) -> bool:
    """扩展名类型与内容类型是否不一致。"""
    if not mime_detected or mime_type == "application/octet-stream":
        return False
    ext_major = mime_type.split("/")[0]
    detected_major = mime_detected.split("/")[0]
    if ext_major != detected_major:
        return True
    # 同属图片但具体格式不同（如 PNG 改名成 .jpg）也算不符
    return ext_major == "image" and mime_type != mime_detected


def get_file_size(file_id: str) -> int:
    return get_file_path(file_id).stat().st_size
