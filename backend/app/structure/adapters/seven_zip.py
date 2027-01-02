"""7z 结构适配器：按官方格式说明解析签名头、打包流、文件夹与文件条目。

7z 的布局是「签名头 + 打包流区 + 头部」：签名头的 32 字节里给出下一头部相对
打包流区起点的偏移与长度；头部要么是普通头（``kHeader``），要么是被压缩过的
头（``kEncodedHeader``，绝大多数真实压缩包都用这一种，头部本身就是一个 LZMA
流）。适配器把两种都还原成同一套结构：Pack Info（打包流）、Coders Info（文件夹
与编码器）、SubStreams Info（子流大小与 CRC）、Files Info（名称 / 时间 / 属性）。

事实来源（7-Zip 官方）：

- 结构、属性 ID、UINT64 的变长编码、Digests / PackInfo / Folder / Coders Info /
  SubStreams Info / FilesInfo 的字段顺序：7-Zip 官方源码文档 ``DOC/7zFormat.txt``
  （https://github.com/ip7z/7zip/blob/main/DOC/7zFormat.txt）；
- 方法 ID（``00`` 复制、``03`` Delta、``04`` BCJ、``21`` LZMA2、``030101`` LZMA 等）
  取自 7-Zip 源码里各编解码器注册的 ID 常量。

层级：

- 根 → 签名 + 起始头 + 压缩数据区 + 文件夹 + 文件条目 + 头部；
- 压缩数据区 → 每条打包流一个数据节点（树里只给区间，Hex 走节点框）；
- 文件夹 → 编码器链、绑定对、打包流索引、解压后大小与 CRC、子流切分；
- 文件条目 → 名称 / 大小 / CRC / 时间 / 属性 + 数据节点；单编码器且编码器是
  复制、LZMA 或 LZMA2 的条目可以按需解压（多编码器与过滤器链只给结构）。

容错与预算：

- 头部解析全程走带边界的游标，越界只给「头部结构损坏」的可读节点，不抛原生
  异常；解压后的头部上限 8 MB、文件与文件夹数量各上限 20 万；
- 解压时输入上限 8 MB、输出由调用方给出（文本预览 256 KB / 结构 4 MB / 图片
  8 MB），LZMA 字典上限 64 MB，绝不按头部声明的大小一次性分配内存；
- 头部被压缩时，文件夹与文件条目的偏移不对应文件字节（它们住在解压后的头部
  里），这些节点的偏移与长度一律给 0，并在描述里写明；打包流的偏移仍是文件里
  的真实偏移。
"""

from __future__ import annotations

import datetime
import lzma
from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    join_text as _join,
    u32le as _read_u32,
    u64le as _read_u64,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "7z 签名（6 字节）": "7z signature (6 bytes)",
    "格式版本 {}.{}": "Format version {}.{}",
    "不是有效的 7z 文件（文件头签名不符）": (
        "Not a valid 7z file (header signature mismatch)"
    ),
    "文件为空，无法解析 7z 结构": "File is empty; 7z structure cannot be parsed",
    "起始头 CRC32": "Start header CRC32",
    "下一头部偏移": "Next header offset",
    "下一头部大小": "Next header size",
    "下一头部 CRC32": "Next header CRC32",
    "起始头": "Start header",
    "头部": "Header",
    "压缩的头部": "Encoded header",
    "解压后的头部": "Decoded header",
    "头部经 {} 压缩存放，解压后 {:,} B": (
        "Header is stored {} compressed, {:,} B after decoding"
    ),
    "头部未压缩，{:,} B": "Header is stored uncompressed, {:,} B",
    "头部结构损坏（{}）": "Header structure is corrupt ({})",
    "解压后的头部 {:,} B 超过上限（{} MB）": (
        "Decoded header ({:,} B) exceeds the limit ({} MB)"
    ),
    "文件数 {:,} 超过上限（{:,}）": "File count {:,} exceeds the limit ({:,})",
    "文件夹数 {:,} 超过上限（{:,}）": (
        "Folder count {:,} exceeds the limit ({:,})"
    ),
    "压缩数据区": "Packed streams",
    "打包流 {}": "Packed stream {}",
    "{} 条流，共 {:,} B": "{} packed stream(s), {:,} B in total",
    "文件夹": "Folders",
    "文件夹 {}": "Folder {}",
    "编码器 {}": "Coder {}",
    "{} 个编码器": "Coder count: {}",
    "解压后 {:,} B": "{:,} B unpacked",
    "子流 {}": "Substream {}",
    "文件条目": "Files",
    "（无名条目）": "(unnamed entry)",
    "目录": "Directory",
    "空文件": "Empty file",
    "反文件": "Anti file",
    "名称": "Name",
    "大小": "Size",
    "CRC": "CRC",
    "修改时间": "Modified time",
    "创建时间": "Created time",
    "访问时间": "Accessed time",
    "属性": "Attributes",
    "数据": "Data",
    "压缩数据 {:,} B": "Packed data {:,} B",
    "数据由所在文件夹的压缩流提供": (
        "Data comes from the packed stream of its folder"
    ),
    "与同文件夹内其余条目共享压缩数据": (
        "Packed data is shared with the other entries of the same folder"
    ),
    "暂不支持解压（多编码器或过滤器链）": (
        "Extraction is not supported for coder chains here"
    ),
    "暂不支持解压（编码器 {}）": "Extraction is not supported for coder {}",
    "压缩数据 {:,} B 超过解压上限": (
        "Packed data {:,} B exceeds the extraction limit"
    ),
    "解压失败（数据损坏或参数不支持）": (
        "Extraction failed (corrupt data or unsupported parameters)"
    ),
    "解压预算不足，未取到该条目的数据": (
        "The decode budget is too small to reach this entry"
    ),
    "条目已加密，无法解压": "Entry is encrypted and cannot be extracted",
    "未定义": "Undefined",
    "方法 ID": "Method ID",
    "编码器属性": "Coder properties",
    "输入流": "In streams",
    "输出流": "Out streams",
    "绑定对": "Bind pairs",
    "打包流索引": "Packed stream indices",
    "解压后大小": "Unpacked size",
    "文件夹 CRC": "Folder CRC",
    "子流数": "Substreams",
    "偏移": "Offset",
    "编号": "Index",
    "复制（无压缩）": "Copy (no compression)",
    "下一头部偏移/大小越界，文件可能被截断": (
        "Next header offset/size is out of range; the file may be truncated"
    ),
    "偏移不对应文件字节（位于压缩的头部里）": (
        "Offsets do not map to file bytes (they live in the compressed header)"
    ),
    "头部 @{:,}": "Header at {:,}",
    "打包流偏移": "Pack position",
    "{} 个文件夹": "Folder count: {}",
    "{} 个文件": "File count: {}",
})

