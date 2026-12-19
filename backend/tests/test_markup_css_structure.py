"""XML / HTML / CSS 惰性结构适配器测试：逐层展开、分页、容错与大文件。"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也应用 .tmp/tmp 临时目录

from app.structure.adapters import css_tree, markup_tree  # noqa: E402


def _build(module, suffix, payload, **kwargs):
    """写入临时文件后调用适配器；每次都用独立文件避免互相影响。"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"sample{suffix}"
        path.write_text(payload, encoding="utf-8")
        return module.build_result(path, **kwargs)


def _build_bytes(module, suffix, payload, **kwargs):
    """按字节写入临时文件（用于 BOM 等带编码标记的场景）。"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"sample{suffix}"
        path.write_bytes(payload)
        return module.build_result(path, **kwargs)


XML_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<!-- 示例文档 -->
<catalog count="2">
  <book id="b1" lang="zh">
    <title>深入解析</title>
    <author>张三</author>
  </book>
  <book id="b2"><title>第二本</title></book>
</catalog>
"""


class XmlStructureTest(unittest.TestCase):
    def _xml(self, payload: str, **kwargs):
        return _build(markup_tree, ".xml", payload, mode="xml", **kwargs)

    def test_top_level_nodes(self):
        result = self._xml(XML_SAMPLE)
        self.assertEqual(result.format, "xml")
        self.assertEqual(result.kind.value, "tree")
        self.assertFalse(result.has_more)
        kinds = [c.name for c in result.root.children]
        self.assertEqual(
            kinds, ["processing-instruction", "comment", "element"]
        )
        catalog = result.root.children[-1]
        self.assertEqual(catalog.label, "catalog")
        self.assertTrue(catalog.extra["tree_container"])
        self.assertTrue(catalog.extra["tree_has_children"])
        self.assertEqual(catalog.extra["tree_path"], "/2")

    def test_expand_element_lists_attributes_first(self):
        result = self._xml(XML_SAMPLE, pointer="/2")
        labels = [c.label for c in result.root.children]
        # 属性 count 在前，随后是两个 book 子元素
        self.assertEqual(labels, ["count", "book", "book"])
        self.assertEqual(result.root.children[0].name, "attribute")
        self.assertEqual(result.root.children[0].description, "2")
        self.assertEqual(result.root.children[1].extra["tree_path"], "/2/1")

    def test_nested_expand(self):
        book = self._xml(XML_SAMPLE, pointer="/2/1")
        self.assertEqual(book.root.label, "book")
        labels = [c.label for c in book.root.children]
        self.assertEqual(labels, ["id", "lang", "title", "author"])

        text = self._xml(XML_SAMPLE, pointer="/2/1/2/0", want_value=True)
        self.assertEqual(text.root.name, "text")
        self.assertEqual(text.value, "深入解析")

    def test_self_closing_element_has_no_children(self):
        result = self._xml('<root><a/><b>x</b></root>')
        root = result.root.children[0]
        children = self._xml(
            '<root><a/><b>x</b></root>', pointer=root.extra["tree_path"]
        ).root.children
        self.assertEqual([c.label for c in children], ["a", "b"])
        self.assertFalse(children[0].extra["tree_has_children"])
        self.assertTrue(children[1].extra["tree_has_children"])

    def test_long_attribute_value(self):
        value = "长" * 500
        payload = f'<root><item note="{value}"/></root>'
        result = self._xml(payload, pointer="/0/0")
        attribute = result.root.children[0]
        self.assertTrue(attribute.extra["tree_truncated"])
        self.assertLess(len(attribute.description), len(value))

        full = self._xml(payload, pointer="/0/0/0", want_value=True)
        self.assertEqual(full.value, value)
        self.assertFalse(full.value_truncated)

    def test_paging(self):
        items = "".join(f"<i>{n}</i>" for n in range(120))
        payload = f"<root>{items}</root>"
        first = self._xml(payload, pointer="/0", limit=50)
        self.assertEqual(len(first.root.children), 50)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 50)

        second = self._xml(payload, pointer="/0", offset=50, limit=100)
        self.assertEqual(len(second.root.children), 70)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[-1].label, "i")

    def test_missing_path(self):
        with self.assertRaises(ValueError):
            self._xml(XML_SAMPLE, pointer="/9")

    def test_empty_file(self):
        with self.assertRaises(ValueError):
            _build(markup_tree, ".xml", "", mode="xml")


