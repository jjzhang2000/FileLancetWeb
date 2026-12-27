"""Text analysis: encoding detection, statistics, and search.

文本是「列表结构」：以行（项）为寻址单位，行号从 1 开始、列偏移从 1 开始。
统计、搜索与前端行渲染都基于这一套行寻址，避免各处重复实现行切分。
"""

import re
from pathlib import Path
from typing import Iterator

import chardet

from app import i18n

# 本模块自有文案（中文模板 → 英文模板）
_M = i18n.Catalog({
    "无法按 {} 解码该文件，请切换其他编码后重试（{}）": (
        "Cannot decode this file as {}; try another encoding ({})"
    ),
    "无效的正则表达式: {}": "Invalid regular expression: {}",
})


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


# 单行展示上限：超长行（如压缩后的 JSON）截断展示，避免单个 DOM 节点吃满排版时间
MAX_LINE_CHARS = 4096

# 分页读取默认行数
TEXT_PAGE_LINES = 200

# 搜索命中上限：超过后截断，避免大文件常见词产生超大响应体
SEARCH_MATCH_LIMIT = 5000


def _decode_error(encoding: str, exc: UnicodeError) -> ValueError:
    """把底层解码异常转换为可直接返回给前端的明确错误。"""
    return i18n.MessageError(
        _M("无法按 {} 解码该文件，请切换其他编码后重试（{}）", encoding, exc),
        "TEXT_DECODE_ERROR",
    )


def read_text(file_path: Path, encoding: str = "utf-8") -> dict:
    """以指定编码读取文件文本内容（仅用于小文件，如 Markdown 预览）。"""
    try:
        with open(file_path, encoding=encoding, errors="replace") as f:
            content = f.read()
    except UnicodeError as e:
        raise _decode_error(encoding, e) from e
    return {"content": content, "encoding": encoding}


def read_page(
    file_path: Path,
    encoding: str = "utf-8",
    start_line: int = 1,
    max_lines: int = TEXT_PAGE_LINES,
    max_line_chars: int = MAX_LINE_CHARS,
) -> dict:
    """按行分页读取，只解码到当前页结束，避免整篇文本一次性入内存与传输。

    行号沿用文件真实行号（从 1 开始），因此前端可以直接按行寻址翻页与定位搜索命中。
    """
    start_line = max(1, start_line)
    max_lines = max(1, max_lines)

    lines: list[dict] = []
    truncated_lines = 0
    has_more = False

    try:
        with open(file_path, encoding=encoding, errors="replace", newline="") as f:
            for line_no, raw in enumerate(f, start=1):
                if line_no < start_line:
                    continue

                text = raw.rstrip("\r\n")
                truncated = len(text) > max_line_chars
                if truncated:
                    text = text[:max_line_chars]
                    truncated_lines += 1

                lines.append({"line": line_no, "text": text, "truncated": truncated})

                if len(lines) >= max_lines:
                    # 只探测下一行是否存在，用于判断是否还有后续页
                    has_more = next(f, "") != ""
                    break
    except UnicodeError as e:
        raise _decode_error(encoding, e) from e

    return {
        "encoding": encoding,
        "start_line": lines[0]["line"] if lines else start_line,
        "lines": lines,
        "has_more": has_more,
        "truncated_lines": truncated_lines,
    }


def iterate_lines(file_path: Path, encoding: str = "utf-8") -> Iterator[tuple[int, str]]:
    """按行迭代，产出 (行号, 行文本)，行文本保留行尾换行符。"""
    try:
        with open(file_path, encoding=encoding, errors="replace") as f:
            for line_no, line in enumerate(f, start=1):
                yield line_no, line
    except UnicodeError as e:
        raise _decode_error(encoding, e) from e


def get_stats(file_path: Path, encoding: str = "utf-8") -> dict:
    """统计行数、字符数、字数（不含空格）。"""
    lines = 0
    chars = 0
    words = 0

    for _, line in iterate_lines(file_path, encoding):
        lines += 1
        chars += len(line)
        # split() 本身不产生空串，无需再过滤，避免大文件上多建一份列表
        words += len(line.split())

    return {"lines": lines, "chars": chars, "words": words}


def search(
    file_path: Path,
    query: str,
    regex: bool = False,
    encoding: str = "utf-8",
    limit: int = SEARCH_MATCH_LIMIT,
) -> dict:
    """搜索文本，返回匹配项的行号、列号和匹配文本。

    命中数超过 limit 时截断，避免大文件上的常见词把响应体撑到几十 MB。
    """
    matches = []

    # 空关键词直接返回，避免 line.find("") 原地循环
    if not query:
        return {"matches": matches, "truncated": False}

    if regex:
        try:
            pattern = re.compile(query)
        except re.error as e:
            raise i18n.MessageError(_M("无效的正则表达式: {}", e), "SEARCH_REGEX_ERROR")

    truncated = False
    for line_no, line in iterate_lines(file_path, encoding):
        if regex:
            for m in pattern.finditer(line):
                # 跳过零长度匹配（如 ^、a*），否则前端无法正确定位高亮
                if m.group():
                    matches.append(
                        {"line": line_no, "col": m.start() + 1, "text": m.group()}
                    )
                    if len(matches) >= limit:
                        truncated = True
                        break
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
                if len(matches) >= limit:
                    truncated = True
                    break
        if truncated:
            break

    return {"matches": matches, "truncated": truncated}

