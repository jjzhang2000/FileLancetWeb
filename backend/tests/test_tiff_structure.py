"""TIFF 独立结构解析测试：多页 IFD、字节序、子 IFD、条带/瓦片与容错。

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
from app.structure.adapters import tiff  # noqa: E402


# ---------------------------------------------------------------------------
# TIFF 构造
# ---------------------------------------------------------------------------


def _fmt(little: bool) -> str:
    return "<" if little else ">"


def header(little: bool = True) -> bytes:
    """8 字节 TIFF 头：字节序 + 魔数 42 + IFD0 偏移 8。"""
    fmt = _fmt(little)
    return (
        (b"II" if little else b"MM")
        + struct.pack(fmt + "H", 42)
        + struct.pack(fmt + "I", 8)
    )


def ascii_value(text: str) -> bytes:
    return text.encode("ascii") + b"\x00"


def tiff_ifd(
    entries: list[tuple[int, int, int, bytes]],
    little: bool = True,
    start: int = 8,
    next_offset: int = 0,
) -> bytes:
    """构造一个 IFD：条目列表为 (tag, type, count, 完整值字节)。

    值不超过 4 字节时内联在条目里，否则写到 IFD 之后并把绝对偏移填回条目。
    ``start`` 是本 IFD 在文件中的起始偏移，``next_offset`` 是下一页 IFD 偏移。
    """
    fmt = _fmt(little)
    head_len = 2 + 12 * len(entries) + 4
    body = b""
    packed: list[bytes] = []
    for tag, tag_type, count, value in entries:
        if len(value) <= 4:
            packed.append(
                struct.pack(fmt + "HHI", tag, tag_type, count)
                + value.ljust(4, b"\x00")
            )
        else:
            offset = start + head_len + len(body)
            packed.append(
                struct.pack(fmt + "HHI", tag, tag_type, count)
                + struct.pack(fmt + "I", offset)
            )
            body += value
            if len(body) % 2:
                body += b"\x00"  # 值按字对齐，偏移才稳定
    return (
        struct.pack(fmt + "H", len(entries))
        + b"".join(packed)
        + struct.pack(fmt + "I", next_offset)
        + body
    )


def sized_page(width: int, height: int, little: bool = True) -> list:
    """带尺寸与压缩方式的一页 IFD 条目（全部内联，便于跨字节序复用）。"""
    fmt = _fmt(little)
    return [
        (0x0100, 4, 1, struct.pack(fmt + "I", width)),
        (0x0101, 4, 1, struct.pack(fmt + "I", height)),
        (0x0103, 3, 1, struct.pack(fmt + "H", 1)),
    ]


def multi_page_tiff(pages: list[list], little: bool = True) -> bytes:
    """按顺序串起多页 IFD（IFD0 → IFD1 → …），返回完整文件字节。"""
    fmt = _fmt(little)
    lengths = [len(tiff_ifd(page, little, 8, 0)) for page in pages]
    blocks: list[bytes] = []
    cursor = 8
    for index, page in enumerate(pages):
        next_offset = cursor + lengths[index] if index + 1 < len(pages) else 0
        block = tiff_ifd(page, little, cursor, next_offset)
        blocks.append(block)
        cursor += len(block)
    return (
        (b"II" if little else b"MM")
        + struct.pack(fmt + "H", 42)
        + struct.pack(fmt + "I", 8)
        + b"".join(blocks)
    )


def exif_sub_ifd_tiff(little: bool = True) -> bytes:
    """IFD0（Make + Exif 指针）→ ExifIFD（曝光时间 1/125）。"""
    fmt = _fmt(little)
    make = ascii_value("FileLancet")

    def build_ifd0(pointer: int) -> bytes:
        return tiff_ifd(
            [
                (0x010F, 2, len(make), make),
                (0x8769, 4, 1, struct.pack(fmt + "I", pointer)),
            ],
            little,
            8,
            0,
        )

    sub_at = 8 + len(build_ifd0(0))
    ifd0 = build_ifd0(sub_at)
    sub = tiff_ifd(
        [(0x829A, 5, 1, struct.pack(fmt + "II", 1, 125))],
        little,
        sub_at,
        0,
    )
    return header(little) + ifd0 + sub


def data_area_tiff(
    offsets_tag: int,
    counts_tag: int,
    count: int,
    chunk: int,
    little: bool = True,
) -> bytes:
    """条带/瓦片：偏移与字节数各成数组，数据区跟在 IFD 之后。"""
    fmt = _fmt(little)
    pads = [bytes([0xA0 + (i % 16)]) * chunk for i in range(count)]
    entries = [
        (0x0100, 4, 1, struct.pack(fmt + "I", 4)),
        (0x0101, 4, 1, struct.pack(fmt + "I", 4)),
        (offsets_tag, 4, count, struct.pack(fmt + "I" * count, *([0] * count))),
        (counts_tag, 4, count, struct.pack(fmt + "I" * count, *([chunk] * count))),
    ]
    probe = tiff_ifd(entries, little, 8, 0)
    data_at = 8 + len(probe)
    offsets = [data_at + i * chunk for i in range(count)]
    entries[2] = (
        offsets_tag,
        4,
        count,
        struct.pack(fmt + "I" * count, *offsets),
    )
    block = tiff_ifd(entries, little, 8, 0)
    assert len(block) == len(probe)
    return header(little) + block + b"".join(pads)


def big_tiff_bytes() -> bytes:
    """20MB 单条带的 TIFF，用于大文件首屏测试；只在 .tmp/fixtures 生成一次。"""
    fmt = "<"
    strip_len = 20 * 1024 * 1024
    entries = [
        (0x0100, 4, 1, struct.pack(fmt + "I", 4096)),
        (0x0101, 4, 1, struct.pack(fmt + "I", 4096)),
        (0x0111, 4, 1, struct.pack(fmt + "I", 0)),
        (0x0117, 4, 1, struct.pack(fmt + "I", strip_len)),
    ]
    probe = tiff_ifd(entries, True, 8, 0)
    data_at = 8 + len(probe)
    entries[2] = (0x0111, 4, 1, struct.pack(fmt + "I", data_at))
    block = tiff_ifd(entries, True, 8, 0)
    return header(True) + block + bytes(strip_len)


class _TempCase(unittest.TestCase):
    """每个用例一个临时目录（.tmp/tmp 下，由 conftest 统一指定）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str = "sample.tif") -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def build(self, content: bytes, name: str = "sample.tif", **kwargs):
        return tiff.build_result(self.write(content, name), **kwargs)

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )


