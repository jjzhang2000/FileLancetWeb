"""属性区大段字节属性的深入解析：XMP、ICC、MakerNote。

属性面板只负责展示，结构解析集中在这里，三类属性各自一套只读解析：

- XMP：复用 ``structure/adapters/markup_tree`` 的标签扫描，把 XMP 包（XML 片段）
  展开成节点树——命名空间声明与属性、根节点、数组项（``rdf:Bag/Seq/Alt`` 下的
  ``rdf:li``）与文本；
- ICC：按「128 字节头 + Tag 表 + Tag 数据」解析，文本型 tag 出文本，曲线/矩阵类
  tag 出数值摘要，并给出白点与 gamma；
- MakerNote：先按厂商标识（Nikon / Canon / Apple / Sony / Olympus / Panasonic /
  FUJIFILM / Samsung）判断布局，识别到已知布局才按 IFD 展开；识别不出只给厂商
  猜测与原始字节，不做猜测性结构解析。

所有解析都是尽力而为：任何异常都由调用方降级为该属性的原始字节展示（本模块自身
也只在入口统一兜底）。输出体积受三重上限约束——节点数、展开深度、单值长度，其中
单值沿用属性区「1K 截断」口径。
"""

from __future__ import annotations

import logging
import struct

from app import i18n
from app.structure.adapters import markup_tree

logger = logging.getLogger(__name__)

