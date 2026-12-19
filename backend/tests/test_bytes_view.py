"""统一 hexdump 格式化测试：Hex 视图与结构树字节节点共用同一实现。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.services import bytes_view  # noqa: E402
from app.structure.adapters import lazy_common, png  # noqa: E402

SAMPLE = bytes.fromhex("89504E470D0A1A0A0000000D49484452")


def expected_line(address: str, hex_part: str, ascii_part: str) -> str:
    return f"{address}  {hex_part}  | {ascii_part} "


def png_chunk(name: bytes, data: bytes) -> bytes:
    body = name + data
    return (
        struct.pack(">I", len(data)) + body
        + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    )


class HexDumpLayoutTest(unittest.TestCase):
    """行格式：地址列 + 16 字节（前 8/后 8 用 " - " 分隔）+ ASCII 列。"""

    def test_full_row_layout(self):
        line = bytes_view.format_hexdump(SAMPLE)
        self.assertEqual(
            line,
            expected_line(
                "00000000",
                "89 50 4E 47 0D 0A 1A 0A - 00 00 00 0D 49 48 44 52",
                ".PNG........IHDR",
            ),
        )
        # ASCII 列左侧有 "|"、左右各留一个空格，行末不加闭合的 "|"
        self.assertIn("  | .PNG", line)
        self.assertTrue(line.endswith("IHDR "))
        self.assertFalse(line.endswith("|"))

    def test_short_row_is_padded(self):
        line = bytes_view.format_hexdump(b"ABC")
        self.assertEqual(
            line,
            expected_line(
                "00000000",
                "41 42 43".ljust(23) + " - " + " " * 23,
                "ABC" + " " * 13,
            ),
        )
        self.assertEqual(len(line), len(bytes_view.format_hexdump(SAMPLE)))

    def test_address_column_and_row_count(self):
        data = bytes(48)
        lines = bytes_view.format_hexdump(data, 0x120).split("\n")
        self.assertEqual(len(lines), 3)
        self.assertEqual([line[:8] for line in lines], ["00000120", "00000130", "00000140"])

    def test_non_printable_becomes_dot(self):
        line = bytes_view.format_hexdump(bytes([0x00, 0x1F, 0x7F, 0x20, 0x7E]))
        self.assertIn("| ... ~", line)
        self.assertTrue(line.endswith("~" + " " * 12))

    def test_range_uses_absolute_offset(self):
        data = bytes(range(64))
        text = bytes_view.format_range(data, 32, 16, 1024)
        self.assertEqual(len(text.split("\n")), 1)
        self.assertTrue(text.startswith("00000020  "))

    def test_unaligned_offset_aligns_with_hex_rows(self):
        data = bytes(range(20))
        lines = bytes_view.format_hexdump(data, 6).split("\n")
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(lines[0]), 80)
        # 首行从 16 字节边界开始，起始 6 个位置留空，与 Hex 视图的列位置一致
        self.assertTrue(lines[0].startswith("00000000" + "  " + " " * 18 + "00 01"))
        self.assertTrue(lines[1].startswith("00000010  "))
        # 偏移 6 的字节落在与整行 Hex 相同的列；分隔与 ASCII 列位置也一致
        self.assertEqual(lines[0][33:36], " - ")
        self.assertEqual(lines[0][61:63], "| ")
        aligned = bytes_view.format_hexdump(b"\x00" * 6 + data[:10], 0).split("\n")[0]
        self.assertEqual(lines[0][28:59], aligned[28:59])

    def test_range_appends_ellipsis_when_clipped(self):
        text = bytes_view.format_range(bytes(2048), 0, 2048, 1024)
        self.assertEqual(len(text.split("\n")), 64)
        self.assertTrue(text.endswith(" …"))

    def test_one_kilobyte_boundary(self):
        exact = bytes_view.format_range(bytes(1024), 0, 1024, 1024)
        self.assertFalse(exact.endswith(" …"))
        self.assertEqual(len(exact.split("\n")), 64)

        over = bytes_view.format_range(bytes(1025), 0, 1025, 1024)
        self.assertTrue(over.endswith(" …"))
        self.assertEqual(len(over.split("\n")), 64)

        huge = bytes_view.format_range(bytes(10_000_000), 0, 10_000_000, 1024)
        self.assertEqual(len(huge.split("\n")), 64)

    def test_read_hex_returns_dump(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.bin"
            path.write_bytes(bytes(range(256)) * 2)
            result = bytes_view.read_hex(path, 0, 256)
            self.assertEqual(result["offset"], 0)
            self.assertEqual(len(result["dump"].split("\n")), 16)
            self.assertTrue(result["dump"].startswith("00000000  00 01 02 03"))

            second = bytes_view.read_hex(path, 256, 256)
            self.assertTrue(second["dump"].startswith("00000100  00 01 02 03"))


class HexDescriptorTest(unittest.TestCase):
    """字节节点描述：1K 内给真实长度，超出补「仅显示前 1K」并标截断。"""

    def test_within_limit(self):
        self.assertEqual(lazy_common.hex_descriptor(1024), ("1024 B", False))
        self.assertEqual(lazy_common.hex_descriptor(3, "3 B"), ("3 B", False))

    def test_over_limit(self):
        text, truncated = lazy_common.hex_descriptor(1025)
        self.assertTrue(truncated)
        self.assertIn("1025 B", text)
        self.assertIn("仅显示前 1K", text)

    def test_custom_description_keeps_total_length(self):
        text, truncated = lazy_common.hex_descriptor(5_000_000, "压缩图像数据（5000000 B）")
        self.assertTrue(truncated)
        self.assertIn("5000000 B", text)
        self.assertIn("仅显示前 1K", text)


class PngDataNodeBoundaryTest(unittest.TestCase):
    """PNG Data 节点：1K 边界处的预览行数与提示。"""

    def build(self, payload: int) -> bytes:
        ihdr = png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        return (
            b"\x89PNG\r\n\x1a\n" + ihdr
            + png_chunk(b"IDAT", bytes(payload))
            + png_chunk(b"IEND", b"")
        )

    def test_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            for payload in (1024, 1025, 4096):
                path = Path(tmp) / f"sample-{payload}.png"
                path.write_bytes(self.build(payload))
                data_nodes = png.build_result(path, "/2/0", 0, 100, False).root.children
                node = data_nodes[0]
                self.assertEqual(node.label, "Data")
                self.assertEqual(node.length, payload)
                lead = node.offset % 16
                self.assertEqual(
                    len(node.preview.split("\n")),
                    (min(payload, 1024) + lead + 15) // 16,
                )
                if payload > 1024:
                    self.assertTrue(node.extra["tree_truncated"])
                    self.assertIn("仅显示前 1K", node.description)
                    self.assertTrue(node.preview.endswith(" …"))
                else:
                    self.assertFalse(node.extra["tree_truncated"])
                    self.assertIn("1024 B", node.description)
                    self.assertFalse(node.preview.endswith(" …"))


if __name__ == "__main__":
    unittest.main()
