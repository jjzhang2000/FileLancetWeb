"""数据节点视图：按节点字节区间分页读 Hex、生成预览、解压后复用结构适配器。

结构树里的数据类节点（ZIP/EPUB 条目数据、PNG 块数据、JPEG 扫描数据、TIFF 的
Tag/Value/条带/瓦片、GIF 子块 …）不再在树里内联 hexdump，只保留偏移与大小；
用户点击后由前端在结构框下方打开「节点框」，按需请求：

- Hex：按节点区间分页读取，页大小与 Hex 视图一致（16 行 × 16 字节），复用
  ``bytes_view.format_hexdump`` 的地址对齐规则；读取一律夹在节点区间内；
- 预览：只有节点/条目显式声明为文本 / HTML / 图片时才提供（ZIP/EPUB 条目名、
  XMP 等已知资源、PDF 流用途）；图片按 image/* 返回可直接显示的内容，文本/HTML
  解码后返回文本，HTML 由前端放进无脚本的沙箱 iframe 渲染；超长内容截断并提示；
- 解压结构：压缩条目按需解压（绝不整包解压），再用现有结构适配器
  （XML / HTML / JSON / CSS / JPEG / PNG / GIF …）生成结构树，path / offset /
  limit / value 契约与文件结构完全一致；CDR 的 ``cmpr`` 压缩列表按 libcdr
  的 zlib 结构解压后直接解析 CDR 记录（不再套用文件格式适配器），偏移按
  「节点起点 + 解压内容相对偏移」换算参照地址。

预算与容错：解压输入沿用 ``zip_tree`` 的 8 MB 上限，预览图片 ≤ 8 MB、
预览文本 ≤ 256 KB、解压结构 ≤ 4 MB；CDR ``cmpr`` 另有单条流、块长度表与单次
请求总解压量三重上限；加密条目、超限、格式不支持都降级为可读错误
（``NodeViewError``），不抛原生异常，也不越界读取节点区间之外的字节。
"""

from __future__ import annotations

import os
import tempfile
import zlib
from pathlib import Path

from app.config import HEX_PAGE_SIZE, TEMP_DIR
from app import i18n
from app.services import bytes_view
from app.structure import registry
from app.structure.adapters import cdr, epub, lazy_common, rar, seven_zip, zip_tree
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
)
from app.structure.model import StructureResult

# 本模块自有文案（中文模板 → 英文模板）
_M = i18n.Catalog({
    "该节点没有可查看的数据内容": "This node has no viewable data",
    "条目已加密，无法解压": "The entry is encrypted and cannot be inflated",
    "{} 不支持解压": "{} cannot be inflated",
    "压缩数据损坏，无法解压": (
        "Compressed data is corrupt and cannot be inflated"
    ),
    "压缩数据 {:,} B 超过解压上限（{} MB）": (
        "Compressed data ({:,} B) exceeds the inflation limit ({} MB)"
    ),
    "流已加密，无法解码": "The stream is encrypted and cannot be decoded",
    "流数据损坏，无法解码": "Stream data is corrupt and cannot be decoded",
    "流过滤器 {} 暂不支持解码": "Stream filter {} cannot be decoded yet",
    "CDR 记录（解压）": "CDR records (inflated)",
    "条目已加密，无法解压预览（仅显示压缩后的字节）": (
        "The entry is encrypted; only the compressed bytes are shown"
    ),
    "解压结构为 zlib 压缩的 CDR 记录，Hex 显示压缩后的字节": (
        "The extracted structure is zlib-compressed CDR records; "
        "Hex shows the compressed bytes"
    ),
    "该节点数据没有可用的预览": "This node has no available preview",
    "图片 {:,} B 超过预览上限（{} MB）": (
        "Image ({:,} B) exceeds the preview limit ({} MB)"
    ),
    "节点数据为空，无法预览": "Node data is empty and cannot be previewed",
    "仅显示前 {} KB": "Only the first {} KB is shown",
    "资源路径为空": "Resource path is empty",
    "只允许读取压缩包内的图片资源": (
        "Only images inside the archive can be read"
    ),
    "解压结果为空，无法解析 CDR 记录": (
        "The inflated result is empty; CDR records cannot be parsed"
    ),
    "该节点不是压缩条目数据，无法生成解压结构": (
        "This node is not compressed entry data; "
        "no extracted structure can be built"
    ),
    "解压内容的格式不支持结构解析（{}）": (
        "The format of the inflated content does not support structure parsing ({})"
    ),
    "解压后 {:,} B 超过结构分析上限（{} MB）": (
        "Inflated size ({:,} B) exceeds the structure analysis limit ({} MB)"
    ),
    "解压结果为空，无法生成结构": (
        "The inflated result is empty; no structure can be built"
    ),
    "解压内容与格式签名不符": (
        "The inflated content does not match the format signature"
    ),
})

