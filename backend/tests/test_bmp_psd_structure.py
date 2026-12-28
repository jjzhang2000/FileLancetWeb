"""BMP / PSD 惰性结构适配器测试：段区间、分页、嵌套、取值与容错。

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
from app.structure.adapters import bmp, psd  # noqa: E402


# ---------------------------------------------------------------------------
# BMP 构造
# ---------------------------------------------------------------------------


def build_bmp(
    width: int = 2,
    height: int = 2,
    bit_count: int = 24,
    compression: int = 0,
    dib_size: int = 40,
    palette: bytes = b"",
    pixel: bytes = b"\x00" * 16,
    masks: bytes = b"",
    offset_bits: int | None = None,
    declared_size: int | None = None,
) -> bytes:
    """拼一个 BMP：文件头 + DIB 头 + 掩码/调色板 + 像素数据。"""
    if dib_size == 12:
        dib = struct.pack("<IHHHH", 12, width, height, 1, bit_count)
    else:
        dib = struct.pack(
            "<IiiHHIIiiII",
            dib_size, width, height, 1, bit_count, compression,
            len(pixel), 2835, 2835, 0, 0,
        )
        dib = dib.ljust(dib_size, b"\x00")
    body = masks + palette
    offset = 14 + dib_size + len(body)
    total = offset + len(pixel)
    header = b"BM" + struct.pack(
        "<IHHI",
        total if declared_size is None else declared_size,
        0,
        0,
        offset if offset_bits is None else offset_bits,
    )
    return header + dib + body + pixel


def palette_bytes(entries: int, unit: int = 4) -> bytes:
    out = bytearray()
    for index in range(entries):
        out += bytes([index, 0x40, 0x80])[:unit].ljust(unit, b"\x00")
    return bytes(out)


def tiny_jpeg() -> bytes:
    """最小可解码 JPEG：SOI + SOF0 + SOS + EOI（1 × 1）。"""
    sof = b"\xff\xc0" + struct.pack(">H", 11) + b"\x08\x00\x01\x00\x01\x01\x01\x11\x00"
    sos = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00" + b"\x00"
    return b"\xff\xd8" + sof + sos + b"\xff\xd9"


def build_v4_bmp() -> bytes:
    """BITMAPV4HEADER：写入 CIEXYZ 端点与 Gamma，用于字段校验。"""
    pixel = bytes(16)
    dib = bytearray(
        struct.pack(
            "<IiiHHIIiiII",
            108, 2, 2, 1, 24, 0, len(pixel), 2835, 2835, 0, 0,
        )
    )
    dib += b"\x00" * (60 - len(dib))
    for value in (0.64, 0.33, 0.03, 0.30, 0.60, 0.10, 0.15, 0.06, 0.79):
        dib += struct.pack("<i", int(round(value * 65536)))
    dib += struct.pack("<III", 0, 0, 0)
    offset = 14 + len(dib)
    header = b"BM" + struct.pack(
        "<IHHI", offset + len(pixel), 0, 0, offset
    )
    return bytes(header + dib + pixel)


def big_bmp_bytes() -> bytes:
    """约 12MB 的 24 位 BMP（2048 × 2048），用于大文件首屏测试。"""
    return build_bmp(
        width=2048, height=2048, bit_count=24, pixel=bytes(2048 * 2048 * 3)
    )


# ---------------------------------------------------------------------------
# PSD 构造
# ---------------------------------------------------------------------------


def pascal(value: bytes, pad: int) -> bytes:
    raw = bytes([len(value)]) + value
    if pad > 1:
        raw = raw.ljust(((len(raw) + pad - 1) // pad) * pad, b"\x00")
    return raw


def _length(value: int, width: int) -> bytes:
    """PSD 4 字节 / PSB 8 字节的大端长度字段。"""
    return struct.pack(">Q", value) if width == 8 else struct.pack(">I", value)


def extra_block(key: bytes, data: bytes, version: int = 1) -> bytes:
    width = 8 if version == 2 else 4
    return b"8BIM" + key + _length(len(data), width) + data


def layer_record(
    name: bytes = b"Bg",
    channels: tuple[int, ...] = (0, 1, 2),
    bounds: tuple[int, int, int, int] = (0, 0, 2, 2),
    blend: bytes = b"norm",
    opacity: int = 255,
    clipping: int = 0,
    extra: bytes = b"",
    channel_payload: bytes = b"\x00\x00\xaa",
    version: int = 1,
) -> tuple[bytes, list[bytes]]:
    """构造一条图层记录与它对应的通道数据，返回 (记录, 通道数据列表)。

    ``version=2`` 时通道数据长度、蒙版/混合范围长度、extra data 长度都按 8 字节写，
    与 PSB 的布局一致。
    """
    width = 8 if version == 2 else 4
    top, left, bottom, right = bounds
    record = bytearray()
    record += struct.pack(">iiii", top, left, bottom, right)
    record += struct.pack(">H", len(channels))
    for cid in channels:
        record += struct.pack(">h", cid) + _length(len(channel_payload), width)
    record += b"8BIM" + blend
    record += bytes([opacity, clipping, 0, 0])
    extra_data = (
        _length(0, width)  # 图层蒙版数据长度
        + _length(0, width)  # 混合范围长度
        + pascal(name, 4)
        + extra
    )
    record += _length(len(extra_data), width) + extra_data
    return bytes(record), [channel_payload] * len(channels)


def resource_block(res_id: int, data: bytes, name: bytes = b"") -> bytes:
    raw = b"8BIM" + struct.pack(">H", res_id) + pascal(name, 2)
    raw += struct.pack(">I", len(data)) + data
    if len(data) & 1:
        raw += b"\x00"
    return raw


def utf16_string(text: str) -> bytes:
    """PSD 的 Unicode 字符串：4 字节字符数 + UTF-16BE。"""
    raw = text.encode("utf-16-be")
    return struct.pack(">I", len(raw) // 2) + raw


def resolution_info(h_res: float = 72, v_res: float = 300, unit: int = 1) -> bytes:
    return (
        struct.pack(">iHH", int(round(h_res * 65536)), unit, 1)
        + struct.pack(">iHH", int(round(v_res * 65536)), unit, 1)
    )


def version_info(version: int = 1, writer: str = "Writer 25.0",
                 reader: str = "Reader 25.0") -> bytes:
    return (
        struct.pack(">I", version)
        + b"\x01"
        + utf16_string(writer)
        + utf16_string(reader)
    )


def thumbnail_resource(jpeg: bytes, width: int = 16, height: int = 16) -> bytes:
    return (
        struct.pack(">IIIIIIHH", 1, width, height, width * 3, len(jpeg), len(jpeg), 24, 1)
        + jpeg
    )


def build_psd(
    width: int = 2,
    height: int = 2,
    depth: int = 8,
    mode: int = 3,
    channels: int = 3,
    color_mode_data: bytes = b"",
    resources: list[tuple[int, bytes]] | None = None,
    layers: list[tuple[bytes, list[bytes]]] | None = None,
    global_mask: bytes = b"",
    extra: bytes = b"",
    image_data: bytes = b"",
    compression: int = 0,
    version: int = 1,
) -> bytes:
    """拼一个 PSD / PSB：26 字节头 + 颜色模式 + 图像资源 + 图层蒙版 + 图像数据。

    ``version=2`` 时图层与蒙版段长度、图层信息长度按 8 字节写；颜色模式段、图像资源
    段与全局蒙版段长度两种版本都是 4 字节。
    """
    is_psb = version == 2
    width_bytes = 8 if is_psb else 4
    header = (
        b"8BPS"
        + struct.pack(">H", version)
        + b"\x00" * 6
        + struct.pack(">HIIHH", channels, height, width, depth, mode)
    )
    out = bytearray(header)
    out += struct.pack(">I", len(color_mode_data)) + color_mode_data

    res_body = b"".join(resource_block(rid, data) for rid, data in (resources or []))
    out += struct.pack(">I", len(res_body)) + res_body

    if layers is None:
        layer_mask = b""
    else:
        records = b"".join(record for record, _payload in layers)
        payloads = b"".join(
            b"".join(payload) for _record, payload in layers
        )
        li_content = struct.pack(">h", len(layers)) + records + payloads
        layer_mask = (
            _length(len(li_content), width_bytes)
            + li_content
            + struct.pack(">I", len(global_mask))
            + global_mask
            + extra
        )
    out += _length(len(layer_mask), width_bytes) + layer_mask
    out += struct.pack(">H", compression) + image_data
    return bytes(out)


def big_psd_bytes() -> bytes:
    """约 16MB 图像数据 + 600 个资源的 PSD，用于大文件首屏测试。"""
    resources = [(1005 + index % 60, bytes(32)) for index in range(600)]
    layer = layer_record()
    return build_psd(
        width=4096,
        height=1024,
        resources=resources,
        layers=[layer, layer],
        image_data=bytes(16 * 1024 * 1024),
    )


# ---------------------------------------------------------------------------
# 公共用例基类
# ---------------------------------------------------------------------------


class _TempCase(unittest.TestCase):
    """每个用例一个临时目录（.tmp/tmp 下，由 conftest 统一指定）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str) -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def build(self, content: bytes, name: str, **kwargs):
        builder = bmp.build_result if name.endswith(".bmp") else psd.build_result
        return builder(self.write(content, name), **kwargs)

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]


