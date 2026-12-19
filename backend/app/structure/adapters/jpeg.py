"""JPEG 结构适配器：按路径展开段与扫描，每次只返回一层子项。

和 ``json_tree`` 同一套契约：mmap 只读映射 + 字节级扫描，一次只返回目标节点
的一层直接子项，子项只带名称、类型、值预览与字节区间；展开时再按路径取下一
层，段内字节按需取值（hexdump 或注释文本）。EXIF 段复用 TIFF 适配器展开 IFD，
所有读取都夹在 APP1 段边界内。

容错约定（不再出现 Python 越界异常）：

- 段头不足、段长非法、段长超出文件末尾时，节点照常产出并带 ``truncated`` 标记；
- 内容不是 JPEG（缺少 SOI）时抛 ``JpegStructureError``，由路由转成可读的 400；
- 单个扫描段跳过大小时受探测预算约束，超时则该段长度未知（显示「—」）。
"""

from __future__ import annotations

import time
from pathlib import Path

from app.services import bytes_view
from app.structure.adapters import lazy_common, tiff
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    PROBE_SECONDS,
    TOTAL_PROBE_SECONDS,
    LazyStructureError,
    ScanTimeout,
)
from app.structure.model import (
    NodeKind,
    StructureReference,
    StructureResult,
)

JPEG_REFERENCES = (
    StructureReference(label="JFIF v1.02", url="https://www.w3.org/Graphics/JPEG/jfif3.pdf"),
    StructureReference(label="ITU-T T.81", url="https://www.itu.int/rec/T-REC-T.81"),
    StructureReference(
        label="EXIF 2.3",
        url="https://www.cipa.jp/std/documents/e/DC-008-2012_E.pdf",
    ),
)

# 标记名称映射
_MARKER_NAMES: dict[int, str] = {
    0xD8: "SOI",
    0xD9: "EOI",
    0xDA: "SOS",
    0xDB: "DQT",
    0xDC: "DNL",
    0xDD: "DRI",
    0xDE: "DHP",
    0xDF: "EXP",
    0xC0: "SOF0",
    0xC1: "SOF1",
    0xC2: "SOF2",
    0xC3: "SOF3",
    0xC4: "DHT",
    0xC5: "SOF5",
    0xC6: "SOF6",
    0xC7: "SOF7",
    0xC8: "JPG",
    0xC9: "SOF9",
    0xCA: "SOF10",
    0xCB: "SOF11",
    0xCC: "DAC",
    0xCD: "SOF13",
    0xCE: "SOF14",
    0xCF: "SOF15",
    0xE0: "APP0",
    0xE1: "APP1",
    0xE2: "APP2",
    0xE3: "APP3",
    0xE4: "APP4",
    0xE5: "APP5",
    0xE6: "APP6",
    0xE7: "APP7",
    0xE8: "APP8",
    0xE9: "APP9",
    0xEA: "APP10",
    0xEB: "APP11",
    0xEC: "APP12",
    0xED: "APP13",
    0xEE: "APP14",
    0xEF: "APP15",
    0xFE: "COM",
    0x01: "TEM",
    0xD0: "RST0",
    0xD1: "RST1",
    0xD2: "RST2",
    0xD3: "RST3",
    0xD4: "RST4",
    0xD5: "RST5",
    0xD6: "RST6",
    0xD7: "RST7",
}

# APP 标记描述
_APP_DESCRIPTIONS: dict[int, str] = {
    0xE0: "JFIF 格式标识",
    0xE1: "EXIF 元数据",
    0xE2: "ICC 色彩配置 / FPXR",
    0xE3: "Photoshop IRB",
    0xEB: "Adobe XMP",
    0xEC: "Adobe Photoshop",
    0xED: "Photoshop 3D / IPTC",
    0xEE: "Adobe 版权信息",
}

# DQT 采样精度
_DQT_PRECISIONS = {0: "8-bit", 1: "16-bit"}

# DQT 每张表的数据字节数：8-bit 为 64，16-bit 为 128
_DQT_PAYLOAD_BYTES = {0: 64, 1: 128}

_ROOT_TYPE = "jpeg"
_ROOT_LABEL = "JPEG"


class JpegStructureError(LazyStructureError):
    """JPEG 结构无法解析（不是 JPEG、格式错误或路径不存在）。"""


class _Deadline:
    """单个子项的探测预算：请求方在每次取子项前刷新，扫描侧据此放弃。"""

    def __init__(self) -> None:
        self.at: float | None = None

    def due(self) -> bool:
        return self.at is not None and time.perf_counter() > self.at