class TiffLayoutTest(_TempCase):
    """良构 TIFF：单页、多页、字节序与子 IFD。"""

    def test_single_page_little_endian(self):
        content = multi_page_tiff([sized_page(640, 480, True)])
        result = self.build(content)

        self.assertEqual(result.format, "tiff")
        self.assertEqual(result.path, "")
        self.assertEqual(self.labels(result.root.children), ["TIFF Header", "IFD0"])
        header_node, ifd0 = result.root.children
        self.assertIn("小端", header_node.description)
        self.assertIn("640 × 480", ifd0.description)
        self.assertIn("未压缩", ifd0.description)
        self.assertEqual(ifd0.extra["tree_type"], "ifd")
        self.assertEqual(ifd0.extra["tree_path"], "/1")
        self.assertTrue(ifd0.extra["tree_has_children"])

        entries = self.build(content, pointer="/1").root.children
        self.assertEqual(
            self.labels(entries), ["0x0100", "0x0101", "0x0103"]
        )
        self.assertIn("ImageWidth", entries[0].description)
        self.assertIn("= 640", entries[0].description)
        self.assertIn("LONG ×1", entries[0].description)

    def test_big_endian(self):
        content = multi_page_tiff([sized_page(320, 240, False)], little=False)
        result = self.build(content)
        header_node, ifd0 = result.root.children
        self.assertIn("大端", header_node.description)
        self.assertIn("320 × 240", ifd0.description)

        entries = self.build(content, pointer="/1").root.children
        self.assertIn("= 320", entries[0].description)

    def test_multi_page_ifd_chain(self):
        content = multi_page_tiff([
            sized_page(640, 480),
            sized_page(320, 240),
            sized_page(160, 120),
        ])
        result = self.build(content)
        self.assertEqual(
            self.labels(result.root.children),
            ["TIFF Header", "IFD0", "IFD1", "IFD2"],
        )
        self.assertIn("320 × 240", result.root.children[2].description)
        self.assertIn("160 × 120", result.root.children[3].description)
        self.assertEqual(
            self.labels(self.build(content, pointer="/2").root.children),
            ["0x0100", "0x0101", "0x0103"],
        )

    def test_exif_sub_ifd(self):
        content = exif_sub_ifd_tiff()
        result = self.build(content)
        self.assertEqual(
            self.labels(result.root.children), ["TIFF Header", "IFD0", "ExifIFD"]
        )

        ifd0 = self.build(content, pointer="/1")
        self.assertEqual(self.labels(ifd0.root.children), ["0x010F", "0x8769"])
        self.assertIn("Make", ifd0.root.children[0].description)

        exif = self.build(content, pointer="/2")
        self.assertEqual(self.labels(exif.root.children), ["0x829A"])
        self.assertIn("ExposureTime", exif.root.children[0].description)

        entry = self.build(content, pointer="/2/0")
        self.assertEqual(self.labels(entry.root.children), ["Tag", "Value"])
        self.assertIn("ExposureTime", entry.root.children[0].description)
        self.assertEqual(entry.root.children[0].extra["tree_type"], "data")

        full = self.build(content, pointer="/2/0", want_value=True)
        self.assertEqual(full.value, "0.01")

    def test_long_value_is_previewed_and_fetchable(self):
        make = "F" * 300
        value = ascii_value(make)
        content = header() + tiff_ifd([(0x010F, 2, len(value), value)], True, 8, 0)
        entry = self.build(content, pointer="/1").root.children[0]
        self.assertTrue(entry.extra["tree_truncated"])
        self.assertLess(len(entry.description), len(value))

        full = self.build(content, pointer="/1/0", want_value=True)
        self.assertEqual(full.value, f'"{make}"')
        self.assertFalse(full.value_truncated)