# ---------------------------------------------------------------------------
# BMP 良构
# ---------------------------------------------------------------------------


class BmpStructureTest(_TempCase):
    """BMP：文件头 / DIB 头 / 调色板 / 像素数据的区间与字段。"""

    def test_top_level_sections_cover_file(self):
        content = build_bmp()
        result = self.build(content, "sample.bmp")

        self.assertEqual(result.format, "bmp")
        self.assertEqual(
            self.labels(result.root.children),
            ["File Header", "DIB Header", "Pixel Data"],
        )
        cursor = 0
        for child in result.root.children:
            self.assertEqual(child.offset, cursor)
            cursor += child.length
        self.assertEqual(cursor, len(content))
        self.assertIn("2 × 2 px", result.root.description)
        self.assertIn("24 位", result.root.description)

    def test_file_header_fields(self):
        content = build_bmp()
        header = self.build(content, "sample.bmp", pointer="/0").root
        self.assertEqual(
            self.labels(header.children),
            ["Type", "File Size", "Reserved 1", "Reserved 2", "Data Offset"],
        )
        self.assertEqual(header.children[0].description, "BM · Windows 位图")
        self.assertEqual(header.children[0].extra["tree_type"], "field")
        offset = header.children[-1]
        self.assertIn("0x36", offset.description)

        value = self.build(content, "sample.bmp", pointer="/0/0", want_value=True)
        self.assertIn("42 4D", value.value)

    def test_dib_header_fields(self):
        content = build_bmp(width=3, height=5, bit_count=8,
                            palette=palette_bytes(256), pixel=bytes(16))
        dib = self.build(content, "sample.bmp", pointer="/1").root
        labels = self.labels(dib.children)
        self.assertEqual(labels[0], "Header Size")
        self.assertIn("BITMAPINFOHEADER", dib.children[0].description)
        self.assertEqual(dib.children[1].description, "3 px")
        self.assertEqual(dib.children[2].description, "5 px")
        self.assertEqual(dib.children[3].description, "1")
        self.assertIn("8 位", dib.children[4].description)
        self.assertIn("BI_RGB", dib.children[5].description)

    def test_top_down_height(self):
        content = build_bmp(height=-4)
        dib = self.build(content, "sample.bmp", pointer="/1").root
        self.assertIn("自上而下", dib.children[2].description)

    def test_palette_entries(self):
        content = build_bmp(
            bit_count=8, palette=palette_bytes(256), pixel=bytes(16)
        )
        result = self.build(content, "sample.bmp")
        palette = result.root.children[2]
        self.assertEqual(palette.label, "Color Table")
        self.assertIn("256 种颜色", palette.description)
        self.assertEqual(palette.extra["tree_type"], "palette")

        entries = self.build(content, "sample.bmp", pointer="/2").root.children
        self.assertEqual(len(entries), 100)
        self.assertEqual(entries[0].label, "颜色 0")
        # 调色板按 B、G、R 存放，显示时还原成 #RRGGBB
        self.assertEqual(entries[0].description, "#804000")
        self.assertEqual(entries[0].offset, palette.offset)

    def test_core_header_palette_unit(self):
        content = build_bmp(
            bit_count=8, dib_size=12, palette=palette_bytes(256, 3), pixel=bytes(16)
        )
        result = self.build(content, "core.bmp")
        dib = result.root.children[1]
        self.assertIn("BITMAPCOREHEADER", dib.description)
        palette = result.root.children[2]
        self.assertIn("每项 3 B", palette.description)

    def test_bitfields_masks(self):
        content = build_bmp(
            bit_count=16,
            compression=3,
            masks=struct.pack("<III", 0xF800, 0x07E0, 0x001F),
            pixel=bytes(16),
        )
        result = self.build(content, "bits.bmp")
        self.assertEqual(
            self.labels(result.root.children),
            ["File Header", "DIB Header", "Bit Masks", "Pixel Data"],
        )
        masks = result.root.children[2]
        self.assertIn("R 0x0000F800", masks.description)
        fields = self.build(content, "bits.bmp", pointer="/2").root.children
        self.assertEqual(self.labels(fields), ["Red Mask", "Green Mask", "Blue Mask"])
        self.assertIn("位移 11", fields[0].description)

    def test_rle_pixel_description(self):
        content = build_bmp(
            width=4, height=4, bit_count=8, compression=1,
            palette=palette_bytes(256), pixel=b"\x03\x00\x00\x00\x00\x01",
        )
        result = self.build(content, "rle.bmp")
        pixel = result.root.children[-1]
        self.assertEqual(pixel.label, "Pixel Data")
        self.assertIn("BI_RLE8", pixel.description)
        self.assertIsInstance(pixel.extra["tree_data"], dict)

        hexed = node_view.node_hex(
            bmp.build_result, self.write(content, "rle.bmp"), "/3", 0, 64
        )
        # 像素偏移不在 16 字节边界上，首行会按地址对齐留白，这里只校验前几个字节
        self.assertIn("03 00", hexed["dump"])
        self.assertIn("00 01", hexed["dump"])

    def test_pixel_stride_note(self):
        content = build_bmp(width=3, height=2, bit_count=24, pixel=bytes(16))
        pixel = self.build(content, "sample.bmp").root.children[-1]
        self.assertIn("行 12 B 对齐", pixel.description)
        self.assertIn("按 3 × 2 应为 24 B", pixel.description)

    def test_embedded_jpeg_pixel_preview(self):
        content = build_bmp(
            width=1, height=1, bit_count=24, compression=4, pixel=tiny_jpeg()
        )
        path = self.write(content, "embed.bmp")
        pixel = bmp.build_result(path).root.children[-1]
        self.assertEqual(pixel.label, "Pixel Data")
        self.assertIn("内嵌 JPEG", pixel.description)
        info = node_view.node_info(bmp.build_result, path, "/2")
        self.assertEqual(info["preview"], {"kind": "image", "mime": "image/jpeg", "note": ""})

    def test_embedded_png_pixel_preview(self):
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        content = build_bmp(
            width=1, height=1, bit_count=24, compression=5, pixel=png_bytes
        )
        path = self.write(content, "embed-png.bmp")
        pixel = bmp.build_result(path).root.children[-1]
        self.assertIn("内嵌 PNG", pixel.description)
        info = node_view.node_info(bmp.build_result, path, "/2")
        self.assertEqual(info["preview"]["mime"], "image/png")

    def test_broken_embedded_image_has_no_preview(self):
        content = build_bmp(
            width=1, height=1, bit_count=24, compression=5, pixel=b"not a png"
        )
        path = self.write(content, "bad.bmp")
        pixel = bmp.build_result(path).root.children[-1]
        self.assertNotIn("可在节点框预览", pixel.description)
        info = node_view.node_info(bmp.build_result, path, "/2")
        self.assertIsNone(info["preview"])

    def test_v4_ciexyz_endpoints(self):
        path = self.write(build_v4_bmp(), "v4.bmp")
        fields = bmp.build_result(path, "/1").root.children
        labels = self.labels(fields)
        self.assertIn("红端点 X", labels)
        self.assertIn("色彩空间", labels)
        endpoint = fields[labels.index("红端点 X")]
        self.assertEqual(endpoint.description, "0.64000")
        self.assertEqual(fields[labels.index("绿端点 Y")].description, "0.60001")

    def test_paging_palette(self):
        content = build_bmp(
            bit_count=8, palette=palette_bytes(256), pixel=bytes(16)
        )
        first = self.build(content, "page.bmp", pointer="/2", limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)

        second = self.build(
            content, "page.bmp", pointer="/2", offset=first.next_offset, limit=100
        )
        self.assertEqual(len(second.root.children), 100)
        self.assertTrue(second.has_more)

        third = self.build(
            content, "page.bmp", pointer="/2", offset=second.next_offset, limit=100
        )
        self.assertEqual(len(third.root.children), 56)
        self.assertFalse(third.has_more)

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(build_bmp(), "sample.bmp", pointer="/9")