HTML_SAMPLE = """<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>demo</title>
<style>body{color:red}</style>
</head>
<body>
<p>one
<p>two
<br>
<div class="box"><span>hi</span></div>
<script>if (a < b) { run() }</script>
</body>
</html>
"""


class HtmlStructureTest(unittest.TestCase):
    def _html(self, payload: str, **kwargs):
        return _build(markup_tree, ".html", payload, mode="html", **kwargs)

    def test_tolerates_unclosed_tags(self):
        result = self._html(HTML_SAMPLE)
        labels = [c.label for c in result.root.children]
        self.assertEqual(labels, ["doctype", "html"])

        body = self._html(HTML_SAMPLE, pointer="/1/1")
        # p 未闭合：遇到同名 p 或块级元素即隐式结束，不会把后续内容吞进去
        self.assertEqual(
            [c.label for c in body.root.children],
            ["p", "p", "div", "script"],
        )
        first_p = body.root.children[0]
        self.assertEqual(first_p.description, "<p>")
        p_children = self._html(
            HTML_SAMPLE, pointer=first_p.extra["tree_path"]
        ).root.children
        self.assertEqual([c.name for c in p_children], ["text"])
        self.assertEqual(p_children[0].description, "one")

        # 第二个 p 未闭合，但 br 属于它（与浏览器一致），div 处隐式闭合
        second_p = body.root.children[1]
        second_children = self._html(
            HTML_SAMPLE, pointer=second_p.extra["tree_path"]
        ).root.children
        self.assertEqual([c.name for c in second_children], ["text", "element"])
        self.assertEqual(second_children[0].description, "two")
        self.assertEqual(second_children[1].label, "br")

    def test_void_elements_do_not_swallow_siblings(self):
        result = self._html("<div><br><img src='a.png'><span>x</span></div>")
        div = result.root.children[0]
        children = self._html(
            "<div><br><img src='a.png'><span>x</span></div>",
            pointer=div.extra["tree_path"],
        ).root.children
        self.assertEqual([c.label for c in children], ["br", "img", "span"])
        # br 没有属性也没有内容；img 的属性本身就是它的子项
        self.assertFalse(children[0].extra["tree_has_children"])
        self.assertTrue(children[1].extra["tree_has_children"])
        img_children = self._html(
            "<div><br><img src='a.png'><span>x</span></div>",
            pointer=children[1].extra["tree_path"],
        ).root.children
        self.assertEqual([c.label for c in img_children], ["src"])

    def test_script_content_is_raw_text(self):
        result = self._html("<html><script>if (a < b) { x() }</script></html>")
        html = result.root.children[0]
        children = self._html(
            "<html><script>if (a < b) { x() }</script></html>",
            pointer=html.extra["tree_path"],
        ).root.children
        self.assertEqual([c.label for c in children], ["script"])
        script_kids = self._html(
            "<html><script>if (a < b) { x() }</script></html>",
            pointer=children[0].extra["tree_path"],
        ).root.children
        self.assertEqual([c.name for c in script_kids], ["text"])
        self.assertIn("a < b", script_kids[0].description)

    def test_unclosed_document_extends_to_eof(self):
        result = self._html("<div><span>hi</span>")
        div = result.root.children[0]
        children = self._html("<div><span>hi</span>", pointer="/0").root.children
        self.assertEqual(len(children), 1)
        self.assertEqual(children[0].label, "span")
        self.assertGreater(div.length, 0)

    def test_case_insensitive_close_tag(self):
        result = self._html("<DIV><P>x</P></DIV>")
        div = result.root.children[0]
        children = self._html(
            "<DIV><P>x</P></DIV>", pointer=div.extra["tree_path"]
        ).root.children
        self.assertEqual([c.label for c in children], ["P"])
        # 大小写不同也能匹配闭合标签，长度覆盖整个元素
        self.assertEqual(div.length, len("<DIV><P>x</P></DIV>"))

    def test_short_value_and_missing_path(self):
        result = self._html("<div id='x'>y</div>", pointer="/0/0", want_value=True)
        self.assertEqual(result.value, "x")
        with self.assertRaises(ValueError):
            self._html("<div></div>", pointer="/3")


