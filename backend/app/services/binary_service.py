"""Binary file processing: file-level hashing。

Hex 分页读取与 hexdump 格式化属于「字节序列」底座，见 bytes_view。
"""

import hashlib
from pathlib import Path

from app.config import HASH_BUFFER_SIZE


def compute_hashes(file_path: Path) -> dict:
    """计算文件的 MD5 和 SHA256 哈希值。"""
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()

    with open(file_path, "rb") as f:
        while chunk := f.read(HASH_BUFFER_SIZE):
            md5.update(chunk)
            sha256.update(chunk)

    return {"md5": md5.hexdigest(), "sha256": sha256.hexdigest()}
