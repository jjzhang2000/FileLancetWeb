"""JPEG / TIFF 惰性结构适配器测试：段区间、分页、取值与容错。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.services import analysis_service, file_service  # noqa: E402
from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import jpeg, tiff  # noqa: E402

# 1x1 PNG 文件头（用于验证「PNG 改名成 .jpg」不再按 JPEG 解析）
PNG_1PX = bytes.fromhex("89504e470d0a1a0a0000000d49484452") + bytes(32)


def seg(marker: int, payload: bytes) -> bytes:
    """带长度字段的普通段。"""
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def sos_segment(scan: bytes) -> bytes:
    """SOS 头（1 个颜色分量）+ 熵编码数据。"""
    head = b"\x01\x01\x00\x00\x3f\x00"
    return b"\xff\xda" + struct.pack(">H", len(head) + 2) + head + scan


BIG_SCAN_BYTES = 20 * 1024 * 1024


def big_jpeg_bytes() -> bytes:
    """20MB 扫描段的 JPEG，用于大文件首屏测试；只在 .tmp/fixtures 生成一次。"""
    return (
        b"\xff\xd8"
        + seg(0xE0, b"JFIF\x00\x01\x02\x00\x00\x01\x00\x01\x00\x00")
        + sos_segment(b"\x11" * BIG_SCAN_BYTES)
        + b"\xff\xd9"
    )


def exif_tiff(make: str = "FileLancet") -> bytes:
    """最小 TIFF/EXIF：IFD0（Make + ExifIFD 指针）+ ExifIFD（曝光时间）。"""
    make_bytes = make.encode("ascii") + b"\x00"
    ifd0_pos = 8
    make_off = ifd0_pos + 2 + 2 * 12 + 4
    exif_ifd_off = make_off + len(make_bytes)
    rat_off = exif_ifd_off + 2 + 12 + 4

    out = bytearray(b"II" + struct.pack("<H", 42) + struct.pack("<I", ifd0_pos))
    out += struct.pack("<H", 2)
    out += struct.pack("<HHI", 0x010F, 2, len(make_bytes)) + struct.pack("<I", make_off)
    out += struct.pack("<HHI", 0x8769, 4, 1) + struct.pack("<I", exif_ifd_off)
    out += struct.pack("<I", 0)
    out += make_bytes
    out += struct.pack("<H", 1)
    out += struct.pack("<HHI", 0x829A, 5, 1) + struct.pack("<I", rat_off)
    out += struct.pack("<I", 0)
    out += struct.pack("<I", 1) + struct.pack("<I", 125)
    return bytes(out)


def sample_jpeg(make: str = "FileLancet", comment: str | None = None) -> bytes:
    """SOI + APP0 + APP1(EXIF) + DQT + SOF0 + [COM] + SOS + EOI。"""
    parts = [
        b"\xff\xd8",
        seg(0xE0, b"JFIF\x00\x01\x02\x00\x00\x01\x00\x01\x00\x00"),
        seg(0xE1, b"Exif\x00\x00" + exif_tiff(make)),
        seg(0xDB, b"\x00" + bytes(64)),
        seg(0xC0, b"\x08\x00\x10\x00\x10\x01\x01\x11\x00"),
    ]
    if comment is not None:
        parts.append(seg(0xFE, comment.encode("utf-8")))
    parts.append(sos_segment(b"\x11\x22\x33"))
    parts.append(b"\xff\xd9")
    return b"".join(parts)


class _TempCase(unittest.TestCase):
    """每个用例一个临时目录（.tmp/tmp 下，由 conftest 统一指定）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str = "sample.jpg") -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def build(self, content: bytes, name: str = "sample.jpg", **kwargs):
        return jpeg.build_result(self.write(content, name), **kwargs)

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]


