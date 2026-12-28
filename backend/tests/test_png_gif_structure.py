"""PNG / GIF 惰性结构适配器测试：块区间、分页、取值与容错。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import struct
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.services import analysis_service, file_service  # noqa: E402
from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import gif, png  # noqa: E402


# ---------------------------------------------------------------------------
# PNG 构造
# ---------------------------------------------------------------------------


def chunk(name: bytes, payload: bytes, crc: int | None = None) -> bytes:
    """PNG 块：长度 + 类型 + 数据 + CRC（默认按规范算，可给错误值）。"""
    body = name + payload
    if crc is None:
        crc = zlib.crc32(body) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + body + struct.pack(">I", crc)


def ihdr(width: int = 2, height: int = 2, depth: int = 8, color: int = 2) -> bytes:
    return chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, 0)
    )


def idat(seed: int = 1) -> bytes:
    """2x2 真彩色图像数据：每行「滤波字节 + 6 字节像素」。"""
    raw = bytes([0]) + bytes([seed % 256]) * 6
    return chunk(b"IDAT", zlib.compress(raw * 2))


IEND = chunk(b"IEND", b"")


def sample_png(idats: int = 1) -> bytes:
    parts = [png.SIGNATURE, ihdr()]
    if idats == 1:
        parts.append(idat())
    else:
        for index in range(idats):
            parts.append(idat(index))
    parts.append(IEND)
    return b"".join(parts)


def text_png() -> bytes:
    """带 tEXt / zTXt / iTXt 文本块的 PNG。"""
    itxt = (
        b"Description\x00" + b"\x00\x00" + b"zh\x00" + b"\x00"
        + "国际化文本".encode("utf-8")
    )
    return b"".join([
        png.SIGNATURE,
        ihdr(),
        chunk(b"tEXt", b"Title\x00FileLancet"),
        chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(b"zlib comment")),
        chunk(b"iTXt", itxt),
        chunk(b"tIME", struct.pack(">HBBBBB", 2026, 12, 19, 10, 30, 0)),
        chunk(b"gAMA", struct.pack(">I", 45455)),
        idat(),
        IEND,
    ])


# ---------------------------------------------------------------------------
# GIF 构造
# ---------------------------------------------------------------------------


def gif_header(version: bytes = b"GIF89a") -> bytes:
    return version


def gif_lsd(width: int = 2, height: int = 2, gct: int = 0) -> bytes:
    packed = 0
    if gct:
        packed = 0x80 | (gct.bit_length() - 2)
    return struct.pack("<HHBBB", width, height, packed, 0, 0)


def gif_palette(entries: int) -> bytes:
    out = bytearray()
    for index in range(entries):
        out += bytes([index * 16, 0x40, 0x80])
    return bytes(out)


def gif_image(data: bytes = b"\x02\x02\x44\x01\x00", lct: int = 0) -> bytes:
    packed = 0
    if lct:
        packed = 0x80 | (lct.bit_length() - 2)
    out = b"\x2c" + struct.pack("<HHHHB", 0, 0, 2, 2, packed)
    if lct:
        out += gif_palette(lct)
    return out + data


def gif_gce(delay: int = 10, transparent: int | None = None) -> bytes:
    packed = (2 << 2) | (1 if transparent is not None else 0)
    return (
        b"\x21\xf9\x04" + bytes([packed]) + struct.pack("<H", delay)
        + bytes([transparent or 0]) + b"\x00"
    )


def gif_netscape(loops: int = 0) -> bytes:
    return (
        b"\x21\xff\x0bNETSCAPE2.0\x03\x01" + struct.pack("<H", loops) + b"\x00"
    )


def gif_comment(text: bytes) -> bytes:
    """注释扩展：按 255 字节拆成多个子块。"""
    out = b"\x21\xfe"
    for start in range(0, len(text), 255):
        piece = text[start:start + 255]
        out += bytes([len(piece)]) + piece
    return out + b"\x00"


def sample_gif(frames: int = 1) -> bytes:
    parts = [gif_header(), gif_lsd(), ]
    for _ in range(frames):
        parts.append(gif_image())
    parts.append(b"\x3b")
    return b"".join(parts)


def big_png_bytes() -> bytes:
    """20MB IDAT 的 PNG，用于大文件首屏测试；只在 .tmp/fixtures 生成一次。"""
    return png.SIGNATURE + ihdr(4096, 4096) + chunk(b"IDAT", bytes(20 * 1024 * 1024)) + IEND


def big_gif_bytes() -> bytes:
    """20000 个子块的 GIF，用于大文件首屏测试；只在 .tmp/fixtures 生成一次。"""
    blocks = b"\x02" + (b"\xff" + bytes(255)) * 20000 + b"\x00"
    return gif_header() + gif_lsd(4096, 4096) + gif_image(blocks) + b"\x3b"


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

    def build_png(self, content: bytes, **kwargs):
        return png.build_result(self.write(content, "sample.png"), **kwargs)

    def build_gif(self, content: bytes, **kwargs):
        return gif.build_result(self.write(content, "sample.gif"), **kwargs)

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]


class PngChunkTest(_TempCase):
    """块表：区间连续、IHDR 字段、调色板与 IDAT 聚合。"""

    def test_top_level_chunks_cover_file(self):
        content = sample_png()
        result = self.build_png(content)

        self.assertEqual(result.format, "png")
        self.assertEqual(result.path, "")
        self.assertEqual(
            self.labels(result.root.children), ["Signature", "IHDR", "IDAT", "IEND"]
        )
        cursor = 0
        for child in result.root.children:
            self.assertEqual(child.offset, cursor)
            cursor += child.length
        self.assertEqual(cursor, len(content))
        self.assertEqual(result.total_size, len(content))

    def test_nodes_carry_tree_extra(self):
        node = self.build_png(sample_png()).root.children[1]
        self.assertEqual(node.extra["tree_path"], "/1")
        self.assertEqual(node.extra["tree_type"], "chunk")
        self.assertTrue(node.extra["tree_has_children"])

    def test_ihdr_fields(self):
        result = self.build_png(sample_png(), pointer="/1")
        self.assertEqual(
            self.labels(result.root.children),
            ["宽度", "高度", "位深", "颜色类型", "压缩方式", "滤波方式", "隔行方式"],
        )
        self.assertEqual(result.root.children[0].description, "2 px")
        self.assertEqual(result.root.children[3].description, "真彩色")
        self.assertEqual(result.root.children[6].description, "无隔行")

    def test_plte_entries(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(color=3),
            chunk(b"PLTE", bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 9, 9, 9])),
            idat(),
            IEND,
        ])
        result = self.build_png(content)
        plte = result.root.children[2]
        self.assertEqual(plte.label, "PLTE")
        self.assertIn("4 种颜色", plte.description)

        entries = self.build_png(content, pointer="/2").root.children
        self.assertEqual(self.labels(entries), ["颜色 0", "颜色 1", "颜色 2", "颜色 3"])
        self.assertEqual(entries[0].description, "#FF0000")
        self.assertEqual(entries[0].offset, plte.offset + 8)

    def test_idat_aggregation(self):
        content = sample_png(idats=3)
        result = self.build_png(content)
        idat_node = result.root.children[2]
        self.assertEqual(idat_node.label, "IDAT")
        self.assertIn("3 个块聚合", idat_node.description)

        chunks = self.build_png(content, pointer="/2").root.children
        self.assertEqual(self.labels(chunks), ["IDAT", "IDAT", "IDAT"])
        first = self.build_png(content, pointer="/2/0").root.children
        self.assertEqual(self.labels(first), ["Data", "CRC"])
        self.assertEqual(first[0].length, len(idat(0)) - 12)

    def test_text_chunks(self):
        content = text_png()
        result = self.build_png(content)
        labels = self.labels(result.root.children)
        self.assertIn("tEXt", labels)
        self.assertIn("zTXt", labels)
        self.assertIn("iTXt", labels)

        text_node = result.root.children[labels.index("tEXt")]
        self.assertEqual(text_node.extra["tree_type"], "text")
        self.assertIn("FileLancet", text_node.description)

        base = labels.index("tEXt")
        full = self.build_png(content, pointer=f"/{base}", want_value=True)
        self.assertEqual(full.value, "FileLancet")
        self.assertFalse(full.value_truncated)

        ztxt = self.build_png(content, pointer="/" + str(base + 1), want_value=True)
        self.assertEqual(ztxt.value, "zlib comment")

        itxt = self.build_png(content, pointer="/" + str(base + 2), want_value=True)
        self.assertEqual(itxt.value, "国际化文本")

    def test_time_and_gamma_listed_by_length(self):
        content = text_png()
        labels = self.labels(self.build_png(content).root.children)
        result = self.build_png(content, pointer="/" + str(labels.index("tIME")))
        self.assertEqual(result.root.label, "tIME")
        self.assertIn("2026-12-19", result.root.description)
        self.assertEqual(result.root.length, 19)  # 4 长度 + 4 类型 + 7 数据 + 4 CRC

    def test_paging(self):
        parts = [png.SIGNATURE, ihdr()]
        parts.extend(chunk(b"tEXt", f"k{i}\x00v".encode("ascii")) for i in range(150))
        parts.append(IEND)
        content = b"".join(parts)

        first = self.build_png(content, limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)

        second = self.build_png(content, offset=first.next_offset, limit=100)
        self.assertEqual(len(second.root.children), 53)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[-1].label, "IEND")

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_png(sample_png(), pointer="/99")


class PngErrorTest(_TempCase):
    """截断与畸形输入：只抛 LazyStructureError，不出现原生异常。"""

    def test_truncated_chunk_data_is_marked(self):
        content = png.SIGNATURE + ihdr() + struct.pack(">I", 4096) + b"IDAT" + b"\x00" * 16
        result = self.build_png(content)
        node = result.root.children[-1]
        self.assertEqual(node.label, "IDAT")
        self.assertTrue(node.extra["tree_truncated"])
        self.assertEqual(node.offset + node.length, len(content))

    def test_chunk_header_truncated(self):
        content = png.SIGNATURE + ihdr() + b"\x00\x00\x00"
        result = self.build_png(content)
        node = result.root.children[-1]
        self.assertEqual(node.label, "Trailing")
        self.assertTrue(node.extra["tree_truncated"])
        self.assertEqual(node.offset + node.length, len(content))

    def test_crc_error_is_marked_not_rejected(self):
        bad = chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0), crc=0)
        content = png.SIGNATURE + bad + idat() + IEND
        result = self.build_png(content)
        self.assertEqual(self.labels(result.root.children)[0:2], ["Signature", "IHDR"])
        self.assertIn("CRC 错误", result.root.children[1].description)
        # CRC 只标记，块照常展开
        self.assertTrue(result.root.children[1].extra["tree_has_children"])

    def test_not_png_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_png(b"\xff\xd8\xff\xe0" + b"\x00" * 32)

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_png(b"")

    def test_path_into_leaf_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_png(sample_png(), pointer="/0/0")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_png(sample_png(), pointer="/1", want_value=True)


class PngFieldChunkTest(_TempCase):
    """辅助块的字段级解析：eXIf / tRNS / sBIT / bKGD / gAMA / cHRM / pHYs。"""

    def tiff_bytes(self) -> bytes:
        """最小 TIFF：II 头 + IFD0（Make=Canon）。"""
        return (
            b"II*\x00" + struct.pack("<I", 8)
            + struct.pack("<H", 1)
            + struct.pack("<HHI", 0x010F, 2, 6) + struct.pack("<I", 26)
            + struct.pack("<I", 0)
            + b"Canon\x00"
        )

    def test_exif_chunk_reuses_tiff(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(),
            chunk(b"eXIf", self.tiff_bytes()),
            idat(),
            IEND,
        ])
        result = self.build_png(content)
        exif = result.root.children[2]
        self.assertEqual(exif.label, "eXIf")
        self.assertIn("EXIF 元数据", exif.description)
        self.assertTrue(exif.extra["tree_has_children"])

        inner = self.build_png(content, pointer="/2").root
        self.assertEqual(self.labels(inner.children), ["TIFF Header", "IFD0"])
        entry = self.build_png(content, pointer="/2/1").root.children[0]
        self.assertIn("Make", entry.description)
        value = self.build_png(content, pointer="/2/1/0", want_value=True)
        self.assertEqual(value.value, '"Canon"')

    def test_exif_chunk_with_invalid_tiff(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(),
            chunk(b"eXIf", b"XX*\x00" + b"\x00" * 8),
            IEND,
        ])
        exif = self.build_png(content).root.children[2]
        self.assertIn("TIFF 头无效", exif.description)
        self.assertFalse(exif.extra["tree_has_children"])
        self.assertTrue(exif.extra["tree_truncated"])

    def test_trns_indexed_alpha(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(color=3),
            chunk(b"PLTE", bytes([255, 0, 0, 0, 255, 0])),
            chunk(b"tRNS", bytes([255, 128])),
            IEND,
        ])
        labels = self.labels(self.build_png(content).root.children)
        base = labels.index("tRNS")
        trns = self.build_png(content, pointer=f"/{base}").root
        self.assertIn("2 项调色板 Alpha", trns.description)
        self.assertEqual(self.labels(trns.children), ["Alpha 0", "Alpha 1"])
        self.assertEqual(trns.children[0].description, "255 / 255 · #FF0000")
        self.assertEqual(trns.children[1].description, "128 / 255 · #00FF00")

    def test_trns_truecolor_color_key(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(color=2),
            chunk(b"tRNS", struct.pack(">HHH", 0xFFFF, 0x8000, 0x0000)),
            IEND,
        ])
        labels = self.labels(self.build_png(content).root.children)
        trns = self.build_png(content, pointer=f"/{labels.index('tRNS')}").root
        self.assertIn("透明色 #FFFF80000000", trns.description)
        self.assertEqual(
            self.labels(trns.children), ["透明 红", "透明 绿", "透明 蓝"]
        )
        self.assertEqual(trns.children[1].description, "32768")

    def test_sbit_fields(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(color=2),
            chunk(b"sBIT", bytes([5, 6, 5])),
            IEND,
        ])
        labels = self.labels(self.build_png(content).root.children)
        sbit = self.build_png(content, pointer=f"/{labels.index('sBIT')}").root
        self.assertEqual(
            self.labels(sbit.children), ["有效位 红", "有效位 绿", "有效位 蓝"]
        )
        self.assertEqual(sbit.children[0].description, "5 位 → 32 级")
        self.assertEqual(sbit.children[0].offset, sbit.offset + 8)

    def test_sbit_truncated_payload(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(color=2),
            chunk(b"sBIT", bytes([5])),
            IEND,
        ])
        labels = self.labels(self.build_png(content).root.children)
        sbit = self.build_png(content, pointer=f"/{labels.index('sBIT')}").root
        self.assertEqual(self.labels(sbit.children), ["有效位 红"])
        self.assertIn("sBIT 长度不足（1 B）", sbit.description)

    def test_bkgd_indexed_and_truecolor(self):
        indexed = b"".join([
            png.SIGNATURE,
            ihdr(color=3),
            chunk(b"PLTE", bytes([255, 0, 0, 0, 255, 0])),
            chunk(b"bKGD", bytes([1])),
            IEND,
        ])
        labels = self.labels(self.build_png(indexed).root.children)
        node = self.build_png(indexed, pointer=f"/{labels.index('bKGD')}").root
        self.assertEqual(self.labels(node.children), ["背景索引"])
        self.assertIn("#00FF00", node.children[0].description)

        truecolor = b"".join([
            png.SIGNATURE,
            ihdr(color=2),
            chunk(b"bKGD", struct.pack(">HHH", 0xFFFF, 0xFFFF, 0xFFFF)),
            IEND,
        ])
        labels = self.labels(self.build_png(truecolor).root.children)
        node = self.build_png(
            truecolor, pointer=f"/{labels.index('bKGD')}"
        ).root
        self.assertEqual(
            self.labels(node.children), ["背景 红", "背景 绿", "背景 蓝"]
        )
        self.assertIn("建议背景色 #FFFFFFFFFFFF", node.description)

    def test_gamma_chrm_phys_fields(self):
        content = b"".join([
            png.SIGNATURE,
            ihdr(),
            chunk(b"gAMA", struct.pack(">I", 45455)),
            chunk(
                b"cHRM",
                b"".join(
                    struct.pack(">I", value)
                    for value in (
                        31270, 32900, 64000, 33000, 30000, 60000, 15000, 6000
                    )
                ),
            ),
            chunk(b"pHYs", struct.pack(">IIB", 2835, 2835, 1)),
            IEND,
        ])
        labels = self.labels(self.build_png(content).root.children)

        gamma = self.build_png(
            content, pointer=f"/{labels.index('gAMA')}"
        ).root
        self.assertEqual(self.labels(gamma.children), ["伽马值"])
        self.assertEqual(gamma.children[0].description, "0.45455")

        chrm = self.build_png(content, pointer=f"/{labels.index('cHRM')}").root
        self.assertEqual(len(chrm.children), 8)
        self.assertEqual(chrm.children[0].label, "白点 x")
        self.assertEqual(chrm.children[0].description, "0.3127")

        phys = self.build_png(content, pointer=f"/{labels.index('pHYs')}").root
        self.assertEqual(
            self.labels(phys.children), ["X 轴像素密度", "Y 轴像素密度", "单位"]
        )
        self.assertEqual(phys.children[0].description, "72.0 dpi")
        self.assertEqual(phys.children[2].description, "像素/米")


class GifStructureTest(_TempCase):
    """GIF：头部、逻辑屏幕、调色板、逐块图像与扩展。"""

    def test_top_level_blocks_cover_file(self):
        content = sample_gif()
        result = self.build_gif(content)

        self.assertEqual(result.format, "gif")
        self.assertEqual(
            self.labels(result.root.children),
            ["Header", "Logical Screen Descriptor", "Image 1", "Trailer"],
        )
        cursor = 0
        for child in result.root.children:
            self.assertEqual(child.offset, cursor)
            cursor += child.length
        self.assertEqual(cursor, len(content))
        self.assertEqual(
            result.root.children[0].description, "GIF89a · GIF 文件头"
        )

    def test_logical_screen_description(self):
        content = gif_header() + gif_lsd(320, 200, gct=4) + gif_palette(4) + b"\x3b"
        result = self.build_gif(content)
        screen = result.root.children[1]
        self.assertIn("320 × 200", screen.description)
        self.assertIn("全局调色板 4 色", screen.description)

        palette = result.root.children[2]
        self.assertEqual(palette.label, "Global Color Table")
        self.assertIn("4 种颜色", palette.description)
        entries = self.build_gif(content, pointer="/2").root.children
        self.assertEqual(self.labels(entries), ["颜色 0", "颜色 1", "颜色 2", "颜色 3"])

    def test_logical_screen_fields(self):
        content = gif_header() + gif_lsd(320, 200, gct=4) + gif_palette(4) + b"\x3b"
        screen = self.build_gif(content, pointer="/1").root
        self.assertEqual(
            self.labels(screen.children),
            [
                "宽度",
                "高度",
                "全局调色板",
                "色彩分辨率",
                "排列顺序",
                "调色板大小",
                "背景色索引",
                "像素纵横比",
            ],
        )
        self.assertEqual(screen.children[0].description, "320 px")
        self.assertEqual(screen.children[2].description, "有（4 色）")
        self.assertEqual(screen.children[3].description, "1 位/通道")
        self.assertEqual(screen.children[5].description, "4 色")
        self.assertEqual(screen.children[7].description, "未指定")

    def test_image_descriptor_fields(self):
        content = gif_header() + gif_lsd() + gif_image() + b"\x3b"
        image = self.build_gif(content, pointer="/2").root
        labels = self.labels(image.children)
        self.assertEqual(
            labels[:7],
            ["左边", "顶部", "宽度", "高度", "局部调色板", "隔行", "调色板大小"],
        )
        self.assertEqual(labels[-1], "Image Data")
        self.assertEqual(image.children[2].description, "2 px")
        self.assertEqual(image.children[4].description, "无")
        self.assertEqual(image.children[5].description, "无")

    def test_graphic_control_fields(self):
        content = b"".join([
            gif_header(),
            gif_lsd(),
            gif_gce(delay=50, transparent=1),
            gif_image(),
            b"\x3b",
        ])
        gce = self.build_gif(content, pointer="/2").root
        self.assertEqual(
            self.labels(gce.children),
            ["处置方式", "用户输入", "透明色标志", "延迟", "透明色索引"],
        )
        self.assertEqual(gce.children[0].description, "恢复背景色")
        self.assertEqual(gce.children[1].description, "无")
        self.assertEqual(gce.children[2].description, "有")
        self.assertEqual(gce.children[3].description, "0.50 秒")
        self.assertEqual(gce.children[4].description, "1")

    def test_multi_frame_with_extensions(self):
        content = b"".join([
            gif_header(),
            gif_lsd(gct=4),
            gif_palette(4),
            gif_netscape(loops=0),
            gif_gce(delay=50, transparent=1),
            gif_image(),
            gif_gce(delay=100),
            gif_image(lct=4),
            gif_comment(b"hello"),
            b"\x3b",
        ])
        result = self.build_gif(content)
        self.assertEqual(
            self.labels(result.root.children),
            [
                "Header",
                "Logical Screen Descriptor",
                "Global Color Table",
                "Application Extension",
                "Graphic Control Extension",
                "Image 1",
                "Graphic Control Extension",
                "Image 2",
                "Comment Extension",
                "Trailer",
            ],
        )
        app = result.root.children[3]
        self.assertIn("NETSCAPE", app.description)
        self.assertIn("循环 无限", app.description)

        gce = result.root.children[4]
        self.assertIn("延迟 0.50 秒", gce.description)
        self.assertIn("透明色索引 1", gce.description)

        image2 = result.root.children[7]
        self.assertIn("局部调色板", image2.description)
        children = self.build_gif(content, pointer="/7").root.children
        self.assertEqual(
            self.labels(children)[-2:], ["Local Color Table", "Image Data"]
        )
        self.assertIn("1 个子块", children[-1].description)

    def test_image_data_subblocks(self):
        content = sample_gif()
        image = self.build_gif(content, pointer="/2").root
        labels = self.labels(image.children)
        self.assertEqual(labels[-1], "Image Data")

        data = self.build_gif(
            content, pointer=f"/2/{labels.index('Image Data')}"
        ).root
        self.assertIn("LZW 最小码长 2", data.description)
        sub_blocks = data.children
        self.assertEqual(self.labels(sub_blocks), ["子块 0"])
        self.assertEqual(sub_blocks[0].length, 3)  # 长度字节 + 2 字节数据
        self.assertEqual(sub_blocks[0].extra["tree_type"], "subblock")
        self.assertIsInstance(sub_blocks[0].extra["tree_data"], dict)

        hexed = node_view.node_hex(
            gif.build_result, self.write(content, "sample.gif"), "/2/7/0", 0, 256
        )
        self.assertIn("44 01", hexed["dump"])

    def test_comment_preview_and_value(self):
        text = "note-" * 60
        content = gif_header() + gif_lsd() + gif_comment(text.encode("ascii")) + b"\x3b"
        result = self.build_gif(content)
        node = result.root.children[2]
        self.assertEqual(node.label, "Comment Extension")
        self.assertTrue(node.extra["tree_truncated"])
        self.assertLess(len(node.description), len(text))

        full = self.build_gif(content, pointer="/2", want_value=True)
        self.assertEqual(full.value, text)
        self.assertFalse(full.value_truncated)

    def test_paging(self):
        parts = [gif_header(), gif_lsd()]
        parts.extend(gif_image() for _ in range(150))
        parts.append(b"\x3b")
        content = b"".join(parts)

        first = self.build_gif(content, limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)

        second = self.build_gif(content, offset=first.next_offset, limit=100)
        self.assertEqual(len(second.root.children), 53)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[-1].label, "Trailer")


class GifErrorTest(_TempCase):
    """GIF 截断与畸形输入。"""

    def test_truncated_subblock_is_marked(self):
        content = gif_header() + gif_lsd() + b"\x2c" + struct.pack(
            "<HHHHB", 0, 0, 2, 2, 0
        ) + b"\x02\xff\x01\x02"
        result = self.build_gif(content)
        image = result.root.children[-1]
        self.assertEqual(image.label, "Image 1")
        self.assertTrue(image.extra["tree_truncated"])
        self.assertEqual(image.offset + image.length, len(content))

        image = self.build_gif(content, pointer="/2").root
        label_index = self.labels(image.children).index("Image Data")
        data = self.build_gif(
            content, pointer=f"/2/{label_index}"
        ).root
        self.assertTrue(data.extra["tree_has_children"])
        self.assertTrue(
            all(c.offset + c.length <= len(content) for c in data.children)
        )

    def test_missing_trailer_stops_at_last_block(self):
        content = gif_header() + gif_lsd() + gif_image()
        result = self.build_gif(content)
        self.assertEqual(
            self.labels(result.root.children),
            ["Header", "Logical Screen Descriptor", "Image 1"],
        )

    def test_truncated_header(self):
        result = self.build_gif(b"GIF89a\x02\x00")
        self.assertEqual(self.labels(result.root.children), ["Header", "Logical Screen Descriptor"])
        self.assertTrue(result.root.children[1].extra["tree_truncated"])

    def test_not_gif_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_gif(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_gif(b"")

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_gif(sample_gif(), pointer="/9")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build_gif(sample_gif(), pointer="/2", want_value=True)


class PngGifRegistryTest(_TempCase):
    """注册表与内容检测：签名优先，错配降级为图片视图。"""

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )

    def test_valid_png_has_structure(self):
        result = self.analyze(sample_png(), "sample.png")
        self.assertEqual(result.format, "png")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.preview, "image")

    def test_valid_gif_has_structure(self):
        result = self.analyze(sample_gif(), "sample.gif")
        self.assertEqual(result.format, "gif")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.preview, "image")

    def test_garbage_named_png_has_no_structure(self):
        result = self.analyze(b"\x00\x01\x02\x03\x04\x05\x06\x07" * 8, "photo.png")
        self.assertEqual(result.format, "png")
        self.assertFalse(result.structure_available)

    def test_garbage_named_gif_has_no_structure(self):
        result = self.analyze(b"\x00\x01\x02\x03\x04\x05\x06\x07" * 8, "photo.gif")
        self.assertEqual(result.format, "gif")
        self.assertFalse(result.structure_available)

    def test_extension_and_content_priority(self):
        for name in ("a.png", "a.PNG"):
            self.assertEqual(
                registry.match(name, "image/png", "image/png").id, "png"
            )
        for name in ("a.gif", "a.GIF"):
            self.assertEqual(
                registry.match(name, "image/gif", "image/gif").id, "gif"
            )
        # 内容检测优先于扩展名：GIF 内容命名成 .png 仍按 GIF 解析
        self.assertEqual(registry.match("a.png", "image/png", "image/gif").id, "gif")
        # JPEG 内容命名成 .png / .gif：按 JPEG 解析
        self.assertEqual(registry.match("a.png", "image/png", "image/jpeg").id, "jpeg")
        self.assertEqual(registry.match("a.gif", "image/gif", "image/jpeg").id, "jpeg")


class PngGifLargeFileTest(_TempCase):
    """大文件首屏：只返回一层，扫描成本有界。"""

    def test_large_png_first_screen(self):
        path = conftest.ensure_fixture("png-idat-20mb.png", big_png_bytes)

        started = time.perf_counter()
        result = png.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(
            self.labels(result.root.children), ["Signature", "IHDR", "IDAT", "IEND"]
        )
        self.assertIn("1 个块聚合", result.root.children[2].description)

    def test_large_gif_first_screen(self):
        path = conftest.ensure_fixture("gif-20k-subblocks.gif", big_gif_bytes)

        started = time.perf_counter()
        result = gif.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(
            self.labels(result.root.children),
            ["Header", "Logical Screen Descriptor", "Image 1", "Trailer"],
        )

        image = gif.build_result(path, "/2", 0, 100, False).root
        index = self.labels(image.children).index("Image Data")
        data = gif.build_result(path, f"/2/{index}", 0, 100, False).root
        self.assertIn("20000 个子块", data.description)


if __name__ == "__main__":
    unittest.main()
