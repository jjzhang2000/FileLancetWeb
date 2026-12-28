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

from pathlib import Path

from app import i18n
from app.structure.adapters import lazy_common
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    data_descriptor as _data_descriptor,
    field_descriptor as _field,
    i16be as _read_i16,
    i32be as _read_i32,
    u16be as _read_u16,
    u32be as _read_u32,
    u64be as _read_u64,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "Photoshop 文件格式规范": "Photoshop file format specification",
    "位图": "Bitmap",
    "灰度": "Grayscale",
    "索引色": "Indexed color",
    "多通道": "Multichannel",
    "双色调": "Duotone",
    "灰度 16 位": "Grayscale 16-bit",
    "模式 {}": "Mode {}",
    "{} 位": "{} bit",
    "{} 通道": "{} channels",
    "透明通道": "Transparency",
    "用户蒙版": "User mask",
    "真实用户蒙版": "Real user mask",
    "红 / 青": "Red / Cyan",
    "绿 / 洋红": "Green / Magenta",
    "蓝 / 黄": "Blue / Yellow",
    "黑 / Alpha": "Black / Alpha",
    "未知通道": "Unknown channel",
    "通道 {}": "Channel {}",
    "正常": "Normal",
    "溶解": "Dissolve",
    "变暗": "Darken",
    "正片叠底": "Multiply",
    "颜色加深": "Color burn",
    "线性加深": "Linear burn",
    "深色": "Darker color",
    "变亮": "Lighten",
    "滤色": "Screen",
    "颜色减淡": "Color dodge",
    "线性减淡": "Linear dodge",
    "浅色": "Lighter color",
    "叠加": "Overlay",
    "柔光": "Soft light",
    "强光": "Hard light",
    "亮光": "Vivid light",
    "线性光": "Linear light",
    "点光": "Pin light",
    "实色混合": "Hard mix",
    "差值": "Difference",
    "排除": "Exclusion",
    "减去": "Subtract",
    "划分": "Divide",
    "色相": "Hue",
    "饱和度": "Saturation",
    "颜色": "Color",
    "明度": "Luminosity",
    "穿透": "Pass through",
    " · 不透明度 {}%": " · opacity {}%",
    "不透明度 {}%": "opacity {}%",
    "剪贴图层": "Clipping layer",
    " · 剪贴图层": " · clipping layer",
    "原始数据": "Raw data",
    "RLE 压缩": "RLE compressed",
    "ZIP 压缩（无预测）": "ZIP compressed (no prediction)",
    "ZIP 压缩（带预测）": "ZIP compressed (with prediction)",
    "压缩方式 {}": "Compression {}",
    "未知资源": "Unknown resource",
    "Photoshop 2.0 图像信息（旧版）": "Photoshop 2.0 image info (obsolete)",
    "Mac 打印管理信息": "Mac print manager info",
    "Mac 页面格式": "Mac page format",
    "分辨率信息": "Resolution info",
    "Alpha 通道名称": "Alpha channel names",
    "显示信息": "Display info",
    "标题 / 说明": "Caption / description",
    "背景色": "Background color",
    "打印标志": "Print flags",
    "打印标志信息": "Print flags info",
    "打印缩放": "Print scale",
    "像素纵横比": "Pixel aspect ratio",
    "网格与参考线": "Grid and guides",
    "缩略图（旧版）": "Thumbnail (obsolete)",
    "版权标志": "Copyright flag",
    "缩略图": "Thumbnail",
    "全局光源角度": "Global angle",
    "压缩方式": "Compression",
    "图像数据": "Image data",
    "ICC 色彩配置文件": "ICC color profile",
    "Photoshop 5.0 图像信息": "Photoshop 5.0 image info",
    "IPTC-NAA 记录": "IPTC-NAA record",
    "JPEG 缩略图（旧版）": "JPEG thumbnail (obsolete)",
    "版权标志（旧版）": "Copyright flag (obsolete)",
    "联系人信息": "Contact info",
    "轮廓线信息": "Outline info",
    "URL 列表（旧版）": "URL list (obsolete)",
    "缩略图（Photoshop 4.0）": "Thumbnail (Photoshop 4.0)",
    "全局光源角度信息": "Global angle info",
    "ICC 配置文件（未嵌入）": "ICC profile (not embedded)",
    "ICC 未标记配置文件": "ICC untagged profile",
    "工作色彩空间": "Working color space",
    "Unicode Alpha 通道名称": "Unicode alpha channel names",
    "分辨率信息（16/32 位）": "Resolution info (16/32-bit)",
    "图层组 ID 种子": "Layer group ID seed",
    "全局光源高度": "Global altitude",
    "切片信息": "Slices",
    "URL 列表": "URL list",
    "版本信息": "Version info",
    "缩略图（新版）": "Thumbnail (new)",
    "Alpha 标识符": "Alpha identifiers",
    "XMP 元数据": "XMP metadata",
    "图层选择 ID": "Layer selection IDs",
    "版权说明": "Copyright info",
    "像素纵横比（新版）": "Pixel aspect ratio (new)",
    "图层组信息": "Layer group info",
    "图层组开关": "Layer group toggle",
    "色彩采样资源": "Color sampler resource",
    "测量比例": "Measurement scale",
    "时间轴信息": "Timeline info",
    "切片信息（新版）": "Slices (new)",
    "路径选择状态": "Path selection state",
    "路径记录": "Path records",
    "剪贴路径名称": "Clipping path name",
    "剪贴路径名称（Unicode）": "Clipping path name (Unicode)",
    "原始文档名称": "Original document name",
    "图层名称（Unicode）": "Layer name (Unicode)",
    "图层 ID": "Layer ID",
    "分节分隔符（图层组）": "Section divider (layer group)",
    "图层颜色": "Layer color",
    "图层版本": "Layer version",
    "图层名称（旧版）": "Layer name (obsolete)",
    "文字引擎数据": "Text engine data",
    "文字图层数据": "Type layer data",
    "智能对象（放置）": "Smart object (placed)",
    "智能对象（旧版）": "Smart object (obsolete)",
    "图层矢量蒙版": "Layer vector mask",
    "图层矢量蒙版（存储）": "Layer vector mask (stored)",
    "效果参考点": "Effects reference point",
    "图层效果": "Layer effects",
    "图层效果（新版）": "Layer effects (new)",
    "路径数据": "Path data",
    "元数据块": "Metadata block",
    "图层蒙版（16 位）": "Layer mask (16-bit)",
    "附加信息 {}": "Additional info {}",
    # 图像资源与图层附加块的字段
    "水平分辨率": "Horizontal resolution",
    "垂直分辨率": "Vertical resolution",
    "水平分辨率单位": "Horizontal resolution unit",
    "垂直分辨率单位": "Vertical resolution unit",
    "宽度单位": "Width unit",
    "高度单位": "Height unit",
    "像素/英寸": "pixels/inch",
    "像素/厘米": "pixels/cm",
    "单位 {}": "Unit {}",
    "{:.2f} dpi": "{:.2f} dpi",
    "{:.2f} ppcm": "{:.2f} ppcm",
    "{} × {}": "{} × {}",
    "青": "Cyan",
    "洋红": "Magenta",
    "黄": "Yellow",
    "黑": "Black",
    "CMYK ({}, {}, {}, {})": "CMYK ({}, {}, {}, {})",
    "已声明版权": "Copyright declared",
    "未声明版权": "No copyright declared",
    "全局光源角度 {}": "Global angle {}",
    "版本号": "Version",
    "合并数据": "Merged data",
    "写入器": "Writer",
    "读取器": "Reader",
    "有": "Yes",
    "无": "No",
    "缩略图格式": "Thumbnail format",
    "缩略图宽度": "Thumbnail width",
    "缩略图高度": "Thumbnail height",
    "每行字节": "Bytes per row",
    "总大小": "Total size",
    "压缩大小": "Compressed size",
    "位深": "Bit depth",
    "平面数": "Planes",
    "JPEG": "JPEG",
    "格式 {}": "Format {}",
    "缩略图数据": "Thumbnail data",
    "JPEG 缩略图（可在节点框预览）": (
        "JPEG thumbnail (preview in the node panel)"
    ),
    "缩略图无法解码": "Thumbnail cannot be decoded",
    "图层名称": "Layer name",
    "图层 ID 值": "Layer ID",
    "分节类型": "Section type",
    "打开文件夹": "Open folder",
    "闭合文件夹": "Closed folder",
    "分节边界": "Section divider",
    "其他": "Other",
    "8BPS · Photoshop 文档": "8BPS · Photoshop document",
    "2（PSB 大文件）· 上限 300000 px / 30000 图层": (
        "2 (PSB large document) · up to 300000 px / 30000 layers"
    ),
    "1（PSD）· 上限 30000 px / 8000 图层": (
        "1 (PSD) · up to 30000 px / 8000 layers"
    ),
    "{}（未知版本）": "{} (unknown version)",
    "6 B 保留区（应为 0）": "6 B reserved (should be 0)",
    "通道数": "Channels",
    "高度": "Height",
    "宽度": "Width",
    "位深": "Bit depth",
    "颜色模式": "Color mode",
    "文件头被截断（只有 {} B，应为 26 B）": (
        "File header is truncated ({} B, expected 26 B)"
    ),
    "颜色模式数据": "Color mode data",
    "图像资源": "Image resources",
    "图层与蒙版信息": "Layer and mask information",
    "长度字段被截断": " length field is truncated",
    "声明 {:,} B，超出文件末尾": " declares {:,} B, past end of file",
    "声明 {:,} B，超出段尾（已截断）": (
        "Declares {:,} B, past the section end (truncated)"
    ),
    "{:,} B · 索引色调色板": "{:,} B · indexed-color palette",
    "无颜色模式数据": "No color mode data",
    "{} 个资源，共 {:,} B": "{} resources, {:,} B total",
    "至少 {} 个资源，共 {:,} B（未扫描完）": (
        "At least {} resources, {:,} B total (scan incomplete)"
    ),
    "无图像资源": "No image resources",
    "无图层与蒙版信息": "No layer and mask information",
    "（": " (",
    "）": ")",
    "26 B · PSD 文件头": "26 B · PSD file header",
    "未命名图层": "Unnamed layer",
    "图层 {}": "Layer {}",
    "边界": "Bounds",
    "混合模式": "Blend mode",
    "记录被截断": "Record is truncated",
    "图层计数": "Layer count",
    "图层计数被截断": "Layer count is truncated",
    "{} 个图层": "{} layers",
    "图层记录无法解析（{} 个图层，已截断）": (
        "Layer records cannot be parsed ({} layers, truncated)"
    ),
    "剩余图层": "Remaining layers",
    "仅解析 {} / {} 个图层记录（已截断）": (
        "Only {} / {} layer records parsed (truncated)"
    ),
    "颜色 {}": "Color {}",
    "颜色模式数据 · 模式 {}": "Color mode data · mode {}",
    "剩余资源": "Remaining resources",
    "资源块无法继续解析或超过扫描上限（已截断）": (
        "Resource blocks cannot be parsed further or exceeded the scan limit "
        "(truncated)"
    ),
    "图层与蒙版信息被截断": "Layer and mask information is truncated",
    "无图层信息": "No layer information",
    "（图层信息被截断）": " (layer info truncated)",
    "全局图层蒙版信息": "Global layer mask info",
    "（已截断）": " (truncated)",
    "剩余蒙版信息": "Remaining mask info",
    "全局蒙版信息越界（已截断）": "Global mask info overruns the section (truncated)",
    "剩余附加信息": "Remaining additional info",
    "附加信息过多，已停止解析（截断）": (
        "Too many additional blocks; parsing stopped (truncated)"
    ),
    "压缩方式字段被截断": "Compression field is truncated",
    "行字节数表": "Row byte counts",
    "扫描行数据": "Scanline data",
    "{} 通道 × {:,} 行 × {} B": "{} channels × {:,} rows × {} B",
    "RLE 压缩后的扫描行": "RLE-compressed scanlines",
    "（行字节数表被截断）": " (row byte count table truncated)",
    "通道数据越界（已截断）": "Channel data overruns (truncated)",
    "按需展开": "Expand on demand",
    "不是有效的 PSD 文件（文件签名不是 8BPS）": (
        "Not a valid PSD file (signature is not 8BPS)"
    ),
    "文件为空，无法解析 PSD 结构": "File is empty; PSD structure cannot be parsed",
})