class JpegSegmentTest(_TempCase):
    """段表：区间连续、层级与分页。"""

    def test_top_level_segments_cover_file(self):
        content = sample_jpeg()
        result = self.build(content)

        self.assertEqual(result.format, "jpeg")
        self.assertEqual(result.path, "")
        self.assertEqual(
            self.labels(result.root.children),
            ["SOI", "APP0", "APP1", "DQT", "SOF0", "SOS", "EOI"],
        )
        cursor = 0
        for child in result.root.children:
            self.assertEqual(child.offset, cursor)
            cursor += child.length
        self.assertEqual(cursor, len(content))
        self.assertEqual(result.total_size, len(content))

    def test_nodes_carry_tree_extra(self):
        result = self.build(sample_jpeg())
        node = result.root.children[1]
        self.assertEqual(node.extra["tree_path"], "/1")
        self.assertEqual(node.extra["tree_type"], "segment")
        self.assertTrue(node.extra["tree_container"])
        self.assertTrue(node.extra["tree_has_children"])

    def test_expand_segment_children(self):
        # APP15 没有专属字段解析：展开后是原始 Data 字节节点
        content = b"\xff\xd8" + seg(0xEF, b"abcd") + b"\xff\xd9"
        result = self.build(content, pointer="/1")
        data = result.root.children[0]
        self.assertEqual(data.label, "Data")
        self.assertEqual(data.offset, 6)
        self.assertEqual(data.length, 4)
        self.assertEqual(data.extra["tree_path"], "/1/0")

    def test_jfif_fields(self):
        result = self.build(sample_jpeg(), pointer="/1")
        self.assertEqual(
            self.labels(result.root.children),
            ["JFIF 版本", "密度单位", "X 密度", "Y 密度", "缩略图尺寸"],
        )
        self.assertEqual(result.root.children[0].description, "1.02")
        self.assertEqual(result.root.children[1].description, "无单位（仅纵横比）")
        self.assertEqual(result.root.children[3].description, "1")
        self.assertIn("JFIF v1.02", result.root.description)
        self.assertIn("1 × 1", result.root.description)

    def test_sof_frame_fields(self):
        result = self.build(sample_jpeg(), pointer="/4")
        self.assertEqual(
            self.labels(result.root.children),
            ["精度", "高度", "宽度", "分量数", "分量 1"],
        )
        self.assertEqual(result.root.children[0].description, "8 位")
        self.assertEqual(result.root.children[1].description, "16 px")
        self.assertEqual(result.root.children[3].description, "1")
        self.assertIn("采样 1×1", result.root.children[4].description)
        self.assertIn("16 × 16 px", result.root.description)

    def test_dht_tables_and_fields(self):
        # 1 张 DC 表：类别 0 / 编号 0 / 2 个码字
        counts = bytes([2] + [0] * 15)
        table = b"\x00" + counts + b"\x01\x02"
        content = b"\xff\xd8" + seg(0xC4, table) + b"\xff\xd9"
        result = self.build(content)
        self.assertIn("1 张霍夫曼表", result.root.children[1].description)
        tables = self.build(content, pointer="/1").root.children
        self.assertEqual(self.labels(tables), ["表 0"])
        self.assertIn("DC 表", tables[0].description)
        self.assertIn("2", tables[0].description)
        fields = self.build(content, pointer="/1/0").root.children
        self.assertEqual(self.labels(fields), ["表类别", "表编号", "码字总数"])
        self.assertEqual(fields[0].description, "DC 表")
        self.assertEqual(fields[2].description, "2")

    def test_dht_truncated_table_is_marked(self):
        # 只有 2 字节、不足一张表（17 B）：退回原始 Data 字节节点
        content = b"\xff\xd8" + seg(0xC4, b"\x10\x01") + b"\xff\xd9"
        result = self.build(content)
        self.assertEqual(result.root.children[1].label, "DHT")
        children = self.build(content, pointer="/1").root.children
        self.assertEqual(self.labels(children), ["Data"])

    def test_sof_truncated_header(self):
        content = b"\xff\xd8" + seg(0xC0, b"\x08\x00") + b"\xff\xd9"
        result = self.build(content)
        self.assertIn("帧头长度不足", result.root.children[1].description)
        self.assertTrue(result.root.children[1].extra["tree_truncated"])

    def test_sos_children_ranges(self):
        content = sample_jpeg()
        sos = self.build(content, pointer="/5").root
        header, data = sos.children
        self.assertEqual(header.label, "Header")
        self.assertEqual(header.offset, sos.offset + 4)
        self.assertEqual(header.length, 6)
        self.assertEqual(data.label, "Data")
        self.assertEqual(data.offset, header.offset + header.length)
        self.assertEqual(data.length, 3)

    def test_paging(self):
        content = b"".join(
            [b"\xff\xd8"] + [seg(0xEF, b"abcd") for _ in range(150)] + [b"\xff\xd9"]
        )
        first = self.build(content, limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)

        second = self.build(content, offset=first.next_offset, limit=100)
        self.assertEqual(len(second.root.children), 52)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[-1].label, "EOI")

    def test_limit_clamped_to_max_page(self):
        content = b"".join(
            [b"\xff\xd8"] + [seg(0xEF, b"a") for _ in range(600)] + [b"\xff\xd9"]
        )
        result = self.build(content, limit=100_000)
        self.assertEqual(len(result.root.children), 500)
        self.assertTrue(result.has_more)

    def test_missing_path(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_jpeg(), pointer="/99")