# ---------------------------------------------------------------------------
# BMP 容错
# ---------------------------------------------------------------------------


class BmpErrorTest(_TempCase):
    """BMP 截断、越界与非 BMP 输入。"""

    def test_truncated_file_header(self):
        result = self.build(b"BM\x00\x01", "short.bmp")
        self.assertEqual(self.labels(result.root.children), ["File Header"])
        header = result.root.children[0]
        self.assertTrue(header.extra["tree_truncated"])
        self.assertIn("截断", header.description)

    def test_truncated_dib_header(self):
        content = b"BM" + struct.pack("<IHHI", 54, 0, 0, 54) + b"\x28\x00"
        result = self.build(content, "short.bmp")
        self.assertEqual(self.labels(result.root.children), ["File Header", "DIB Header"])
        self.assertTrue(result.root.children[1].extra["tree_truncated"])

    def test_invalid_dib_size_degrades(self):
        content = b"BM" + struct.pack("<IHHI", 54, 0, 0, 54) + struct.pack("<I", 7)
        result = self.build(content, "bad.bmp")
        dib = result.root.children[1]
        self.assertIn("非法", dib.description)
        self.assertTrue(dib.extra["tree_truncated"])
        self.assertFalse(dib.extra["tree_has_children"])

    def test_offset_bits_beyond_end(self):
        content = build_bmp(offset_bits=0xFFFF, pixel=bytes(16))
        result = self.build(content, "far.bmp")
        pixel = result.root.children[-1]
        self.assertLessEqual(pixel.offset + pixel.length, len(content))
        self.assertTrue(pixel.extra["tree_truncated"])
        self.assertIn("数据偏移 0xFFFF 越界", pixel.description)

    def test_declared_size_smaller_than_file(self):
        content = build_bmp(pixel=bytes(16))
        content += b"\x00" * 8
        # 让文件头声明「不含尾部」的大小
        content = content[:2] + struct.pack("<I", len(content) - 8) + content[6:]
        result = self.build(content, "tail.bmp")
        self.assertEqual(
            self.labels(result.root.children),
            ["File Header", "DIB Header", "Pixel Data", "Trailing"],
        )
        trailing = result.root.children[-1]
        self.assertEqual(trailing.length, 8)
        self.assertEqual(trailing.extra["tree_type"], "trailing")

    def test_palette_truncated(self):
        content = build_bmp(
            bit_count=8, palette=palette_bytes(256)[:64], pixel=bytes(16)
        )
        result = self.build(content, "cut.bmp")
        palette = result.root.children[2]
        self.assertTrue(palette.extra["tree_truncated"])
        self.assertIn("文件内不足", palette.description)

    def test_not_bmp_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"\x89PNG\r\n\x1a\n" + bytes(32), "fake.bmp")

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"", "empty.bmp")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(build_bmp(), "sample.bmp", pointer="/0", want_value=True)


