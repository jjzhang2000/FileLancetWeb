"""EPUB 书籍预览测试：章节串接、资源路径解析、超限降级与非 EPUB 容错。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp
import test_epub_structure as base  # noqa: E402  复用结构层测试的 OPF/NCX 构造

from app.services import analysis_service, file_service  # noqa: E402
from app.structure import LazyStructureError, epub_book  # noqa: E402

# 1×1 透明 PNG：足够验证资源接口按图片类型返回
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

OPF_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>书页预览测试书</dc:title>
    <dc:creator>测试作者</dc:creator>
  </metadata>
  <manifest>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="css" href="style.css" media-type="text/css"/>
    <item id="img" href="images/pic.png" media-type="image/png"/>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="sub/chapter2.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch3" href="chapter3.xhtml" media-type="application/xhtml+xml"/>
    <item id="extra" href="extra.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine toc="ncx">
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
    <itemref idref="ch3"/>
    <itemref idref="extra" linear="no"/>
  </spine>
</package>
"""

NCX = """<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <navMap>
    <navPoint id="np1" playOrder="1">
      <navLabel><text>第一章 封面</text></navLabel>
      <content src="chapter1.xhtml"/>
    </navPoint>
    <navPoint id="np2" playOrder="2">
      <navLabel><text>第二章 正文</text></navLabel>
      <content src="sub/chapter2.xhtml"/>
    </navPoint>
    <navPoint id="np3" playOrder="3">
      <navLabel><text>第三章 结语</text></navLabel>
      <content src="chapter3.xhtml"/>
    </navPoint>
  </navMap>
</ncx>
"""

CH1 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>封面</title><style>body { color: red }</style></head>
  <body>
    <h1 onclick="alert(1)">封面</h1>
    <p>第一段&nbsp;正文</p>
    <p style="position:fixed">带样式属性</p>
    <img src="images/pic.png" alt="插图" width="120"/>
    <img src="https://example.com/x.png" alt="外链"/>
    <a href="chapter2.xhtml">下一章</a>
    <script>alert('xss')</script>
    <iframe src="https://example.com/"></iframe>
  </body>
</html>
"""

CH2 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>正文</title></head>
  <body>
    <h2>正文</h2>
    <img src="../images/pic.png" alt="跨目录"/>
  </body>
</html>
"""

CH3 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>结语</title></head>
  <body><p>结语</p><img src="images/missing.png" alt="缺失"/></body>
</html>
"""


def book_entries() -> list[tuple[str, str | bytes]]:
    return [
        ("META-INF/container.xml", base.CONTAINER_XML),
        ("OEBPS/content.opf", OPF_TEMPLATE),
        ("OEBPS/toc.ncx", NCX),
        ("OEBPS/style.css", "body { font-family: serif; }"),
        ("OEBPS/chapter1.xhtml", CH1),
        ("OEBPS/sub/chapter2.xhtml", CH2),
        ("OEBPS/chapter3.xhtml", CH3),
        ("OEBPS/extra.xhtml", '<html><body><p>辅助页</p></body></html>'),
        ("OEBPS/images/pic.png", PNG_1PX),
    ]


def book_bytes(entries=None) -> bytes:
    return base.build_epub(entries if entries is not None else book_entries())


class _Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str = "book.epub") -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def book(self) -> Path:
        return self.write(book_bytes())


class EpubOutlineTest(_Case):
    """目录：spine 串接顺序、章节标题与体积提示。"""

    def test_chapters_follow_spine_order(self):
        outline = epub_book.outline(self.book())
        self.assertEqual(outline["title"], "书页预览测试书")
        self.assertEqual(outline["chapter_count"], 3)
        self.assertEqual(
            [item["href"] for item in outline["chapters"]],
            ["chapter1.xhtml", "sub/chapter2.xhtml", "chapter3.xhtml"],
        )
        self.assertEqual(
            [item["index"] for item in outline["chapters"]], [0, 1, 2]
        )

    def test_linear_no_is_skipped(self):
        outline = epub_book.outline(self.book())
        self.assertNotIn("extra.xhtml", [item["href"] for item in outline["chapters"]])

    def test_titles_from_ncx(self):
        outline = epub_book.outline(self.book())
        self.assertEqual(
            [item["title"] for item in outline["chapters"]],
            ["第一章 封面", "第二章 正文", "第三章 结语"],
        )

    def test_titles_from_nav_xhtml(self):
        entries = [
            (name, data) for name, data in book_entries() if not name.endswith("toc.ncx")
        ]
        opf = OPF_TEMPLATE.replace(
            '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>\n',
            '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml"'
            ' properties="nav"/>\n',
        ).replace(' toc="ncx"', "")
        entries = [
            (name, opf if name == "OEBPS/content.opf" else data)
            for name, data in entries
        ]
        entries.append(
            (
                "OEBPS/nav.xhtml",
                """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
  <body><nav epub:type="toc"><ol>
    <li><a href="chapter1.xhtml">导航一章</a></li>
    <li><a href="sub/chapter2.xhtml">导航二章</a></li>
  </ol></nav></body>
