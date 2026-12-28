"""PDF 结构适配器：手写容错解析，按节点惰性展开。

PDF 是「文件头 + 间接对象 + 交叉引用表 + trailer」的容器格式，页面树（/Root →
/Pages → /Kids）与大块流数据都藏在间接对象里。本适配器与 EPUB/ZIP 共用同一套
惰性契约（``build_result(path, pointer, offset, limit, want_value)``，每层只返回
直接子项，``has_more`` / ``next_offset`` 分页），不做整文件物化解析：

根层固定顺序：

- Signature：文件头 ``%PDF-1.x``，签名不符直接报错（由路由转 400）；
- 交叉引用表：经典 xref 表 / xref 流，沿 ``/Prev`` 链逐层展开（深度与环检测），
  子节 → 每条表项（偏移、世代、使用中/空闲/压缩对象）；
- Trailer：``/Size``、``/Root``、``/Info``、``/Prev``、``/Encrypt`` 等字段；
- 对象：交叉引用表里「使用中」的间接对象，按对象号排序分页；对象节点展开为
  字典字段 / 数组项，流对象额外给出「流数据」数据节点；
- 对象流：``/Type /ObjStm`` 的对象流，按需解压后列出内部对象；
- 页面树：``/Root → /Pages → /Kids`` 的嵌套结构，页面节点给出 MediaBox；
- 加密：trailer 是否带 ``/Encrypt``，加密时给出可读说明（不解码流）；
- 文件尾：``%%EOF`` 与 ``startxref``。

大块数据（流）一律标成数据节点（``tree_data``），内容由节点框按需读取
（``/node``、``/node/hex``、``/node/preview``、``/node/structure``），树里只保留
偏移与大小，不内联 hexdump，也不整段解压成文本。

容错：

- 截断、xref 缺失/损坏、``/Prev`` 成环、偏移越界都不抛原生异常：降级为可读
  说明或截断节点，并用 ``N G obj`` 正则扫描兜底（上限 2 万个对象 / 1.2 秒）；
- 对象流（Flate）解压上限 2 MB，内部对象上限 5000 项；
- 加密文件只展示对象与加密字典，流数据一律标为加密、不可解码；
- 非 PDF / 空文件抛 ``PdfStructureError``（继承 ``LazyStructureError``）。
"""

from __future__ import annotations

import re
import time
import zlib
from pathlib import Path

from app import i18n
from app.services import bytes_view
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    join_text as _join,
    leaf as _leaf,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "PDF 32000-1:2008（ISO 32000-1）": "PDF 32000-1:2008 (ISO 32000-1)",
    "PDF 2.0（ISO 32000-2）": "PDF 2.0 (ISO 32000-2)",
    # 对象解析
    "应为整数": "Expected an integer",
    "对象数据不完整": "Object data is incomplete",
    "对象嵌套过深": "Object nesting is too deep",
    "数组未闭合": "Array is not terminated",
    "字典未闭合": "Dictionary is not terminated",
    "对象偏移越界": "Object offset is out of range",
    "对象头无效": "Invalid object header",
    # 流
    "流数据": "Stream data",
    "流数据 · 已加密": "Stream data · encrypted",
    "流数据 · 过滤器 {} 暂不支持解码": (
        "Stream data · filter {} cannot be decoded yet"
    ),
    "流数据 · FlateDecode": "Stream data · FlateDecode",
    "流数据 · 未压缩": "Stream data · uncompressed",
    "流数据解压失败": "Failed to decompress the stream data",
    "该流的过滤器暂不支持解码": "This stream filter cannot be decoded yet",
    "图片": "Image",
    "未知": "unknown",
    # 值预览
    "值": "Value",
    "流对象": "Stream object",
    "字典": "Dictionary",
    "数组": "Array",
    "名字": "Name",
    "布尔": "Boolean",
    "空": "Null",
    "字符串": "String",
    "整数": "Integer",
    "浮点数": "Real number",
    "<{} 字节>": "<{} bytes>",
    "[{} 项]": "[{} items]",
    "<< {} 个字段 >>": "<< {} fields >>",
    # 交叉引用表
    "交叉引用表": "Cross-reference table",
    "交叉引用表 #{}": "Cross-reference table #{}",
    "经典 xref 表": "Classic xref table",
    "xref 流": "xref stream",
    "偏移 {:,}": "Offset {:,}",
    "{} 条": "{} entries",
    "{} 个子节": "{} subsections",
    " /Prev 追溯": " /Prev trace",
    "未找到可用的交叉引用表": "No usable cross-reference table found",
    "交叉引用表未闭合": "Cross-reference table is not terminated",
    "交叉引用表子节头无效": "Invalid cross-reference subsection header",
    "交叉引用表子节范围异常": "Cross-reference subsection range is invalid",
    "交叉引用表行无效": "Invalid cross-reference entry",
    "交叉引用表行类型无效": "Invalid cross-reference entry type",
    "交叉引用表项超过上限且未找到 trailer": (
        "Cross-reference entries exceed the limit and no trailer was found"
    ),
    "trailer 不是字典": "Trailer is not a dictionary",
    "交叉引用流对象无效": "Invalid cross-reference stream object",
    "交叉引用流缺少 /W": "Cross-reference stream is missing /W",
    "交叉引用流 /W 无效": "Invalid /W in the cross-reference stream",
    "交叉引用流 /W 全为 0": "All /W values of the cross-reference stream are zero",
    "交叉引用流没有可用条目": "Cross-reference stream has no usable entries",
    "交叉引用表偏移越界": "Cross-reference table offset is out of range",
    "交叉引用表 /Prev 链存在循环引用，已停止追溯": (
        "The /Prev chain of the cross-reference table is cyclic; tracing stopped"
    ),
    "交叉引用表解析失败：": "Failed to parse the cross-reference table: ",
    "文件尾未找到 startxref，已按对象签名扫描": (
        "No startxref at the end of the file; scanned object signatures instead"
    ),
    "交叉引用表没有可用条目，已按对象签名扫描": (
        "Cross-reference table has no usable entries; "
        "scanned object signatures instead"
    ),
    "对象扫描达到上限（{} 个 / {}s），仅索引部分对象": (
        "Object scan hit its limit ({} objects / {}s); "
        "only part of the objects are indexed"
    ),
    # 对象
    "对象": "Objects",
    "对象 {} 不在交叉引用表内": "Object {} is not in the cross-reference table",
    "对象 {} 是空闲对象": "Object {} is a free object",
    "对象 {} 解析失败：": "Failed to parse object {}: ",
    "压缩对象 {} 缺少对象流编号": "Compressed object {} has no object stream number",
    "对象流 {} 里没有对象 {}": "Object stream {} does not contain object {}",
    "无法解析该对象：": "Failed to parse this object: ",
    "无法解析该对象流：": "Failed to parse this object stream: ",
    "内部对象无法解析：": "Unable to parse the inner object: ",
    "空闲对象 · 世代 {}": "Free object · generation {}",
    "压缩对象 · 位于对象流 {} · 序号 {}": (
        "Compressed object · in object stream {} · index {}"
    ),
    "使用中 · 偏移 {:,} · 世代 {}": "In use · offset {:,} · generation {}",
    "{:,} 个间接对象": "{:,} indirect objects",
    "（来自签名扫描）": "(from signature scan)",
    "按对象号排序": "sorted by object number",
    "按需展开": "Expand on demand",
    # 对象流
    "对象流": "Object streams",
    "对象流 {}": "Object stream {}",
    "{} 个对象流": "{} object streams",
    "{} 个内部对象": "{} inner objects",
    "内部对象": "Inner object",
    "没有对象流（对象均直接存储）": (
        "No object streams (objects are stored directly)"
    ),
    "按需解压列出内部对象": "decompress on demand to list inner objects",
    "该对象不是对象流": "This object is not an object stream",
    "该对象不是对象流（缺少流数据）": (
        "This object is not an object stream (no stream data)"
    ),
    "该对象没有流数据": "This object has no stream data",
    "该对象流已加密，无法列出内部对象": (
        "This object stream is encrypted; inner objects cannot be listed"
    ),
    "对象流已加密": "Object stream is encrypted",
    "对象流已加密，仅显示压缩后的字节": (
        "Object stream is encrypted; only the compressed bytes are shown"
    ),
    "该对象流的过滤器暂不支持解码": (
        "This object stream's filter cannot be decoded yet"
    ),
    "对象流的过滤器暂不支持解码": (
        "The object stream's filter cannot be decoded yet"
    ),
    "对象流超过解码上限，仅显示偏移与大小": (
        "Object stream exceeds the decode limit; only offset and size are shown"
    ),
    "对象流解码失败：": "Failed to decode the object stream: ",
    "对象流解码结果为空": "The object stream decoded to empty output",
    "对象流头部没有可解析的对象索引": (
        "The object stream header has no parsable object index"
    ),
    # 页面树
    "页面树": "Page tree",
    "页面": "Page",
    "{} 个子项": "{} children",
    "共 {:,} 页": "{:,} pages in total",
    "页面尺寸按 pt 计": "page size is measured in pt",
    "未声明 MediaBox": "MediaBox not declared",
    "页面对象无法解析": "The page object cannot be parsed",
    "页面树嵌套超过深度上限": "Page tree nesting exceeds the depth limit",
    "未找到 /Root，无法定位页面树": (
        "/Root not found; the page tree cannot be located"
    ),
    "/Root 里没有 /Pages": "/Root has no /Pages",
    "页面树里没有页面": "The page tree contains no pages",
    # trailer 与根层
    "缺少 trailer，无法定位 /Root 与交叉引用表": (
        "Trailer is missing; /Root and the cross-reference table cannot be located"
    ),
    "{} 个字段": "{} fields",
    # /Info 字段名与日期
    "文档信息": "Document information",
    "标题": "Title",
    "作者": "Author",
    "主题": "Subject",
    "关键词": "Keywords",
    "创建程序": "Creator",
    "生成程序": "Producer",
    "创建时间": "Creation date",
    "修改时间": "Modification date",
    # 页面旋转与图像 XObject 关键项
    "旋转 {}°": "Rotate {}°",
    "旋转后 {} × {} pt": "Rotated {} × {} pt",
    "{} px": "{} px",
    "{} 位": "{} bit",
    "RGB 三通道": "RGB, 3 channels",
    "灰度": "Grayscale",
    "CMYK 四通道": "CMYK, 4 channels",
    "索引色": "Indexed color",
    "反相（1 → 0）": "Inverted (1 → 0)",
    "启用插值": "Interpolation enabled",
    "加密": "Encryption",
    "未加密（trailer 没有 /Encrypt）": "Not encrypted (trailer has no /Encrypt)",
    "已加密（流数据不解码，仅显示原始字节）": (
        "Encrypted (stream data is not decoded; raw bytes are shown)"
    ),
    "过滤器 ": "Filter ",
    "文件尾": "End of file",
    "未找到 %%EOF（文件可能被截断）": "No %%EOF found (the file may be truncated)",
    "%%EOF 位于 {:,}": "%%EOF at {:,}",
    "文件头 %PDF": "Header %PDF",
    "文件头签名不完整": "Incomplete header signature",
    "大块流数据在节点框查看": "large stream data is available in the node panel",
    "不是有效的 PDF 文件（文件头签名不符）": (
        "Not a valid PDF file (header signature mismatch)"
    ),
    "文件为空，无法解析 PDF 结构": (
        "File is empty; PDF structure cannot be parsed"
    ),
})