class BomTest(unittest.TestCase):
    """文件开头的 UTF-8 BOM 单独成项，不并入文本节点。"""

    BOM = b"\xef\xbb\xbf"

    def _xml(self, payload: bytes, **kwargs):
        return _build_bytes(markup_tree, ".xml", payload, mode="xml", **kwargs)

    def _html(self, payload: bytes, **kwargs):
        return _build_bytes(markup_tree, ".html", payload, mode="html", **kwargs)

    def test_xml_bom_is_own_node(self):
        payload = self.BOM + b'<?xml version="1.0" encoding="UTF-8"?>\n<catalog count="1"/>\n'
        result = self._xml(payload)
        types = [c.name for c in result.root.children]
        self.assertEqual(types, ["bom", "processing-instruction", "element"])

        bom = result.root.children[0]
        self.assertEqual(bom.label, "BOM")
        self.assertEqual((bom.offset, bom.length), (0, 3))
        self.assertIn("EF BB BF", bom.description)
        self.assertFalse(bom.extra["tree_container"])
        self.assertFalse(bom.extra["tree_has_children"])
        self.assertEqual(bom.extra["tree_path"], "/0")
        # 后续节点从 BOM 之后开始，路径序号依次后移
        self.assertEqual(result.root.children[1].offset, 3)
        self.assertEqual(result.root.children[2].extra["tree_path"], "/2")

    def test_xml_bom_before_element_only(self):
        result = self._xml(self.BOM + b"<root/>")
        self.assertEqual([c.name for c in result.root.children], ["bom", "element"])
        self.assertEqual(result.root.children[1].label, "root")
        self.assertEqual(result.root.children[1].offset, 3)

    def test_xml_bom_node_has_no_text_value(self):
        payload = self.BOM + b"<root/>"
        # BOM 不是文本节点：不能当作有子项，展开值为空
        with self.assertRaises(ValueError):
            self._xml(payload, pointer="/0")
        result = self._xml(payload, pointer="/0", want_value=True)
        self.assertEqual(result.value, "")
        self.assertEqual(result.root.offset, 0)
        self.assertEqual(result.root.length, 3)

    def test_xml_bom_keeps_element_text(self):
        payload = self.BOM + b"<root><item>hi</item></root>"
        self.assertEqual(
            [c.label for c in self._xml(payload, pointer="/1").root.children],
            ["item"],
        )
        text = self._xml(payload, pointer="/1/0/0", want_value=True)
        self.assertEqual(text.root.name, "text")
        self.assertEqual(text.value, "hi")

    def test_xml_leading_whitespace_is_not_a_row(self):
        result = self._xml(b"\n\n  <?xml version=\"1.0\"?>\n<root/>\n\n")
        self.assertEqual(
            [c.name for c in result.root.children],
            ["processing-instruction", "element"],
        )
        bom_free = self._xml(self.BOM + b"\n\n<root/>\n")
        self.assertEqual([c.name for c in bom_free.root.children], ["bom", "element"])

    def test_html_bom_is_own_node(self):
        payload = self.BOM + b"<!DOCTYPE html>\n<html><body><p>x</p></body></html>\n"
        result = self._html(payload)
        self.assertEqual(
            [c.name for c in result.root.children], ["bom", "doctype", "element"]
        )
        bom = result.root.children[0]
        self.assertEqual(bom.label, "BOM")
        self.assertEqual((bom.offset, bom.length), (0, 3))
        self.assertEqual(result.root.children[1].offset, 3)
        # HTML 树形展开不受 BOM 影响
        body = self._html(payload, pointer="/2/0").root.children
        self.assertEqual([c.label for c in body], ["p"])

    def test_html_leading_whitespace_is_not_a_row(self):
        result = self._html(b"\n\n<!DOCTYPE html>\n<html></html>\n")
        self.assertEqual([c.name for c in result.root.children], ["doctype", "element"])

    def test_css_bom_is_own_node(self):
        payload = self.BOM + b".a { color: red; }\n"
        result = _build_bytes(css_tree, ".css", payload)
        self.assertEqual([c.name for c in result.root.children], ["bom", "rule"])

        bom = result.root.children[0]
        self.assertEqual(bom.label, "BOM")
        self.assertEqual((bom.offset, bom.length), (0, 3))
        self.assertIn("EF BB BF", bom.description)
        self.assertFalse(bom.extra["tree_container"])
        self.assertFalse(bom.extra["tree_has_children"])

        # 首个规则标签不再带不可见的 U+FEFF，且区间从 BOM 之后开始
        rule = result.root.children[1]
        self.assertEqual(rule.label, ".a")
        self.assertEqual(rule.offset, 3)
        self.assertEqual(rule.extra["tree_path"], "/1")
        decls = _build_bytes(css_tree, ".css", payload, pointer="/1").root.children
        self.assertEqual(
            [(c.label, c.description) for c in decls], [("color", "red")]
        )

    def test_css_bom_before_at_rules(self):
        payload = self.BOM + b'@charset "utf-8";\n@media (max-width: 640px) { .a { top: 0 } }\n'
        result = _build_bytes(css_tree, ".css", payload)
        self.assertEqual(
            [(c.name, c.label) for c in result.root.children],
            [
                ("bom", "BOM"),
                ("at-rule", '@charset "utf-8"'),
                ("at-rule", "@media (max-width: 640px)"),
            ],
        )
        self.assertEqual(result.root.children[1].offset, 3)

    def test_css_bom_node_has_no_children_or_value(self):
        payload = self.BOM + b".a { color: red; }\n"
        with self.assertRaises(ValueError):
            _build_bytes(css_tree, ".css", payload, pointer="/0")
        result = _build_bytes(css_tree, ".css", payload, pointer="/0", want_value=True)
        self.assertEqual(result.value, "")
        self.assertEqual((result.root.offset, result.root.length), (0, 3))

    def test_css_without_bom_starts_at_zero(self):
        result = _build_bytes(css_tree, ".css", b".a { color: red; }\n")
        self.assertEqual([c.name for c in result.root.children], ["rule"])
        self.assertEqual(result.root.children[0].label, ".a")
        self.assertEqual(result.root.children[0].offset, 0)