class TiffDataAreaTest(_TempCase):
    """条带与瓦片：偏移数组指向的数据区作为字节节点展开。"""

    def test_strip_offsets(self):
        content = data_area_tiff(0x0111, 0x0117, 2, 16)
        result = self.build(content)
        self.assertIn("2 条带", result.root.children[1].description)

        entries = self.build(content, pointer="/1").root.children
        self.assertEqual(
            self.labels(entries),
            ["0x0100", "0x0101", "0x0111", "0x0117"],
        )
        strip = self.build(content, pointer="/1/2").root.children
        self.assertEqual(self.labels(strip), ["Tag", "Value", "Strip 0", "Strip 1"])
        self.assertEqual(strip[2].extra["tree_type"], "strip")
        self.assertEqual(strip[2].length, 16)
        self.assertEqual(strip[2].offset % 2, 0)
        self.assertIsInstance(strip[2].extra["tree_data"], dict)

        hexed = node_view.node_hex(
            tiff.build_result, self.write(content), "/1/2/2", 0, 256
        )
        self.assertIn("A0 A0", hexed["dump"])
        self.assertFalse(hexed["dump"].startswith("0000A0"))

    def test_tile_offsets(self):
        content = data_area_tiff(0x0144, 0x0145, 1, 8)
        result = self.build(content)
        self.assertIn("1 瓦片", result.root.children[1].description)

        entries = self.build(content, pointer="/1").root.children
        self.assertEqual(
            self.labels(entries), ["0x0100", "0x0101", "0x0144", "0x0145"]
        )
        tile = self.build(content, pointer="/1/2").root.children
        self.assertEqual(self.labels(tile), ["Tag", "Value", "Tile 0"])
        self.assertEqual(tile[2].extra["tree_type"], "tile")
        self.assertEqual(tile[2].length, 8)
        hexed = node_view.node_hex(
            tiff.build_result, self.write(content), "/1/2/2", 0, 256
        )
        self.assertIn("A0 A0", hexed["dump"])

    def test_long_offset_array_pages(self):
        content = data_area_tiff(0x0111, 0x0117, 120, 4)
        first = self.build(content, pointer="/1/2", limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)
        self.assertEqual(first.root.children[2].label, "Strip 0")
        self.assertEqual(first.root.children[-1].label, "Strip 97")

        second = self.build(
            content, pointer="/1/2", offset=first.next_offset, limit=100
        )
        self.assertEqual(
            self.labels(second.root.children), ["Strip 98", "Strip 99"]
            + [f"Strip {i}" for i in range(100, 120)]
        )
        self.assertFalse(second.has_more)

    def test_strip_without_byte_counts_is_unknown(self):
        content = header() + tiff_ifd(
            [
                (0x0100, 4, 1, struct.pack("<I", 4)),
                (0x0111, 4, 1, struct.pack("<I", 0x40)),
            ],
            True,
            8,
            0,
        )
        entry = self.build(content, pointer="/1").root.children
        self.assertEqual(len(entry), 2)
        strip = self.build(content, pointer="/1/1").root.children
        self.assertEqual(self.labels(strip), ["Tag", "Value", "Strip 0"])
        self.assertTrue(strip[2].extra["tree_truncated"])
        self.assertIn("长度未知", strip[2].description)