PDF_REFERENCES = (
    StructureReference(
        label="PDF 32000-1:2008（ISO 32000-1）",
        label_en="PDF 32000-1:2008 (ISO 32000-1)",
        url="https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf",
    ),
    StructureReference(
        label="PDF 2.0（ISO 32000-2）",
        label_en="PDF 2.0 (ISO 32000-2)",
        url="https://www.iso.org/standard/75839.html",
    ),
)

SIGNATURE = b"%PDF"
# 规范允许文件头出现在前 1024 字节内（前面可能有少量垃圾字节）
SIGNATURE_WINDOW = 1024

# 对象索引上限：交叉引用表条目与「扫描兜底」共用
MAX_OBJECTS = 20_000
# 扫描兜底的时间预算
MAX_SCAN_SECONDS = 1.2
# /Prev 链深度上限（同时做环检测）
MAX_XREF_SECTIONS = 32
# 交叉引用表项上限
MAX_XREF_ROWS = 20_000
# 字典字段、数组项、trailer 字段上限
MAX_DICT_FIELDS = 200
MAX_ARRAY_ITEMS = 500
MAX_TRAILER_FIELDS = 40
# 对象嵌套（间接引用）与页面树深度上限
MAX_OBJECT_DEPTH = 32
MAX_PAGE_TREE_DEPTH = 32
# 页面与对象流上限
MAX_PAGES = 5_000
MAX_PAGE_KIDS = 2_000
MAX_OBJSTM_ITEMS = 5_000
# 单次解码的输入/输出上限（对象流 / xref 流）
MAX_STREAM_DECODE_BYTES = 8 * 1024 * 1024
MAX_OBJSTM_BYTES = 2 * 1024 * 1024
# 字面字符串读取上限，避免畸形文件无限读
MAX_STRING_BYTES = 64 * 1024

# 流过滤器：只解码 Flate；DCT/JPX 图片按原始字节直出；其余给可读说明
_FLATE_FILTERS = frozenset({"FlateDecode", "Fl"})
_IMAGE_MIMES = {
    "DCTDecode": "image/jpeg",
    "DCT": "image/jpeg",
    "JPXDecode": "image/jp2",
}


class PdfStructureError(LazyStructureError):
    """PDF 结构无法解析（不是 PDF、文件为空或节点路径不存在）。"""


class PdfParseError(Exception):
    """单个对象/交叉引用表解析失败：在适配器内部被降级为可读说明。"""


# ---------------------------------------------------------------------------
# 基础类型
# ---------------------------------------------------------------------------


class PdfName(str):
    """PDF 名字对象（/Type 等），按字符串使用。"""

    __slots__ = ()


class PdfRef:
    """间接引用 ``N G R``。"""

    __slots__ = ("num", "gen")

    def __init__(self, num: int, gen: int) -> None:
        self.num = num
        self.gen = gen

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"PdfRef({self.num}, {self.gen})"


_DELIMS = b"()<>[]{}/%"
_WS = b"\x00\t\n\x0c\r "