# ---------------------------------------------------------------------------
# PSD 良构
# ---------------------------------------------------------------------------


class PsdStructureTest(_TempCase):
    """PSD：文件头、颜色模式、资源、图层与图像数据的层级。"""

    def sample(self) -> bytes:
        layer = layer_record(name=b"Layer A")
        return build_psd(
            width=64,
            height=32,
            resources=[(1005, bytes(16)), (1036, b"\xff\xd8thumb")],
            layers=[layer],
            image_data=bytes(8),
        )

    def test_top_level_sections(self):
        content = self.sample()
        result = self.build(content, "sample.psd")

        self.assertEqual(result.format, "psd")
        self.assertEqual(
            self.labels(result.root.children),
            [
                "File Header",
                "Color Mode Data",
                "Image Resources",
                "Layer and Mask Information",
                "Image Data",
            ],
        )
        self.assertIn("64 × 32 px", result.root.description)
        self.assertIn("RGB", result.root.description)
        cursor = 0
        for child in result.root.children:
            self.assertGreaterEqual(child.offset, cursor)
            cursor = child.offset + child.length
        self.assertEqual(cursor, len(content))

    def test_file_header_fields(self):
        header = self.build(self.sample(), "sample.psd", pointer="/0").root
        self.assertEqual(
            self.labels(header.children)[:4],
            ["Signature", "Version", "Reserved", "通道数"],
        )
        self.assertEqual(header.children[1].description, "1（PSD）· 上限 30000 px / 8000 图层")
        self.assertIn("RGB", header.children[-1].description)

    def test_indexed_color_mode_palette(self):
        content = build_psd(mode=2, color_mode_data=bytes(range(12)))
        node = self.build(content, "idx.psd").root.children[1]
        self.assertIn("调色板", node.description)
        colors = self.build(content, "idx.psd", pointer="/1").root.children
        self.assertEqual(self.labels(colors), ["颜色 0", "颜色 1", "颜色 2", "颜色 3"])
        self.assertEqual(colors[1].description, "#030405")

    def test_image_resources_listed_with_meaning(self):
        content = self.sample()
        node = self.build(content, "sample.psd").root.children[2]
        self.assertIn("2 个资源", node.description)

        resources = self.build(content, "sample.psd", pointer="/2").root.children
        self.assertEqual(self.labels(resources), ["0x03ED", "0x040C"])
        self.assertIn("分辨率信息", resources[0].description)
        self.assertIn("缩略图", resources[1].description)
        self.assertIsInstance(resources[1].extra["tree_data"], dict)
        self.assertEqual(resources[1].extra["tree_type"], "resource")

    def test_layers_and_channels(self):
        content = self.sample()
        mask = self.build(content, "sample.psd", pointer="/3").root
        self.assertEqual(
            self.labels(mask.children), ["Layer Info", "Global Layer Mask"]
        )

        info = self.build(content, "sample.psd", pointer="/3/0").root
        self.assertIn("1 个图层", info.description)
        layers = info.children
        self.assertEqual(self.labels(layers), ["图层 0"])
        self.assertIn('"Layer A"', layers[0].description)
        self.assertIn("正常", layers[0].description)

        detail = self.build(content, "sample.psd", pointer="/3/0/0").root
        self.assertEqual(
            self.labels(detail.children),
            ["边界", "混合模式", "通道 0", "通道 1", "通道 2"],
        )
        self.assertEqual(detail.children[3].extra["tree_type"], "channel")
        self.assertIn("原始数据", detail.children[3].description)

    def test_layer_additional_info(self):
        layer = layer_record(
            name=b"Text",
            extra=extra_block(b"luni", b"\x00\x05H\x00i"),
        )
        content = build_psd(layers=[layer])
        detail = self.build(content, "extra.psd", pointer="/3/0/0").root
        extra = detail.children[-1]
        self.assertEqual(extra.label, "luni")
        self.assertIn("Unicode", extra.description)

    def test_image_data_children(self):
        content = self.sample()
        node = self.build(content, "sample.psd").root.children[4]
        self.assertIn("原始数据", node.description)
        children = self.build(content, "sample.psd", pointer="/4").root.children
        self.assertEqual(self.labels(children), ["压缩方式", "Data"])
        self.assertEqual(children[0].description, "原始数据")
        self.assertEqual(children[1].length, 8)

    def test_rle_image_data_rows(self):
        content = build_psd(
            width=4, height=2, channels=3, compression=1, image_data=bytes(40)
        )
        children = self.build(content, "rle.psd", pointer="/4").root.children
        self.assertEqual(self.labels(children), ["压缩方式", "行字节数表", "扫描行数据"])
        self.assertIn("3 通道 × 2 行 × 2 B", children[1].description)

    def test_paging_resources(self):
        resources = [(1005, bytes(8)) for _ in range(150)]
        content = build_psd(resources=resources)
        first = self.build(content, "page.psd", pointer="/2", limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)

        second = self.build(
            content, "page.psd", pointer="/2", offset=first.next_offset, limit=100
        )
        self.assertEqual(len(second.root.children), 50)
        self.assertFalse(second.has_more)

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(self.sample(), "sample.psd", pointer="/9")


