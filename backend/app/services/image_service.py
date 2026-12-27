"""Image file processing: EXIF extraction.

属性面板走 Pillow 的高层接口；标签名与含义解释复用 exif_tags 的共享表，
与结构树的 TIFF/IFD 适配器保持同一份数据来源。

大段字节标签（XMP / ICC / MakerNote）的深入解析放在 meta_detail，这里只负责
把原始字节交给它，并把可读摘要作为属性值、展开树作为 detail 一并返回。
"""

import logging
from pathlib import Path

from PIL import Image

from app import i18n
from app.services import exif_tags, meta_detail

logger = logging.getLogger(__name__)

# 本模块的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    " …（共 {:,} 字节，仅显示前 1K）": (
        " …({:,} bytes in total, showing the first 1K)"
    ),
})

# 原始字节属性的十六进制预览上限：与属性区/字节视图的 1K 截断口径一致
_RAW_PREVIEW_BYTES = 1024

# ComponentsConfiguration 字节值 → 通道名称映射
_COMPONENT_NAMES = {
    0: "(none)",
    1: "Y",
    2: "Cb",
    3: "Cr",
    4: "R",
    5: "G",
    6: "B",
}


def _decode_exif_encoded(raw: bytes) -> str | None:
    """解码 EXIF 编码前缀格式（前8字节=编码标识，后续=实际内容）。"""
    prefix = raw[:8]
    payload = raw[8:]
    try:
        prefix_str = prefix.rstrip(b"\x00").decode("ascii").upper()
    except UnicodeDecodeError:
        return None
    if prefix_str == "ASCII":
        return payload.rstrip(b"\x00").decode("ascii")
    if prefix_str in ("UNICODE", "UCS-2"):
        return payload.rstrip(b"\x00").decode("utf-16-be")
    if prefix_str == "JIS":
        try:
            return payload.rstrip(b"\x00").decode("shift_jis")
        except UnicodeDecodeError:
            return None
    return None


def _hex(raw: bytes) -> object:
    """字节转十六进制文本；超过 1K 按属性区截断规则处理。"""
    if len(raw) <= _RAW_PREVIEW_BYTES:
        return raw.hex(" ")
    return (
        raw[:_RAW_PREVIEW_BYTES].hex(" ")
        + _M(" …（共 {:,} 字节，仅显示前 1K）", len(raw))
    )


def _format_size(size: int) -> str:
    """大段属性在值列只显示字节数（1024 进制，一位小数，与前端一致）。"""
    if size < 1024:
        return f"{size} B"
    value = size / 1024.0
    for unit in ("KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} GB"


def _parse_value(value, tag_id: int = 0, tag_name: str = "") -> object:
    """将任意 EXIF 值转为可读字符串，遵循'原始值 [解释]'格式。"""
    note: object | None = None  # 解释文本

    # ── 1. 尝试提取原始字节 ──
    raw = _to_bytes(value)

    if raw is not None:
        # 1a. ComponentsConfiguration：hex + 通道名称
        if tag_id in (0x9101, 37121) or tag_name == "ComponentsConfiguration":
            parts = [_COMPONENT_NAMES.get(b, str(b)) for b in raw]
            note = ", ".join(parts)
            return _fmt(_hex(raw), note)

        # 1b. EXIF 编码前缀格式（UserComment、GPSProcessingMethod、GPSAreaInformation）
        if tag_id in (0x9286, 27, 28) and len(raw) > 8:
            content = _decode_exif_encoded(raw)
            if content:
                return _with_date_or_meaning_note(content, tag_id)

        # 1c. ASCII 解码，不可打印则转 hex
        try:
            decoded = raw.decode("ascii").rstrip("\x00")
            if decoded and not any(
                ord(c) < 32 and ord(c) not in (9, 10, 13) for c in decoded
            ):
                return _with_date_or_meaning_note(decoded, tag_id)
        except UnicodeDecodeError:
            pass
        return _hex(raw)

    # ── 2. 数值类型 ──
    if isinstance(value, bool):
        return _fmt(str(value), exif_tags.lookup_meaning(tag_id, bool(value)))
    if isinstance(value, int):
        return _fmt(str(value), exif_tags.lookup_meaning(tag_id, value))
    if isinstance(value, float):
        return str(value)

    # ── 3. 序列 / 复合类型 ──
    if isinstance(value, (tuple, list)):
        raw_str = ", ".join(_raw_val(v) for v in value)
        # GPS 经纬度：度分秒解释
        if tag_id in (2, 4) and len(value) >= 3:
            try:
                parts = [float(v) for v in value[:3]]
                note = f"{parts[0]:.0f}°{parts[1]:.0f}′{parts[2]:.2f}″"
            except (ValueError, TypeError):
                pass
        # GPSTimeStamp：HH:MM:SS UTC 解释
        elif tag_id == 7 and len(value) >= 3:
            try:
                parts = [float(v) for v in value[:3]]
                note = f"{parts[0]:02.0f}:{parts[1]:02.0f}:{parts[2]:05.2f} UTC"
            except (ValueError, TypeError):
                pass
        return _fmt(raw_str, note)

    # ── 4. 其他（IFDRational 等）──
    s = str(value)
    if s:
        return s
    r = repr(value)
    if r:
        return r
    return f"<{type(value).__name__}>"


def _raw_val(value) -> str:
    """只输出原始值，不做任何格式化解释。"""
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, bytes):
        return value.hex(" ")
    return str(value)