# 本模块的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    " …（共 {:,} 字符，已截断）": " …({:,} characters in total, truncated)",
    "节点过多，仅显示前 {} 项": "Too many nodes; only the first {} are shown",
    "读取 u16 越界": "u16 read out of range",
    "读取 u32 越界": "u32 read out of range",
    "读取 s15Fixed16 越界": "s15Fixed16 read out of range",
    "ICC 时间字段越界": "ICC date/time field out of range",
    "内嵌 TIFF 头字节序标记缺失": "Embedded TIFF header has no byte-order mark",
    "处理指令": "Processing instruction",
    "注释": "Comment",
    "文本": "Text",
    "Profile 大小": "Profile size",
    "{:,} 字节": "{:,} bytes",
    "（实际读取 {:,} 字节）": " ({:,} bytes actually read)",
    "版本": "Version",
    "设备类别": "Device class",
    "{}（{}）": "{} ({})",
    "（{}）": " ({})",
    "{}（{}-{}）": "{} ({}-{})",
    "色彩空间": "Color space",
    "创建时间": "Created",
    "平台": "Platform",
    "渲染意图": "Rendering intent",
    "未知": "Unknown",
    "未知（{}）": "Unknown ({})",
    "创建者": "Creator",
    "白点（illuminant）": "White point (illuminant)",
    "（色度 x={:.4f} y={:.4f}）": "(chromaticity x={:.4f} y={:.4f})",
    "未计算（全 0）": "Not calculated (all zeros)",
    "媒体白点（wtpt）": "Media white point (wtpt)",
    "Tag 数量": "Tag count",
    "感知（Perceptual）": "Perceptual",
    "相对比色（Relative Colorimetric）": "Relative colorimetric",
    "饱和度（Saturation）": "Saturation",
    "绝对比色（Absolute Colorimetric）": "Absolute colorimetric",
    "输入设备": "Input device",
    "显示器": "Display device",
    "输出设备": "Output device",
    "设备链接": "Device link",
    "抽象": "Abstract",
    "命名颜色": "Named color",
    "未命名": "Unnamed",
    "描述": "Description",
    "版权": "Copyright",
    "设备厂商描述": "Device manufacturer description",
    "设备型号描述": "Device model description",
    "媒体白点": "Media white point",
    "媒体黑点": "Media black point",
    "亮度": "Luminance",
    "红基色": "Red primary",
    "绿基色": "Green primary",
    "蓝基色": "Blue primary",
    "红通道曲线": "Red TRC",
    "绿通道曲线": "Green TRC",
    "蓝通道曲线": "Blue TRC",
    "黑通道曲线": "Gray TRC",
    "色适应矩阵": "Chromatic adaptation matrix",
    "色度": "Chromaticity",
    "色域边界": "Gamut boundary",
    "A2B0 查找表": "A2B0 lookup table",
    "A2B1 查找表": "A2B1 lookup table",
    "A2B2 查找表": "A2B2 lookup table",
    "B2A0 查找表": "B2A0 lookup table",
    "B2A1 查找表": "B2A1 lookup table",
    "B2A2 查找表": "B2A2 lookup table",
    "预览 0": "Preview 0",
    "预览 1": "Preview 1",
    "预览 2": "Preview 2",
    "观看条件": "Viewing conditions",
    "观看条件描述": "Viewing conditions description",
    "测量": "Measurement",
    "技术说明": "Technology",
    "配置序列": "Profile sequence",
    "配置序列 0": "Profile sequence 0",
    "配置序列 1": "Profile sequence 1",
    "配置序列 2": "Profile sequence 2",
    "配置序列 3": "Profile sequence 3",
    "颜色顺序": "Color order",
    "颜色表": "Color table",
    "特征化目标": "Characterization target",
    "校准": "Calibration",
    "设备时间": "Device time",
    "视频卡 gamma": "Video card gamma",
    "元数据": "Metadata",
    "空 tag": "Empty tag",
    "越界（@{}，{} 字节）": "Out of range (@{}, {} bytes)",
    "通道数 {}，色度类型 {}": "{} channels, chromaticity type {}",
    "测量数据": "Measurement data",
    "{:,} 字节二进制数据": "{:,} bytes of binary data",
    "（无文本记录）": "(no text records)",
    "恒等曲线（Identity）": "Identity curve",
    "查找表 {:,} 项（{} … {}）": "Lookup table with {:,} entries ({} … {})",
    "线性": "Linear",
    "sRGB 型": "sRGB type",
    "gamma 型": "Gamma type",
    "sigmoid 型": "Sigmoid type",
    "sigmoid 变体": "Sigmoid variant",
    "类型 {}": "Type {}",
    "gamma 型，参数 [{}]（gamma={:.2f}）": (
        "Gamma type, parameters [{}] (gamma={:.2f})"
    ),
    "{}，参数 [{}]": "{}, parameters [{}]",
    "（3×3）": "(3×3)",
    "{} 查找表": "{} lookup table",
    "{} 查找表：输入 {} 通道 → 输出 {} 通道，CLUT {} 点": (
        "{} lookup table: {} input channels → {} output channels, {} CLUT points"
    ),
    "{} 多维查找表：{} → {} 通道": (
        "{} multi-dimensional lookup table: {} → {} channels"
    ),
    "{}（{}，参数曲线）": "{} ({}, parametric curve)",
    "无法解析该 tag 内容": "Cannot parse this tag's content",
    " …（共 {:,} 项）": " …({:,} items in total)",
    "厂商猜测": "Vendor guess",
    "厂商": "Vendor",
    "布局": "Layout",
    "说明": "Note",
    "IFD 条目": "IFD entries",
    "{:,}（显示 {:,}）": "{:,} (showing {:,})",
    "内嵌 TIFF 头": "Embedded TIFF header",
    "裸 IFD（偏移相对 MakerNote 起点）": (
        "Bare IFD (offsets relative to the MakerNote start)"
    ),
    "Olympus IFD 头": "Olympus IFD header",
    "FUJIFILM 偏移头": "FUJIFILM offset header",
    "大端（MM）": "Big-endian (MM)",
    "小端（II）": "Little-endian (II)",
    "小端（II，按惯例）": "Little-endian (II, by convention)",
    "MakerNote 头部被截断，未做结构解析": (
        "MakerNote header is truncated; no structural parsing performed"
    ),
    "MakerNote 无厂商标识，按裸 IFD 解析；偏移相对原始 TIFF 头，外部数据可能定位失败": (
        "MakerNote has no vendor signature; parsed as a bare IFD. Offsets are "
        "relative to the original TIFF header, so external data may fail to resolve"
    ),
    "未识别到已知厂商布局，仅显示原始字节": (
        "No known vendor layout detected; only raw bytes are shown"
    ),
    "厂商标识读取失败": "Failed to read the vendor signature",
    "未知字段类型 {}，长度 {}": "Unknown field type {}, length {}",
    "@{}（{:,} 字节，偏移超出 MakerNote 范围）": (
        "@{} ({:,} bytes, offset outside the MakerNote range)"
    ),
    "无法解析该条目": "Cannot parse this entry",
    "色彩模式": "Color mode",
    "画质": "Image quality",
    "白平衡": "White balance",
    "锐度": "Sharpness",
    "对焦模式": "Focus mode",
    "闪光设置": "Flash setting",
    "闪光设备": "Flash device",
    "白平衡偏移": "White balance bias",
    "预览图": "Preview image",
    "闪光补偿": "Flash exposure compensation",
    "ISO 设置": "ISO setting",
    "对焦位置": "Focus position",
    "曝光包围": "Exposure bracketing",
    "曝光包围值": "Exposure bracket value",
    "序列号": "Serial number",
    "镜头类型": "Lens type",
    "镜头参数": "Lens specification",
    "闪光模式": "Flash mode",
    "AF 信息": "AF info",
    "拍摄模式": "Shooting mode",
    "镜头焦距": "Lens focal length",
    "镜头数据": "Lens data",
    "快门次数": "Shutter count",
    "拍摄数据": "Capture data",
    "相机设置": "Camera settings",
    "焦距": "Focal length",
    "拍摄信息": "Shot info",
    "图像类型": "Image type",
    "固件版本": "Firmware version",
    "文件编号": "File number",
    "机主名称": "Owner name",
    "相机信息": "Camera info",
    "机型 ID": "Model ID",
    "图像信息": "Image info",
    "微距模式": "Macro mode",
    "MakerNote 版本": "MakerNote version",
    "运行时长": "Run time",
    "AE 稳定": "AE stabilization",
    "加速度向量": "Acceleration vector",
    "HDR 图像类型": "HDR image type",
    "内容标识": "Content identifier",
    "图像唯一 ID": "Image unique ID",
    "实况照片索引": "Live photo index",
    "拍摄类型": "Capture type",
    "闪光曝光补偿": "Flash exposure compensation",
    "白平衡 2": "White balance 2",
    "评分": "Rating",
    "拍摄时间": "Capture time",
    "缩略图": "Thumbnail",
    "特殊模式": "Special mode",
    "JPEG 画质": "JPEG quality",
    "微距": "Macro",
    "数码变焦": "Digital zoom",
    "AF 模式": "AF mode",
    "内部序列号": "Internal serial number",
    "色彩": "Color",
    "色调": "Tone",
})

# 单个属性展开的节点数上限（含嵌套），超出后置位截断提示
MAX_NODES = 160
# 展开深度上限：XMP 的 rdf:li 文本在 6 层左右，留两层层余量
MAX_DEPTH = 8
# 单个 MakerNote IFD 的条目上限
MAX_IFD_ENTRIES = 64
# 单值字符上限：与属性区「大段数据 1K 截断」口径一致
VALUE_MAX_CHARS = 1024

_TAG_XMP = 700
_TAG_ICC = 34675
_TAG_MAKER_NOTE = 37500

