"""TIFF 派生 RAW（DNG / ARW / NEF）的公共结构层。

DNG、索尼 ARW 与尼康 NEF 都建立在 TIFF 6.0 之上，彼此的容器没有差别，差别只在
标签语义：IFD0 记录字节序与相机信息，RAW 传感器数据放在 SubIFD（标签 0x014A）
或主链的 IFD 里，预览图则是内嵌 JPEG（0x0201 / 0x0202）或 JPEG 压缩的条带。
条目、条带/瓦片与取值格式化完全复用 :mod:`tiff`，本模块只补三件事：

- 文件头：TIFF 头 + IFD0 里真正有含义的字段（字节序、相机厂商与型号、DNG 版本）；
- SubIFD：把 0x014A 的偏移数组展开成可继续下钻的 IFD 节点，并给出「全分辨率 /
  缩减分辨率（预览）」「CFA / LinearRaw」这类真实含义；
- 预览：从内嵌 JPEG 标签与 JPEG 压缩条带里取最大的一张可解码 JPEG。

容错与 TIFF 一致：所有偏移都夹在 ``[base, limit)`` 内，越界、截断只产出可读
说明或 truncated 节点，不抛原生越界异常。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app import i18n
from app.services import bytes_view, exif_tags
from app.structure.adapters import lazy_common, tiff
from app.structure.adapters.lazy_common import (
    ProbeDeadline,
    field_descriptor,
    jpeg_bytes,
    join_text as _join,
)
from app.structure.model import StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "小端": "Little endian",
    "大端": "Big endian",
    "TIFF 6.0 · IFD0 @ 0x{:X}": "TIFF 6.0 · IFD0 @ 0x{:X}",
    " · {} 个 SubIFD": " · SubIFDs: {}",
    "字节序": "Byte order",
    "魔数": "Magic number",
    "IFD0 偏移": "IFD0 offset",
    "相机厂商": "Camera make",
    "相机型号": "Camera model",
    "软件": "Software",
    "SubIFD {}": "SubIFD {}",
    "{} 个条目": "entries: {}",
    "（截断）": " (truncated)",
    "全分辨率": "Full resolution",
    "缩减分辨率（预览）": "Reduced resolution (preview)",
    "透明度蒙版": "Transparency mask",
    "光度解释": "Photometric",
    "位深 {}": "bits {}",
    "SubIFD 偏移 0x{:X} 越界，已截断": "SubIFD offset 0x{:X} out of range; truncated",
    "SubIFD 头被截断": "SubIFD header is truncated",
    "未找到可用的内嵌 JPEG 预览": "No usable embedded JPEG preview was found",
})

# SubIFDs（0x014A）：值是子 IFD 的偏移数组，DNG / TIFF-EP 的预览与 RAW 子 IFD 都挂在这里
SUB_IFD_TAG = 0x014A

# SubIFD 递归深度与单层个数上限：真实文件通常 1–3 层，这里只防畸形偏移成环
MAX_SUB_IFD_DEPTH = 4
MAX_SUB_IFDS = 64

# 摘要与预览用到的标签
_TAG_NEW_SUBFILE_TYPE = 0x00FE
_TAG_BITS_PER_SAMPLE = 0x0102
_TAG_COMPRESSION = 0x0103
_TAG_PHOTOMETRIC = 0x0106
_TAG_STRIP_OFFSETS = 0x0111
_TAG_STRIP_COUNTS = 0x0117
_TAG_TILE_OFFSETS = 0x0144
_TAG_TILE_COUNTS = 0x0145
_TAG_MAKE = 0x010F
_TAG_MODEL = 0x0110
_TAG_SOFTWARE = 0x0131
_TAG_JPEG_OFFSET = 0x0201
_TAG_JPEG_LENGTH = 0x0202

# JPEG 压缩：6 是 TIFF 6.0 的 old-style JPEG（CR2 的条带用它），7 是 DNG 预览用的
# new-style JPEG。两者都只是候选，是否可解码再由 jpeg_bytes 校验 SOF0/1/2 决定。
_JPEG_COMPRESSION = frozenset({6, 7})

# 单次预览最多检查的条带数，避免超长数组拖慢首次预览
_MAX_PREVIEW_STRIPS = 64

# 文件头里统一解释的 IFD0 标签
_COMMON_HEADER_TAGS: tuple[tuple[int, object], ...] = (
    (_TAG_MAKE, _M("相机厂商")),
    (_TAG_MODEL, _M("相机型号")),
    (_TAG_SOFTWARE, _M("软件")),
)


@dataclass(frozen=True)
class RawKind:
    """一种 TIFF 派生 RAW 的识别与展示参数。"""

    id: str
    # 文件头里的族名（双语）
    family: object
    # 文件头节点名：纯标识符，各格式固定，不翻译（DNG Header / ARW Header / …）
    header_label: str
    error_cls: type
    references: tuple
    empty_message: object
    # 不是有效 TIFF（字节序标记或魔数无效）时的可读错误
    invalid_message: object
    # 文件头额外解释的 IFD0 标签：(标签号, 名称)
    header_tags: tuple[tuple[int, object], ...] = ()
    # 扩展名校验：内容是否真的属于这一族，返回可读错误；None 表示通过
    validate: object = None


# ---------------------------------------------------------------------------
# 标签取值：文件头与摘要共用
# ---------------------------------------------------------------------------


def tag_layout(ctx: dict, pos: int, count: int, tag_id: int) -> dict | None:
    """在一个 IFD 里按标签号取条目布局。"""
    return tiff._find_entry(ctx, pos, count, tag_id)


def tag_scalar(ctx: dict, pos: int, count: int, tag_id: int):
    """标签首个元素的原始值（数值或 ASCII 首段）；缺失或不可读时返回 None。"""
    return tiff._first_scalar(ctx, tag_layout(ctx, pos, count, tag_id))


def tag_values(
    ctx: dict, pos: int, count: int, tag_id: int, max_items: int = 8
) -> list[int]:
    """标签的数值数组（如 SubIFD 偏移、条带偏移）；非数值或缺失时返回空列表。"""
    layout = tag_layout(ctx, pos, count, tag_id)
    if layout is None or layout["unknown"]:
        return []
    span = tiff._numeric_span(layout["value_len"], layout["type"], layout["count"])
    if span <= 0:
        return []
    return [
        tiff._numeric_at(ctx, layout["value_pos"], layout["type"], index)
        for index in range(min(span, max_items))
    ]


def _layout_text(ctx: dict, layout: dict | None) -> str:
    """条目值的可读文本：ASCII 原样、BYTE 数组点分（版本号）、其余取首个数值。"""
    if layout is None or layout["unknown"] or layout["value_len"] <= 0:
        return ""
    data = ctx["data"]
    if layout["type"] == 2:  # ASCII
        raw = bytes(
            data[
                layout["value_pos"]:
                layout["value_pos"] + min(layout["value_len"], 64)
            ]
        )
        return raw.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
    span = tiff._numeric_span(layout["value_len"], layout["type"], layout["count"])
    if span <= 0:
        return ""
    if layout["type"] == 1 and span > 1:
        # DNGVersion 这类 4 个 BYTE 的版本号按 1.4.0.0 展示
        return ".".join(
            str(data[layout["value_pos"] + index])
            for index in range(min(span, 4))
        )
    return str(tiff._numeric_at(ctx, layout["value_pos"], layout["type"], 0))


def tag_text(ctx: dict, pos: int, count: int, tag_id: int) -> str:
    """标签值的可读文本；缺失、未知类型或空值时返回空串。"""
    return _layout_text(ctx, tag_layout(ctx, pos, count, tag_id))


def camera_text(ctx: dict) -> str:
    """相机厂商与型号合成的一行文本（纯 ASCII 数据，不需要翻译）。"""
    count = ctx.get("ifd0_count") or 0
    if not count:
        return ""
    make = tag_text(ctx, ctx["ifd0"], count, _TAG_MAKE)
    model = tag_text(ctx, ctx["ifd0"], count, _TAG_MODEL)
    if make and model.startswith(make):
        return model
    return " ".join(part for part in (make, model) if part)


# ---------------------------------------------------------------------------
# IFD 摘要：在 TIFF 的「尺寸 / 压缩 / 条带数」之上补 RAW 侧的真实含义
# ---------------------------------------------------------------------------


def ifd_extras(ctx: dict, pos: int, count: int) -> list[object]:
    """RAW 侧的真实含义：位深、光度解释、子文件类型（全分辨率 / 预览）。"""
    extras: list[object] = []

    bits = tag_values(ctx, pos, count, _TAG_BITS_PER_SAMPLE, 4)
    if bits:
        extras.append(_M("位深 {}", "/".join(str(value) for value in bits)))

    photometric = tag_scalar(ctx, pos, count, _TAG_PHOTOMETRIC)
    if isinstance(photometric, int):
        meaning = exif_tags.lookup_meaning(_TAG_PHOTOMETRIC, photometric)
        extras.append(
            i18n.join(
                " ",
                _M("光度解释"),
                str(meaning) if meaning else str(photometric),
            )
        )

    # NewSubfileType 是按位标志（TIFF 6.0）：0x1 缩减分辨率（预览）、0x2 多页文档的
    # 单独一页、0x4 透明度蒙版。RAW 里真正会用到的是 0x1 与 0x4，先判蒙版再判预览。
    subfile = tag_scalar(ctx, pos, count, _TAG_NEW_SUBFILE_TYPE)
    if isinstance(subfile, int):
        if subfile & 0x4:
            extras.append(_M("透明度蒙版"))
        elif subfile & 0x1:
            extras.append(_M("缩减分辨率（预览）"))
        else:
            extras.append(_M("全分辨率"))
    return extras


def ifd_summary(ctx: dict, pos: int, count: int) -> object:
    """一个 IFD 的一行摘要：尺寸、压缩、光度解释、位深与子文件类型。"""
    return _join(tiff._ifd_summary(ctx, pos, count), *ifd_extras(ctx, pos, count))


def _enhance_ifd(ctx: dict, desc: dict) -> dict:
    """给主链 IFD 的描述补上 RAW 侧含义（tiff 只给尺寸 / 压缩 / 条带数）。"""
    child = desc.get("child")
    if desc.get("type") != "ifd" or not child or len(child) < 3:
        return desc
    extras = ifd_extras(ctx, desc["start"], child[2])
    if not extras:
        return desc
    description = desc.get("description", "")
    for extra in extras:
        description = description + " · " + extra
    return {**desc, "description": description}


# ---------------------------------------------------------------------------
# 文件头与 SubIFD
# ---------------------------------------------------------------------------


def _header_fields(ctx: dict, kind: RawKind) -> list[dict]:
    """文件头字段：TIFF 三件套 + 各格式在 IFD0 里登记的标签 + 相机三件套。"""
    data, base = ctx["data"], ctx["base"]
    little = ctx["little"]
    fields = [
        field_descriptor(
            data,
            _M("字节序"),
            base,
            2,
            _join("II" if little else "MM", _M("小端") if little else _M("大端")),
        ),
        field_descriptor(
            data,
            _M("魔数"),
            base + 2,
            2,
            _join(ctx["read16"](data, base + 2), "TIFF 6.0"),
        ),
        field_descriptor(
            data, _M("IFD0 偏移"), base + 4, 4, f"0x{ctx['ifd0']:X}"
        ),
    ]

    count = ctx.get("ifd0_count") or 0
    if count <= 0:
        return fields
    for tag_id, label in kind.header_tags + _COMMON_HEADER_TAGS:
        layout = tag_layout(ctx, ctx["ifd0"], count, tag_id)
        text = _layout_text(ctx, layout)
        if not text:
            continue
        fields.append(
            field_descriptor(
                data,
                label,
                layout["value_pos"],
                layout["value_len"],
                text,
            )
        )
    return fields


def header_descriptor(ctx: dict, kind: RawKind) -> dict:
    """文件头节点：一句摘要 + 逐字段的子项（取值都可点开看 Hex）。"""
    base, limit = ctx["base"], ctx["limit"]
    description = _join(
        kind.family,
        _M("小端") if ctx["little"] else _M("大端"),
        _M("TIFF 6.0 · IFD0 @ 0x{:X}", ctx["ifd0"]),
    )
    camera = camera_text(ctx)
    if camera:
        description = description + " · " + camera
    sub_ifds = ctx.get("sub_ifd_count") or 0
    if sub_ifds:
        description = description + _M(" · {} 个 SubIFD", sub_ifds)

    fields = _header_fields(ctx, kind)
    return {
        "type": "header",
        "label": kind.header_label,
        "start": base,
        "end": min(base + 8, limit),
        "description": description,
        "container": bool(fields),
        "has_children": bool(fields),
        "child": ("fields", fields) if fields else None,
    }


def _sub_ifd_offsets(ctx: dict, pos: int, count: int) -> list[int]:
    """一个 IFD 里 SubIFDs 标签给出的子 IFD 偏移（已按上限截断）。"""
    return tag_values(ctx, pos, count, SUB_IFD_TAG, MAX_SUB_IFDS)


def _sub_ifd_descriptor(ctx: dict, index: int, pos: int) -> dict:
    """一个 SubIFD 节点：条目仍可继续展开，越界/截断只给可读说明。"""
    label = _M("SubIFD {}", index)
    base, limit = ctx["base"], ctx["limit"]
    if pos < base + 8 or pos >= limit:
        return {
            "type": "ifd",
            "label": label,
            "start": limit,
            "end": limit,
            "description": _M("SubIFD 偏移 0x{:X} 越界，已截断", pos),
            "truncated": True,
        }
    info = tiff._ifd_info(ctx, pos)
    if info is None:
        return {
            "type": "ifd",
            "label": label,
            "start": pos,
            "end": limit,
            "description": _M("SubIFD 头被截断"),
            "truncated": True,
        }

    count, _next, _subs, truncated, span = info
    description = _M("{} 个条目", count)
    summary = ifd_summary(ctx, pos, count)
    if summary:
        description = _join(description, summary)
    if truncated:
        description = description + _M("（截断）")
    return {
        "type": "ifd",
        "label": label,
        "start": pos,
        "end": min(pos + span, limit),
        "description": description,
        "container": True,
        "has_children": count > 0,
        "truncated": truncated,
        "ctx": ctx,
        # SubIFD 里装的是标准图像标签，按 Image 表查名称
        "child": ("ifd", pos, count, "Image"),
    }


def _iter_sub_ifds(ctx: dict, desc: dict, seen: set, depth: int):
    """展开某个 IFD 的 SubIFD，并继续展开它们自己的 SubIFD。"""
    child = desc.get("child")
    if desc.get("type") != "ifd" or not child or len(child) < 3:
        return
    for index, offset in enumerate(_sub_ifd_offsets(ctx, desc["start"], child[2])):
        pos = ctx["base"] + offset
        if not offset or pos in seen:
            # 0 表示没有子 IFD；重复/成环的偏移直接跳过，交给主链的截断说明
            continue
        seen.add(pos)
        node = _sub_ifd_descriptor(ctx, index, pos)
        yield node
        if depth < MAX_SUB_IFD_DEPTH:
            yield from _iter_sub_ifds(ctx, node, seen, depth + 1)


def iter_ifd_nodes(ctx: dict):
    """枚举 IFD：主链（IFD0 / IFD1 …，含 Exif/GPS/Interop）与各自的 SubIFD。"""
    chain = list(tiff.iter_ifd_nodes(ctx))
    seen = {desc.get("start") for desc in chain}
    for desc in chain:
        enhanced = _enhance_ifd(ctx, desc)
        yield enhanced
        yield from _iter_sub_ifds(ctx, enhanced, seen, 1)


# ---------------------------------------------------------------------------
# 内嵌 JPEG 预览
# ---------------------------------------------------------------------------


def _jpeg_candidates(ctx: dict, pos: int, count: int):
    """一个 IFD 里的 JPEG 候选区间：内嵌 JPEG 标签 + JPEG 压缩的条带或瓦片。"""
    offset = tag_scalar(ctx, pos, count, _TAG_JPEG_OFFSET)
    length = tag_scalar(ctx, pos, count, _TAG_JPEG_LENGTH)
    if isinstance(offset, int) and isinstance(length, int):
        yield offset, length

    compression = tag_scalar(ctx, pos, count, _TAG_COMPRESSION)
    if compression not in _JPEG_COMPRESSION:
        return
    # DNG 的预览可以是 JPEG 压缩的瓦片（0x0144 / 0x0145），与条带一样成对出现
    for offset_tag, count_tag in (
        (_TAG_STRIP_OFFSETS, _TAG_STRIP_COUNTS),
        (_TAG_TILE_OFFSETS, _TAG_TILE_COUNTS),
    ):
        offsets = tag_values(ctx, pos, count, offset_tag, _MAX_PREVIEW_STRIPS)
        sizes = tag_values(ctx, pos, count, count_tag, _MAX_PREVIEW_STRIPS)
        yield from zip(offsets, sizes)


def preview_jpeg(path: Path, kind: RawKind) -> tuple[bytes, str]:
    """取文件里最大的完整内嵌 JPEG，供图片预览 Tab 直接出图。

    ``/raw`` 下发的是 RAW 容器本身，浏览器无法解码；这里按 IFD 里的真实偏移与
    长度取候选，校验 SOI/EOI 与可解码的帧标记后再返回 image/jpeg。无损 JPEG
    （SOF3）的 RAW 条带因此不会被误当成预览图。
    """
    with bytes_view.mapped(path) as data:
        ctx = context(kind, data, len(data), ProbeDeadline())
        best = b""
        for desc in iter_ifd_nodes(ctx):
            child = desc.get("child")
            if desc.get("type") != "ifd" or not child or len(child) < 3:
                continue
            for start, size in _jpeg_candidates(ctx, desc["start"], child[2]):
                raw = jpeg_bytes(data, start, start + size)
                if raw and len(raw) > len(best):
                    best = raw
    if not best:
        raise kind.error_cls(_M("未找到可用的内嵌 JPEG 预览"))
    return best, "image/jpeg"


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def context(
    kind: RawKind, data, size: int, deadline: ProbeDeadline | None = None
) -> dict:
    """校验 TIFF 头与各格式自己的标记，返回带 IFD0 摘要的解析上下文。"""
    ctx = tiff.context(data, 0, size, deadline)
    if ctx is None:
        raise kind.error_cls(kind.invalid_message)

    info = tiff._ifd_info(ctx, ctx["ifd0"])
    ctx["ifd0_count"] = info[0] if info is not None else 0
    ctx["sub_ifd_count"] = len(
        _sub_ifd_offsets(ctx, ctx["ifd0"], ctx["ifd0_count"])
    )
    ctx["kind"] = kind

    if kind.validate is not None:
        problem = kind.validate(ctx)
        if problem:
            raise kind.error_cls(problem)
    return ctx


def _root_children(ctx: dict):
    yield header_descriptor(ctx, ctx["kind"])
    yield from iter_ifd_nodes(ctx)


def children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _root_children(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    # 文件头的字段是预先构造好的描述符簇，不依赖再读文件
    if child[0] == "fields":
        return iter(child[1])
    return tiff.children(desc)


def build_tree(
    *,
    path: Path,
    pointer: str,
    offset: int,
    limit: int,
    want_value: bool,
    kind: RawKind,
) -> StructureResult:
    """构建（或按路径展开）TIFF 派生 RAW 的结构：每次只返回一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=kind.error_cls,
        format=kind.id,
        references=kind.references,
        empty_message=kind.empty_message,
        ctx_factory=lambda data, size, deadline: context(kind, data, size, deadline),
        children=children,
        resolve=tiff._resolve_value,
    )
