"""ZIP 结构适配器：按路径展开中央目录与条目，每次只返回一层子项。

和 ``jpeg`` / ``png`` / ``gif`` 同一套契约：mmap 只读映射 + 头记录扫描，一次
只返回目标节点的一层直接子项；子项只带名称、类型、值预览与字节区间，展开时
再按路径取下一层，条目数据按需取值（hexdump 或按需解压的文本）。

层级：

- 根 → Signature + 中央目录 + 中央目录结束记录（EOCD）；
- 中央目录 → 逐条条目（名称、压缩方法、压缩/原始大小、CRC、本地头偏移、
  修改时间），条目多时按 offset/limit 分页；
- 条目 → 本地文件头（hexdump）+ 数据区；文本内容不在树里内联展示，
  统一由节点框按需读取（预览 / 解压结构 / Hex）。

条目来源选择中央目录而不是本地文件头链：中央目录是 ZIP 的权威索引，一次顺序
扫描即可拿到名称、CRC、压缩方式、大小与本地头偏移，不用逐条解压或猜测数据区
长度；本地文件头链在流式写入（data descriptor）时长度字段常为 0，无法可靠
分页。EOCD 缺失时不做本地头链兜底，只给出可读的截断节点。

容错约定（不出现 Python 越界异常、不整体解压）：

- EOCD 缺失、中央目录偏移/长度越界、条目头截断、条目签名不符都产出 truncated
  节点或可读说明，不抛原生异常；
- Zip64：EOCD 的 16/32 位字段为全 1 时按 Zip64 定位记录与 EOCD 记录读取真实
  条目数/偏移；条目大小或偏移为 0xFFFFFFFF 时读 Zip64 扩展字段，缺失则标
  「大小/偏移未知」；
- 加密条目只列结构，不解压也不给文本值；本地头偏移越界、本地头签名不符只标
  truncated；
- 存储条目（压缩方法 0）在探测预算内做 CRC 校验，不符写进描述；deflate 条目在
  解压预览时校验；校验失败不拒绝解析；
- 解压输入上限 8 MB、输出上限 256 KB（文本值再夹在 20 万字符），压缩比异常高
  的嵌套包不会撑爆内存；数据损坏时只给「无法解压」说明。
"""

from __future__ import annotations