_XMP_NAMES = frozenset({"XMLPacket", "XMP"})
_ICC_NAMES = frozenset({"InterColorProfile", "ICCProfile"})
_MAKER_NOTE_NAMES = frozenset({"MakerNote"})

# 非元素节点的展示名（与结构树的类型名一一对应）
_XMP_TYPE_LABELS = {
    "processing-instruction": _M("处理指令"),
    "comment": _M("注释"),
    "doctype": "DOCTYPE",
    "cdata": "CDATA",
}

# TIFF 字段类型 → 单值字节数；0 表示未知类型
_TIFF_TYPE_SIZES = {
    1: 1, 2: 1, 3: 2, 4: 4, 5: 8,
    6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8,
}


class _ParseError(ValueError):
    """片段不足以解析：由调用方降级为原始字节。"""


# ---------------------------------------------------------------------------
# 通用小件
# ---------------------------------------------------------------------------


def _clip_texts(text: object) -> tuple[str, str]:
    """单值按 1K 截断，返回中英两份，避免一个属性撑爆响应。"""
    text_zh, text_en = i18n.split(text)
    if len(text_zh) <= VALUE_MAX_CHARS:
        return text_zh, text_en
    suffix = _M(" …（共 {:,} 字符，已截断）", len(text_zh))
    clipped_en = (text_en[:VALUE_MAX_CHARS] + suffix.en) if text_en else ""
    return text_zh[:VALUE_MAX_CHARS] + suffix.zh, clipped_en


def _node(label: object, value: object = "", children: list[dict] | None = None) -> dict:
    label_zh, label_en = i18n.split(label)
    value_zh, value_en = _clip_texts(value)
    node: dict = {
        "label": label_zh,
        "label_en": label_en,
        "value": value_zh,
        "value_en": value_en,
    }
    if children:
        node["children"] = children
    return node


class _Budget:
    """节点数预算：同一属性内所有层级的节点共用一份。"""

    def __init__(self) -> None:
        self.used = 0
        self.truncated = False

    def take(self, count: int = 1) -> bool:
        if self.used + count > MAX_NODES:
            self.truncated = True
            return False
        self.used += count
        return True


def _detail(kind: str, budget: _Budget, nodes: list[dict], note: object = "") -> dict:
    notes: list[object] = [note] if note else []
    if budget.truncated:
        notes.append(_M("节点过多，仅显示前 {} 项", MAX_NODES))
    message = i18n.join(" · ", *notes)
    note_zh, note_en = i18n.split(message)
    return {
        "kind": kind,
        "note": note_zh,
        "note_en": note_en,
        "nodes": nodes,
    }


def _decode(data, start, end) -> str:
    """解码字节区间；区间非法或为空时返回空串。"""
    if start is None or end is None or end <= start:
        return ""
    return bytes(data[start:end]).decode("utf-8", "replace")


def _u16(data: bytes, offset: int, endian: str) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise _ParseError(_M("读取 u16 越界").zh)
    return struct.unpack_from(endian + "H", data, offset)[0]


def _u32(data: bytes, offset: int, endian: str) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise _ParseError(_M("读取 u32 越界").zh)
    return struct.unpack_from(endian + "I", data, offset)[0]


def _fixed32(data: bytes, offset: int, endian: str) -> float:
    """ICC / TIFF 的 s15Fixed16 定点数。"""
    if offset + 4 > len(data):
        raise _ParseError(_M("读取 s15Fixed16 越界").zh)
    return struct.unpack_from(endian + "i", data, offset)[0] / 65536.0


def _fourcc(data: bytes, offset: int) -> str:
    """4 字节签名：可打印字符原样返回，否则给十六进制。"""
    chunk = data[offset:offset + 4]
    if len(chunk) < 4:
        return ""
    text = chunk.decode("latin-1")
    if all(32 <= ord(c) < 127 for c in text):
        return text.strip()
    return chunk.hex(" ")


# ---------------------------------------------------------------------------
# XMP：复用 markup_tree 的标签扫描展开 XML 片段
# ---------------------------------------------------------------------------


def _xmp_nodes(data, start: int, end: int, depth: int,
               budget: _Budget) -> list[dict]:
    if depth > MAX_DEPTH:
        budget.truncated = True
        return []
    if start < 0 or end <= start:
        return []

    nodes: list[dict] = []
    for desc in markup_tree.scan_children(data, start, end):
        if not budget.take():
            break
        kind = desc["type"]
        if kind == "element":
            # 属性（含 xmlns 命名空间声明）作为该元素的子节点，排在内容之前
            kids: list[dict] = []
            for name, _name_start, vstart, vend in desc.get("attrs") or []:
                if not budget.take():
                    break
                kids.append(_node("@" + name, _decode(data, vstart, vend)))
            kids.extend(
                _xmp_nodes(
                    data, desc["content_start"], desc["content_end"], depth + 1, budget
                )
            )
            nodes.append(_node(desc["label"], "", kids))
        elif kind == "text":
            text = _decode(data, desc["start"], desc["end"]).strip()
            # XMP 包开头的 UTF-8 BOM 会落成文本节点，单独跳过
            if text and text != "\ufeff":
                nodes.append(_node(_M("文本"), text))
        elif kind == "processing-instruction":
            # <?xpacket ...?> 只是包边界标记，首尾各一条，不展示
            continue
        else:
            label = _XMP_TYPE_LABELS.get(kind, kind)
            nodes.append(_node(label, _decode(data, desc["start"], desc["end"])))
    return nodes


def _xmp_detail(raw: bytes) -> dict | None:
    budget = _Budget()
    nodes = _xmp_nodes(raw, 0, len(raw), 0, budget)
    if not nodes:
        return None
    return _detail("xmp", budget, nodes)


