"""大段字节属性深入解析（XMP / ICC / MakerNote）的单元测试。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import io
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402  应用 .tmp/tmp 临时目录

from PIL import Image  # noqa: E402

from app.services import image_service, meta_detail, stats_service  # noqa: E402

XMP_SAMPLE = (
    b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>'
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="FileLancet 1.0">'
    b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    b'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
    b'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">Hello XMP</rdf:li></rdf:Alt></dc:title>'
    b"<dc:subject><rdf:Bag><rdf:li>alpha</rdf:li><rdf:li>beta</rdf:li></rdf:Bag></dc:subject>"
    b"</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end=\"w\"?>"
)


def nikon_maker_note(endian: str = ">") -> bytes:
    """Nikon Type 3：10 字节头 + 内嵌 TIFF 头，两个条目（ASCII + 内联 SHORT）。"""
    marker = b"MM" if endian == ">" else b"II"
    text = b"NIKON D850\x00"
    offset = 8 + 2 + 2 * 12 + 4
    tiff = bytearray(marker + struct.pack(endian + "H", 42) + struct.pack(endian + "I", 8))
    tiff += struct.pack(endian + "H", 2)
    tiff += struct.pack(endian + "HHI", 0x0001, 2, len(text))
    tiff += struct.pack(endian + "I", offset)
    tiff += struct.pack(endian + "HHI", 0x0002, 3, 1)
    tiff += struct.pack(endian + "H", 100) + b"\x00\x00"
    tiff += struct.pack(endian + "I", 0)
    tiff += text
    return b"Nikon\x00\x02\x10\x00\x00" + bytes(tiff)


def _fixed(value: float) -> bytes:
    return struct.pack(">i", int(round(value * 65536)))


def build_icc(tag_count: int = 4) -> bytes:
    """合成 ICC：128 字节头 + tag 表 + tag 数据（文本 / XYZ / 曲线 / 矩阵）。"""
    entries: list[tuple[bytes, bytes]] = [
        (b"desc", b"desc" + b"\x00" * 4 + struct.pack(">I", 13) + b"Test profile\x00"),
        (
            b"wtpt",
            b"XYZ " + b"\x00" * 4 + _fixed(0.9642) + _fixed(1.0) + _fixed(0.8249),
        ),
        (b"rTRC", b"curv" + b"\x00" * 4 + struct.pack(">IH", 1, 563)),
        (b"chad", b"sf32" + b"\x00" * 4 + b"".join(_fixed(v) for v in (
            1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0,
        ))),
    ]
    for index in range(max(0, tag_count - len(entries))):
        body = f"generated-{index}".encode("ascii") + b"\x00"
        entries.append((
            f"g{index:03d}".encode("ascii"),
            b"text" + b"\x00" * 4 + body,
        ))

    table_size = 4 + len(entries) * 12
    data_offset = 128 + table_size
    chunks: list[bytes] = []
    table = bytearray(struct.pack(">I", len(entries)))
    cursor = data_offset
    for signature, payload in entries:
        table += signature + struct.pack(">II", cursor, len(payload))
        chunks.append(payload)
        cursor += len(payload)
        # tag 数据按 4 字节对齐
        if cursor % 4:
            pad = 4 - cursor % 4
            chunks.append(b"\x00" * pad)
            cursor += pad

    body = b"".join(chunks)
    total = data_offset + len(body)
    header = bytearray(128)
    struct.pack_into(">I", header, 0, total)
    header[4:8] = b"lcms"
    header[8:12] = bytes([4, 0x30, 0x00, 0x00])
    header[12:16] = b"mntr"
    header[16:20] = b"RGB "
    header[20:24] = b"XYZ "
    struct.pack_into(">6H", header, 24, 2026, 12, 21, 10, 30, 0)
    header[36:40] = b"acsp"
    header[40:44] = b"MSFT"
    struct.pack_into(">I", header, 64, 0)  # 渲染意图：感知
    header[68:80] = _fixed(0.9642) + _fixed(1.0) + _fixed(0.8249)
    header[80:84] = b"lcms"
    return bytes(header) + bytes(table) + body


def count_nodes(nodes: list[dict]) -> int:
    total = 0
    for node in nodes:
        total += 1 + count_nodes(node.get("children") or [])
    return total


def find_labels(nodes: list[dict]) -> list[str]:
    labels: list[str] = []
    for node in nodes:
        labels.append(node["label"])
        labels.extend(find_labels(node.get("children") or []))
    return labels


def flatten(nodes: list[dict]) -> dict[str, str]:
    """把节点树压平成 label → value，便于断言具体字段。"""
    flat: dict[str, str] = {}
    for node in nodes:
        flat.setdefault(node["label"], node["value"])
        flat.update(flatten(node.get("children") or []))
    return flat


class XmpDetailTest(unittest.TestCase):
    def test_tree_has_namespaces_root_and_array_items(self):
        detail = meta_detail.build_detail(700, "XMLPacket", XMP_SAMPLE)

        self.assertIsNotNone(detail)
        self.assertEqual(detail["kind"], "xmp")
        labels = find_labels(detail["nodes"])
        # 命名空间声明、根节点、属性与数组项都要出现
        for label in (
            "@xmlns:x", "x:xmpmeta", "rdf:RDF", "rdf:Description",
            "dc:title", "rdf:Alt", "rdf:li", "dc:subject", "rdf:Bag", "文本",
        ):
            self.assertIn(label, labels)

        flat = flatten(detail["nodes"])
        self.assertEqual(flat["@xmlns:x"], "adobe:ns:meta/")
        self.assertEqual(flat["@xml:lang"], "x-default")
        self.assertIn("Hello XMP", [n["value"] for n in _descendants(detail["nodes"])])
        self.assertIn("beta", [n["value"] for n in _descendants(detail["nodes"])])
        # xpacket 处理指令首尾各一条，不进入展示树
        self.assertNotIn("处理指令", labels)

    def test_xmp_values_are_clipped(self):
        long_text = "x" * (meta_detail.VALUE_MAX_CHARS + 100)
        packet = (
            b"<root><item>" + long_text.encode("ascii") + b"</item></root>"
        )
        detail = meta_detail.build_detail(700, "XMP", packet)
        text_nodes = [n for n in _descendants(detail["nodes"]) if n["label"] == "文本"]
        self.assertTrue(text_nodes)
        self.assertLessEqual(len(text_nodes[0]["value"]), meta_detail.VALUE_MAX_CHARS + 40)
        self.assertIn("已截断", text_nodes[0]["value"])

    def test_node_budget_limits_volume(self):
        items = b"".join(
            b"<prop%d>value-%d</prop%d>" % (i, i, i) for i in range(400)
        )
        packet = b"<root>" + items + b"</root>"
        detail = meta_detail.build_detail(700, "XMLPacket", packet)
        self.assertLessEqual(count_nodes(detail["nodes"]), meta_detail.MAX_NODES)
        self.assertIn("仅显示前", detail["note"])

    def test_malformed_xmp_does_not_raise(self):
        for payload in (
            b"",
            b"\x00\x01\x02 not xml",
            b'<xmpmeta><rdf:RDF><rdf:Description rdf:about="">',
            b"<root><unclosed></root>",
        ):
            with self.subTest(payload=payload[:20]):
                detail = meta_detail.build_detail(700, "XMLPacket", payload)
                # 空输入返回 None，其余至少能给出文本/原始字节，不抛异常
                if payload:
                    self.assertIsNotNone(detail)
                    self.assertEqual(detail["kind"], "xmp")


def _descendants(nodes: list[dict]) -> list[dict]:
    result: list[dict] = []
    for node in nodes:
        result.append(node)
        result.extend(_descendants(node.get("children") or []))
    return result


class IccDetailTest(unittest.TestCase):
    def test_header_fields_and_tag_table(self):
        raw = build_icc()
        detail = meta_detail.build_detail(34675, "InterColorProfile", raw)

        self.assertIsNotNone(detail)
        self.assertEqual(detail["kind"], "icc")
        flat = flatten(detail["nodes"])
        self.assertEqual(flat["Profile 大小"], f"{len(raw):,} 字节")
        self.assertEqual(flat["版本"], "4.3.0")
        self.assertIn("mntr", flat["设备类别"])
        self.assertIn("显示器", flat["设备类别"])
        self.assertEqual(flat["色彩空间"], "RGB")
        self.assertEqual(flat["PCS"], "XYZ")
        self.assertIn("感知", flat["渲染意图"])
        self.assertEqual(flat["创建者"], "lcms")
        self.assertIn("X=0.9642", flat["白点（illuminant）"])
        self.assertIn("x=0.3457", flat["白点（illuminant）"])
        self.assertEqual(flat["Gamma"], "2.20（rTRC）")
        self.assertIn("媒体白点", "".join(flat))

        labels = find_labels(detail["nodes"])
        self.assertIn("desc（描述） · desc", labels)
        self.assertIn("chad（色适应矩阵） · sf32", labels)
        self.assertEqual(flat["desc（描述） · desc"], "Test profile")

    def test_curve_and_matrix_give_numeric_summary(self):
        detail = meta_detail.build_detail(34675, "InterColorProfile", build_icc())
        flat = flatten(detail["nodes"])
        self.assertEqual(flat["rTRC（红通道曲线） · curv"], "gamma = 2.20")
        matrix = flat["chad（色适应矩阵） · sf32"]
        self.assertIn("1.0000", matrix)
        self.assertIn("3×3", matrix)
        # 矩阵压成单行文本，不再有「第 N 行」子节点
        self.assertNotIn("第 1 行", flat)
        # ICC 是平铺的两列表格，没有嵌套子节点
        self.assertTrue(all(not node.get("children") for node in detail["nodes"]))

    def test_out_of_range_tag_data_is_reported(self):
        raw = bytearray(build_icc())
        # tag 表第一个条目的数据偏移（128 + 4 + 4）改到文件之外
        struct.pack_into(">I", raw, 128 + 8, len(raw) + 4096)
        detail = meta_detail.build_detail(34675, "InterColorProfile", bytes(raw))
        node = next(
            node
            for node in _descendants(detail["nodes"])
            if node["label"].startswith("desc（描述）")
        )
        self.assertIn("越界", node["value"])

    def test_truncated_or_invalid_profile_degrades(self):
        self.assertIsNone(meta_detail.build_detail(34675, "InterColorProfile", b""))
        self.assertIsNone(
            meta_detail.build_detail(34675, "InterColorProfile", build_icc()[:100])
        )
        broken = bytearray(build_icc())
        broken[36:40] = b"xxxx"
        self.assertIsNone(
            meta_detail.build_detail(34675, "InterColorProfile", bytes(broken))
        )

    def test_volume_limited_by_node_budget(self):
        detail = meta_detail.build_detail(34675, "InterColorProfile", build_icc(300))
        self.assertLessEqual(count_nodes(detail["nodes"]), meta_detail.MAX_NODES)
        self.assertIn("仅显示前", detail["note"])
        for node in _descendants(detail["nodes"]):
            self.assertLessEqual(
                len(node["value"]), meta_detail.VALUE_MAX_CHARS + 40
            )


class MakerNoteTest(unittest.TestCase):
    def test_nikon_type3_expands_ifd(self):
        detail = meta_detail.build_detail(37500, "MakerNote", nikon_maker_note())
        self.assertIsNotNone(detail)
        self.assertEqual(detail["kind"], "makernote")
        flat = flatten(detail["nodes"])
        self.assertEqual(flat["厂商"], "Nikon")
        self.assertIn("内嵌 TIFF 头", flat["布局"])
        self.assertEqual(flat["0x0001 Version"], "NIKON D850")
        self.assertEqual(flat["0x0002 ISO"], "100")

    def test_little_endian_nikon(self):
        detail = meta_detail.build_detail(37500, "MakerNote", nikon_maker_note("<"))
        flat = flatten(detail["nodes"])
        self.assertIn("小端", flat["布局"])
        self.assertEqual(flat["0x0001 Version"], "NIKON D850")

    def test_apple_signature_detected(self):
        # Apple 头 10 字节 + 4 字节版本，之后是小端 IFD（偏移相对 MakerNote 起点）
        raw = b"Apple iOS\x00" + b"\x00\x01\x00\x00"
        raw += struct.pack("<H", 1)
        raw += struct.pack("<HHI", 0x0003, 4, 1) + struct.pack("<I", 1234)
        raw += struct.pack("<I", 0)
        detail = meta_detail.build_detail(37500, "MakerNote", raw)
        flat = flatten(detail["nodes"])
        self.assertEqual(flat["厂商"], "Apple")
        self.assertEqual(flat["0x0003 运行时长"], "1234")

    def test_canon_bare_ifd_needs_make_hint(self):
        bare = struct.pack("<H", 1) + struct.pack("<HHI", 0x0009, 2, 4)
        bare += b"ABCD" + struct.pack("<I", 0)
        no_hint = meta_detail.build_detail(37500, "MakerNote", bare)
        self.assertEqual(flatten(no_hint["nodes"])["厂商猜测"], "未知")
        self.assertNotIn("0x0009 机主名称", flatten(no_hint["nodes"]))

        with_hint = meta_detail.build_detail(37500, "MakerNote", bare, "Canon")
        flat = flatten(with_hint["nodes"])
        self.assertEqual(flat["厂商"], "Canon")
        self.assertEqual(flat["0x0009 机主名称"], "ABCD")
        self.assertIn("裸 IFD", with_hint["note"])

    def test_unknown_payload_keeps_vendor_guess_only(self):
        raw = bytes(range(48))
        detail = meta_detail.build_detail(37500, "MakerNote", raw)
        labels = find_labels(detail["nodes"])
        self.assertIn("厂商猜测", labels)
        self.assertIn("说明", labels)
        # 未识别时不做结构解析、不附原始字节：不出现 IFD 标签或原始字节节点
        self.assertFalse([label for label in labels if label.startswith("0x")])
        self.assertNotIn("原始字节", labels)

    def test_truncated_payload_does_not_raise(self):
        sample = nikon_maker_note()
        for cut in (4, 10, 14, 18, 24, 30):
            with self.subTest(cut=cut):
                detail = meta_detail.build_detail(37500, "MakerNote", sample[:cut])
                self.assertIsNotNone(detail)
                # 厂商标识不完整时只能给出「未知」，其余情况仍能认出 Nikon
                expected = "未知" if cut < 10 else "Nikon"
                dumped = str(detail)
                self.assertIn(expected, dumped)

    def test_no_raw_bytes_node_and_values_clipped(self):
        raw = b"Nikon\x00\x02\x10\x00\x00" + b"\x00" * 4096
        detail = meta_detail.build_detail(37500, "MakerNote", raw)
        labels = find_labels(detail["nodes"])
        self.assertNotIn("原始字节", labels)
        for node in _descendants(detail["nodes"]):
            self.assertLessEqual(len(node["value"]), meta_detail.VALUE_MAX_CHARS + 40)


class ServiceIntegrationTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(stats_service, "increment_analyzed_files")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _jpeg_with_tags(self) -> bytes:
        image = Image.new("RGB", (8, 8), (10, 20, 30))
        exif = Image.Exif()
        exif[700] = XMP_SAMPLE
        exif[37500] = nikon_maker_note()
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", exif=exif, icc_profile=build_icc())
        return buffer.getvalue()

    def test_extract_exif_returns_details(self):
        path = conftest.TMP_DIR / "meta-detail.jpg"
        path.write_bytes(self._jpeg_with_tags())
        self.addCleanup(path.unlink, True)

        entries = {entry["tag_id"]: entry for entry in image_service.extract_exif(path)}
        self.assertIn(700, entries)
        self.assertIn(34675, entries)
        self.assertIn(37500, entries)
        self.assertEqual(entries[700]["detail"]["kind"], "xmp")
        self.assertEqual(entries[34675]["detail"]["kind"], "icc")
        self.assertEqual(entries[37500]["detail"]["kind"], "makernote")
        # 可展开属性的值列只显示字节数（如「1.2 KB」），不再塞截断内容
        for tag_id in (700, 34675, 37500):
            self.assertRegex(entries[tag_id]["value"], r"^(\d+ B|\d+(\.\d+)? [KM]B)$")
        self.assertNotIn("原始字节", str(entries[700]["detail"]))

    def test_detail_failure_falls_back_to_raw_bytes(self):
        path = conftest.TMP_DIR / "meta-detail-fallback.jpg"
        path.write_bytes(self._jpeg_with_tags())
        self.addCleanup(path.unlink, True)

        # 解析入口自身抛错时，该属性只降级为原始字节，其他属性照常返回
        with mock.patch.object(
            meta_detail, "build_detail", side_effect=RuntimeError("boom")
        ):
            entries = image_service.extract_exif(path)

        xmp = [entry for entry in entries if entry["tag_id"] == 700][0]
        self.assertNotIn("detail", xmp)
        self.assertTrue(xmp["value"].startswith("3c 3f 78 70"))

    def test_exif_api_exposes_detail(self):
        from fastapi.testclient import TestClient

        from app.main import app
        from app.services import file_service

        def cleanup() -> None:
            for entry in list(file_service._file_registry.values()):
                entry["path"].unlink(missing_ok=True)
            file_service._file_registry.clear()

        client = TestClient(app)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        self.addCleanup(cleanup)

        response = client.post(
            "/api/file/upload",
            files={"file": ("detail.jpg", self._jpeg_with_tags(), "image/jpeg")},
        )
        self.assertEqual(response.status_code, 200)
        file_id = response.json()["id"]

        resp = client.get(f"/api/file/{file_id}/exif")
        self.assertEqual(resp.status_code, 200)
        entries = resp.json()["entries"]
        kinds = {
            entry.get("detail", {}).get("kind")
            for entry in entries
            if entry.get("detail")
        }
        self.assertEqual(kinds, {"xmp", "icc", "makernote"})


if __name__ == "__main__":
    unittest.main()
