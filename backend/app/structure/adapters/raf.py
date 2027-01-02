"""RAF（Fujifilm RAW）结构适配器：大端私有头 + CFA 参数表 + 内嵌 JPEG。

RAF 不是 TIFF 容器，也不是 CIFF：文件开头是一段**大端**定长头（``FUJIFILMCCD-RAW``
魔数、格式版本、相机编号、机型、目录版本与 20 字节未公开区），头部的六个 u32 组成
偏移表，依次指向内嵌 JPEG、CFA 参数表与 CFA 原始数据。因此结构树分成四层：

- RAF 头：字段逐个给偏移、长度与取值；偏移类字段会就地校验目标字节
  （JPEG 的 SOI、参数表的记录数、越界）；
- 内嵌 JPEG 预览：预览图所在的字节区间，节点框可直接预览，``/image-preview`` 也从这里出图；
- CFA 参数表：大端记录数组（4 字节记录数，随后每条「2 字节标签 + 2 字节长度 + 数据」），
  0x0100 是传感器原始尺寸、0x0111 是输出尺寸，其余记录按标签与字节数展示；
- CFA 原始数据：传感器数据的字节区间，不解码、不猜布局。

字段与偏移以真实样本（X-T2 / X-T3）实测为准，并与 LibRaw 的 ``parse_fuji``、
ExifTool 的 RAF 解析一致：0x00 魔数 16 字节、0x10 版本、0x14 相机编号 8 字节、
0x1C 机型 32 字节、0x3C 目录版本、0x40 起 20 字节未公开、0x54 / 0x58 内嵌 JPEG
偏移与长度、0x5C / 0x60 CFA 参数表偏移与长度、0x64 / 0x68 CFA 数据偏移与长度。
样本里 0x0100 给 4032 × 6160（原始尺寸）、0x0111 给 4000 × 6000（输出尺寸），
三段字节区间首尾相接、无重叠。

所有偏移都夹在文件内：越界、截断、文件头无效只产出可读说明或 truncated 节点，
不抛原生越界异常，也不猜测未公开字段的含义。
"""

from __future__ import annotations

from pathlib import Path

from app import i18n
from app.services import bytes_view
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    data_descriptor,
    field_descriptor,
    jpeg_bytes,
    join_text as _join,
    u16be as _read_u16,
    u32be as _read_u32,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "富士 RAW 容器": "Fujifilm RAW container",
    "富士 RAF 容器": "Fujifilm RAF container",
    "RAF 头": "RAF header",
    "头 {:,} B": "Header {:,} B",
    "按需展开": "Expand on demand",
    "魔数": "Magic number",
    "格式版本": "Format version",
    "相机编号": "Camera ID",
    "机型": "Camera model",
    "目录版本": "Directory version",
    "保留字段": "Reserved bytes",
    "厂商未公开，按 Hex 查看": "Not publicly documented; inspect as hex",
    "内嵌 JPEG 偏移": "Embedded JPEG offset",
    "内嵌 JPEG 长度": "Embedded JPEG length",
    "CFA 参数表偏移": "CFA header offset",
    "CFA 参数表长度": "CFA header length",
    "CFA 数据偏移": "CFA data offset",
    "CFA 数据长度": "CFA data length",
    "指向 JPEG 图像": "points at a JPEG image",
    "目标不是 JPEG": "target is not a JPEG",
    "指向 CFA 参数表": "points at the CFA header",
    "记录数不合理": "record count is implausible",
    "偏移越界": "offset out of range",
    "长度越界，已截断": "length out of range; truncated",
    "内嵌 JPEG 预览": "Embedded JPEG preview",
    "内嵌 JPEG": "Embedded JPEG",
    "{:,} B · JPEG 压缩的预览图": "{:,} B · JPEG-compressed preview image",
    "CFA 参数表": "CFA header",
    "CFA 参数表偏移 0x{:X} 越界，无法展开": (
        "CFA header offset 0x{:X} out of range; cannot be expanded"
    ),
    "CFA 参数表头被截断": "CFA header is truncated",
    "{} 条记录": "records: {}",
    "（记录数按 {} 截断）": " (record count clamped to {})",
    "记录被截断": "record is truncated",
    "原始尺寸（高 × 宽）": "Raw dimensions (height × width)",
    "输出尺寸（高 × 宽）": "Output dimensions (height × width)",
    "{} × {}": "{} × {}",
    "CFA 原始数据": "CFA raw data",
    "未解码的传感器数据": "Undecoded sensor data",
    "RAF 头被截断（不足 {:,} 字节）": "RAF header is truncated (less than {:,} bytes)",
    "不是有效的 RAF 文件（缺少 FUJIFILMCCD-RAW 文件头）": (
        "Not a valid RAF file (missing the FUJIFILMCCD-RAW header)"
    ),
    "文件为空，无法解析 RAF 结构": "File is empty; RAF structure cannot be parsed",
    "未找到可用的内嵌 JPEG 预览": "No usable embedded JPEG preview was found",
})

