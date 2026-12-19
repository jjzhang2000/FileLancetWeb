"""扩展名推导、内容检测与「类型不符」判定的回归测试。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402  让 unittest 入口也应用 .tmp/tmp 临时目录与共享 fixture

from app.services import file_service  # noqa: E402

# 1x1 PNG，用于验证「图片改名成文本扩展名」仍能识别出来
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class MimeMismatchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def detect(self, filename: str, content: bytes) -> dict:
        path = self.dir / filename
        path.write_bytes(content)
        return file_service._detect_type_info(path, filename)

    def test_utf8_json_not_mismatch(self):
        content = json.dumps(
            {"名称": "文件手术刀", "tags": ["json", "文本"]},
            ensure_ascii=False,
            indent=2,
        ).encode("utf-8")
        info = self.detect("package.json", content)
        self.assertEqual(info["mime_type"], "application/json")
        self.assertEqual(info["mime_type_detected"], "application/json")
        self.assertFalse(info["mime_mismatch"])

    def test_large_json_not_mismatch(self):
        # 超过嗅探窗口的 JSON 只读开头，需按结构特征判断；fixture 在 .tmp/fixtures 只生成一次
        path = conftest.ensure_large_json(2000)
        self.assertGreater(path.stat().st_size, file_service.SNIFF_BYTES)
        info = file_service._detect_type_info(path, "large.json")
        self.assertEqual(info["mime_type_detected"], "application/json")
        self.assertFalse(info["mime_mismatch"])

    def test_csv_not_mismatch(self):
        info = self.detect("data.csv", "id,name\n1,alice\n2,bob\n".encode("utf-8"))
        self.assertEqual(info["mime_type"], "text/csv")
        self.assertFalse(info["mime_mismatch"])

    def test_typescript_not_mismatch(self):
        info = self.detect("main.ts", "export const answer: number = 42;\n".encode("utf-8"))
        self.assertEqual(info["mime_type"], "text/typescript")
        self.assertFalse(info["mime_mismatch"])

    def test_svg_not_mismatch(self):
        content = (
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<rect width="1" height="1"/></svg>\n'
        ).encode("utf-8")
        info = self.detect("icon.svg", content)
        self.assertEqual(info["mime_type"], "image/svg+xml")
        self.assertFalse(info["mime_mismatch"])

    def test_plain_text_formats_not_mismatch(self):
        cases = {
            "readme.md": "# 标题\n\n正文段落\n",
            "page.html": "<!DOCTYPE html><html><body>hi</body></html>\n",
            "style.css": ".app { color: #fff; }\n",
            "app.js": "console.log('hi');\n",
            "feed.xml": '<?xml version="1.0"?>\n<root><item>1</item></root>\n',
        }
        for filename, text in cases.items():
            with self.subTest(filename=filename):
                info = self.detect(filename, text.encode("utf-8"))
                self.assertFalse(info["mime_mismatch"])

    def test_png_renamed_txt_still_flags(self):
        info = self.detect("renamed.txt", PNG_1PX)
        self.assertEqual(info["mime_type_detected"], "image/png")
        self.assertTrue(info["mime_mismatch"])

    def test_yaml_with_image_content_flags(self):
        info = self.detect("config.yaml", PNG_1PX)
        # 修复盲区：.yaml 不再退化为 application/octet-stream，可参与比较
        self.assertEqual(info["mime_type"], "application/yaml")
        self.assertEqual(info["mime_type_detected"], "image/png")
        self.assertTrue(info["mime_mismatch"])

    def test_text_extensions_missing_in_mimetypes(self):
        expected = {
            "a.toml": "application/toml",
            "a.jsonl": "application/x-ndjson",
            "a.ndjson": "application/x-ndjson",
            "a.yml": "application/yaml",
            "a.jsonc": "application/json",
            "a.geojson": "application/geo+json",
        }
        for filename, mime in expected.items():
            with self.subTest(filename=filename):
                self.assertEqual(file_service._guess_mime(filename), mime)

    def test_xml_content_detected(self):
        info = self.detect(
            "feed.xml",
            '<?xml version="1.0" encoding="UTF-8"?>\n<root/>\n'.encode("utf-8"),
        )
        self.assertEqual(info["mime_type_detected"], "application/xml")
        self.assertFalse(info["mime_mismatch"])

    def test_non_utf8_text_not_detected(self):
        info = self.detect("gbk.txt", "中文内容".encode("gbk"))
        self.assertIsNone(info["mime_type_detected"])
        self.assertFalse(info["mime_mismatch"])


if __name__ == "__main__":
    unittest.main()