# 嗅探只读压缩数据的前 64 KB：解压出前 8 KB 足够判断图片签名（文本预览只看
# 条目名声明的类型，不再按内容嗅探）
SNIFF_INPUT_BYTES = 64 * 1024
SNIFF_OUTPUT_BYTES = 8 * 1024

# 预览与解压结构的体积上限
MAX_PREVIEW_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PREVIEW_TEXT_BYTES = 256 * 1024
MAX_STRUCTURE_BYTES = 4 * 1024 * 1024

# 图片内容签名（按顺序匹配，先命中先用）
_IMAGE_SIGNATURES = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"BM", "image/bmp"),
)

_DEFAULT_PREVIEW_MIMES = {
    "image": "image/jpeg",
    "html": "text/html",
    "text": "text/plain",
}

# 容器自带的解压器：ZIP/EPUB 走 inflate，RAR / 7z 交给各自适配器
_ARCHIVE_DECODERS = {
    "rar": rar.extract_bytes,
    "7z": seven_zip.extract_bytes,
}

# XML 兜底：扩展名不在注册表里（如 .ncx）时按内容首字符判断
_XML_HEAD_BYTES = 512


class NodeViewError(LazyStructureError):
    """节点数据无法按需读取（不是数据节点、加密、超限或格式不支持）。"""


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def _image_mime(head: bytes) -> str:
    """图片 MIME：只按内容签名判断（用于没有名字可依的真实图片数据）。"""
    for signature, mime in _IMAGE_SIGNATURES:
        if head.startswith(signature):
            return mime
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _structure_spec(name: str, head: bytes):
    """解压内容的格式适配器：先按条目名匹配，再按 XML 内容兜底。"""
    spec = registry.match(name or "entry.bin", "", None)
    if spec.paged_builder is None:
        spec = None
    elif spec.signatures and not any(
        head.startswith(signature) for signature in spec.signatures
    ):
        spec = None
    if spec is not None:
        return spec
    stripped = head[:_XML_HEAD_BYTES].lstrip(b"\xef\xbb\xbf \t\r\n")
    if stripped.startswith(b"<?xml") or stripped.startswith(b"<"):
        return registry.XML_FORMAT
    return None


def _resolve(builder, path: Path, pointer: str):
    """按节点路径定位数据节点，返回 (节点, 数据元信息)。"""
    result = builder(path, pointer, 0, 1, False)
    meta = result.root.extra.get("tree_data")
    if not isinstance(meta, dict):
        raise NodeViewError(_M("该节点没有可查看的数据内容"))
    return result.root, meta