RAF_REFERENCES = (
    StructureReference(
        label="富士 RAW 标签表（ExifTool）",
        label_en="Fujifilm RAW tag list (ExifTool)",
        url="https://exiftool.org/TagNames/FujiFilm.html",
    ),
    StructureReference(
        label="LibRaw 文档",
        label_en="LibRaw documentation",
        url="https://www.libraw.org/docs",
    ),
    StructureReference(
        label="RAF 容器结构整理",
        label_en="RAF container layout notes",
        url="https://fileformats.archiveteam.org/wiki/Fujifilm_RAF",
    ),
)

# 文件头签名：``FUJIFILMCCD-RAW`` 之后补一个空格凑满 16 字节，这里只认前 15 字节，
# 免得各代机型的尾部写法差异让签名校验失败
SIGNATURE = b"FUJIFILMCCD-RAW"

# 头部定长字段到 0x6C（108 字节）为止：魔数 16 + 版本 4 + 相机编号 8 + 机型 32 +
# 目录版本 4 + 未公开 20 + 六个 u32 偏移/长度
HEADER_SIZE = 0x6C

# 头部字段位置（全部大端）
_MAGIC_POS, _MAGIC_LEN = 0, 16
_VERSION_POS, _VERSION_LEN = 16, 4
_CAMERA_ID_POS, _CAMERA_ID_LEN = 20, 8
_MODEL_POS, _MODEL_LEN = 28, 32
_DIR_VERSION_POS, _DIR_VERSION_LEN = 60, 4
_RESERVED_POS, _RESERVED_LEN = 64, 20
_JPEG_OFFSET_POS = 84
_JPEG_LENGTH_POS = 88
_CFA_HEADER_OFFSET_POS = 92
_CFA_HEADER_LENGTH_POS = 96
_CFA_OFFSET_POS = 100
_CFA_LENGTH_POS = 104

# CFA 参数表的单次展开上限：真实文件是 11 条左右，这里只防畸形计数
_MAX_CFA_RECORDS = 256

# 参数表里含义已确认的标签：值是两个大端 u16（先高后宽）
_CFA_SIZE_TAGS = {
    0x0100: _M("原始尺寸（高 × 宽）"),
    0x0111: _M("输出尺寸（高 × 宽）"),
}

# 预览兜底扫描的字节上限：头部长度不可信时从 SOI 起找最后一个 EOI
_MAX_PREVIEW_BYTES = 32 * 1024 * 1024


class RafStructureError(LazyStructureError):
    """RAF 结构无法解析（不是 FUJIFILMCCD-RAW 容器或路径不存在）。"""


def _ascii(data, start: int, end: int) -> str:
    """定长 ASCII 字段：截到第一个 NUL，去掉尾部空白。"""
    raw = bytes(data[start:end]).split(b"\x00", 1)[0]
    return raw.decode("utf-8", "replace").strip()


def _is_jpeg_head(data, offset: int, size: int) -> bool:
    return 0 < offset < size - 1 and bytes(data[offset:offset + 2]) == b"\xff\xd8"


def _jpeg_note(data, offset: int, size: int) -> object:
    """JPEG 偏移字段的就地校验结果。"""
    if offset <= 0 or offset >= size:
        return _M("偏移越界")
    if not _is_jpeg_head(data, offset, size):
        return _M("目标不是 JPEG")
    return _M("指向 JPEG 图像")


def _cfa_record_count(data, offset: int, size: int) -> int | None:
    """参数表的记录数（首个大端 u32）；4 个字节读不全时返回 None。"""
    if offset <= 0 or offset + 4 > size:
        return None
    return _read_u32(data, offset)


