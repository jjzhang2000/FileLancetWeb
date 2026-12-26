"""PSD 结构适配器：文件头、颜色模式数据、图像资源、图层与蒙版、图像数据。

和 ``png`` / ``tiff`` 同一套契约：mmap 只读映射 + 按段长度顺序推进，一次只返回
目标节点的一层直接子项；子项只带名称、类型、值预览与字节区间，展开时再按路径
取下一层，资源块、通道数据等大块只给偏移与大小（``tree_data``），内容由节点框
按需读取。

层级：

- 根 → File Header / Color Mode Data / Image Resources / Layer and Mask
  Information / Image Data；
- Image Resources → 逐块资源（``8BIM`` + 资源 ID），带各资源 ID 的中文说明，
  缩略图 / ICC / XMP 等大块作为数据节点；
- Layer and Mask Information → Layer Info（逐图层记录 → 边界 / 混合模式 /
  通道数据 / 附加信息）+ Global Layer Mask + 附加信息块；
- Image Data → 压缩方式 + 原始数据或（RLE 时）行字节数表 / 扫描行数据。

容错约定（不出现 Python 越界异常）：

- 各段长度越界、段被截断、图层记录不完整、通道数据越界时照常产出节点并标
  truncated，描述里给出可读原因；
- 内容不是 PSD（签名不是 ``8BPS``）时抛 ``PsdStructureError``，由路由转成可读 400；
- PSB（版本 2）与 PSD 共用同一套层级，只在长度字段宽度上分路：图层与蒙版段长度、
  图层信息长度、图层 extra data 长度、通道数据长度、蒙版与混合范围长度、附加信息
  块长度按 8 字节读，颜色模式与图像资源段长度仍是 4 字节（见 :func:`_length_width`）。
"""

from __future__ import annotations

import time
from pathlib import Path

from app.services import bytes_view
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    TOTAL_PROBE_SECONDS,
    LazyStructureError,
    ProbeDeadline,
)
from app.structure.model import (
    NodeKind,
    StructureReference,
    StructureResult,
)

PSD_REFERENCES = (
    StructureReference(
        label="Photoshop 文件格式规范",
        url="https://www.adobe.com/devnet-apps/photoshop/fileformatashtml/",
    ),
)

SIGNATURE = b"8BPS"
SIGNATURE_LEN = len(SIGNATURE)

# 文件头固定 26 字节
FILE_HEADER_SIZE = 26

VERSION_PSD = 1
VERSION_PSB = 2

_ROOT_TYPE = "psd"
_ROOT_LABEL = "PSD"

# 颜色模式
_COLOR_MODES: dict[int, str] = {
    0: "位图",
    1: "灰度",
    2: "索引色",
    3: "RGB",
    4: "CMYK",
    5: "多通道",
    7: "双色调",
    8: "Lab",
    9: "灰度 16 位",
}

# 通道 ID
_CHANNEL_IDS: dict[int, str] = {
    -1: "透明通道",
    -2: "用户蒙版",
    -3: "真实用户蒙版",
    0: "红 / 青",
    1: "绿 / 洋红",
    2: "蓝 / 黄",
    3: "黑 / Alpha",
}

# 混合模式键
_BLEND_KEYS: dict[bytes, str] = {
    b"norm": "正常",
    b"diss": "溶解",
    b"dark": "变暗",
    b"mul ": "正片叠底",
    b"idiv": "颜色加深",
    b"lbrn": "线性加深",
    b"dkCl": "深色",
    b"lite": "变亮",
    b"scrn": "滤色",
    b"div ": "颜色减淡",
    b"lddg": "线性减淡",
    b"lgCl": "浅色",
    b"over": "叠加",
    b"sLit": "柔光",
    b"hLit": "强光",
    b"vLit": "亮光",
    b"lLit": "线性光",
    b"pLit": "点光",
    b"hMix": "实色混合",
    b"diff": "差值",
    b"smud": "排除",
    b"fsub": "减去",
    b"fdiv": "划分",
    b"hue ": "色相",
    b"sat ": "饱和度",
    b"colr": "颜色",
    b"lum ": "明度",
    b"pass": "穿透",
}

# 图像数据压缩方式
_COMPRESSIONS: dict[int, str] = {
    0: "原始数据",
    1: "RLE 压缩",
    2: "ZIP 压缩（无预测）",
    3: "ZIP 压缩（带预测）",
}