class _Parser:
    """PDF 对象的最小容错解析器：字典、数组、名字、字符串、数字与引用。"""

    def __init__(self, data, start: int = 0) -> None:
        self.data = data
        self.i = start
        self.limit = len(data)

    # -- 词法 ---------------------------------------------------------------

    def skip(self) -> None:
        while self.i < self.limit:
            char = self.data[self.i]
            if char in _WS:
                self.i += 1
            elif char == 0x25:  # % 注释
                while self.i < self.limit and self.data[self.i] not in b"\r\n":
                    self.i += 1
            else:
                return

    def token(self) -> bytes:
        self.skip()
        start = self.i
        while self.i < self.limit:
            char = self.data[self.i]
            if char in _WS or char in _DELIMS:
                break
            self.i += 1
        return bytes(self.data[start:self.i])

    def read_int(self) -> int:
        token = self.token()
        try:
            return int(token)
        except ValueError:
            raise PdfParseError(_M("应为整数")) from None

    # -- 语法 ---------------------------------------------------------------

    def parse(self, depth: int = 0):
        self.skip()
        if self.i >= self.limit:
            raise PdfParseError(_M("对象数据不完整"))
        if depth > MAX_OBJECT_DEPTH:
            raise PdfParseError(_M("对象嵌套过深"))
        char = self.data[self.i]
        if char == 0x2F:  # /
            return self._name()
        if char == 0x28:  # (
            return self._literal_string()
        if char == 0x3C:  # <
            if self.i + 1 < self.limit and self.data[self.i + 1] == 0x3C:
                return self._dict(depth)
            return self._hex_string()
        if char == 0x5B:  # [
            return self._array(depth)
        token = self.token()
        if token == b"true":
            return True
        if token == b"false":
            return False
        if token == b"null":
            return None
        try:
            number = int(token)
        except ValueError:
            try:
                return float(token)
            except ValueError:
                # 未知关键字：按名字保留，保证解析能继续
                return PdfName(token.decode("latin-1", "replace"))
        # ``N G R`` 间接引用：回溯到数字前，读到第二个整数后再看 R
        save = self.i
        try:
            gen = self.read_int()
            if self.token() == b"R":
                return PdfRef(number, gen)
        except PdfParseError:
            pass
        self.i = save
        return number

    # -- 具体类型 -----------------------------------------------------------

    def _name(self) -> PdfName:
        self.i += 1
        start = self.i
        while self.i < self.limit:
            char = self.data[self.i]
            if char in _WS or char in _DELIMS:
                break
            self.i += 1
        raw = bytes(self.data[start:self.i])
        if b"#" in raw:
            decoded = bytearray()
            position = 0
            while position < len(raw):
                if raw[position] == 0x23 and position + 2 < len(raw):
                    try:
                        decoded.append(int(raw[position + 1:position + 3], 16))
                        position += 3
                        continue
                    except ValueError:
                        pass
                decoded.append(raw[position])
                position += 1
            raw = bytes(decoded)
        return PdfName(raw.decode("latin-1", "replace"))

    def _literal_string(self) -> bytes:
        self.i += 1
        depth = 1
        out = bytearray()
        while self.i < self.limit and len(out) < MAX_STRING_BYTES:
            char = self.data[self.i]
            self.i += 1
            if char == 0x5C:  # 反斜杠转义
                if self.i >= self.limit:
                    break
                nxt = self.data[self.i]
                self.i += 1
                mapped = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12}
                if nxt in mapped:
                    out.append(mapped[nxt])
                elif nxt in (0x28, 0x29, 0x5C):
                    out.append(nxt)
                elif 0x30 <= nxt <= 0x37:
                    digits = bytearray([nxt])
                    for _ in range(2):
                        if self.i < self.limit and 0x30 <= self.data[self.i] <= 0x37:
                            digits.append(self.data[self.i])
                            self.i += 1
                        else:
                            break
                    out.append(int(bytes(digits), 8) & 0xFF)
                elif nxt in (0x0A, 0x0D):
                    if nxt == 0x0D and self.i < self.limit and self.data[self.i] == 0x0A:
                        self.i += 1
                else:
                    out.append(nxt)
                continue
            if char == 0x28:
                depth += 1
            elif char == 0x29:
                depth -= 1
                if depth == 0:
                    break
            out.append(char)
        return bytes(out)

    def _hex_string(self) -> bytes:
        self.i += 1
        digits = bytearray()
        while self.i < self.limit and len(digits) < MAX_STRING_BYTES * 2:
            char = self.data[self.i]
            self.i += 1
            if char == 0x3E:  # >
                break
            if char in _WS:
                continue
            digits.append(char)
        if len(digits) % 2:
            digits.append(0x30)
        try:
            return bytes.fromhex(digits.decode("ascii"))
        except ValueError:
            return bytes(digits)

    def _array(self, depth: int) -> list:
        self.i += 1
        items: list = []
        while True:
            self.skip()
            if self.i >= self.limit:
                raise PdfParseError(_M("数组未闭合"))
            if self.data[self.i] == 0x5D:  # ]
                self.i += 1
                return items
            if len(items) >= MAX_ARRAY_ITEMS:
                return items
            items.append(self.parse(depth + 1))

    def _dict(self, depth: int) -> dict:
        self.i += 2
        result: dict = {}
        while True:
            self.skip()
            if self.i >= self.limit:
                raise PdfParseError(_M("字典未闭合"))
            if self.data[self.i:self.i + 2] == b">>":
                self.i += 2
                return result
            key = self.parse(depth + 1)
            if not isinstance(key, PdfName):
                # 键必须是名字：畸形键跳过，避免死循环
                if self.i == self.limit:
                    raise PdfParseError(_M("字典未闭合"))
                continue
            result[str(key)] = self.parse(depth + 1)
            if len(result) >= MAX_DICT_FIELDS:
                return result


# ---------------------------------------------------------------------------
# 对象与流
# ---------------------------------------------------------------------------


def _filter_names(value) -> list[str]:
    if isinstance(value, PdfName):
        return [str(value)]
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, PdfName)]
    return []


def _decode_kind(filters: list[str]) -> str:
    """流的解码方式：flate / image / none / unsupported。"""
    if not filters:
        return "none"
    if all(name in _FLATE_FILTERS for name in filters):
        return "flate"
    if len(filters) == 1 and filters[0] in _IMAGE_MIMES:
        return "image"
    return "unsupported"


def _stream_mime(filters: list[str]) -> str:
    for name in filters:
        if name in _IMAGE_MIMES:
            return _IMAGE_MIMES[name]
    return ""


def _stream_end(data, start: int, declared) -> int:
    """流数据区结束位置：优先按 /Length，其次找 endstream，最后截到文件尾。"""
    size = len(data)
    if isinstance(declared, int) and not isinstance(declared, bool) and declared >= 0:
        candidate = start + declared
        if candidate <= size and b"endstream" in bytes(data[candidate:candidate + 16]):
            return candidate
    found = data.find(b"endstream", start)
    if found < 0:
        return size
    end = found
    while end > start and data[end - 1] in b"\r\n":
        end -= 1
    return end


def _stream_meta(data, value: dict, start: int, encrypted: bool) -> dict:
    declared = value.get("Length")
    end = _stream_end(data, start, declared)
    filters = _filter_names(value.get("Filter"))
    decode = _decode_kind(filters)
    if encrypted:
        decode = "encrypted"
    return {
        "start": start,
        "end": end,
        "filters": filters,
        "decode": decode,
        "mime": _stream_mime(filters),
        "declared": declared if isinstance(declared, int) else max(0, end - start),
    }


def _read_object(data, offset: int) -> dict:
    """按偏移读取一个间接对象：编号、世代、值以及可选的流数据区。"""
    if offset < 0 or offset >= len(data):
        raise PdfParseError(_M("对象偏移越界"))
    parser = _Parser(data, offset)
    num = parser.read_int()
    gen = parser.read_int()
    if parser.token() != b"obj":
        raise PdfParseError(_M("对象头无效"))
    value = parser.parse()
    parser.skip()
    stream = None
    if isinstance(value, dict) and bytes(data[parser.i:parser.i + 6]) == b"stream":
        position = parser.i + 6
        if bytes(data[position:position + 2]) == b"\r\n":
            position += 2
        elif bytes(data[position:position + 1]) in (b"\n", b"\r"):
            position += 1
        stream = _stream_meta(data, value, position, False)
    return {"num": num, "gen": gen, "offset": offset, "value": value, "stream": stream}


def _decode_stream(data, stream: dict, limit: int) -> bytes:
    """按解码方式取流的前 limit 字节；不支持或损坏时抛 PdfParseError。"""
    start = max(0, int(stream["start"]))
    end = max(start, min(int(stream["end"]), len(data)))
    raw = bytes(data[start:min(end, start + MAX_STREAM_DECODE_BYTES)])
    kind = stream.get("decode")
    if kind == "none":
        return raw[:limit]
    if kind == "flate":
        try:
            return zlib.decompressobj().decompress(raw, limit)
        except zlib.error:
            raise PdfParseError(_M("流数据解压失败")) from None
    raise PdfParseError(_M("该流的过滤器暂不支持解码"))


def _preview_msg(message: object) -> object:
    """双语预览的截断：中英各按同一字符上限截断。"""
    zh, en = i18n.split(message)
    shown, cut = lazy_common.preview(zh)
    if not cut:
        return message
    return i18n.Msg(((shown, lazy_common.preview(en)[0]),))


def _preview_value(value) -> object:
    if isinstance(value, PdfRef):
        return f"{value.num} {value.gen} R"
    if isinstance(value, PdfName):
        return f"/{value}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, bytes):
        return _M("<{} 字节>", len(value))
    if isinstance(value, list):
        head = i18n.join(", ", *(_preview_value(item) for item in value[:8]))
        suffix = ", …" if len(value) > 8 else ""
        return _preview_msg(_M("[{} 项]", len(value)) + " " + head + suffix)
    if isinstance(value, dict):
        return _M("<< {} 个字段 >>", len(value))
    return str(value)


def _decode_text_string(raw: bytes) -> str:
    """PDF 文本字符串：优先 UTF-16BE / UTF-16LE / UTF-8，最后退回 Latin-1。"""
    if raw.startswith(b"\xfe\xff"):
        text = raw[2:].decode("utf-16-be", "replace")
    elif raw.startswith(b"\xff\xfe"):
        text = raw[2:].decode("utf-16-le", "replace")
    elif raw.startswith(b"\xef\xbb\xbf"):
        text = raw[3:].decode("utf-8", "replace")
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1", "replace")
    return " ".join(text.replace("\x00", " ").split())[:200]


# ---------------------------------------------------------------------------
# 交叉引用表
# ---------------------------------------------------------------------------


