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
from app.services import analysis_service  # noqa: E402
from app.structure import registry  # noqa: E402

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

    def test_non_utf8_text_detected_as_plain(self):
        # GBK 无法按 UTF-8 解码，但控制字符占比低，仍应归为文本，避免误报告警
        info = self.detect("gbk.txt", "中文内容".encode("gbk"))
        self.assertEqual(info["mime_type_detected"], "text/plain")
        self.assertFalse(info["mime_mismatch"])

    def test_binary_disguised_html_flags(self):
        # 高熵二进制 + NUL 字节，扩展名却是 .html
        content = bytes(range(256)) * 2
        info = self.detect("index.html", content)
        self.assertEqual(info["mime_type"], "text/html")
        self.assertEqual(
            info["mime_type_detected"], file_service.BINARY_MIME
        )
        self.assertTrue(info["mime_mismatch"])

    def test_utf16_html_with_bom_detected(self):
        info = self.detect(
            "page.html", "<html><body>你好</body></html>".encode("utf-16")
        )
        self.assertIn(
            info["mime_type_detected"], {"text/plain", "application/xml"}
        )
        self.assertFalse(info["mime_mismatch"])

    def test_utf16le_html_without_bom_detected(self):
        info = self.detect(
            "page.html",
            "<html><body>HELLO</body></html>".encode("utf-16-le"),
        )
        self.assertIn(
            info["mime_type_detected"], {"text/plain", "application/xml"}
        )
        self.assertFalse(info["mime_mismatch"])

    def test_utf8_bom_json_detected(self):
        info = self.detect("data.json", '\ufeff{"a":1}'.encode("utf-8"))
        self.assertEqual(info["mime_type_detected"], "application/json")
        self.assertFalse(info["mime_mismatch"])

    def test_empty_file_not_mismatch(self):
        info = self.detect("empty.html", b"")
        self.assertIsNone(info["mime_type_detected"])
        self.assertFalse(info["mime_mismatch"])


class BinaryFallbackTest(unittest.TestCase):
    """二进制内容不再按文本扩展名做结构解析。"""

    def test_binary_html_uses_bytes_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.html"
            path.write_bytes(bytes(range(256)) * 2)
            info = file_service._detect_type_info(path, "index.html")
            self.assertEqual(info["mime_type_detected"], file_service.BINARY_MIME)

            spec = registry.match(
                "index.html", info["mime_type"], info["mime_type_detected"]
            )
            self.assertEqual(spec.id, "binary")

            result = analysis_service.analyze(
                path,
                "index.html",
                info["mime_type"],
                info["mime_type_detected"],
            )
            self.assertEqual(result.structure_kind.value, "bytes")
            self.assertFalse(result.structure_available)
            self.assertIsNone(result.encoding)

    def test_png_renamed_html_uses_bytes_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.html"
            path.write_bytes(PNG_1PX)
            info = file_service._detect_type_info(path, "index.html")
            self.assertEqual(info["mime_type_detected"], "image/png")
            self.assertTrue(info["mime_mismatch"])
            spec = registry.match(
                "index.html", info["mime_type"], info["mime_type_detected"]
            )
            self.assertEqual(spec.id, "binary")

    def test_png_extension_matches_png_format(self):
        spec = registry.match("photo.png", "image/png", "image/png")
        self.assertEqual(spec.id, "png")
        self.assertIsNotNone(spec.paged_builder)

    def test_text_html_still_uses_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "page.html"
            path.write_bytes(b"<html><body>hi</body></html>\n")
            info = file_service._detect_type_info(path, "page.html")
            spec = registry.match(
                "page.html", info["mime_type"], info["mime_type_detected"]
            )
            self.assertEqual(spec.kind.value, "list")
            self.assertIsNotNone(spec.paged_builder)


if __name__ == "__main__":
    unittest.main()