# ---------------------------------------------------------------------------
# PSD 容错
# ---------------------------------------------------------------------------


class PsdErrorTest(_TempCase):
    """PSD 截断、越界、PSB 降级与非 PSD 输入。"""

    def test_truncated_header(self):
        result = self.build(b"8BPS\x00\x01\x00", "short.psd")
        self.assertEqual(self.labels(result.root.children), ["File Header"])
        self.assertTrue(result.root.children[0].extra["tree_truncated"])

    def test_section_length_overrun(self):
        content = build_psd(resources=[(1005, bytes(8))], image_data=bytes(4))
        # 把「图像资源」段长度改成超大值
        pos = 26 + 4 + int.from_bytes(content[26:30], "big")
        content = content[:pos] + struct.pack(">I", 0x7FFF_FFFF) + content[pos + 4:]
        result = self.build(content, "over.psd")
        labels = self.labels(result.root.children)
        self.assertEqual(labels[:4], ["File Header", "Color Mode Data", "Image Resources", "Layer and Mask Information"])
        self.assertTrue(result.root.children[2].extra["tree_truncated"])
        self.assertIn("超出文件末尾", result.root.children[2].description)

    def test_truncated_resource_data(self):
        content = build_psd(resources=[(1036, bytes(64))], image_data=bytes(4))
        # 从资源数据中间截断：声明长度超出文件末尾
        cut = content[: 26 + 4 + 4 + 12 + 10]
        result = self.build(cut, "cut.psd")
        resources = self.build(cut, "cut.psd", pointer="/2").root.children
        self.assertTrue(any(node.extra["tree_truncated"] for node in resources))
        self.assertLessEqual(
            max(node.offset + node.length for node in resources), len(cut)
        )
        self.assertTrue(result.root.extra["tree_has_children"])

    def test_truncated_layer_records(self):
        layer = layer_record()
        content = build_psd(layers=[layer, layer], image_data=bytes(4))
        cut = content[: 26 + 4 + 4 + 4 + 8]
        result = self.build(cut, "cut.psd")
        self.assertTrue(result.root.extra["tree_has_children"])
        mask = self.build(cut, "cut.psd", pointer="/3").root
        self.assertTrue(all(child.offset + child.length <= len(cut) for child in mask.children))

    def test_psb_truncated_layer_info_degrades(self):
        layer = layer_record(version=2)
        content = build_psd(version=2, layers=[layer], image_data=bytes(4))
        # 截在图层记录中间：图层与蒙版段被截断，但不抛异常、区间不越界
        cut = content[: 26 + 4 + 4 + 4 + 8 + 20]
        result = self.build(cut, "cut.psb")
        self.assertEqual(
            self.labels(result.root.children)[:4],
            [
                "File Header",
                "Color Mode Data",
                "Image Resources",
                "Layer and Mask Information",
            ],
        )
        self.assertTrue(result.root.children[3].extra["tree_truncated"])
        mask = self.build(cut, "cut.psb", pointer="/3").root
        self.assertTrue(all(child.offset + child.length <= len(cut) for child in mask.children))
        info = self.build(cut, "cut.psb", pointer="/3/0").root
        self.assertTrue(
            info.extra["tree_truncated"] or any(
                child.extra["tree_truncated"] for child in info.children
            )
        )

    def test_psb_section_overrun_degrades(self):
        content = build_psd(version=2, layers=[layer_record(version=2)], image_data=bytes(4))
        # 把图层与蒙版段的 8 字节长度改成超大值
        pos = 26 + 4 + 4 + 4
        content = content[:pos] + struct.pack(">Q", 0x7FFF_FFFF_FFFF) + content[pos + 8:]
        result = self.build(content, "over.psb")
        layer_mask = result.root.children[3]
        self.assertTrue(layer_mask.extra["tree_truncated"])
        self.assertIn("超出文件末尾", layer_mask.description)
        self.assertLessEqual(layer_mask.offset + layer_mask.length, len(content))

    def test_not_psd_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"\xff\xd8\xff\xe0" + bytes(32), "fake.psd")

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"", "empty.psd")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(build_psd(), "sample.psd", pointer="/0", want_value=True)