SEVEN_ZIP_REFERENCES = (
    StructureReference(
        label="7z 格式说明（7-Zip 官方源码文档）",
        label_en="7z format description (7-Zip source documentation)",
        url="https://github.com/ip7z/7zip/blob/main/DOC/7zFormat.txt",
    ),
    StructureReference(
        label="7-Zip 官方站点",
        label_en="7-Zip official site",
        url="https://www.7-zip.org/7z.html",
    ),
)

SIGNATURE = b"7z\xbc\xaf\x27\x1c"
SIGNATURES = (SIGNATURE,)

# 签名头定长 32 字节（6 字节签名 + 2 字节版本 + 4 字节 CRC + 20 字节起始头）
SIGNATURE_HEADER_SIZE = 32
START_HEADER_SIZE = 20

# 属性 ID（7zFormat.txt Property IDs）
K_END = 0x00
K_HEADER = 0x01
K_ARCHIVE_PROPERTIES = 0x02
K_ADDITIONAL_STREAMS = 0x03
K_MAIN_STREAMS = 0x04
K_FILES_INFO = 0x05
K_PACK_INFO = 0x06
K_UNPACK_INFO = 0x07
K_SUBSTREAMS_INFO = 0x08
K_SIZE = 0x09
K_CRC = 0x0A
K_FOLDER = 0x0B
K_CODERS_UNPACK_SIZE = 0x0C
K_NUM_UNPACK_STREAM = 0x0D
K_EMPTY_STREAM = 0x0E
K_EMPTY_FILE = 0x0F
K_ANTI = 0x10
K_NAME = 0x11
K_CTIME = 0x12
K_ATIME = 0x13
K_MTIME = 0x14
K_WIN_ATTRIBUTES = 0x15
K_COMMENT = 0x16
K_ENCODED_HEADER = 0x17
K_START_POS = 0x18
K_DUMMY = 0x19

# 编码器方法 ID（7-Zip 官方 DOC/Methods.txt 的 ID 表）
CODEC_COPY = 0x00
CODEC_DELTA = 0x03
CODEC_BCJ = 0x04
CODEC_PPC = 0x05
CODEC_IA64 = 0x06
CODEC_ARM = 0x07
CODEC_ARMT = 0x08
CODEC_SPARC = 0x09
CODEC_ARM64 = 0x0A
CODEC_RISCV = 0x0B
CODEC_LZMA2 = 0x21
CODEC_LZMA = 0x030101
CODEC_BCJ7Z = 0x03030103
CODEC_BCJ2 = 0x0303011B
CODEC_ALPHA = 0x03030301
CODEC_PPMD = 0x030401
CODEC_DEFLATE = 0x040108
CODEC_DEFLATE64 = 0x040109
CODEC_BZIP2 = 0x040202
CODEC_ZSTD = 0x04015D
CODEC_AES7Z = 0x06F10701

_CODEC_NAMES: dict[int, object] = {
    CODEC_COPY: _M("复制（无压缩）"),
    CODEC_DELTA: "Delta",
    CODEC_BCJ: "BCJ",
    CODEC_PPC: "PPC",
    CODEC_IA64: "IA64",
    CODEC_ARM: "ARM",
    CODEC_ARMT: "ARMT",
    CODEC_SPARC: "SPARC",
    CODEC_ARM64: "ARM64",
    CODEC_RISCV: "RISCV",
    CODEC_LZMA2: "LZMA2",
    CODEC_LZMA: "LZMA",
    CODEC_BCJ7Z: "BCJ",
    CODEC_BCJ2: "BCJ2",
    CODEC_ALPHA: "Alpha",
    CODEC_PPMD: "PPMd",
    CODEC_DEFLATE: "Deflate",
    CODEC_DEFLATE64: "Deflate64",
    CODEC_BZIP2: "BZip2",
    CODEC_ZSTD: "ZSTD",
    CODEC_AES7Z: "7zAES（AES-256）",
}

# 可以安全解压的编码器（单编码器、单输出流、单打包流时）
_EXTRACTABLE = frozenset({CODEC_COPY, CODEC_LZMA, CODEC_LZMA2})

# 解压预算：输入 8 MB，解压后头部 8 MB，LZMA 字典上限 64 MB
MAX_INFLATE_INPUT = 8 * 1024 * 1024
MAX_HEADER_BYTES = 8 * 1024 * 1024
MAX_LZMA_DICT = 64 * 1024 * 1024
# 头部里声明出来的文件与文件夹数量上限
MAX_FILES = 200_000
MAX_FOLDERS = 200_000
MAX_CODERS_PER_FOLDER = 64


class SevenZipStructureError(LazyStructureError):
    """7z 结构无法解析（不是 7z、格式错误或路径不存在）。"""


class _ParseError(Exception):
    """头部结构越界或使用了不支持的形态（只在内部流转）。"""


def _hex_head(raw: bytes) -> str:
    return " ".join(f"{byte:02X}" for byte in raw)


def _codec_name(codec_id: int) -> object:
    name = _CODEC_NAMES.get(codec_id)
    if name is None:
        return f"0x{codec_id:X}"
    return name


def _field(data, label: object, pos: int, length: int, text: object) -> dict:
    return lazy_common.field_descriptor(data, label, pos, length, text)


def _virtual_field(label: object, text: object, length: int = 0) -> dict:
    """来自解压后头部的字段：没有文件内偏移，只给取值（Hex 不给参照地址）。"""
    return {
        "type": "field",
        "label": label,
        "start": 0,
        "end": 0,
        "description": _join(text, f"{length} B" if length else ""),
    }