CSS_SAMPLE = """@charset "utf-8";
/* 注释里的 { 不是块 */
@import url("base.css");
:root { --gap: 12px; }
.card, .panel:hover {
  color: #333;
  background: url(data:image/png;base64,AAA;BBB);
}
@media (max-width: 640px) {
  .card { padding: 4px; }
  .card .title { font-size: 12px; }
}
"""


class CssStructureTest(unittest.TestCase):
    def _css(self, payload: str, **kwargs):
        return _build(css_tree, ".css", payload, **kwargs)

    def test_top_level_rules(self):
        result = self._css(CSS_SAMPLE)
        self.assertEqual(result.format, "css")
        self.assertFalse(result.has_more)
        labels = [c.label for c in result.root.children]
        self.assertEqual(
            labels,
            [
                '@charset "utf-8"',
                '@import url("base.css")',
                ":root",
                ".card, .panel:hover",
                "@media (max-width: 640px)",
            ],
        )
        types = [c.name for c in result.root.children]
        self.assertEqual(
            types, ["at-rule", "at-rule", "rule", "rule", "at-rule"]
        )

    def test_rule_declarations(self):
        result = self._css(CSS_SAMPLE, pointer="/3")
        self.assertEqual(result.root.label, ".card, .panel:hover")
        decls = [(c.label, c.description) for c in result.root.children]
        self.assertEqual(
            decls,
            [
                ("color", "#333"),
                ("background", "url(data:image/png;base64,AAA;BBB)"),
            ],
        )
        self.assertEqual(result.root.children[0].name, "declaration")

    def test_media_nested_rules(self):
        media = self._css(CSS_SAMPLE, pointer="/4")
        self.assertEqual([c.label for c in media.root.children], [".card", ".card .title"])
        inner = self._css(CSS_SAMPLE, pointer="/4/1")
        self.assertEqual(
            [(c.label, c.description) for c in inner.root.children],
            [("font-size", "12px")],
        )

    def test_css_nesting_block(self):
        payload = ".a { color: red; &:hover { color: blue; } .b { top: 0 } }"
        result = self._css(payload, pointer="/0")
        labels = [c.label for c in result.root.children]
        self.assertEqual(labels, ["color", "&:hover", ".b"])
        nested = self._css(payload, pointer="/0/1")
        self.assertEqual(
            [(c.label, c.description) for c in nested.root.children],
            [("color", "blue")],
        )

    def test_comments_and_strings_are_not_blocks(self):
        payload = '/* { } */ .a::after { content: "}{;"; }'
        result = self._css(payload)
        self.assertEqual([c.label for c in result.root.children], [".a::after"])
        decls = self._css(payload, pointer="/0").root.children
        self.assertEqual([c.label for c in decls], ["content"])
        self.assertEqual(decls[0].description, '"}{;"')

    def test_unclosed_block_does_not_fail(self):
        result = self._css(".a { color: red")
        self.assertEqual([c.label for c in result.root.children], [".a"])
        decls = self._css(".a { color: red", pointer="/0").root.children
        self.assertEqual([c.label for c in decls], ["color"])

    def test_missing_path(self):
        with self.assertRaises(ValueError):
            self._css(CSS_SAMPLE, pointer="/9")