# ---------------------------------------------------------------------------
# ICC：128 字节头 + Tag 表 + Tag 数据
# ---------------------------------------------------------------------------

_ICC_CLASS = {
    "scnr": _M("输入设备"), "mntr": _M("显示器"), "prtr": _M("输出设备"),
    "link": _M("设备链接"), "spac": _M("色彩空间"), "abst": _M("抽象"),
    "nmcl": _M("命名颜色"),
}

_ICC_INTENT = {
    0: _M("感知（Perceptual）"),
    1: _M("相对比色（Relative Colorimetric）"),
    2: _M("饱和度（Saturation）"),
    3: _M("绝对比色（Absolute Colorimetric）"),
}

_ICC_PLATFORM = {
    "APPL": "Apple", "MSFT": "Microsoft", "SGI ": "SGI",
    "SUNW": "Sun", "TGNT": "Taligent", "Lino": "Linux",
}

_ICC_TAG_NAMES = {
    "desc": _M("描述"), "cprt": _M("版权"), "dmnd": _M("设备厂商描述"),
    "dmdd": _M("设备型号描述"),
    "wtpt": _M("媒体白点"), "bkpt": _M("媒体黑点"), "lumi": _M("亮度"),
    "rXYZ": _M("红基色"), "gXYZ": _M("绿基色"), "bXYZ": _M("蓝基色"),
    "rTRC": _M("红通道曲线"), "gTRC": _M("绿通道曲线"), "bTRC": _M("蓝通道曲线"),
    "kTRC": _M("黑通道曲线"), "chad": _M("色适应矩阵"), "chrm": _M("色度"),
    "gamt": _M("色域边界"), "A2B0": _M("A2B0 查找表"), "A2B1": _M("A2B1 查找表"),
    "A2B2": _M("A2B2 查找表"), "B2A0": _M("B2A0 查找表"), "B2A1": _M("B2A1 查找表"),
    "B2A2": _M("B2A2 查找表"), "pre0": _M("预览 0"), "pre1": _M("预览 1"),
    "pre2": _M("预览 2"),
    "view": _M("观看条件"), "vued": _M("观看条件描述"), "meas": _M("测量"),
    "tech": _M("技术说明"), "pseq": _M("配置序列"), "psd0": _M("配置序列 0"),
    "psd1": _M("配置序列 1"), "psd2": _M("配置序列 2"), "psd3": _M("配置序列 3"),
    "clro": _M("颜色顺序"), "clrt": _M("颜色表"), "ncl2": _M("命名颜色"),
    "targ": _M("特征化目标"), "calt": _M("校准"), "dtim": _M("设备时间"),
    "vcgt": _M("视频卡 gamma"), "meta": _M("元数据"),
}

# 曲线/矩阵类 tag 的数值摘要最多展示的数值个数
_ICC_NUMBER_LIMIT = 6


def _icc_version(raw: bytes) -> str:
    major, minor, bugfix = raw[8], raw[9] >> 4, raw[9] & 0x0F
    return f"{major}.{minor}.{bugfix}"


def _icc_datetime(data: bytes, offset: int) -> str:
    if offset + 12 > len(data):
        raise _ParseError(_M("ICC 时间字段越界").zh)
    parts = struct.unpack_from(">6H", data, offset)
    if not parts[0]:
        return ""
    return (
        f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d} "
        f"{parts[3]:02d}:{parts[4]:02d}:{parts[5]:02d}"
    )


def _xyz_summary(data: bytes, offset: int) -> object:
    """三个 s15Fixed16（X/Y/Z）→ 数值 + 对应色度坐标 xy。"""
    values = [_fixed32(data, offset + i * 4, ">") for i in range(3)]
    text = " ".join(f"{axis}={value:.4f}" for axis, value in zip("XYZ", values))
    total = sum(values)
    if total > 0:
        text += _M(
            "（色度 x={:.4f} y={:.4f}）",
            values[0] / total,
            values[1] / total,
        )
    return text


def _icc_numbers(values, limit: int = _ICC_NUMBER_LIMIT) -> object:
    shown = ", ".join(f"{v:.4f}" for v in values[:limit])
    if len(values) > limit:
        shown += _M(" …（共 {:,} 项）", len(values))
    return shown


def _icc_tag_summary(data: bytes, offset: int, size: int) -> object:
    """tag 内容 → 单行文本摘要；区间越界时返回占位说明。"""
    if size <= 0 or offset < 0:
        return _M("空 tag")
    if offset + size > len(data):
        return _M("越界（@{}，{} 字节）", offset, size)
    tag = data[offset:offset + size]
    if len(tag) < 8:
        return tag.hex(" ")
    type_sig = tag[0:4]
    payload = tag[8:]

    if type_sig == b"text":
        return payload.split(b"\x00", 1)[0].decode("latin-1")
    if type_sig == b"desc":
        count = _u32(payload, 0, ">")
        body = payload[4:4 + max(0, count - 1)]
        return body.decode("latin-1", "replace").strip()
    if type_sig == b"mluc":
        return _icc_mluc(tag, payload)
    if type_sig in (b"XYZ ", b"XYZ"):
        return _xyz_summary(payload, 0)
    if type_sig == b"curv":
        return _icc_curv(payload)
    if type_sig == b"para":
        return _icc_para(payload)
    if type_sig == b"sf32":
        return _icc_sf32(payload)
    if type_sig in (b"mft1", b"mft2", b"mAB ", b"mBA "):
        return _icc_lut_summary(type_sig, payload)
    if type_sig == b"chrm":
        return _M(
            "通道数 {}，色度类型 {}",
            _u16(payload, 0, ">"),
            _u16(payload, 2, ">"),
        )
    if type_sig == b"meas":
        return _M("测量数据")
    if type_sig == b"dtim":
        parts = struct.unpack_from(">6H", payload, 0) if len(payload) >= 12 else ()
        if not parts:
            return payload.hex(" ")
        return (
            f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d} "
            f"{parts[3]:02d}:{parts[4]:02d}:{parts[5]:02d}"
        )
    if type_sig in (b"ui16", b"ui32"):
        step, fmt = (2, ">H") if type_sig == b"ui16" else (4, ">I")
        values = [
            struct.unpack_from(fmt, payload, i)[0]
            for i in range(0, len(payload) - step + 1, step)
        ]
        return ", ".join(str(v) for v in values)
    if type_sig == b"sig ":
        return _fourcc(tag, 8)
    if type_sig == b"data":
        return _M("{:,} 字节二进制数据", len(payload))
    return payload[:48].hex(" ")


