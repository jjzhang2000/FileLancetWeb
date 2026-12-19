"""JSON 惰性结构适配器测试：按路径展开、分页与完整取值。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也应用 .tmp/tmp 临时目录

from app.structure.adapters import json_tree  # noqa: E402


class JsonTreeTest(unittest.TestCase):
    def _build(self, payload, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.json"
            path.write_text(
                payload if isinstance(payload, str) else json.dumps(payload),
                encoding="utf-8",
            )
            return json_tree.build_result(path, **kwargs)

    def test_top_level_object(self):
        result = self._build(
            {
                "name": "demo",
                "count": 3,
                "ok": True,
                "none": None,
                "items": [1, 2],
                "meta": {"a": 1},
            }
        )

        self.assertEqual(result.format, "json")
        self.assertEqual(result.kind.value, "tree")
        self.assertFalse(result.has_more)
        children = result.root.children
        self.assertEqual([c.label for c in children], [
            "name", "count", "ok", "none", "items", "meta",
        ])
        types = {c.label: c.extra["json_type"] for c in children}
        self.assertEqual(types["name"], "string")
        self.assertEqual(types["count"], "number")
        self.assertEqual(types["ok"], "boolean")
        self.assertEqual(types["none"], "null")
        self.assertEqual(types["items"], "array")
        self.assertEqual(types["meta"], "object")
        self.assertEqual(children[0].description, '"demo"')

    def test_array_paging(self):
        result = self._build(list(range(150)), limit=100)
        self.assertEqual(len(result.root.children), 100)
        self.assertTrue(result.has_more)
        self.assertEqual(result.next_offset, 100)

        second = self._build(
            list(range(150)), offset=100, limit=100
        )
        self.assertEqual(len(second.root.children), 50)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[-1].label, "149")

    def test_expand_nested_pointer(self):
        result = self._build({"a": {"b": [{"c": "x"}]}}, pointer="/a/b/0")
        self.assertEqual(result.root.extra["json_type"], "object")
        self.assertEqual([c.label for c in result.root.children], ["c"])
        self.assertEqual(
            result.root.children[0].extra["json_path"], "/a/b/0/c"
        )

    def test_pointer_escapes(self):
        result = self._build({"a/b": {"~key": 1}})
        child = result.root.children[0]
        self.assertEqual(child.label, "a/b")
        self.assertEqual(child.extra["json_path"], "/a~1b")

        nested = self._build({"a/b": {"~key": 1}}, pointer="/a~1b")
        self.assertEqual([c.label for c in nested.root.children], ["~key"])

    def test_long_string_preview_and_value(self):
        text = "长" * 500
        result = self._build({"text": text})
        node = result.root.children[0]
        self.assertTrue(node.extra["json_truncated"])
        self.assertLess(len(node.description), len(text))

        full = self._build({"text": text}, pointer="/text", want_value=True)
        self.assertEqual(full.value, text)
        self.assertFalse(full.value_truncated)

    def test_escaped_string_preview(self):
        result = self._build({"s": 'line1\nline2\t"quote"'})
        node = result.root.children[0]
        self.assertIn("line1\nline2", node.description)

    def test_empty_containers(self):
        result = self._build({"o": {}, "a": []})
        types = {c.label: c.extra for c in result.root.children}
        self.assertFalse(types["o"]["json_has_children"])
        self.assertTrue(types["o"]["json_container"])
        self.assertEqual(types["o"]["json_type"], "object")
        self.assertFalse(types["a"]["json_has_children"])

    def test_invalid_json(self):
        with self.assertRaises(ValueError):
            self._build('{"a": 1,}')

    def test_missing_path(self):
        with self.assertRaises(ValueError):
            self._build({"a": 1}, pointer="/nope")


if __name__ == "__main__":
    unittest.main()