def _unix_time_text(timestamp: int) -> str:
    """Windows FILETIME（100 ns，1601 起）→ UTC 文本；越界时退回原始数值。"""
    try:
        seconds = timestamp / 10_000_000 - 11_644_473_600
        stamp = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
    except (OverflowError, OSError, ValueError):
        return f"{timestamp}"
    return stamp.strftime("%Y-%m-%d %H:%M:%S UTC")


# ---------------------------------------------------------------------------
# 带边界的字节游标
# ---------------------------------------------------------------------------


class _Cursor:
    """在 ``[pos, end)`` 内读 7z 的数据类型，越界抛 ``_ParseError``。"""

    def __init__(self, data, pos: int, end: int):
        self.data = data
        self.pos = pos
        self.end = end

    def eof(self) -> bool:
        return self.pos >= self.end

    def byte(self) -> int:
        if self.pos + 1 > self.end:
            raise _ParseError("byte")
        value = self.data[self.pos]
        self.pos += 1
        return value

    def take(self, size: int) -> bytes:
        if size < 0 or self.pos + size > self.end:
            raise _ParseError(f"take {size}")
        raw = bytes(self.data[self.pos:self.pos + size])
        self.pos += size
        return raw

    def u32(self) -> int:
        self.take(4)
        return _read_u32(self.data, self.pos - 4)

    def u64(self) -> int:
        self.take(8)
        return _read_u64(self.data, self.pos - 8)

    def number(self) -> int:
        """7z 的 UINT64：首字节高位决定后续字节数（7zFormat.txt UINT64）。"""
        first = self.byte()
        mask = 0x80
        value = 0
        for index in range(8):
            if not first & mask:
                high = first & (mask - 1)
                return (high << (8 * index)) | int.from_bytes(
                    self.take(index), "little"
                )
            mask >>= 1
        return int.from_bytes(self.take(8), "little")

    def bits(self, count: int) -> list[bool]:
        """定长位图：高位在前（7z 的 BIT 序列）。"""
        result: list[bool] = []
        current = 0
        mask = 0
        for _ in range(count):
            if mask == 0:
                current = self.byte()
                mask = 0x80
            result.append(bool(current & mask))
            mask >>= 1
        return result


def _read_digests(cursor: _Cursor, count: int) -> list[int | None]:
    """Digests：先一个 AllAreDefined 字节，否则给位图，然后按定义顺序读 CRC32。"""
    defined: list[bool]
    if cursor.byte() != 0:
        defined = [True] * count
    else:
        defined = cursor.bits(count)
    digests: list[int | None] = [None] * count
    for index, flag in enumerate(defined):
        if flag:
            digests[index] = cursor.u32()
    return digests


# ---------------------------------------------------------------------------
# 头部解析
# ---------------------------------------------------------------------------


def _parse_folder(cursor: _Cursor) -> dict:
    """一个文件夹（Folder）：编码器链 + 绑定对 + 打包流索引。"""
    num_coders = cursor.number()
    if num_coders > MAX_CODERS_PER_FOLDER:
        raise _ParseError("coders")
    coders: list[dict] = []
    total_in = 0
    total_out = 0
    for _ in range(num_coders):
        flags = cursor.byte()
        id_size = flags & 0x0F
        complex_coder = bool(flags & 0x10)
        has_attributes = bool(flags & 0x20)
        codec_id = int.from_bytes(cursor.take(id_size), "big") if id_size else 0
        num_in = cursor.number() if complex_coder else 1
        num_out = cursor.number() if complex_coder else 1
        props = cursor.take(cursor.number()) if has_attributes else b""
        coders.append(
            {
                "id": codec_id,
                "num_in": num_in,
                "num_out": num_out,
                "props": props,
            }
        )
        total_in += num_in
        total_out += num_out

    bind_pairs = [
        (cursor.number(), cursor.number()) for _ in range(max(0, total_out - 1))
    ]
    num_packed = total_in - len(bind_pairs)
    if num_packed <= 0:
        raise _ParseError("packed streams")
    if num_packed == 1:
        packed_indices = [0]
    else:
        packed_indices = [cursor.number() for _ in range(num_packed)]
    return {
        "coders": coders,
        "bind_pairs": bind_pairs,
        "packed_indices": packed_indices,
        "num_out": total_out,
        "unpack_sizes": [],
        "crc": None,
        "num_substreams": 1,
        "substreams": [],
    }


def _parse_pack_info(cursor: _Cursor) -> dict:
    pack_pos = cursor.number()
    num_streams = cursor.number()
    if num_streams > MAX_FILES:
        raise _ParseError("pack streams")
    sizes: list[int] = []
    crcs: list[int | None] = []
    while True:
        nid = cursor.byte()
        if nid == K_END:
            break
        if nid == K_SIZE:
            sizes = [cursor.number() for _ in range(num_streams)]
        elif nid == K_CRC:
            crcs = _read_digests(cursor, num_streams)
        else:
            raise _ParseError(f"pack info {nid:#04x}")
    if len(sizes) != num_streams:
        raise _ParseError("pack sizes")
    if not crcs:
        crcs = [None] * num_streams
    return {"pack_pos": pack_pos, "sizes": sizes, "crcs": crcs}


def _parse_unpack_info(cursor: _Cursor) -> dict:
    if cursor.byte() != K_FOLDER:
        raise _ParseError("folder id")
    num_folders = cursor.number()
    if num_folders > MAX_FOLDERS:
        raise _ParseError("folders")
    external = cursor.byte()
    if external:
        raise _ParseError("external folders")
    folders = [_parse_folder(cursor) for _ in range(num_folders)]

    if cursor.byte() != K_CODERS_UNPACK_SIZE:
        raise _ParseError("unpack sizes id")
    for folder in folders:
        folder["unpack_sizes"] = [
            cursor.number() for _ in range(folder["num_out"])
        ]

    nid = cursor.byte()
    if nid == K_CRC:
        digests = _read_digests(cursor, num_folders)
        for folder, digest in zip(folders, digests):
            folder["crc"] = digest
        nid = cursor.byte()
    if nid != K_END:
        raise _ParseError("unpack info end")
    return {"folders": folders}


