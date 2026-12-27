"""端到端接口回归：二进制伪装文本、非法编码请求。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402  应用 .tmp/tmp 临时目录

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import file_service, stats_service  # noqa: E402

# 高熵二进制：NUL 字节 + 非法 UTF-8 序列，和备份盘里那份 index.html 同类
BINARY_BLOB = bytes(range(256)) * 2


class FileApiTest(unittest.TestCase):
    def setUp(self):
        # 上传接口会累加站点计数；测试里屏蔽，避免污染本地 .data/stats.json
        patcher = mock.patch.object(stats_service, "increment_analyzed_files")
        patcher.start()
        self.addCleanup(patcher.stop)

        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.addCleanup(self._cleanup_files)

    def _cleanup_files(self):
        for entry in list(file_service._file_registry.values()):
            entry["path"].unlink(missing_ok=True)
        file_service._file_registry.clear()

    def _upload(self, filename: str, content: bytes) -> str:
        resp = self.client.post(
            "/api/file/upload",
            files={"file": (filename, content, "application/octet-stream")},
        )
        self.assertEqual(resp.status_code, 200)
        return resp.json()["id"]

    def test_binary_html_uses_bytes_fallback(self):
        file_id = self._upload("index.html", BINARY_BLOB)

        meta = self.client.get(f"/api/file/{file_id}/meta").json()
        self.assertEqual(meta["mime_type"], "text/html")
        self.assertEqual(meta["mime_type_detected"], "application/octet-stream")
        self.assertTrue(meta["mime_mismatch"])

        analysis = self.client.get(f"/api/file/{file_id}/analysis").json()
        self.assertEqual(analysis["structure_kind"], "bytes")
        self.assertFalse(analysis["structure_available"])
        self.assertIsNone(analysis["encoding"])

        # 二进制走字节兜底，不再提供结构解析
        self.assertEqual(
            self.client.get(f"/api/file/{file_id}/structure").status_code, 400
        )
        self.assertEqual(
            self.client.get(f"/api/file/{file_id}/hex").status_code, 200
        )

    def test_utf16_without_bom_returns_400(self):
        file_id = self._upload(
            "page.html", b"<html><body>hello</body></html>\n"
        )
        for path in ("text", "text/full", "stats"):
            with self.subTest(path=path):
                resp = self.client.get(
                    f"/api/file/{file_id}/{path}",
                    params={"encoding": "utf-16"},
                )
                self.assertEqual(resp.status_code, 400)
                # 错误 detail 已统一为 {code, message, message_en, params}
                detail = resp.json()["detail"]
                self.assertEqual(detail["code"], "TEXT_DECODE_ERROR")
                self.assertIn("无法按 utf-16 解码", detail["message"])
                self.assertIn("Cannot decode this file as utf-16", detail["message_en"])

        self.assertEqual(
            self.client.get(
                f"/api/file/{file_id}/text", params={"encoding": "utf-8"}
            ).status_code,
            200,
        )

    def test_unknown_encoding_returns_400(self):
        file_id = self._upload("page.html", b"<html><body>hello</body></html>\n")
        resp = self.client.get(
            f"/api/file/{file_id}/text", params={"encoding": "no-such-encoding"}
        )
        self.assertEqual(resp.status_code, 400)
        detail = resp.json()["detail"]
        self.assertEqual(detail["code"], "TEXT_ENCODING_UNSUPPORTED")
        self.assertIn("不支持的编码", detail["message"])
        self.assertIn("Unsupported encoding", detail["message_en"])


if __name__ == "__main__":
    unittest.main()