class JpegScanTest(_TempCase):
    """扫描段：渐进式多 SOS、RST 与字节填充。"""

    def test_progressive_multiple_scans(self):
        content = (
            b"\xff\xd8"
            + sos_segment(b"\x11" * 4)
            + seg(0xC4, b"\x00" * 5)
            + sos_segment(b"\x22" * 6)
            + b"\xff\xd9"
        )
        result = self.build(content)
        self.assertEqual(self.labels(result.root.children), ["SOI", "SOS", "DHT", "SOS", "EOI"])
        self.assertEqual(result.root.children[1].length, 2 + 8 + 4)
        self.assertEqual(result.root.children[3].length, 2 + 8 + 6)

        first_scan = self.build(content, pointer="/1")
        self.assertEqual(first_scan.root.children[1].length, 4)

    def test_restart_markers_and_byte_stuffing(self):
        scan = b"\x11\xff\x00\x22\xff\xd0\x33\xff\xd1\x44"
        content = b"\xff\xd8" + sos_segment(scan) + b"\xff\xd9"
        result = self.build(content)
        self.assertEqual(result.root.children[1].length, 2 + 8 + len(scan))
        data = self.build(content, pointer="/1").root.children[1]
        self.assertEqual(data.length, len(scan))
        self.assertEqual(data.offset, 2 + 2 + 8)


class JpegExifTest(_TempCase):
    """EXIF：IFD 嵌套、条目取值与段边界。"""

    def test_exif_nested_ifd(self):
        result = self.build(sample_jpeg(), pointer="/2")
        self.assertEqual(
            self.labels(result.root.children), ["TIFF Header", "IFD0", "ExifIFD"]
        )

        ifd0 = self.build(sample_jpeg(), pointer="/2/1")
        self.assertEqual(self.labels(ifd0.root.children), ["0x010F", "0x8769"])
        self.assertIn("Make", ifd0.root.children[0].description)

        entry = self.build(sample_jpeg(), pointer="/2/1/0")
        self.assertEqual(self.labels(entry.root.children), ["Tag", "Value"])
        self.assertEqual(entry.root.children[0].extra["tree_type"], "data")

    def test_long_ascii_value_is_fetchable(self):
        make = "F" * 300
        node = self.build(sample_jpeg(make=make), pointer="/2/1").root.children[0]
        self.assertTrue(node.extra["tree_truncated"])

        full = self.build(sample_jpeg(make=make), pointer="/2/1/0", want_value=True)
        self.assertEqual(full.value, f'"{make}"')
        self.assertFalse(full.value_truncated)

    def test_exif_pointer_outside_segment_is_clamped(self):
        # IFD0 偏移指向 APP1 之外（落在后面的 COM 段里），不得读出段外节点
        tiff_data = b"II" + struct.pack("<H", 42) + struct.pack("<I", 0x20)
        app1 = seg(0xE1, b"Exif\x00\x00" + tiff_data)
        fake_ifd = (
            struct.pack("<H", 1)
            + struct.pack("<HHI", 0x010F, 2, 2)
            + b"X\x00\x00\x00"
            + struct.pack("<I", 0)
        )
        com = seg(0xFE, bytes(20) + fake_ifd)
        content = b"\xff\xd8" + app1 + com + b"\xff\xd9"
        app1_start = 2
        app1_end = app1_start + len(app1)

        result = self.build(content, pointer="/1")
        self.assertTrue(result.root.children)
        for child in result.root.children:
            self.assertGreaterEqual(child.offset, app1_start)
            self.assertLessEqual(child.offset + child.length, app1_end)
        # 越界 IFD 指针只产出截断节点（不读段外、也不静默消失）
        self.assertEqual(self.labels(result.root.children), ["TIFF Header", "IFD0"])
        self.assertTrue(result.root.children[1].extra["tree_truncated"])
        self.assertIn("越界", result.root.children[1].description)


