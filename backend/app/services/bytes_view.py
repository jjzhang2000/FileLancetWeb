"""字节序列的共享底座：区间读取、Hex 分页与 hexdump 格式化。

树/列表节点里的字节区间、Hex 视图、结构解析都通过这里访问原始字节，
避免各处重复实现读取与格式化。
"""

import mmap
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import HEX_PAGE_SIZE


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


# 统一 hexdump 的行格式：每行 16 字节，地址列 8 位十六进制（小写），
# 前 8 字节与后 8 字节之间用「 - 」分隔，ASCII 列以「|」起、左右各留一个空格、
# 行末不加闭合的「|」。Hex 视图与结构树的字节节点共用这一份实现。
BYTES_PER_ROW = 16
ADDRESS_WIDTH = 8


def format_hexdump(data: bytes, offset: int = 0) -> str:
    """将字节格式化为统一 hexdump 文本，行格式与 Hex 视图完全一致。

    示例：``00000000  89 50 4E 47 0D 0A 1A 0A - 00 00 00 0D 49 48 44 52  | .PNG........IHDR ``
    地址取绝对偏移并按 16 字节对齐：非对齐起点（结构树的字节节点）在首行留出
    等宽空位，使同一偏移在两处的列位置完全一致；末行不足 16 字节同样补空位。
    """
    if not data:
        return ""
    lead = offset % BYTES_PER_ROW
    start_address = offset - lead
    lines: list[str] = []
    for row in range(0, len(data) + lead, BYTES_PER_ROW):
        cells: list[str] = []
        ascii_chars: list[str] = []
        for index in range(BYTES_PER_ROW):
            if index:
                cells.append(" - " if index == BYTES_PER_ROW // 2 else " ")
            position = row + index - lead
            if 0 <= position < len(data):
                byte = data[position]
                cells.append(f"{byte:02X}")
                ascii_chars.append(chr(byte) if 32 <= byte < 127 else ".")
            else:
                cells.append("  ")
                ascii_chars.append(" ")
        lines.append(
            f"{start_address + row:0{ADDRESS_WIDTH}x}  {''.join(cells)}"
            f"  | {''.join(ascii_chars)} "
        )
    return "\n".join(lines)


def format_range(data, offset: int, length: int, limit: int) -> str:
    """格式化 [offset, offset+length) 中不超过 limit 字节的 hexdump，超长以省略号结尾。"""
    display = max(0, min(length, limit, len(data) - offset))
    preview = format_hexdump(bytes(data[offset:offset + display]), offset)
    if length > limit:
        preview += " …"
    return preview


def read_hex(path: Path, offset: int = 0, length: int = HEX_PAGE_SIZE) -> dict:
    """分页读取字节，返回原始字节列表、ASCII 对照与统一格式的 hexdump 文本。"""
    data = read_range(path, offset, length)
    return {
        "offset": offset,
        "total_size": path.stat().st_size,
        "bytes": list(data),
        "ascii": "".join(chr(b) if 32 <= b <= 126 else "." for b in data),
        "dump": format_hexdump(data, offset),
    }
