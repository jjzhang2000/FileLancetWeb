"""Text analysis: encoding detection, statistics, and search."""

import re
from pathlib import Path

import chardet


def detect_encoding(file_path: Path) -> dict:
    """检测文件编码，返回编码名和置信度。"""
    if file_path.stat().st_size == 0:
        return {"encoding": "utf-8", "confidence": 1.0}

    with open(file_path, "rb") as f:
        raw = f.read(4096)

    result = chardet.detect(raw)
    encoding = result.get("encoding") or "utf-8"
    confidence = result.get("confidence") or 0.0

    # 低置信度时回退尝试 UTF-8
    if confidence < 0.7 and encoding.lower() not in ("utf-8", "ascii"):
        try:
            with open(file_path, encoding="utf-8") as f:
                f.read(4096)
            return {"encoding": "utf-8", "confidence": 0.5}
        except UnicodeDecodeError:
            pass

    return {"encoding": encoding, "confidence": confidence}


def read_text(file_path: Path, encoding: str = "utf-8") -> dict:
    """以指定编码读取文件文本内容。"""
    with open(file_path, encoding=encoding, errors="replace") as f:
        content = f.read()
    return {"content": content, "encoding": encoding}


def get_stats(file_path: Path, encoding: str = "utf-8") -> dict:
    """统计行数、字符数、字数（不含空格）。"""
    lines = 0
    chars = 0
    words = 0

    with open(file_path, encoding=encoding, errors="replace") as f:
        for line in f:
            lines += 1
            chars += len(line)
            words += len([w for w in line.split() if w])

    return {"lines": lines, "chars": chars, "words": words}


def search(
    file_path: Path, query: str, regex: bool = False, encoding: str = "utf-8"
) -> dict:
    """搜索文本，返回所有匹配项的行号、列号和匹配文本。"""
    matches = []

    # 空关键词直接返回，避免 line.find("") 原地循环
    if not query:
        return {"matches": matches}

    if regex:
        try:
            pattern = re.compile(query)
        except re.error as e:
            raise ValueError(f"无效的正则表达式: {e}")

    with open(file_path, encoding=encoding, errors="replace") as f:
        for line_no, line in enumerate(f, start=1):
            if regex:
                for m in pattern.finditer(line):
                    # 跳过零长度匹配（如 ^、a*），否则前端无法正确定位高亮
                    if m.group():
                        matches.append(
                            {"line": line_no, "col": m.start() + 1, "text": m.group()}
                        )
            else:
                idx = 0
                while True:
                    idx = line.find(query, idx)
                    if idx == -1:
                        break
                    matches.append(
                        {"line": line_no, "col": idx + 1, "text": query}
                    )
                    idx += len(query)

    return {"matches": matches}


# 支持的编码列表
SUPPORTED_ENCODINGS = [
    "utf-8",
    "utf-16",
    "gbk",
    "gb2312",
    "gb18030",
    "big5",
    "shift_jis",
    "euc_jp",
    "euc_kr",
    "latin-1",
    "windows-1252",
    "ascii",
]


def get_supported_encodings() -> list[str]:
    return SUPPORTED_ENCODINGS