class JpegErrorTest(_TempCase):
    """截断与畸形输入：只抛 LazyStructureError，不再出现越界异常。"""

    def test_short_jfif_header_does_not_raise(self):
        # 曾经在这里抛 IndexError：JFIF 标识后不足 8 字节却去读版本/单位
        content = b"\xff\xd8\xff\xe0\x00\x07JFIF\x00"
        result = self.build(content)
        self.assertEqual(self.labels(result.root.children), ["SOI", "APP0"])
        node = result.root.children[1]
        self.assertEqual(node.length, len(content) - 2)
        self.assertFalse(node.extra["tree_truncated"])
        self.assertEqual(node.extra["tree_has_children"], True)

    def test_truncated_segment_is_marked(self):
        # 声明的段长超过文件末尾：按文件末尾截断并标记
        content = b"\xff\xd8\xff\xe0\x00\x07JFIF"
        result = self.build(content)
        node = result.root.children[1]
        self.assertTrue(node.extra["tree_truncated"])
        self.assertEqual(node.offset + node.length, len(content))

    def test_sos_header_truncated_at_eof(self):
        content = b"\xff\xd8\xff\xda\x00\x02"
        result = self.build(content)
        self.assertEqual(self.labels(result.root.children), ["SOI", "SOS"])

    def test_invalid_segment_length_is_skipped(self):
        content = b"\xff\xd8\xff\xe1\x00\x00\x01\x02\xff\xd9"
        result = self.build(content)
        labels = self.labels(result.root.children)
        self.assertEqual(labels, ["SOI", "APP1", "EOI"])
        self.assertTrue(result.root.children[1].extra["tree_truncated"])

    def test_non_jpeg_content_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(PNG_1PX)

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"")

    def test_path_into_leaf_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_jpeg(), pointer="/0/0")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_jpeg(), pointer="/1", want_value=True)


class JpegValueTest(_TempCase):
    """按需取值：注释文本与字节区间 hexdump。"""

    def test_comment_preview_and_value(self):
        comment = "注" * 300
        content = sample_jpeg(comment=comment)
        node = self.build(content, pointer="/5").root
        self.assertEqual(node.extra["tree_type"], "segment")
        self.assertTrue(node.extra["tree_truncated"])
        self.assertLess(len(node.description), len(comment))

        full = self.build(content, pointer="/5", want_value=True)
        self.assertEqual(full.value, comment)
        self.assertFalse(full.value_truncated)

    def test_data_node_hex_is_read_on_demand(self):
        content = sample_jpeg()
        path = self.write(content)
        node = jpeg.build_result(path, "/5/1", 0, 1, False).root
        self.assertEqual(node.label, "Data")
        self.assertIsInstance(node.extra["tree_data"], dict)
        hexed = node_view.node_hex(jpeg.build_result, path, "/5/1", 0, 256)
        self.assertIn("11 22 33", hexed["dump"])
        # 数据节点不再提供结构树内联值，只能从节点视图按需读取
        with self.assertRaises(LazyStructureError):
            jpeg.build_result(path, "/5/1", 0, 100, True)

    def test_large_data_node_has_no_inline_dump(self):
        for size in (1024, 4096):
            scan = b"\x11" * size
            content = b"\xff\xd8" + sos_segment(scan) + b"\xff\xd9"
            node = self.build(content, pointer="/1").root.children[1]
            self.assertEqual(node.label, "Data")
            self.assertEqual(node.length, size)
            self.assertEqual(node.description, f"压缩图像数据（{size} B）")
            self.assertIn("tree_data", node.extra)
            self.assertFalse(node.extra["tree_truncated"])


