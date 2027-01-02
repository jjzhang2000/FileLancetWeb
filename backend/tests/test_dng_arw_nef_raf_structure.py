"""DNG / ARW / NEF / RAF 结构解析测试：字段解析、SubIFD、内嵌 JPEG 与降级。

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
from app.structure.adapters import arw, dng, nef, raf, raw_tiff  # noqa: E402


def _tiny_jpeg() -> bytes:
    """生成一张可被 Pillow 完整解码的小 JPEG（用于预览断言）。"""
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (40, 120, 200)).save(buffer, "JPEG")
    return buffer.getvalue()


def _decode(raw: bytes) -> str:
    """完整解码图片，返回格式与尺寸；失败时让测试直接报错。"""
    image = Image.open(io.BytesIO(raw))
    image.load()
    return f"{image.format} {image.size[0]}x{image.size[1]}"


def _u16(value: int) -> bytes:
    return struct.pack("<H", value)


def _u32(value: int) -> bytes:
    return struct.pack("<I", value)


def _ifd_len(entries: list[tuple[int, int, int, bytes]]) -> int:
    """一个 IFD 占用的字节数：2B 条目数 + 每条 12B + 4B next + 外置值。"""
    body = sum(len(value) for _tag, _type, _count, value in entries if len(value) > 4)
    return 2 + 12 * len(entries) + 4 + body


def _ifd(
    entries: list[tuple[int, int, int, bytes]], start: int, next_offset: int = 0
) -> bytes:
    """构造一个 IFD；外置值的偏移按 IFD 的绝对位置（start）回填。"""
    head_len = 2 + 12 * len(entries) + 4
    body = b""
    packed: list[bytes] = []
    for tag, tag_type, count, value in entries:
        if len(value) <= 4:
            packed.append(
                struct.pack("<HHI", tag, tag_type, count) + value.ljust(4, b"\x00")
            )
        else:
            offset = start + head_len + len(body)
            packed.append(struct.pack("<HHI", tag, tag_type, count) + _u32(offset))
            body += value
    return struct.pack("<H", len(entries)) + b"".join(packed) + _u32(next_offset) + body


# ---------------------------------------------------------------------------
# DNG：TIFF 头 + IFD0（预览 JPEG）+ SubIFD（CFA 原始数据）
# ---------------------------------------------------------------------------


def dng_bytes(with_dng_version: bool = True) -> bytes:
    """构造一份最小 DNG：IFD0 是预览 IFD，SubIFD 0 是 CFA 原始数据。"""
    jpeg = _tiny_jpeg()
    raw = b"\x11" * 24
    camera = b"Canon EOS R5\x00"
    ifd0_entries: list[tuple[int, int, int, bytes]] = [
        (0x010F, 2, len(b"Canon\x00"), b"Canon\x00"),
        (0x0110, 2, len(camera), camera),
        (0x00FE, 4, 1, _u32(1)),  # NewSubfileType=1：缩减分辨率（预览）
        (0x0103, 3, 1, _u16(6)),  # JPEG 压缩
        (0x0201, 4, 1, _u32(0)),  # 内嵌 JPEG 偏移，稍后回填
        (0x0202, 4, 1, _u32(len(jpeg))),
        (0x014A, 4, 1, _u32(0)),  # SubIFD 偏移，稍后回填
    ]
    if with_dng_version:
        ifd0_entries.append((0xC612, 1, 4, bytes([1, 4, 0, 0])))
        ifd0_entries.append((0xC614, 2, len(camera), camera))
    sub_entries: list[tuple[int, int, int, bytes]] = [
        (0x0100, 3, 1, _u16(1024)),
        (0x0101, 3, 1, _u16(768)),
        (0x0102, 3, 1, _u16(12)),  # 12 位/通道
        (0x0103, 3, 1, _u16(1)),  # 未压缩
        (0x0106, 3, 1, _u16(32803)),  # CFA
        (0x00FE, 4, 1, _u32(0)),  # 全分辨率
        (0x0111, 4, 1, _u32(0)),  # RAW 条带偏移，稍后回填
        (0x0117, 4, 1, _u32(len(raw))),
    ]

    ifd0_at = 8
    sub_at = ifd0_at + _ifd_len(ifd0_entries)
    jpeg_at = sub_at + _ifd_len(sub_entries)
    raw_at = jpeg_at + len(jpeg)

    ifd0_entries[4] = (0x0201, 4, 1, _u32(jpeg_at))
    ifd0_entries[6] = (0x014A, 4, 1, _u32(sub_at))
    sub_entries[6] = (0x0111, 4, 1, _u32(raw_at))

    header = b"II" + _u16(42) + _u32(ifd0_at)
    return (
        header
        + _ifd(ifd0_entries, ifd0_at)
        + _ifd(sub_entries, sub_at)
        + jpeg
        + raw
    )


# ---------------------------------------------------------------------------
# ARW / NEF：同一容器，只有相机厂商与机型不同
# ---------------------------------------------------------------------------


def sony_arw_bytes(make: str = "SONY") -> bytes:
    """构造一份最小 ARW：IFD0 带 SONY 厂商与内嵌 JPEG，SubIFD 0 是原始数据。"""
    jpeg = _tiny_jpeg()
    raw = b"\x22" * 32
    make_bytes = make.encode() + b"\x00"
    model_bytes = b"ILCE-7M3\x00"
    ifd0_entries: list[tuple[int, int, int, bytes]] = [
        (0x010F, 2, len(make_bytes), make_bytes),
        (0x0110, 2, len(model_bytes), model_bytes),
        (0x0131, 2, len(b"ILCE-7M3 v4.00\x00"), b"ILCE-7M3 v4.00\x00"),
        (0x0103, 3, 1, _u16(6)),
        (0x0201, 4, 1, _u32(0)),
        (0x0202, 4, 1, _u32(len(jpeg))),
        (0x014A, 4, 1, _u32(0)),
    ]
    sub_entries: list[tuple[int, int, int, bytes]] = [
        (0x0100, 3, 1, _u16(6000)),
        (0x0101, 3, 1, _u16(4000)),
        (0x0102, 3, 1, _u16(14)),
        (0x0103, 3, 1, _u16(1)),
        (0x0106, 3, 1, _u16(32803)),
        (0x0111, 4, 1, _u32(0)),
        (0x0117, 4, 1, _u32(len(raw))),
    ]

    ifd0_at = 8
    sub_at = ifd0_at + _ifd_len(ifd0_entries)
    jpeg_at = sub_at + _ifd_len(sub_entries)
    raw_at = jpeg_at + len(jpeg)

    ifd0_entries[4] = (0x0201, 4, 1, _u32(jpeg_at))
    ifd0_entries[6] = (0x014A, 4, 1, _u32(sub_at))
    sub_entries[5] = (0x0111, 4, 1, _u32(raw_at))

    header = b"II" + _u16(42) + _u32(ifd0_at)
    return (
        header
        + _ifd(ifd0_entries, ifd0_at)
        + _ifd(sub_entries, sub_at)
        + jpeg
        + raw
    )


def nikon_nef_bytes() -> bytes:
    """构造一份最小 NEF：IFD0 带 NIKON 厂商与内嵌 JPEG，SubIFD 0 是原始数据。"""
    jpeg = _tiny_jpeg()
    raw = b"\x33" * 16
    make = b"NIKON CORPORATION\x00"
    model = b"NIKON Z 6\x00"
    ifd0_entries: list[tuple[int, int, int, bytes]] = [
        (0x010F, 2, len(make), make),
        (0x0110, 2, len(model), model),
        (0x0103, 3, 1, _u16(6)),
        (0x0201, 4, 1, _u32(0)),
        (0x0202, 4, 1, _u32(len(jpeg))),
        (0x014A, 4, 1, _u32(0)),
    ]
    sub_entries: list[tuple[int, int, int, bytes]] = [
        (0x0100, 3, 1, _u16(6048)),
        (0x0101, 3, 1, _u16(4024)),
        (0x0102, 3, 1, _u16(14)),
        (0x0103, 3, 1, _u16(1)),
        (0x0106, 3, 1, _u16(32803)),
        (0x0111, 4, 1, _u32(0)),
        (0x0117, 4, 1, _u32(len(raw))),
    ]

    ifd0_at = 8
    sub_at = ifd0_at + _ifd_len(ifd0_entries)
    jpeg_at = sub_at + _ifd_len(sub_entries)
    raw_at = jpeg_at + len(jpeg)

    ifd0_entries[3] = (0x0201, 4, 1, _u32(jpeg_at))
    ifd0_entries[5] = (0x014A, 4, 1, _u32(sub_at))
    sub_entries[5] = (0x0111, 4, 1, _u32(raw_at))

    header = b"II" + _u16(42) + _u32(ifd0_at)
    return (
        header
        + _ifd(ifd0_entries, ifd0_at)
        + _ifd(sub_entries, sub_at)
        + jpeg
        + raw
    )


# ---------------------------------------------------------------------------
# RAF：大端 108 字节私有头 + CFA 参数表 + 内嵌 JPEG
# ---------------------------------------------------------------------------


def _u16be(value: int) -> bytes:
    return struct.pack(">H", value)


def _u32be(value: int) -> bytes:
    return struct.pack(">I", value)


def raf_bytes(
    cfa_header_offset: int | None = None, jpeg_offset: int | None = None
) -> bytes:
    """构造一份最小 RAF：大端头 + CFA 参数表 + 内嵌 JPEG + CFA 原始数据。

    布局与真实样本一致（X-T2 / X-T3）：0x10 版本、0x14 相机编号、0x1C 机型、
    0x3C 目录版本、0x54 / 0x58 内嵌 JPEG、0x5C / 0x60 参数表、0x64 / 0x68 原始数据。
    """
    jpeg = _tiny_jpeg()
    header_size = 0x6C
    table = (
        _u32be(3)
        + _u16be(0x0100) + _u16be(4) + _u16be(4032) + _u16be(6160)
        + _u16be(0x0111) + _u16be(4) + _u16be(4000) + _u16be(6000)
        + _u16be(0x0131) + _u16be(36) + bytes(range(36))
    )
    cfa_data = b"\x11" * 4096

    jpeg_at = header_size
    table_at = jpeg_at + len(jpeg)
    cfa_at = table_at + len(table)

    header = bytearray(header_size)
    header[0:16] = b"FUJIFILMCCD-RAW "
    header[16:20] = b"0201"
    header[20:28] = b"FF129502"
    header[28:60] = b"X-T5".ljust(32, b"\x00")
    header[60:64] = b"0100"
    struct.pack_into(">I", header, 84, jpeg_at if jpeg_offset is None else jpeg_offset)
    struct.pack_into(">I", header, 88, len(jpeg))
    struct.pack_into(
        ">I", header, 92, table_at if cfa_header_offset is None else cfa_header_offset
    )
    struct.pack_into(">I", header, 96, len(table))
    struct.pack_into(">I", header, 100, cfa_at)
    struct.pack_into(">I", header, 104, len(cfa_data))
    return bytes(header) + jpeg + table + cfa_data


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


class DngLayoutTest(_TempCase):
    def test_root_header_and_sub_ifd(self):
        path = self.write(dng_bytes(), "sample.dng")
        result = dng.build_result(path)

        self.assertEqual(result.format, "dng")
        self.assertEqual(
            self.labels(result.root.children), ["DNG Header", "IFD0", "SubIFD 0"]
        )
        self.assertEqual(self.types(result.root.children), ["header", "ifd", "ifd"])

        header, ifd0, sub_ifd = result.root.children
        self.assertIn("DNG（TIFF/EP）容器", header.description)
        self.assertIn("DNG (TIFF/EP) container", header.description_en)
        self.assertIn("IFD0 @ 0x", header.description)
        self.assertIn("Canon EOS R5", header.description)
        self.assertIn("1 个 SubIFD", header.description)
        self.assertIn("SubIFDs: 1", header.description_en)

        # IFD0 是预览 IFD：内嵌 JPEG + 缩减分辨率
        self.assertIn("JPEG", ifd0.description)
        self.assertIn("缩减分辨率（预览）", ifd0.description)
        self.assertIn("Reduced resolution (preview)", ifd0.description_en)

        # SubIFD 0 是 CFA 原始数据
        self.assertIn("1024 × 768", sub_ifd.description)
        self.assertIn("CFA", sub_ifd.description)
        self.assertIn("位深 12", sub_ifd.description)
        self.assertIn("bits 12", sub_ifd.description_en)
        self.assertIn("全分辨率", sub_ifd.description)
        self.assertIn("1 条带", sub_ifd.description)

    def test_header_fields_are_parsed(self):
        path = self.write(dng_bytes(), "sample.dng")
        fields = dng.build_result(path, "/0").root.children
        values = {field.label: field.description for field in fields}

        self.assertEqual(values["字节序"], "II · 小端")
        self.assertEqual(fields[0].description_en, "II · Little endian")
        self.assertIn("TIFF 6.0", values["魔数"])
        self.assertTrue(values["IFD0 偏移"].startswith("0x"))
        self.assertEqual(values["DNG 版本"], "1.4.0.0")
        self.assertEqual(values["唯一机型"], "Canon EOS R5")
        self.assertEqual(values["相机厂商"], "Canon")
        self.assertEqual(values["相机型号"], "Canon EOS R5")
        self.assertEqual(fields[0].label_en, "Byte order")
        # 每个字段都有自己的字节区间（可点开看 Hex）
        for field in fields:
            self.assertGreaterEqual(field.offset, 0)
            self.assertGreater(field.length, 0)

    def test_sub_ifd_entries_and_strip(self):
        path = self.write(dng_bytes(), "sample.dng")
        entries = dng.build_result(path, "/2").root.children
        self.assertEqual(
            self.labels(entries),
            ["0x0100", "0x0101", "0x0102", "0x0103", "0x0106", "0x00FE", "0x0111", "0x0117"],
        )
        self.assertIn("ImageWidth", entries[0].description)
        self.assertIn("= 1024", entries[0].description)
        # 光度解释给出的是含义而不是数字
        self.assertIn("CFA", entries[4].description)

        strip = dng.build_result(path, "/2/6").root.children
        self.assertEqual(self.labels(strip), ["Tag", "Value", "Strip 0"])
        self.assertEqual(strip[2].length, 24)
        hexed = node_view.node_hex(dng.build_result, path, "/2/6/2", 0, 64)
        self.assertIn("11 11", hexed["dump"])

    def test_entry_value_and_paging(self):
        path = self.write(dng_bytes(), "sample.dng")
        self.assertIn("Canon", dng.build_result(path, "/1/0", want_value=True).value)

        first = dng.build_result(path, "/2", limit=3)
        self.assertEqual(len(first.root.children), 3)
        self.assertTrue(first.has_more)
        second = dng.build_result(path, "/2", offset=first.next_offset, limit=3)
        self.assertEqual(len(second.root.children), 3)
        self.assertNotEqual(
            self.labels(first.root.children)[0], self.labels(second.root.children)[0]
        )

    def test_preview_jpeg_from_ifd0(self):
        path = self.write(dng_bytes(), "sample.dng")
        raw, mime = dng.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(_decode(raw), "JPEG 8x8")

    def test_plain_tiff_named_dng_is_rejected(self):
        content = dng_bytes(with_dng_version=False)
        with self.assertRaises(LazyStructureError) as raised:
            dng.build_result(self.write(content, "sample.dng"))
        self.assertIn("DNG 版本", str(raised.exception))

    def test_truncated_file_degrades(self):
        content = b"II" + _u16(42) + _u32(0x400) + bytes([1, 4, 0, 0])
        result = dng.build_result(self.write(content, "broken.dng"))
        self.assertEqual(self.labels(result.root.children)[0], "DNG Header")
        self.assertTrue(
            any(node.extra["tree_truncated"] for node in result.root.children)
        )

    def test_empty_file_rejected(self):
        with self.assertRaises(LazyStructureError):
            dng.build_result(self.write(b"", "sample.dng"))


class VendorRawTest(_TempCase):
    def test_arw_structure_and_preview(self):
        path = self.write(sony_arw_bytes(), "sample.arw")
        result = arw.build_result(path)

        self.assertEqual(result.format, "arw")
        self.assertEqual(
            self.labels(result.root.children), ["ARW Header", "IFD0", "SubIFD 0"]
        )
        header = result.root.children[0]
        self.assertIn("索尼 ARW（TIFF 容器）", header.description)
        self.assertIn("Sony ARW (TIFF container)", header.description_en)
        self.assertIn("SONY ILCE-7M3", header.description)
        self.assertIn("6000 × 4000", result.root.children[2].description)

        raw, mime = arw.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(_decode(raw), "JPEG 8x8")

    def test_arw_with_foreign_make_is_rejected(self):
        path = self.write(sony_arw_bytes(make="Canon"), "sample.arw")
        with self.assertRaises(LazyStructureError) as raised:
            arw.build_result(path)
        self.assertIn("SONY", str(raised.exception))

    def test_nef_structure_and_preview(self):
        path = self.write(nikon_nef_bytes(), "sample.nef")
        result = nef.build_result(path)

        self.assertEqual(result.format, "nef")
        self.assertEqual(
            self.labels(result.root.children), ["NEF Header", "IFD0", "SubIFD 0"]
        )
        header = result.root.children[0]
        self.assertIn("尼康 NEF（TIFF 容器）", header.description)
        self.assertIn("Nikon NEF (TIFF container)", header.description_en)
        self.assertIn("NIKON CORPORATION NIKON Z 6", header.description)

        fields = nef.build_result(path, "/0").root.children
        values = {field.label: field.description for field in fields}
        self.assertEqual(values["相机厂商"], "NIKON CORPORATION")

        raw, mime = nef.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(_decode(raw), "JPEG 8x8")

    def test_nef_without_make_tag_still_parses(self):
        content = bytearray(nikon_nef_bytes())
        # 把 Make 条目改成厂商私有标签号，模拟厂商标签缺失但仍可解析的样本
        struct.pack_into("<H", content, 8 + 2, 0x9999)
        result = nef.build_result(self.write(bytes(content), "nomake.nef"))
        self.assertEqual(result.format, "nef")
        self.assertEqual(self.labels(result.root.children)[0], "NEF Header")

    def test_nodes_have_english_text(self):
        cases = (
            (sony_arw_bytes(), "sample.arw", arw),
            (nikon_nef_bytes(), "sample.nef", nef),
            (dng_bytes(), "sample.dng", dng),
            (raf_bytes(), "sample.raf", raf),
        )
        for content, name, module in cases:
            path = self.write(content, name)
            self._walk(module, path, name)

    def _walk(self, module, path: Path, name: str, pointer: str = "", depth: int = 0):
        result = module.build_result(path, pointer)
        for node in [result.root, *result.root.children]:
            if node.label_en and any(
                0x4E00 <= ord(char) <= 0x9FFF for char in node.label_en
            ):
                self.fail(f"{name}: label_en 残留中文 → {node.label_en}")
            if node.description_en and any(
                0x4E00 <= ord(char) <= 0x9FFF for char in node.description_en
            ):
                self.fail(f"{name}: description_en 残留中文 → {node.description_en}")
            if any(0x4E00 <= ord(char) <= 0x9FFF for char in node.description):
                self.assertTrue(
                    node.description_en,
                    f"{name}: 缺少 description_en → {node.description}",
                )
        for node in result.root.children:
            if node.extra.get("tree_has_children") and depth < 2:
                self._walk(
                    module, path, name, node.extra["tree_path"], depth + 1
                )


class RafLayoutTest(_TempCase):
    def test_root_header_jpeg_and_cfa_table(self):
        path = self.write(raf_bytes(), "sample.raf")
        result = raf.build_result(path)

        self.assertEqual(result.format, "raf")
        self.assertEqual(result.root.label, "RAF")
        self.assertEqual(
            self.labels(result.root.children),
            ["RAF 头", "内嵌 JPEG 预览", "CFA 参数表", "CFA 原始数据"],
        )
        self.assertEqual(
            self.types(result.root.children),
            ["header", "record", "metadata", "pixel-data"],
        )

        header, jpeg, table, cfa = result.root.children
        self.assertIn("富士 RAF 容器", header.description)
        self.assertIn("Fujifilm RAF container", header.description_en)
        self.assertIn("X-T5", header.description)
        self.assertIn("头 108 B", header.description)
        self.assertEqual(jpeg.extra["tree_data"]["preview"], "image")
        self.assertEqual(jpeg.extra["tree_data"]["mime"], "image/jpeg")
        self.assertIn("3 条记录", table.description)
        self.assertIn("records: 3", table.description_en)
        self.assertEqual(cfa.length, 4096)

    def test_header_fields_are_parsed(self):
        path = self.write(raf_bytes(), "sample.raf")
        fields = raf.build_result(path, "/0").root.children
        values = {field.label: field.description for field in fields}

        self.assertEqual(values["魔数"], "FUJIFILMCCD-RAW")
        self.assertEqual(values["格式版本"], "0201")
        self.assertEqual(values["相机编号"], "FF129502")
        self.assertEqual(values["机型"], "X-T5")
        self.assertEqual(values["目录版本"], "0100")
        self.assertIn("Hex", values["保留字段"])
        self.assertIn("指向 JPEG 图像", values["内嵌 JPEG 偏移"])
        self.assertIn("B", values["内嵌 JPEG 长度"])
        self.assertIn("指向 CFA 参数表", values["CFA 参数表偏移"])
        self.assertIn("B", values["CFA 参数表长度"])
        self.assertIn("0x", values["CFA 数据偏移"])
        self.assertEqual(values["CFA 数据长度"], "4,096 B")
        self.assertEqual(fields[2].label_en, "Camera ID")
        self.assertEqual(fields[6].label_en, "Embedded JPEG offset")

    def test_cfa_records_expand(self):
        path = self.write(raf_bytes(), "sample.raf")
        records = raf.build_result(path, "/2").root.children
        self.assertEqual(self.labels(records), ["0x0100", "0x0111", "0x0131"])

        raw_size, output_size, other = records
        self.assertIn("原始尺寸（高 × 宽）", raw_size.description)
        self.assertIn("4032 × 6160", raw_size.description)
        self.assertIn("Raw dimensions (height × width)", raw_size.description_en)
        self.assertIn("输出尺寸（高 × 宽）", output_size.description)
        self.assertIn("4000 × 6000", output_size.description)
        # 未确认含义的标签只给字节数，不为它编造名字
        self.assertEqual(other.description, "36 B")

    def test_cfa_header_offset_out_of_range(self):
        path = self.write(raf_bytes(cfa_header_offset=10_000_000), "broken.raf")
        node = raf.build_result(path).root.children[2]
        self.assertTrue(node.extra["tree_truncated"])
        self.assertIn("越界", node.description)
        # 预览不受影响：JPEG 与参数表是两段独立数据
        self.assertEqual(_decode(raf.preview_jpeg(path)[0]), "JPEG 8x8")

    def test_preview_jpeg(self):
        path = self.write(raf_bytes(), "sample.raf")
        raw, mime = raf.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(_decode(raw), "JPEG 8x8")

    def test_invalid_jpeg_offset_falls_back_to_scan(self):
        # 头部 JPEG 偏移写成 0：按 SOI..EOI 兜底扫描仍能取到图片
        path = self.write(raf_bytes(jpeg_offset=0), "sample.raf")
        raw, mime = raf.preview_jpeg(path)
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(_decode(raw), "JPEG 8x8")
        fields = {
            field.label: field.description
            for field in raf.build_result(path, "/0").root.children
        }
        self.assertIn("偏移越界", fields["内嵌 JPEG 偏移"])

    def test_short_header_rejected(self):
        with self.assertRaises(LazyStructureError) as raised:
            raf.build_result(self.write(b"FUJIFILMCCD-RAW 0201", "short.raf"))
        self.assertIn("截断", str(raised.exception))

    def test_bad_signature_rejected(self):
        content = b"NOTFUJIFILM" + b"\x00" * 120
        with self.assertRaises(LazyStructureError) as raised:
            raf.build_result(self.write(content, "bad.raf"))
        self.assertIn("RAF", str(raised.exception))

    def test_empty_file_rejected(self):
        with self.assertRaises(LazyStructureError):
            raf.build_result(self.write(b"", "sample.raf"))


class RawFormatRegistryTest(_TempCase):
    def test_match_tiff_raw_only_with_extension(self):
        self.assertEqual(
            registry.match("a.dng", "image/DNG", "image/tiff").id, "dng"
        )
        self.assertEqual(
            registry.match("a.arw", "image/ARW", "image/tiff").id, "arw"
        )
        self.assertEqual(
            registry.match("a.nef", "image/NEF", "image/tiff").id, "nef"
        )
        # 没有内容检测时靠扩展名命中
        self.assertEqual(registry.match("a.dng", "image/DNG", None).id, "dng")
        self.assertEqual(registry.match("a.nef", "image/NEF", None).id, "nef")
        # .tif / .tiff 仍走 TIFF；TIFF 内容改名成 .dng 也不抢 TIFF
        self.assertEqual(
            registry.match("a.tif", "image/tiff", "image/tiff").id, "tiff"
        )
        self.assertEqual(
            registry.match("a.tiff", "image/tiff", "image/tiff").id, "tiff"
        )
        # JPEG 内容命名成 .dng 时仍按 JPEG 解析
        self.assertEqual(
            registry.match("a.dng", "image/DNG", "image/jpeg").id, "jpeg"
        )

    def test_match_raf(self):
        self.assertEqual(
            registry.match("a.raf", "image/RAF", "application/octet-stream").id,
            "raf",
        )
        self.assertEqual(registry.match("a.raf", "image/RAF", None).id, "raf")

    def test_analyze_samples(self):
        cases = (
            (dng_bytes(), "sample.dng", "dng", "DNG image"),
            (sony_arw_bytes(), "sample.arw", "arw", "ARW image"),
            (nikon_nef_bytes(), "sample.nef", "nef", "NEF image"),
            (raf_bytes(), "sample.raf", "raf", "RAF image"),
        )
        for content, name, format_id, label_en in cases:
            info, analysis = self.analyze(content, name)
            self.assertFalse(
                info["mime_mismatch"], f"{name}: 不应报类型不符（{info}）"
            )
            self.assertEqual(analysis.format, format_id)
            self.assertEqual(analysis.format_label_en, label_en)
            self.assertTrue(analysis.structure_available, name)
            self.assertEqual(analysis.preview, "image")

    def test_garbage_with_raw_extension_has_no_structure(self):
        for name in ("bad.dng", "bad.arw", "bad.nef", "bad.raf"):
            analysis = self.analyze(b"\x00" * 64, name)[1]
            self.assertFalse(analysis.structure_available, name)


class RawImagePreviewApiTest(unittest.TestCase):
    """图片预览接口：四种 RAW 都要从内嵌 JPEG 出图。"""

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

    def test_all_raw_previews_are_complete_jpeg(self):
        cases = (
            ("sample.dng", dng_bytes()),
            ("sample.arw", sony_arw_bytes()),
            ("sample.nef", nikon_nef_bytes()),
            ("sample.raf", raf_bytes()),
        )
        for name, content in cases:
            file_id = self._upload(name, content)
            response = self.client.get(f"/api/file/{file_id}/image-preview")
            self.assertEqual(response.status_code, 200, name)
            self.assertTrue(
                response.headers["content-type"].startswith("image/jpeg"), name
            )
            self.assertEqual(_decode(response.content), "JPEG 8x8", name)


class SubIfdHelperTest(_TempCase):
    """SubIFD 展开的边界：偏移成环、越界都只降级不报错。"""

    # IFD0 的条目顺序：0x010F / 0x0110 / 0x00FE / 0x0103 / 0x0201 / 0x0202 /
    # 0x014A / 0xC612 / 0xC614，SubIFDs 是第 6 项
    _SUB_ENTRY = 8 + 2 + 6 * 12

    def test_out_of_range_sub_ifd_degrades(self):
        content = bytearray(dng_bytes())
        struct.pack_into("<I", content, self._SUB_ENTRY + 8, 0x0FFFFFFF)
        result = dng.build_result(self.write(bytes(content), "broken.dng"))
        sub = result.root.children[-1]
        self.assertEqual(sub.label, "SubIFD 0")
        self.assertTrue(sub.extra["tree_truncated"])
        self.assertIn("越界", sub.description)

    def test_cyclic_sub_ifd_is_skipped(self):
        # SubIFD 指向 IFD0 自身：布局已经展开过，不再重复出现
        content = bytearray(dng_bytes())
        struct.pack_into("<I", content, self._SUB_ENTRY + 8, 8)
        result = raw_tiff.build_tree(
            path=self.write(bytes(content), "cycle.dng"),
            pointer="",
            offset=0,
            limit=100,
            want_value=False,
            kind=dng.KIND,
        )
        labels = self.labels(result.root.children)
        self.assertEqual(labels.count("IFD0"), 1)
        self.assertNotIn("SubIFD 0", labels)


if __name__ == "__main__":
    unittest.main()