def _parse_substreams_info(cursor: _Cursor, folders: list[dict]) -> None:
    counts = [1] * len(folders)
    sizes: list[int] = []
    crcs: list[int | None] = []
    while True:
        nid = cursor.byte()
        if nid == K_END:
            break
        if nid == K_NUM_UNPACK_STREAM:
            counts = [cursor.number() for _ in folders]
        elif nid == K_SIZE:
            for count in counts:
                for _ in range(max(0, count - 1)):
                    sizes.append(cursor.number())
        elif nid == K_CRC:
            num_digests = sum(
                count
                for count, folder in zip(counts, folders)
                if count != 1 or folder["crc"] is None
            )
            crcs = _read_digests(cursor, num_digests)
        else:
            raise _ParseError(f"substreams {nid:#04x}")

    size_index = 0
    digest_index = 0
    for index, folder in enumerate(folders):
        count = counts[index]
        total = sum(folder["unpack_sizes"]) if folder["unpack_sizes"] else 0
        folder["num_substreams"] = count
        substreams: list[dict] = []
        consumed = 0
        for position in range(count):
            if position + 1 == count:
                size = max(0, total - consumed)
            else:
                size = sizes[size_index] if size_index < len(sizes) else 0
                size_index += 1
                consumed += size
            if count != 1 or folder["crc"] is None:
                crc = crcs[digest_index] if digest_index < len(crcs) else None
                digest_index += 1
            else:
                crc = folder["crc"]
            substreams.append({"size": size, "crc": crc})
        folder["substreams"] = substreams


def _parse_streams_info(cursor: _Cursor) -> dict:
    pack: dict | None = None
    folders: list[dict] = []
    while True:
        nid = cursor.byte()
        if nid == K_END:
            break
        if nid == K_PACK_INFO:
            pack = _parse_pack_info(cursor)
        elif nid == K_UNPACK_INFO:
            folders = _parse_unpack_info(cursor)["folders"]
        elif nid == K_SUBSTREAMS_INFO:
            if not folders:
                raise _ParseError("substreams before folders")
            _parse_substreams_info(cursor, folders)
        else:
            raise _ParseError(f"streams {nid:#04x}")
    # 没有 kSubStreamsInfo 时，每个文件夹按「1 个子流、大小等于文件夹大小」处理
    for folder in folders:
        if not folder["substreams"]:
            total = sum(folder["unpack_sizes"]) if folder["unpack_sizes"] else 0
            folder["num_substreams"] = 1
            folder["substreams"] = [{"size": total, "crc": folder["crc"]}]
    return {"pack": pack, "folders": folders}


def _parse_files_info(cursor: _Cursor, folders: list[dict]) -> list[dict]:
    """FilesInfo：名称 / 空流 / 时间 / 属性，并算出每个文件占用的子流。"""
    num_files = cursor.number()
    if num_files > MAX_FILES:
        raise _ParseError("files")

    empty_stream: list[bool] = [False] * num_files
    empty_file: list[bool] = []
    anti: list[bool] = []
    names: list[str] = []
    times: dict[str, list[int | None]] = {
        "ctime": [None] * num_files,
        "atime": [None] * num_files,
        "mtime": [None] * num_files,
    }
    attributes: list[int | None] = [None] * num_files

    while True:
        prop = cursor.byte()
        if prop == K_END:
            break
        size = cursor.number()
        start = cursor.pos
        if prop == K_EMPTY_STREAM:
            empty_stream = cursor.bits(num_files)
            empty_file = [False] * sum(empty_stream)
            anti = [False] * sum(empty_stream)
        elif prop == K_EMPTY_FILE:
            empty_file = cursor.bits(sum(empty_stream))
        elif prop == K_ANTI:
            anti = cursor.bits(sum(empty_stream))
        elif prop == K_NAME:
            external = cursor.byte()
            if external:
                raise _ParseError("external names")
            names = []
            for _ in range(num_files):
                chars: list[str] = []
                while True:
                    low = cursor.byte()
                    if low == 0:
                        high = cursor.byte()
                        if high == 0:
                            break
                        chars.append(chr(high << 8 | low))
                    else:
                        high = cursor.byte()
                        chars.append(chr(high << 8 | low))
                names.append("".join(chars))
        elif prop in (K_CTIME, K_ATIME, K_MTIME):
            key = {K_CTIME: "ctime", K_ATIME: "atime", K_MTIME: "mtime"}[prop]
            defined: list[bool]
            if cursor.byte() != 0:
                defined = [True] * num_files
            else:
                defined = cursor.bits(num_files)
            external = cursor.byte()
            if external:
                raise _ParseError("external times")
            values = times[key]
            for index, flag in enumerate(defined):
                if flag:
                    values[index] = cursor.u64()
        elif prop == K_WIN_ATTRIBUTES:
            defined = [True] * num_files if cursor.byte() != 0 else cursor.bits(num_files)
            external = cursor.byte()
            if external:
                raise _ParseError("external attributes")
            for index, flag in enumerate(defined):
                if flag:
                    attributes[index] = cursor.u32()
        # 其余属性（注释、开始位置等）按声明大小整段跳过
        cursor.pos = min(start + size, cursor.end)

    if len(names) < num_files:
        names += [""] * (num_files - len(names))

    # 有数据流的文件按顺序占用子流：folder0 的子流 → folder1 的子流 …
    stream_index = 0
    files: list[dict] = []
    empty_position = 0
    for index in range(num_files):
        has_stream = not empty_stream[index]
        is_dir = False
        is_anti = False
        if not has_stream:
            is_dir = not (empty_file[empty_position] if empty_position < len(empty_file) else False)
            is_anti = anti[empty_position] if empty_position < len(anti) else False
            empty_position += 1
        files.append(
            {
                "index": index,
                "name": names[index],
                "has_stream": has_stream,
                "is_dir": is_dir and not is_anti,
                "is_anti": is_anti,
                "size": None,
                "crc": None,
                "ctime": times["ctime"][index],
                "atime": times["atime"][index],
                "mtime": times["mtime"][index],
                "attributes": attributes[index],
                "folder": None,
                "substream": None,
                "start": None,
            }
        )
        if has_stream:
            file = files[-1]
            file["folder"], file["substream"], file["start"] = _locate_stream(
                folders, stream_index
            )
            stream_index += 1
            if file["folder"] is not None:
                folder = folders[file["folder"]]
                substream = folder["substreams"][file["substream"]]
                file["size"] = substream["size"]
                file["crc"] = substream["crc"]
    return files