class TiffPagingTest(_TempCase):
    """条目分页、根分页与按路径取值。"""

    def test_entry_paging(self):
        entries = [
            (0xC000 + index, 4, 1, struct.pack("<I", index))
            for index in range(150)
        ]
        content = header() + tiff_ifd(entries, True, 8, 0)

        first = self.build(content, pointer="/1", limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)
        self.assertEqual(first.root.children[-1].label, "0xC063")

        second = self.build(content, pointer="/1", offset=first.next_offset, limit=100)
        self.assertEqual(len(second.root.children), 50)
        self.assertFalse(second.has_more)

    def test_root_paging_over_many_pages(self):
        content = multi_page_tiff([sized_page(10 + i, 10) for i in range(150)])
        first = self.build(content, limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.root.children[0].label, "TIFF Header")

        second = self.build(content, offset=first.next_offset, limit=100)
        self.assertEqual(len(second.root.children), 51)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[-1].label, "IFD149")

    def test_limit_clamped_to_max_page(self):
        content = multi_page_tiff([sized_page(10, 10) for _ in range(600)])
        result = self.build(content, limit=100_000)
        self.assertEqual(len(result.root.children), 500)
        self.assertTrue(result.has_more)

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(multi_page_tiff([sized_page(2, 2)]), pointer="/9")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(multi_page_tiff([sized_page(2, 2)]), pointer="/1", want_value=True)


class TiffErrorTest(_TempCase):
    """截断、越界、非法类型与循环指针：只抛 LazyStructureError 或截断节点。"""

    def test_truncated_ifd_header(self):
        content = header() + struct.pack("<H", 1)
        result = self.build(content)
        self.assertEqual(self.labels(result.root.children), ["TIFF Header", "IFD0"])
        node = result.root.children[1]
        self.assertTrue(node.extra["tree_truncated"])
        self.assertIn("截断", node.description)

    def test_ifd_offset_out_of_range(self):
        content = (
            b"II" + struct.pack("<H", 42) + struct.pack("<I", 0x100)
        )
        result = self.build(content)
        self.assertEqual(self.labels(result.root.children), ["TIFF Header", "IFD0"])
        node = result.root.children[1]
        self.assertTrue(node.extra["tree_truncated"])
        self.assertIn("越界", node.description)

    def test_entry_value_beyond_file(self):
        content = header() + tiff_ifd(
            [(0x010F, 2, 32, ascii_value("x" * 32))],
            True,
            8,
            0,
        )
        content = content[: len(content) - 20]  # 砍掉值所在区域
        entry = self.build(content, pointer="/1").root.children[0]
        self.assertTrue(entry.extra["tree_truncated"])
        self.assertIn("越界", entry.description)

        children = self.build(content, pointer="/1/0").root.children
        self.assertEqual(self.labels(children), ["Tag", "Value"])
        self.assertLess(children[1].length, 33)

    def test_unknown_tag_type(self):
        content = header() + tiff_ifd(
            [(0x010F, 99, 3, b"\x00\x00\x00\x00")], True, 8, 0
        )
        entry = self.build(content, pointer="/1").root.children[0]
        self.assertTrue(entry.extra["tree_truncated"])
        self.assertIn("未知类型", entry.description)

        children = self.build(content, pointer="/1/0").root.children
        self.assertEqual(self.labels(children), ["Tag", "Value"])
        self.assertFalse(children[1].extra["tree_has_children"])

    def test_circular_single_ifd(self):
        content = header() + tiff_ifd(sized_page(2, 2), True, 8, 8)
        result = self.build(content)
        self.assertEqual(
            self.labels(result.root.children), ["TIFF Header", "IFD0", "IFD1"]
        )
        self.assertTrue(result.root.children[2].extra["tree_truncated"])
        self.assertIn("循环", result.root.children[2].description)

    def test_circular_two_ifd(self):
        page0 = tiff_ifd(sized_page(2, 2), True, 8, 0)
        ifd1_at = 8 + len(page0)
        page0 = tiff_ifd(sized_page(2, 2), True, 8, ifd1_at)
        page1 = tiff_ifd(sized_page(4, 4), True, ifd1_at, 8)
        content = header() + page0 + page1

        result = self.build(content)
        self.assertEqual(
            self.labels(result.root.children),
            ["TIFF Header", "IFD0", "IFD1", "IFD2"],
        )
        self.assertTrue(result.root.children[-1].extra["tree_truncated"])

    def test_not_tiff_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"\x00" * 32)

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"")

    def test_bigtiff_is_reported_clearly(self):
        content = (
            b"II" + struct.pack("<H", 43) + struct.pack("<H", 8)
            + struct.pack("<H", 0) + struct.pack("<Q", 16) + b"\x00" * 8
        )
        with self.assertRaises(LazyStructureError) as raised:
            self.build(content)
        self.assertIn("BigTIFF", str(raised.exception))


