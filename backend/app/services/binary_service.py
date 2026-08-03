"""Binary file processing: Hex view, Base64 encoding, and hashing."""

import base64
import hashlib
from pathlib import Path

from app.config import HASH_BUFFER_SIZE


def read_hex(file_path: Path, offset: int = 0, length: int = 256) -> dict:
    """按偏移量读取字节，返回原始字节列表和 ASCII 对照字符串。"""
    total_size = file_path.stat().st_size

    with open(file_path, "rb") as f:
        f.seek(offset)
        data = f.read(length)

    bytes_list = list(data)
    ascii_str = "".join(chr(b) if 32 <= b <= 126 else "." for b in bytes_list)

    return {
        "offset": offset,
        "total_size": total_size,
        "bytes": bytes_list,
        "ascii": ascii_str,
    }


def get_base64(file_path: Path, offset: int = 0, length: int = 4096) -> dict:
    """读取文件并返回 Base64 编码字符串（分页支持）。"""
    total_size = file_path.stat().st_size

    with open(file_path, "rb") as f:
        f.seek(offset)
        data = f.read(length)

    return {
        "content": base64.b64encode(data).decode("ascii"),
        "offset": offset,
        "total_size": total_size,
    }


def compute_hashes(file_path: Path) -> dict:
    """计算文件的 MD5 和 SHA256 哈希值。"""
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()

    with open(file_path, "rb") as f:
        while chunk := f.read(HASH_BUFFER_SIZE):
            md5.update(chunk)
            sha256.update(chunk)

    return {"md5": md5.hexdigest(), "sha256": sha256.hexdigest()}
