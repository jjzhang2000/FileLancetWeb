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

# 内容检测的二进制兜底类型：能解码为文本时返回具体文本 MIME，否则返回该值。
# 与「无法识别」（空文件返回 None）区分，便于判断扩展名与内容是否相符。
BINARY_MIME = "application/octet-stream"

# UTF-16 无 BOM 时的 NUL 分布判据：ASCII 为主的 UTF-16 文本约一半字节为 0
_UTF16_NUL_RATIO = 0.2
_UTF16_PARITY_RATIO = 0.8

# 控制字符占比上限：超过即视为二进制；GBK 等非 UTF-8 文本仍低于该值
_TEXT_CONTROL_RATIO = 0.02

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
    size = file_path.stat().st_size
    return {
        "mime_type": mime_type,
        "mime_type_detected": mime_detected,
        "mime_mismatch": _is_mime_mismatch(mime_type, mime_detected, size),
    }


def _detect_mime(file_path: Path) -> str | None:
    """读取文件头做内容级类型识别，只读开头一小段，不整文件入内存。

    返回具体文本 MIME（text/plain、application/json、application/xml）表示文本；
    返回 ``BINARY_MIME`` 表示明确判定为二进制；空文件返回 None。
    """
    kind = filetype.guess(str(file_path))
    if kind is not None:
        return kind.mime

    size = file_path.stat().st_size
    if size == 0:
        return None
    with file_path.open("rb") as f:
        head = f.read(SNIFF_BYTES)
    if not head:
        return None

    complete = size <= len(head)
    text = _decode_text_head(head, final=complete)
    if text is not None:
        return _sniff_text_mime(text, complete=complete)
    # 既不是合法 UTF-8 也没有 UTF-16 特征：按控制字符占比区分「其他编码的文本」（如 GBK）与二进制
    if _looks_like_text_bytes(head):
        return "text/plain"
    return BINARY_MIME


def _decode_text_head(head: bytes, final: bool) -> str | None:
    """解码文件头：优先按 BOM，其次按 NUL 分布识别无 BOM 的 UTF-16，最后按 UTF-8。

    截断在多字节字符中间时忽略残尾，避免读取窗口边界造成误判二进制。
    """
    for bom, encoding in (
        (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if head.startswith(bom):
            return _decode_bytes(head[len(bom):], encoding, final)

    guessed = _guess_utf16_without_bom(head)
    if guessed is not None:
        text = _decode_bytes(head, guessed, final)
        if text is not None:
            return text

    return _decode_bytes(head, "utf-8", final)


def _decode_bytes(raw: bytes, encoding: str, final: bool) -> str | None:
    """按指定编码增量解码；解码失败返回 None。"""
    decoder = codecs.getincrementaldecoder(encoding)()
    try:
        return decoder.decode(raw, final)
    except UnicodeDecodeError:
        return None


def _guess_utf16_without_bom(head: bytes) -> str | None:
    """按 NUL 分布猜测无 BOM 的 UTF-16 字节序。

    UTF-16LE 的零字节多出现在奇数位，UTF-16BE 多出现在偶数位；
    二进制数据的 NUL 占比通常远低于阈值，不会命中。
    """
    pairs = len(head) // 2
    if pairs < 2:
        return None
    even_nuls = sum(1 for i in range(0, pairs * 2, 2) if head[i] == 0)
    odd_nuls = sum(1 for i in range(1, pairs * 2, 2) if head[i] == 0)
    nul_ratio = (even_nuls + odd_nuls) / (pairs * 2)
    if nul_ratio < _UTF16_NUL_RATIO:
        return None
    if odd_nuls >= pairs * _UTF16_PARITY_RATIO and even_nuls <= pairs * (
        1 - _UTF16_PARITY_RATIO
    ):
        return "utf-16-le"
    if even_nuls >= pairs * _UTF16_PARITY_RATIO and odd_nuls <= pairs * (
        1 - _UTF16_PARITY_RATIO
    ):
        return "utf-16-be"
    return None


def _looks_like_text_bytes(head: bytes) -> bool:
    """无 BOM、非 UTF-8 时，用控制字符占比判断字节流是否仍像文本。"""
    if b"\x00" in head:
        return False
    control = sum(
        1
        for b in head
        if (b < 0x20 and b not in (0x09, 0x0A, 0x0C, 0x0D)) or b == 0x7F
    )
    return control / len(head) < _TEXT_CONTROL_RATIO


def _sniff_text_mime(text: str, complete: bool) -> str:
    """对纯文本再做结构化嗅探：能判定为 JSON / XML 时给出对应类型，否则 text/plain。"""
    stripped = text.lstrip("\ufeff").lstrip()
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


def mime_family(mime: str) -> str:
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


def _image_type_key(mime: str) -> str:
    """图片 MIME 归一化：大小写与 x-canon- 厂商前缀不影响「是否同类」判断。

    同一格式在不同来源会给出不同写法（扩展名推导 image/CR2、内容检测
    image/x-canon-cr2），统一成小写 image/cr2 后再比较，避免误报类型不符。
    """
    return mime.lower().replace("image/x-canon-", "image/")


def _is_mime_mismatch(
    mime_type: str, mime_detected: str | None, size: int = 0
) -> bool:
    """扩展名类型与内容类型是否语义上不一致。

    只在「文本 / 二进制」两族之间比较：application/json、+json、+xml 等文本型
    application 子类型与 text/plain 视为兼容，合法 JSON 等纯文本不再误报。

    内容检测明确为二进制（或非空文件无法归类）时，文本类扩展名判为不符；
    空文件没有内容可供比较，不告警。
    """
    if size == 0 or mime_type == BINARY_MIME:
        return False
    detected = mime_detected or BINARY_MIME
    ext_family = mime_family(mime_type)
    detected_family = mime_family(detected)
    if "other" in (ext_family, detected_family):
        return False
    if ext_family != detected_family:
        return True
    # 同属图片但具体格式不同（如 PNG 改名成 .jpg）也算不符
    return (
        ext_family == "binary"
        and mime_type.startswith("image/")
        and detected.startswith("image/")
        and _image_type_key(mime_type) != _image_type_key(detected)
    )