_SCAN_RE = re.compile(rb"(?<![0-9])(\d{1,10})[ \t\r\n]+(\d{1,5})[ \t\r\n]+obj\b")


def _entry(num: int, gen: int, kind: int, offset: int = 0, stm=None, index=None) -> dict:
    return {"num": num, "gen": gen, "type": kind, "offset": offset, "stm": stm, "index": index}


def _parse_xref_table(data, size: int, parser: _Parser) -> dict:
    parser.i += 4  # xref
    entries: list[dict] = []
    subsections = 0
    while True:
        parser.skip()
        if bytes(data[parser.i:parser.i + 7]) == b"trailer":
            break
        if parser.i >= size:
            raise PdfParseError(_M("交叉引用表未闭合"))
        try:
            first = parser.read_int()
            count = parser.read_int()
        except PdfParseError:
            raise PdfParseError(_M("交叉引用表子节头无效")) from None
        if first < 0 or count < 0 or count > MAX_OBJECTS:
            raise PdfParseError(_M("交叉引用表子节范围异常"))
        subsections += 1
        for item in range(count):
            try:
                obj_offset = int(parser.token())
                gen = int(parser.token())
                state = parser.token()
            except (ValueError, PdfParseError):
                raise PdfParseError(_M("交叉引用表行无效")) from None
            if state == b"n":
                entries.append(_entry(first + item, gen, 1, obj_offset))
            elif state == b"f":
                entries.append(_entry(first + item, gen, 0))
            else:
                raise PdfParseError(_M("交叉引用表行类型无效"))
            if len(entries) >= MAX_XREF_ROWS:
                break
        if len(entries) >= MAX_XREF_ROWS:
            # 先跳到 trailer，避免把后续子节误当成表项
            index = data.find(b"trailer", parser.i)
            if index < 0:
                raise PdfParseError(_M("交叉引用表项超过上限且未找到 trailer"))
            parser.i = index
            break
    parser.i += 7  # trailer
    trailer = parser.parse()
    if not isinstance(trailer, dict):
        raise PdfParseError(_M("trailer 不是字典"))
    return {
        "kind": "table",
        "offset": 0,
        "entries": entries,
        "trailer": trailer,
        "subsections": subsections,
        "note": "",
    }


def _index_pairs(index, total: int) -> list[tuple[int, int]]:
    if isinstance(index, list) and len(index) >= 2:
        pairs: list[tuple[int, int]] = []
        for position in range(0, len(index) - 1, 2):
            first, count = index[position], index[position + 1]
            if isinstance(first, int) and isinstance(count, int) and count > 0:
                pairs.append((first, count))
        if pairs:
            return pairs
    return [(0, max(0, total))]


def _parse_xref_stream(data, size: int, offset: int) -> dict:
    obj = _read_object(data, offset)
    value, stream = obj["value"], obj["stream"]
    if not isinstance(value, dict) or stream is None:
        raise PdfParseError(_M("交叉引用流对象无效"))
    widths = value.get("W")
    if not isinstance(widths, list) or len(widths) < 3:
        raise PdfParseError(_M("交叉引用流缺少 /W"))
    try:
        widths = [int(width) for width in widths[:3]]
    except (TypeError, ValueError):
        raise PdfParseError(_M("交叉引用流 /W 无效")) from None
    record = sum(widths)
    if record <= 0:
        raise PdfParseError(_M("交叉引用流 /W 全为 0"))

    declared_size = value.get("Size")
    total = (
        declared_size
        if isinstance(declared_size, int) and not isinstance(declared_size, bool) and declared_size > 0
        else MAX_OBJECTS
    )
    raw = _decode_stream(data, stream, MAX_OBJSTM_BYTES)
    entries: list[dict] = []
    position = 0
    for first, count in _index_pairs(value.get("Index"), total):
        for item in range(count):
            if position + record > len(raw):
                break
            fields = []
            for width in widths:
                chunk = raw[position:position + width]
                position += width
                fields.append(int.from_bytes(chunk, "big") if width else 0)
            num = first + item
            type_ = fields[0] if widths[0] else 1
            if type_ == 0:
                entries.append(_entry(num, fields[2], 0))
            elif type_ == 1:
                entries.append(_entry(num, fields[2], 1, fields[1]))
            elif type_ == 2:
                entries.append(_entry(num, 0, 2, 0, fields[1], fields[2]))
            if len(entries) >= MAX_XREF_ROWS:
                break
    if not entries:
        raise PdfParseError(_M("交叉引用流没有可用条目"))
    return {
        "kind": "stream",
        "offset": offset,
        "entries": entries,
        "trailer": value,
        "subsections": 1,
        "note": "",
    }


def _parse_xref_section(data, size: int, offset: int) -> dict:
    if offset < 0 or offset >= size:
        raise PdfParseError(_M("交叉引用表偏移越界"))
    parser = _Parser(data, offset)
    parser.skip()
    if bytes(data[parser.i:parser.i + 4]) == b"xref":
        section = _parse_xref_table(data, size, parser)
        section["offset"] = offset
        return section
    return _parse_xref_stream(data, size, offset)


def _find_startxref(data, size: int) -> int | None:
    window = min(size, 4096)
    tail_start = size - window
    index = bytes(data[tail_start:size]).rfind(b"startxref")
    if index < 0:
        return None
    parser = _Parser(data, tail_start + index + len("startxref"))
    try:
        value = parser.read_int()
    except PdfParseError:
        return None
    return value if 0 <= value < size else None


# ---------------------------------------------------------------------------
# 文档上下文：xref + trailer + 对象索引
# ---------------------------------------------------------------------------