# ---------------------------------------------------------------------------
# PSB（Photoshop 大文件，版本 2）
# ---------------------------------------------------------------------------


class PsbStructureTest(_TempCase):
    """PSB：与 PSD 同一套层级，长度字段按 64 位读取。"""

    def psb(self, **kwargs) -> bytes:
        layer = layer_record(
            name=b"Big A",
            version=2,
            extra=extra_block(b"luni", b"\x00\x05H\x00i", version=2),
        )
        base = dict(
            width=64,
            height=32,
            version=2,
            resources=[(1005, bytes(16)), (1036, b"\xff\xd8thumb")],
            layers=[layer],
            image_data=bytes(8),
        )
        base.update(kwargs)
        return build_psd(**base)

    def test_top_level_sections(self):
        content = self.psb()
        result = self.build(content, "big.psb")

        self.assertEqual(result.format, "psd")
        self.assertEqual(result.root.extra["tree_type"], "psb")
        self.assertIn("PSB", result.root.description)
        self.assertEqual(
            self.labels(result.root.children),
            [
                "File Header",
                "Color Mode Data",
                "Image Resources",
                "Layer and Mask Information",
                "Image Data",
            ],
        )
        cursor = 0
        for child in result.root.children:
            self.assertGreaterEqual(child.offset, cursor)
            cursor = child.offset + child.length
        self.assertEqual(cursor, len(content))

    def test_header_version_limits(self):
        psb_header = self.build(self.psb(), "big.psb", pointer="/0").root
        self.assertIn("2（PSB 大文件）", psb_header.children[1].description)
        self.assertIn("30000", psb_header.children[1].description)

        psd_header = self.build(build_psd(), "sample.psd", pointer="/0").root
        self.assertIn("1（PSD）", psd_header.children[1].description)
        self.assertIn("8000", psd_header.children[1].description)

    def test_sections_and_resources(self):
        content = self.psb()
        resources = self.build(content, "big.psb", pointer="/2").root.children
        self.assertEqual(self.labels(resources), ["0x03ED", "0x040C"])
        self.assertIn("分辨率信息", resources[0].description)

    def test_layer_expansion_uses_64bit_lengths(self):
        content = self.psb()
        mask = self.build(content, "big.psb", pointer="/3").root
        self.assertEqual(self.labels(mask.children), ["Layer Info", "Global Layer Mask"])

        info = self.build(content, "big.psb", pointer="/3/0").root
        self.assertIn("1 个图层", info.description)
        self.assertEqual(self.labels(info.children), ["图层 0"])

        detail = self.build(content, "big.psb", pointer="/3/0/0").root
        self.assertEqual(
            self.labels(detail.children),
            ["边界", "混合模式", "通道 0", "通道 1", "通道 2", "luni"],
        )
        # 三个通道各 3 字节，区间应连续且都在文件内
        channels = detail.children[2:5]
        for index, node in enumerate(channels):
            self.assertEqual(node.length, 3)
            if index:
                self.assertEqual(node.offset, channels[index - 1].offset + 3)
            self.assertLessEqual(node.offset + node.length, len(content))
        # 通道数据紧跟在记录之后，最后一个通道应正好收在 Layer Info 内容末尾
        self.assertEqual(channels[-1].offset + 3, info.offset + info.length)
        # 8 字节长度被正确读取时，附加信息块才能落在名字之后
        self.assertIn("Unicode", detail.children[5].description)
        # 附加块节点覆盖 8BIM + 键 + 8 B 长度 + 5 B 数据
        self.assertEqual(detail.children[5].length, 21)

    def test_image_data_rle_row_table_is_64bit(self):
        content = self.psb(
            width=4, height=2, channels=3, compression=1, image_data=bytes(48)
        )
        children = self.build(content, "big.psb", pointer="/4").root.children
        self.assertEqual(self.labels(children), ["压缩方式", "行字节数表", "扫描行数据"])
        # PSB 的每行字节数是 4 字节：3 通道 × 2 行 × 4 B = 24 B
        self.assertIn("× 4 B", children[1].description)
        self.assertEqual(children[1].length, 24)

    def test_psb_matches_psd_structure(self):
        """同内容的 PSD 与 PSB 除长度字段宽度外结构一致。"""
        psd_layer = layer_record(name=b"Big A", extra=extra_block(b"luni", b"\x00\x05H\x00i"))
        psb_layer = layer_record(
            name=b"Big A",
            version=2,
            extra=extra_block(b"luni", b"\x00\x05H\x00i", version=2),
        )
        common = dict(
            width=64,
            height=32,
            resources=[(1005, bytes(16)), (1036, b"\xff\xd8thumb")],
            image_data=bytes(8),
        )
        psd_path = self.write(build_psd(layers=[psd_layer], **common), "same.psd")
        psb_path = self.write(build_psd(version=2, layers=[psb_layer], **common), "same.psb")

        psd_nodes = self.walk(psd_path)
        psb_nodes = self.walk(psb_path)
        self.assertEqual(
            [(depth, label, kind) for depth, label, kind, _node in psd_nodes],
            [(depth, label, kind) for depth, label, kind, _node in psb_nodes],
        )
        # 通道节点的数据长度与说明也应一致（内容相同）
        psd_channels = [node for depth, label, kind, node in psd_nodes if kind == "channel"]
        psb_channels = [node for depth, label, kind, node in psb_nodes if kind == "channel"]
        self.assertEqual(
            [(node.length, node.description) for node in psd_channels],
            [(node.length, node.description) for node in psb_channels],
        )

    def walk(self, path: Path, pointer: str = "", depth: int = 0) -> list:
        """递归收集整棵树：(深度, 标签, 类型, 节点)。"""
        result = psd.build_result(path, pointer, 0, 100, False)
        out = []
        for index, node in enumerate(result.root.children):
            out.append((depth, node.label, node.extra.get("tree_type"), node))
            if node.extra.get("tree_has_children"):
                out.extend(self.walk(path, f"{pointer}/{index}", depth + 1))
        return out


