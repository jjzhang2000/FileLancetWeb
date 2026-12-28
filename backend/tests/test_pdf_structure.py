"""PDF 惰性结构适配器测试：xref / 对象 / 页面树 / 对象流与容错。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import re
import sys
import time
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.services import analysis_service, file_service  # noqa: E402
from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import pdf  # noqa: E402

CONTENT = b"BT /F1 12 Tf 72 720 Td (Hello PDF) Tj ET"
METADATA = (
    b'<?xpacket begin="\xef\xbb\xbf"?>'
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
    b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"></rdf:RDF>'
    b"</x:xmpmeta><?xpacket end=\"w\"?>"
)

ROOT_LABELS = [
    "Signature",
    "交叉引用表 #1",
    "Trailer",
    "对象",
    "对象流",
    "页面树",
    "加密",
    "文件尾",
]


def sample_objects(pages: int = 2) -> list[bytes]:
    """catalog(1) / pages(2) / page(3..) / content / metadata。"""
    first_page = 3
    kids = " ".join(f"{first_page + index} 0 R" for index in range(pages))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /Metadata %d 0 R >>" % (first_page + pages + 1),
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids.encode(), pages),
    ]
    for _ in range(pages):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R >>"
            % (first_page + pages)
        )
    objects.append(
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(CONTENT), CONTENT)
    )
    packed = zlib.compress(METADATA)
    objects.append(
        b"<< /Type /Metadata /Subtype /XML /Length %d /Filter /FlateDecode >>"
        b"\nstream\n%s\nendstream" % (len(packed), packed)
    )
    return objects


def build_pdf(
    objects: list[bytes],
    root: int = 1,
    trailer_extra: bytes = b"",
    header: bytes = b"%PDF-1.7",
) -> bytes:
    """经典 xref 表 + trailer 的最小 PDF。"""
    out = bytearray(header + b"\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % index + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        root,
        trailer_extra,
        xref,
    )
    return bytes(out)


def sample_pdf(pages: int = 2) -> bytes:
    return build_pdf(sample_objects(pages))


def xref_stream_pdf() -> bytes:
    """对象 3 压缩在 ObjStm 5 里，交叉引用表本身是 xref 流（对象 6）。"""
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] >>"
    header = b"3 0 "
    payload = header + page
    packed = zlib.compress(payload)

    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}

    def write(num: int, body: bytes) -> None:
        offsets[num] = len(out)
        out.extend(b"%d 0 obj\n" % num + body + b"\nendobj\n")

    write(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    write(2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    write(
        4,
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(CONTENT), CONTENT),
    )
    write(
        5,
        b"<< /Type /ObjStm /N 1 /First %d /Length %d /Filter /FlateDecode >>"
        b"\nstream\n%s\nendstream" % (len(header), len(packed), packed),
    )

    xref_offset = len(out)
    offsets[6] = xref_offset
    records: list[bytes] = [
        bytes([0]) + (0).to_bytes(4, "big") + (65535).to_bytes(2, "big"),
        bytes([1]) + offsets[1].to_bytes(4, "big") + (0).to_bytes(2, "big"),
        bytes([1]) + offsets[2].to_bytes(4, "big") + (0).to_bytes(2, "big"),
        bytes([2]) + (5).to_bytes(4, "big") + (0).to_bytes(2, "big"),
        bytes([1]) + offsets[4].to_bytes(4, "big") + (0).to_bytes(2, "big"),
        bytes([1]) + offsets[5].to_bytes(4, "big") + (0).to_bytes(2, "big"),
        bytes([1]) + offsets[6].to_bytes(4, "big") + (0).to_bytes(2, "big"),
    ]
    compressed = zlib.compress(b"".join(records))
    out.extend(
        b"6 0 obj\n<< /Type /XRef /Size 7 /W [1 4 2] /Index [0 7] "
        b"/Root 1 0 R /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream\nendobj\n"
        % (len(compressed), compressed)
    )
    out.extend(b"startxref\n%d\n%%%%EOF\n" % xref_offset)
    return bytes(out)


def encrypted_pdf() -> bytes:
    objects = sample_objects(1) + [b"<< /Filter /Standard /V 2 /R 3 >>"]
    return build_pdf(objects, trailer_extra=b" /Encrypt %d 0 R" % (len(objects)))


def large_pdf_bytes(count: int = 5000) -> bytes:
    """大量普通对象：验证首屏与对象分页都不做全量解析。"""
    objects = sample_objects(1)
    for index in range(count):
        objects.append(b"<< /Dummy %d /Note (payload-%d) >>" % (index, index))
    return build_pdf(objects)


class _TempCase(unittest.TestCase):
    """测试文件固定落在 .tmp/tmp/pdf-tests，按用例分目录复用（不逐次删目录）。"""

    def setUp(self):
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", self.id())
        self.dir = conftest.TMP_DIR / "pdf-tests" / name
        self.dir.mkdir(parents=True, exist_ok=True)

    def write(self, content: bytes, name: str = "sample.pdf") -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def build(self, content: bytes, **kwargs):
        return pdf.build_result(self.write(content), **kwargs)

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]


class PdfRootTest(_TempCase):
    """根层顺序、xref、trailer、对象与页面树。"""

    def test_root_layers(self):
        content = sample_pdf()
        result = self.build(content)

        self.assertEqual(result.format, "pdf")
        self.assertEqual(self.labels(result.root.children), ROOT_LABELS)
        self.assertIn("%PDF-1.7", result.root.children[0].description)
        self.assertIn("经典 xref 表", result.root.children[1].description)
        self.assertIn("/Root 1 0 R", result.root.children[2].description)
        self.assertIn("6 个间接对象", result.root.children[3].description)
        self.assertIn("没有对象流", result.root.children[4].description)
        self.assertIn("共 2 页", result.root.children[5].description)
        self.assertIn("未加密", result.root.children[6].description)
        self.assertIn("%%EOF", result.root.children[7].description)
        self.assertEqual(result.total_size, len(content))

    def test_xref_rows_paging(self):
        content = sample_pdf()
        first = self.build(content, pointer="/1", limit=3)
        self.assertEqual(len(first.root.children), 3)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 3)
        self.assertIn("使用中", first.root.children[1].description)

        second = self.build(content, pointer="/1", offset=3, limit=10)
        self.assertEqual(len(second.root.children), 4)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[0].extra["tree_path"], "/1/3")

    def test_objects_paging(self):
        result = self.build(sample_pdf(), pointer="/3", limit=2)
        self.assertEqual(self.labels(result.root.children), ["1 0 obj", "2 0 obj"])
        self.assertTrue(result.has_more)
        rest = self.build(sample_pdf(), pointer="/3", offset=4, limit=10)
        self.assertEqual(self.labels(rest.root.children), ["5 0 obj", "6 0 obj"])

    def test_object_dict_and_stream(self):
        result = self.build(sample_pdf(), pointer="/3/5")
        labels = self.labels(result.root.children)
        self.assertEqual(labels[:2], ["Type", "Subtype"])
        self.assertEqual(labels[-1], "流数据")
        stream = result.root.children[-1]
        self.assertIn("tree_data", stream.extra)
        meta = stream.extra["tree_data"]
        self.assertEqual(meta["name"], "metadata.xml")
        self.assertEqual(meta["pdf_stream"]["decode"], "flate")
        self.assertFalse(meta["encrypted"])

    def test_page_tree_and_media_box(self):
        result = self.build(sample_pdf(), pointer="/5")
        self.assertEqual(self.labels(result.root.children), ["Page", "Page"])
        self.assertIn("612 × 792 pt", result.root.children[0].description)
        page = self.build(sample_pdf(), pointer="/5/0")
        labels = self.labels(page.root.children)
        self.assertIn("MediaBox", labels)
        self.assertIn("Contents", labels)

    def test_stream_preview_and_structure_via_node_view(self):
        path = self.write(sample_pdf())
        # 对象 6（元数据）的流数据节点：/3/5 的第 5 项（下标 4）
        info = node_view.node_info(pdf.build_result, path, "/3/5/4")
        self.assertEqual(info["preview"]["kind"], "text")
        self.assertEqual(info["preview"]["mime"], "application/xml")
        self.assertEqual(info["structure"]["format"], "xml")

        preview = node_view.node_preview(pdf.build_result, path, "/3/5/4")
        self.assertIn("<x:xmpmeta", preview["text"])

        structure = node_view.node_structure(pdf.build_result, path, "/3/5/4", "", 0, 5, False)
        self.assertEqual(structure.format, "xml")

    def test_content_stream_preview(self):
        path = self.write(sample_pdf())
        # 对象 5（内容流）：/3/4 的第 2 项（下标 1）
        info = node_view.node_info(pdf.build_result, path, "/3/4/1")
        self.assertEqual(info["name"], "content.txt")
        self.assertEqual(info["preview"]["kind"], "text")
        self.assertIsNone(info["structure"])
        preview = node_view.node_preview(pdf.build_result, path, "/3/4/1")
        self.assertIn("Hello PDF", preview["text"])


class PdfXrefStreamTest(_TempCase):
    """xref 流 + 对象流：对象 3 只存在于 ObjStm 里。"""

    def test_xref_stream_and_objstm(self):
        content = xref_stream_pdf()
        result = self.build(content)
        self.assertIn("xref 流", result.root.children[1].description)
        self.assertIn("1 个对象流", result.root.children[4].description)
        self.assertIn("共 1 页", result.root.children[5].description)

        objstm = self.build(content, pointer="/4")
        self.assertEqual(self.labels(objstm.root.children), ["对象流 5"])
        inner = self.build(content, pointer="/4/0")
        self.assertEqual(self.labels(inner.root.children), ["3 obj"])
        self.assertIn("3 个字段", inner.root.children[0].description)

    def test_xref_stream_rows(self):
        rows = self.build(xref_stream_pdf(), pointer="/1", limit=10)
        labels = self.labels(rows.root.children)
        self.assertEqual(labels[3], "3")
        self.assertIn("压缩对象", rows.root.children[3].description)


class PdfFaultToleranceTest(_TempCase):
    """加密、截断、xref 损坏：只给可读说明，不抛原生异常。"""

    def test_encrypted(self):
        content = encrypted_pdf()
        result = self.build(content)
        self.assertIn("已加密", result.root.children[6].description)
        self.assertIn("/Standard", result.root.children[6].description)
        # 流数据节点标记加密，节点框给出可读说明（元数据对象 5 → /3/4/4）
        path = self.write(content)
        info = node_view.node_info(pdf.build_result, path, "/3/4/4")
        self.assertIn("加密", info["note"])
        self.assertIsNone(info["preview"])
        with self.assertRaises(LazyStructureError):
            node_view.node_preview(pdf.build_result, path, "/3/4/4")

    def test_truncated(self):
        content = sample_pdf()
        # 截掉文件尾与交叉引用表，只保留前半段对象
        truncated = content[: len(content) // 2]
        result = self.build(truncated)
        self.assertEqual(len(result.root.children), 8)
        self.assertIn("扫描", result.root.children[3].description)
        # 页面树可能因对象缺失而降级，但不能抛异常
        self.assertIsInstance(result.root.children[5].description, str)

    def test_broken_startxref_scans_objects(self):
        content = re.sub(rb"startxref\n\d+", b"startxref\n999999999", sample_pdf())
        result = self.build(content)
        self.assertIn("未找到", result.root.children[1].description)
        self.assertIn("扫描", result.root.children[3].description)
        objects = self.build(content, pointer="/3", limit=10)
        self.assertEqual(len(objects.root.children), 6)

    def test_empty_and_not_pdf_raise(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"")
        with self.assertRaises(LazyStructureError):
            self.build(b"this is plain text, not a pdf" * 4)

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_pdf(), pointer="/3/99")

    def test_value_request_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_pdf(), pointer="/5", want_value=True)


class PdfRegistryTest(_TempCase):
    """注册表：内容检测优先、扩展名降级。"""

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )

    def test_valid_pdf_has_pdf_preview(self):
        result = self.analyze(sample_pdf(), "book.pdf")
        self.assertEqual(result.format, "pdf")
        self.assertEqual(result.preview, "pdf")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.structure_kind.value, "tree")

    def test_pdf_content_with_text_extension_still_pdf(self):
        result = self.analyze(sample_pdf(), "renamed.txt")
        self.assertEqual(result.format, "pdf")
        self.assertEqual(result.preview, "pdf")

    def test_text_named_pdf_falls_back_to_text(self):
        result = self.analyze("这是纯文本，只是名字叫 .pdf".encode("utf-8"), "fake.pdf")
        self.assertEqual(result.format, "text")
        self.assertIsNone(result.preview)
        self.assertFalse(result.structure_available)

    def test_garbage_named_pdf_has_no_structure(self):
        result = self.analyze(b"\x00\x01\x02\x03" * 64, "broken.pdf")
        # 内容检测优先：不是 %PDF 就不给结构，也不会出现 PDF 的预览标签
        self.assertFalse(result.structure_available)
        self.assertIsNone(result.preview)

    def test_registry_priority(self):
        self.assertEqual(
            registry.match("a.pdf", "application/pdf", "application/pdf").id, "pdf"
        )
        self.assertEqual(
            registry.match("a.txt", "text/plain", "application/pdf").id, "pdf"
        )
        self.assertEqual(
            registry.match("a.pdf", "application/pdf", "text/plain").id, "text"
        )


class PdfLargeFileTest(_TempCase):
    """大文件首屏上界：根层不解析全部对象。"""

    def test_large_pdf_first_screen(self):
        path = conftest.ensure_fixture("pdf-5000.pdf", large_pdf_bytes)

        started = time.perf_counter()
        result = pdf.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(self.labels(result.root.children), ROOT_LABELS)
        self.assertIn("经典 xref 表", result.root.children[1].description)
        self.assertIn("5,005 个间接对象", result.root.children[3].description)

        started = time.perf_counter()
        page = pdf.build_result(path, "/3", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(len(page.root.children), 100)
        self.assertTrue(page.has_more)
        self.assertEqual(page.next_offset, 100)


def info_pdf() -> bytes:
    """带 /Info 的 PDF：标题、UTF-16 作者与两个日期串。"""
    objects = sample_objects(1)
    objects.append(
        b"<< /Title (Quarterly report) /Author <FEFF4F5C8005> "
        b"/CreationDate (D:20240102030405+08'00') /ModDate (D:20231231235959Z) >>"
    )
    return build_pdf(objects, trailer_extra=b" /Info %d 0 R" % len(objects))


def rotated_pdf() -> bytes:
    objects = sample_objects(1)
    objects[2] = (
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Rotate 90 "
        b"/Contents 4 0 R >>"
    )
    return build_pdf(objects)


def image_pdf() -> bytes:
    """/Subtype /Image 的 XObject：宽高、色深、颜色空间、Decode 与插值。"""
    objects = sample_objects(1)
    objects.append(
        b"<< /Type /XObject /Subtype /Image /Width 800 /Height 600 "
        b"/BitsPerComponent 8 /ColorSpace /DeviceRGB "
        b"/Decode [1 0 1 0 1 0] /Interpolate true /Length 0 >>\nstream\n\nendstream"
    )
    return build_pdf(objects)


class PdfFieldTest(_TempCase):
    """/Info 字段名与日期、页面 /Rotate、图像 XObject 关键项。"""

    def test_info_fields_are_localized(self):
        result = self.build(info_pdf())
        trailer = result.root.children[2]
        self.assertIn("3 个字段", trailer.description)
        fields = self.build(info_pdf(), pointer="/2").root.children
        info_index = self.labels(fields).index("Info")
        info = self.build(info_pdf(), pointer=f"/2/{info_index}").root
        self.assertIn("文档信息", info.description)
        self.assertIn("4 个字段", info.description)

        names = info.children
        self.assertEqual(
            self.labels(names), ["标题", "作者", "创建时间", "修改时间"]
        )
        by_label = {node.label: node for node in names}
        self.assertEqual(by_label["标题"].description, '"Quarterly report"')
        self.assertEqual(by_label["作者"].description, '"作者"')
        self.assertIn("2024-01-02 03:04:05 +08:00", by_label["创建时间"].description)
        self.assertIn("2023-12-31 23:59:59 UTC", by_label["修改时间"].description)

    def test_info_field_stays_expandable_without_dict(self):
        content = build_pdf(sample_objects(1), trailer_extra=b" /Info 99 0 R")
        fields = self.build(content, pointer="/2").root.children
        info = next(node for node in fields if node.label == "Info")
        self.assertFalse(info.extra["tree_has_children"])

    def test_page_rotate_field(self):
        result = self.build(rotated_pdf(), pointer="/5")
        page = result.root.children[0]
        self.assertIn("MediaBox 612 × 792 pt", page.description)
        self.assertIn("旋转 90°", page.description)
        self.assertIn("旋转后 792 × 612 pt", page.description)

    def test_image_xobject_key_items(self):
        content = image_pdf()
        # 对象号从 1 开始：图像对象是第 6 个，对象列表里下标为 5
        image_index = len(sample_objects(1))
        result = self.build(content, pointer=f"/3/{image_index}")
        fields = result.root.children
        by_key = {node.label: node for node in fields}
        self.assertEqual(by_key["Width"].description, "800 px")
        self.assertEqual(by_key["Height"].description, "600 px")
        self.assertEqual(by_key["BitsPerComponent"].description, "8 位")
        self.assertIn("RGB 三通道", by_key["ColorSpace"].description)
        self.assertIn("反相（1 → 0）", by_key["Decode"].description)
        self.assertIn("启用插值", by_key["Interpolate"].description)
        self.assertEqual(by_key["Decode"].description_en != "", True)


if __name__ == "__main__":
    unittest.main()