# 图像资源 ID → 中文说明（覆盖常见资源；未列出的按十六进制原样给出）
_RESOURCE_IDS: dict[int, str] = {
    1000: "Photoshop 2.0 图像信息（旧版）",
    1001: "Mac 打印管理信息",
    1002: "Mac 页面格式",
    1005: "分辨率信息",
    1006: "Alpha 通道名称",
    1007: "显示信息",
    1008: "标题 / 说明",
    1009: "背景色",
    1010: "打印标志",
    1011: "打印标志信息",
    1012: "打印缩放",
    1013: "像素纵横比",
    1014: "网格与参考线",
    1015: "缩略图（旧版）",
    1016: "版权标志",
    1017: "URL",
    1018: "缩略图",
    1019: "全局光源角度",
    1021: "ICC 色彩配置文件",
    1022: "Photoshop 5.0 图像信息",
    1024: "IPTC-NAA 记录",
    1028: "JPEG 缩略图（旧版）",
    1029: "版权标志（旧版）",
    1030: "联系人信息",
    1032: "轮廓线信息",
    1034: "URL 列表（旧版）",
    1036: "缩略图（Photoshop 4.0）",
    1037: "全局光源角度信息",
    1039: "ICC 配置文件（未嵌入）",
    1041: "ICC 未标记配置文件",
    1042: "工作色彩空间",
    1044: "Unicode Alpha 通道名称",
    1045: "分辨率信息（16/32 位）",
    1047: "图层组 ID 种子",
    1049: "全局光源高度",
    1050: "切片信息",
    1054: "URL 列表",
    1057: "版本信息",
    1058: "缩略图（新版）",
    1059: "Alpha 标识符",
    1060: "XMP 元数据",
    1061: "图层选择 ID",
    1062: "版权说明",
    1064: "像素纵横比（新版）",
    1065: "图层组信息",
    1069: "图层组开关",
    1070: "色彩采样资源",
    1071: "测量比例",
    1072: "时间轴信息",
    1073: "切片信息（新版）",
    1075: "路径选择状态",
    2000: "路径记录",
    2001: "剪贴路径名称",
    2002: "剪贴路径名称（Unicode）",
    2999: "原始文档名称",
}

# 附加图层信息（tagged block）键 → 中文说明
_EXTRA_KEYS: dict[bytes, str] = {
    b"luni": "图层名称（Unicode）",
    b"lyid": "图层 ID",
    b"lsct": "分节分隔符（图层组）",
    b"lclr": "图层颜色",
    b"lyvr": "图层版本",
    b"lnsr": "图层名称（旧版）",
    b"Txt2": "文字引擎数据",
    b"TySh": "文字图层数据",
    b"SoLd": "智能对象（放置）",
    b"PlLd": "智能对象（旧版）",
    b"vmsk": "图层矢量蒙版",
    b"vsms": "图层矢量蒙版（存储）",
    b"fxrp": "效果参考点",
    b"lmfx": "图层效果",
    b"lfx2": "图层效果（新版）",
    b"pths": "路径数据",
    b"shmd": "元数据块",
    b"Mt16": "图层蒙版（16 位）",
}

# 资源 / 图层记录的扫描上限：超出即停止并标截断，避免超大文件首屏被拖死
_MAX_RESOURCES = 500
_MAX_LAYERS = 500
_MAX_EXTRA_BLOCKS = 200


class PsdStructureError(LazyStructureError):
    """PSD 结构无法解析（不是 PSD、格式错误或路径不存在）。"""