import zlib
from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    join_text as _join,
    u16le as _read_u16,
    u32le as _read_u32,
    u64le as _read_u64,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "存储": "Stored",
    "AES 加密": "AES encryption",
    "方法 {}": "Method {}",
    "中央目录结束记录被截断": "End of central directory record is truncated",
    "Zip64 记录不完整（条目数/偏移按 32 位字段处理）": (
        "Zip64 record is incomplete (entry count/offset from 32-bit fields)"
    ),
    "Zip64 扩展记录": "Zip64 extended record",
    "中央目录偏移 {:,} 越界": "Central directory offset {:,} is out of range",
    "中央目录长度越界，已截断": (
        "Central directory length is out of range, truncated"
    ),
    "条目数 {:,} 与中央目录长度不符": (
        "Entry count {:,} does not match central directory length"
    ),
    "Zip64 扩展字段缺失，大小/偏移未知": (
        "Zip64 extra field is missing; sizes/offsets unknown"
    ),
    "条目名称/扩展字段被截断": "Entry name/extra field is truncated",
    "本地文件头偏移未知": "Local header offset is unknown",
    "本地文件头偏移 {:,} 越界": "Local header offset {:,} is out of range",
    "本地文件头签名不符": "Local header signature mismatch",
    "本地文件头被截断": "Local header is truncated",
    "压缩大小未知，数据区未计算": "Compressed size unknown; data area not computed",
    "数据区越过文件末尾（已截断）": "Data area runs past end of file (truncated)",
    "CRC 不符": "CRC mismatch",
    "（无名条目）": "(unnamed entry)",
    "目录": "Directory",
    "大小未知": "Unknown size",
    "加密": "Encrypted",
    "中央目录异常": "Central directory error",
    "中央目录条目签名不符（已截断）": (
        "Central directory entry signature mismatch (truncated)"
    ),
    "中央目录条目头被截断": "Central directory entry header is truncated",
    "不支持解压预览": "does not support inflate preview",
    "压缩数据损坏，无法解压": "Compressed data is corrupt and cannot be inflated",
    "压缩数据 {:,} B": "Compressed data {:,} B",
    "条目已加密，无法读取": "Entry is encrypted and cannot be read",
    "压缩数据 {:,} B 超过解压上限": (
        "Compressed data {:,} B exceeds the inflate limit"
    ),
    "解压后 {:,} B 超过读取上限（{} KB）": (
        "Inflated size {:,} B exceeds the read limit ({} KB)"
    ),
    "本地文件头": "Local file header",
    "数据": "Data",
    "30 B 头 + 名称 {} B + 扩展 {} B": "30 B header + {} B name + {} B extra",
    "中央目录结束记录": "End of central directory record",
    "未找到中央目录结束记录（文件可能被截断）": (
        "Central directory end record not found (file may be truncated)"
    ),
    "中央目录": "Central directory",
    "{:,} 个条目": "{:,} entries",
    "条目取自中央目录（含名称/CRC/偏移，无需扫描数据区）": (
        "Entries come from the central directory (name/CRC/offset, no data scan)"
    ),
    "中央目录 @{:,}": "Central directory @{:,}",
    "注释 {:,} B": "Comment {:,} B",
    "ZIP 本地文件头签名": "ZIP local file header signature",
    "ZIP 结束记录（空压缩包）": "ZIP end record (empty archive)",
    "非 ZIP 本地文件头签名": "Not a ZIP local file header signature",
    "不是有效的 ZIP 文件（文件头签名不符）": (
        "Not a valid ZIP file (header signature mismatch)"
    ),
    "文件为空，无法解析 ZIP 结构": "File is empty; ZIP structure cannot be parsed",
})

ZIP_REFERENCES = (
    StructureReference(
        label="ZIP 规范 (PKWARE APPNOTE)",
        label_en="ZIP specification (PKWARE APPNOTE)",
        url="https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT",
    ),
)

LOCAL_SIGNATURE = b"PK\x03\x04"
CENTRAL_SIGNATURE = b"PK\x01\x02"
EOCD_SIGNATURE = b"PK\x05\x06"
ZIP64_EOCD_SIGNATURE = b"PK\x06\x06"
ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"

# 空压缩包只有一条 EOCD 记录，因此结束记录签名同样是有效的 ZIP 文件头
SIGNATURES = (LOCAL_SIGNATURE, EOCD_SIGNATURE)

EOCD_MIN_SIZE = 22
# EOCD 可能带最长 65535 字节注释，回退搜索窗口按 22 + 65535 取整
EOCD_SEARCH_WINDOW = 66_000

# 压缩方法（APPNOTE 4.4.5）常见取值
_COMPRESSION_METHODS: dict[int, object] = {
    0: _M("存储"),
    1: "Shrink",
    2: "Reduce(1)",
    3: "Reduce(2)",
    4: "Reduce(3)",
    5: "Reduce(4)",
    6: "Implode",
    8: "deflate",
    9: "deflate64",
    12: "bzip2",
    14: "LZMA",
    93: "Zstandard",
    95: "XZ",
    96: "JPEG",
    97: "WavPack",
    98: "PPMd",
    99: _M("AES 加密"),
}

# 解压读取的输入/输出上限：单条目超过输入上限只给字节节点，绝不整包解压
MAX_INFLATE_INPUT = 8 * 1024 * 1024
MAX_INFLATE_BYTES = 256 * 1024
# 列表阶段做 CRC 校验的存储条目上限
STORED_CRC_MAX_BYTES = 4096


class ZipStructureError(LazyStructureError):
    """ZIP 结构无法解析（不是 ZIP、格式错误或路径不存在）。"""


def _hex_head(raw: bytes) -> str:
    return " ".join(f"{byte:02X}" for byte in raw)