def _head_bytes(data, node, meta) -> tuple[bytes, str]:
    """节点数据头部：压缩条目按需解压前若干字节，PDF 流按解码方式取头。

    普通字节节点直接切片；压缩条目只解压前 64 KB 输入 / 8 KB 输出；
    PDF 流同样只取前 64 KB 输入（Flate）或前 8 KB（未压缩 / 图片）用于嗅探。
    CDR ``cmpr`` 不解压、也没有预览，头字节留空。
    """
    if _cmpr(meta) is not None:
        return b"", ""

    archive = _archive(meta)
    if archive is not None:
        return _archive_bytes(data, archive, SNIFF_OUTPUT_BYTES)

    inflate = meta.get("inflate")
    if isinstance(inflate, dict):
        if meta.get("encrypted"):
            return b"", _M("条目已加密，无法解压")

        start, end = int(inflate["start"]), int(inflate["end"])
        raw = bytes(data[start:min(end, start + SNIFF_INPUT_BYTES)])
        method = int(inflate["method"])
        if method == 0:
            return raw, ""
        if method != 8:
            return b"", _M("{} 不支持解压", zip_tree._method_name(method))
        try:
            return zlib.decompressobj(-15).decompress(raw, SNIFF_OUTPUT_BYTES), ""
        except zlib.error:
            return b"", _M("压缩数据损坏，无法解压")

    stream = _pdf_stream(meta)
    if stream is not None:
        return _pdf_payload(data, stream, SNIFF_OUTPUT_BYTES, SNIFF_INPUT_BYTES)

    start = node.offset
    end = min(start + node.length, len(data))
    return bytes(data[start:end]), ""


def _entry_bytes(data, inflate: dict, limit: int) -> tuple[bytes, str]:
    """按需解压单个条目，输出夹在 limit 内；不解压整包、不越界。"""
    start, end = int(inflate["start"]), int(inflate["end"])
    compressed = max(0, end - start)
    if compressed > zip_tree.MAX_INFLATE_INPUT:
        return b"", _M(
            "压缩数据 {:,} B 超过解压上限（{} MB）",
            compressed,
            zip_tree.MAX_INFLATE_INPUT // (1024 * 1024),
        )
    return zip_tree._inflate(data, start, end, int(inflate["method"]), limit)


def _pdf_stream(meta: dict) -> dict | None:
    """PDF 流数据元信息（由 PDF 适配器写入 ``tree_data``）。"""
    stream = meta.get("pdf_stream")
    return stream if isinstance(stream, dict) else None


def _cmpr(meta: dict) -> dict | None:
    """CDR ``cmpr`` 压缩列表元信息（由 CDR 适配器写入 ``tree_data``）。"""
    cmpr = meta.get("cmpr")
    return cmpr if isinstance(cmpr, dict) else None


def _archive(meta: dict) -> dict | None:
    """RAR / 7z 条目的压缩数据元信息（由对应适配器写入 ``tree_data``）。"""
    archive = meta.get("archive")
    return archive if isinstance(archive, dict) else None


def _archive_bytes(data, archive: dict, limit: int) -> tuple[bytes, str]:
    """按适配器声明的方式取条目数据：上限由调用方给出，解压器内部再夹一次。"""
    decoder = _ARCHIVE_DECODERS.get(str(archive.get("format") or ""))
    if decoder is None:
        return b"", _M("{} 不支持解压", str(archive.get("format") or "未知格式"))
    if archive.get("encrypted"):
        return b"", _M("条目已加密，无法解压")
    return decoder(data, archive, limit)


def _is_compressed_entry(meta: dict) -> bool:
    """节点数据是否需要解压才能读（ZIP/EPUB 的 inflate 或 RAR / 7z 条目）。"""
    return isinstance(meta.get("inflate"), dict) or _archive(meta) is not None