class _Doc:
    """一次请求内的 PDF 解析现场（xref、trailer、对象缓存与页面计数）。"""

    def __init__(self, data, size: int) -> None:
        self.data = data
        self.size = size
        self.sections: list[dict] = []
        self.entries: dict[int, dict] = {}
        self.trailer: dict = {}
        self.notes: list[object] = []
        self.scanned = False
        self.startxref = _find_startxref(data, size)
        self._objects: dict[int, dict] = {}
        self._objstm_cache: dict[int, tuple[bytes, int, list[tuple[int, int]]]] = {}
        self._page_count: int | None = None
        self._load()

    # -- 加载 ---------------------------------------------------------------

    def _load(self) -> None:
        offset = self.startxref
        visited: set[int] = set()
        while offset is not None and len(self.sections) < MAX_XREF_SECTIONS:
            if offset in visited:
                self.notes.append(_M("交叉引用表 /Prev 链存在循环引用，已停止追溯"))
                break
            visited.add(offset)
            try:
                section = _parse_xref_section(self.data, self.size, offset)
            except PdfParseError as exc:
                self.notes.append(_M("交叉引用表解析失败：") + _error_text(exc))
                break
            self.sections.append(section)
            for entry in section["entries"]:
                self.entries.setdefault(entry["num"], entry)
            for key, value in (section["trailer"] or {}).items():
                self.trailer.setdefault(key, value)
            offset = self._resolve_int((section["trailer"] or {}).get("Prev"))
        if self.startxref is None:
            self.notes.append(_M("文件尾未找到 startxref，已按对象签名扫描"))
        if not self.entries:
            if self.sections:
                self.notes.append(_M("交叉引用表没有可用条目，已按对象签名扫描"))
            self._scan()

    def _scan(self) -> None:
        """xref 不可用时的兜底：按 ``N G obj`` 扫描对象头。"""
        self.scanned = True
        self.entries.clear()
        deadline = time.perf_counter() + MAX_SCAN_SECONDS
        scanned = 0
        for match in _SCAN_RE.finditer(self.data):
            num = int(match.group(1))
            gen = int(match.group(2))
            # 增量更新时后出现的定义生效
            self.entries[num] = _entry(num, gen, 1, match.start())
            scanned += 1
            if scanned >= MAX_OBJECTS or time.perf_counter() > deadline:
                self.notes.append(
                    _M(
                        "对象扫描达到上限（{} 个 / {}s），仅索引部分对象",
                        MAX_OBJECTS,
                        f"{MAX_SCAN_SECONDS:.1f}",
                    )
                )
                break
        if not self.trailer:
            index = self.data.rfind(b"trailer")
            if index >= 0:
                parser = _Parser(self.data, index + len("trailer"))
                try:
                    value = parser.parse()
                except PdfParseError:
                    value = None
                if isinstance(value, dict):
                    self.trailer = value

    # -- 读取 ---------------------------------------------------------------

    @property
    def encrypted(self) -> bool:
        return self.trailer.get("Encrypt") is not None

    def object(self, num: int) -> dict:
        cached = self._objects.get(num)
        if cached is not None:
            return cached
        entry = self.entries.get(num)
        if entry is None:
            raise PdfParseError(_M("对象 {} 不在交叉引用表内", num))
        if entry.get("type") == 2:
            obj = self._compressed_object(num, entry)
            self._objects[num] = obj
            return obj
        if entry.get("type") != 1:
            raise PdfParseError(_M("对象 {} 是空闲对象", num))
        obj = _read_object(self.data, entry["offset"])
        if obj["stream"] is not None:
            obj["stream"] = _stream_meta(
                self.data, obj["value"], obj["stream"]["start"], self.encrypted
            )
        self._objects[num] = obj
        return obj

    def objstm_payload(self, stm_num: int):
        """对象流 → (解压后的字节, First, [(对象号, 相对偏移)])，按对象流缓存。"""
        cached = self._objstm_cache.get(stm_num)
        if cached is not None:
            return cached
        stm_obj = self.object(stm_num)
        stream, value = stm_obj["stream"], stm_obj["value"]
        if stream is None or not isinstance(value, dict):
            raise PdfParseError(_M("该对象不是对象流"))
        if self.encrypted:
            raise PdfParseError(_M("对象流已加密"))
        raw = _decode_stream(self.data, stream, MAX_OBJSTM_BYTES)
        count = value.get("N")
        first = value.get("First")
        count = count if isinstance(count, int) and count > 0 else 0
        first = first if isinstance(first, int) and first >= 0 else 0
        payload = (raw, first, _objstm_pairs(raw, count, first))
        self._objstm_cache[stm_num] = payload
        return payload

    def _compressed_object(self, num: int, entry: dict) -> dict:
        """从对象流里取出压缩对象：值按头部索引定位并解析。"""
        stm_num = entry.get("stm")
        index = entry.get("index")
        if not isinstance(stm_num, int):
            raise PdfParseError(_M("压缩对象 {} 缺少对象流编号", num))
        raw, first, pairs = self.objstm_payload(stm_num)
        target = None
        if isinstance(index, int) and 0 <= index < len(pairs):
            candidate = pairs[index]
            if candidate[0] == num:
                target = candidate
        if target is None:
            target = next((pair for pair in pairs if pair[0] == num), None)
        if target is None:
            raise PdfParseError(_M("对象流 {} 里没有对象 {}", stm_num, num))
        try:
            parsed = _Parser(raw, first + target[1]).parse()
        except PdfParseError as exc:
            raise PdfParseError(
                _M("对象 {} 解析失败：", num) + _error_text(exc)
            ) from None
        stm_obj = self.object(stm_num)
        stream = stm_obj["stream"] or {}
        return {
            "num": num,
            "gen": 0,
            "offset": int(stream.get("start") or 0),
            "value": parsed,
            "stream": None,
        }

    def value(self, ref, depth: int = 0):
        if isinstance(ref, PdfRef):
            if depth > 8:
                return None
            try:
                return self.object(ref.num)["value"]
            except PdfParseError:
                return None
        return ref

    def _resolve_int(self, value) -> int | None:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, PdfRef):
            resolved = self.value(value)
            if isinstance(resolved, int) and not isinstance(resolved, bool):
                return resolved
        return None

    def root(self) -> dict | None:
        root = self.value(self.trailer.get("Root"))
        return root if isinstance(root, dict) else None

    def page_count(self) -> int:
        if self._page_count is not None:
            return self._page_count
        count = 0
        root = self.root()
        if isinstance(root, dict):
            pages = self.value(root.get("Pages"))
            if isinstance(pages, dict):
                declared = pages.get("Count")
                if isinstance(declared, int) and not isinstance(declared, bool) and declared >= 0:
                    count = declared
                else:
                    count = sum(1 for _ in self.iter_pages())
        self._page_count = min(count, MAX_PAGES) if count else 0
        return self._page_count

    def iter_pages(self):
        root = self.root()
        pages_ref = (root or {}).get("Pages")
        yield from self._walk_pages(pages_ref, set(), 0)

    def _walk_pages(self, ref, seen: set, depth: int):
        if depth > MAX_PAGE_TREE_DEPTH or len(seen) >= MAX_PAGES:
            return
        node = self.value(ref)
        if not isinstance(node, dict):
            return
        key = ref.num if isinstance(ref, PdfRef) else id(node)
        if key in seen:
            return
        seen.add(key)
        kids = self.value(node.get("Kids"))
        if isinstance(kids, list):
            for kid in kids:
                yield from self._walk_pages(kid, seen, depth + 1)
            return
        yield node


# ---------------------------------------------------------------------------
# 描述符辅助
# ---------------------------------------------------------------------------


def _error_text(exc: Exception) -> object:
    """异常里的可读文案：PdfParseError 的参数可能是双语消息。"""
    detail = exc.args[0] if exc.args else ""
    return detail if isinstance(detail, i18n.Msg) else str(exc)


def _note(
    node_type: str, label: object, message: object, start: int = 0, end: int = 0
) -> dict:
    return _leaf(node_type, label, message, start, end, truncated=True)


def _dict_descriptors(doc: _Doc, value: dict, limit: int = MAX_DICT_FIELDS) -> list[dict]:
    """字典 → 字段节点：间接引用可继续展开，标量只给值预览。"""
    items: list[dict] = []
    for key, item in value.items():
        items.append(_field_descriptor(doc, key, item))
        if len(items) >= limit:
            break
    return items


def _field_descriptor(doc: _Doc, key: str, value) -> dict:
    child = None
    container = False
    has_children = False
    if isinstance(value, PdfRef):
        target = doc.value(value)
        if isinstance(target, dict) and target:
            container = has_children = True
            child = ("ref", value)
        elif isinstance(target, list) and target:
            container = has_children = True
            child = ("ref", value)
    elif isinstance(value, dict) and value:
        container = has_children = True
        child = ("dict", value)
    elif isinstance(value, list) and value:
        container = has_children = True
        child = ("array", value)
    node = {
        "type": "field",
        "label": key,
        "start": 0,
        "end": 0,
        "description": _preview_value(value),
        "container": container,
        "has_children": has_children,
        "truncated": isinstance(value, PdfRef),
        "child": child,
    }
    if child is None:
        node.pop("child")
    return node


def _value_kind(value, stream: dict | None) -> object:
    if stream is not None:
        return _M("流对象")
    if isinstance(value, dict):
        return _M("字典")
    if isinstance(value, list):
        return _M("数组")
    if isinstance(value, PdfName):
        return _M("名字")
    if isinstance(value, bool):
        return _M("布尔")
    if value is None:
        return _M("空")
    if isinstance(value, bytes):
        return _M("字符串")
    if isinstance(value, int):
        return _M("整数")
    if isinstance(value, float):
        return _M("浮点数")
    return _M("值")


def _stream_label(stream: dict) -> object:
    decode = stream.get("decode")
    if decode == "encrypted":
        return _M("流数据 · 已加密")
    if decode == "unsupported":
        names = ", ".join(stream.get("filters") or []) or _M("未知")
        return _M("流数据 · 过滤器 {} 暂不支持解码", names)
    if decode == "image":
        return i18n.join(" · ", _M("流数据"), stream.get("mime") or _M("图片"))
    if decode == "flate":
        return _M("流数据 · FlateDecode")
    return _M("流数据 · 未压缩")


def _stream_name(value: dict, stream: dict) -> str:
    """给节点框一个可判断格式的名字（图片 / XML 元数据 / 内容流）。"""
    type_ = str(value.get("Type") or "")
    subtype = str(value.get("Subtype") or "")
    if subtype == "Image":
        mime = stream.get("mime")
        return {"image/jpeg": "image.jpg", "image/jp2": "image.jp2"}.get(mime, "image.bin")
    if type_ == "Metadata" or subtype == "XML":
        return "metadata.xml"
    if type_ == "ObjStm":
        return "objstm.bin"
    if type_ == "XRef":
        return "xref.bin"
    if type_ == "EmbeddedFile":
        return "embedded.bin"
    return "content.txt"