def _method_name(method: int) -> object:
    return _COMPRESSION_METHODS.get(method, _M("方法 {}", method))


def _dos_datetime(date: int, time_value: int) -> str:
    """DOS 日期/时间 → ``YYYY-MM-DD HH:MM``；非法组合返回空串。"""
    if not date:
        return ""
    year = 1980 + (date >> 9)
    month = (date >> 5) & 0x0F
    day = date & 0x1F
    hour = time_value >> 11
    minute = (time_value >> 5) & 0x3F
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60):
        return ""
    return f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}"


# ---------------------------------------------------------------------------
# EOCD 与 Zip64
# ---------------------------------------------------------------------------


def _zip64_eocd(data, size: int, eocd_pos: int) -> tuple[int, int, int] | None:
    """从 EOCD 前的定位记录读 Zip64 EOCD：返回 (条目数, 中央目录大小, 偏移)。"""
    locator = eocd_pos - 20
    if locator < 0 or locator + 20 > size:
        return None
    if bytes(data[locator:locator + 4]) != ZIP64_LOCATOR_SIGNATURE:
        return None
    offset = _read_u64(data, locator + 8)
    if offset + 56 > size:
        return None
    if bytes(data[offset:offset + 4]) != ZIP64_EOCD_SIGNATURE:
        return None
    entries = _read_u64(data, offset + 32)
    cd_size = _read_u64(data, offset + 40)
    cd_offset = _read_u64(data, offset + 48)
    return entries, cd_size, cd_offset


def _locate_eocd(data, size: int) -> dict | None:
    """在文件末尾回退搜索 EOCD，返回归一化后的中央目录区间与说明。"""
    window = min(size, EOCD_SEARCH_WINDOW)
    tail_start = size - window
    index = bytes(data[tail_start:size]).rfind(EOCD_SIGNATURE)
    if index < 0:
        return None
    pos = tail_start + index
    if pos + EOCD_MIN_SIZE > size:
        return {
            "pos": pos,
            "entries": 0,
            "cd_offset": size,
            "cd_end": size,
            "cd_size": 0,
            "comment": 0,
            "note": _M("中央目录结束记录被截断"),
            "zip64": False,
            "truncated": True,
        }

    entries = _read_u16(data, pos + 10)
    cd_size = _read_u32(data, pos + 12)
    cd_offset = _read_u32(data, pos + 16)
    comment = _read_u16(data, pos + 20)
    note = ""
    truncated = False
    zip64 = entries == 0xFFFF or cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF

    if zip64:
        real = _zip64_eocd(data, size, pos)
        if real is None:
            note = _M("Zip64 记录不完整（条目数/偏移按 32 位字段处理）")
            truncated = True
        else:
            entries, cd_size, cd_offset = real
            note = _M("Zip64 扩展记录")

    if cd_offset > size:
        note = _join(note, _M("中央目录偏移 {:,} 越界", cd_offset))
        cd_offset, cd_size = size, 0
        truncated = True
    end = min(cd_offset + cd_size, size)
    if cd_offset + cd_size > size:
        note = _join(note, _M("中央目录长度越界，已截断"))
        truncated = True
    if cd_size and entries and entries > cd_size // 46 + 1:
        note = _join(note, _M("条目数 {:,} 与中央目录长度不符", entries))
        truncated = True

    return {
        "pos": pos,
        "entries": entries,
        "cd_offset": cd_offset,
        "cd_end": end,
        "cd_size": end - cd_offset,
        "comment": comment,
        "note": note,
        "zip64": zip64,
        "truncated": truncated,
    }


def _eocd(ctx: dict) -> dict | None:
    if "eocd" not in ctx:
        ctx["eocd"] = _locate_eocd(ctx["data"], ctx["size"])
    return ctx["eocd"]


# ---------------------------------------------------------------------------
# 中央目录条目
# ---------------------------------------------------------------------------