# ---------------------------------------------------------------------------
# 注册表与内容检测
# ---------------------------------------------------------------------------


class BmpPsdRegistryTest(_TempCase):
    """注册表：扩展名、内容检测签名与命名错配降级。"""

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )

    def test_valid_bmp_has_structure(self):
        result = self.analyze(build_bmp(), "sample.bmp")
        self.assertEqual(result.format, "bmp")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.preview, "image")

    def test_valid_psd_has_structure(self):
        result = self.analyze(build_psd(), "sample.psd")
        self.assertEqual(result.format, "psd")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.preview, "image")

    def test_garbage_named_bmp_has_no_structure(self):
        result = self.analyze(bytes(range(64)), "photo.bmp")
        self.assertEqual(result.format, "bmp")
        self.assertFalse(result.structure_available)

    def test_garbage_named_psd_has_no_structure(self):
        result = self.analyze(bytes(range(64)), "photo.psd")
        self.assertEqual(result.format, "psd")
        self.assertFalse(result.structure_available)

    def test_valid_psb_has_structure(self):
        result = self.analyze(build_psd(version=2), "sample.psb")
        self.assertEqual(result.format, "psd")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.preview, "image")
        # PSB 内容按 PSD 同一套适配器解析，根节点标 PSB
        tree = psd.build_result(self.write(build_psd(version=2), "sample.psb"))
        self.assertEqual(tree.root.extra["tree_type"], "psb")

    def test_garbage_named_psb_has_no_structure(self):
        result = self.analyze(bytes(range(64)), "photo.psb")
        self.assertEqual(result.format, "psd")
        self.assertFalse(result.structure_available)

    def test_content_detected_mime_priority(self):
        # 内容检测优先于扩展名：BMP / PSD 内容即使命名成 .png 也按各自格式解析
        self.assertEqual(
            registry.match("a.png", "image/png", "image/bmp").id, "bmp"
        )
        self.assertEqual(
            registry.match(
                "a.jpg", "image/jpeg", "image/vnd.adobe.photoshop"
            ).id,
            "psd",
        )
        self.assertEqual(registry.match("a.bmp", "image/bmp", None).id, "bmp")
        self.assertEqual(
            registry.match("a.psd", "application/octet-stream", None).id, "psd"
        )
        # PSB 与 PSD 同签名同格式：扩展名 .psb 与内容检测都落到 psd 适配器
        self.assertEqual(
            registry.match("a.psb", "application/octet-stream", None).id, "psd"
        )
        self.assertEqual(
            registry.match("a.png", "image/png", "image/vnd.adobe.photoshop").id,
            "psd",
        )

    def test_structure_builder_matches_signature(self):
        # 扩展名是 .psd 但内容是文本：签名校验关掉结构能力，不出现空结构占默认 Tab
        path = self.write("这不是 PSD\n".encode("utf-8"), "fake.psd")
        info = file_service._detect_type_info(path, "fake.psd")
        result = analysis_service.analyze(
            path, "fake.psd", info["mime_type"], info["mime_type_detected"]
        )
        self.assertEqual(result.format, "psd")
        self.assertFalse(result.structure_available)


# ---------------------------------------------------------------------------
# 大文件首屏
# ---------------------------------------------------------------------------


class BmpPsdLargeFileTest(_TempCase):
    """大文件首屏：只返回一层，扫描成本有界。"""

    def test_large_bmp_first_screen(self):
        path = conftest.ensure_fixture("bmp-24bit-12mb.bmp", big_bmp_bytes)

        started = time.perf_counter()
        result = bmp.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(
            self.labels(result.root.children),
            ["File Header", "DIB Header", "Pixel Data"],
        )
        self.assertIn("2048 × 2048 px", result.root.description)
        self.assertEqual(result.root.children[-1].length, 2048 * 2048 * 3)

    def test_large_psd_first_screen(self):
        path = conftest.ensure_fixture("psd-16mb-image.psd", big_psd_bytes)

        started = time.perf_counter()
        result = psd.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(
            self.labels(result.root.children)[0],
            "File Header",
        )
        resources = result.root.children[2]
        # 资源超过扫描上限时只统计前 500 个，首屏不被拖死
        self.assertIn("资源", resources.description)
        self.assertTrue(resources.extra["tree_has_children"])