def _stream_descriptor(doc: _Doc, obj: dict) -> dict:
    """流数据节点：只给字节区间与解码参数，内容走节点框。"""
    stream = obj["stream"]
    value = obj["value"]
    name = _stream_name(value, stream)
    length = max(0, int(stream["end"]) - int(stream["start"]))
    meta = {
        "name": name,
        "encrypted": doc.encrypted,
        "pdf_stream": {
            "start": int(stream["start"]),
            "end": int(stream["end"]),
            "filters": list(stream.get("filters") or []),
            "decode": stream.get("decode") or "none",
            "mime": stream.get("mime") or "",
            "declared": stream.get("declared"),
            "encrypted": bool(doc.encrypted),
        },
    }
    return {
        "type": "data",
        "label": _M("流数据"),
        "start": int(stream["start"]),
        "end": int(stream["end"]),
        "description": _join(_stream_label(stream), f"{length:,} B"),
        "truncated": doc.encrypted or stream.get("decode") == "unsupported",
        "data": meta,
    }


def _object_descriptor(doc: _Doc, entry: dict) -> dict:
    num = entry["num"]
    gen = entry["gen"]
    offset = entry.get("offset") or 0
    try:
        obj = doc.object(num)
    except PdfParseError as exc:
        return _note(
            "object",
            f"{num} {gen} obj",
            _M("无法解析该对象：") + _error_text(exc),
            offset,
            min(offset + 1, doc.size),
        )
    value, stream = obj["value"], obj["stream"]
    end = int(stream["end"]) if stream else min(doc.size, obj["offset"] + 1)
    kind = _value_kind(value, stream)
    detail = ""
    if isinstance(value, dict):
        type_ = value.get("Type")
        subtype = value.get("Subtype")
        detail = _join(f"/Type {type_}" if type_ else "", f"/Subtype {subtype}" if subtype else "")
    has_children = (
        stream is not None
        or (isinstance(value, dict) and bool(value))
        or (isinstance(value, list) and bool(value))
    )
    return {
        "type": "object",
        "label": f"{num} {gen} obj",
        "start": obj["offset"],
        "end": end,
        "description": _join(kind, detail, _preview_value(value) if stream is None else ""),
        "container": has_children,
        "has_children": has_children,
        "child": ("object", num) if has_children else None,
    }


def _object_children(doc: _Doc, num: int):
    try:
        obj = doc.object(num)
    except PdfParseError as exc:
        yield _note(
            "object", f"{num} obj", _M("无法解析该对象：") + _error_text(exc)
        )
        return
    value = obj["value"]
    if isinstance(value, dict):
        is_image = str(value.get("Subtype") or "") == "Image"
        for position, (key, item_value) in enumerate(value.items()):
            if position >= MAX_DICT_FIELDS:
                break
            item = _field_descriptor(doc, key, item_value)
            if is_image:
                _annotate_image_field(item, key, item_value)
            yield item
        if obj["stream"] is not None:
            yield _stream_descriptor(doc, obj)
    elif isinstance(value, list):
        for position, item in enumerate(value[:MAX_ARRAY_ITEMS]):
            child = _field_descriptor(doc, f"[{position}]", item)
            yield child
    else:
        yield _leaf(
            "field", _M("值"), _preview_value(value), obj["offset"], obj["offset"]
        )


def _xref_row_descriptor(entry: dict) -> dict:
    kind = entry.get("type")
    if kind == 0:
        return _leaf(
            "xref-row", str(entry["num"]), _M("空闲对象 · 世代 {}", entry["gen"])
        )
    if kind == 2:
        return _leaf(
            "xref-row",
            str(entry["num"]),
            _M(
                "压缩对象 · 位于对象流 {} · 序号 {}",
                entry.get("stm"),
                entry.get("index"),
            ),
        )
    offset = entry.get("offset") or 0
    return _leaf(
        "xref-row",
        str(entry["num"]),
        _M("使用中 · 偏移 {:,} · 世代 {}", offset, entry["gen"]),
        offset,
        offset + 1,
    )


def _objstm_numbers(doc: _Doc) -> list[int]:
    return sorted(
        {
            entry["stm"]
            for entry in doc.entries.values()
            if entry.get("type") == 2 and isinstance(entry.get("stm"), int)
        }
    )


def _objstm_descriptor(doc: _Doc, num: int) -> dict:
    try:
        obj = doc.object(num)
    except PdfParseError as exc:
        return _note(
            "objstm",
            _M("对象流 {}", num),
            _M("无法解析该对象流：") + _error_text(exc),
        )
    value, stream = obj["value"], obj["stream"]
    if stream is None or not isinstance(value, dict):
        return _note(
            "objstm", _M("对象流 {}", num), _M("该对象不是对象流（缺少流数据）")
        )
    if doc.encrypted:
        note = _M("该对象流已加密，无法列出内部对象")
    elif stream.get("decode") not in ("flate", "none"):
        note = _M("该对象流的过滤器暂不支持解码")
    elif int(stream["end"]) - int(stream["start"]) > MAX_STREAM_DECODE_BYTES:
        note = _M("对象流超过解码上限，仅显示偏移与大小")
    else:
        note = ""
    return {
        "type": "objstm",
        "label": _M("对象流 {}", num),
        "start": obj["offset"],
        "end": int(stream["end"]),
        "description": _join(_M("{} 个内部对象", int(value.get("N") or 0)), note),
        "container": not note,
        "has_children": not note,
        "child": ("objstm", num) if not note else None,
    }


def _objstm_pairs(raw: bytes, count: int, first: int) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    parser = _Parser(raw, 0)
    limit = min(count if count > 0 else MAX_OBJSTM_ITEMS, MAX_OBJSTM_ITEMS)
    while len(pairs) < limit:
        if first > 0 and parser.i >= first:
            break
        try:
            num = parser.read_int()
            offset = parser.read_int()
        except PdfParseError:
            break
        pairs.append((num, offset))
    return pairs


def _objstm_children(doc: _Doc, num: int):
    try:
        obj = doc.object(num)
    except PdfParseError as exc:
        yield _note(
            "objstm",
            _M("对象流 {}", num),
            _M("无法解析该对象流：") + _error_text(exc),
        )
        return
    stream = obj["stream"]
    value = obj["value"]
    if stream is None:
        yield _note("objstm", _M("对象流 {}", num), _M("该对象没有流数据"))
        return
    if doc.encrypted:
        yield _note(
            "objstm", _M("内部对象"), _M("对象流已加密，仅显示压缩后的字节")
        )
        return
    if stream.get("decode") not in ("flate", "none"):
        yield _note("objstm", _M("内部对象"), _M("对象流的过滤器暂不支持解码"))
        return
    try:
        raw = _decode_stream(doc.data, stream, MAX_OBJSTM_BYTES)
    except PdfParseError as exc:
        yield _note("objstm", _M("内部对象"), _M("对象流解码失败：") + _error_text(exc))
        return
    if not raw:
        yield _note("objstm", _M("内部对象"), _M("对象流解码结果为空"))
        return

    count = value.get("N")
    first = value.get("First")
    count = count if isinstance(count, int) and count > 0 else 0
    first = first if isinstance(first, int) and first >= 0 else 0
    pairs = _objstm_pairs(raw, count, first)
    if not pairs:
        yield _note("objstm", _M("内部对象"), _M("对象流头部没有可解析的对象索引"))
        return
    for obj_num, offset in pairs:
        start = first + offset
        try:
            item = _Parser(raw, start).parse()
        except PdfParseError as exc:
            yield _note(
                "object",
                f"{obj_num} obj",
                _M("内部对象无法解析：") + _error_text(exc),
            )
            continue
        # 内部对象在压缩流里，没有对应的文件偏移：start/end 只做占位
        yield {
            "type": "object",
            "label": f"{obj_num} obj",
            "start": int(stream["start"]),
            "end": int(stream["start"]),
            "description": _join(_value_kind(item, None), _preview_value(item)),
        }


# ---------------------------------------------------------------------------
# /Info 字段与日期串
# ---------------------------------------------------------------------------

# PDF 日期串：D:YYYYMMDDHHmmSSOHH'mm'（可选段），也接受不带 D: 前缀
_PDF_DATE_RE = re.compile(
    r"^(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?"
    r"(?:([Zz])|([+\-])(\d{2})'?(\d{2})?'?)?$"
)

_INFO_LABELS: dict[str, object] = {
    "Title": _M("标题"),
    "Author": _M("作者"),
    "Subject": _M("主题"),
    "Keywords": _M("关键词"),
    "Creator": _M("创建程序"),
    "Producer": _M("生成程序"),
    "CreationDate": _M("创建时间"),
    "ModDate": _M("修改时间"),
}

