"""EPUB 惰性结构适配器测试：容器层（复用 ZIP）+ 书籍语义层与容错。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import io
import struct
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.services import analysis_service, file_service  # noqa: E402
from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import epub  # noqa: E402

CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def opf_xml(chapters: int = 2, nav: bool = False) -> str:
    items = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
    ]
    if nav:
        items.append(
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml"'
            ' properties="nav"/>'
        )
    for index in range(1, chapters + 1):
        items.append(
            f'<item id="ch{index}" href="chapter{index}.xhtml"'
            ' media-type="application/xhtml+xml"/>'
        )
    refs = "".join(f'<itemref idref="ch{index}"/>' for index in range(1, chapters + 1))
    spine_attr = "" if nav else ' toc="ncx"'
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>FileLancet 测试书</dc:title>
    <dc:creator>测试作者</dc:creator>
    <dc:language>zh-CN</dc:language>
    <dc:identifier id="BookId">urn:uuid:12345678-1234</dc:identifier>
    <meta property="dcterms:modified">2026-12-24T10:30:00Z</meta>
  </metadata>
  <manifest>{"".join(items)}</manifest>
  <spine{spine_attr}>{refs}</spine>
  <guide>
    <reference type="text" href="chapter1.xhtml" title="正文"/>
  </guide>
</package>
"""


def ncx_xml(chapters: int = 2) -> str:
    points = []
    for index in range(1, chapters + 1):
        nested = ""
        if index == 2:
            nested = """
      <navPoint id="np2-1" playOrder="99">
        <navLabel><text>小节 2.1</text></navLabel>
        <content src="chapter2.xhtml#sec1"/>
      </navPoint>"""
        points.append(
            f"""
    <navPoint id="np{index}" playOrder="{index}">
      <navLabel><text>第 {index} 章</text></navLabel>
      <content src="chapter{index}.xhtml"/>{nested}
    </navPoint>"""
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <navMap>{"".join(points)}</navMap>
</ncx>
"""


def nav_xhtml() -> str:
    return """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
  <head><title>目录</title></head>
  <body>
    <nav epub:type="toc" id="toc">
      <ol>
        <li><a href="chapter1.xhtml">第一章</a></li>
        <li><a href="chapter2.xhtml">第二章</a>
          <ol><li><a href="chapter2.xhtml#sec1">2.1 小节</a></li></ol>
        </li>
      </ol>
    </nav>
  </body>
</html>
"""


def chapter_xhtml(title: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>'
        + title
        + "</title></head><body><h1>"
        + title
        + "</h1><p>正文</p></body></html>"
    )


def build_epub(entries, mimetype: bytes | None = b"application/epub+zip") -> bytes:
    """mimetype 固定作为第一个条目且存储，符合 OCF 规范。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if mimetype is not None:
            info = zipfile.ZipInfo("mimetype", date_time=(2026, 12, 24, 10, 30, 0))
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, mimetype)
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 24, 10, 30, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data.encode("utf-8") if isinstance(data, str) else data)
    return buffer.getvalue()


def book_entries(chapters: int = 2, nav: bool = False) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = [
        ("META-INF/container.xml", CONTAINER_XML),
        ("OEBPS/content.opf", opf_xml(chapters, nav=nav)),
        ("OEBPS/toc.ncx", ncx_xml(chapters)),
        ("OEBPS/style.css", "body { font-family: serif; }"),
    ]
    if nav:
        entries.append(("OEBPS/nav.xhtml", nav_xhtml()))
    for index in range(1, chapters + 1):
        entries.append((f"OEBPS/chapter{index}.xhtml", chapter_xhtml(f"第 {index} 章")))
    return entries


def sample_epub_bytes() -> bytes:
    return build_epub(book_entries(chapters=2))


def multi_chapter_epub_bytes() -> bytes:
    return build_epub(book_entries(chapters=5))


def nav_epub_bytes() -> bytes:
    return build_epub(book_entries(chapters=2, nav=True))


def large_epub_bytes() -> bytes:
    """20050 个条目（含完整书籍语义），用于大包首屏与索引截断测试。"""
    entries: list[tuple[str, str]] = book_entries(chapters=2)
    entries.extend(
        (f"OEBPS/images/img-{index:05d}.bin", bytes([index % 256]) * 64)
        for index in range(20_040)
    )
    return build_epub(entries)