def _locate_stream(folders: list[dict], stream_index: int):
    """第 N 个子流落在哪个文件夹的第几个子流，以及它在文件夹里的偏移。"""
    remaining = stream_index
    for folder_index, folder in enumerate(folders):
        count = folder["num_substreams"]
        if remaining < count:
            offset = sum(
                substream["size"] for substream in folder["substreams"][:remaining]
            )
            return folder_index, remaining, offset
        remaining -= count
    return None, None, None


def _parse_header(data, start: int, end: int) -> dict:
    """解析（可能是编码头的）头部，返回 pack / folders / files 与编码信息。"""
    cursor = _Cursor(data, start, end)
    first = cursor.byte()
    if first == K_ENCODED_HEADER:
        streams = _parse_streams_info(cursor)
        cursor.pos = max(cursor.pos, cursor.end)
        return {"encoded": streams, "pack": None, "folders": [], "files": []}
    if first != K_HEADER:
        raise _ParseError(f"header id {first:#04x}")

    result = {"encoded": None, "pack": None, "folders": [], "files": []}
    while True:
        nid = cursor.byte()
        if nid == K_END:
            break
        if nid == K_ARCHIVE_PROPERTIES:
            while True:
                prop = cursor.byte()
                if prop == K_END:
                    break
                cursor.take(cursor.number())
        elif nid == K_ADDITIONAL_STREAMS:
            # 附加流（例如某些工具存的补充数据）只跳过，不参与文件条目映射
            extra = _parse_streams_info(cursor)
            extra["kind"] = "additional"
        elif nid == K_MAIN_STREAMS:
            streams = _parse_streams_info(cursor)
            result["pack"] = streams["pack"]
            result["folders"] = streams["folders"]
        elif nid == K_FILES_INFO:
            result["files"] = _parse_files_info(cursor, result["folders"])
        else:
            raise _ParseError(f"header {nid:#04x}")
    return result


# ---------------------------------------------------------------------------
# 头部解码与整体上下文
# ---------------------------------------------------------------------------