def _pdf_payload(
    data, stream: dict, limit: int, input_limit: int | None = None
) -> tuple[bytes, str]:
    """PDF 流数据：按解码方式取可用字节，异常一律降级为可读说明。"""
    if stream.get("encrypted"):
        return b"", _M("流已加密，无法解码")
    start = max(0, min(int(stream.get("start") or 0), len(data)))
    end = max(start, min(int(stream.get("end") or 0), len(data)))
    decode = stream.get("decode") or "none"
    if decode in ("flate", "none"):
        span = min(end - start, input_limit or zip_tree.MAX_INFLATE_INPUT)
        raw = bytes(data[start:start + span])
        if decode == "none":
            return raw[:limit], ""
        try:
            return zlib.decompressobj().decompress(raw, limit), ""
        except zlib.error:
            return b"", _M("流数据损坏，无法解码")
    if decode == "image":
        return bytes(data[start:min(end, start + limit)]), ""
    names = ", ".join(stream.get("filters") or []) or "未知"
    return b"", _M("流过滤器 {} 暂不支持解码", names)


def _payload(data, node, meta, limit: int) -> tuple[bytes, str, int | None]:
    """节点数据：压缩条目 / PDF 流 / 普通字节节点统一口径。"""
    archive = _archive(meta)
    if archive is not None:
        raw, error = _archive_bytes(data, archive, limit)
        declared = archive.get("declared")
        return raw, error, declared if isinstance(declared, int) else None
    inflate = meta.get("inflate")
    if isinstance(inflate, dict):
        if meta.get("encrypted"):
            return b"", _M("条目已加密，无法解压"), None
        raw, error = _entry_bytes(data, inflate, limit)
        declared = inflate.get("declared")
        return raw, error, declared if isinstance(declared, int) else None
    stream = _pdf_stream(meta)
    if stream is not None:
        raw, error = _pdf_payload(data, stream, limit)
        declared = stream.get("declared")
        return raw, error, declared if isinstance(declared, int) else None
    # 普通字节节点：读取必须夹在节点区间内，绝不能借 limit 越过节点读到后续段
    span = min(max(0, node.length), limit)
    raw = bytes(data[node.offset:min(node.offset + span, len(data))])
    return raw, "", node.length


def _preview_capability(name: str, meta: dict, head: bytes) -> dict | None:
    """节点预览能力：只有节点/条目显式声明类型时才给预览。

    判据来自 ``tree_data.preview``（ZIP/EPUB 条目名、XMP 等已知资源由适配器
    写入）或 PDF 流的用途，不再按字节内容嗅探文本；量化表、扫描数据、条带、
    块、图层通道等字节节点因此只有 Hex（以及确实适用的解压结构）。
    """
    if meta.get("encrypted"):
        return None

    stream = _pdf_stream(meta)
    if stream is not None:
        if stream.get("encrypted"):
            return None
        decode = stream.get("decode") or "none"
        if decode == "image":
            return {
                "kind": "image",
                "mime": stream.get("mime") or "image/jpeg",
                "note": "",
            }
        if decode not in ("flate", "none"):
            return None

    kind = meta.get("preview")
    if kind in _DEFAULT_PREVIEW_MIMES:
        return {
            "kind": kind,
            "mime": str(meta.get("mime") or _DEFAULT_PREVIEW_MIMES[kind]),
            "note": "",
        }

    if stream is not None:
        # PDF 流按节点名声明用途：content.txt / metadata.xml / image.jpg …
        kind, mime = lazy_common.declared_preview(name)
        if kind in _DEFAULT_PREVIEW_MIMES:
            return {"kind": kind, "mime": mime, "note": ""}
        return None

    # 真实图片按内容签名兜底（如没有名字可依的 EXIF 缩略图）；文本不再嗅探
    mime = _image_mime(head)
    if mime:
        return {"kind": "image", "mime": mime, "note": ""}
    return None