def _cfa_header_note(data, offset: int, size: int) -> object:
    """CFA 参数表偏移字段的就地校验结果：dcraw / LibRaw 同样以「记录数 ≤ 255」为准。"""
    if offset <= 0 or offset >= size:
        return _M("偏移越界")
    count = _cfa_record_count(data, offset, size)
    if count is None:
        return _M("偏移越界")
    if count <= 0 or count > 255:
        return _M("记录数不合理")
    return _M("指向 CFA 参数表")


def _data_note(data, offset: int, length: int, size: int) -> object:
    """CFA 数据偏移字段的就地校验结果。"""
    if offset <= 0 or offset >= size:
        return _M("偏移越界")
    if length <= 0 or offset + length > size:
        return _M("长度越界，已截断")
    return ""


def _header_descriptor(ctx: dict) -> dict:
    """RAF 文件头：定长字段 + 六个偏移/长度字段（附就地校验结论）。"""
    data, size = ctx["data"], ctx["size"]
    jpeg_offset = ctx["jpeg_offset"]
    jpeg_length = ctx["jpeg_length"]
    cfa_header_offset = ctx["cfa_header_offset"]
    cfa_header_length = ctx["cfa_header_length"]
    cfa_offset = ctx["cfa_offset"]
    cfa_length = ctx["cfa_length"]

    jpeg_length_text = f"{jpeg_length:,} B"
    if jpeg_length <= 0 or jpeg_offset + jpeg_length > size:
        jpeg_length_text = _join(jpeg_length_text, _M("长度越界，已截断"))

    cfa_header_length_text = f"{cfa_header_length:,} B"
    if cfa_header_length <= 0 or cfa_header_offset + cfa_header_length > size:
        cfa_header_length_text = _join(
            cfa_header_length_text, _M("长度越界，已截断")
        )

    cfa_length_text = f"{cfa_length:,} B"
    cfa_note = _data_note(data, cfa_offset, cfa_length, size)
    if cfa_note:
        cfa_length_text = _join(cfa_length_text, cfa_note)

    fields = [
        # 魔数保留完整 16 字节，取值去掉尾部的空格与 NUL
        field_descriptor(
            data, _M("魔数"), _MAGIC_POS, _MAGIC_LEN, _ascii(data, _MAGIC_POS, _MAGIC_LEN)
        ),
        field_descriptor(
            data, _M("格式版本"), _VERSION_POS, _VERSION_LEN, ctx["version"]
        ),
        field_descriptor(
            data, _M("相机编号"), _CAMERA_ID_POS, _CAMERA_ID_LEN, ctx["camera_id"]
        ),
        field_descriptor(data, _M("机型"), _MODEL_POS, _MODEL_LEN, ctx["model"]),
        field_descriptor(
            data, _M("目录版本"), _DIR_VERSION_POS, _DIR_VERSION_LEN, ctx["dir_version"]
        ),
        field_descriptor(
            data,
            _M("保留字段"),
            _RESERVED_POS,
            _RESERVED_LEN,
            _M("厂商未公开，按 Hex 查看"),
        ),
        field_descriptor(
            data,
            _M("内嵌 JPEG 偏移"),
            _JPEG_OFFSET_POS,
            4,
            _join(f"0x{jpeg_offset:X}", _jpeg_note(data, jpeg_offset, size)),
        ),
        field_descriptor(
            data, _M("内嵌 JPEG 长度"), _JPEG_LENGTH_POS, 4, jpeg_length_text
        ),
        field_descriptor(
            data,
            _M("CFA 参数表偏移"),
            _CFA_HEADER_OFFSET_POS,
            4,
            _join(
                f"0x{cfa_header_offset:X}",
                _cfa_header_note(data, cfa_header_offset, size),
            ),
        ),
        field_descriptor(
            data,
            _M("CFA 参数表长度"),
            _CFA_HEADER_LENGTH_POS,
            4,
            cfa_header_length_text,
        ),
        field_descriptor(
            data, _M("CFA 数据偏移"), _CFA_OFFSET_POS, 4, f"0x{cfa_offset:X}"
        ),
        field_descriptor(
            data, _M("CFA 数据长度"), _CFA_LENGTH_POS, 4, cfa_length_text
        ),
    ]

    description = _join(
        _M("富士 RAF 容器"),
        ctx["version"],
        ctx["model"],
        _M("头 {:,} B", ctx["header_span"]),
    )
    return {
        "type": "header",
        "label": _M("RAF 头"),
        "start": 0,
        "end": min(ctx["header_span"], size),
        "description": description,
        "container": True,
        "has_children": True,
        "child": ("fields", fields),
    }