PSD_REFERENCES = (
    StructureReference(
        label="Photoshop 文件格式规范",
        label_en="Photoshop file format specification",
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
_COLOR_MODES: dict[int, object] = {
    0: _M("位图"),
    1: _M("灰度"),
    2: _M("索引色"),
    3: "RGB",
    4: "CMYK",
    5: _M("多通道"),
    7: _M("双色调"),
    8: "Lab",
    9: _M("灰度 16 位"),
}

# 通道 ID
_CHANNEL_IDS: dict[int, object] = {
    -1: _M("透明通道"),
    -2: _M("用户蒙版"),
    -3: _M("真实用户蒙版"),
    0: _M("红 / 青"),
    1: _M("绿 / 洋红"),
    2: _M("蓝 / 黄"),
    3: _M("黑 / Alpha"),
}

# 混合模式键
_BLEND_KEYS: dict[bytes, object] = {
    b"norm": _M("正常"),
    b"diss": _M("溶解"),
    b"dark": _M("变暗"),
    b"mul ": _M("正片叠底"),
    b"idiv": _M("颜色加深"),
    b"lbrn": _M("线性加深"),
    b"dkCl": _M("深色"),
    b"lite": _M("变亮"),
    b"scrn": _M("滤色"),
    b"div ": _M("颜色减淡"),
    b"lddg": _M("线性减淡"),
    b"lgCl": _M("浅色"),
    b"over": _M("叠加"),
    b"sLit": _M("柔光"),
    b"hLit": _M("强光"),
    b"vLit": _M("亮光"),
    b"lLit": _M("线性光"),
    b"pLit": _M("点光"),
    b"hMix": _M("实色混合"),
    b"diff": _M("差值"),
    b"smud": _M("排除"),
    b"fsub": _M("减去"),
    b"fdiv": _M("划分"),
    b"hue ": _M("色相"),
    b"sat ": _M("饱和度"),
    b"colr": _M("颜色"),
    b"lum ": _M("明度"),
    b"pass": _M("穿透"),
}

# 图像数据压缩方式
_COMPRESSIONS: dict[int, object] = {
    0: _M("原始数据"),
    1: _M("RLE 压缩"),
    2: _M("ZIP 压缩（无预测）"),
    3: _M("ZIP 压缩（带预测）"),
}

# 图像资源 ID → 中文说明（覆盖常见资源；未列出的按十六进制原样给出）
_RESOURCE_IDS: dict[int, object] = {
    1000: _M("Photoshop 2.0 图像信息（旧版）"),
    1001: _M("Mac 打印管理信息"),
    1002: _M("Mac 页面格式"),
    1005: _M("分辨率信息"),
    1006: _M("Alpha 通道名称"),
    1007: _M("显示信息"),
    1008: _M("标题 / 说明"),
    1009: _M("背景色"),
    1010: _M("打印标志"),
    1011: _M("打印标志信息"),
    1012: _M("打印缩放"),
    1013: _M("像素纵横比"),
    1014: _M("网格与参考线"),
    1015: _M("缩略图（旧版）"),
    1016: _M("版权标志"),
    1017: "URL",
    1018: _M("缩略图"),
    1019: _M("全局光源角度"),
    1021: _M("ICC 色彩配置文件"),
    1022: _M("Photoshop 5.0 图像信息"),
    1024: _M("IPTC-NAA 记录"),
    1028: _M("JPEG 缩略图（旧版）"),
    1029: _M("版权标志（旧版）"),
    1030: _M("联系人信息"),
    1032: _M("轮廓线信息"),
    1034: _M("URL 列表（旧版）"),
    1036: _M("缩略图（Photoshop 4.0）"),
    1037: _M("全局光源角度信息"),
    1039: _M("ICC 配置文件（未嵌入）"),
    1041: _M("ICC 未标记配置文件"),
    1042: _M("工作色彩空间"),
    1044: _M("Unicode Alpha 通道名称"),
    1045: _M("分辨率信息（16/32 位）"),
    1047: _M("图层组 ID 种子"),
    1049: _M("全局光源高度"),
    1050: _M("切片信息"),
    1054: _M("URL 列表"),
    1057: _M("版本信息"),
    1058: _M("缩略图（新版）"),
    1059: _M("Alpha 标识符"),
    1060: _M("XMP 元数据"),
    1061: _M("图层选择 ID"),
    1062: _M("版权说明"),
    1064: _M("像素纵横比（新版）"),
    1065: _M("图层组信息"),
    1069: _M("图层组开关"),
    1070: _M("色彩采样资源"),
    1071: _M("测量比例"),
    1072: _M("时间轴信息"),
    1073: _M("切片信息（新版）"),
    1075: _M("路径选择状态"),
    2000: _M("路径记录"),
    2001: _M("剪贴路径名称"),
    2002: _M("剪贴路径名称（Unicode）"),
    2999: _M("原始文档名称"),
}

# 附加图层信息（tagged block）键 → 中文说明
_EXTRA_KEYS: dict[bytes, object] = {
    b"luni": _M("图层名称（Unicode）"),
    b"lyid": _M("图层 ID"),
    b"lsct": _M("分节分隔符（图层组）"),
    b"lclr": _M("图层颜色"),
    b"lyvr": _M("图层版本"),
    b"lnsr": _M("图层名称（旧版）"),
    b"Txt2": _M("文字引擎数据"),
    b"TySh": _M("文字图层数据"),
    b"SoLd": _M("智能对象（放置）"),
    b"PlLd": _M("智能对象（旧版）"),
    b"vmsk": _M("图层矢量蒙版"),
    b"vsms": _M("图层矢量蒙版（存储）"),
    b"fxrp": _M("效果参考点"),
    b"lmfx": _M("图层效果"),
    b"lfx2": _M("图层效果（新版）"),
    b"pths": _M("路径数据"),
    b"shmd": _M("元数据块"),
    b"Mt16": _M("图层蒙版（16 位）"),
}

# 资源 / 图层记录的扫描上限：超出即停止并标截断，避免超大文件首屏被拖死
_MAX_RESOURCES = 500
_MAX_LAYERS = 500
_MAX_EXTRA_BLOCKS = 200


class PsdStructureError(LazyStructureError):
    """PSD 结构无法解析（不是 PSD、格式错误或路径不存在）。"""


def _read_length(data, offset: int, width: int) -> int:
    """按版本读长度字段：PSD 4 字节、PSB 8 字节。"""
    return _read_u64(data, offset) if width == 8 else _read_u32(data, offset)


def _length_width(ctx: dict) -> int:
    """当前文档的长度字段宽度（PSB 为 8，其余为 4）。"""
    return 8 if _layout(ctx)["psb"] else 4


def _section(
    data, size: int, pos: int, label: object, width: int = 4
) -> tuple[int, int, int, bool, object]:
    """读段长度：返回 (数据起点, 数据终点, 下一段位置, 是否截断, 说明)。

    长度字段 PSD 为 4 字节、PSB 为 8 字节（由 ``width`` 指定）。长度越界时终点夹到
    文件末尾，并把下一段位置也压到末尾，避免按错误偏移继续读到无意义的内容。
    """
    if pos + width > size:
        return size, size, size, True, label + _M("长度字段被截断")
    declared = _read_length(data, pos, width)
    start = pos + width
    end = min(start + declared, size)
    if start + declared > size:
        # 越界：仍保留可解析的区间，但下一段从文件末尾开始，不再按错误偏移下钻
        return start, end, size, True, label + _M("声明 {:,} B，超出文件末尾", declared)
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
        fields.append(_field(data, "Signature", 0, 4, _M("8BPS · Photoshop 文档")))
    if size >= 6:
        version = _read_u16(data, 4)
        lay["version"] = version
        lay["psb"] = version == VERSION_PSB
        if version == VERSION_PSB:
            # PSB 的尺寸与图层上限比 PSD 大一个数量级，头部直接体现
            version_text = _M("2（PSB 大文件）· 上限 300000 px / 30000 图层")
        elif version == VERSION_PSD:
            version_text = _M("1（PSD）· 上限 30000 px / 8000 图层")
        else:
            version_text = _M("{}（未知版本）", version)
        fields.append(_field(data, "Version", 4, 2, version_text))
    if size >= 12:
        fields.append(_field(data, "Reserved", 6, 6, _M("6 B 保留区（应为 0）")))
    if size >= 14:
        lay["channels"] = _read_u16(data, 12)
        fields.append(_field(data, _M("通道数"), 12, 2, f"{lay['channels']}"))
    if size >= 18:
        lay["height"] = _read_u32(data, 14)
        fields.append(_field(data, _M("高度"), 14, 4, f"{lay['height']:,} px"))
    if size >= 22:
        lay["width"] = _read_u32(data, 18)
        fields.append(_field(data, _M("宽度"), 18, 4, f"{lay['width']:,} px"))
    if size >= 24:
        lay["depth"] = _read_u16(data, 22)
        fields.append(_field(data, _M("位深"), 22, 2, _M("{} 位", lay["depth"])))
    if size >= 26:
        lay["mode"] = _read_u16(data, 24)
        fields.append(
            _field(
                data, _M("颜色模式"), 24, 2,
                _COLOR_MODES.get(lay["mode"], _M("模式 {}", lay["mode"])),
            )
        )

    if size < FILE_HEADER_SIZE:
        lay["truncated"] = True
        lay["header"]["note"] = _M("文件头被截断（只有 {} B，应为 26 B）", size)
        return lay

    parts: list[object] = [
        f"{lay['width']:,} × {lay['height']:,} px",
        _M("{} 位", lay["depth"]),
        _COLOR_MODES.get(lay["mode"], _M("模式 {}", lay["mode"])),
        _M("{} 通道", lay["channels"]),
    ]
    if lay["psb"]:
        parts.append("PSB")
    lay["summary"] = i18n.join(" · ", *[part for part in parts if part])

    pos = FILE_HEADER_SIZE
    # 长度字段宽度：PSD 4 字节；PSB 的颜色模式与图像资源段仍是 4 字节，
    # 只有「图层与蒙版信息」段长度扩到 8 字节
    for label, key, width in (
        (_M("颜色模式数据"), "color-mode", 4),
        (_M("图像资源"), "resources", 4),
        (_M("图层与蒙版信息"), "layer-mask", 8 if lay["psb"] else 4),
    ):
        start, end, next_pos, cut, note = _section(data, size, pos, label, width)
        lay["sections"].append(
            {"key": key, "label": label, "start": start, "end": end, "note": note}
        )
        if cut:
            lay["truncated"] = True
        pos = next_pos

    lay["sections"].append(
        {
            "key": "image-data",
            "label": _M("图像数据"),
            "start": min(pos, size),
            "end": size,
            "note": "",
        }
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


def _unit_label(unit: int) -> object:
    """分辨率 / 尺寸单位：1 = 英寸，2 = 厘米，其余按原值。"""
    if unit == 1:
        return _M("像素/英寸")
    if unit == 2:
        return _M("像素/厘米")
    return _M("单位 {}", unit)


def _density_text(unit: int, value: float) -> object:
    if unit == 1:
        return _M("{:.2f} dpi", value)
    if unit == 2:
        return _M("{:.2f} ppcm", value)
    return f"{value:.2f}"


def _resolution_items(data, start: int, end: int):
    """资源 1005 分辨率信息：4×s15Fixed16 + 2×u16 单位（16 B）。"""
    if end - start < 16:
        return None
    h_res = _read_i32(data, start) / 65536
    h_unit = _read_u16(data, start + 4)
    width_unit = _read_u16(data, start + 6)
    v_res = _read_i32(data, start + 8) / 65536
    v_unit = _read_u16(data, start + 12)
    height_unit = _read_u16(data, start + 14)
    items = [
        _field(data, _M("水平分辨率"), start, 4, _density_text(h_unit, h_res)),
        _field(
            data, _M("水平分辨率单位"), start + 4, 2, _unit_label(h_unit)
        ),
        _field(data, _M("宽度单位"), start + 6, 2, _unit_label(width_unit)),
        _field(
            data, _M("垂直分辨率"), start + 8, 4, _density_text(v_unit, v_res)
        ),
        _field(
            data, _M("垂直分辨率单位"), start + 12, 2, _unit_label(v_unit)
        ),
        _field(data, _M("高度单位"), start + 14, 2, _unit_label(height_unit)),
    ]
    unit_suffix = "dpi" if h_unit == 1 else "ppcm" if h_unit == 2 else ""
    summary = (
        f"{h_res:.2f} × {v_res:.2f} {unit_suffix}".strip()
        if unit_suffix
        else f"{h_res:.2f} × {v_res:.2f}"
    )
    return items, summary


def _background_items(data, start: int, end: int):
    """资源 1009 背景色：4×u16（CMYK）。"""
    if end - start < 8:
        return None
    values = [_read_u16(data, start + index * 2) for index in range(4)]
    labels = (_M("青"), _M("洋红"), _M("黄"), _M("黑"))
    items = [
        _field(data, labels[index], start + index * 2, 2, f"{values[index]}")
        for index in range(4)
    ]
    summary = _M("CMYK ({}, {}, {}, {})", *values)
    return items, summary


def _copyright_items(data, start: int, end: int):
    """资源 1016 版权标志：1 字节（0 / 1）。"""
    if end - start < 1:
        return None
    flag = data[start]
    text = _M("已声明版权") if flag else _M("未声明版权")
    return [_field(data, _M("版权标志"), start, 1, text)], text


def _angle_items(data, start: int, end: int):
    """资源 1019 / 1049：i32 角度。"""
    if end - start < 4:
        return None
    angle = _read_i32(data, start)
    text = _M("全局光源角度 {}", f"{angle}°")
    return [_field(data, _M("全局光源角度"), start, 4, text)], text


def _unicode_string(data, cursor: int, end: int) -> tuple[str, int, int]:
    """读 4 字节字符数 + UTF-16BE 文本：返回 (文本, 文本起点, 文本终点)。"""
    if cursor + 4 > end:
        return "", cursor, cursor
    count = _read_u32(data, cursor)
    text_start = cursor + 4
    if count > 4096:
        count = 4096
    text_end = min(text_start + count * 2, end)
    text = bytes(data[text_start:text_end]).decode("utf-16-be", "replace")
    return text.rstrip("\x00"), text_start, text_end


def _version_items(data, start: int, end: int):
    """资源 1057 版本信息：u32 版本 + 1B 合并标记 + 写入器 / 读取器字符串。"""
    if end - start < 5:
        return None
    version = _read_u32(data, start)
    merged = data[start + 4]
    writer, writer_start, writer_end = _unicode_string(data, start + 5, end)
    reader, reader_start, reader_end = _unicode_string(data, writer_end, end)
    items = [
        _field(data, _M("版本号"), start, 4, f"{version}"),
        _field(
            data,
            _M("合并数据"),
            start + 4,
            1,
            _M("有") if merged else _M("无"),
        ),
        _field(
            data,
            _M("写入器"),
            writer_start,
            max(0, writer_end - writer_start),
            f'"{writer}"',
        ),
        _field(
            data,
            _M("读取器"),
            reader_start,
            max(0, reader_end - reader_start),
            f'"{reader}"',
        ),
    ]
    return items, f"{version} · {writer}"


# 资源 ID → 缩略图资源（28 B 头 + JPEG 数据）
_THUMBNAIL_RESOURCES = frozenset({1015, 1028, 1036, 1058})


def _thumbnail_items(ctx: dict, start: int, end: int):
    """缩略图资源：28 字节头字段 + 可预览的 JPEG 数据节点。"""
    data = ctx["data"]
    if end - start < 28:
        return None
    fmt = _read_u32(data, start)
    width = _read_u32(data, start + 4)
    height = _read_u32(data, start + 8)
    row_bytes = _read_u32(data, start + 12)
    total = _read_u32(data, start + 16)
    compressed = _read_u32(data, start + 20)
    bits = _read_u16(data, start + 24)
    planes = _read_u16(data, start + 26)
    items = [
        _field(
            data,
            _M("缩略图格式"),
            start,
            4,
            _M("JPEG") if fmt == 1 else _M("格式 {}", fmt),
        ),
        _field(data, _M("缩略图宽度"), start + 4, 4, f"{width} px"),
        _field(data, _M("缩略图高度"), start + 8, 4, f"{height} px"),
        _field(data, _M("每行字节"), start + 12, 4, f"{row_bytes:,}"),
        _field(data, _M("总大小"), start + 16, 4, f"{total:,} B"),
        _field(data, _M("压缩大小"), start + 20, 4, f"{compressed:,} B"),
        _field(data, _M("位深"), start + 24, 2, _M("{} 位", bits)),
        _field(data, _M("平面数"), start + 26, 2, f"{planes}"),
    ]
    thumb_start = start + 28
    thumb_end = min(thumb_start + max(compressed, total), end)
    clean = lazy_common.jpeg_bytes(data, thumb_start, thumb_end)
    if clean is not None:
        items.append(
            lazy_common.data_descriptor(
                _M("缩略图数据"),
                thumb_start,
                thumb_start + len(clean),
                _M("JPEG 缩略图（可在节点框预览）"),
                "data",
                preview="image",
                mime="image/jpeg",
            )
        )
    else:
        items.append(
            lazy_common.data_descriptor(
                _M("缩略图数据"),
                thumb_start,
                thumb_end,
                _M("缩略图无法解码"),
                "data",
            )
        )
    summary = f"{width} × {height} px"
    return items, summary


def _resource_field_items(ctx: dict, block: dict):
    """已知资源 ID 的字段解析：返回 (子项列表, 摘要) 或 None。"""
    start, end = block["data_start"], block["data_end"]
    res_id = block["id"]
    data = ctx["data"]
    if res_id == 1005:
        return _resolution_items(data, start, end)
    if res_id == 1009:
        return _background_items(data, start, end)
    if res_id == 1016:
        return _copyright_items(data, start, end)
    if res_id in (1019, 1049):
        return _angle_items(data, start, end)
    if res_id == 1057:
        return _version_items(data, start, end)
    if res_id in _THUMBNAIL_RESOURCES:
        return _thumbnail_items(ctx, start, end)
    return None


def _resource_descriptor(ctx: dict, block: dict) -> dict:
    meaning = _RESOURCE_IDS.get(block["id"], _M("未知资源"))
    parsed = _resource_field_items(ctx, block)
    if parsed is not None:
        items, summary = parsed
        parts: list[object] = [meaning, summary]
        if block["name"]:
            parts.append(f'"{block["name"]}"')
        if block["truncated"]:
            parts.append(_M("声明 {:,} B，超出段尾（已截断）", block["declared"]))
        node = {
            "type": "resource",
            "label": f"0x{block['id']:04X}",
            "start": block["start"],
            "end": block["end"],
            "description": i18n.join(" · ", *parts),
            "container": True,
            "has_children": True,
            "truncated": bool(block["truncated"]),
            "child": ("list", items),
        }
        return node
    parts = [meaning]
    if block["name"]:
        parts.append(f'"{block["name"]}"')
    if block["truncated"]:
        parts.append(_M("声明 {:,} B，超出段尾（已截断）", block["declared"]))
    # XMP 元数据是已知的 XML 文本资源；其余资源（ICC 等）不猜类型
    preview, mime = (
        ("text", "application/xml") if block["id"] == 1060 else ("", "")
    )
    node = _data_descriptor(
        f"0x{block['id']:04X}",
        block["data_start"],
        block["data_end"],
        i18n.join(" · ", *parts),
        "resource",
        preview=preview,
        mime=mime,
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
    label = _M("通道 {}", cid)
    name = _CHANNEL_IDS.get(cid, _M("未知通道"))
    parts: list[object] = [name]
    if end - start >= 2:
        compression = _read_u16(data, start)
        parts.append(_COMPRESSIONS.get(compression, _M("压缩方式 {}", compression)))
    else:
        parts.append(_M("压缩方式字段被截断"))
    if overrun:
        parts.append(_M("通道数据越界（已截断）"))
    node = _data_descriptor(str(label), start, end, i18n.join(" · ", *parts), "channel")
    node["label"] = label
    if overrun:
        node["truncated"] = True
    return node


def _layer_descriptor(data, record: dict) -> dict:
    top, left, bottom, right = record["bounds"]
    width = max(0, right - left)
    height = max(0, bottom - top)
    blend = _BLEND_KEYS.get(record["blend_key"], _name_of(record["blend_key"]))
    parts: list[object] = [
        f'"{record["name"]}"' if record["name"] else _M("未命名图层"),
        f"{width} × {height} px",
        f"({left}, {top}) → ({right}, {bottom})",
        blend + _M(" · 不透明度 {}%", record["opacity"]),
    ]
    if record["clipping"]:
        parts.append(_M("剪贴图层"))
    if record["truncated"]:
        parts.append(_M("记录被截断"))
    return {
        "type": "layer",
        "label": _M("图层 {}", record["index"]),
        "start": record["start"],
        "end": record["end"],
        "description": i18n.join(" · ", *parts),
        "container": True,
        "has_children": True,
        "truncated": record["truncated"],
        "child": ("layer", record),
    }


# 图层分节类型（lsct）
_SECTION_TYPES: dict[int, object] = {
    0: _M("其他"),
    1: _M("打开文件夹"),
    2: _M("闭合文件夹"),
    3: _M("分节边界"),
}


def _extra_block_descriptor(data, block: dict, meaning: object) -> dict:
    """图层附加块：luni / lyid / lsct 拆字段，其余保持字节节点。"""
    start, end = block["data_start"], block["end"]
    label = _name_of(block["key"]) or "????"
    items: list[dict] = []
    summary: object = None
    if block["key"] == b"luni" and end - start >= 4:
        text, text_start, text_end = _unicode_string(data, start, end)
        if text_end > text_start:
            items = [
                _field(
                    data,
                    _M("图层名称"),
                    text_start,
                    text_end - text_start,
                    f'"{text}"',
                )
            ]
            summary = f'"{text}"'
    elif block["key"] == b"lyid" and end - start >= 4:
        layer_id = _read_u32(data, start)
        items = [_field(data, _M("图层 ID 值"), start, 4, f"{layer_id}")]
        summary = f"#{layer_id}"
    elif block["key"] == b"lsct" and end - start >= 4:
        section = _read_u32(data, start)
        text = _SECTION_TYPES.get(section, _M("其他"))
        items = [_field(data, _M("分节类型"), start, 4, text)]
        summary = text
    if not items:
        return _data_descriptor(label, start, end, meaning, "additional-info")
    return {
        "type": "additional-info",
        "label": label,
        "start": block["start"],
        "end": block["end"],
        "description": i18n.join(" · ", meaning, summary),
        "container": True,
        "has_children": True,
        "child": ("list", items),
    }


def _layer_children(ctx: dict, record: dict):
    data = ctx["data"]
    top, left, bottom, right = record["bounds"]
    width = max(0, right - left)
    height = max(0, bottom - top)
    yield {
        "type": "field",
        "label": _M("边界"),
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
        "label": _M("混合模式"),
        "start": blend_pos,
        "end": blend_end,
        "description": blend
        + _M(" · 不透明度 {}%", record["opacity"])
        + (_M(" · 剪贴图层") if record["clipping"] else ""),
        "value": ("hex", blend_pos, blend_end),
    }
    for cid, start, end, overrun in record["channel_data"]:
        yield _channel_descriptor(data, cid, start, end, overrun)
    for block in record["extra"]:
        key = block["key"]
        meaning = _EXTRA_KEYS.get(key, _M("附加信息 {}", _name_of(key)))
        yield _extra_block_descriptor(data, block, meaning)


def _layer_info_children(ctx: dict, start: int, end: int):
    """图层记录列表：先读图层计数，再逐个产出记录节点。"""
    data, size = ctx["data"], ctx["size"]
    limit = min(end, size)
    if start + 2 > limit:
        yield {
            "type": "layer-info",
            "label": _M("图层计数"),
            "start": start,
            "end": limit,
            "description": _M("图层计数被截断"),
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
            "label": _M("{} 个图层", count),
            "start": start,
            "end": limit,
            "description": _M("图层记录无法解析（{} 个图层，已截断）", count),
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
            "label": _M("剩余图层"),
            "start": records_end,
            "end": limit,
            "description": _M(
                "仅解析 {} / {} 个图层记录（已截断）", len(records), count
            ),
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
                "label": _M("颜色 {}", index),
                "start": pos,
                "end": pos + 3,
                "description": f"#{data[pos]:02X}{data[pos + 1]:02X}{data[pos + 2]:02X}",
                "value": ("hex", pos, pos + 3),
            }
        return
    yield _data_descriptor("Data", start, end, _M("颜色模式数据 · 模式 {}", mode))


def _resource_children(ctx: dict, start: int, end: int):
    blocks, stop, cut = _resource_blocks(ctx, start, end)
    for block in blocks:
        yield _resource_descriptor(ctx, block)
    if cut:
        yield {
            "type": "resource",
            "label": _M("剩余资源"),
            "start": min(stop, ctx["size"]),
            "end": min(end, ctx["size"]),
            "description": _M("资源块无法继续解析或超过扫描上限（已截断）"),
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
            "description": _M("图层与蒙版信息被截断"),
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
                "description": _M("无图层信息"),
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
                "description": _M("{} 个图层", count)
                + (_M("（图层信息被截断）") if li_cut else ""),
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
            _M("全局图层蒙版信息") + (_M("（已截断）") if gm_cut else ""),
            "global-mask",
        )
        if gm_cut:
            yield {
                "type": "global-mask",
                "label": _M("剩余蒙版信息"),
                "start": gm_end,
                "end": limit,
                "description": _M("全局蒙版信息越界（已截断）"),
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
                "label": _M("剩余附加信息"),
                "start": pos,
                "end": limit,
                "description": _M("附加信息过多，已停止解析（截断）"),
                "truncated": True,
            }
            return
        key = bytes(data[pos + 4:pos + 8])
        block_len = _read_length(data, pos + 8, width)
        data_start = pos + block_head
        data_end = min(data_start + block_len, limit)
        overrun = data_start + block_len > limit
        meaning = _EXTRA_KEYS.get(key, _M("附加信息 {}", _name_of(key)))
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
            "label": _M("压缩方式"),
            "start": start,
            "end": limit,
            "description": _M("压缩方式字段被截断"),
            "truncated": True,
        }
        return
    compression = _read_u16(data, start)
    yield {
        "type": "field",
        "label": _M("压缩方式"),
        "start": start,
        "end": start + 2,
        "description": _COMPRESSIONS.get(compression, _M("压缩方式 {}", compression)),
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
        table_label = _M("行字节数表")
        table = _data_descriptor(
            str(table_label),
            body_start,
            table_end,
            _M(
                "{} 通道 × {:,} 行 × {} B",
                layout["channels"],
                layout["height"],
                unit,
            )
            + (_M("（已截断）") if cut else ""),
        )
        table["label"] = table_label
        yield table
        if table_end < limit:
            scan_label = _M("扫描行数据")
            scan = _data_descriptor(
                str(scan_label),
                table_end,
                limit,
                _M("RLE 压缩后的扫描行")
                + (_M("（行字节数表被截断）") if cut else ""),
            )
            scan["label"] = scan_label
            yield scan
        return
    if body_start < limit:
        yield _data_descriptor(
            "Data",
            body_start,
            limit,
            _COMPRESSIONS.get(compression, _M("压缩方式 {}", compression)),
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
            _M("{:,} B · 索引色调色板", length)
            if layout["mode"] == 2
            else f"{length:,} B"
        )
        if not length:
            desc = _M("无颜色模式数据")
        return {
            "type": "color-mode-data",
            "label": "Color Mode Data",
            "start": min(start, size),
            "end": end,
            "description": i18n.join("", desc, _M("（"), note, _M("）"))
            if note
            else desc,
            "container": length > 0,
            "has_children": length > 0,
            "truncated": bool(note),
            "child": ("color-mode", start, end) if length else None,
        }
    if key == "resources":
        blocks, _pos, cut = _resource_blocks(ctx, start, end)
        desc = _M("{} 个资源，共 {:,} B", len(blocks), length)
        if cut:
            desc = _M("至少 {} 个资源，共 {:,} B（未扫描完）", len(blocks), length)
        if not length:
            desc = _M("无图像资源")
        return {
            "type": "image-resources",
            "label": "Image Resources",
            "start": min(start, size),
            "end": end,
            "description": i18n.join("", desc, _M("（"), note, _M("）"))
            if note
            else desc,
            "container": length > 0,
            "has_children": length > 0,
            "truncated": bool(note) or cut,
            "child": ("resources", start, end) if length else None,
        }
    if key == "layer-mask":
        desc = f"{length:,} B" if length else _M("无图层与蒙版信息")
        return {
            "type": "layer-mask",
            "label": "Layer and Mask Information",
            "start": min(start, size),
            "end": end,
            "description": i18n.join("", desc, _M("（"), note, _M("）"))
            if note
            else desc,
            "container": length > 0,
            "has_children": length > 0,
            "truncated": bool(note),
            "child": ("layer-mask", start, end) if length else None,
        }
    # 图像数据：压缩方式决定子项
    compression = _read_u16(data, start) if start + 2 <= end else None
    desc = f"{length:,} B"
    if compression is not None:
        desc = i18n.join(
            " · ",
            _COMPRESSIONS.get(compression, _M("压缩方式 {}", compression)),
            f"{length:,} B",
        )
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
    if kind == "list":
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
    desc = lay["summary"] or header["note"] or _M("26 B · PSD 文件头")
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


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < SIGNATURE_LEN or bytes(data[:SIGNATURE_LEN]) != SIGNATURE:
        raise PsdStructureError(_M("不是有效的 PSD 文件（文件签名不是 8BPS）"))
    return {"data": data, "size": size, "deadline": deadline}


def _root_descriptor(ctx: dict, size: int) -> dict:
    layout = _layout(ctx)
    # 版本 2 的根节点类型标 PSB，前端类型列据此显示 PSB
    return {
        "type": "psb" if layout["psb"] else _ROOT_TYPE,
        "label": "PSB" if layout["psb"] else _ROOT_LABEL,
        "start": 0,
        "end": size,
        "description": layout["summary"] or _M("按需展开"),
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
    """构建（或按路径展开）PSD 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=PsdStructureError,
        format="psd",
        references=PSD_REFERENCES,
        empty_message=_M("文件为空，无法解析 PSD 结构"),
        ctx_factory=_context,
        children=_children,
        root_factory=_root_descriptor,
    )
