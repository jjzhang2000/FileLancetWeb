"""AI / CDR 惰性结构适配器测试：容器识别、节点层级、与 PDF 的区分及容错。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import re
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.services import analysis_service, file_service  # noqa: E402
from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import ai, cdr  # noqa: E402

CONTENT = b"BT /F1 12 Tf 72 720 Td (Illustrator art) Tj ET"
PRIVATE_DATA = b"%AI24_PrivateData\x00\x01\x02binary-pgf-payload" * 4
INFO = (
    b"<< /Title (logo.ai) /Creator (Adobe Illustrator 24.0) "
    b"/Producer (Adobe PDF library 15.0) >>"
)


def sample_ai_pdf_objects() -> list[bytes]:
    """catalog(1) / pages(2) / page(3) / content(4) / 私有数据流(5) / Info(6)。"""
    return [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(CONTENT), CONTENT),
        (
            b"<< /Length %d /AIPrivateData 1 >>\nstream\n%s\nendstream"
            % (len(PRIVATE_DATA), PRIVATE_DATA)
        ),
        INFO,
    ]


def build_pdf(objects: list[bytes], trailer_extra: bytes = b" /Info 6 0 R") -> bytes:
    """经典 xref 表 + trailer 的最小 PDF（与 PDF 适配器的测试同构）。"""
    out = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % index + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        trailer_extra,
        xref,
    )
    return bytes(out)


def sample_ai_pdf() -> bytes:
    return build_pdf(sample_ai_pdf_objects())


PS_AI = (
    b"%!PS-Adobe-3.0\n"
    b"%%Creator: Adobe Illustrator(R) 8.0\n"
    b"%%Title: logo.ai\n"
    b"%%BoundingBox: 0 0 612 792\n"
    b"%%Pages: 1\n"
    b"%%EndComments\n"
    b"%%Page: 1 1\n"
    b"0 0 moveto\n"
    b"showpage\n"
    b"%%EOF\n"
)


def riff_chunk(tag: bytes, payload: bytes) -> bytes:
    return tag + struct.pack("<I", len(payload)) + payload


def sample_cdr(version_chunk: bytes | None = None) -> bytes:
    """RIFF 容器：vrsn(900) + doc + LIST page → obj。"""
    vrsn = version_chunk or riff_chunk(b"vrsn", struct.pack("<H", 900))
    doc = riff_chunk(b"doc ", b"\x01\x00\x00\x00" + b"\x00" * 8)
    obj = riff_chunk(b"obj ", b"\x02\x00\x00\x00" + bytes(range(8)))
    body = vrsn + doc + riff_chunk(b"LIST", b"page" + obj)
    return b"RIFF" + struct.pack("<I", len(body)) + b"CDR9" + body


class _TempCase(unittest.TestCase):
    """测试文件固定落在 .tmp/tmp/ai-cdr-tests，按用例分目录复用。"""

    def setUp(self):
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", self.id())
        self.dir = conftest.TMP_DIR / "ai-cdr-tests" / name
        self.dir.mkdir(parents=True, exist_ok=True)

    def write(self, content: bytes, name: str) -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )


class AiPdfCompatibleTest(_TempCase):
    """PDF 兼容的 AI：AI 专属子项在前，PDF 结构全部复用 PDF 适配器。"""

    def build(self, content: bytes, **kwargs):
        return ai.build_result(self.write(content, "logo.ai"), **kwargs)

    def test_root_layers(self):
        content = sample_ai_pdf()
        result = self.build(content)

        self.assertEqual(result.format, "ai")
        self.assertEqual(
            self.labels(result.root.children),
            [
                "Signature",
                "AI 私有数据",
                "文档信息",
                "交叉引用表 #1",
                "Trailer",
                "对象",
                "对象流",
                "页面树",
                "加密",
                "文件尾",
            ],
        )
        self.assertEqual(result.root.label, "AI")
        self.assertIn("PDF 兼容", result.root.description)
        self.assertIn("共 1 页", result.root.description)
        self.assertIn("%PDF-1.5", result.root.children[0].description)
        self.assertIn("AIPrivateData", result.root.children[1].description)
        self.assertIn("Illustrator", result.root.children[2].description)
        self.assertIn("共 1 页", result.root.children[7].description)
        self.assertEqual(result.total_size, len(content))

    def test_info_fields_delegate_to_pdf_adapter(self):
        info = self.build(sample_ai_pdf(), pointer="/2")
        self.assertEqual(
            self.labels(info.root.children), ["Title", "Creator", "Producer"]
        )

    def test_page_tree_and_objects(self):
        pages = self.build(sample_ai_pdf(), pointer="/7")
        self.assertEqual(self.labels(pages.root.children), ["Page"])
        self.assertIn("612 × 792 pt", pages.root.children[0].description)

        objects = self.build(sample_ai_pdf(), pointer="/5", limit=2)
        self.assertEqual(self.labels(objects.root.children), ["1 0 obj", "2 0 obj"])
        self.assertTrue(objects.has_more)

    def test_paging_and_private_leaf(self):
        first = self.build(sample_ai_pdf(), limit=3)
        self.assertEqual(len(first.root.children), 3)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 3)

        private = self.build(sample_ai_pdf(), pointer="/1")
        self.assertEqual(private.root.children, [])
        self.assertEqual(private.root.label, "AI 私有数据")

    def test_stream_node_view(self):
        """PDF 流的数据节点沿用节点框：AI 文件里的内容流可按需预览。"""
        path = self.write(sample_ai_pdf(), "logo.ai")
        info = node_view.node_info(ai.build_result, path, "/5/3/1")
        self.assertEqual(info["name"], "content.txt")
        self.assertEqual(info["preview"]["kind"], "text")
        preview = node_view.node_preview(ai.build_result, path, "/5/3/1")
        self.assertIn("Illustrator art", preview["text"])

    def test_plain_pdf_renamed_ai_is_readable(self):
        """普通 PDF 改名成 .ai：仍按 AI 解析，但私有数据节点给出可读说明。"""
        plain = build_pdf(sample_ai_pdf_objects()[:4], trailer_extra=b"")
        result = self.build(plain)
        self.assertIn("未找到 /AIPrivateData 标记", result.root.children[1].description)

    def test_not_ai_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"")
        with self.assertRaises(LazyStructureError):
            self.build(b"<html><body>not an illustrator file</body></html>" * 4)


class AiPostScriptTest(_TempCase):
    """PostScript 版 AI：DSC 注释、页面标记、正文数据与文件尾。"""

    def build(self, content: bytes, **kwargs):
        return ai.build_result(self.write(content, "legacy.ai"), **kwargs)

    def test_root_layers(self):
        result = self.build(PS_AI)
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "DSC 注释", "页面标记", "PostScript 数据", "文件尾"],
        )
        self.assertIn("PostScript 版", result.root.description)
        self.assertIn("Adobe Illustrator(R) 8.0", result.root.description)
        self.assertIn("%!PS-Adobe-3.0", result.root.children[0].description)
        self.assertIn("6 条头注释", result.root.children[1].description)
        self.assertIn("1 个 %%Page 标记", result.root.children[2].description)

    def test_dsc_comments(self):
        dsc = self.build(PS_AI, pointer="/1")
        labels = self.labels(dsc.root.children)
        self.assertIn("文件头", labels)
        self.assertIn("Creator", labels)
        creator = dsc.root.children[labels.index("Creator")]
        self.assertIn("Adobe Illustrator", creator.description)

    def test_pages_and_body(self):
        pages = self.build(PS_AI, pointer="/2")
        self.assertEqual(self.labels(pages.root.children), ["Page 1"])
        self.assertIn("%%Page: 1 1", pages.root.children[0].description)

        body = self.build(PS_AI, pointer="/3")
        self.assertEqual(body.root.children, [])
        meta = body.root.extra["tree_data"]
        self.assertEqual(meta["preview"], "text")
        self.assertGreater(body.root.length, 0)


class CdrStructureTest(_TempCase):
    """CDR：RIFF 头、版本块与 LIST 记录展开。"""

    def build(self, content: bytes, **kwargs):
        return cdr.build_result(self.write(content, "draw.cdr"), **kwargs)

    def test_root_layers(self):
        content = sample_cdr()
        result = self.build(content)

        self.assertEqual(result.format, "cdr")
        self.assertEqual(
            self.labels(result.root.children),
            ["File Header", "vrsn", "doc", "LIST page"],
        )
        self.assertEqual(result.root.label, "CDR")
        self.assertIn("CorelDRAW 9.0", result.root.description)
        self.assertIn("3 个顶层记录块", result.root.description)
        version = result.root.children[1]
        self.assertIn("CorelDRAW 9.0", version.description)
        self.assertIn("vrsn", version.description)

    def test_header_fields(self):
        header = self.build(sample_cdr(), pointer="/0")
        self.assertEqual(
            self.labels(header.root.children),
            ["Signature", "声明长度", "表单类型"],
        )
        self.assertIn("CDR9", header.root.children[2].description)
        self.assertIn("CorelDRAW 9.0", header.root.children[2].description)

    def test_list_expand_and_data_node(self):
        listed = self.build(sample_cdr(), pointer="/3")
        self.assertEqual(self.labels(listed.root.children), ["obj"])
        obj = listed.root.children[0]
        self.assertIn("tree_data", obj.extra)

        empty = self.build(sample_cdr(), pointer="/3/0")
        self.assertEqual(empty.root.children, [])

    def test_paging(self):
        first = self.build(sample_cdr(), limit=2)
        self.assertEqual(len(first.root.children), 2)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 2)

    def test_version_from_form_type_only(self):
        body = riff_chunk(b"doc ", b"\x00" * 8)
        content = b"RIFF" + struct.pack("<I", len(body)) + b"CDRA" + body
        result = self.build(content)
        self.assertIn("CorelDRAW 10.0", result.root.description)
        self.assertEqual(self.labels(result.root.children), ["File Header", "doc"])

    def test_fver_version_chunk(self):
        payload = b"\x00" * 13 + bytes([0, 16]) + b"\x00"
        result = self.build(sample_cdr(riff_chunk(b"fver", payload)))
        self.assertIn("CorelDRAW X6", result.root.description)

    def test_not_cdr_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"")
        with self.assertRaises(LazyStructureError):
            self.build(b"not a riff container at all")

        wave = b"RIFF" + struct.pack("<I", 4) + b"WAVE" + b"fmt " + b"\x00" * 4
        with self.assertRaises(LazyStructureError):
            self.build(wave)


class AiCdrRegistryTest(_TempCase):
    """注册表与分析结果：AI/CDR 不与 PDF/EPS 误判，预览能力按形态放行。"""

    def test_ai_pdf_compatible_is_ai(self):
        spec = registry.match("logo.ai", "application/postscript", "application/pdf")
        self.assertEqual(spec.id, "ai")
        self.assertIsNotNone(spec.paged_builder)

    def test_pdf_still_pdf(self):
        self.assertEqual(
            registry.match("book.pdf", "application/pdf", "application/pdf").id, "pdf"
        )

    def test_postscript_ai_is_ai_but_eps_is_not(self):
        self.assertEqual(
            registry.match("legacy.ai", "application/postscript", "application/postscript").id,
            "ai",
        )
        # 普通 EPS / PS 不应因为共用 PostScript 文件头被当成 AI
        self.assertEqual(
            registry.match("logo.eps", "application/postscript", "application/postscript").id,
            "binary",
        )

    def test_cdr_registry(self):
        spec = registry.match("draw.cdr", "application/octet-stream", None)
        self.assertEqual(spec.id, "cdr")
        self.assertIsNotNone(spec.paged_builder)

    def test_ai_pdf_preview(self):
        result = self.analyze(sample_ai_pdf(), "logo.ai")
        self.assertEqual(result.format, "ai")
        self.assertEqual(result.preview, "pdf")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.structure_kind.value, "tree")

    def test_ai_postscript_has_no_preview(self):
        result = self.analyze(PS_AI, "legacy.ai")
        self.assertEqual(result.format, "ai")
        self.assertIsNone(result.preview)
        self.assertTrue(result.structure_available)

    def test_cdr_analysis(self):
        result = self.analyze(sample_cdr(), "draw.cdr")
        self.assertEqual(result.format, "cdr")
        self.assertEqual(result.format_label, "CDR 矢量图")
        self.assertIsNone(result.preview)
        self.assertTrue(result.structure_available)


if __name__ == "__main__":
    unittest.main()