def _jpeg_descriptor(ctx: dict) -> dict:
    """内嵌 JPEG 预览：区间有效时声明图片预览，无效时只给可读说明。"""
    data, size = ctx["data"], ctx["size"]
    start = ctx["jpeg_offset"]
    end = min(start + ctx["jpeg_length"], size) if ctx["jpeg_length"] > 0 else start
    if not _is_jpeg_head(data, start, size):
        return {
            "type": "record",
            "label": _M("内嵌 JPEG 预览"),
            "start": min(start, size),
            "end": min(start, size),
            "description": _M("目标不是 JPEG"),
            "truncated": True,
        }
    return data_descriptor(
        _M("内嵌 JPEG 预览"),
        start,
        end,
        _M("{:,} B · JPEG 压缩的预览图", max(0, end - start)),
        "record",
        preview="image",
        mime="image/jpeg",
    )


def _cfa_header_descriptor(ctx: dict) -> dict:
    """CFA 参数表：大端记录数组，条目按需展开。"""
    size = ctx["size"]
    offset = ctx["cfa_header_offset"]
    length = ctx["cfa_header_length"]
    label = _M("CFA 参数表")
    if offset <= 0 or offset >= size:
        return {
            "type": "metadata",
            "label": label,
            "start": min(offset, size),
            "end": min(offset, size),
            "description": _M("CFA 参数表偏移 0x{:X} 越界，无法展开", offset),
            "truncated": True,
        }

    end = min(offset + length, size) if length > 0 else offset
    if end - offset < 4:
        return {
            "type": "metadata",
            "label": label,
            "start": offset,
            "end": end,
            "description": _M("CFA 参数表头被截断"),
            "truncated": True,
        }

    count = _read_u32(ctx["data"], offset)
    description = _M("{} 条记录", count)
    truncated = False
    if count > _MAX_CFA_RECORDS:
        description = _join(
            description, _M("（记录数按 {} 截断）", _MAX_CFA_RECORDS)
        )
        truncated = True
    return {
        "type": "metadata",
        "label": label,
        "start": offset,
        "end": end,
        "description": description,
        "container": True,
        "has_children": count > 0,
        "truncated": truncated,
        "child": ("cfa", offset, end),
    }


def _cfa_records(ctx: dict, offset: int, end: int):
    """参数表里的记录：每条「2 字节标签 + 2 字节长度 + 数据」，越界即停。"""
    data = ctx["data"]
    count = _read_u32(data, offset)
    pos = offset + 4
    for _ in range(min(count, _MAX_CFA_RECORDS)):
        if pos + 4 > end:
            yield {
                "type": "record",
                "label": _M("记录被截断"),
                "start": pos,
                "end": end,
                "description": _M("记录被截断"),
                "truncated": True,
            }
            return
        tag = _read_u16(data, pos)
        length = _read_u16(data, pos + 2)
        start = pos + 4
        stop = start + length
        if stop > end:
            yield {
                "type": "record",
                "label": f"0x{tag:04X}",
                "start": start,
                "end": end,
                "description": _M("记录被截断"),
                "truncated": True,
            }
            return
        yield data_descriptor(
            f"0x{tag:04X}", start, stop, _cfa_record_note(ctx, tag, start, length), "record"
        )
        pos = stop


def _cfa_record_note(ctx: dict, tag: int, start: int, length: int) -> object:
    """已知标签的可读含义：0x0100 / 0x0111 是两个大端 u16 的尺寸。"""
    name = _CFA_SIZE_TAGS.get(tag)
    if name is None:
        return _M("{:,} B", length)
    if length < 4:
        return _join(name, _M("{:,} B", length))
    height = _read_u16(ctx["data"], start)
    width = _read_u16(ctx["data"], start + 2)
    return _join(name, _M("{} × {}", height, width), _M("{:,} B", length))


def _cfa_data_descriptor(ctx: dict) -> dict:
    """CFA 原始数据：只给区间与字节数，传感器数据不解码。"""
    size = ctx["size"]
    start = ctx["cfa_offset"]
    length = ctx["cfa_length"]
    end = min(start + length, size) if length > 0 else min(start, size)
    truncated = length <= 0 or start >= size or start + length > size
    return data_descriptor(
        _M("CFA 原始数据"),
        min(start, size),
        end,
        _join(_M("{:,} B", max(0, end - min(start, size))), _M("未解码的传感器数据")),
        "pixel-data",
    ) | ({"truncated": True} if truncated else {})