</html>
""",
            )
        )
        outline = epub_book.outline(self.write(book_bytes(entries)))
        self.assertEqual(
            [item["title"] for item in outline["chapters"]],
            ["导航一章", "导航二章", ""],
        )

    def test_declared_bytes_counts_spine(self):
        outline = epub_book.outline(self.book())
        self.assertGreater(outline["declared_bytes"], 0)
        self.assertEqual(outline["note"], "")

    def test_large_book_notes_on_demand_reading(self):
        with mock.patch.object(epub_book, "MAX_BOOK_BYTES", 10):
            outline = epub_book.outline(self.book())
        self.assertIn("按需读取当前章节", outline["note"])
        self.assertEqual(outline["chapter_count"], 3)


class EpubChapterTest(_Case):
    """章节内容：净化、图片路径解析与容错。"""

    def test_first_chapter_renders(self):
        chapter = epub_book.chapter(self.book(), 0)
        self.assertEqual(chapter["title"], "第一章 封面")
        self.assertEqual(chapter["index"], 0)
        self.assertEqual(chapter["chapter_count"], 3)
        self.assertFalse(chapter["truncated"])
        self.assertEqual(chapter["note"], "")
        self.assertIn("第一段", chapter["html"])
        self.assertIn("<h1>封面</h1>", chapter["html"])

    def test_inline_semantics_are_preserved(self):
        """书内 CSS 丢弃后，行内语义标签必须原样保留，排版由站内样式接管。"""
        markup = (
            "<html><body>"
            "<h1>一级</h1><h2>二级</h2><h3>三级</h3>"
            "<p>含<strong>粗</strong><em>斜</em><b>粗体</b><i>斜体</i>"
            "<u>下划线</u><s>删除线</s><code>inline()</code></p>"
            "<ul><li>无序</li></ul><ol><li>有序</li></ol>"
            "<blockquote><p>引用</p></blockquote>"
            "<pre><code>block()</code></pre>"
            "<table><caption>表题</caption><tr><th>表头</th><td>单元</td></tr></table>"
            '<figure><img src="images/pic.png"/><figcaption>图注</figcaption></figure>'
            "<hr/>"
            "</body></html>"
        )
        entries = [
            (name, markup if name == "OEBPS/chapter3.xhtml" else data)
            for name, data in book_entries()
        ]
        html = epub_book.chapter(self.write(book_bytes(entries)), 2)["html"]
        for tag in (
            "<h1>", "<h2>", "<h3>", "<strong>", "<em>", "<b>", "<i>", "<u>",
            "<s>", "<code>", "<ul>", "<ol>", "<li>", "<blockquote>", "<pre>",
            "<table>", "<caption>", "<th>", "<td>", "<figure>", "<figcaption>",
            "<hr>",
        ):
            self.assertIn(tag, html)
        self.assertIn("<strong>粗</strong>", html)
        self.assertIn("<em>斜</em>", html)
        # 书内样式与脚本仍然一个都不留
        self.assertNotIn("<style", html)
        self.assertNotIn("style=", html)
        self.assertNotIn("<script", html)

    def test_class_driven_hierarchy_is_promoted(self):
        """PDF 转出的电子书没有 h1~h6，层级靠 class：净化后要换成站内标题标签。"""
        markup = (
            "<html><body>"
            '<p class="title1">第一章 标题</p>'
            '<p class="title2">1.1 小节</p>'
            '<p class="subtitle3">1.1.1 更小的节</p>'
            '<p class="normaltext">正文段落，保持段落。</p>'
            '<p class="normaltext">另一段正文。</p>'
            '<p><b>整段加粗的小标题</b></p>'
            '<p><b>注意</b>：加粗前缀后面还有正文，不应升级。</p>'
            '<p class="tz">图 1：图注文字</p>'
            '<p class="contents-title">目录</p>'
            "<div class=\"contents2\">目录条目</div>"
            '<div class="wrap"><p class="normaltext">嵌套段落</p></div>'
            "</body></html>"
        )
        entries = [
            (name, markup if name == "OEBPS/chapter3.xhtml" else data)
            for name, data in book_entries()
        ]
        html = epub_book.chapter(self.write(book_bytes(entries)), 2)["html"]
        self.assertIn("<h2>第一章 标题</h2>", html)
        self.assertIn("<h3>1.1 小节</h3>", html)
        self.assertIn("<h4>1.1.1 更小的节</h4>", html)
        self.assertIn("<h4><b>整段加粗的小标题</b></h4>", html)
        self.assertIn("<h2>目录</h2>", html)
        self.assertIn("<h3>目录条目</h3>", html)
        self.assertIn('<p class="epub-caption">图 1：图注文字</p>', html)
        # 正文段落与「加粗前缀 + 正文」保持段落，且不保留书内 class
        self.assertIn("<p>正文段落，保持段落。</p>", html)
        self.assertIn("<p><b>注意</b>：加粗前缀后面还有正文，不应升级。</p>", html)
        self.assertNotIn("class=\"normaltext\"", html)
        self.assertNotIn("class=\"title1\"", html)

    def test_css_font_size_drives_heading_level(self):
        """类名后缀与层级无关（title10 才是章名）：按书内样式表的字号分档。"""
        css = (
            ".title1 { font-size: 2em; font-weight: bold; }"
            ".title10 { font-size: 1.5em; }"
            ".title3 { font-size: 1.3em; }"
            ".bt { font-size: 1.1em; }"
            ".normaltext6 { font-size: 1.3em; }"
            ".tz { font-size: 0.85em; }"
        )
        markup = (
            "<html><body>"
            '<p class="title1">章名</p>'
            '<p class="title10">游戏之乐</p>'
            '<p class="title3">第1章</p>'
            '<p class="bt">表1-1 数据</p>'
            '<p class="normaltext6">字号偏大的正文，不应升级。</p>'
            '<p class="tz">图 1：图注</p>'
            "</body></html>"
        )
        entries = [
            (name, css if name == "OEBPS/style.css" else data) for name, data in book_entries()
        ]
        entries = [
            (name, markup if name == "OEBPS/chapter3.xhtml" else data) for name, data in entries
        ]
        html = epub_book.chapter(self.write(book_bytes(entries)), 2)["html"]
        self.assertIn("<h2>章名</h2>", html)
        self.assertIn("<h3>游戏之乐</h3>", html)
        self.assertIn("<h4>第1章</h4>", html)
        self.assertIn("<h5>表1-1 数据</h5>", html)
        self.assertIn("<p>字号偏大的正文，不应升级。</p>", html)
        self.assertIn('<p class="epub-caption">图 1：图注</p>', html)

    def test_inline_style_block_drives_heading_level(self):
        """样式表写在章节 <style> 里时同样按字号判级，没写到的退回类名推断。"""
        markup = (
            "<html><head><style>.title7 { font-size: 1.8em }</style></head><body>"
            '<p class="title7">内联样式表里的章标题</p>'
            '<p class="title2">没有字号信息的小节</p>'
            "</body></html>"
        )
        entries = [
            (name, markup if name == "OEBPS/chapter3.xhtml" else data)
            for name, data in book_entries()
        ]
        html = epub_book.chapter(self.write(book_bytes(entries)), 2)["html"]
        self.assertIn("<h2>内联样式表里的章标题</h2>", html)
        self.assertIn("<h3>没有字号信息的小节</h3>", html)

    def test_deep_class_names_do_not_blow_up(self):
        """嵌套结构里的普通 div 不因类名误升级（有块子节点时只保留内容）。"""
        markup = (
            '<html><body><div class="title-wrap">'
            '<div class="contents1">条目一</div><div class="contents1">条目二</div>'
            "</div></body></html>"
        )
        entries = [
            (name, markup if name == "OEBPS/chapter3.xhtml" else data)
            for name, data in book_entries()
        ]
        html = epub_book.chapter(self.write(book_bytes(entries)), 2)["html"]
        self.assertIn("<h3>条目一</h3>", html)
        self.assertIn("<h3>条目二</h3>", html)

    def test_script_style_and_handlers_are_stripped(self):
        html = epub_book.chapter(self.book(), 0)["html"]
        self.assertNotIn("<script", html)
        self.assertNotIn("alert", html)
        self.assertNotIn("<style", html)
        self.assertNotIn("<iframe", html)
        self.assertNotIn("onclick", html)
        self.assertNotIn("style=", html)
        self.assertNotIn("example.com", html)
        # 链接降级为普通文字：不产生跳转
        self.assertIn("<span>下一章</span>", html)
        self.assertNotIn("<a", html)

    def test_named_entities_are_parsed(self):
        html = epub_book.chapter(self.book(), 0)["html"]
        self.assertIn("第一段\u00a0正文", html)

    def test_image_path_resolved_relative_to_chapter(self):
        html = epub_book.chapter(self.book(), 0)["html"]
        self.assertIn('data-epub-path="OEBPS/images/pic.png"', html)
        self.assertIn('alt="插图"', html)

    def test_image_path_resolved_across_directories(self):
        html = epub_book.chapter(self.book(), 1)["html"]
        self.assertIn('data-epub-path="OEBPS/images/pic.png"', html)

    def test_missing_image_becomes_placeholder(self):
        html = epub_book.chapter(self.book(), 2)["html"]
        self.assertIn('data-epub-missing="1"', html)
        self.assertNotIn("data-epub-path", html)

    def test_out_of_range_raises(self):
        with self.assertRaises(LazyStructureError):
            epub_book.chapter(self.book(), 9)
        with self.assertRaises(LazyStructureError):
            epub_book.chapter(self.book(), -1)

    def test_missing_chapter_file_is_readable(self):
        entries = [
            (name, data)
            for name, data in book_entries()
            if name != "OEBPS/chapter3.xhtml"
        ]
        book = self.write(book_bytes(entries))
        chapter = epub_book.chapter(book, 2)
        self.assertEqual(chapter["html"], "")
        self.assertIn("不在压缩包内", chapter["note"])

    def test_broken_xhtml_falls_back_to_text(self):
        entries = [
            (name, "<html><body><p>坏掉的章节" if name == "OEBPS/chapter3.xhtml" else data)
            for name, data in book_entries()
        ]
        chapter = epub_book.chapter(self.write(book_bytes(entries)), 2)
        self.assertIn("已按纯文本显示", chapter["html"])
        self.assertIn("坏掉的章节", chapter["html"])

    def test_oversized_chapter_degrades(self):
        with mock.patch.object(epub_book, "MAX_CHAPTER_BYTES", 32):
            chapter = epub_book.chapter(self.book(), 0)
        self.assertEqual(chapter["html"], "")
        self.assertTrue(chapter["truncated"])
        self.assertIn("超过单章预览上限", chapter["note"])

    def test_long_chapter_truncates_html(self):
        long_text = "".join(f"<p>第 {index} 段</p>" for index in range(400))
        entries = [
            (name, f"<html><body>{long_text}</body></html>"
             if name == "OEBPS/chapter3.xhtml" else data)
            for name, data in book_entries()
        ]
        book = self.write(book_bytes(entries))
        with mock.patch.object(epub_book, "MAX_HTML_CHARS", 200):
            chapter = epub_book.chapter(book, 2)
        self.assertTrue(chapter["truncated"])
        self.assertLessEqual(len(chapter["html"]), 200)
        self.assertIn("已截断", chapter["note"])


class EpubResourceTest(_Case):
    """内嵌图片资源：按包内路径取字节，非图片与超限都拒绝。"""

    def test_image_resource(self):
        raw, mime = epub_book.resource(self.book(), "OEBPS/images/pic.png")
        self.assertEqual(mime, "image/png")
        self.assertEqual(raw, PNG_1PX)

    def test_leading_slash_is_accepted(self):
        raw, _mime = epub_book.resource(self.book(), "/OEBPS/images/pic.png")
        self.assertEqual(raw, PNG_1PX)

    def test_non_image_resource_rejected(self):
        with self.assertRaises(LazyStructureError):
            epub_book.resource(self.book(), "OEBPS/style.css")

    def test_missing_resource_readable(self):
        with self.assertRaises(LazyStructureError) as ctx:
            epub_book.resource(self.book(), "OEBPS/images/none.png")
        self.assertIn("不在压缩包内", str(ctx.exception))

    def test_oversized_resource_degrades(self):
        with mock.patch.object(epub_book, "MAX_RESOURCE_BYTES", 8):
            with self.assertRaises(LazyStructureError) as ctx:
                epub_book.resource(self.book(), "OEBPS/images/pic.png")
        self.assertIn("超过预览上限", str(ctx.exception))


class EpubBookErrorTest(_Case):
    """非 EPUB / 缺件：给可读原因，不抛原生异常。"""

    def test_not_zip(self):
        with self.assertRaises(LazyStructureError) as ctx:
            epub_book.outline(self.write(b"not an epub at all" * 4, "a.epub"))
        self.assertIn("签名不符", str(ctx.exception))

    def test_empty_file(self):
        with self.assertRaises(LazyStructureError):
            epub_book.outline(self.write(b"", "empty.epub"))

    def test_zip_without_container(self):
        entries = [
            (name, data)
            for name, data in book_entries()
            if name != "META-INF/container.xml"
        ]
        with self.assertRaises(LazyStructureError) as ctx:
            epub_book.outline(self.write(book_bytes(entries)))
        self.assertIn("container.xml", str(ctx.exception))

    def test_zip_without_spine(self):
        entries = [
            (name, OPF_TEMPLATE.split("<spine")[0] + "</package>"
             if name == "OEBPS/content.opf" else data)
            for name, data in book_entries()
        ]
        with self.assertRaises(LazyStructureError) as ctx:
            epub_book.outline(self.write(book_bytes(entries)))
        self.assertIn("spine", str(ctx.exception))


class EpubAnalysisTest(_Case):
    """分析结果：EPUB 给出书籍预览能力，非 EPUB 不给。"""

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )

    def test_epub_has_book_preview(self):
        result = self.analyze(book_bytes(), "book.epub")
        self.assertEqual(result.format, "epub")
        self.assertEqual(result.preview, "epub")
        self.assertTrue(result.structure_available)

    def test_garbage_named_epub_has_no_preview(self):
        result = self.analyze(b"\x00\x01\x02\x03" * 16, "book.epub")
        self.assertIsNone(result.preview)

    def test_plain_zip_has_no_book_preview(self):
        # 没有 OCF 标记（container.xml / mimetype）的普通 ZIP：按压缩包解析，不做书籍预览
        entries = [
            (name, data)
            for name, data in book_entries()
            if name != "META-INF/container.xml"
        ]
        plain = base.build_epub(entries, mimetype=None)
        result = self.analyze(plain, "book.zip")
        self.assertEqual(result.format, "zip")
        self.assertIsNone(result.preview)


if __name__ == "__main__":
    unittest.main()