def _zip64_entry_fields(data, info: dict, extra_start: int, extra_end: int) -> None:
    """按 Zip64 扩展字段补齐大小/偏移；缺失时标记未知。"""
    wanted: list[str] = []
    if info["uncomp"] == 0xFFFFFFFF:
        wanted.append("uncomp")
    if info["comp"] == 0xFFFFFFFF:
        wanted.append("comp")
    if info["local"] == 0xFFFFFFFF:
        wanted.append("local")

    pos = extra_start
    while pos + 4 <= extra_end:
        tag = _read_u16(data, pos)
        length = _read_u16(data, pos + 2)
        body = pos + 4
        body_end = min(body + length, extra_end)
        if tag == 0x0001:
            cursor = body
            for key in wanted:
                if cursor + 8 > body_end:
                    break
                info[key] = _read_u64(data, cursor)
                cursor += 8
            else:
                info["zip64"] = True
                return
            break
        pos = body_end

    info["uncomp"] = None
    info["comp"] = None
    info["local"] = None
    info["note"] = _join(info["note"], _M("Zip64 扩展字段缺失，大小/偏移未知"))


def _entry_info(data, size: int, pos: int, cd_end: int) -> dict:
    """解析一条中央目录条目；区间越界只截断，不抛异常。"""
    name_len = _read_u16(data, pos + 28)
    extra_len = _read_u16(data, pos + 30)
    comment_len = _read_u16(data, pos + 32)
    limit = min(size, cd_end)

    name_start = pos + 46
    name_end = min(name_start + name_len, limit)
    extra_end = min(name_end + extra_len, limit)
    next_pos = min(extra_end + comment_len, limit)

    info: dict = {
        "cd_pos": pos,
        "next": next_pos,
        "name": bytes(data[name_start:name_end]).decode("utf-8", "replace"),
        "flags": _read_u16(data, pos + 8),
        "method": _read_u16(data, pos + 10),
        "mod_time": _read_u16(data, pos + 12),
        "mod_date": _read_u16(data, pos + 14),
        "crc": _read_u32(data, pos + 16),
        "comp": _read_u32(data, pos + 20),
        "uncomp": _read_u32(data, pos + 24),
        "local": _read_u32(data, pos + 42),
        "name_len": name_len,
        "extra_len": extra_len,
        "note": "",
        "zip64": False,
    }
    info["truncated"] = (
        name_end < name_start + name_len or extra_end < name_end + extra_len
    )
    info["encrypted"] = bool(info["flags"] & 0x0001)

    if 0xFFFFFFFF in (info["comp"], info["uncomp"], info["local"]):
        _zip64_entry_fields(data, info, name_end, extra_end)
    if info["truncated"]:
        info["note"] = _join(info["note"], _M("条目名称/扩展字段被截断"))
    return info


def _local_layout(data, size: int, info: dict) -> dict:
    """本地文件头布局：返回 ok / 头部结束 / 数据区区间与说明。"""
    local = info["local"]
    if local is None:
        return {"ok": False, "note": _M("本地文件头偏移未知")}
    if local < 0 or local + 30 > size:
        return {"ok": False, "note": _M("本地文件头偏移 {:,} 越界", local)}
    if bytes(data[local:local + 4]) != LOCAL_SIGNATURE:
        return {"ok": False, "note": _M("本地文件头签名不符")}

    name_len = _read_u16(data, local + 26)
    extra_len = _read_u16(data, local + 28)
    header_end = local + 30 + name_len + extra_len
    if header_end > size:
        return {
            "ok": False,
            "note": _M("本地文件头被截断"),
            "header_end": size,
            "truncated": True,
        }
    layout = {
        "ok": True,
        "header_end": header_end,
        "name_len": name_len,
        "extra_len": extra_len,
        "data_start": header_end,
        "data_end": header_end,
        "note": "",
        "truncated": False,
    }
    comp = info["comp"]
    if comp is None:
        layout["note"] = _M("压缩大小未知，数据区未计算")
        return layout
    end = header_end + max(0, comp)
    layout["data_end"] = min(end, size)
    if end > size:
        layout["note"] = _M("数据区越过文件末尾（已截断）")
        layout["truncated"] = True
    return layout