def _fmt(raw: object, note: object) -> object:
    """组合原始值 + 解释。"""
    if note:
        return raw + " [" + note + "]"
    return raw


def _with_date_or_meaning_note(raw: str, tag_id: int) -> object:
    """对字符串值添加日期格式或含义解释。"""
    # 优先日期格式
    if tag_id in (0x0132, 0x9003, 0x9004, 29):
        s = raw.strip()
        if len(s) >= 10:
            formatted = s.replace(":", "-", 2)
            return _fmt(raw, formatted)
    # 再查标准化含义（如 ExifVersion、GPSStatus 等）
    meaning = exif_tags.lookup_meaning(tag_id, raw)
    return _fmt(raw, meaning)


def _to_bytes(value) -> bytes | None:
    """将值安全转为 bytes，无法转换返回 None。"""
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("latin-1")
    if isinstance(value, (tuple, list)):
        try:
            return bytes(value)
        except (ValueError, TypeError):
            return None
    # int/float 不转 bytes，保留为数值类型走含义查找
    return None


def _resolve_ifd(tag_id: int, ifd_name: str) -> str:
    """解析主 IFD 中标签所属的实际子 IFD。"""
    if ifd_name == "IFD":
        exif_tags = {271, 272, 305, 306, 33432, 33434, 33437, 34850, 34855,
                     36864, 36867, 36868, 37121, 37122, 37377, 37378, 37379,
                     37380, 37381, 37382, 37383, 37384, 37385, 37386, 37500,
                     37510, 40960, 40961, 40962, 40963, 41495, 41728, 41729,
                     41730, 41985, 41986, 41987, 41988, 41989, 41990, 41991,
                     41992, 41993, 41994, 41995, 41996, 42016, 42032, 42033,
                     42034, 42035, 42036, 42037}
        if tag_id in exif_tags:
            return "Exif"
    mapping = {"IFD": "Image", "Exif": "Exif", "GPS": "GPS",
               "Interop": "Interop", "Makernote": "Makernote"}
    return mapping.get(ifd_name, ifd_name)


def _safe_detail(tag_id: int, tag_name: str, raw: bytes | None,
                 make_hint: str) -> dict | None:
    """深入解析的单点兜底：解析出任何问题都只影响该属性本身。"""
    try:
        return meta_detail.build_detail(tag_id, tag_name, raw, make_hint)
    except Exception:
        logger.warning("属性 %s 深入解析失败，降级为原始字节", tag_name, exc_info=True)
        return None


def _iter_ifd(exif_obj, ifd_id: int, ifd_name: str, make_hint: str = "") -> list[dict]:
    """迭代一个 IFD，返回条目列表（大段字节属性附带展开详情）。"""
    entries: list[dict] = []
    try:
        if ifd_id == 0:
            items = exif_obj.items()
        else:
            ifd = exif_obj.get_ifd(ifd_id)
            if not ifd:
                return []
            items = ifd.items()
    except Exception as e:
        logger.debug("Failed to read IFD %s: %s", ifd_name, e)
        return []

    for tag_id, value in items:
        if tag_id is None:
            continue
        ifd_label = ifd_name if ifd_name != "IFD" else _resolve_ifd(tag_id, "IFD")
        tag_name = exif_tags.tag_name(tag_id, ifd_label)
        # XMP / ICC / MakerNote 这类大段字节：先尝试深入解析，失败保留原始字节
        raw_bytes = _to_bytes(value)
        detail = _safe_detail(tag_id, tag_name, raw_bytes, make_hint)
        if detail:
            # 能展开的属性值列只显示字节数，内容看展开树
            parsed = _format_size(len(raw_bytes))
        else:
            parsed = _parse_value(value, tag_id, tag_name)
        value_zh, value_en = i18n.split(parsed)
        logger.debug(
            "EXIF tag=%d name=%s type=%s ifd=%s value=%s",
            tag_id, tag_name, type(value).__name__, ifd_label, value_zh[:80],
        )
        entry = {
            "tag_id": tag_id,
            "tag_name": tag_name,
            "value": value_zh,
            "value_en": value_en,
            "ifd": ifd_label,
        }
        if detail:
            entry["detail"] = detail
        entries.append(entry)

    return entries


def extract_exif(file_path: Path) -> list[dict]:
    """提取图片的 EXIF 数据，返回标签列表。"""
    try:
        with Image.open(file_path) as img:
            exif_obj = img.getexif()
            icc_profile = img.info.get("icc_profile") if img.info else None
    except Exception:
        return []

    if not exif_obj:
        return []

    try:
        make = exif_obj.get(271) or ""
    except Exception:
        make = ""
    make_hint = make if isinstance(make, str) else ""

    entries: list[dict] = []

    for ifd_id, ifd_name in [(0, "IFD"), (0x8769, "Exif"), (0x8825, "GPS"), (0xA005, "Interop")]:
        entries.extend(_iter_ifd(exif_obj, ifd_id, ifd_name, make_hint))

    # JPEG 的 ICC 通常在 APP2 段而不是 EXIF 标签，Pillow 只在 info 里给原始字节
    if (
        isinstance(icc_profile, bytes)
        and icc_profile
        and not any(e["tag_id"] == 34675 for e in entries)
    ):
        detail = _safe_detail(
            34675, "InterColorProfile", icc_profile, make_hint
        )
        if detail:
            entries.append({
                "tag_id": 34675,
                "tag_name": "InterColorProfile",
                "value": _format_size(len(icc_profile)),
                "ifd": "Image",
                "detail": detail,
            })

    return entries