def _structure_capability(name: str, meta: dict, head: bytes) -> dict | None:
    """解压结构能力：压缩条目数据、可解码的 PDF 流或 CDR cmpr 压缩列表。"""
    if _cmpr(meta) is not None:
        return {
            "format": "cdr",
            "label": "CDR 记录（解压）",
            "label_en": _M("CDR 记录（解压）").en,
            "page_size": DEFAULT_PAGE_SIZE,
        }
    stream = _pdf_stream(meta)
    if stream is not None:
        if stream.get("encrypted") or (stream.get("decode") or "none") not in ("flate", "none"):
            return None
        spec = _structure_spec(name, head)
        if spec is None:
            return None
        return {
            "format": spec.id,
            "label": spec.label,
            "label_en": spec.label_en,
            "page_size": DEFAULT_PAGE_SIZE,
        }
    if not _is_compressed_entry(meta) or meta.get("encrypted"):
        return None
    spec = _structure_spec(name, head)
    if spec is None:
        return None
    return {
        "format": spec.id,
        "label": spec.label,
        "label_en": spec.label_en,
        "page_size": DEFAULT_PAGE_SIZE,
    }


def node_info(builder, path: Path, pointer: str) -> dict:
    """节点信息：字节区间、Hex 页大小与可用的预览/解压结构能力。"""
    node, meta = _resolve(builder, path, pointer)
    name = str(meta.get("name") or node.label)
    with bytes_view.mapped(path) as data:
        head, error = _head_bytes(data, node, meta)

    note = error
    preview = None if error else _preview_capability(name, meta, head)
    structure = None if error else _structure_capability(name, meta, head)
    if meta.get("encrypted") and not note:
        note = _M("条目已加密，无法解压预览（仅显示压缩后的字节）")
    if _cmpr(meta) is not None and not note:
        note = _M("解压结构为 zlib 压缩的 CDR 记录，Hex 显示压缩后的字节")
    note_text, note_en = i18n.split(note)
    return {
        "path": pointer,
        "name": name,
        "offset": node.offset,
        "length": node.length,
        "page_size": HEX_PAGE_SIZE,
        "preview": preview,
        "structure": structure,
        "note": note_text,
        "note_en": note_en,
    }


def node_hex(
    builder, path: Path, pointer: str, offset: int = 0, length: int = HEX_PAGE_SIZE
) -> dict:
    """按节点区间分页读取 Hex：偏移相对节点起点，地址列仍取文件绝对偏移。"""
    node, _meta = _resolve(builder, path, pointer)
    total = max(0, node.length)
    relative = min(max(0, offset), total)
    span = min(max(1, length), total - relative) if relative < total else 0
    with bytes_view.mapped(path) as data:
        start = node.offset + relative
        raw = bytes(data[start:min(start + span, len(data))])
    return {
        "offset": relative,
        "absolute_offset": node.offset + relative,
        "total_size": total,
        "page_size": HEX_PAGE_SIZE,
        "bytes": list(raw),
        "ascii": "".join(chr(b) if 32 <= b <= 126 else "." for b in raw),
        "dump": bytes_view.format_hexdump(raw, node.offset + relative),
    }


def _html_preview(index: dict, name: str, text: str) -> tuple[str, bool]:
    """HTML 节点预览：与书籍预览同一套净化，图片换成包内资源直链或占位。

    ``node_view`` 与 ``epub_book`` 互相引用（书籍预览用节点预览的图片上限），
    因此在函数内延迟导入，避免模块级循环。
    """
    from app.structure import epub_book

    return epub_book.render_node_html(index, name, text)


def _archive_index(data) -> dict:
    """当前压缩包的条目索引：图片相对路径按同一份中央目录解析。"""
    ctx = {"data": data, "size": len(data), "deadline": ProbeDeadline()}
    return epub._entry_index(ctx)