def _crc_mismatch(raw: bytes, crc: int) -> bool:
    return (zlib.crc32(raw) & 0xFFFFFFFF) != (crc & 0xFFFFFFFF)


def _stored_crc_note(ctx: dict, info: dict, layout: dict) -> object:
    """存储条目在预算内做 CRC 校验：只标记，不拒绝解析。"""
    if info["method"] != 0 or not layout.get("ok"):
        return ""
    start, end = layout["data_start"], layout["data_end"]
    if end - start > STORED_CRC_MAX_BYTES or ctx["deadline"].due():
        return ""
    if _crc_mismatch(bytes(ctx["data"][start:end]), info["crc"]):
        return _M("CRC 不符")
    return ""


def _entry_descriptor(ctx: dict, info: dict) -> dict:
    """中央目录条目的列表节点：名称、压缩方式、大小、CRC、时间与偏移。"""
    data, size = ctx["data"], ctx["size"]
    layout = _local_layout(data, size, info)
    local = info["local"]
    if isinstance(local, int) and 0 <= local < size:
        start = local
    else:
        start = info["cd_pos"]
    if layout.get("ok"):
        end = max(layout["header_end"], layout["data_end"])
    else:
        end = min(start + 46, size)

    name = info["name"]
    is_dir = name.endswith("/")
    parts = [_M("目录") if is_dir else ""]
    parts.append(_method_name(info["method"]))
    if info["comp"] is None or info["uncomp"] is None:
        parts.append(_M("大小未知"))
    else:
        parts.append(f"{info['comp']:,} B → {info['uncomp']:,} B")
    parts.append(f"CRC {info['crc']:08X}")
    stamp = _dos_datetime(info["mod_date"], info["mod_time"])
    if stamp:
        parts.append(stamp)
    if info["encrypted"]:
        parts.append(_M("加密"))
    if info["zip64"]:
        parts.append("Zip64")

    notes = [info["note"]]
    if not layout.get("ok"):
        notes.append(layout["note"])
    elif layout.get("note"):
        notes.append(layout["note"])
    crc_note = _stored_crc_note(ctx, info, layout)
    if crc_note:
        notes.append(crc_note)

    # 非目录条目始终可展开：本地头/数据区异常时展开看到的是可读说明
    expandable = not is_dir
    return {
        "type": "folder" if is_dir else "entry",
        "label": name or _M("（无名条目）"),
        "start": start,
        "end": end,
        "description": _join(*parts, *notes),
        "container": expandable,
        "has_children": expandable,
        "truncated": bool(info["truncated"] or not layout.get("ok")),
        "child": ("entry", info) if expandable else None,
    }


def _iter_entries(ctx: dict, cd: dict):
    """惰性枚举中央目录条目：每产出一条才前进到下一条。"""
    data, size = ctx["data"], ctx["size"]
    pos = cd["cd_offset"]
    end = cd["cd_end"]
    while pos < end:
        if pos + 4 > end or bytes(data[pos:pos + 4]) != CENTRAL_SIGNATURE:
            yield {
                "type": "entry",
                "label": _M("中央目录异常"),
                "start": pos,
                "end": end,
                "description": _M("中央目录条目签名不符（已截断）"),
                "truncated": True,
                "value": ("hex", pos, end),
            }
            return
        if pos + 46 > min(end, size):
            yield {
                "type": "entry",
                "label": _M("中央目录异常"),
                "start": pos,
                "end": min(end, size),
                "description": _M("中央目录条目头被截断"),
                "truncated": True,
                "value": ("hex", pos, min(end, size)),
            }
            return
        info = _entry_info(data, size, pos, end)
        yield _entry_descriptor(ctx, info)
        if info["next"] <= pos:
            return
        pos = info["next"]


# ---------------------------------------------------------------------------
# 条目数据与文本预览
# ---------------------------------------------------------------------------