def _marker_name(marker: int) -> str:
    return _MARKER_NAMES.get(marker, f"0x{marker:02X}")


def _read_be16(data, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def _data_descriptor(
    data, label: str, start: int, end: int, description: str | None = None
) -> dict:
    """字节节点描述符：统一 hexdump 预览 + 按需取值区间（预览上限 1K）。"""
    length = max(0, end - start)
    text, truncated = lazy_common.hex_descriptor(length, description)
    return {
        "type": "data",
        "label": label,
        "start": start,
        "end": end,
        "description": text,
        "preview": bytes_view.format_range(
            data, start, length, lazy_common.HEX_PREVIEW_BYTES
        ),
        "truncated": truncated,
        "value": ("hex", start, end),
    }


# ---------------------------------------------------------------------------
# 段扫描
# ---------------------------------------------------------------------------


def _scan_end(ctx: dict, start: int) -> int:
    """从 start 起扫描熵编码数据，返回下一个非 RST/填充标记的位置。

    找不到结束标记时返回文件末尾（不为截断文件少算最后一个字节）；
    超过单次探测预算时抛 ``ScanTimeout``，由调用方把长度标为未知。
    """
    data, size, deadline = ctx["data"], ctx["size"], ctx["deadline"]
    pos = start
    steps = 0
    while pos < size:
        idx = data.find(b"\xff", pos, size)
        if idx == -1 or idx + 1 >= size:
            return size
        nxt = data[idx + 1]
        # 0x00 为字节填充，RST 标记紧随数据，均不结束扫描
        if nxt != 0x00 and not 0xD0 <= nxt <= 0xD7:
            return idx
        pos = idx + 2
        steps += 1
        if steps & 0xFFF == 0 and deadline.due():
            raise ScanTimeout
    return size


def _iter_segments(ctx: dict):
    """惰性枚举 JPEG 段：每产出一段时才计算该段结束位置。"""
    data, size = ctx["data"], ctx["size"]
    yield {
        "type": "segment",
        "label": "SOI",
        "start": 0,
        "end": 2,
        "description": "FF D8 · 文件起始标记",
        "value": ("hex", 0, 2),
    }

    pos = 2
    while pos < size - 1:
        marker_pos = data.find(b"\xff", pos, size - 1)
        if marker_pos == -1:
            return
        marker = data[marker_pos + 1]

        # 跳过填充的 0xFF 字节
        if marker == 0xFF:
            pos = marker_pos + 1
            continue

        # TEM 与 RST 均无长度字段
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            name = _marker_name(marker)
            note = "临时标记" if marker == 0x01 else "重启标记"
            end = min(marker_pos + 2, size)
            yield {
                "type": "segment",
                "label": name,
                "start": marker_pos,
                "end": end,
                "description": f"FF {marker:02X} · {note}",
                "value": ("hex", marker_pos, end),
            }
            pos = end
            continue

        # EOI
        if marker == 0xD9:
            end = min(marker_pos + 2, size)
            yield {
                "type": "segment",
                "label": "EOI",
                "start": marker_pos,
                "end": end,
                "description": "FF D9 · 文件结束标记",
                "value": ("hex", marker_pos, end),
            }
            return

        # 长度字段不完整：文件在段头处结束
        if marker_pos + 4 > size:
            yield {
                "type": "segment",
                "label": _marker_name(marker),
                "start": marker_pos,
                "end": size,
                "description": f"FF {marker:02X} · 段头被截断",
                "truncated": True,
                "value": ("hex", marker_pos, size),
            }
            return

        seg_length = _read_be16(data, marker_pos + 2)
        if seg_length < 2:
            end = min(marker_pos + 2, size)
            yield {
                "type": "segment",
                "label": _marker_name(marker),
                "start": marker_pos,
                "end": end,
                "description": f"FF {marker:02X} · 段长非法（{seg_length}），已跳过",
                "truncated": True,
                "value": ("hex", marker_pos, end),
            }
            pos = end
            continue

        payload_start = marker_pos + 4
        declared_end = marker_pos + 2 + seg_length
        payload_end = min(declared_end, size)
        truncated = declared_end > size

        # SOS：头部之后是熵编码数据，需要扫描到下一个非 RST 标记
        if marker == 0xDA:
            header_len = max(0, payload_end - payload_start)
            try:
                scan_end = size if truncated else _scan_end(ctx, payload_end)
            except ScanTimeout:
                yield {
                    "type": "segment",
                    "label": "SOS",
                    "start": marker_pos,
                    "end": payload_end,
                    "description": "FF DA · 压缩数据过大，长度未计算",
                    "container": True,
                    "has_children": header_len > 0,
                    "truncated": True,
                    "child": ("sos", payload_start, header_len, payload_end, 0),
                }
                return
            data_len = max(0, scan_end - payload_end)
            yield {
                "type": "segment",
                "label": "SOS",
                "start": marker_pos,
                "end": max(scan_end, payload_end),
                "description": f"FF DA · 扫描数据（{data_len} B）",
                "container": True,
                "has_children": header_len > 0 or data_len > 0,
                "truncated": truncated,
                "child": ("sos", payload_start, header_len, payload_end, data_len),
            }
            pos = max(scan_end, payload_end)
            continue

        yield _segment_descriptor(
            ctx, marker_pos, marker, payload_start, payload_end, truncated
        )
        pos = payload_end


def _segment_descriptor(
    ctx: dict,
    marker_pos: int,
    marker: int,
    payload_start: int,
    payload_end: int,
    truncated: bool,
) -> dict:
    """普通段（APPn / DQT / DHT / SOF / COM / DRI 等）的描述符。"""
    data = ctx["data"]
    payload_len = max(0, payload_end - payload_start)
    desc = ""
    child: tuple | None = None
    has_children = False
    value: tuple | None = None
    cut = truncated

    if 0xE0 <= marker <= 0xEF:
        desc = _APP_DESCRIPTIONS.get(marker, "")
        if (
            marker == 0xE0
            and payload_len >= 8
            and data[payload_start:payload_start + 5] == b"JFIF\x00"
        ):
            ver_major = data[payload_start + 5]
            ver_minor = data[payload_start + 6]
            unit = data[payload_start + 7]
            desc = f"JFIF v{ver_major}.{ver_minor}"
            if unit == 1:
                desc += " (dpi)"
            elif unit == 2:
                desc += " (dpcm)"
        elif marker == 0xE1 and payload_len >= 6:
            ident = data[payload_start:payload_start + 6]
            if ident == b"Exif\x00\x00":
                tctx = tiff.context(data, payload_start + 6, payload_len - 6)
                if tctx is None:
                    desc = "EXIF 元数据（TIFF 头无效）"
                else:
                    desc = "EXIF 元数据"
                    child = ("tiff", tctx)
                    has_children = True
            elif ident == b"http:/":
                desc = "XMP 扩展数据"
        if child is None and payload_len > 0:
            child = ("raw", payload_start, payload_end)
            has_children = True
    elif marker == 0xDB:  # DQT
        tables = _dqt_tables(data, payload_start, payload_len)
        desc = f"{len(tables)} 张量化表" if tables else "量化表"
        if tables:
            child = ("tables", tables)
            has_children = True
    elif marker == 0xC4:  # DHT
        desc = "霍夫曼表"
        if payload_len > 0:
            child = ("raw", payload_start, payload_end)
            has_children = True
    elif marker == 0xFE:  # COM
        text = lazy_common.decode(
            data,
            payload_start,
            min(payload_end, payload_start + lazy_common.PREVIEW_MAX_BYTES),
        ).rstrip("\x00")
        shown, cut = lazy_common.preview(text) if text else ("", False)
        desc = f"注释: {shown}" if shown else "注释"
        value = ("text", payload_start, payload_end)
    elif marker == 0xDD:  # DRI
        if payload_len >= 2:
            desc = f"重启间隔 {_read_be16(data, payload_start)} MCU"
        child = ("raw", payload_start, payload_end)
        has_children = True
    elif payload_len > 0:
        child = ("raw", payload_start, payload_end)
        has_children = True

    head = f"FF {marker:02X}"
    return {
        "type": "segment",
        "label": _marker_name(marker),
        "start": marker_pos,
        "end": payload_end,
        "description": f"{head} · {desc}" if desc else head,
        "container": has_children,
        "has_children": has_children,
        "truncated": cut,
        "child": child,
        "value": value,
    }


def _dqt_tables(data, start: int, length: int) -> list[dict]:
    """按真实精度切分量化表：8-bit 表 65 字节，16-bit 表 129 字节。"""
    tables: list[dict] = []
    pos = start
    end = start + length
    while pos < end:
        precision = (data[pos] >> 4) & 0x0F
        table_id = data[pos] & 0x0F
        body = _DQT_PAYLOAD_BYTES.get(precision)
        if body is None or pos + 1 + body > end:
            # 精度未知或表不完整：不构造半个表
            break
        tables.append({
            "type": "table",
            "label": f"表 {table_id}",
            "start": pos,
            "end": pos + 1 + body,
            "description": f"{_DQT_PRECISIONS[precision]} 量化表",
            "container": True,
            "has_children": True,
            "child": ("raw", pos + 1, pos + 1 + body),
        })
        pos += 1 + body
    return tables


# ---------------------------------------------------------------------------
# 子项枚举
# ---------------------------------------------------------------------------


def _raw_descriptors(data, start: int, end: int):
    yield _data_descriptor(data, "Data", start, end)


def _sos_descriptors(
    data, header_start: int, header_len: int, data_start: int, data_len: int
):
    if header_len > 0:
        components = data[header_start] if header_len >= 1 else 0
        yield _data_descriptor(
            data,
            "Header",
            header_start,
            header_start + header_len,
            f"SOS 头部（{components} 个颜色分量）",
        )
    if data_len > 0:
        yield _data_descriptor(
            data,
            "Data",
            data_start,
            data_start + data_len,
            f"压缩图像数据（{data_len} B）",
        )


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _iter_segments(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    data = ctx["data"]
    if kind == "raw":
        return _raw_descriptors(data, child[1], child[2])
    if kind == "sos":
        return _sos_descriptors(data, child[1], child[2], child[3], child[4])
    if kind == "tables":
        return iter(child[1])
    if kind == "tiff":
        return tiff.iter_children(child[1])
    if kind in ("ifd", "entry"):
        # TIFF 内部节点交给 TIFF 适配器展开
        return tiff.children(desc)
    return iter(())


def _locate(ctx: dict, indices: list[int]) -> dict:
    """按子项序号逐层定位目标节点。"""
    node: dict | None = None
    for index in indices:
        if node is not None and not node.get("has_children"):
            raise JpegStructureError("节点路径不存在")
        found: dict | None = None
        for position, child in enumerate(_children(ctx, node)):
            if position == index:
                found = child
                break
        if found is None:
            raise JpegStructureError("节点路径不存在")
        node = found
    return node


def _paced(source, deadline: _Deadline, total_deadline: float):
    """在每次取子项前刷新单子项预算，让扫描侧能及时放弃。"""
    while True:
        deadline.at = min(time.perf_counter() + PROBE_SECONDS, total_deadline)
        item = next(source, None)
        if item is None:
            return
        yield item


def _resolve_value(data, spec: tuple) -> tuple[str, bool]:
    """取目标节点的完整值：条目值按标签类型格式化，字节区间按 hexdump。"""
    if spec[0] == "tag":
        return tiff.format_entry_value(
            data, spec[1], spec[2], spec[3], spec[4], spec[5]
        )
    return lazy_common.resolve_value(data, spec)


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
    """构建（或按路径展开）JPEG 结构：每次只返回目标节点的一层子项。"""
    total_size = path.stat().st_size
    if total_size == 0:
        raise JpegStructureError("文件为空，无法解析 JPEG 结构")

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    indices = lazy_common.parse_indices(pointer)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    deadline = _Deadline()
    value: str | None = None
    value_truncated = False

    with bytes_view.mapped(path) as data:
        if total_size < 2 or data[0] != 0xFF or data[1] != 0xD8:
            raise JpegStructureError("不是有效的 JPEG 文件（缺少 SOI 标记）")

        ctx = {"data": data, "size": total_size, "deadline": deadline}
        target = _locate(ctx, indices) if indices else None

        if want_value:
            spec = (target or {}).get("value")
            if spec is None:
                raise JpegStructureError("该节点没有可展开的值")
            value, value_truncated = _resolve_value(data, spec)

        descriptors: list[dict] = []
        has_more = False
        next_offset = offset
        if not want_value:
            descriptors, has_more, next_offset = lazy_common.page_descriptors(
                _paced(_children(ctx, target), deadline, total_deadline),
                offset,
                limit,
            )
        child_nodes = [
            lazy_common.node_from(
                desc, lazy_common.child_pointer(pointer, offset + i)
            )
            for i, desc in enumerate(descriptors)
        ]

    if target is None:
        root_desc = {
            "type": _ROOT_TYPE,
            "label": _ROOT_LABEL,
            "start": 0,
            "end": total_size,
            "description": "按需展开",
            "container": True,
            "has_children": True,
        }
    else:
        root_desc = target

    root = lazy_common.node_from(root_desc, pointer)
    root.children = child_nodes

    return StructureResult(
        format="jpeg",
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(JPEG_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=next_offset,
        value=value,
        value_truncated=value_truncated,
    )