# 图像 XObject 颜色空间的名字含义
_COLOR_SPACES: dict[str, object] = {
    "DeviceRGB": _M("RGB 三通道"),
    "DeviceGray": _M("灰度"),
    "CalRGB": _M("RGB 三通道"),
    "CalGray": _M("灰度"),
    "DeviceCMYK": _M("CMYK 四通道"),
    "Indexed": _M("索引色"),
}


def _pdf_date(text: str) -> str:
    """``D:20240102030405+08'00'`` → ``2024-01-02 03:04:05 +08:00``；非法返回空串。"""
    match = _PDF_DATE_RE.match(text.strip())
    if match is None:
        return ""
    year, month, day, hour, minute, second, zulu, sign, tz_hour, tz_minute = (
        match.groups()
    )
    result = year
    if month:
        result += f"-{month}"
    if day:
        result += f"-{day}"
    if hour:
        result += f" {hour}"
    if minute:
        result += f":{minute}"
    if second:
        result += f":{second}"
    if zulu:
        result += " UTC"
    elif sign:
        result += f" {sign}{tz_hour}:{tz_minute or '00'}"
    return result


def _info_text(item) -> str:
    if isinstance(item, bytes):
        return _decode_text_string(item)
    if isinstance(item, str):
        return item
    return str(item)


def _info_items(doc: _Doc, target: dict) -> list[dict]:
    """文档信息字段：本地化字段名 + 日期串换算。"""
    items: list[dict] = []
    for key, item in target.items():
        node = _field_descriptor(doc, key, item)
        node["label"] = _INFO_LABELS.get(key, key)
        # /Info 的值按 PDF 规范是文本字符串：直接给出解码后的文本
        if isinstance(item, bytes):
            node["description"] = f'"{_info_text(item)}"'
        if key in ("CreationDate", "ModDate") and not isinstance(item, PdfRef):
            stamp = _pdf_date(_info_text(item))
            if stamp:
                node["description"] = _join(node["description"], "→", stamp)
        items.append(node)
    return items


def _info_field_descriptor(doc: _Doc, value) -> dict:
    """Trailer 的 /Info 字段：以本地化字段名展开字典内容。"""
    target = doc.value(value)
    if not isinstance(target, dict) or not target:
        return _field_descriptor(doc, "Info", value)
    return {
        "type": "field",
        "label": "Info",
        "start": 0,
        "end": 0,
        "description": _join(
            _M("文档信息"), _M("{} 个字段", len(target))
        ),
        "container": True,
        "has_children": True,
        "child": ("info", target),
    }


def _annotate_image_field(node: dict, key: str, item) -> None:
    """图像 XObject 的关键项补单位 / 名字含义，值本身不改。"""
    if key in ("Width", "Height"):
        node["description"] = node["description"] + " px"
    elif key == "BitsPerComponent":
        node["description"] = node["description"] + " 位"
    elif key == "ColorSpace":
        meaning = _COLOR_SPACES.get(str(item)) if isinstance(item, PdfName) else None
        if meaning:
            node["description"] = _join(node["description"], meaning)
    elif key == "Decode" and isinstance(item, list) and len(item) % 2 == 0:
        pairs = list(zip(item[0::2], item[1::2]))
        if pairs and all(
            isinstance(high, (int, float))
            and isinstance(low, (int, float))
            and high == 1
            and low == 0
            for high, low in pairs
        ):
            node["description"] = _join(node["description"], _M("反相（1 → 0）"))
    elif key == "Interpolate" and item is True:
        node["description"] = _join(node["description"], _M("启用插值"))


# ---------------------------------------------------------------------------
# 页面树
# ---------------------------------------------------------------------------


def _media_box(doc: _Doc, node: dict) -> tuple[float, float] | None:
    box = doc.value(node.get("MediaBox"))
    if isinstance(box, list) and len(box) >= 4:
        try:
            values = [float(item) for item in box[:4]]
        except (TypeError, ValueError):
            return None
        width = abs(values[2] - values[0])
        height = abs(values[3] - values[1])
        if width > 0 and height > 0:
            return width, height
    return None


def _page_descriptor(doc: _Doc, ref, inherited, depth: int) -> dict:
    node = doc.value(ref)
    if not isinstance(node, dict):
        return _note("page", _M("页面"), _M("页面对象无法解析"))
    box = _media_box(doc, node) or inherited
    kids = doc.value(node.get("Kids"))
    if isinstance(kids, list) and kids:
        if depth + 1 > MAX_PAGE_TREE_DEPTH:
            return _note("pages", "Pages", _M("页面树嵌套超过深度上限"))
        return {
            "type": "pages",
            "label": "Pages",
            "start": 0,
            "end": 0,
            "description": _join(
                _M("{} 个子项", len(kids)),
                f"Count={node.get('Count')}" if node.get("Count") is not None else "",
                f"{box[0]:.0f} × {box[1]:.0f} pt" if box else "",
            ),
            "container": True,
            "has_children": True,
            "child": ("pages", ref, box, depth + 1),
        }
    rotation = 0
    rotate = doc.value(node.get("Rotate"))
    if isinstance(rotate, (int, float)) and not isinstance(rotate, bool):
        rotation = int(rotate) % 360
    rotated_box = (
        (box[1], box[0]) if box and rotation in (90, 270) else box
    )
    return {
        "type": "page",
        "label": "Page",
        "start": 0,
        "end": 0,
        "description": _join(
            f"MediaBox {box[0]:.0f} × {box[1]:.0f} pt"
            if box
            else _M("未声明 MediaBox"),
            _M("旋转 {}°", rotation) if rotation else "",
            (
                _M("旋转后 {} × {} pt", f"{rotated_box[0]:.0f}", f"{rotated_box[1]:.0f}")
                if rotation and rotated_box
                else ""
            ),
            (
                "/Contents " + _preview_value(node.get("Contents"))
                if node.get("Contents") is not None
                else ""
            ),
        ),
        "container": bool(node),
        "has_children": bool(node),
        "child": ("page", node),
    }


def _pages_children(doc: _Doc, ref, inherited, depth: int = 0) -> list[dict]:
    node = doc.value(ref)
    if not isinstance(node, dict):
        return []
    kids = doc.value(node.get("Kids"))
    if not isinstance(kids, list):
        # 本身就是单页：直接把字段作为子项
        return _dict_descriptors(doc, node)
    box = _media_box(doc, node) or inherited
    items: list[dict] = []
    for kid in kids[:MAX_PAGE_KIDS]:
        items.append(_page_descriptor(doc, kid, box, depth))
    return items


# ---------------------------------------------------------------------------
# 根层
# ---------------------------------------------------------------------------


def _signature_descriptor(data, size: int) -> dict:
    head = bytes(data[:16]).decode("latin-1", "replace").strip()
    truncated = not head.startswith("%PDF-")
    return {
        "type": "signature",
        "label": "Signature",
        "start": 0,
        "end": min(8, size),
        "description": _join(
            head, _M("文件头 %PDF") if not truncated else _M("文件头签名不完整")
        ),
        "truncated": truncated,
    }


def _xref_descriptor(doc: _Doc, index: int, section: dict) -> dict:
    kind = _M("经典 xref 表") if section["kind"] == "table" else _M("xref 流")
    count = len(section["entries"])
    extra = (
        _M("{} 个子节", section.get("subsections", 0))
        if section["kind"] == "table"
        else ""
    )
    note = _M(" /Prev 追溯") if index else ""
    return {
        "type": "xref",
        "label": _M("交叉引用表 #{}", index + 1),
        "start": section["offset"],
        "end": min(section["offset"] + 1, doc.size),
        "description": _join(
            kind,
            _M("偏移 {:,}", section["offset"]),
            _M("{} 条", count),
            extra,
            note,
        ),
        "container": bool(count),
        "has_children": bool(count),
        "child": ("xref", section),
    }


def _trailer_descriptor(doc: _Doc) -> dict:
    trailer = doc.trailer
    if not trailer:
        return _note(
            "trailer", "Trailer", _M("缺少 trailer，无法定位 /Root 与交叉引用表")
        )
    fields = _dict_descriptors(doc, trailer, MAX_TRAILER_FIELDS)
    fields = [
        _info_field_descriptor(doc, trailer["Info"])
        if field.get("label") == "Info"
        else field
        for field in fields
    ]
    start = 0
    return {
        "type": "trailer",
        "label": "Trailer",
        "start": start,
        "end": min(start + 1, doc.size),
        "description": _join(
            f"/Size {trailer.get('Size')}" if trailer.get("Size") is not None else "",
            (
                "/Root " + _preview_value(trailer.get("Root"))
                if trailer.get("Root") is not None
                else ""
            ),
            (
                "/Encrypt " + _preview_value(trailer.get("Encrypt"))
                if trailer.get("Encrypt") is not None
                else ""
            ),
            _M("{} 个字段", len(trailer)),
        ),
        "container": bool(fields),
        "has_children": bool(fields),
        "child": ("list", fields) if fields else None,
        "truncated": len(trailer) > MAX_TRAILER_FIELDS,
    }