class JpegRegistryTest(_TempCase):
    """注册表与内容检测：错配不产出空结构。"""

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )

    def test_png_named_jpg_is_parsed_as_png(self):
        # 图片族内容检测优先：PNG 改名成 .jpg 后按 PNG 解析，不再走图片字节兜底
        result = self.analyze(PNG_1PX, "photo.jpg")
        self.assertEqual(result.format, "png")
        self.assertTrue(result.structure_available)

    def test_valid_jpeg_has_structure(self):
        result = self.analyze(sample_jpeg(), "photo.jpg")
        self.assertEqual(result.format, "jpeg")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.preview, "image")

    def test_garbage_named_jpg_has_no_structure(self):
        result = self.analyze(b"\x00\x01\x02\x03\x04\x05\x06\x07" * 8, "photo.jpg")
        self.assertEqual(result.format, "jpeg")
        self.assertFalse(result.structure_available)

    def test_extension_and_content_priority(self):
        for name in ("a.jpe", "a.jfif", "a.JPG"):
            self.assertEqual(
                registry.match(name, "image/jpeg", "image/jpeg").id, "jpeg"
            )
        for name in ("a.tif", "a.tiff"):
            self.assertEqual(
                registry.match(name, "image/tiff", "image/tiff").id, "tiff"
            )
        # TIFF 内容命名成 .jpg：内容检测优先，按 TIFF 解析
        self.assertEqual(registry.match("a.jpg", "image/jpeg", "image/tiff").id, "tiff")

    def test_tiff_file_has_structure(self):
        content = (
            b"II" + struct.pack("<H", 42) + struct.pack("<I", 8)
            + struct.pack("<H", 0) + struct.pack("<I", 0)
        )
        result = self.analyze(content, "sample.tif")
        self.assertEqual(result.format, "tiff")
        self.assertTrue(result.structure_available)


class TiffStructureTest(_TempCase):
    """TIFF 文件的结构解析（与 EXIF 共用同一套 IFD 适配器）。"""

    def build_tiff(self, content: bytes, **kwargs):
        return tiff.build_result(self.write(content, "sample.tif"), **kwargs)

    def test_tiff_children(self):
        result = self.build_tiff(exif_tiff())
        self.assertEqual(result.format, "tiff")
        self.assertEqual(
            self.labels(result.root.children), ["TIFF Header", "IFD0", "ExifIFD"]
        )

        ifd0 = self.build_tiff(exif_tiff(), pointer="/1")
        self.assertEqual(self.labels(ifd0.root.children), ["0x010F", "0x8769"])

    def test_entry_value_beyond_file_is_truncated(self):
        content = (
            b"II" + struct.pack("<H", 42) + struct.pack("<I", 8)
            + struct.pack("<H", 1)
            + struct.pack("<HHI", 0x010F, 2, 32) + struct.pack("<I", 0x1000)
            + struct.pack("<I", 0)
        )
        entry = self.build_tiff(content, pointer="/1").root.children[0]
        self.assertTrue(entry.extra["tree_truncated"])
        self.assertIn("越界", entry.description)

        children = self.build_tiff(content, pointer="/1/0").root.children
        self.assertEqual(self.labels(children), ["Tag"])

    def test_not_tiff_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_tiff(b"\x00" * 32)

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_tiff(exif_tiff(), pointer="/9")


class JpegLargeFileTest(_TempCase):
    """大文件首屏：只返回一层，扫描成本有界。"""

    def test_large_scan_first_screen(self):
        # 20MB 扫描数据只在 .tmp/fixtures 生成一次，避免每个用例现场造 20MB
        path = conftest.ensure_fixture("jpeg-scan-20mb.jpg", big_jpeg_bytes)

        started = time.perf_counter()
        result = jpeg.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(self.labels(result.root.children), ["SOI", "APP0", "SOS", "EOI"])

        scan_node = jpeg.build_result(path, "/2", 0, 100, False)
        self.assertEqual(self.labels(scan_node.root.children), ["Header", "Data"])
        self.assertEqual(scan_node.root.children[1].length, BIG_SCAN_BYTES)


if __name__ == "__main__":
    unittest.main()