class LargeFileTest(unittest.TestCase):
    """大文件首屏只解析一层，且响应时间有上界。"""

    def test_large_xml_first_screen(self):
        count = 20_000
        payload = "<root>" + "".join(
            f'<item id="{n}"><name>n{n}</name></item>' for n in range(count)
        ) + "</root>"
        started = time.perf_counter()
        result = _build(markup_tree, ".xml", payload, mode="xml", pointer="/0", limit=100)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(result.root.children), 100)
        self.assertTrue(result.has_more)
        self.assertEqual(result.next_offset, 100)
        self.assertLess(elapsed, 3.0)

    def test_large_html_first_screen(self):
        count = 20_000
        payload = "<html><body>" + "".join(
            f"<div class='row'><span>{n}</span></div>" for n in range(count)
        ) + "</body></html>"
        started = time.perf_counter()
        result = _build(
            markup_tree, ".html", payload, mode="html", pointer="/0/0", limit=100
        )
        elapsed = time.perf_counter() - started
        self.assertEqual(len(result.root.children), 100)
        self.assertTrue(result.has_more)
        self.assertLess(elapsed, 3.0)

    def test_large_css_first_screen(self):
        count = 20_000
        payload = "".join(
            f".c{n} {{ color: #00{n % 10}{n % 7}{n % 5}; margin: {n}px; }}\n"
            for n in range(count)
        )
        started = time.perf_counter()
        result = _build(css_tree, ".css", payload, limit=100)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(result.root.children), 100)
        self.assertTrue(result.has_more)
        self.assertLess(elapsed, 3.0)


if __name__ == "__main__":
    unittest.main()