def _decode_coder(data, codec: dict, start: int, end: int, limit: int) -> bytes:
    """单编码器解压：复制 / LZMA / LZMA2，输出夹在 limit 内。"""
    codec_id = codec["id"]
    raw = bytes(data[start:end])
    if codec_id == CODEC_COPY:
        return raw[:limit]
    if not raw:
        return b""
    try:
        if codec_id == CODEC_LZMA:
            props = codec["props"]
            if len(props) < 5:
                raise ValueError("lzma props")
            first = props[0]
            dict_size = int.from_bytes(props[1:5], "little")
            filters = [
                {
                    "id": lzma.FILTER_LZMA1,
                    "lc": first % 9,
                    "lp": (first // 9) % 5,
                    "pb": first // 45,
                    "dict_size": max(4096, min(dict_size, MAX_LZMA_DICT)),
                }
            ]
        elif codec_id == CODEC_LZMA2:
            props = codec["props"]
            if not props:
                raise ValueError("lzma2 props")
            value = props[0]
            if value > 40:
                raise ValueError("lzma2 dict")
            dict_size = (
                0xFFFFFFFF
                if value == 40
                else (2 | (value & 1)) << (value // 2 + 11)
            )
            filters = [
                {
                    "id": lzma.FILTER_LZMA2,
                    "dict_size": max(4096, min(dict_size, MAX_LZMA_DICT)),
                }
            ]
        else:
            raise ValueError("codec")
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
        return decoder.decompress(raw, max_length=limit)
    except (lzma.LZMAError, ValueError, EOFError):
        raise


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < SIGNATURE_HEADER_SIZE or bytes(data[0:6]) != SIGNATURE:
        raise SevenZipStructureError(_M("不是有效的 7z 文件（文件头签名不符）"))

    start_crc = _read_u32(data, 8)
    next_offset = _read_u64(data, 12)
    next_size = _read_u64(data, 20)
    next_crc = _read_u32(data, 28)
    ctx: dict = {
        "data": data,
        "size": size,
        "deadline": deadline,
        "version": (data[6], data[7]),
        "start_crc": start_crc,
        "next_offset": next_offset,
        "next_size": next_size,
        "next_crc": next_crc,
        "header_start": SIGNATURE_HEADER_SIZE + next_offset,
        "error": "",
        "pack": None,
        "folders": [],
        "files": [],
        "encoded": None,
        "decoded_header": None,
    }
    header_start = ctx["header_start"]
    header_end = header_start + next_size
    if next_size == 0:
        # 空压缩包：NextHeaderSize 为 0，没有文件条目
        return ctx
    if header_start > size or header_end > size:
        ctx["error"] = _M("下一头部偏移/大小越界，文件可能被截断")
        return ctx

    try:
        parsed = _parse_header(data, header_start, header_end)
    except _ParseError as exc:
        ctx["error"] = _M("头部结构损坏（{}）", str(exc))
        return ctx

    if parsed["encoded"] is not None:
        ctx["encoded"] = parsed["encoded"]
        decoded, error = _decode_header(data, parsed["encoded"])
        if error:
            ctx["error"] = error
            return ctx
        ctx["decoded_header"] = decoded
        try:
            parsed = _parse_header(decoded, 0, len(decoded))
        except _ParseError as exc:
            ctx["error"] = _M("头部结构损坏（{}）", str(exc))
            return ctx

    ctx["pack"] = parsed["pack"]
    ctx["folders"] = parsed["folders"]
    ctx["files"] = parsed["files"]
    return ctx


def _decode_header(data, streams: dict) -> tuple[bytes, object]:
    """还原被压缩的头部：单编码器、单文件夹、单打包流时才解，输出有上限。"""
    folders = streams["folders"]
    pack = streams["pack"]
    if not folders or pack is None:
        return b"", _M("头部结构损坏（{}）", "encoded header without streams")
    folder = folders[0]
    if len(folders) != 1 or len(folder["coders"]) != 1:
        return b"", _M("暂不支持解压（多编码器或过滤器链）")
    codec = folder["coders"][0]
    if codec["id"] not in _EXTRACTABLE:
        return b"", _M("暂不支持解压（编码器 {}）", _codec_name(codec["id"]))
    if len(pack["sizes"]) != 1:
        return b"", _M("暂不支持解压（多编码器或过滤器链）")
    unpack_size = sum(folder["unpack_sizes"])
    if unpack_size > MAX_HEADER_BYTES:
        return b"", _M(
            "解压后的头部 {:,} B 超过上限（{} MB）",
            unpack_size,
            MAX_HEADER_BYTES // (1024 * 1024),
        )
    start = SIGNATURE_HEADER_SIZE + pack["pack_pos"]
    end = min(start + pack["sizes"][0], len(data), start + MAX_INFLATE_INPUT)
    limit = min(unpack_size, MAX_HEADER_BYTES)
    try:
        decoded = _decode_coder(data, codec, start, end, limit)
    except (lzma.LZMAError, ValueError, EOFError):
        return b"", _M("解压失败（数据损坏或参数不支持）")
    return decoded, ""


# ---------------------------------------------------------------------------
# 节点描述
# ---------------------------------------------------------------------------


def _signature_descriptor(ctx: dict) -> dict:
    major, minor = ctx["version"]
    return {
        "type": "signature",
        "label": "Signature",
        "start": 0,
        "end": 6,
        "description": _join(
            _hex_head(bytes(ctx["data"][0:6])),
            _M("7z 签名（6 字节）"),
            _M("格式版本 {}.{}", major, minor),
        ),
        "value": ("hex", 0, 6),
    }


def _start_header_descriptor(ctx: dict) -> dict:
    data = ctx["data"]
    fields = [
        _field(data, _M("起始头 CRC32"), 8, 4, f"0x{ctx['start_crc']:08X}"),
        _field(data, _M("下一头部偏移"), 12, 8, f"{ctx['next_offset']:,}"),
        _field(data, _M("下一头部大小"), 20, 8, f"{ctx['next_size']:,} B"),
        _field(data, _M("下一头部 CRC32"), 28, 4, f"0x{ctx['next_crc']:08X}"),
    ]
    return {
        "type": "header",
        "label": _M("起始头"),
        "start": 8,
        "end": SIGNATURE_HEADER_SIZE,
        "description": _M("头部 @{:,}", ctx["header_start"]),
        "container": True,
        "has_children": True,
        "child": ("fields", fields),
    }


def _pack_descriptor(ctx: dict) -> dict | None:
    pack = ctx["pack"]
    if pack is None or not pack["sizes"]:
        return None
    total = sum(pack["sizes"])
    start = SIGNATURE_HEADER_SIZE + pack["pack_pos"]
    end = start + total
    children = []
    cursor = start
    for index, size in enumerate(pack["sizes"]):
        crc = pack["crcs"][index] if index < len(pack["crcs"]) else None
        children.append(
            {
                "type": "stream",
                "label": _M("打包流 {}", index),
                "start": cursor,
                "end": cursor + size,
                "description": _join(
                    f"{size:,} B",
                    f"CRC {crc:08X}" if crc is not None else "",
                ),
                "value": ("hex", cursor, min(cursor + size, end)),
            }
        )
        cursor += size
    truncated = end > ctx["size"]
    return {
        "type": "streams",
        "label": _M("压缩数据区"),
        "start": start,
        "end": min(end, ctx["size"]),
        "description": _join(
            _M("{} 条流，共 {:,} B", len(pack["sizes"]), total),
            _M("下一头部偏移/大小越界，文件可能被截断") if truncated else "",
        ),
        "container": True,
        "has_children": True,
        "truncated": truncated,
        "child": ("pack-streams", children),
    }


def _coder_fields(ctx: dict, folder: dict) -> list[dict]:
    """文件夹的编码器链、绑定对与打包流索引（都来自头部，没有独立文件偏移）。"""
    items: list[dict] = []
    for index, coder in enumerate(folder["coders"]):
        text = _join(
            _codec_name(coder["id"]),
            f"ID 0x{coder['id']:X}",
            f"{coder['num_in']}→{coder['num_out']}",
            _hex_head(coder["props"]) if coder["props"] else "",
        )
        items.append(_virtual_field(_M("编码器 {}", index), text, len(coder["props"])))
    if folder["bind_pairs"]:
        pairs = ", ".join(f"{inp}→{out}" for inp, out in folder["bind_pairs"])
        items.append(_virtual_field(_M("绑定对"), pairs))
    items.append(
        _virtual_field(
            _M("打包流索引"), ", ".join(str(i) for i in folder["packed_indices"])
        )
    )
    for size in folder["unpack_sizes"]:
        items.append(_virtual_field(_M("解压后大小"), f"{size:,} B"))
    if folder["crc"] is not None:
        items.append(_virtual_field(_M("文件夹 CRC"), f"0x{folder['crc']:08X}"))
    return items


def _folder_descriptor(ctx: dict, index: int, folder: dict, virtual: bool) -> dict:
    unpack_size = sum(folder["unpack_sizes"]) if folder["unpack_sizes"] else 0
    packed_size = sum(
        ctx["pack"]["sizes"][i]
        for i in folder["packed_indices"]
        if ctx["pack"] and i < len(ctx["pack"]["sizes"])
    )
    return {
        "type": "folder",
        "label": _M("文件夹 {}", index),
        "start": 0,
        "end": 0,
        "description": _join(
            _M("{} 个编码器", len(folder["coders"])),
            _M("解压后 {:,} B", unpack_size),
            f"{packed_size:,} B",
            f"CRC {folder['crc']:08X}" if folder["crc"] is not None else "",
            _M("子流 {}", folder["num_substreams"]),
            _M("偏移不对应文件字节（位于压缩的头部里）") if virtual else "",
        ),
        "container": True,
        "has_children": True,
        "child": ("folder", (index, folder, virtual)),
    }


def _folder_children(ctx: dict, child):
    index, folder, virtual = child
    items = _coder_fields(ctx, folder)
    for position, substream in enumerate(folder["substreams"]):
        items.append(
            _virtual_field(
                _M("子流 {}", position),
                _join(
                    f"{substream['size']:,} B",
                    f"CRC {substream['crc']:08X}"
                    if substream["crc"] is not None
                    else "",
                ),
            )
        )
    return iter(items)


def _archive_meta(ctx: dict, file: dict) -> dict | None:
    """可解压条目的元信息：单编码器（复制 / LZMA / LZMA2）、单打包流。"""
    if not file["has_stream"] or file["folder"] is None:
        return None
    folder = ctx["folders"][file["folder"]]
    pack = ctx["pack"]
    if pack is None or len(folder["coders"]) != 1:
        return None
    codec = folder["coders"][0]
    if codec["id"] == CODEC_AES7Z:
        return None
    if len(folder["packed_indices"]) != 1:
        return None
    if codec["id"] not in _EXTRACTABLE:
        return None
    packed_index = folder["packed_indices"][0]
    if packed_index >= len(pack["sizes"]):
        return None
    start = SIGNATURE_HEADER_SIZE + pack["pack_pos"] + sum(
        pack["sizes"][:packed_index]
    )
    return {
        "format": "7z",
        "codec": {"id": codec["id"], "props": codec["props"]},
        "start": file["start"] or 0,
        "pack_start": start,
        "pack_end": start + pack["sizes"][packed_index],
        "unpack_size": sum(folder["unpack_sizes"]),
        "declared": file["size"],
        "crc": file["crc"],
    }


def _file_descriptor(ctx: dict, file: dict, virtual: bool) -> dict:
    parts: list[object] = []
    if file["is_dir"]:
        parts.append(_M("目录"))
    elif file["is_anti"]:
        parts.append(_M("反文件"))
    elif not file["has_stream"]:
        parts.append(_M("空文件"))
    if file["size"] is not None:
        parts.append(f"{file['size']:,} B")
    if file["crc"] is not None:
        parts.append(f"CRC {file['crc']:08X}")
    if file["mtime"]:
        parts.append(_unix_time_text(file["mtime"]))
    if file["attributes"] is not None:
        parts.append(f"0x{file['attributes']:08X}")
    if file["folder"] is not None:
        parts.append(_M("文件夹 {}", file["folder"]))
    expandable = file["has_stream"] and not file["is_dir"]
    return {
        "type": "folder" if file["is_dir"] else "entry",
        "label": file["name"] or _M("（无名条目）"),
        "start": 0,
        "end": 0,
        "description": _join(*parts),
        "container": expandable,
        "has_children": expandable,
        "child": ("file", (file, virtual)) if expandable else None,
    }


def _folder_pack_range(ctx: dict, folder: dict) -> tuple[int, int] | None:
    """文件夹唯一打包流在文件里的绝对区间（多编码器的文件夹不止一条流）。"""
    pack = ctx["pack"]
    if pack is None or len(folder["packed_indices"]) != 1:
        return None
    index = folder["packed_indices"][0]
    if index >= len(pack["sizes"]):
        return None
    start = SIGNATURE_HEADER_SIZE + pack["pack_pos"] + sum(pack["sizes"][:index])
    return start, start + pack["sizes"][index]


def _file_children(ctx: dict, child):
    file, virtual = child
    items: list[dict] = [
        _virtual_field(_M("名称"), f'"{file["name"]}"', len(file["name"]))
    ]
    if file["size"] is not None:
        items.append(_virtual_field(_M("大小"), f"{file['size']:,} B"))
    if file["crc"] is not None:
        items.append(_virtual_field(_M("CRC"), f"0x{file['crc']:08X}"))
    for key, label in (
        ("mtime", _M("修改时间")),
        ("ctime", _M("创建时间")),
        ("atime", _M("访问时间")),
    ):
        if file[key]:
            items.append(_virtual_field(label, _unix_time_text(file[key])))
    if file["attributes"] is not None:
        items.append(_virtual_field(_M("属性"), f"0x{file['attributes']:08X}"))

    meta: dict = {"name": file["name"]}
    archive = _archive_meta(ctx, file)
    note: object = ""
    if archive is not None:
        meta["archive"] = archive
        preview, mime = lazy_common.declared_preview(file["name"])
        if preview:
            meta["preview"] = preview
            meta["mime"] = mime
    elif file["folder"] is not None:
        folder = ctx["folders"][file["folder"]]
        if any(coder["id"] == CODEC_AES7Z for coder in folder["coders"]):
            note = _M("条目已加密，无法解压")
        elif len(folder["coders"]) != 1:
            note = _M("暂不支持解压（多编码器或过滤器链）")
        elif folder["coders"][0]["id"] not in _EXTRACTABLE:
            note = _M(
                "暂不支持解压（编码器 {}）", _codec_name(folder["coders"][0]["id"])
            )
        else:
            note = _M("暂不支持解压（多编码器或过滤器链）")

    packed = 0
    folder = None
    span = (0, 0)
    if file["folder"] is not None:
        folder = ctx["folders"][file["folder"]]
        pack_range = _folder_pack_range(ctx, folder)
        if pack_range is not None:
            span = pack_range
            packed = pack_range[1] - pack_range[0]
    items.append(
        {
            "type": "data",
            "label": _M("数据"),
            "start": span[0],
            "end": span[1],
            "description": _join(
                lazy_common.data_text(packed, _M("压缩数据 {:,} B", packed)),
                note,
                _M("与同文件夹内其余条目共享压缩数据")
                if folder is not None and folder["num_substreams"] > 1
                else "",
            ),
            "data": meta,
        }
    )
    return iter(items)


def _header_descriptor(ctx: dict) -> dict | None:
    if ctx["next_size"] == 0:
        return None
    start = ctx["header_start"]
    end = min(start + ctx["next_size"], ctx["size"])
    encoded = ctx["encoded"]
    decoded = ctx["decoded_header"]
    if encoded is None:
        return {
            "type": "header",
            "label": _M("头部"),
            "start": start,
            "end": end,
            "description": _join(
                _M("头部未压缩，{:,} B", ctx["next_size"]),
                f"CRC 0x{ctx['next_crc']:08X}",
                ctx["error"],
            ),
            "truncated": bool(ctx["error"]),
            "value": ("hex", start, min(end, start + 1024)),
        }

    folder = encoded["folders"][0] if encoded["folders"] else None
    codec = folder["coders"][0] if folder and folder["coders"] else None
    fields: list[dict] = []
    if encoded["pack"] is not None:
        pack = encoded["pack"]
        fields.append(_virtual_field(_M("打包流索引"), f"{len(pack['sizes'])}"))
        fields.append(_virtual_field(_M("打包流偏移"), f"{pack['pack_pos']:,}"))
    if codec is not None:
        fields.append(
            _virtual_field(
                _M("方法 ID"),
                _join(
                    _codec_name(codec["id"]),
                    f"0x{codec['id']:X}",
                    _hex_head(codec["props"]) if codec["props"] else "",
                ),
            )
        )
    if folder is not None:
        fields.append(
            _virtual_field(
                _M("解压后大小"),
                f"{sum(folder['unpack_sizes']):,} B",
            )
        )
    if decoded is not None:
        fields.append(
            {
                "type": "record",
                "label": _M("解压后的头部"),
                "start": 0,
                "end": 0,
                "description": _M(
                    "头部经 {} 压缩存放，解压后 {:,} B",
                    _codec_name(codec["id"]) if codec else "?",
                    len(decoded),
                ),
            }
        )
    return {
        "type": "header",
        "label": _M("压缩的头部"),
        "start": start,
        "end": end,
        "description": _join(
            _M(
                "头部经 {} 压缩存放，解压后 {:,} B",
                _codec_name(codec["id"]) if codec else "?",
                len(decoded or b""),
            ),
            f"CRC 0x{ctx['next_crc']:08X}",
            ctx["error"],
        ),
        "container": bool(fields),
        "has_children": bool(fields),
        "truncated": bool(ctx["error"]),
        "child": ("fields", fields) if fields else None,
    }


def _error_descriptor(ctx: dict) -> dict:
    start = min(ctx["header_start"], ctx["size"])
    return {
        "type": "record",
        "label": _M("头部"),
        "start": start,
        "end": ctx["size"],
        "description": ctx["error"],
        "truncated": True,
        "value": ("hex", start, min(start + 64, ctx["size"])),
    }


# ---------------------------------------------------------------------------
# 根节点与子项分发
# ---------------------------------------------------------------------------


def _iter_root(ctx: dict):
    yield _signature_descriptor(ctx)
    yield _start_header_descriptor(ctx)

    if ctx["error"] and not ctx["files"] and not ctx["folders"]:
        yield _error_descriptor(ctx)
        return

    pack_node = _pack_descriptor(ctx)
    if pack_node is not None:
        yield pack_node
    if ctx["folders"]:
        virtual = ctx["decoded_header"] is not None
        yield {
            "type": "folders",
            "label": _M("文件夹"),
            "start": 0,
            "end": 0,
            "description": _join(
                _M("{} 个文件夹", len(ctx["folders"])),
                _M("偏移不对应文件字节（位于压缩的头部里）") if virtual else "",
            ),
            "container": True,
            "has_children": True,
            "child": ("folders", None),
        }
    if ctx["files"]:
        virtual = ctx["decoded_header"] is not None
        yield {
            "type": "files",
            "label": _M("文件条目"),
            "start": 0,
            "end": 0,
            "description": _join(
                _M("{} 个文件", len(ctx["files"])),
                _M("偏移不对应文件字节（位于压缩的头部里）") if virtual else "",
            ),
            "container": True,
            "has_children": True,
            "child": ("files", None),
        }
    header_node = _header_descriptor(ctx)
    if header_node is not None:
        yield header_node


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _iter_root(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    virtual = ctx["decoded_header"] is not None
    if kind == "fields":
        return iter(child[1])
    if kind == "pack-streams":
        return iter(child[1])
    if kind == "folders":
        return iter(
            _folder_descriptor(ctx, index, folder, virtual)
            for index, folder in enumerate(ctx["folders"])
        )
    if kind == "folder":
        return _folder_children(ctx, child[1])
    if kind == "files":
        return iter(
            _file_descriptor(ctx, file, virtual) for file in ctx["files"]
        )
    if kind == "file":
        return _file_children(ctx, child[1])
    return iter(())


# ---------------------------------------------------------------------------
# 解压
# ---------------------------------------------------------------------------


def extract_bytes(data, archive: dict, limit: int = 256 * 1024) -> tuple[bytes, object]:
    """按需解压单个文件条目的数据：返回 (字节, 错误说明)，输出夹在 limit 内。"""
    codec = archive.get("codec")
    if not codec:
        return b"", _M("暂不支持解压（多编码器或过滤器链）")
    if archive.get("encrypted"):
        return b"", _M("条目已加密，无法解压")
    pack_start = max(0, int(archive.get("pack_start") or 0))
    pack_end = max(pack_start, int(archive.get("pack_end") or 0))
    if pack_end - pack_start > MAX_INFLATE_INPUT:
        return b"", _M("压缩数据 {:,} B 超过解压上限", pack_end - pack_start)
    start = max(0, int(archive.get("start") or 0))
    declared = archive.get("declared")
    if isinstance(declared, int) and declared == 0:
        return b"", ""
    unpack_size = int(archive.get("unpack_size") or 0)
    need = start + limit
    if isinstance(declared, int):
        need = min(need, start + declared)
    budget = max(1, min(need, unpack_size or need))
    try:
        raw = _decode_coder(data, codec, pack_start, pack_end, budget)
    except (lzma.LZMAError, ValueError, EOFError):
        return b"", _M("解压失败（数据损坏或参数不支持）")
    if len(raw) <= start:
        return b"", _M("解压预算不足，未取到该条目的数据")
    return raw[start:start + limit], ""


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）7z 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=SevenZipStructureError,
        format="7z",
        references=SEVEN_ZIP_REFERENCES,
        empty_message=_M("文件为空，无法解析 7z 结构"),
        ctx_factory=_context,
        children=_children,
    )