class _TempCase(unittest.TestCase):
    """每个用例一个临时目录（.tmp/tmp 下，由 conftest 统一指定）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str = "sample.epub") -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def build(self, content: bytes, **kwargs):
        return epub.build_result(self.write(content), **kwargs)

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]


class EpubRootTest(_TempCase):
    """根节点：签名、mimetype 校验、中央目录与书籍结构。"""

    def test_root_layers(self):
        content = sample_epub_bytes()
        result = self.build(content)

        self.assertEqual(result.format, "epub")
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "mimetype", "中央目录", "书籍结构", "中央目录结束记录"],
        )
        self.assertIn("EPUB 文件头", result.root.children[0].description)

        mimetype = result.root.children[1]
        self.assertIn("application/epub+zip", mimetype.description)
        self.assertIn("校验通过", mimetype.description)
        self.assertEqual(mimetype.extra["tree_type"], "entry")

        self.assertIn("7 个条目", result.root.children[2].description)
        self.assertTrue(result.root.children[3].extra["tree_has_children"])
        self.assertEqual(result.total_size, len(content))

    def test_mimetype_entry_children_and_preview(self):
        content = sample_epub_bytes()
        path = self.write(content)
        children = self.build(content, pointer="/1").root.children
        # 树里不再内联「解压文本」，mimetype 内容改由节点框预览
        self.assertEqual(self.labels(children), ["本地文件头", "数据"])
        preview = node_view.node_preview(epub.build_result, path, "/1/1")
        self.assertEqual(preview["kind"], "text")
        self.assertEqual(preview["text"], "application/epub+zip")

    def test_book_structure_sections(self):
        result = self.build(sample_epub_bytes(), pointer="/3")
        self.assertEqual(
            self.labels(result.root.children),
            ["container.xml", "元数据", "清单", "阅读顺序", "指南", "目录"],
        )

    def test_container_rootfile(self):
        result = self.build(sample_epub_bytes(), pointer="/3/0")
        self.assertEqual(self.labels(result.root.children), ["OEBPS/content.opf"])
        self.assertIn(
            "application/oebps-package+xml",
            result.root.children[0].description,
        )

    def test_metadata_fields(self):
        result = self.build(sample_epub_bytes(), pointer="/3/1")
        labels = self.labels(result.root.children)
        self.assertIn("title", labels)
        self.assertIn("creator", labels)
        self.assertIn("language", labels)
        self.assertIn("identifier", labels)
        self.assertIn("dcterms:modified", labels)

        title = result.root.children[labels.index("title")]
        self.assertEqual(title.description, "FileLancet 测试书")
        language = result.root.children[labels.index("language")]
        self.assertEqual(language.description, "zh-CN")
        self.assertIn("EPUB 3.0", result.root.description)

    def test_manifest_items(self):
        result = self.build(sample_epub_bytes(), pointer="/3/2")
        labels = self.labels(result.root.children)
        self.assertIn("ch1", labels)
        self.assertIn("css", labels)
        self.assertEqual(labels[0], "ncx")
        css = result.root.children[labels.index("css")]
        self.assertIn("style.css", css.description)
        self.assertIn("text/css", css.description)

    def test_spine_order(self):
        result = self.build(sample_epub_bytes(), pointer="/3/3")
        self.assertEqual(self.labels(result.root.children), ["ch1", "ch2"])
        self.assertIn("toc=ncx", result.root.description)

    def test_guide_item(self):
        result = self.build(sample_epub_bytes(), pointer="/3/4")
        self.assertEqual(self.labels(result.root.children), ["text"])
        self.assertIn("chapter1.xhtml", result.root.children[0].description)

    def test_ncx_toc_hierarchy(self):
        result = self.build(sample_epub_bytes(), pointer="/3/5")
        self.assertEqual(self.labels(result.root.children), ["第 1 章", "第 2 章"])
        self.assertIn("toc.ncx", result.root.description)
        second = result.root.children[1]
        self.assertTrue(second.extra["tree_has_children"])
        kids = self.build(sample_epub_bytes(), pointer="/3/5/1").root.children
        self.assertEqual(self.labels(kids), ["小节 2.1"])
        self.assertIn("chapter2.xhtml#sec1", kids[0].description)

    def test_nav_xhtml_toc(self):
        result = self.build(nav_epub_bytes(), pointer="/3/5")
        self.assertIn("nav.xhtml", result.root.description)
        self.assertEqual(self.labels(result.root.children), ["第一章", "第二章"])
        kids = self.build(nav_epub_bytes(), pointer="/3/5/1").root.children
        self.assertEqual(self.labels(kids), ["2.1 小节"])

    def test_multi_chapter_spine(self):
        content = multi_chapter_epub_bytes()
        spine = self.build(content, pointer="/3/3").root.children
        self.assertEqual(self.labels(spine), [f"ch{i}" for i in range(1, 6)])
        toc = self.build(content, pointer="/3/5").root.children
        self.assertEqual(
            self.labels(toc), [f"第 {i} 章" for i in range(1, 6)]
        )
        manifest = self.build(content, pointer="/3/2").root.children
        self.assertIn("ch5", self.labels(manifest))

    def test_container_text_via_node_preview(self):
        content = sample_epub_bytes()
        path = self.write(content)
        entries = self.build(content, pointer="/2").root.children
        index = self.labels(entries).index("META-INF/container.xml")
        # 解压文本节点已移除，条目内容统一从节点框读取
        self.assertEqual(
            self.labels(self.build(content, pointer=f"/2/{index}").root.children),
            ["本地文件头", "数据"],
        )
        preview = node_view.node_preview(
            epub.build_result, path, f"/2/{index}/1"
        )
        self.assertEqual(preview["kind"], "text")
        self.assertIn("<container", preview["text"])
        self.assertIn("OEBPS/content.opf", preview["text"])
        structure = node_view.node_structure(
            epub.build_result, path, f"/2/{index}/1", "", 0, 10, False
        )
        self.assertEqual(structure.format, "xml")


class EpubErrorTest(_TempCase):
    """畸形与不完整输入：只给可读说明或截断节点。"""

    def test_not_zip_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"this is not an epub" * 4)

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"")

    def test_zip_without_mimetype(self):
        content = build_epub(book_entries(chapters=1), mimetype=None)
        result = self.build(content)
        self.assertIn("缺少 mimetype", result.root.children[1].description)
        # 容器层依然可展开
        self.assertTrue(result.root.children[2].extra["tree_has_children"])

    def test_wrong_mimetype_value(self):
        content = build_epub(book_entries(chapters=1), mimetype=b"application/zip")
        result = self.build(content)
        self.assertIn("application/zip", result.root.children[1].description)
        self.assertIn("不是 application/epub+zip", result.root.children[1].description)

    def test_encrypted_mimetype(self):
        content = bytearray(sample_epub_bytes())
        central = content.find(b"PK\x01\x02")
        content[central + 8] |= 0x01
        local = content.find(b"PK\x03\x04")
        content[local + 6] |= 0x01
        result = self.build(bytes(content))
        self.assertIn("加密", result.root.children[1].description)
        self.assertTrue(result.root.children[1].extra["tree_truncated"])

    def test_missing_container_is_readable(self):
        entries = [name_data for name_data in book_entries(chapters=1)
                   if name_data[0] != "META-INF/container.xml"]
        result = self.build(build_epub(entries), pointer="/3")
        self.assertEqual(len(result.root.children), 1)
        self.assertIn("缺少 META-INF/container.xml", result.root.children[0].description)

    def test_broken_container_xml_is_readable(self):
        entries = [("META-INF/container.xml", "<container><rootfiles>"),
                   ("OEBPS/content.opf", opf_xml(1))]
        result = self.build(build_epub(entries), pointer="/3")
        self.assertIn("不是合法 XML", result.root.children[0].description)

    def test_missing_opf_is_readable(self):
        entries = [("META-INF/container.xml", CONTAINER_XML)]
        result = self.build(build_epub(entries), pointer="/3")
        labels = self.labels(result.root.children)
        self.assertIn("OEBPS/content.opf", labels)
        opf_node = result.root.children[labels.index("OEBPS/content.opf")]
        self.assertIn("不在压缩包内", opf_node.description)

    def test_broken_opf_is_readable(self):
        entries = [
            ("META-INF/container.xml", CONTAINER_XML),
            ("OEBPS/content.opf", "<package><manifest>"),
        ]
        result = self.build(build_epub(entries), pointer="/3")
        labels = self.labels(result.root.children)
        self.assertIn("OEBPS/content.opf", labels)
        self.assertIn(
            "不是合法 XML",
            result.root.children[labels.index("OEBPS/content.opf")].description,
        )

    def test_missing_nav_is_noted(self):
        entries = [
            ("META-INF/container.xml", CONTAINER_XML),
            ("OEBPS/content.opf", opf_xml(1).replace(' toc="ncx"', "")),
        ]
        result = self.build(build_epub(entries), pointer="/3")
        labels = self.labels(result.root.children)
        toc_node = result.root.children[labels.index("目录")]
        self.assertIn("未找到导航文档", toc_node.description)

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_epub_bytes(), pointer="/3/9")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_epub_bytes(), pointer="/3", want_value=True)


class EpubPagingAndRegistryTest(_TempCase):
    """条目分页与注册表优先级。"""

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )

    def test_zip_entries_paging(self):
        path = conftest.ensure_fixture("epub-20050.epub", large_epub_bytes)
        first = epub.build_result(path, "/2", 0, 100, False)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)

        second = epub.build_result(path, "/2", 100, 100, False)
        self.assertEqual(len(second.root.children), 100)
        self.assertEqual(second.root.children[0].extra["tree_path"], "/2/100")

    def test_valid_epub_has_structure(self):
        result = self.analyze(sample_epub_bytes(), "book.epub")
        self.assertEqual(result.format, "epub")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.structure_kind.value, "tree")

    def test_garbage_named_epub_has_no_structure(self):
        result = self.analyze(b"\x00\x01\x02\x03\x04\x05\x06\x07" * 8, "book.epub")
        self.assertEqual(result.format, "epub")
        self.assertFalse(result.structure_available)

    def test_plain_zip_named_epub_uses_zip(self):
        # 没有任何 OCF 标记（无 container.xml / mimetype）的压缩包命名成 .epub 仍是 ZIP
        entries = [
            (name, data)
            for name, data in book_entries(chapters=1)
            if name != "META-INF/container.xml"
        ]
        inner = build_epub(entries, mimetype=None)
        result = self.analyze(inner, "book.epub")
        self.assertEqual(result.format, "zip")
        self.assertTrue(result.structure_available)

    def test_epub_with_hidden_mimetype_still_epub(self):
        """真实电子书常见：mimetype 排在 container.xml 之后且被压缩，文件头只能认出 ZIP。"""
        entries = book_entries(chapters=2) + [("mimetype", "application/epub+zip")]
        data = build_epub(entries, mimetype=None)
        result = self.analyze(data, "book.epub")
        self.assertEqual(result.format, "epub")
        self.assertEqual(result.preview, "epub")
        self.assertTrue(result.structure_available)

    def test_registry_priority(self):
        self.assertEqual(
            registry.match("a.epub", "application/epub+zip", "application/epub+zip").id,
            "epub",
        )
        # 内容检测优先：EPUB 内容命名成 .zip 仍按 EPUB 解析
        self.assertEqual(
            registry.match("a.zip", "application/zip", "application/epub+zip").id,
            "epub",
        )
        self.assertEqual(
            registry.match("a.zip", "application/zip", "application/zip").id,
            "zip",
        )
        self.assertEqual(
            registry.match("a.zip", "application/zip", "application/zip").id,
            "zip",
        )
        # 内容不是 EPUB 的 .epub：内容检测优先，按 ZIP 解析
        self.assertEqual(
            registry.match("a.epub", "application/epub+zip", "application/zip").id,
            "zip",
        )
        # 内容无法识别时按扩展名归 EPUB，由适配器给出可读的校验说明
        self.assertEqual(
            registry.match("a.epub", "application/epub+zip", None).id,
            "epub",
        )


class EpubLargeFileTest(_TempCase):
    """大包首屏：容器层与语义层都不做全量解压。"""

    def test_large_epub_first_screen(self):
        path = conftest.ensure_fixture("epub-20050.epub", large_epub_bytes)

        started = time.perf_counter()
        result = epub.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "mimetype", "中央目录", "书籍结构", "中央目录结束记录"],
        )
        self.assertIn("校验通过", result.root.children[1].description)
        self.assertIn("索引截断", result.root.children[3].description)

        started = time.perf_counter()
        sections = epub.build_result(path, "/3", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertIn("元数据", self.labels(sections.root.children))


if __name__ == "__main__":
    unittest.main()
