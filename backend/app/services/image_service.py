"""Image file processing: EXIF extraction.

属性面板走 Pillow 的高层接口；标签名与含义解释复用 exif_tags 的共享表，
与结构树的 TIFF/IFD 适配器保持同一份数据来源。
"""

import logging
from pathlib import Path

from PIL import Image

from app.services import exif_tags

logger = logging.getLogger(__name__)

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


def _parse_value(value, tag_id: int = 0, tag_name: str = "") -> str:
    """将任意 EXIF 值转为可读字符串，遵循'原始值 [解释]'格式。"""
    note: str | None = None  # 解释文本

    # ── 1. 尝试提取原始字节 ──
    raw = _to_bytes(value)

    if raw is not None:
        # 1a. ComponentsConfiguration：hex + 通道名称
        if tag_id in (0x9101, 37121) or tag_name == "ComponentsConfiguration":
            parts = [_COMPONENT_NAMES.get(b, str(b)) for b in raw]
            note = ", ".join(parts)
            return _fmt(raw.hex(" "), note)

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
        return raw.hex(" ")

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


def _fmt(raw: str, note: str | None) -> str:
    """组合原始值 + 解释。"""
    if note:
        return f"{raw} [{note}]"
    return raw


def _with_date_or_meaning_note(raw: str, tag_id: int) -> str:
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


def _iter_ifd(exif_obj, ifd_id: int, ifd_name: str) -> list[dict]:
    """迭代一个 IFD，返回条目列表。"""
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
        parsed = _parse_value(value, tag_id, tag_name)
        logger.debug(
            "EXIF tag=%d name=%s type=%s ifd=%s value=%s",
            tag_id, tag_name, type(value).__name__, ifd_label, parsed[:80],
        )
        entries.append({
            "tag_id": tag_id,
            "tag_name": tag_name,
            "value": parsed,
            "ifd": ifd_label,
        })

    return entries


def extract_exif(file_path: Path) -> list[dict]:
    """提取 JPEG 文件的 EXIF 数据，返回标签列表。"""
    try:
        img = Image.open(file_path)
        exif_obj = img.getexif()
    except Exception:
        return []

    if not exif_obj:
        return []

    entries: list[dict] = []

    for ifd_id, ifd_name in [(0, "IFD"), (0x8769, "Exif"), (0x8825, "GPS"), (0xA005, "Interop")]:
        entries.extend(_iter_ifd(exif_obj, ifd_id, ifd_name))

    return entries
