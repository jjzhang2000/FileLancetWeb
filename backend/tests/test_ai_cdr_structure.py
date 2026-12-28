"""AI / CDR 惰性结构适配器测试：容器识别、节点层级、与 PDF 的区分及容错。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import re
import struct
import sys
import unittest
import zlib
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


def cmpr_chunk(
    records: bytes,
    table: list[int],
    *,
    magic: bytes = b"CPng",
    version: tuple[int, int] = (1, 4),
    declared_extra: int = 0,
) -> bytes:
    """cmpr 压缩列表：28 字节头 + zlib 记录流 + zlib 块长度表。"""
    compressed = zlib.compress(records)
    table_raw = b"".join(struct.pack("<I", item) for item in table)
    table_compressed = zlib.compress(table_raw) if table_raw else b""
    payload = (
        b"cmpr"
        + struct.pack("<I", len(compressed) + declared_extra)
        + b"\x00" * 12
        + magic
        + struct.pack("<HH", *version)
        + compressed
        + table_compressed
    )
    return b"LIST" + struct.pack("<I", len(payload)) + payload


def cdr_with_chunk(chunk: bytes) -> bytes:
    """CDR9 容器：vrsn + doc + 指定记录（cmpr 列表固定是第 3 个子项 /3）。"""
    vrsn = riff_chunk(b"vrsn", struct.pack("<H", 900))
    doc = riff_chunk(b"doc ", b"\x01\x00\x00\x00" + b"\x00" * 8)
    body = vrsn + doc + chunk
    return b"RIFF" + struct.pack("<I", len(body)) + b"CDR9" + body


def sample_cmpr(
    *, magic: bytes = b"CPng", declared_extra: int = 0
) -> bytes:
    """压缩列表：LIST bmpt → 两个 bmp 记录，长度字段是块长度表下标。"""
    bmp1 = b"bmp " + struct.pack("<I", 1) + b"A" * 16
    bmp2 = b"bmp " + struct.pack("<I", 2) + b"B" * 32
    inner = b"bmpt" + bmp1 + bmp2
    root = b"LIST" + struct.pack("<I", 0) + inner
    return cdr_with_chunk(
        cmpr_chunk(
            root,
            [len(inner), 16, 32],
            magic=magic,
            declared_extra=declared_extra,
        )
    )


def sample_cmpr_no_table() -> bytes:
    """没有块长度表：记录长度字段就是真实长度（libcdr 的空表分支）。"""
    bmp1 = b"bmp " + struct.pack("<I", 16) + b"A" * 16
    bmp2 = b"bmp " + struct.pack("<I", 32) + b"B" * 32
    inner = b"bmpt" + bmp1 + bmp2
    root = b"LIST" + struct.pack("<I", len(inner)) + inner
    return cdr_with_chunk(cmpr_chunk(root, []))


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
        # 与 PDF 适配器共用 /Info 本地化字段名与日期串换算
        self.assertEqual(
            self.labels(info.root.children), ["标题", "创建程序", "生成程序"]
        )
        self.assertEqual(info.root.children[0].description, '"logo.ai"')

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


class CdrCmprTest(_TempCase):
    """cmpr 压缩列表：按 libcdr 的 zlib + 块长度表解压，节点框按需展开。"""

    def build(self, content: bytes, **kwargs):
        path = self.write(content, "compressed.cdr")
        return path, cdr.build_result(path, **kwargs)

    def node_path(self, tree) -> tuple[int, object]:
        for index, node in enumerate(tree.root.children):
            if "cmpr" in (node.extra.get("tree_data") or {}):
                return index, node
        self.fail("没有找到带 cmpr 标记的压缩列表")

    def test_node_box_decompresses_records(self):
        path, tree = self.build(sample_cmpr())
        index, node = self.node_path(tree)
        self.assertEqual(node.label, "LIST cmpr")
        self.assertIn("zlib（CPng）", node.description)
        self.assertIn("节点框可解压查看记录", node.description)
        meta = node.extra["tree_data"]["cmpr"]
        self.assertEqual(meta["start"], node.offset + 28)

        pointer = f"/{index}"
        info = node_view.node_info(cdr.build_result, path, pointer)
        self.assertIsNone(info["preview"])
        self.assertEqual(info["structure"]["format"], "cdr")
        self.assertIn("Hex 显示压缩后的字节", info["note"])

        listing = node_view.node_structure(cdr.build_result, path, pointer)
        self.assertEqual(self.labels(listing.root.children), ["LIST bmpt"])
        self.assertEqual(listing.root.children[0].offset, node.offset)

        records = node_view.node_structure(
            cdr.build_result, path, pointer, inner="/0"
        )
        self.assertEqual(self.labels(records.root.children), ["bmp", "bmp"])
        # 数据节点从记录数据区开始：记录起点 12 + 8 字节头
        self.assertEqual(records.root.children[0].offset, node.offset + 20)
        self.assertEqual(records.root.children[1].offset, node.offset + 44)
        self.assertIn("16 B", records.root.children[0].description)

    def test_node_box_hex_shows_compressed_bytes(self):
        path, tree = self.build(sample_cmpr())
        index, node = self.node_path(tree)
        page = node_view.node_hex(cdr.build_result, path, f"/{index}", 0, 8)
        self.assertEqual(page["absolute_offset"], node.offset)
        self.assertTrue(page["ascii"].startswith("cmpr"))

    def test_cmpr_without_length_table(self):
        path, tree = self.build(sample_cmpr_no_table())
        index, _node = self.node_path(tree)
        listing = node_view.node_structure(
            cdr.build_result, path, f"/{index}"
        )
        self.assertEqual(self.labels(listing.root.children), ["LIST bmpt"])
        records = node_view.node_structure(
            cdr.build_result, path, f"/{index}", inner="/0"
        )
        self.assertEqual(self.labels(records.root.children), ["bmp", "bmp"])
        self.assertEqual(records.root.children[0].length, 16)

    def test_invalid_header_degrades_in_tree(self):
        path, tree = self.build(sample_cmpr(magic=b"XXXX"))
        node = tree.root.children[3]
        self.assertIn("无法解压", node.description)
        self.assertNotIn("cmpr", node.extra.get("tree_data") or {})
        info = node_view.node_info(cdr.build_result, path, "/3")
        self.assertIsNone(info["structure"])

    def test_declared_length_overrun_degrades(self):
        path, tree = self.build(sample_cmpr(declared_extra=64))
        node = tree.root.children[3]
        self.assertIn("压缩长度越界", node.description)
        self.assertTrue(node.extra["tree_truncated"])
        self.assertNotIn("cmpr", node.extra.get("tree_data") or {})
        self.assertIsNone(
            node_view.node_info(cdr.build_result, path, "/3")["structure"]
        )

    def test_inflate_limit_degrades_to_notice(self):
        records = b"\x00" * (cdr.CMPR_MAX_OUTPUT + 1)
        path, tree = self.build(
            cdr_with_chunk(cmpr_chunk(records, []))
        )
        index, _node = self.node_path(tree)
        result = node_view.node_structure(
            cdr.build_result, path, f"/{index}"
        )
        self.assertEqual(self.labels(result.root.children), ["压缩列表"])
        self.assertIn("超过上限", result.root.children[0].description)
        self.assertTrue(result.root.children[0].extra["tree_truncated"])

    def test_total_limit_degrades_to_notice(self):
        records = b"\x00" * cdr.CMPR_MAX_OUTPUT
        path, tree = self.build(
            cdr_with_chunk(cmpr_chunk(records, [1]))
        )
        index, _node = self.node_path(tree)
        result = node_view.node_structure(
            cdr.build_result, path, f"/{index}"
        )
        self.assertEqual(self.labels(result.root.children), ["压缩列表"])
        self.assertIn("总量上限", result.root.children[0].description)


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


PS_AI_FIELDS = (
    b"%!PS-Adobe-3.0\n"
    b"%%Creator: Adobe Illustrator(R) 8.0\n"
    b"%%CreationDate: Fri Dec 19 10:30:00 2025\n"
    b"%%BoundingBox: 0 0 612 792\n"
    b"%%DocumentProcSets: Adobe_level2_AI5 1.0\n"
    b"%%DocumentFonts: Helvetica, Courier\n"
    b"%%Pages: 1\n"
    b"%%EndComments\n"
    b"%%Page: 1 1\n"
    b"showpage\n"
    b"%%EOF\n"
)


def cdr_ppdt_payload() -> bytes:
    """ppdt（CDR9 / 32 位精度）：2 个点 + 2 个结点。"""
    points = struct.pack("<iiii", 254000, 127000, -254000, 0)
    knots = struct.pack("<II", 1, 2)
    return struct.pack("<H", 2) + b"\x00" * 4 + points + knots


def cdr_font_payload(name: bytes, encoding: int = 0) -> bytes:
    return struct.pack("<HH", 7, encoding) + b"\x00" * 14 + name + b"\x00"


def cdr_v12_font_payload(text: str) -> bytes:
    return (
        struct.pack("<HH", 3, 0)
        + b"\x00" * 14
        + text.encode("utf-16-le")
        + b"\x00\x00"
    )


class AiDscFieldTest(_TempCase):
    """DSC 头注释的值拆字段。"""

    def build(self, content: bytes, **kwargs):
        return ai.build_result(self.write(content, "fields.ai"), **kwargs)

    def dsc(self, label: str, content: bytes = PS_AI_FIELDS):
        root = self.build(content, pointer="/1").root
        labels = self.labels(root.children)
        index = labels.index(label)
        return self.build(content, pointer=f"/1/{index}").root

    def test_bounding_box_fields(self):
        node = self.dsc("BoundingBox")
        self.assertIn("612 × 792 pt", node.description)
        self.assertEqual(
            self.labels(node.children), ["左", "下", "右", "上"]
        )
        self.assertEqual(
            [child.description for child in node.children],
            ["0", "0", "612", "792"],
        )

    def test_creation_date_field(self):
        node = self.dsc("CreationDate")
        self.assertEqual(self.labels(node.children), ["创建日期"])
        self.assertIn("2025-12-19 10:30:00", node.description)

    def test_fonts_and_procsets(self):
        fonts = self.dsc("DocumentFonts")
        self.assertEqual(self.labels(fonts.children), ["字体 1", "字体 2"])
        self.assertEqual(
            [child.description for child in fonts.children],
            ["Helvetica", "Courier"],
        )
        procsets = self.dsc("DocumentProcSets")
        self.assertEqual(self.labels(procsets.children), ["ProcSet 1"])
        self.assertEqual(procsets.children[0].description, "Adobe_level2_AI5 1.0")

    def test_plain_comment_gets_value_field(self):
        node = self.dsc("Creator")
        self.assertEqual(self.labels(node.children), ["值"])
        self.assertIn("Adobe Illustrator", node.children[0].description)


class CdrPayloadTest(_TempCase):
    """ppdt / font / txsm 载荷（按 libcdr 的字段布局）。"""

    def build(self, content: bytes, **kwargs):
        return cdr.build_result(self.write(content, "payload.cdr"), **kwargs)

    def test_ppdt_envelope_points(self):
        content = cdr_with_chunk(riff_chunk(b"ppdt", cdr_ppdt_payload()))
        result = self.build(content)
        self.assertEqual(self.labels(result.root.children)[-1], "ppdt")
        chunk = result.root.children[-1]
        self.assertIn("2 点", chunk.description)
        self.assertIn("16 位精度 ÷1000", chunk.description)

        fields = self.build(content, pointer="/3").root.children
        self.assertEqual(
            self.labels(fields),
            ["点 0 X", "点 0 Y", "点 1 X", "点 1 Y", "结点 0", "结点 1"],
        )
        self.assertEqual(fields[0].description, "1.0000")
        self.assertEqual(fields[1].description, "0.5000")
        self.assertEqual(fields[2].description, "-1.0000")
        self.assertEqual(fields[4].description, "1")

    def test_ppdt_truncated_keeps_bytes(self):
        content = cdr_with_chunk(riff_chunk(b"ppdt", struct.pack("<H", 5) + b"\x00" * 4))
        chunk = self.build(content).root.children[-1]
        self.assertTrue(chunk.extra["tree_truncated"])
        self.assertIn("点数据被截断", chunk.description)

    def test_font_name_single_byte(self):
        content = cdr_with_chunk(riff_chunk(b"font", cdr_font_payload(b"Arial")))
        chunk = self.build(content).root.children[-1]
        self.assertEqual(chunk.label, "font")
        self.assertIn('"Arial"', chunk.description)
        fields = self.build(content, pointer="/3").root.children
        self.assertEqual(self.labels(fields), ["字体 ID", "字符集编码", "名称"])
        self.assertEqual(fields[0].description, "7")
        self.assertEqual(fields[2].description, '"Arial"')

    def test_font_name_utf16_from_v12(self):
        content = cdr_with_chunk(
            riff_chunk(b"font", cdr_v12_font_payload("微软雅黑"))
        )
        # CDR9 版本按单字节读名称；换成 vrsn 1300 才会走 UTF-16 分支
        content = bytearray(content)
        struct.pack_into("<H", content, 20, 1300)
        chunk = self.build(bytes(content)).root.children[-1]
        self.assertIn("微软雅黑", chunk.description)

    def test_txsm_keeps_hex_with_note(self):
        content = cdr_with_chunk(riff_chunk(b"txsm", b"text payload"))
        chunk = self.build(content).root.children[-1]
        self.assertIn("保留 Hex", chunk.description)
        self.assertFalse(chunk.extra["tree_has_children"])


if __name__ == "__main__":
    unittest.main()
