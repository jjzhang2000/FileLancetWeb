"""CR2 / CRW 结构解析测试：正常解析、注册表区分、边界与损坏降级。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from PIL import Image  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import analysis_service, file_service, stats_service  # noqa: E402
from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import cr2, crw  # noqa: E402


def _tiny_jpeg() -> bytes:
    """生成一张可被 Pillow 完整解码的小 JPEG（用于预览断言）。"""
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 30, 30)).save(buffer, "JPEG")
    return buffer.getvalue()


def _decode(raw: bytes) -> str:
    """完整解码图片，返回格式与尺寸；失败时让测试直接报错。"""
    image = Image.open(io.BytesIO(raw))
    image.load()
    return f"{image.format} {image.size[0]}x{image.size[1]}"


# ---------------------------------------------------------------------------
# CR2 构造：TIFF 头 + CR 标记 + IFD0 → IFD1（缩略图）→ RAW IFD
# ---------------------------------------------------------------------------


def _u16(value: int) -> bytes:
    return struct.pack("<H", value)


def _u32(value: int) -> bytes:
    return struct.pack("<I", value)


def _ifd(entries: list[tuple[int, int, int, bytes]], start: int, next_offset: int = 0) -> bytes:
    """构造一个 IFD；测试里的值都内联在条目里，长度与偏移可预先算准。"""
    head_len = 2 + 12 * len(entries) + 4
    body = b""
    packed: list[bytes] = []
    for tag, tag_type, count, value in entries:
        if len(value) <= 4:
            packed.append(struct.pack("<HHI", tag, tag_type, count) + value.ljust(4, b"\x00"))
        else:
            offset = start + head_len + len(body)
            packed.append(struct.pack("<HHI", tag, tag_type, count) + _u32(offset))
            body += value
    return struct.pack("<H", len(entries)) + b"".join(packed) + _u32(next_offset) + body


def cr2_bytes(chain_raw: bool = True, width: int = 640, height: int = 480) -> bytes:
    """构造一份最小 CR2：IFD0（尺寸）→ IFD1（JPEG 缩略图）→ RAW IFD。"""
    jpeg = _tiny_jpeg()
    raw_data = b"\xa5" * 16
    ifd0_entries = [
        (0x0100, 3, 1, _u16(width)),
        (0x0101, 3, 1, _u16(height)),
        (0x0103, 3, 1, _u16(1)),
    ]
    ifd1_entries = [
        (0x0201, 4, 1, _u32(0)),  # JPEG 偏移，稍后回填
        (0x0202, 4, 1, _u32(len(jpeg))),
    ]
    raw_entries = [
        (0x0100, 3, 1, _u16(width)),
        (0x0101, 3, 1, _u16(height)),
        (0x0103, 3, 1, _u16(1)),
        (0x0111, 4, 1, _u32(0)),  # RAW 条带偏移，稍后回填
        (0x0117, 4, 1, _u32(len(raw_data))),
    ]
    ifd0_len = 2 + 12 * len(ifd0_entries) + 4
    ifd1_len = 2 + 12 * len(ifd1_entries) + 4
    raw_len = 2 + 12 * len(raw_entries) + 4
    ifd0_at = 16
    ifd1_at = ifd0_at + ifd0_len
    raw_at = ifd1_at + ifd1_len
    jpeg_at = raw_at + raw_len
    data_at = jpeg_at + len(jpeg)

    ifd1_entries[0] = (0x0201, 4, 1, _u32(jpeg_at))
    raw_entries[3] = (0x0111, 4, 1, _u32(data_at))
    ifd0 = _ifd(ifd0_entries, ifd0_at, ifd1_at)
    ifd1 = _ifd(ifd1_entries, ifd1_at, raw_at if chain_raw else 0)
    raw = _ifd(raw_entries, raw_at, 0)
    header = b"II" + _u16(42) + _u32(16) + b"CR\x02\x00" + _u32(raw_at)
    return header + ifd0 + ifd1 + raw + jpeg + raw_data


def cr2_strip_bytes() -> bytes:
    """构造用 JPEG 压缩条带承载预览的 CR2（Compression=6）。"""
    jpeg = _tiny_jpeg()
    raw_data = b"\xa5" * 16
    ifd0_entries = [
        (0x0100, 3, 1, _u16(640)),
        (0x0101, 3, 1, _u16(480)),
        (0x0103, 3, 1, _u16(6)),  # JPEG 压缩
        (0x0111, 4, 1, _u32(0)),
        (0x0117, 4, 1, _u32(len(jpeg))),
    ]
    raw_entries = [
        (0x0100, 3, 1, _u16(640)),
        (0x0101, 3, 1, _u16(480)),
        (0x0103, 3, 1, _u16(1)),  # 未压缩 RAW
        (0x0111, 4, 1, _u32(0)),
        (0x0117, 4, 1, _u32(len(raw_data))),
    ]
    ifd0_len = 2 + 12 * len(ifd0_entries) + 4
    raw_len = 2 + 12 * len(raw_entries) + 4
    ifd0_at = 16
    raw_at = ifd0_at + ifd0_len
    jpeg_at = raw_at + raw_len
    data_at = jpeg_at + len(jpeg)
    ifd0_entries[3] = (0x0111, 4, 1, _u32(jpeg_at))
    raw_entries[3] = (0x0111, 4, 1, _u32(data_at))
    ifd0 = _ifd(ifd0_entries, ifd0_at, raw_at)
    raw = _ifd(raw_entries, raw_at, 0)
    header = b"II" + _u16(42) + _u32(16) + b"CR\x02\x00" + _u32(raw_at)
    return header + ifd0 + raw + jpeg + raw_data


# ---------------------------------------------------------------------------
# CRW 构造：26 字节文件头 + 堆块（记录体 + 末尾目录）
# ---------------------------------------------------------------------------


class _Inline:
    """CIFF 目录内联值：直接写进目录条目的长度/偏移字段（8 字节）。"""

    def __init__(self, value: bytes):
        self.value = value


def _ciff_block(records: list[tuple[int, object]]) -> bytes:
    """构造一个 CIFF 堆块：记录体依次排列，目录放在末尾并回填相对偏移。"""
    body = b""
    offsets: list[int] = []
    for _tag, payload in records:
        offsets.append(len(body))
        if not isinstance(payload, _Inline):
            body += payload
    directory = struct.pack("<H", len(records))
    for (tag, payload), pointer in zip(records, offsets):
        if isinstance(payload, _Inline):
            directory += struct.pack("<H", tag | 0x4000) + payload.value.ljust(8, b"\x00")[:8]
        else:
            directory += struct.pack("<HII", tag, len(payload), pointer)
    directory += _u32(len(body))
    return body + directory


def crw_bytes() -> bytes:
    """构造一份最小 CRW：RAW 数据 + 内嵌 JPEG + 两级子目录（含目录内联值）。"""
    raw = b"RAW-DATA-1234567"
    jpeg = _tiny_jpeg()
    nested = _ciff_block([
        (0x1814, b""),  # 测光 EV（目录内联值）
    ])
    image_props = _ciff_block([
        (0x1810, b"\x00" * 8),  # 图像信息
        (0x5803, b""),  # 0x1803 图像格式，值内联在目录里
        (0x3003, nested),  # 测光信息子目录
    ])
    heap = _ciff_block([
        (0x2005, raw),
        (0x2007, jpeg),
        (0x300A, image_props),
    ])
    header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
    return header + heap


def crw_fields_bytes() -> bytes:
    """构造带 ImageInfo / ShotInfo / WhiteSample / ColorBalance 等记录的 CRW。"""
    image_info = struct.pack("<IIfiIII", 2048, 1536, 1.0, 0, 8, 24, 0x101)
    image_format = _Inline(_u32(0x00020001) + struct.pack("<f", 10.0))
    timestamp = struct.pack("<III", 1065594172, 0, 0)
    make_model = b"Canon\x00Canon PowerShot G1\x00"

    shot = [0] * 26
    shot[1] = 0
    shot[2] = 128
    shot[3] = 115
    shot[4] = 73
    shot[5] = 170
    shot[6] = 0
    shot[7] = 0
    shot[13] = 0
    shot[15] = 0
    shot_info = struct.pack("<26h", *shot)

    white = [0] * 51
    white[0] = 102
    white[1], white[2], white[3], white[4], white[5] = 8, 8, 1048, 783, 10
    white_sample = struct.pack("<51h", *white)

    color_balance = [0] * 41
    color_balance[1:5] = [100, 200, 200, 150]
    color_balance[5:9] = [110, 210, 210, 160]
    color_balance = struct.pack("<41h", *color_balance)

    color_info2 = bytearray(256)
    struct.pack_into("<I", color_info2, 66, 5)
    struct.pack_into("<I", color_info2, 70, 7)
    struct.pack_into("<H", color_info2, 74, 512)

    decoder = struct.pack("<IIII", 1, 0, 0x202, 2257351)
    flash_params = struct.pack("<4H", 10, 20, 30, 40)
    measured_color = b"\x00\x00" + struct.pack("<4H", 1000, 2000, 2000, 1500)
    exposure = struct.pack("<fff", -0.5, 5.0, 4.0)
    flash = struct.pack("<ff", 8.0, 0.5)

    image_props = _ciff_block([
        (0x1803, image_format),
        (0x1810, image_info),
        (0x100A, _Inline(_u16(0))),
        (0x1817, _Inline(_u32(1161693))),
        (0x180E, timestamp),
        (0x080A, make_model),
        (0x101C, _Inline(_u16(100))),
        (0x10AE, _Inline(_u16(5500))),
        (0x10B4, _Inline(_u16(1))),
        (0x1834, _Inline(_u32(0x04040000))),
        (0x102A, shot_info),
        (0x1030, white_sample),
        (0x10A9, color_balance),
        (0x10AA, measured_color),
        (0x10B5, struct.pack("<5H", 0, 3, 0, 2048, 1536)),
        (0x1818, exposure),
        (0x1813, flash),
        (0x102C, bytes(color_info2)),
        (0x1028, flash_params),
        (0x1835, decoder),
        (0x0036, b"\x00" * 16),  # 未定义记录：保留 Hex
    ])
    heap = _ciff_block([(0x300A, image_props)])
    header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
    return header + heap


class _TempCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str) -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]

    def types(self, nodes) -> list[str]:
        return [node.extra.get("tree_type") for node in nodes]

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return info, analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )


class Cr2LayoutTest(_TempCase):
    def test_root_and_private_ifd(self):
        path = self.write(cr2_bytes(), "sample.cr2")
        result = cr2.build_result(path)

        self.assertEqual(result.format, "cr2")
        self.assertEqual(
            self.labels(result.root.children),
            ["CR2 Header", "IFD0", "IFD1", "CR2 私有 IFD"],
        )
        self.assertEqual(
            self.types(result.root.children),
            ["header", "ifd", "ifd", "ifd"],
        )
        header, ifd0, ifd1, raw = result.root.children
        self.assertIn("CR2 2.0", header.description)
        self.assertIn("RAW IFD @ 0x", header.description)
        self.assertIn("Little endian", header.description_en)
        self.assertIn("640 × 480", ifd0.description)
        self.assertIn("内嵌 JPEG 缩略图", ifd1.description)
        self.assertIn("Embedded JPEG thumbnail", ifd1.description_en)
        self.assertIn("RAW 数据 16 B", raw.description)
        self.assertIn("RAW data 16 B", raw.description_en)

    def test_private_ifd_expands_entries_and_strip(self):
        path = self.write(cr2_bytes(), "sample.cr2")
        entries = cr2.build_result(path, "/3").root.children
        self.assertEqual(
            self.labels(entries),
            ["0x0100", "0x0101", "0x0103", "0x0111", "0x0117"],
        )
        self.assertIn("ImageWidth", entries[0].description)
        self.assertIn("= 640", entries[0].description)

        strip = cr2.build_result(path, "/3/3").root.children
        self.assertEqual(self.labels(strip), ["Tag", "Value", "Strip 0"])
        self.assertEqual(strip[2].length, 16)
        hexed = node_view.node_hex(cr2.build_result, path, "/3/3/2", 0, 64)
        self.assertIn("A5 A5", hexed["dump"])

    def test_entry_value_and_paging(self):
        path = self.write(cr2_bytes(), "sample.cr2")
        self.assertEqual(
            cr2.build_result(path, "/1/0", want_value=True).value, "640"
        )
        first = cr2.build_result(path, "/3", limit=2)
        self.assertEqual(len(first.root.children), 2)
        self.assertTrue(first.has_more)
        second = cr2.build_result(path, "/3", offset=first.next_offset, limit=2)
        self.assertEqual(len(second.root.children), 2)
        self.assertTrue(second.has_more)

    def test_raw_ifd_outside_chain_is_appended(self):
        path = self.write(cr2_bytes(chain_raw=False), "sample.cr2")
        result = cr2.build_result(path)
        self.assertEqual(
            self.labels(result.root.children),
            ["CR2 Header", "IFD0", "IFD1", "CR2 私有 IFD"],
        )
        self.assertIn("RAW 数据 16 B", result.root.children[-1].description)

    def test_preview_jpeg_from_thumbnail(self):
        path = self.write(cr2_bytes(), "sample.cr2")
        raw, mime = cr2.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertTrue(raw.startswith(b"\xff\xd8"))
        self.assertTrue(raw.endswith(b"\xff\xd9"))
        self.assertEqual(_decode(raw), "JPEG 8x8")

    def test_preview_jpeg_from_compressed_strip(self):
        path = self.write(cr2_strip_bytes(), "sample.cr2")
        raw, mime = cr2.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(_decode(raw), "JPEG 8x8")

    def test_preview_jpeg_missing_is_readable_error(self):
        content = b"II" + _u16(42) + _u32(0x100) + b"CR\x02\x00" + _u32(0x110)
        with self.assertRaises(LazyStructureError) as raised:
            cr2.preview_jpeg(self.write(content, "sample.cr2"))
        self.assertIn("JPEG", str(raised.exception))

    def test_plain_tiff_named_cr2_is_rejected(self):
        plain = b"II" + _u16(42) + _u32(8) + _ifd([(0x0100, 3, 1, _u16(4))], 8, 0)
        with self.assertRaises(LazyStructureError) as raised:
            cr2.build_result(self.write(plain, "sample.cr2"))
        self.assertIn("CR2", str(raised.exception))

    def test_truncated_ifd_degrades(self):
        content = b"II" + _u16(42) + _u32(0x100) + b"CR\x02\x00" + _u32(0x110)
        result = cr2.build_result(self.write(content, "sample.cr2"))
        self.assertEqual(
            self.labels(result.root.children), ["CR2 Header", "IFD0", "CR2 私有 IFD"]
        )
        self.assertTrue(result.root.children[1].extra["tree_truncated"])
        self.assertIn("越界", result.root.children[1].description)
        self.assertTrue(result.root.children[2].extra["tree_truncated"])

    def test_empty_file_rejected(self):
        with self.assertRaises(LazyStructureError):
            cr2.build_result(self.write(b"", "sample.cr2"))


class CrwLayoutTest(_TempCase):
    def test_root_and_nested_directories(self):
        path = self.write(crw_bytes(), "sample.crw")
        result = crw.build_result(path)

        self.assertEqual(result.format, "crw")
        self.assertEqual(
            self.labels(result.root.children),
            ["CRW Header", "0x2005", "0x2007", "0x300A"],
        )
        self.assertEqual(
            self.types(result.root.children),
            ["header", "record", "record", "folder"],
        )
        header, raw, jpeg, folder = result.root.children
        self.assertIn("CIFF 容器", header.description)
        self.assertIn("头 26 B", header.description)
        self.assertIn("CIFF container", header.description_en)
        self.assertIn("RAW 数据", raw.description)
        self.assertIn("内嵌 JPEG 原图", jpeg.description)
        self.assertIn("图像属性", folder.description)

        fields = crw.build_result(path, "/0").root.children
        self.assertEqual(
            self.labels(fields), ["Signature", "头长度", "Signature", "根目录"]
        )
        self.assertEqual(fields[1].label_en, "Header length")

        records = crw.build_result(path, "/3").root.children
        self.assertEqual(
            self.labels(records), ["0x1810", "0x1803", "0x3003"]
        )
        self.assertIn("目录内联值", records[1].description)
        self.assertIn("Inline value", records[1].description_en)
        nested = crw.build_result(path, "/3/2").root.children
        self.assertEqual(self.labels(nested), ["0x1814"])

    def test_record_bytes_and_jpeg_preview(self):
        path = self.write(crw_bytes(), "sample.crw")
        hexed = node_view.node_hex(crw.build_result, path, "/1", 0, 64)
        self.assertEqual(
            bytes(hexed["bytes"]), b"RAW-DATA-1234567"
        )
        info = node_view.node_info(crw.build_result, path, "/2")
        self.assertEqual(info["preview"]["kind"], "image")
        self.assertEqual(info["preview"]["mime"], "image/jpeg")

        preview = node_view.node_preview(crw.build_result, path, "/2")
        self.assertEqual(preview["kind"], "image")
        self.assertEqual(preview["mime"], "image/jpeg")
        self.assertTrue(preview["data"].startswith(b"\xff\xd8"))
        self.assertTrue(preview["data"].endswith(b"\xff\xd9"))
        self.assertEqual(_decode(preview["data"]), "JPEG 8x8")

    def test_binary_records_are_parsed_into_fields(self):
        path = self.write(crw_fields_bytes(), "fields.crw")
        props = {
            node.label: node for node in crw.build_result(path).root.children
        }["0x300A"]
        records = crw.build_result(path, props.extra["tree_path"]).root.children
        by_label = {node.label: node for node in records}

        def fields(label: str):
            return crw.build_result(
                path, by_label[label].extra["tree_path"]
            ).root.children

        def values(label: str) -> dict[str, str]:
            return {field.label: field.description for field in fields(label)}

        self.assertIn("已解析 2 个字段", by_label["0x1803"].description)
        self.assertEqual(
            values("0x1803"), {"文件格式": "CRW", "目标压缩比": "10"}
        )

        info = values("0x1810")
        self.assertEqual(info["图像宽度"], "2048 px")
        self.assertEqual(info["图像高度"], "1536 px")
        self.assertEqual(info["像素宽高比"], "1.000")
        self.assertEqual(info["旋转"], "0°")
        self.assertEqual(info["组件位深"], "8 bit")
        self.assertEqual(info["色彩位深"], "24 bit")
        self.assertEqual(info["色彩/黑白标记"], "0x0101")

        self.assertEqual(values("0x100A")["目标图像类型"], "实拍主体")
        self.assertEqual(fields("0x100A")[0].description_en, "Real-world Subject")
        self.assertEqual(values("0x1817")["文件编号"], "116-1693")
        self.assertEqual(values("0x101C")["基础 ISO"], "ISO 100")
        self.assertEqual(values("0x10AE")["色温"], "5500 K")
        self.assertEqual(values("0x10B4")["色彩空间"], "sRGB")
        self.assertEqual(values("0x1834")["机型 ID"], "PowerShot G1")

        shot = values("0x102A")
        self.assertEqual(shot["基础 ISO"], "ISO 50")
        self.assertEqual(shot["测光 EV"], "8.59 EV")
        self.assertEqual(shot["目标光圈"], "f/2.2")
        self.assertEqual(shot["目标快门"], "1/40 s")
        self.assertEqual(shot["曝光补偿"], "+0.00 EV")
        self.assertEqual(shot["白平衡"], "自动")
        self.assertEqual(fields("0x102A")[6].description_en, "Auto")

        exposure = values("0x1818")
        self.assertEqual(exposure["曝光补偿"], "-0.50 EV")
        self.assertEqual(exposure["快门速度值"], "1/32 s")
        self.assertEqual(exposure["光圈值"], "f/4.0")
        self.assertEqual(values("0x1813"), {"闪光指数": "8", "闪光阈值": "0.5"})

        make_model = values("0x080A")
        self.assertEqual(make_model["相机厂商"], "Canon")
        self.assertEqual(make_model["相机型号"], "Canon PowerShot G1")

        white = values("0x1030")
        self.assertEqual(white["采样宽度"], "8")
        self.assertEqual(white["采样高度"], "8")
        self.assertEqual(white["左边框"], "1048")
        self.assertEqual(white["上边框"], "783")
        self.assertEqual(white["采样位深"], "10")

        self.assertEqual(
            values("0x10A9")["白平衡系数（自动）"], "100, 200, 200, 150"
        )
        self.assertEqual(
            values("0x10AA")["实测 R/G/G/B"], "1000, 2000, 2000, 1500"
        )
        jpeg_info = values("0x10B5")
        self.assertEqual(jpeg_info["JPEG 质量"], "Fine")
        self.assertEqual(jpeg_info["JPEG 尺寸"], "Large")
        self.assertEqual(jpeg_info["JPEG 宽度"], "2048 px")
        self.assertEqual(jpeg_info["JPEG 高度"], "1536 px")

        color_info = values("0x102C")
        self.assertEqual(color_info["快门半按时间"], "5 ms")
        self.assertEqual(color_info["拍摄耗时"], "7 ms")
        self.assertEqual(color_info["自定义白平衡"], "开启")

        self.assertEqual(
            values("0x1028"),
            {
                "闪光参数 1": "10",
                "闪光参数 2": "20",
                "闪光参数 3": "30",
                "闪光参数 4": "40",
            },
        )
        decoder = values("0x1835")
        self.assertEqual(decoder["解码表编号"], "1")
        self.assertEqual(decoder["压缩数据偏移"], "0x00000202")
        self.assertEqual(decoder["压缩数据长度"], "2,257,351 B")
        self.assertEqual(
            values("0x180E")["拍摄时间（UTC）"], "2003-10-08 06:22:52 UTC"
        )

        # 未定义记录保持 Hex，不硬编造字段
        unknown = by_label["0x0036"]
        self.assertFalse(unknown.extra.get("tree_has_children"))
        self.assertIn("未命名记录", unknown.description)

    def test_truncated_binary_record_has_no_fields(self):
        image_props = _ciff_block([(0x1810, b"\x00" * 12)])
        heap = _ciff_block([(0x300A, image_props)])
        header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
        path = self.write(header + heap, "truncated.crw")
        props = {
            node.label: node for node in crw.build_result(path).root.children
        }["0x300A"]
        record = crw.build_result(path, props.extra["tree_path"]).root.children[0]
        self.assertFalse(record.extra.get("tree_has_children"))
        self.assertIn("12 B", record.description)

    def test_parsed_fields_have_english_text(self):
        path = self.write(crw_fields_bytes(), "fields.crw")
        props = {
            node.label: node for node in crw.build_result(path).root.children
        }["0x300A"]
        records = crw.build_result(path, props.extra["tree_path"]).root.children

        def walk(nodes):
            for node in nodes:
                for attribute in ("label_en", "description_en"):
                    value = getattr(node, attribute) or ""
                    self.assertNotRegex(value, r"[\u3400-\u9fff]")
                if node.extra.get("tree_has_children"):
                    walk(crw.build_result(path, node.extra["tree_path"]).root.children)

        walk(records)

    def test_preview_jpeg_from_record(self):
        path = self.write(crw_bytes(), "sample.crw")
        raw, mime = crw.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(_decode(raw), "JPEG 8x8")

    def test_preview_jpeg_missing_is_readable_error(self):
        content = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12 + b"\x00" * 6
        with self.assertRaises(LazyStructureError) as raised:
            crw.preview_jpeg(self.write(content, "sample.crw"))
        self.assertIn("JPEG", str(raised.exception))

    def test_value_request_is_rejected(self):
        path = self.write(crw_bytes(), "sample.crw")
        with self.assertRaises(LazyStructureError):
            crw.build_result(path, "/1", want_value=True)

    def test_short_header_rejected(self):
        with self.assertRaises(LazyStructureError):
            crw.build_result(self.write(b"II\x1a\x00\x00\x00HEAP", "sample.crw"))

    def test_bad_signature_rejected(self):
        content = b"II" + _u32(26) + b"HEAPXXXX" + b"\x00" * 12
        with self.assertRaises(LazyStructureError):
            crw.build_result(self.write(content, "sample.crw"))

    def test_bad_header_length_rejected(self):
        content = b"II" + _u32(0xFFFF) + b"HEAPCCDR" + b"\x00" * 12
        with self.assertRaises(LazyStructureError):
            crw.build_result(self.write(content, "sample.crw"))

    def test_truncated_directory_degrades(self):
        header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
        # 堆块末尾 4 字节指向块外：目录无法定位，只给可读截断节点
        content = header + b"\x00" * 4 + _u32(0xFFFF)
        result = crw.build_result(self.write(content, "sample.crw"))
        self.assertEqual(self.labels(result.root.children), ["CRW Header", "目录"])
        self.assertTrue(result.root.children[1].extra["tree_truncated"])

    def test_subdirectory_pointer_out_of_range(self):
        heap = struct.pack("<H", 1) + struct.pack(
            "<HII", 0x300A, 6, 0xFFFF
        ) + _u32(0)
        header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
        result = crw.build_result(self.write(header + heap, "sample.crw"))
        folder = result.root.children[1]
        self.assertEqual(folder.extra["tree_type"], "folder")
        self.assertTrue(folder.extra["tree_truncated"])
        self.assertIn("越界", folder.description)

    def test_record_length_overruns_block(self):
        heap = struct.pack("<H", 1) + struct.pack(
            "<HII", 0x2005, 0xFFFF, 0
        ) + _u32(0)
        header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
        result = crw.build_result(self.write(header + heap, "sample.crw"))
        record = result.root.children[1]
        self.assertTrue(record.extra["tree_truncated"])
        self.assertIn("已截断", record.description)

    def test_bad_directory_entry(self):
        heap = struct.pack("<H", 1) + struct.pack(
            "<HII", 0x8001, 0, 0
        ) + _u32(0)
        header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
        result = crw.build_result(self.write(header + heap, "sample.crw"))
        record = result.root.children[1]
        self.assertTrue(record.extra["tree_truncated"])
        self.assertIn("目录条目损坏", record.description)

    def test_directory_count_truncated(self):
        heap = struct.pack("<H", 9) + struct.pack(
            "<HII", 0x2005, 0, 0
        ) + _u32(0)
        header = b"II" + _u32(26) + b"HEAPCCDR" + b"\x00" * 12
        result = crw.build_result(self.write(header + heap, "sample.crw"))
        self.assertTrue(
            any(node.extra["tree_truncated"] for node in result.root.children)
        )
        self.assertIn("截断", result.root.children[-1].description)


class RawRegistryTest(_TempCase):
    def test_match_cr2_only_with_extension(self):
        self.assertEqual(
            registry.match("a.cr2", "image/CR2", "image/x-canon-cr2").id, "cr2"
        )
        self.assertEqual(
            registry.match("a.cr2", "image/CR2", "image/tiff").id, "cr2"
        )
        self.assertEqual(
            registry.match("a.cr2", "image/CR2", None).id, "cr2"
        )
        # .tif / .tiff 仍走 TIFF；CR2 内容改名成 .tif 也按 TIFF 容器解析
        self.assertEqual(
            registry.match("a.tif", "image/tiff", "image/tiff").id, "tiff"
        )
        self.assertEqual(
            registry.match("a.tiff", "image/tiff", "image/tiff").id, "tiff"
        )
        self.assertEqual(
            registry.match("a.tif", "image/tiff", "image/x-canon-cr2").id, "tiff"
        )
        # JPEG 内容命名成 .cr2 时按 JPEG 解析
        self.assertEqual(
            registry.match("a.cr2", "image/CR2", "image/jpeg").id, "jpeg"
        )

    def test_match_crw(self):
        self.assertEqual(
            registry.match("a.crw", "image/CRW", "application/octet-stream").id,
            "crw",
        )
        self.assertEqual(registry.match("a.crw", "image/CRW", None).id, "crw")
        self.assertEqual(
            registry.match("a.bin", "image/crw", None).id, "crw"
        )
        # 普通 TIFF 不会被 CRW 认领
        self.assertEqual(
            registry.match("a.tif", "image/tiff", "image/tiff").id, "tiff"
        )

    def test_analyze_valid_samples(self):
        cr2_info, cr2_analysis = self.analyze(cr2_bytes(), "sample.cr2")
        self.assertEqual(cr2_info["mime_type_detected"], "image/x-canon-cr2")
        self.assertFalse(cr2_info["mime_mismatch"])
        self.assertEqual(cr2_analysis.format, "cr2")
        self.assertEqual(cr2_analysis.format_label_en, "CR2 image")
        self.assertTrue(cr2_analysis.structure_available)
        self.assertEqual(cr2_analysis.preview, "image")

        crw_info, crw_analysis = self.analyze(crw_bytes(), "sample.crw")
        self.assertEqual(crw_analysis.format, "crw")
        self.assertEqual(crw_analysis.format_label_en, "CRW image")
        self.assertTrue(crw_analysis.structure_available)
        self.assertEqual(crw_analysis.preview, "image")

    def test_garbage_with_raw_extension_has_no_structure(self):
        cr2_analysis = self.analyze(b"\x00" * 64, "bad.cr2")[1]
        self.assertEqual(cr2_analysis.format, "cr2")
        self.assertFalse(cr2_analysis.structure_available)

        crw_analysis = self.analyze(b"\x00" * 64, "bad.crw")[1]
        self.assertEqual(crw_analysis.format, "crw")
        self.assertFalse(crw_analysis.structure_available)


class ImagePreviewApiTest(unittest.TestCase):
    """图片预览接口：RAW 取内嵌 JPEG，Content-Type 与可解码性都要正确。"""

    def setUp(self):
        patcher = mock.patch.object(stats_service, "increment_analyzed_files")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.addCleanup(self._cleanup_files)

    def _cleanup_files(self):
        for entry in list(file_service._file_registry.values()):
            entry["path"].unlink(missing_ok=True)
        file_service._file_registry.clear()

    def _upload(self, filename: str, content: bytes) -> str:
        response = self.client.post(
            "/api/file/upload",
            files={"file": (filename, content, "application/octet-stream")},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    def test_crw_file_and_node_preview_are_complete_jpeg(self):
        file_id = self._upload("sample.crw", crw_bytes())

        response = self.client.get(f"/api/file/{file_id}/image-preview")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("image/jpeg"))
        self.assertEqual(_decode(response.content), "JPEG 8x8")

        node = self.client.get(
            f"/api/file/{file_id}/node/preview", params={"path": "/2"}
        )
        self.assertEqual(node.status_code, 200)
        self.assertTrue(node.headers["content-type"].startswith("image/jpeg"))
        self.assertEqual(_decode(node.content), "JPEG 8x8")

    def test_cr2_file_preview_is_complete_jpeg(self):
        for content in (cr2_bytes(), cr2_strip_bytes()):
            file_id = self._upload("sample.cr2", content)
            response = self.client.get(f"/api/file/{file_id}/image-preview")
            self.assertEqual(response.status_code, 200)
            self.assertTrue(
                response.headers["content-type"].startswith("image/jpeg")
            )
            self.assertEqual(_decode(response.content), "JPEG 8x8")

    def test_native_jpeg_preview_keeps_original_bytes(self):
        raw = _tiny_jpeg()
        file_id = self._upload("plain.jpg", raw)
        response = self.client.get(f"/api/file/{file_id}/image-preview")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("image/jpeg"))
        self.assertEqual(response.content, raw)

    def test_jpeg_preview_is_cacheable_and_revalidates_to_304(self):
        """普通图片：允许浏览器缓存，重复请求带 If-None-Match 只回 304。"""
        file_id = self._upload("plain.jpg", _tiny_jpeg())

        first = self.client.get(f"/api/file/{file_id}/image-preview")
        self.assertEqual(first.status_code, 200)
        cache = first.headers["cache-control"]
        self.assertIn("private", cache)
        self.assertIn("max-age=600", cache)
        etag = first.headers["etag"]
        self.assertTrue(etag)

        second = self.client.get(
            f"/api/file/{file_id}/image-preview",
            headers={"If-None-Match": etag},
        )
        self.assertEqual(second.status_code, 304)
        self.assertEqual(second.content, b"")
        self.assertEqual(second.headers["etag"], etag)
        self.assertEqual(second.headers["cache-control"], cache)

    def test_raw_preview_is_cacheable_and_revalidates_to_304(self):
        """RAW 内嵌 JPEG：与原字节是不同表示，同样按 ETag 缓存并支持 304。"""
        file_id = self._upload("sample.crw", crw_bytes())

        first = self.client.get(f"/api/file/{file_id}/image-preview")
        self.assertEqual(first.status_code, 200)
        self.assertIn("private, max-age=600", first.headers["cache-control"])
        etag = first.headers["etag"]
        self.assertTrue(etag)

        second = self.client.get(
            f"/api/file/{file_id}/image-preview",
            headers={"If-None-Match": f"W/{etag}"},
        )
        self.assertEqual(second.status_code, 304)
        self.assertEqual(second.content, b"")

        # 不匹配的 ETag 仍回完整图片，不能误用缓存
        third = self.client.get(
            f"/api/file/{file_id}/image-preview",
            headers={"If-None-Match": '"stale"'},
        )
        self.assertEqual(third.status_code, 200)
        self.assertEqual(_decode(third.content), "JPEG 8x8")


if __name__ == "__main__":
    unittest.main()