def node_preview(builder, path: Path, pointer: str) -> dict:
    """节点预览：图片返回原始字节与 MIME，文本/HTML 返回解码后的文本。

    HTML（.html/.xhtml/.svg）先按书籍预览同一套白名单净化，再把 ``<img>``
    的相对地址以当前条目所在目录为基准解析成包内路径：包内图片交给前端按
    ``/node/resource`` 取，缺失/超限/外链换成可读占位，不发任何外部请求。
    """
    node, meta = _resolve(builder, path, pointer)
    name = str(meta.get("name") or node.label)
    inflate = meta.get("inflate")

    with bytes_view.mapped(path) as data:
        head, error = _head_bytes(data, node, meta)
        if error:
            raise NodeViewError(error)
        capability = _preview_capability(name, meta, head)
        if capability is None:
            raise NodeViewError(_M("该节点数据没有可用的预览"))

        if capability["kind"] == "image":
            raw, error, declared = _payload(data, node, meta, MAX_PREVIEW_IMAGE_BYTES)
            if isinstance(declared, int) and declared > MAX_PREVIEW_IMAGE_BYTES:
                raise NodeViewError(_M(
                    "图片 {:,} B 超过预览上限（{} MB）",
                    declared,
                    MAX_PREVIEW_IMAGE_BYTES // (1024 * 1024),
                ))
            if error:
                raise NodeViewError(error)
            if not raw:
                raise NodeViewError(_M("节点数据为空，无法预览"))
            return {
                "kind": "image",
                "mime": capability["mime"],
                "data": raw,
                "note": "",
            }

        raw, error, declared = _payload(data, node, meta, MAX_PREVIEW_TEXT_BYTES)
        if error:
            raise NodeViewError(error)
        text = raw.decode("utf-8", "replace").lstrip("\ufeff")
        truncated = (
            isinstance(declared, int) and declared > len(raw)
        ) or len(raw) >= MAX_PREVIEW_TEXT_BYTES
        if capability["kind"] == "html":
            # 包内 HTML 才有可解析的相对资源；普通数据节点按无索引处理（给占位）
            index = _archive_index(data) if isinstance(inflate, dict) else {}
            text, html_truncated = _html_preview(index, name, text)
            truncated = truncated or html_truncated

    return {
        "kind": capability["kind"],
        "mime": capability["mime"],
        "text": text,
        "truncated": truncated,
        "note": (
            _M("仅显示前 {} KB", MAX_PREVIEW_TEXT_BYTES // 1024).zh
            if truncated
            else ""
        ),
        "note_en": (
            _M("仅显示前 {} KB", MAX_PREVIEW_TEXT_BYTES // 1024).en
            if truncated
            else ""
        ),
    }


def node_resource(path: Path, resource_path: str) -> tuple[bytes, str]:
    """按包内路径取节点框预览用到的图片资源：只服务图片，缺失/超限给可读原因。

    路径沿用 ``epub._resolve_href`` 的同一套口径（百分号解码、去掉查询串与
    锚点、``..`` 折叠），只按中央目录精确查找条目，读不到包外文件；外链与
    ``data:`` 直接拒绝，任何请求都不会出站。
    """
    from app.structure import epub_book

    raw = (resource_path or "").strip()
    if not raw:
        raise NodeViewError(_M("资源路径为空"))
    if "://" in raw or raw.lower().startswith("data:"):
        raise NodeViewError(_M("只允许读取压缩包内的图片资源"))
    return epub_book.resource(path, epub._resolve_href("", raw))


def _write_temp(raw: bytes, name: str) -> Path:
    """把解压结果落到项目临时目录，供现有结构适配器按路径解析。"""
    suffix = _suffix(name)
    if not suffix or len(suffix) > 8:
        suffix = ".bin"
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="node-", suffix=suffix, dir=str(TEMP_DIR))
    with os.fdopen(fd, "wb") as handle:
        handle.write(raw)
    return Path(tmp)


def _cmpr_structure(
    path: Path,
    node,
    inner: str,
    offset: int,
    limit: int,
    want_value: bool,
) -> StructureResult:
    """CDR ``cmpr`` 列表：解压记录流与块长度表，再按 CDR 记录惰性展开。

    解压上限由 ``cdr.decode_cmpr`` 统一把关；超限或损坏时返回只含说明节点的
    结果，不抛异常（解压结构 Tab 仍可看到可读原因）。偏移按「节点起点 +
    解压内容相对偏移」换算参照地址。
    """
    total = max(0, node.length)
    with bytes_view.mapped(path) as data:
        end = min(node.offset + total, len(data))
        records, lengths, note = cdr.decode_cmpr(
            data, node.offset, end, limit=MAX_STRUCTURE_BYTES
        )
    if note:
        result = cdr.build_cmpr_notice(note, total)
        _rebase_offsets(result.root, node.offset)
        return result
    if not records:
        result = cdr.build_cmpr_notice(
            _M("解压结果为空，无法解析 CDR 记录"), total
        )
        _rebase_offsets(result.root, node.offset)
        return result

    tmp = _write_temp(records, "records.cdr")
    try:
        result = cdr.build_records_result(
            tmp,
            lengths,
            inner,
            max(0, offset),
            min(max(1, limit), MAX_PAGE_SIZE),
            want_value,
        )
    finally:
        tmp.unlink(missing_ok=True)
    _rebase_offsets(result.root, node.offset)
    return result


def node_structure(
    builder,
    path: Path,
    pointer: str,
    inner: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """压缩条目 / PDF 流 / CDR cmpr 列表按需解码后生成结构树。"""
    node, meta = _resolve(builder, path, pointer)
    inflate = meta.get("inflate")
    stream = _pdf_stream(meta)
    cmpr = _cmpr(meta)
    if not _is_compressed_entry(meta) and stream is None and cmpr is None:
        raise NodeViewError(_M("该节点不是压缩条目数据，无法生成解压结构"))
    if meta.get("encrypted"):
        raise NodeViewError(_M("条目已加密，无法解压"))

    if cmpr is not None:
        return _cmpr_structure(path, node, inner, offset, limit, want_value)

    name = str(meta.get("name") or node.label)
    with bytes_view.mapped(path) as data:
        head, error = _head_bytes(data, node, meta)
        if error:
            raise NodeViewError(error)
        spec = _structure_spec(name, head)
        if spec is None:
            raise NodeViewError(_M(
                "解压内容的格式不支持结构解析（{}）", name or "未知名称"
            ))

        raw, error, declared = _payload(data, node, meta, MAX_STRUCTURE_BYTES)
        if isinstance(declared, int) and declared > MAX_STRUCTURE_BYTES:
            raise NodeViewError(_M(
                "解压后 {:,} B 超过结构分析上限（{} MB）",
                declared,
                MAX_STRUCTURE_BYTES // (1024 * 1024),
            ))
        if error:
            raise NodeViewError(error)
        if not raw:
            raise NodeViewError(_M("解压结果为空，无法生成结构"))
        if isinstance(declared, int) and declared > len(raw):
            raise NodeViewError(_M(
                "解压后 {:,} B 超过结构分析上限（{} MB）",
                declared,
                MAX_STRUCTURE_BYTES // (1024 * 1024),
            ))

    if spec.signatures and not any(
        raw.startswith(signature) for signature in spec.signatures
    ):
        raise NodeViewError(_M("解压内容与格式签名不符"))

    tmp = _write_temp(raw, name)
    try:
        result = spec.paged_builder(
            tmp,
            inner,
            max(0, offset),
            min(max(1, limit), MAX_PAGE_SIZE),
            want_value,
        )
    finally:
        tmp.unlink(missing_ok=True)

    # 解压内容里的偏移是相对值，换算成以节点数据起点为基准的参照地址后再下发
    _rebase_offsets(result.root, node.offset)
    return result


def _rebase_offsets(node, base: int) -> None:
    """把解压结构里的相对偏移换算成「节点基准 + 相对偏移」的参照地址。

    deflate 条目解压后的字节在文件里并不连续，这个地址只用于和 Hex 的基准
    对齐展示，不代表可跳转的真实位置；stored 条目则就是字节的真实位置。
    """
    node.offset += base
    for child in node.children:
        _rebase_offsets(child, base)
