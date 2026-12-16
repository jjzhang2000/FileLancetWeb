"""字节序列的共享底座：区间读取、Hex 分页与 hexdump 格式化。

树/列表节点里的字节区间、Hex 视图、结构解析都通过这里访问原始字节，
避免各处重复实现读取与格式化。
"""

import mmap
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import HEX_PAGE_SIZE

# hexdump 紧凑格式的默认列数
DEFAULT_COLUMNS = 8


@contextmanager
def mapped(path: Path) -> Iterator[bytes | mmap.mmap]:
    """以只读映射方式访问文件字节，避免整文件读入内存。空文件产出 b""。"""
    if path.stat().st_size == 0:
        yield b""
        return
    with path.open("rb") as f:
        mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            yield mm
        finally:
            mm.close()


def read_range(path: Path, offset: int = 0, length: int | None = None) -> bytes:
    """读取 [offset, offset+length) 区间的字节，越界部分自动截断。"""
    size = path.stat().st_size
    if offset >= size:
        return b""
    end = size if length is None else min(size, offset + length)
    with path.open("rb") as f:
        f.seek(offset)
        return f.read(end - offset)


def read_hex(path: Path, offset: int = 0, length: int = HEX_PAGE_SIZE) -> dict:
    """分页读取字节，返回原始字节列表和 ASCII 对照。"""
    data = read_range(path, offset, length)
    return {
        "offset": offset,
        "total_size": path.stat().st_size,
        "bytes": list(data),
        "ascii": "".join(chr(b) if 32 <= b <= 126 else "." for b in data),
    }


def format_hexdump(data: bytes, columns: int = DEFAULT_COLUMNS) -> str:
    """将字节格式化为「十六进制 |ASCII|」的紧凑多行文本。"""
    lines: list[str] = []
    for i in range(0, len(data), columns):
        chunk = data[i:i + columns]
        hex_part = chunk.hex(" ").upper().ljust(columns * 3 - 1)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{hex_part} |{ascii_part}|")
    return "\n".join(lines)


def format_range(
    data, offset: int, length: int, limit: int, columns: int = DEFAULT_COLUMNS
) -> str:
    """格式化 [offset, offset+length) 中不超过 limit 字节的 hexdump，超长以省略号结尾。"""
    display = max(0, min(length, limit, len(data) - offset))
    preview = format_hexdump(bytes(data[offset:offset + display]), columns)
    if length > limit:
        preview += " …"
    return preview