class TiffRegistryTest(_TempCase):
    """注册表与内容检测：扩展名、MIME 与内容优先级。"""

    def test_tiff_extensions_and_mime(self):
        for name in ("a.tif", "a.tiff", "a.TIF", "a.TIFF"):
            self.assertEqual(
                registry.match(name, "image/tiff", "image/tiff").id, "tiff"
            )
        # MIME 命中同样可识别（扩展名未知）
        self.assertEqual(registry.match("a.bin", "image/tiff", None).id, "tiff")

    def test_content_detection_wins_in_image_family(self):
        # TIFF 内容命名成 .jpg：仍按 TIFF 解析，不被 JPEG 抢走
        self.assertEqual(
            registry.match("a.jpg", "image/jpeg", "image/tiff").id, "tiff"
        )
        # JPEG 内容命名成 .tif：按 JPEG 解析
        self.assertEqual(
            registry.match("a.tif", "image/tiff", "image/jpeg").id, "jpeg"
        )
        # PNG 内容命名成 .tif：按 PNG 解析
        self.assertEqual(
            registry.match("a.tif", "image/tiff", "image/png").id, "png"
        )

    def test_valid_tiff_has_structure(self):
        result = self.analyze(multi_page_tiff([sized_page(2, 2)]), "sample.tif")
        self.assertEqual(result.format, "tiff")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.preview, "image")

    def test_garbage_named_tif_has_no_structure(self):
        result = self.analyze(b"\x00\x01\x02\x03\x04\x05\x06\x07" * 8, "photo.tif")
        self.assertEqual(result.format, "tiff")
        self.assertFalse(result.structure_available)


class TiffLargeFileTest(_TempCase):
    """大文件首屏：只返回一层，条带数据区只预览 1K。"""

    def test_large_strip_first_screen(self):
        path = conftest.ensure_fixture("tiff-strip-20mb.tif", big_tiff_bytes)

        started = time.perf_counter()
        result = tiff.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(self.labels(result.root.children), ["TIFF Header", "IFD0"])
        self.assertIn("4096 × 4096", result.root.children[1].description)

        entries = tiff.build_result(path, "/1", 0, 100, False).root.children
        self.assertEqual(self.labels(entries)[2], "0x0111")
        self.assertIn("LONG ×1", entries[2].description)
        strip = tiff.build_result(path, "/1/2", 0, 100, False).root.children
        self.assertEqual(self.labels(strip), ["Tag", "Value", "Strip 0"])
        node = strip[2]
        self.assertEqual(node.length, 20 * 1024 * 1024)
        self.assertEqual(node.description, "20971520 B")
        self.assertNotIn("仅显示前 1K", node.description)
        self.assertIsInstance(node.extra["tree_data"], dict)
        self.assertFalse(node.extra["tree_truncated"])