def _inflate(data, start: int, end: int, method: int, limit: int):
    """按需解压单个条目：返回 (字节, 错误说明)；输出夹在 limit 内。"""
    raw = bytes(data[start:end])
    if method == 0:
        return raw[:limit], ""
    if method != 8:
        return b"", i18n.join(" ", _method_name(method), _M("不支持解压预览"))
    try:
        return zlib.decompressobj(-15).decompress(raw, limit), ""
    except zlib.error:
        return b"", _M("压缩数据损坏，无法解压")


def data_meta(info: dict, start: int, end: int) -> dict:
    """条目数据节点的元信息（名称 / 加密 / 解压参数 / 显式预览类型）。

    预览类型只看条目名（扩展名或 EPUB 的 mimetype），不嗅探解压后的内容；
    没有明确类型的条目只提供 Hex 与解压结构。
    """
    name = info.get("name", "")
    preview, mime = lazy_common.declared_preview(name)
    meta = {
        "name": name,
        "encrypted": bool(info["encrypted"]),
        "inflate": {
            "method": info["method"],
            "start": start,
            "end": end,
            "crc": info["crc"],
            "declared": info["uncomp"],
        },
    }
    if preview:
        meta["preview"] = preview
        meta["mime"] = mime
    return meta


def _data_descriptor(
    data, label: str, start: int, end: int, note: str = "", info: dict | None = None
) -> dict:
    """条目数据节点：只给偏移与大小，内容由节点框按需读取。

    描述符带上条目名、加密标记与解压参数（压缩方法/区间/CRC/声明大小），
    节点视图据此分页读 Hex、按需解压出预览与结构树，不再在树里内联 hexdump。
    """
    length = max(0, end - start)
    meta: dict = {"name": (info or {}).get("name", "")}
    if info is not None:
        meta = data_meta(info, start, end)
    return {
        "type": "data",
        "label": label,
        "start": start,
        "end": end,
        "description": _join(
            lazy_common.data_text(length, _M("压缩数据 {:,} B", length)), note
        ),
        "data": meta,
    }


def _entry_children(ctx: dict, info: dict):
    """条目子项：本地文件头 + 数据区（文本内容统一走节点框，不在树里内联解压）。"""
    data, size = ctx["data"], ctx["size"]
    layout = _local_layout(data, size, info)
    if not layout.get("ok"):
        start = info["cd_pos"]
        end = min(start + 46, size)
        yield {
            "type": "local-header",
            "label": _M("本地文件头"),
            "start": start,
            "end": end,
            "description": layout["note"],
            "truncated": True,
            "value": ("hex", start, end),
        }
        return

    local = info["local"]
    yield {
        "type": "local-header",
        "label": _M("本地文件头"),
        "start": local,
        "end": layout["header_end"],
        "description": _M(
            "30 B 头 + 名称 {} B + 扩展 {} B",
            layout["name_len"],
            layout["extra_len"],
        ),
        "value": ("hex", local, layout["header_end"]),
    }

    data_start, data_end = layout["data_start"], layout["data_end"]
    if data_end > data_start:
        yield _data_descriptor(
            data, _M("数据"), data_start, data_end, layout["note"], info
        )


# ---------------------------------------------------------------------------
# 根节点与子项分发
# ---------------------------------------------------------------------------


def iter_entry_infos(ctx: dict, cd: dict):
    """条目信息枚举：沿用条目解析与容错，供 EPUB 等上层格式复用。"""
    for desc in _iter_entries(ctx, cd):
        child = desc.get("child")
        if child and child[0] == "entry":
            yield child[1]


def entry_text(ctx: dict, info: dict, limit: int = MAX_INFLATE_BYTES):
    """按需读取单个条目的文本：返回 (文本, 错误说明)，不完整解压时降级。"""
    data, size = ctx["data"], ctx["size"]
    if info["encrypted"]:
        return None, _M("条目已加密，无法读取")
    layout = _local_layout(data, size, info)
    if not layout.get("ok"):
        return None, layout["note"]
    start, end = layout["data_start"], layout["data_end"]
    if end - start > MAX_INFLATE_INPUT:
        return None, _M("压缩数据 {:,} B 超过解压上限", end - start)
    raw, error = _inflate(data, start, end, info["method"], limit)
    if error:
        return None, error
    declared = info["uncomp"]
    if declared is not None and declared > len(raw):
        return None, _M(
            "解压后 {:,} B 超过读取上限（{} KB）", declared, limit // 1024
        )
    return raw.decode("utf-8", "replace"), ""