def _read_u16(data, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def _read_u32(data, offset: int) -> int:
    return (
        (data[offset] << 24)
        | (data[offset + 1] << 16)
        | (data[offset + 2] << 8)
        | data[offset + 3]
    )


def _read_i16(data, offset: int) -> int:
    value = _read_u16(data, offset)
    return value - 0x1_0000 if value & 0x8000 else value


def _read_i32(data, offset: int) -> int:
    value = _read_u32(data, offset)
    return value - 0x1_0000_0000 if value & 0x8000_0000 else value


def _read_u64(data, offset: int) -> int:
    return (_read_u32(data, offset) << 32) | _read_u32(data, offset + 4)


def _read_length(data, offset: int, width: int) -> int:
    """按版本读长度字段：PSD 4 字节、PSB 8 字节。"""
    return _read_u64(data, offset) if width == 8 else _read_u32(data, offset)


def _length_width(ctx: dict) -> int:
    """当前文档的长度字段宽度（PSB 为 8，其余为 4）。"""
    return 8 if _layout(ctx)["psb"] else 4


def _data_descriptor(
    label: str, start: int, end: int, description: str, node_type: str = "data"
) -> dict:
    """数据节点描述符：只给字节区间，hexdump 由节点框按需分页读取。"""
    return {
        "type": node_type,
        "label": label,
        "start": start,
        "end": end,
        "description": lazy_common.data_text(max(0, end - start), description),
        "data": {"name": label},
    }


def _field(data, label: str, pos: int, length: int, text: str) -> dict:
    """头部字段节点：区间夹在文件内，值按需 hexdump。"""
    end = min(pos + length, len(data))
    return {
        "type": "field",
        "label": label,
        "start": pos,
        "end": end,
        "description": text,
        "value": ("hex", pos, end),
    }


def _section(
    data, size: int, pos: int, label: str, width: int = 4
) -> tuple[int, int, int, bool, str]:
    """读段长度：返回 (数据起点, 数据终点, 下一段位置, 是否截断, 说明)。

    长度字段 PSD 为 4 字节、PSB 为 8 字节（由 ``width`` 指定）。长度越界时终点夹到
    文件末尾，并把下一段位置也压到末尾，避免按错误偏移继续读到无意义的内容。
    """
    if pos + width > size:
        return size, size, size, True, f"{label}长度字段被截断"
    declared = _read_length(data, pos, width)
    start = pos + width
    end = min(start + declared, size)
    if start + declared > size:
        # 越界：仍保留可解析的区间，但下一段从文件末尾开始，不再按错误偏移下钻
        return start, end, size, True, f"{label}声明 {declared:,} B，超出文件末尾"
    return start, end, end, False, ""


def _pascal(data, pos: int, limit: int, pad: int) -> tuple[str, int]:
    """读 Pascal 字符串：返回 (文本, 下一个位置)。

    ``pad`` 为对齐单位（PSD 图层名为 4、资源名为 2）：包含长度字节在内的整段
    按 ``pad`` 向上取整，与规范一致。
    """
    if pos >= limit:
        return "", pos
    length = data[pos]
    start = pos + 1
    end = min(start + length, limit)
    text = bytes(data[start:end]).decode("latin-1", "replace")
    total = 1 + length
    if pad > 1:
        total = ((total + pad - 1) // pad) * pad
    return text, min(pos + total, limit)


def _name_of(key: bytes) -> str:
    return key.decode("latin-1", "replace").strip()


# ---------------------------------------------------------------------------
# 布局：一次算出各段区间
# ---------------------------------------------------------------------------


def _layout(ctx: dict) -> dict:
    """解析 26 字节文件头与各段长度，返回区间与摘要（结果按请求缓存）。"""
    cached = ctx.get("layout")
    if cached is not None:
        return cached

    data, size = ctx["data"], ctx["size"]
    lay: dict = {
        "size": size,
        "truncated": False,
        "psb": False,
        "version": 0,
        "summary": "",
        "header": {"start": 0, "end": min(FILE_HEADER_SIZE, size), "fields": [], "note": ""},
        "sections": [],
        "width": 0,
        "height": 0,
        "channels": 0,
        "depth": 0,
        "mode": 0,
    }
    ctx["layout"] = lay
    fields: list[dict] = lay["header"]["fields"]

    if size >= 4:
        fields.append(_field(data, "Signature", 0, 4, "8BPS · Photoshop 文档"))
    if size >= 6:
        version = _read_u16(data, 4)
        lay["version"] = version
        lay["psb"] = version == VERSION_PSB
        if version == VERSION_PSB:
            # PSB 的尺寸与图层上限比 PSD 大一个数量级，头部直接体现
            version_text = "2（PSB 大文件）· 上限 300000 px / 30000 图层"
        elif version == VERSION_PSD:
            version_text = "1（PSD）· 上限 30000 px / 8000 图层"
        else:
            version_text = f"{version}（未知版本）"
        fields.append(_field(data, "Version", 4, 2, version_text))
    if size >= 12:
        fields.append(_field(data, "Reserved", 6, 6, "6 B 保留区（应为 0）"))
    if size >= 14:
        lay["channels"] = _read_u16(data, 12)
        fields.append(_field(data, "通道数", 12, 2, f"{lay['channels']}"))
    if size >= 18:
        lay["height"] = _read_u32(data, 14)
        fields.append(_field(data, "高度", 14, 4, f"{lay['height']:,} px"))
    if size >= 22:
        lay["width"] = _read_u32(data, 18)
        fields.append(_field(data, "宽度", 18, 4, f"{lay['width']:,} px"))
    if size >= 24:
        lay["depth"] = _read_u16(data, 22)
        fields.append(_field(data, "位深", 22, 2, f"{lay['depth']} 位"))
    if size >= 26:
        lay["mode"] = _read_u16(data, 24)
        fields.append(
            _field(
                data, "颜色模式", 24, 2,
                _COLOR_MODES.get(lay["mode"], f"模式 {lay['mode']}"),
            )
        )

    if size < FILE_HEADER_SIZE:
        lay["truncated"] = True
        lay["header"]["note"] = f"文件头被截断（只有 {size} B，应为 26 B）"
        return lay

    parts = [
        f"{lay['width']:,} × {lay['height']:,} px",
        f"{lay['depth']} 位",
        _COLOR_MODES.get(lay["mode"], f"模式 {lay['mode']}"),
        f"{lay['channels']} 通道",
    ]
    if lay["psb"]:
        parts.append("PSB")
    lay["summary"] = " · ".join(part for part in parts if part)

    pos = FILE_HEADER_SIZE
    # 长度字段宽度：PSD 4 字节；PSB 的颜色模式与图像资源段仍是 4 字节，
    # 只有「图层与蒙版信息」段长度扩到 8 字节
    for label, key, width in (
        ("颜色模式数据", "color-mode", 4),
        ("图像资源", "resources", 4),
        ("图层与蒙版信息", "layer-mask", 8 if lay["psb"] else 4),
    ):
        start, end, next_pos, cut, note = _section(data, size, pos, label, width)
        lay["sections"].append(
            {"key": key, "label": label, "start": start, "end": end, "note": note}
        )
        if cut:
            lay["truncated"] = True
        pos = next_pos

    lay["sections"].append(
        {"key": "image-data", "label": "图像数据", "start": min(pos, size), "end": size, "note": ""}
    )
    return lay


# ---------------------------------------------------------------------------
# 图像资源
# ---------------------------------------------------------------------------


def _resource_blocks(ctx: dict, start: int, end: int) -> tuple[list[dict], int, bool]:
    """扫描资源块：返回 (块列表, 停止位置, 是否截断)。

    只读块头与声明长度，不读资源内容；块头非法、超出段尾或数量超过上限即停止。
    块结构：``8BIM`` + 2 字节 ID + Pascal 名称（补齐偶数）+ 4 字节长度 + 数据
    （补齐偶数）。
    """
    data, limit = ctx["data"], min(end, ctx["size"])
    blocks: list[dict] = []
    pos = start
    cut = False
    while pos + 12 <= limit:
        if len(blocks) >= _MAX_RESOURCES or ctx["deadline"].due():
            cut = True
            break
        signature = bytes(data[pos:pos + 4])
        if signature not in (b"8BIM", b"MeSa", b"AgHg", b"PHUT", b"DCSR"):
            cut = True
            break
        res_id = _read_u16(data, pos + 4)
        name, name_end = _pascal(data, pos + 6, limit, 2)
        if name_end + 4 > limit:
            cut = True
            break
        declared = _read_u32(data, name_end)
        data_start = name_end + 4
        data_end = min(data_start + declared, limit)
        overrun = data_start + declared > limit
        block_end = min(data_end + (declared & 1), limit)
        blocks.append(
            {
                "id": res_id,
                "name": name,
                "start": pos,
                "data_start": data_start,
                "data_end": data_end,
                "end": block_end,
                "declared": declared,
                "truncated": overrun,
            }
        )
        pos = block_end
        if overrun:
            cut = True
            break
    return blocks, pos, cut


def _resource_descriptor(block: dict) -> dict:
    meaning = _RESOURCE_IDS.get(block["id"], "未知资源")
    parts = [meaning]
    if block["name"]:
        parts.append(f'"{block["name"]}"')
    if block["truncated"]:
        parts.append(
            f"声明 {block['declared']:,} B，超出段尾（已截断）"
        )
    node = _data_descriptor(
        f"0x{block['id']:04X}",
        block["data_start"],
        block["data_end"],
        " · ".join(parts),
        "resource",
    )
    node["container"] = False
    node["has_children"] = False
    if block["truncated"]:
        node["truncated"] = True
    return node


# ---------------------------------------------------------------------------
# 图层信息
# ---------------------------------------------------------------------------


def _layer_records(
    ctx: dict, start: int, end: int, count: int
) -> tuple[list[dict], int, bool]:
    """顺序解析图层记录：返回 (记录列表, 记录区结束位置, 是否截断)。

    通道数据紧跟在全部记录之后，因此这里只解析记录本身（含名称与附加信息块），
    通道数据区间由 :func:`_attach_channel_data` 再算。PSB 的通道数据长度、蒙版与
    混合范围长度、附加信息长度、记录 extra data 长度都是 8 字节（PSD 为 4 字节）。
    """
    data = ctx["data"]
    width = _length_width(ctx)
    limit = min(end, ctx["size"])
    pos = start
    records: list[dict] = []
    truncated = False

    for index in range(count):
        if len(records) >= _MAX_LAYERS or ctx["deadline"].due():
            truncated = True
            break
        if pos + 16 > limit:
            truncated = True
            break
        top = _read_i32(data, pos)
        left = _read_i32(data, pos + 4)
        bottom = _read_i32(data, pos + 8)
        right = _read_i32(data, pos + 12)
        record_start = pos
        pos += 16
        if pos + 2 > limit:
            truncated = True
            break
        channel_count = _read_u16(data, pos)
        pos += 2
        channel_field = 2 + width
        if channel_count > 64 or pos + channel_count * channel_field > limit:
            truncated = True
            break
        channels = []
        for _ in range(channel_count):
            cid = _read_i16(data, pos)
            clen = _read_length(data, pos + 2, width)
            channels.append((cid, clen))
            pos += channel_field
        if pos + 12 > limit:
            truncated = True
            break
        blend_pos = pos
        blend_key = bytes(data[pos + 4:pos + 8])
        pos += 8
        opacity = data[pos]
        clipping = data[pos + 1]
        pos += 4
        if pos + width > limit:
            truncated = True
            break
        extra_len = _read_length(data, pos, width)
        pos += width
        extra_end = min(pos + extra_len, limit)
        extra_cut = pos + extra_len > limit
        extra_blocks: list[dict] = []

        cursor = pos
        # 图层蒙版数据 + 混合范围：各自带一个版本宽度的长度字段
        for _ in range(2):
            if cursor + width > extra_end:
                break
            length = _read_length(data, cursor, width)
            cursor = min(cursor + width + length, extra_end)
        name, cursor = _pascal(data, cursor, extra_end, 4)
        block_head = 8 + width
        while cursor + block_head <= extra_end:
            if len(extra_blocks) >= _MAX_EXTRA_BLOCKS:
                extra_cut = True
                break
            key = bytes(data[cursor + 4:cursor + 8])
            block_len = _read_length(data, cursor + 8, width)
            block_end = min(cursor + block_head + block_len, extra_end)
            extra_blocks.append(
                {
                    "key": key,
                    "start": cursor,
                    "data_start": cursor + block_head,
                    "end": block_end,
                }
            )
            cursor = block_end if block_end > cursor else cursor + block_head

        records.append(
            {
                "index": index,
                "start": record_start,
                "end": extra_end,
                "bounds": (top, left, bottom, right),
                "channels": channels,
                "blend_pos": blend_pos,
                "blend_key": blend_key,
                "opacity": opacity,
                "clipping": clipping,
                "name": name,
                "extra": extra_blocks,
                "truncated": extra_cut,
                "channel_data": [],
            }
        )
        pos = extra_end
        if extra_cut:
            truncated = True
            break

    return records, pos, truncated


def _attach_channel_data(
    records: list[dict], start: int, end: int
) -> bool:
    """按记录顺序挂上通道数据区间：返回是否越界截断。"""
    cursor = start
    limit = end
    truncated = False
    for record in records:
        spans = []
        for cid, declared in record["channels"]:
            data_end = min(cursor + declared, limit)
            overrun = cursor + declared > limit
            spans.append((cid, cursor, data_end, overrun))
            cursor = data_end
            if overrun:
                truncated = True
                break
        record["channel_data"] = spans
        if truncated:
            # 越界后不再按声明长度继续推进，避免区间互相重叠
            break
    return truncated


def _channel_descriptor(
    data, cid: int, start: int, end: int, overrun: bool
) -> dict:
    label = f"通道 {cid}"
    name = _CHANNEL_IDS.get(cid, "未知通道")
    parts = [name]
    if end - start >= 2:
        compression = _read_u16(data, start)
        parts.append(_COMPRESSIONS.get(compression, f"压缩方式 {compression}"))
    else:
        parts.append("压缩方式字段被截断")
    if overrun:
        parts.append("通道数据越界（已截断）")
    node = _data_descriptor(label, start, end, " · ".join(parts), "channel")
    if overrun:
        node["truncated"] = True
    return node


def _layer_descriptor(data, record: dict) -> dict:
    top, left, bottom, right = record["bounds"]
    width = max(0, right - left)
    height = max(0, bottom - top)
    blend = _BLEND_KEYS.get(record["blend_key"], _name_of(record["blend_key"]))
    parts = [
        f'"{record["name"]}"' if record["name"] else "未命名图层",
        f"{width} × {height} px",
        f"({left}, {top}) → ({right}, {bottom})",
        f"{blend} · 不透明度 {record['opacity']}%",
    ]
    if record["clipping"]:
        parts.append("剪贴图层")
    if record["truncated"]:
        parts.append("记录被截断")
    return {
        "type": "layer",
        "label": f"图层 {record['index']}",
        "start": record["start"],
        "end": record["end"],
        "description": " · ".join(parts),
        "container": True,
        "has_children": True,
        "truncated": record["truncated"],
        "child": ("layer", record),
    }


def _layer_children(ctx: dict, record: dict):
    data = ctx["data"]
    top, left, bottom, right = record["bounds"]
    width = max(0, right - left)
    height = max(0, bottom - top)
    yield {
        "type": "field",
        "label": "边界",
        "start": record["start"],
        "end": min(record["start"] + 16, ctx["size"]),
        "description": f"({left}, {top}) → ({right}, {bottom}) · {width} × {height} px",
        "value": ("hex", record["start"], min(record["start"] + 16, ctx["size"])),
    }
    blend_pos = record["blend_pos"]
    blend_end = min(blend_pos + 8, ctx["size"])
    blend = _BLEND_KEYS.get(record["blend_key"], _name_of(record["blend_key"]))
    yield {
        "type": "field",
        "label": "混合模式",
        "start": blend_pos,
        "end": blend_end,
        "description": f"{blend} · 不透明度 {record['opacity']}%"
        + (" · 剪贴图层" if record["clipping"] else ""),
        "value": ("hex", blend_pos, blend_end),
    }
    for cid, start, end, overrun in record["channel_data"]:
        yield _channel_descriptor(data, cid, start, end, overrun)
    for block in record["extra"]:
        key = block["key"]
        meaning = _EXTRA_KEYS.get(key, f"附加信息 {_name_of(key)}")
        yield _data_descriptor(
            f"{_name_of(key) or '????'}", block["data_start"], block["end"], meaning, "additional-info"
        )


def _layer_info_children(ctx: dict, start: int, end: int):
    """图层记录列表：先读图层计数，再逐个产出记录节点。"""
    data, size = ctx["data"], ctx["size"]
    limit = min(end, size)
    if start + 2 > limit:
        yield {
            "type": "layer-info",
            "label": "图层计数",
            "start": start,
            "end": limit,
            "description": "图层计数被截断",
            "truncated": True,
        }
        return
    signed = _read_i16(data, start)
    count = abs(signed)
    records, records_end, truncated = _layer_records(ctx, start + 2, limit, count)
    channel_cut = _attach_channel_data(records, records_end, limit)

    if not records:
        yield {
            "type": "layer-info",
            "label": f"{count} 个图层",
            "start": start,
            "end": limit,
            "description": f"图层记录无法解析（{count} 个图层，已截断）",
            "truncated": True,
        }
        return
    for record in records:
        if channel_cut and not record["channel_data"]:
            record["truncated"] = True
        yield _layer_descriptor(data, record)
    if len(records) < count:
        yield {
            "type": "layer-info",
            "label": "剩余图层",
            "start": records_end,
            "end": limit,
            "description": f"仅解析 {len(records)} / {count} 个图层记录（已截断）",
            "truncated": True,
        }


# ---------------------------------------------------------------------------
# 各段子项
# ---------------------------------------------------------------------------


def _color_mode_children(ctx: dict, start: int, end: int):
    """颜色模式数据：索引色给出调色板颜色项，其余给出数据节点。"""
    data = ctx["data"]
    length = max(0, end - start)
    if not length:
        return
    mode = _layout(ctx)["mode"]
    if mode == 2 and length % 3 == 0:
        for index in range(length // 3):
            pos = start + index * 3
            yield {
                "type": "color",
                "label": f"颜色 {index}",
                "start": pos,
                "end": pos + 3,
                "description": f"#{data[pos]:02X}{data[pos + 1]:02X}{data[pos + 2]:02X}",
                "value": ("hex", pos, pos + 3),
            }
        return
    yield _data_descriptor("Data", start, end, f"颜色模式数据 · 模式 {mode}")


def _resource_children(ctx: dict, start: int, end: int):
    blocks, stop, cut = _resource_blocks(ctx, start, end)
    for block in blocks:
        yield _resource_descriptor(block)
    if cut:
        yield {
            "type": "resource",
            "label": "剩余资源",
            "start": min(stop, ctx["size"]),
            "end": min(end, ctx["size"]),
            "description": "资源块无法继续解析或超过扫描上限（已截断）",
            "truncated": True,
        }


def _layer_mask_children(ctx: dict, start: int, end: int):
    """图层与蒙版信息：Layer Info → Global Layer Mask → 附加信息块。

    Layer Info 长度在 PSB 里是 8 字节；Global Layer Mask 的段长度两种版本都是
    4 字节（结构固定且不会超过 4GB）；附加信息块长度 PSB 为 8 字节。
    """
    data, size = ctx["data"], ctx["size"]
    width = _length_width(ctx)
    limit = min(end, size)
    pos = start
    if pos + width > limit:
        yield {
            "type": "layer-info",
            "label": "Layer Info",
            "start": min(pos, size),
            "end": limit,
            "description": "图层与蒙版信息被截断",
            "truncated": True,
        }
        return
    if pos + width <= limit:
        li_len = _read_length(data, pos, width)
        li_start = pos + width
        li_end = min(li_start + li_len, limit)
        li_cut = li_start + li_len > limit
        if not li_len:
            yield {
                "type": "layer-info",
                "label": "Layer Info",
                "start": pos,
                "end": li_start,
                "description": "无图层信息",
            }
        else:
            count = (
                abs(_read_i16(data, li_start)) if li_start + 2 <= li_end else 0
            )
            yield {
                "type": "layer-info",
                "label": "Layer Info",
                "start": pos,
                "end": li_end,
                "description": f"{count} 个图层"
                + ("（图层信息被截断）" if li_cut else ""),
                "container": True,
                "has_children": True,
                "truncated": li_cut,
                "child": ("layer-info", li_start, li_end),
            }
        pos = li_end
        if li_cut:
            return

    if pos + 4 <= limit:
        gm_len = _read_u32(data, pos)
        gm_start = pos + 4
        gm_end = min(gm_start + gm_len, limit)
        gm_cut = gm_start + gm_len > limit
        yield _data_descriptor(
            "Global Layer Mask",
            gm_start,
            gm_end,
            "全局图层蒙版信息" + ("（已截断）" if gm_cut else ""),
            "global-mask",
        )
        if gm_cut:
            yield {
                "type": "global-mask",
                "label": "剩余蒙版信息",
                "start": gm_end,
                "end": limit,
                "description": "全局蒙版信息越界（已截断）",
                "truncated": True,
            }
            return
        pos = gm_end

    # 附加图层信息：``8BIM`` + 4 字节键 + 版本宽度长度（PSB 8 字节）+ 数据
    block_head = 8 + width
    count = 0
    while pos + block_head <= limit:
        if count >= _MAX_EXTRA_BLOCKS or ctx["deadline"].due():
            yield {
                "type": "additional-info",
                "label": "剩余附加信息",
                "start": pos,
                "end": limit,
                "description": "附加信息过多，已停止解析（截断）",
                "truncated": True,
            }
            return
        key = bytes(data[pos + 4:pos + 8])
        block_len = _read_length(data, pos + 8, width)
        data_start = pos + block_head
        data_end = min(data_start + block_len, limit)
        overrun = data_start + block_len > limit
        meaning = _EXTRA_KEYS.get(key, f"附加信息 {_name_of(key)}")
        node = _data_descriptor(
            _name_of(key) or "????", data_start, data_end, meaning, "additional-info"
        )
        if overrun:
            node["truncated"] = True
        yield node
        count += 1
        if overrun:
            return
        pos = data_end


def _image_data_children(ctx: dict, start: int, end: int):
    """图像数据：压缩方式 + 原始数据，或 RLE 的行字节数表与扫描行数据。"""
    data, size = ctx["data"], ctx["size"]
    limit = min(end, size)
    if start + 2 > limit:
        yield {
            "type": "field",
            "label": "压缩方式",
            "start": start,
            "end": limit,
            "description": "压缩方式字段被截断",
            "truncated": True,
        }
        return
    compression = _read_u16(data, start)
    yield {
        "type": "field",
        "label": "压缩方式",
        "start": start,
        "end": start + 2,
        "description": _COMPRESSIONS.get(compression, f"压缩方式 {compression}"),
        "value": ("hex", start, start + 2),
    }
    layout = _layout(ctx)
    body_start = start + 2
    if compression == 1 and layout["height"] and layout["channels"]:
        # RLE：先按通道 × 行给出每行压缩字节数，再是扫描行数据
        unit = 4 if layout["psb"] else 2
        rows = layout["channels"] * layout["height"]
        table_end = min(body_start + rows * unit, limit)
        cut = body_start + rows * unit > limit
        yield _data_descriptor(
            "行字节数表",
            body_start,
            table_end,
            f"{layout['channels']} 通道 × {layout['height']:,} 行 × {unit} B"
            + ("（已截断）" if cut else ""),
        )
        if table_end < limit:
            yield _data_descriptor(
                "扫描行数据",
                table_end,
                limit,
                "RLE 压缩后的扫描行" + ("（行字节数表被截断）" if cut else ""),
            )
        return
    if body_start < limit:
        yield _data_descriptor(
            "Data",
            body_start,
            limit,
            _COMPRESSIONS.get(compression, f"压缩方式 {compression}"),
        )


def _section_descriptor(ctx: dict, section: dict) -> dict:
    """按段类型构造节点描述符。"""
    data, size = ctx["data"], ctx["size"]
    key = section["key"]
    start, end = section["start"], min(section["end"], size)
    length = max(0, end - start)
    note = section["note"]
    layout = _layout(ctx)
    if key == "color-mode":
        desc = (
            f"{length:,} B · 索引色调色板"
            if layout["mode"] == 2
            else f"{length:,} B"
        )
        if not length:
            desc = "无颜色模式数据"
        return {
            "type": "color-mode-data",
            "label": "Color Mode Data",
            "start": min(start, size),
            "end": end,
            "description": desc + (f"（{note}）" if note else ""),
            "container": length > 0,
            "has_children": length > 0,
            "truncated": bool(note),
            "child": ("color-mode", start, end) if length else None,
        }
    if key == "resources":
        blocks, _pos, cut = _resource_blocks(ctx, start, end)
        desc = f"{len(blocks)} 个资源，共 {length:,} B"
        if cut:
            desc = f"至少 {len(blocks)} 个资源，共 {length:,} B（未扫描完）"
        if not length:
            desc = "无图像资源"
        return {
            "type": "image-resources",
            "label": "Image Resources",
            "start": min(start, size),
            "end": end,
            "description": desc + (f"（{note}）" if note else ""),
            "container": length > 0,
            "has_children": length > 0,
            "truncated": bool(note) or cut,
            "child": ("resources", start, end) if length else None,
        }
    if key == "layer-mask":
        return {
            "type": "layer-mask",
            "label": "Layer and Mask Information",
            "start": min(start, size),
            "end": end,
            "description": (f"{length:,} B" if length else "无图层与蒙版信息")
            + (f"（{note}）" if note else ""),
            "container": length > 0,
            "has_children": length > 0,
            "truncated": bool(note),
            "child": ("layer-mask", start, end) if length else None,
        }
    # 图像数据：压缩方式决定子项
    compression = _read_u16(data, start) if start + 2 <= end else None
    desc = f"{length:,} B"
    if compression is not None:
        desc = f"{_COMPRESSIONS.get(compression, f'压缩方式 {compression}')} · {length:,} B"
    return {
        "type": "image-data",
        "label": "Image Data",
        "start": min(start, size),
        "end": end,
        "description": desc,
        "container": length > 0,
        "has_children": length > 0,
        "truncated": length == 0,
        "child": ("image-data", start, end) if length else None,
    }


def _children(ctx: dict, desc: dict | None):
    """根（desc 为 None）或某个节点的子项迭代器。"""
    if desc is None:
        return _root_children(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    if kind == "header-fields":
        return iter(child[1])
    if kind == "color-mode":
        return _color_mode_children(ctx, child[1], child[2])
    if kind == "resources":
        return _resource_children(ctx, child[1], child[2])
    if kind == "layer-mask":
        return _layer_mask_children(ctx, child[1], child[2])
    if kind == "layer-info":
        return _layer_info_children(ctx, child[1], child[2])
    if kind == "layer":
        return _layer_children(ctx, child[1])
    if kind == "image-data":
        return _image_data_children(ctx, child[1], child[2])
    return iter(())


def _header_descriptor(ctx: dict) -> dict:
    """26 字节文件头：字段 + 文档摘要（PSB 在摘要里标出大文件版本）。"""
    lay = _layout(ctx)
    header = lay["header"]
    fields = header["fields"]
    desc = lay["summary"] or header["note"] or "26 B · PSD 文件头"
    if header["note"]:
        desc = header["note"]
    return {
        "type": "header",
        "label": "File Header",
        "start": header["start"],
        "end": header["end"],
        "description": desc,
        "container": bool(fields),
        "has_children": bool(fields),
        "truncated": bool(header["note"]),
        "child": ("header-fields", fields) if fields else None,
    }


def _root_children(ctx: dict):
    """根子项：先文件头，再各段（PSB 与 PSD 段顺序一致，仅长度字段宽度不同）。"""
    yield _header_descriptor(ctx)
    for section in _layout(ctx)["sections"]:
        yield _section_descriptor(ctx, section)


def _locate(ctx: dict, indices: list[int]) -> dict:
    """按子项序号逐层定位目标节点。"""
    node: dict | None = None
    for index in indices:
        if node is not None and not node.get("has_children"):
            raise PsdStructureError("节点路径不存在")
        found: dict | None = None
        for position, child in enumerate(_children(ctx, node)):
            if position == index:
                found = child
                break
        if found is None:
            raise PsdStructureError("节点路径不存在")
        node = found
    return node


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
    """构建（或按路径展开）PSD 结构：每次只返回目标节点的一层子项。"""
    total_size = path.stat().st_size
    if total_size == 0:
        raise PsdStructureError("文件为空，无法解析 PSD 结构")

    offset = max(0, offset)
    limit = min(max(1, limit), MAX_PAGE_SIZE)
    indices = lazy_common.parse_indices(pointer)
    total_deadline = time.perf_counter() + TOTAL_PROBE_SECONDS
    deadline = ProbeDeadline()
    value: str | None = None
    value_truncated = False

    with bytes_view.mapped(path) as data:
        if total_size < SIGNATURE_LEN or bytes(data[:SIGNATURE_LEN]) != SIGNATURE:
            raise PsdStructureError("不是有效的 PSD 文件（文件签名不是 8BPS）")

        ctx = {"data": data, "size": total_size, "deadline": deadline}
        target = _locate(ctx, indices) if indices else None
        root_summary = _layout(ctx)["summary"]
        root_psb = _layout(ctx)["psb"]

        if want_value:
            spec = (target or {}).get("value")
            if spec is None:
                raise PsdStructureError("该节点没有可展开的值")
            value, value_truncated = lazy_common.resolve_value(data, spec)

        descriptors: list[dict] = []
        has_more = False
        next_offset = offset
        if not want_value:
            descriptors, has_more, next_offset = lazy_common.page_descriptors(
                lazy_common.paced(_children(ctx, target), deadline, total_deadline),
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
            # 版本 2 的根节点类型标 PSB，前端类型列据此显示 PSB
            "type": "psb" if root_psb else _ROOT_TYPE,
            "label": "PSB" if root_psb else _ROOT_LABEL,
            "start": 0,
            "end": total_size,
            "description": root_summary or "按需展开",
            "container": True,
            "has_children": True,
        }
    else:
        root_desc = target

    root = lazy_common.node_from(root_desc, pointer)
    root.children = child_nodes

    return StructureResult(
        format="psd",
        kind=NodeKind.TREE,
        total_size=total_size,
        root=root,
        references=list(PSD_REFERENCES),
        path=pointer,
        has_more=has_more,
        next_offset=next_offset,
        value=value,
        value_truncated=value_truncated,
    )