def _root_children(ctx: dict):
    yield _header_descriptor(ctx)
    yield _jpeg_descriptor(ctx)
    yield _cfa_header_descriptor(ctx)
    yield _cfa_data_descriptor(ctx)


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _root_children(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    if child[0] == "fields":
        return iter(child[1])
    if child[0] == "cfa":
        return _cfa_records(ctx, child[1], child[2])
    return iter(())


def _root_descriptor(ctx: dict, size: int) -> dict:
    return {
        "type": "raf",
        "label": "RAF",
        "start": 0,
        "end": size,
        "description": _join(
            _M("富士 RAW 容器"), ctx["model"], _M("按需展开")
        ),
        "container": True,
        "has_children": True,
    }


def _header_span(data, size: int) -> int:
    """头部实际覆盖的字节数：JPEG 起点之前就是头部（拿不到时退回 0x6C）。"""
    jpeg_offset = _read_u32(data, _JPEG_OFFSET_POS)
    if HEADER_SIZE <= jpeg_offset <= size:
        return jpeg_offset
    return min(HEADER_SIZE, size)


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < HEADER_SIZE:
        raise RafStructureError(_M("RAF 头被截断（不足 {:,} 字节）", HEADER_SIZE))
    if bytes(data[:len(SIGNATURE)]) != SIGNATURE:
        raise RafStructureError(
            _M("不是有效的 RAF 文件（缺少 FUJIFILMCCD-RAW 文件头）")
        )
    return {
        "data": data,
        "size": size,
        "deadline": deadline,
        "version": _ascii(data, _VERSION_POS, _VERSION_POS + _VERSION_LEN),
        "camera_id": _ascii(data, _CAMERA_ID_POS, _CAMERA_ID_POS + _CAMERA_ID_LEN),
        "model": _ascii(data, _MODEL_POS, _MODEL_POS + _MODEL_LEN),
        "dir_version": _ascii(data, _DIR_VERSION_POS, _DIR_VERSION_POS + _DIR_VERSION_LEN),
        "jpeg_offset": _read_u32(data, _JPEG_OFFSET_POS),
        "jpeg_length": _read_u32(data, _JPEG_LENGTH_POS),
        "cfa_header_offset": _read_u32(data, _CFA_HEADER_OFFSET_POS),
        "cfa_header_length": _read_u32(data, _CFA_HEADER_LENGTH_POS),
        "cfa_offset": _read_u32(data, _CFA_OFFSET_POS),
        "cfa_length": _read_u32(data, _CFA_LENGTH_POS),
        "header_span": _header_span(data, size),
    }


def _scan_jpeg(data, start: int, size: int) -> bytes | None:
    """头部长度不可信时的兜底：从 start 起找第一个 SOI，再按 EOI 截一段。

    只扫 ``_MAX_PREVIEW_BYTES`` 窗口，避免为一张预览图把整份 RAW 读进内存。
    """
    start = max(0, start)
    window = bytes(data[start:min(size, start + _MAX_PREVIEW_BYTES)])
    at = window.find(b"\xff\xd8\xff")
    if at < 0:
        return None
    return jpeg_bytes(window, at, len(window))


def preview_jpeg(path: Path) -> tuple[bytes, str]:
    """从头部给出的区间取内嵌 JPEG，供图片预览 Tab 直接出图。

    ``/raw`` 下发的是 RAF 容器本身，浏览器无法解码；头部长度不可信（为 0、
    越界或目标不是 JPEG）时再从 SOI 起按最后一个 EOI 截一段兜底，仍取不到就
    给可读错误，避免出现断链图片。
    """
    with bytes_view.mapped(path) as data:
        size = len(data)
        ctx = _context(data, size, ProbeDeadline())
        start = ctx["jpeg_offset"]
        end = start + ctx["jpeg_length"] if ctx["jpeg_length"] > 0 else 0
        raw = jpeg_bytes(data, start, end) if end > start else None
        if raw is None:
            raw = _scan_jpeg(data, start, size)
    if not raw:
        raise RafStructureError(_M("未找到可用的内嵌 JPEG 预览"))
    return raw, "image/jpeg"


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）RAF 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=RafStructureError,
        format="raf",
        references=RAF_REFERENCES,
        empty_message=_M("文件为空，无法解析 RAF 结构"),
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
    )