def signature_descriptor(data, size: int, note="") -> dict:
    """文件头签名节点：EPUB 与 ZIP 共用，note 用于覆写签名含义。"""
    head = bytes(data[0:4])
    if note:
        head_note = note
    elif head == LOCAL_SIGNATURE:
        head_note = _M("ZIP 本地文件头签名")
    elif head == EOCD_SIGNATURE:
        head_note = _M("ZIP 结束记录（空压缩包）")
    else:
        head_note = _M("非 ZIP 本地文件头签名")
    return {
        "type": "signature",
        "label": "Signature",
        "start": 0,
        "end": min(4, size),
        "description": _join(_hex_head(head), head_note),
        "value": ("hex", 0, min(4, size)),
    }


def missing_eocd_descriptor(size: int) -> dict:
    """EOCD 缺失时的可读节点。"""
    return {
        "type": "record",
        "label": _M("中央目录结束记录"),
        "start": max(0, size - EOCD_MIN_SIZE),
        "end": size,
        "description": _M("未找到中央目录结束记录（文件可能被截断）"),
        "truncated": True,
        "value": ("hex", max(0, size - 64), size),
    }


def central_directory_descriptor(info: dict) -> dict:
    """中央目录节点：条目表按 offset/limit 分页展开。"""
    expandable = info["cd_end"] > info["cd_offset"]
    return {
        "type": "central-directory",
        "label": _M("中央目录"),
        "start": info["cd_offset"],
        "end": info["cd_end"],
        "description": _join(
            _M("{:,} 个条目", info['entries']),
            f"{info['cd_size']:,} B",
            info["note"],
            _M("条目取自中央目录（含名称/CRC/偏移，无需扫描数据区）"),
        ),
        "container": expandable,
        "has_children": expandable,
        "truncated": bool(info["truncated"]),
        "child": ("entries", info) if expandable else None,
    }


def eocd_descriptor(info: dict, size: int) -> dict:
    """中央目录结束记录节点：给出目录位置、大小与注释长度。"""
    eocd_end = min(info["pos"] + EOCD_MIN_SIZE + info["comment"], size)
    return {
        "type": "record",
        "label": _M("中央目录结束记录"),
        "start": info["pos"],
        "end": eocd_end,
        "description": _join(
            _M("中央目录 @{:,}", info['cd_offset']),
            f"{info['cd_size']:,} B",
            _M("注释 {:,} B", info['comment']),
            "Zip64" if info["zip64"] else "",
        ),
        "truncated": bool(info["truncated"]),
        "value": ("hex", info["pos"], eocd_end),
    }


def _iter_root(ctx: dict):
    data, size = ctx["data"], ctx["size"]
    yield signature_descriptor(data, size)

    info = _eocd(ctx)
    if info is None:
        yield missing_eocd_descriptor(size)
        return

    yield central_directory_descriptor(info)
    yield eocd_descriptor(info, size)


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _iter_root(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    if kind == "entries":
        return _iter_entries(ctx, child[1])
    if kind == "entry":
        return _entry_children(ctx, child[1])
    return iter(())


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < 4 or bytes(data[0:4]) not in SIGNATURES:
        raise ZipStructureError(_M("不是有效的 ZIP 文件（文件头签名不符）"))
    return {"data": data, "size": size, "deadline": deadline}


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）ZIP 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=ZipStructureError,
        format="zip",
        references=ZIP_REFERENCES,
        empty_message=_M("文件为空，无法解析 ZIP 结构"),
        ctx_factory=_context,
        children=_children,
    )