class PsdResourceFieldTest(_TempCase):
    """PSD 图像资源字段、缩略图预览与图层附加块解析。"""

    def resources(self, items) -> bytes:
        return build_psd(
            width=64,
            height=32,
            resources=items,
            layers=[layer_record(name=b"Layer A")],
            image_data=bytes(8),
        )

    def test_resolution_info_fields(self):
        content = self.resources([(1005, resolution_info(72, 300))])
        resource = self.build(content, "res.psd", pointer="/2").root.children[0]
        self.assertIn("72.00 × 300.00 dpi", resource.description)
        fields = self.build(content, "res.psd", pointer="/2/0").root.children
        self.assertEqual(
            self.labels(fields),
            [
                "水平分辨率",
                "水平分辨率单位",
                "宽度单位",
                "垂直分辨率",
                "垂直分辨率单位",
                "高度单位",
            ],
        )
        self.assertEqual(fields[0].description, "72.00 dpi")
        self.assertEqual(fields[3].description, "300.00 dpi")
        self.assertEqual(fields[1].description, "像素/英寸")

    def test_background_color_fields(self):
        content = self.resources([
            (1009, struct.pack(">HHHH", 1000, 2000, 3000, 4000))
        ])
        resource = self.build(content, "res.psd", pointer="/2").root.children[0]
        self.assertIn("CMYK (1000, 2000, 3000, 4000)", resource.description)
        fields = self.build(content, "res.psd", pointer="/2/0").root.children
        self.assertEqual(self.labels(fields), ["青", "洋红", "黄", "黑"])
        self.assertEqual(fields[3].description, "4000")

    def test_copyright_and_global_angle(self):
        content = self.resources([
            (1016, b"\x01"),
            (1019, struct.pack(">i", 120)),
        ])
        resources = self.build(content, "res.psd", pointer="/2").root.children
        copyright_fields = self.build(
            content, "res.psd", pointer="/2/0"
        ).root.children
        self.assertEqual(self.labels(copyright_fields), ["版权标志"])
        self.assertEqual(copyright_fields[0].description, "已声明版权")
        angle_fields = self.build(content, "res.psd", pointer="/2/1").root.children
        self.assertEqual(self.labels(angle_fields), ["全局光源角度"])
        self.assertIn("120°", angle_fields[0].description)
        self.assertIn("全局光源角度", resources[1].description)

    def test_version_info_fields(self):
        content = self.resources([(1057, version_info())])
        fields = self.build(content, "res.psd", pointer="/2/0").root.children
        self.assertEqual(
            self.labels(fields), ["版本号", "合并数据", "写入器", "读取器"]
        )
        self.assertEqual(fields[0].description, "1")
        self.assertEqual(fields[1].description, "有")
        self.assertEqual(fields[2].description, '"Writer 25.0"')
        self.assertEqual(fields[3].description, '"Reader 25.0"')

    def test_thumbnail_preview(self):
        jpeg = tiny_jpeg()
        content = self.resources([(1036, thumbnail_resource(jpeg))])
        path = self.write(content, "thumb.psd")
        items = psd.build_result(path, "/2/0").root.children
        labels = [item.label for item in items]
        self.assertIn("缩略图宽度", labels)
        self.assertEqual(items[labels.index("缩略图宽度")].description, "16 px")
        self.assertEqual(items[-1].label, "缩略图数据")
        info = node_view.node_info(psd.build_result, path, "/2/0/8")
        self.assertEqual(info["preview"]["mime"], "image/jpeg")
        self.assertEqual(info["preview"]["kind"], "image")

    def test_thumbnail_without_jpeg_has_no_preview(self):
        content = self.resources([(1036, thumbnail_resource(b"not a jpeg"))])
        path = self.write(content, "bad-thumb.psd")
        items = psd.build_result(path, "/2/0").root.children
        self.assertEqual(items[-1].description, "缩略图无法解码")
        info = node_view.node_info(psd.build_result, path, "/2/0/8")
        self.assertIsNone(info["preview"])

    def test_layer_extra_blocks(self):
        layer = layer_record(
            name=b"Group",
            extra=(
                extra_block(b"luni", utf16_string("标题图层"))
                + extra_block(b"lyid", struct.pack(">I", 42))
                + extra_block(b"lsct", struct.pack(">I", 2))
            ),
        )
        content = build_psd(
            width=64, height=32, resources=[], layers=[layer], image_data=bytes(8)
        )
        detail = self.build(content, "layer.psd", pointer="/3/0/0").root
        self.assertEqual(
            self.labels(detail.children)[-3:], ["luni", "lyid", "lsct"]
        )
        self.assertIn("标题图层", detail.children[-3].description)

        luni = self.build(content, "layer.psd", pointer="/3/0/0/5").root.children
        self.assertEqual(self.labels(luni), ["图层名称"])
        self.assertEqual(luni[0].description, '"标题图层"')

        lyid = self.build(content, "layer.psd", pointer="/3/0/0/6").root.children
        self.assertEqual(self.labels(lyid), ["图层 ID 值"])
        self.assertEqual(lyid[0].description, "42")

        lsct = self.build(content, "layer.psd", pointer="/3/0/0/7").root.children
        self.assertEqual(self.labels(lsct), ["分节类型"])
        self.assertEqual(lsct[0].description, "闭合文件夹")


if __name__ == "__main__":
    unittest.main()