def _icc_mluc(tag: bytes, payload: bytes) -> object:
    """多语言 unicode 文本：取第一条记录，语言标记附在文本后。"""
    count = _u32(payload, 0, ">")
    record_size = _u32(payload, 4, ">")
    if count == 0 or record_size < 12:
        return _M("（无文本记录）")
    language = payload[8:10].decode("latin-1", "replace")
    country = payload[10:12].decode("latin-1", "replace")
    length = _u32(payload, 12, ">")
    text_offset = _u32(payload, 16, ">")
    body = tag[text_offset:text_offset + length]
    text = body.decode("utf-16-be", "replace").strip()
    return _M("{}（{}-{}）", text, language, country)


def _icc_curv(payload: bytes) -> object:
    """曲线：count=0 恒等、count=1 为 gamma、其余为查找表。"""
    count = _u32(payload, 0, ">")
    if count == 0:
        return _M("恒等曲线（Identity）")
    if count == 1:
        gamma = _u16(payload, 4, ">") / 256.0
        return f"gamma = {gamma:.2f}"
    values = [
        _u16(payload, 4 + i * 2, ">")
        for i in range(min(count, (len(payload) - 4) // 2))
    ]
    head = ", ".join(str(v) for v in values[:4])
    tail = ", ".join(str(v) for v in values[-2:])
    return _M("查找表 {:,} 项（{} … {}）", count, head, tail)


def _icc_para(payload: bytes) -> object:
    """参数曲线：类型 0~4，参数为 s15Fixed16。"""
    func = _u16(payload, 0, ">")
    names = {
        0: _M("线性"), 1: _M("sRGB 型"), 2: _M("gamma 型"),
        3: _M("sigmoid 型"), 4: _M("sigmoid 变体"),
    }
    values = [
        _fixed32(payload, 4 + i * 4, ">")
        for i in range(min(7, max(0, len(payload) - 4) // 4))
    ]
    if func == 2 and values:
        return _M(
            "gamma 型，参数 [{}]（gamma={:.2f}）",
            _icc_numbers(values),
            values[-1],
        )
    return _M(
        "{}，参数 [{}]",
        names.get(func, _M("类型 {}", func)),
        _icc_numbers(values),
    )


def _icc_sf32(payload: bytes) -> object:
    """s15Fixed16 数组；9 个值（如 chad 色适应矩阵）按 3×3 分行写在同一格里。"""
    values = [_fixed32(payload, i * 4, ">") for i in range(len(payload) // 4)]
    if len(values) == 9:
        rows = [" ".join(f"{v:.4f}" for v in values[i * 3:i * 3 + 3]) for i in range(3)]
        return "; ".join(rows) + _M("（3×3）")
    return _icc_numbers(values, limit=9)


def _icc_lut_summary(type_sig: bytes, payload: bytes) -> object:
    signature = type_sig.decode("latin-1")
    if type_sig in (b"mft1", b"mft2"):
        if len(payload) < 3:
            return _M("{} 查找表", signature)
        channels_in, channels_out, clut = payload[0], payload[1], payload[2]
        return _M(
            "{} 查找表：输入 {} 通道 → 输出 {} 通道，CLUT {} 点",
            signature,
            channels_in,
            channels_out,
            clut,
        )
    if len(payload) < 4:
        return _M("{} 查找表", signature)
    channels_in, channels_out = payload[0], payload[1]
    return _M("{} 多维查找表：{} → {} 通道", signature, channels_in, channels_out)


def _icc_gamma(tags: list[tuple[str, int, int]], raw: bytes) -> object:
    """从 TRC 曲线里找出 gamma；查表型曲线不给 gamma。"""
    for sig, offset, size in tags:
        if sig not in ("rTRC", "gTRC", "bTRC", "kTRC"):
            continue
        if size < 12 or offset + size > len(raw):
            continue
        type_sig = raw[offset:offset + 4]
        payload = raw[offset + 8:offset + size]
        try:
            if type_sig == b"curv":
                count = _u32(payload, 0, ">")
                if count == 1:
                    return _M("{}（{}）", f"{_u16(payload, 4, '>') / 256.0:.2f}", sig)
            elif type_sig == b"para":
                func = _u16(payload, 0, ">")
                # 参数曲线只有类型 1（sRGB 型）的 gamma 在第 4 个参数，
                # 其余类型的 gamma 都是第一个参数
                index = 3 if func == 1 else 0
                return _M(
                    "{}（{}，参数曲线）",
                    f"{_fixed32(payload, 4 + index * 4, '>'):.2f}",
                    sig,
                )
        except _ParseError:
            continue
    return ""


def _icc_detail(raw: bytes) -> dict | None:
    if len(raw) < 132 or raw[36:40] != b"acsp":
        return None

    size = _u32(raw, 0, ">")
    intent = _u32(raw, 64, ">")
    tag_count = _u32(raw, 128, ">")

    tags: list[tuple[str, int, int]] = []
    for index in range(min(tag_count, 256)):
        entry = 132 + index * 12
        if entry + 12 > len(raw):
            break
        signature = raw[entry:entry + 4].decode("latin-1", "replace")
        tags.append((signature, _u32(raw, entry + 4, ">"), _u32(raw, entry + 8, ">")))

    budget = _Budget()
    nodes: list[dict] = []

    def add(label: object, value: object) -> None:
        if budget.take():
            nodes.append(_node(label, value))

    device_class = _fourcc(raw, 12)
    color_space = _fourcc(raw, 16)
    pcs = _fourcc(raw, 20)
    platform = _fourcc(raw, 40)
    creator = _fourcc(raw, 80)
    profile_id = raw[84:100]
    created = _icc_datetime(raw, 24)

    size_note = _M("{:,} 字节", size)
    if size != len(raw):
        size_note += _M("（实际读取 {:,} 字节）", len(raw))
    add(_M("Profile 大小"), size_note)
    add(_M("版本"), _icc_version(raw))
    add(
        _M("设备类别"),
        device_class + _M("（{}）", _ICC_CLASS.get(device_class, _M("未知")))
        if device_class else "—",
    )
    add(_M("色彩空间"), color_space or "—")
    add("PCS", pcs or "—")
    if created:
        add(_M("创建时间"), created)
    if platform:
        add(
            _M("平台"),
            platform + _M("（{}）", _ICC_PLATFORM.get(platform, _M("未知"))),
        )
    add(_M("渲染意图"), _ICC_INTENT.get(intent, _M("未知（{}）", intent)))
    if creator:
        add(_M("创建者"), creator)
    add(_M("白点（illuminant）"), _xyz_summary(raw, 68))
    if profile_id.strip(b"\x00"):
        add("Profile ID", profile_id.hex())
    else:
        add("Profile ID", _M("未计算（全 0）"))

    for sig, offset, tag_size in tags:
        if sig == "wtpt" and tag_size >= 20 and offset + tag_size <= len(raw):
            add(_M("媒体白点（wtpt）"), _xyz_summary(raw, offset + 8))

    gamma = _icc_gamma(tags, raw)
    if gamma:
        add("Gamma", gamma)

    add(_M("Tag 数量"), f"{tag_count:,}")

    # tag 行与头部字段同级平铺，前端按两列（名称右对齐 / 值左对齐）渲染
    for sig, offset, tag_size in tags:
        if not budget.take():
            break
        friendly = _ICC_TAG_NAMES.get(sig, _M("未命名"))
        try:
            summary = _icc_tag_summary(raw, offset, tag_size)
        except _ParseError:
            summary = _M("无法解析该 tag 内容")
        type_sig = _fourcc(raw, offset) if offset + 4 <= len(raw) else ""
        label = sig + _M("（{}）", friendly)
        if type_sig:
            label += " · " + type_sig
        nodes.append(_node(label, summary))

    return _detail("icc", budget, nodes)


# ---------------------------------------------------------------------------
# MakerNote：先按厂商标识判断布局，识别到已知布局才展开
# ---------------------------------------------------------------------------

# 厂商标识 → (厂商, 布局)。布局：
#   tiff     —— 头部之后是完整 TIFF 头（Nikon Type 3、Apple 等），偏移相对该 TIFF 头
#   ifd      —— 头部之后直接是 IFD，偏移相对 MakerNote 起点，小端
#   olympus  —— 头部之后可能是 II/MM 字节序标记 + 2 字节版本，再是 IFD
#   fuji     —— 头部第 9~12 字节是 IFD 偏移（小端）
_VENDOR_SIGNATURES: tuple[tuple[bytes, str, str, int], ...] = (
    (b"Nikon\x00\x02", "Nikon", "tiff", 10),
    (b"Nikon\x00\x01", "Nikon", "ifd", 8),
    (b"OLYMPUS\x00", "Olympus", "olympus", 8),
    (b"OLYMP\x00", "Olympus", "ifd", 8),
    (b"Panasonic\x00\x00\x00", "Panasonic", "ifd", 12),
    (b"FUJIFILM", "FUJIFILM", "fuji", 8),
    (b"SONY DSC \x00\x00\x00", "Sony", "ifd", 12),
    (b"SONY CAM \x00\x00\x00", "Sony", "ifd", 12),
    (b"SONY PIC\x00", "Sony", "ifd", 12),
    (b"Apple iOS\x00", "Apple", "ifd", 14),
    (b"SAMSUNG\x00", "Samsung", "ifd", 8),
)

# 常见厂商的 MakerNote 标签名（未收录的按十六进制展示）
_VENDOR_TAG_NAMES: dict[str, dict[int, object]] = {
    "Nikon": {
        0x0001: "Version", 0x0002: "ISO", 0x0003: _M("色彩模式"), 0x0004: _M("画质"),
        0x0005: _M("白平衡"), 0x0006: _M("锐度"), 0x0007: _M("对焦模式"),
        0x0008: _M("闪光设置"),
        0x0009: _M("闪光设备"), 0x000B: _M("白平衡偏移"), 0x0011: _M("预览图"),
        0x0012: _M("闪光补偿"), 0x0013: _M("ISO 设置"), 0x0017: _M("对焦位置"),
        0x0018: _M("曝光包围"), 0x0019: _M("曝光包围值"), 0x001D: _M("序列号"),
        0x0083: _M("镜头类型"), 0x0084: _M("镜头参数"), 0x0087: _M("闪光模式"),
        0x0088: _M("AF 信息"), 0x0089: _M("拍摄模式"), 0x008B: _M("镜头焦距"),
        0x0098: _M("镜头数据"), 0x00A7: _M("快门次数"), 0x00E1: _M("拍摄数据"),
    },
    "Canon": {
        0x0001: _M("相机设置"), 0x0002: _M("焦距"), 0x0004: _M("拍摄信息"),
        0x0006: _M("图像类型"), 0x0007: _M("固件版本"), 0x0008: _M("文件编号"),
        0x0009: _M("机主名称"), 0x000C: _M("序列号"), 0x000D: _M("相机信息"),
        0x0010: _M("机型 ID"), 0x0012: _M("图像信息"), 0x001A: _M("微距模式"),
        0x0026: _M("AF 信息"),
    },
    "Apple": {
        0x0001: _M("MakerNote 版本"), 0x0003: _M("运行时长"), 0x0004: _M("AE 稳定"),
        0x0008: _M("加速度向量"), 0x000E: _M("HDR 图像类型"), 0x0011: _M("内容标识"),
        0x0014: _M("图像唯一 ID"), 0x0015: _M("实况照片索引"),
        0x0017: _M("拍摄类型"),
    },
    "Sony": {
        0x0010: _M("相机信息"), 0x0102: _M("画质"), 0x0104: _M("闪光曝光补偿"),
        0x0114: _M("白平衡"), 0x0115: _M("白平衡 2"), 0x2001: _M("预览图"),
        0x2002: _M("评分"), 0x2010: _M("拍摄时间"),
    },
    "Olympus": {
        0x0100: _M("缩略图"), 0x0200: _M("特殊模式"), 0x0201: _M("JPEG 画质"),
        0x0202: _M("微距"), 0x0204: _M("数码变焦"), 0x0207: _M("固件版本"),
    },
    "Panasonic": {
        0x0001: _M("画质"), 0x0002: _M("固件版本"), 0x0003: _M("白平衡"),
        0x0007: _M("对焦模式"), 0x000F: _M("AF 模式"),
    },
    "FUJIFILM": {
        0x0000: _M("版本"), 0x0010: _M("内部序列号"), 0x1000: _M("画质"),
        0x1001: _M("锐度"), 0x1002: _M("白平衡"), 0x1003: _M("色彩"), 0x1004: _M("色调"),
    },
}

# MakerNote 原始字节里没有厂商标识、但 Make 明确为 Canon 时，仍按裸 IFD 展开
_BARE_IFD_MAKES = {"canon", "canon inc."}


def _layout_spec(raw: bytes, layout: str, offset: int) -> dict:
    """按厂商标识算出 IFD 位置、偏移基准与字节序。"""
    spec: dict = {"layout": layout, "offset": offset}
    if layout == "tiff":
        marker = raw[offset:offset + 2]
        if marker not in (b"II", b"MM"):
            raise _ParseError(_M("内嵌 TIFF 头字节序标记缺失").zh)
        spec["endian"] = "<" if marker == b"II" else ">"
        spec["base"] = offset
        spec["ifd_offset"] = offset + _u32(raw, offset + 4, spec["endian"])
    elif layout == "olympus":
        marker = raw[offset:offset + 2]
        if marker in (b"II", b"MM"):
            spec["endian"] = "<" if marker == b"II" else ">"
            spec["ifd_offset"] = offset + 4
        else:
            spec["endian"] = "<"
            spec["ifd_offset"] = offset
        spec["base"] = 0
    elif layout == "fuji":
        spec["endian"] = "<"
        spec["ifd_offset"] = _u32(raw, offset, "<")
        spec["base"] = 0
    else:
        spec["endian"] = "<"
        spec["ifd_offset"] = offset
        spec["base"] = 0
    return spec


def _sniff_vendor(raw: bytes, make_hint: str) -> tuple[str, dict | None, object]:
    """返回 (厂商猜测, 布局描述, 提示)。布局为 None 表示不做结构解析。"""
    for prefix, vendor, layout, offset in _VENDOR_SIGNATURES:
        if not raw.startswith(prefix):
            continue
        try:
            return vendor, _layout_spec(raw, layout, offset), ""
        except _ParseError:
            return vendor, None, _M("MakerNote 头部被截断，未做结构解析")

    make = (make_hint or "").strip().lower()
    if make in _BARE_IFD_MAKES:
        return "Canon", {
            "layout": "ifd",
            "offset": 0,
            "endian": "<",
            "ifd_offset": 0,
            "base": 0,
        }, _M(
            "MakerNote 无厂商标识，按裸 IFD 解析；"
            "偏移相对原始 TIFF 头，外部数据可能定位失败"
        )
    return (
        make_hint.strip() or _M("未知").zh,
        None,
        _M("未识别到已知厂商布局，仅显示原始字节"),
    )


def _format_payload(payload: bytes, type_id: int, count: int, endian: str) -> object:
    """按 TIFF 字段类型格式化一段数据。"""
    if type_id == 2:
        return payload.split(b"\x00", 1)[0].decode("utf-8", "replace")
    if type_id in (1, 7):
        return payload.hex(" ")
    if type_id in (3, 4, 9, 8):
        fmt = {3: "H", 4: "I", 9: "i", 8: "h"}[type_id]
        size = _TIFF_TYPE_SIZES[type_id]
        values = [
            struct.unpack_from(endian + fmt, payload, i)[0]
            for i in range(0, len(payload) - size + 1, size)
        ]
        shown = ", ".join(str(v) for v in values[:8])
        if len(values) > 8:
            shown += _M(" …（共 {:,} 项）", len(values))
        return shown
    if type_id in (5, 10):
        fmt = endian + ("I" if type_id == 5 else "i") + ("I" if type_id == 5 else "i")
        values = []
        for i in range(0, len(payload) - 7, 8):
            numerator, denominator = struct.unpack_from(fmt, payload, i)
            values.append(
                f"{numerator}/{denominator}"
                if denominator
                else str(numerator)
            )
        shown = ", ".join(values[:8])
        if len(values) > 8:
            shown += _M(" …（共 {:,} 项）", len(values))
        return shown
    if type_id == 11:
        values = [
            struct.unpack_from(endian + "f", payload, i)[0]
            for i in range(0, len(payload) - 3, 4)
        ]
        return _icc_numbers(values)
    if type_id == 12:
        values = [
            struct.unpack_from(endian + "d", payload, i)[0]
            for i in range(0, len(payload) - 7, 8)
        ]
        return _icc_numbers(values)
    return payload.hex(" ")


def _ifd_entry_value(data: bytes, entry: int, type_id: int, count: int,
                     endian: str, base: int) -> object:
    size = _TIFF_TYPE_SIZES.get(type_id, 0) * count
    if size <= 0:
        return _M("未知字段类型 {}，长度 {}", type_id, count)
    if size <= 4:
        payload = data[entry + 8:entry + 8 + size]
    else:
        offset = _u32(data, entry + 8, endian)
        start = base + offset
        if start < 0 or start + size > len(data):
            return _M("@{}（{:,} 字节，偏移超出 MakerNote 范围）", offset, size)
        payload = data[start:start + size]
    return _format_payload(payload, type_id, count, endian)


def _read_ifd_nodes(data: bytes, spec: dict, names: dict[int, object],
                    budget: _Budget) -> tuple[int, int, list[dict]]:
    """读取一个 IFD：返回 (条目总数, 实际展示条目数, 节点列表)。"""
    endian = spec.get("endian", "<")
    off = spec.get("ifd_offset", 0)
    base = spec.get("base", 0)
    count = _u16(data, off, endian)
    available = max(0, (len(data) - off - 2) // 12)
    readable = min(count, available)
    nodes: list[dict] = []
    shown = 0
    for index in range(min(readable, MAX_IFD_ENTRIES)):
        if not budget.take():
            break
        entry = off + 2 + index * 12
        tag = _u16(data, entry, endian)
        type_id = _u16(data, entry + 2, endian)
        value_count = _u32(data, entry + 4, endian)
        label = f"0x{tag:04X}"
        if names.get(tag):
            label += " " + names[tag]
        try:
            text = _ifd_entry_value(data, entry, type_id, value_count, endian, base)
        except (struct.error, _ParseError):
            text = _M("无法解析该条目")
        nodes.append(_node(label, text))
        shown += 1
    return count, shown, nodes


def _maker_note_detail(raw: bytes, make_hint: str) -> dict | None:
    if not raw:
        return None

    try:
        vendor, spec, hint = _sniff_vendor(raw, make_hint)
    except _ParseError:
        vendor, spec, hint = (
            make_hint.strip() or _M("未知").zh,
            None,
            _M("厂商标识读取失败"),
        )

    budget = _Budget()
    nodes: list[dict] = []

    if spec is None:
        # 识别不出：只给厂商猜测与说明，不做结构解析
        if budget.take():
            nodes.append(_node(_M("厂商猜测"), vendor))
        if budget.take():
            nodes.append(_node(_M("说明"), hint))
        return _detail("makernote", budget, nodes, note=hint)

    layout_names = {
        "tiff": _M("内嵌 TIFF 头"),
        "ifd": _M("裸 IFD（偏移相对 MakerNote 起点）"),
        "olympus": _M("Olympus IFD 头"),
        "fuji": _M("FUJIFILM 偏移头"),
    }
    endian_name = _M("大端（MM）") if spec.get("endian") == ">" else _M("小端（II）")
    if spec["layout"] == "ifd" and vendor == "Canon":
        endian_name = _M("小端（II，按惯例）")

    if budget.take():
        nodes.append(_node(_M("厂商"), vendor))
    if budget.take():
        nodes.append(
            _node(
                _M("布局"),
                i18n.join(
                    " · ", layout_names.get(spec["layout"], spec["layout"]), endian_name
                ),
            )
        )
    if hint and budget.take():
        nodes.append(_node(_M("说明"), hint))

    names = _VENDOR_TAG_NAMES.get(vendor, {})
    try:
        count, shown, entries = _read_ifd_nodes(raw, spec, names, budget)
    except (struct.error, _ParseError):
        count, shown, entries = 0, 0, []

    if budget.take():
        nodes.append(_node(_M("IFD 条目"), _M("{:,}（显示 {:,}）", count, shown)))
    nodes.extend(entries)

    return _detail("makernote", budget, nodes, note=hint)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def build_detail(tag_id: int, tag_name: str, raw: bytes | None,
                 make_hint: str = "") -> dict | None:
    """大段字节属性 → 展开详情；不处理的标签返回 None。

    解析失败一律返回 None（调用方保留原始字节展示），不向上抛异常。
    """
    if not raw:
        return None
    try:
        if tag_id == _TAG_XMP or tag_name in _XMP_NAMES:
            return _xmp_detail(raw)
        if tag_id == _TAG_ICC or tag_name in _ICC_NAMES:
            return _icc_detail(raw)
        if tag_id == _TAG_MAKER_NOTE or tag_name in _MAKER_NOTE_NAMES:
            return _maker_note_detail(raw, make_hint)
    except Exception:  # noqa: BLE001 - 任何解析异常都降级为原始字节
        logger.warning("属性 %s 深入解析失败，降级为原始字节", tag_name, exc_info=True)
    return None