def _objects_descriptor(doc: _Doc) -> dict:
    count = sum(1 for entry in doc.entries.values() if entry.get("type") == 1)
    note = _M("（来自签名扫描）") if doc.scanned else ""
    return {
        "type": "objects",
        "label": _M("对象"),
        "start": 0,
        "end": min(1, doc.size),
        "description": _join(
            _M("{:,} 个间接对象", count),
            note,
            _M("按对象号排序"),
            _M("按需展开"),
        ),
        "container": count > 0,
        "has_children": count > 0,
        "child": ("objects",) if count else None,
    }


def _objstms_descriptor(doc: _Doc) -> dict:
    numbers = _objstm_numbers(doc)
    if not numbers:
        return _leaf("objstm", _M("对象流"), _M("没有对象流（对象均直接存储）"))
    return {
        "type": "objstm",
        "label": _M("对象流"),
        "start": 0,
        "end": min(1, doc.size),
        "description": _join(
            _M("{} 个对象流", len(numbers)), _M("按需解压列出内部对象")
        ),
        "container": True,
        "has_children": True,
        "child": ("objstms",),
    }


def _pages_descriptor(doc: _Doc) -> dict:
    root = doc.root()
    if not isinstance(root, dict):
        return _note("pages", _M("页面树"), _M("未找到 /Root，无法定位页面树"))
    pages_ref = root.get("Pages")
    if pages_ref is None:
        return _note("pages", _M("页面树"), _M("/Root 里没有 /Pages"))
    count = doc.page_count()
    if count <= 0:
        return _note("pages", _M("页面树"), _M("页面树里没有页面"))
    box = None
    pages = doc.value(pages_ref)
    if isinstance(pages, dict):
        box = _media_box(doc, pages)
    return {
        "type": "pages",
        "label": _M("页面树"),
        "start": 0,
        "end": min(1, doc.size),
        "description": _join(
            _M("共 {:,} 页", count),
            "/Root → /Pages → /Kids",
            f"{box[0]:.0f} × {box[1]:.0f} pt" if box else "",
            _M("页面尺寸按 pt 计"),
        ),
        "container": True,
        "has_children": True,
        "child": ("pages", pages_ref, box),
    }


def _encryption_descriptor(doc: _Doc) -> dict:
    encrypt = doc.trailer.get("Encrypt")
    if encrypt is None:
        return _leaf(
            "encryption", _M("加密"), _M("未加密（trailer 没有 /Encrypt）")
        )
    value = doc.value(encrypt)
    fields = _dict_descriptors(doc, value) if isinstance(value, dict) else []
    return {
        "type": "encryption",
        "label": _M("加密"),
        "start": 0,
        "end": min(1, doc.size),
        "description": _join(
            _M("已加密（流数据不解码，仅显示原始字节）"),
            (
                _M("过滤器 ") + _preview_value(value.get("Filter"))
                if isinstance(value, dict) and value.get("Filter") is not None
                else ""
            ),
        ),
        "container": bool(fields),
        "has_children": bool(fields),
        "child": ("list", fields) if fields else None,
        "truncated": True,
    }


def _eof_descriptor(doc: _Doc) -> dict:
    index = doc.data.rfind(b"%%EOF")
    if index < 0:
        return _note("eof", _M("文件尾"), _M("未找到 %%EOF（文件可能被截断）"))
    return _leaf(
        "eof",
        _M("文件尾"),
        _join(
            _M("%%EOF 位于 {:,}", index),
            f"startxref={doc.startxref}" if doc.startxref is not None else "",
        ),
        index,
        min(index + 5, doc.size),
    )


def _iter_root(ctx: dict):
    doc: _Doc = ctx["doc"]
    data, size = ctx["data"], ctx["size"]
    yield _signature_descriptor(data, size)

    if doc.sections:
        for index, section in enumerate(doc.sections):
            yield _xref_descriptor(doc, index, section)
    else:
        yield _note(
            "xref", _M("交叉引用表"), _join(_M("未找到可用的交叉引用表"), *doc.notes)
        )

    yield _trailer_descriptor(doc)
    yield _objects_descriptor(doc)
    yield _objstms_descriptor(doc)
    yield _pages_descriptor(doc)
    yield _encryption_descriptor(doc)
    yield _eof_descriptor(doc)


# ---------------------------------------------------------------------------
# 子项分发与对外入口
# ---------------------------------------------------------------------------


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _iter_root(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    doc: _Doc = ctx["doc"]
    if kind == "list":
        return iter(child[1])
    if kind == "xref":
        return (_xref_row_descriptor(entry) for entry in child[1]["entries"])
    if kind == "objects":
        numbers = sorted(
            num for num, entry in doc.entries.items() if entry.get("type") == 1
        )
        return (_object_descriptor(doc, doc.entries[num]) for num in numbers)
    if kind == "object":
        return _object_children(doc, child[1])
    if kind == "objstms":
        return (_objstm_descriptor(doc, num) for num in _objstm_numbers(doc))
    if kind == "objstm":
        return _objstm_children(doc, child[1])
    if kind == "pages":
        return iter(
            _pages_children(
                doc,
                child[1],
                child[2] if len(child) > 2 else None,
                child[3] if len(child) > 3 else 0,
            )
        )
    if kind == "page":
        node = child[1]
        return iter(_dict_descriptors(doc, node))
    if kind == "dict":
        return iter(_dict_descriptors(doc, child[1]))
    if kind == "info":
        return iter(_info_items(doc, child[1]))
    if kind == "array":
        return (
            _field_descriptor(doc, f"[{position}]", item)
            for position, item in enumerate(child[1][:MAX_ARRAY_ITEMS])
        )
    if kind == "ref":
        target = doc.value(child[1])
        if isinstance(target, dict):
            return iter(_dict_descriptors(doc, target))
        if isinstance(target, list):
            return (
                _field_descriptor(doc, f"[{position}]", item)
                for position, item in enumerate(target[:MAX_ARRAY_ITEMS])
            )
        return iter((_leaf("field", _M("值"), _preview_value(target)),))
    return iter(())


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < len(SIGNATURE) or SIGNATURE not in bytes(
        data[: min(size, SIGNATURE_WINDOW)]
    ):
        raise PdfStructureError(_M("不是有效的 PDF 文件（文件头签名不符）"))
    ctx = {"data": data, "size": size, "deadline": deadline}
    ctx["doc"] = _Doc(data, size)
    return ctx


def _root_descriptor(ctx: dict, size: int) -> dict:
    header = bytes(ctx["data"][:8]).decode("latin-1", "replace").strip()
    return {
        "type": "pdf",
        "label": "PDF",
        "start": 0,
        "end": size,
        "description": _join(header, _M("按需展开"), _M("大块流数据在节点框查看")),
        "container": True,
        "has_children": True,
    }


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）PDF 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=PdfStructureError,
        format="pdf",
        references=PDF_REFERENCES,
        empty_message=_M("文件为空，无法解析 PDF 结构"),
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
        value_supported=False,
    )


def probe(path: Path) -> dict:
    """轻量探测：是否加密与 /Info 标题（不依赖渲染组件，异常一律按默认值）。"""
    result = {"encrypted": False, "title": ""}
    try:
        size = path.stat().st_size
        if size < len(SIGNATURE):
            return result
        with bytes_view.mapped(path) as data:
            if SIGNATURE not in bytes(data[: min(size, SIGNATURE_WINDOW)]):
                return result
            doc = _Doc(data, size)
            result["encrypted"] = doc.encrypted
            info = doc.value(doc.trailer.get("Info"))
            if isinstance(info, dict):
                title = info.get("Title")
                if isinstance(title, bytes):
                    result["title"] = _decode_text_string(title)
                elif isinstance(title, PdfName):
                    result["title"] = str(title)[:200]
    except Exception:  # noqa: BLE001 - 探测失败按未加密/无标题处理
        pass
    return result