def sampled_exif_tiff() -> bytes:
    """IFD0 带 Orientation / ResolutionUnit / DateTime / XPKeywords，并挂 GPS IFD。"""
    fmt = "<"
    xp = "风景".encode("utf-16-le") + b"\x00\x00"

    def ifd0(gps_pointer: int) -> bytes:
        return tiff_ifd(
            [
                (0x0112, 3, 1, struct.pack(fmt + "H", 6)),
                (0x0128, 3, 1, struct.pack(fmt + "H", 2)),
                (0x0132, 2, 20, ascii_value("2024:01:02 03:04:05")),
                (0x9C9E, 1, len(xp), xp),
                (0x8825, 4, 1, struct.pack(fmt + "I", gps_pointer)),
            ],
            True,
            8,
            0,
        )

    gps_at = 8 + len(ifd0(0))
    gps = tiff_ifd(
        [
            (1, 5, 3, struct.pack("<IIIIII", 31, 1, 14, 1, 1230, 100)),
            (2, 5, 3, struct.pack("<IIIIII", 121, 1, 28, 1, 0, 1)),
            (3, 2, 2, b"N\x00"),
            (4, 5, 1, struct.pack("<II", 14350, 100)),
            (5, 1, 1, b"\x00"),
            (6, 5, 3, struct.pack("<IIIIII", 12, 1, 34, 1, 5678, 100)),
        ],
        True,
        gps_at,
        0,
    )
    return header(True) + ifd0(gps_at) + gps


class TiffSemanticsTest(_TempCase):
    """枚举含义、GPS 度分秒、EXIF 日期与 XP* UTF-16 文本。"""

    def test_enum_meanings_applied(self):
        entries = self.build(sampled_exif_tiff(), pointer="/1").root.children
        by_label = {entry.label: entry for entry in entries}
        self.assertIn("顺时针90°", by_label["0x0112"].description)
        self.assertIn("英寸", by_label["0x0128"].description)
        # 英文侧同样带含义，不是空串
        self.assertIn("Rotate 90° CW", by_label["0x0112"].description_en)

    def test_exif_date_normalized(self):
        entries = self.build(sampled_exif_tiff(), pointer="/1").root.children
        date = next(entry for entry in entries if entry.label == "0x0132")
        self.assertIn("2024:01:02 03:04:05", date.description)
        self.assertIn("(2024-01-02 03:04:05)", date.description)

    def test_xp_keywords_utf16(self):
        entries = self.build(sampled_exif_tiff(), pointer="/1").root.children
        xp = next(entry for entry in entries if entry.label == "0x9C9E")
        self.assertIn('"风景"', xp.description)
        self.assertIn("Keywords", xp.description)
        self.assertIn("Keywords", xp.description_en)

    def test_gps_degree_minute_second(self):
        result = self.build(sampled_exif_tiff())
        self.assertEqual(
            self.labels(result.root.children), ["TIFF Header", "IFD0", "GPS IFD"]
        )
        entries = self.build(sampled_exif_tiff(), pointer="/2").root.children
        by_tag = {entry.label: entry for entry in entries}
        self.assertIn("31°14'12.30\" N", by_tag["0x0001"].description)
        self.assertIn("121°28'00.00\"", by_tag["0x0002"].description)
        self.assertIn("143.50 m", by_tag["0x0004"].description)
        self.assertIn("海平面以上", by_tag["0x0004"].description)
        self.assertIn("12:34:56.78", by_tag["0x0006"].description)

    def test_gps_ref_meaning_not_applied_outside_gps(self):
        # Image IFD 的 0x0005 不存在；GPS IFD 的 tag 5 才按 GPSAltitudeRef 解释
        entries = self.build(sampled_exif_tiff(), pointer="/1").root.children
        self.assertNotIn("海平面", " ".join(e.description for e in entries))


if __name__ == "__main__":
    unittest.main()
