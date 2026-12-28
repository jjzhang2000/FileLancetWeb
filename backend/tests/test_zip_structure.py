"""ZIP 惰性结构适配器测试：中央目录、条目分页、取值与容错。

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
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.services import analysis_service, file_service  # noqa: E402
from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import zip_tree  # noqa: E402


# ---------------------------------------------------------------------------
# ZIP 构造
# ---------------------------------------------------------------------------


def build_zip(entries, comment: bytes = b"") -> bytes:
    """按 (名称, 数据, 压缩方式) 列表构造 ZIP，时间戳固定以便断言。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data, method in entries:
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 24, 10, 30, 0))
            info.compress_type = method
            archive.writestr(info, data)
        if comment:
            archive.comment = comment
    return buffer.getvalue()


def sample_zip_bytes() -> bytes:
    """良构压缩包：目录条目 + 存储/压缩的文本条目。"""
    return build_zip([
        ("docs/", b"", zipfile.ZIP_STORED),
        ("docs/readme.txt", b"hello zip\n" * 3, zipfile.ZIP_DEFLATED),
        ("data/config.json", b'{"name": "FileLancet"}', zipfile.ZIP_DEFLATED),
        ("docs/notes.md", "长文本".encode("utf-8") * 200, zipfile.ZIP_DEFLATED),
    ], comment=b"filelancet")


def many_entries_zip_bytes(count: int = 300) -> bytes:
    return build_zip([
        (f"items/item-{index:04d}.txt", b"payload", zipfile.ZIP_DEFLATED)
        for index in range(count)
    ])


def large_zip_bytes() -> bytes:
    """20000 个存储条目的压缩包（约 5 MB），用于大包首屏与分页测试。"""
    return build_zip([
        (f"bulk/file-{index:05d}.bin", bytes([index % 256]) * 256, zipfile.ZIP_STORED)
        for index in range(20_000)
    ])


def encrypted_zip() -> bytes:
    """把本地头与中央目录条目的「加密」标志位置 1。"""
    raw = bytearray(build_zip([("secret.txt", b"top secret", zipfile.ZIP_STORED)]))
    central = raw.find(b"PK\x01\x02")
    raw[central + 8] |= 0x01
    local = raw.find(b"PK\x03\x04")
    raw[local + 6] |= 0x01
    return bytes(raw)


def out_of_range_zip() -> bytes:
    """中央目录里的本地头偏移指向文件末尾之外。"""
    raw = bytearray(build_zip([("a.txt", b"abc", zipfile.ZIP_STORED)]))
    central = raw.find(b"PK\x01\x02")
    struct.pack_into("<I", raw, central + 42, 0x00FFFFF0)
    return bytes(raw)


def bad_crc_zip() -> bytes:
    """存储条目的中央目录 CRC 与数据不符。"""
    raw = bytearray(build_zip([("a.txt", b"abc", zipfile.ZIP_STORED)]))
    central = raw.find(b"PK\x01\x02")
    struct.pack_into("<I", raw, central + 16, 0)
    return bytes(raw)


def broken_central_zip() -> bytes:
    """EOCD 记录的中央目录偏移越界。"""
    raw = bytearray(build_zip([("a.txt", b"abc", zipfile.ZIP_STORED)]))
    eocd = raw.rfind(b"PK\x05\x06")
    struct.pack_into("<I", raw, eocd + 16, 0x00FFFFF0)
    return bytes(raw)


def truncated_zip() -> bytes:
    """去掉 EOCD：只剩本地头与中央目录。"""
    raw = build_zip([("a.txt", b"abc", zipfile.ZIP_STORED)])
    return raw[: raw.rfind(b"PK\x05\x06")]


def zip64_zip() -> bytes:
    """EOCD 字段全部置为全 1，真实值放进 Zip64 EOCD 与其定位记录。"""
    base = build_zip([("a.txt", b"zip64", zipfile.ZIP_STORED)])
    eocd = base.rfind(b"PK\x05\x06")
    entries = struct.unpack_from("<H", base, eocd + 10)[0]
    cd_size, cd_offset = struct.unpack_from("<II", base, eocd + 12)
    body = base[:eocd]
    record = struct.pack(
        "<IQHHIIQQQQ",
        0x06064B50, 44, 45, 45, 0, 0,
        entries, entries, cd_size, cd_offset,
    )
    locator = struct.pack("<IIQI", 0x07064B50, 0, len(body), 1)
    end = struct.pack(
        "<IHHHHIIH", 0x06054B50, 0, 0, 0xFFFF, 0xFFFF,
        0xFFFFFFFF, 0xFFFFFFFF, 0,
    )
    return body + record + locator + end


class _TempCase(unittest.TestCase):
    """每个用例一个临时目录（.tmp/tmp 下，由 conftest 统一指定）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str = "sample.zip") -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def build(self, content: bytes, **kwargs):
        return zip_tree.build_result(self.write(content), **kwargs)

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]

    def entry_index(self, result, label: str) -> int:
        return self.labels(result.root.children).index(label)


class ZipDirectoryTest(_TempCase):
    """根节点与中央目录：签名、条目字段、目录条目、取值。"""

    def test_root_lists_signature_central_directory_and_eocd(self):
        content = sample_zip_bytes()
        result = self.build(content)

        self.assertEqual(result.format, "zip")
        self.assertEqual(result.path, "")
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "中央目录", "中央目录结束记录"],
        )
        self.assertEqual(result.root.children[0].offset, 0)
        self.assertEqual(result.root.children[0].extra["tree_type"], "signature")
        self.assertIn("ZIP 本地文件头签名", result.root.children[0].description)
        self.assertEqual(result.total_size, len(content))

        central = result.root.children[1]
        self.assertEqual(central.extra["tree_type"], "central-directory")
        self.assertIn("4 个条目", central.description)
        self.assertIn("条目取自中央目录", central.description)
        self.assertTrue(central.extra["tree_has_children"])

    def test_entries_carry_name_sizes_crc_and_offset(self):
        content = sample_zip_bytes()
        entries = self.build(content, pointer="/1").root.children
        self.assertEqual(
            self.labels(entries),
            ["docs/", "docs/readme.txt", "data/config.json", "docs/notes.md"],
        )

        folder = entries[0]
        self.assertEqual(folder.extra["tree_type"], "folder")
        self.assertFalse(folder.extra["tree_has_children"])

        readme = entries[1]
        self.assertEqual(readme.extra["tree_type"], "entry")
        self.assertIn("deflate", readme.description)
        self.assertIn("CRC ", readme.description)
        self.assertIn("2026-12-24 10:30", readme.description)
        self.assertGreater(readme.offset, 0)

        # 条目区间落在文件内，且能从本地头一路覆盖到数据区结束
        for entry in entries:
            self.assertGreaterEqual(entry.offset, 0)
            self.assertLessEqual(entry.offset + entry.length, len(content))

    def test_entry_children_have_no_inline_text(self):
        content = sample_zip_bytes()
        path = self.write(content)
        entries = self.build(content, pointer="/1").root.children
        notes_index = self.labels(entries).index("docs/notes.md")

        children = self.build(content, pointer=f"/1/{notes_index}").root.children
        # 树里只有本地文件头与数据节点，文本内容统一走节点框
        self.assertEqual(self.labels(children), ["本地文件头", "数据"])
        self.assertEqual(children[0].extra["tree_type"], "local-header")
        self.assertFalse(children[1].extra["tree_truncated"])
        self.assertIsInstance(children[1].extra["tree_data"], dict)
        self.assertEqual(
            children[1].description.startswith("压缩数据 "), True
        )

        preview = node_view.node_preview(
            zip_tree.build_result, path, f"/1/{notes_index}/1"
        )
        self.assertEqual(preview["kind"], "text")
        self.assertEqual(preview["text"], "长文本" * 200)
        self.assertFalse(preview["truncated"])

    def test_data_hex_is_read_on_demand(self):
        content = sample_zip_bytes()
        path = self.write(content)
        entries = self.build(content, pointer="/1").root.children
        readme = self.labels(entries).index("docs/readme.txt")

        hexed = node_view.node_hex(zip_tree.build_result, path, f"/1/{readme}/1", 0, 256)
        data_node = zip_tree.build_result(path, f"/1/{readme}", 0, 10, False).root.children[1]
        self.assertEqual(hexed["total_size"], data_node.length)
        # 地址列取文件绝对偏移并按 16 字节对齐，与文件级 Hex 视图口径一致
        aligned = hexed["absolute_offset"] - hexed["absolute_offset"] % 16
        self.assertTrue(hexed["dump"].startswith(f"{aligned:08x}"))

        # 存储条目的数据区就是原始字节
        stored_path = self.write(
            build_zip([("a.txt", b"hello", zipfile.ZIP_STORED)]), "stored.zip"
        )
        stored = node_view.node_hex(
            zip_tree.build_result, stored_path, "/1/0/1", 0, 256
        )
        self.assertIn("68 65 6C 6C 6F", stored["dump"])
        # 数据节点不再提供结构树内联值
        with self.assertRaises(LazyStructureError):
            zip_tree.build_result(path, f"/1/{readme}/1", 0, 100, True)

    def test_comment_in_eocd_description(self):
        result = self.build(sample_zip_bytes())
        record = result.root.children[2]
        self.assertIn("注释 10 B", record.description)
        self.assertEqual(record.length, 22 + 10)


def extra_field(tag: int, body: bytes) -> bytes:
    return struct.pack("<HH", tag, len(body)) + body


def manual_zip(extra: bytes, comment: bytes = b"") -> bytes:
    """手写单条目存储 ZIP：本地头/中央目录带同一份扩展字段。"""
    name = b"a.txt"
    payload = b"abc"
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    local = (
        b"PK\x03\x04"
        + struct.pack(
            "<HHHHHIIIHH",
            20, 0x0800, 0, 0x0021, 0x0021, crc, len(payload), len(payload),
            len(name), len(extra),
        )
        + name
        + extra
        + payload
    )
    central = (
        b"PK\x01\x02"
        + struct.pack(
            "<HHHHHHIIIHHHHHII",
            20, 20, 0x0800, 0, 0x0021, 0x0021, crc, len(payload), len(payload),
            len(name), len(extra), 0, 0, 0, 0, 0,
        )
        + name
        + extra
    )
    eocd = (
        b"PK\x05\x06"
        + struct.pack("<HHHHIIH", 0, 0, 1, 1, len(central), len(local), len(comment))
        + comment
    )
    return local + central + eocd


def fielded_zip() -> bytes:
    """带 0x5455 / 0x7875 / 0x7075 / 0x9901 与未知标签的扩展字段。"""
    timestamp = extra_field(
        0x5455, b"\x07" + struct.pack("<III", 1700000000, 1700000100, 1700000200)
    )
    unix = extra_field(
        0x7875,
        b"\x01\x04" + struct.pack("<I", 1000) + b"\x04" + struct.pack("<I", 1001),
    )
    name = "文档.txt".encode("utf-8")
    unicode_path = extra_field(
        0x7075, b"\x01" + struct.pack("<I", zlib.crc32(b"a.txt")) + name
    )
    aes = extra_field(0x9901, struct.pack("<H", 2) + b"AE" + b"\x03" + struct.pack("<H", 8))
    unknown = extra_field(0x1234, b"abcd")
    return manual_zip(timestamp + unix + unicode_path + aes + unknown)


class ZipFieldTest(_TempCase):
    """本地文件头字段、扩展字段与 EOCD 字段。"""

    def test_local_header_fields(self):
        result = self.build(manual_zip(b""), pointer="/1/0/0")
        labels = self.labels(result.root.children)
        self.assertEqual(
            labels,
            [
                "版本需求",
                "通用标志",
                "压缩方法",
                "修改时间",
                "修改日期",
                "CRC-32",
                "压缩大小",
                "原始大小",
                "名称长度",
                "扩展长度",
                "文件名",
            ],
        )
        fields = {node.label: node for node in result.root.children}
        self.assertEqual(fields["版本需求"].description, "20 (2.0)")
        self.assertIn("UTF-8 文件名", fields["通用标志"].description)
        self.assertEqual(fields["压缩方法"].description, "存储")
        self.assertEqual(fields["修改时间"].description, "00:01:02")
        self.assertEqual(fields["修改日期"].description, "1980-01-01")
        self.assertEqual(fields["文件名"].description, '"a.txt"')
        self.assertEqual(fields["压缩大小"].description, "3 B")

    def test_extra_fields_are_parsed(self):
        content = fielded_zip()
        header = self.build(content, pointer="/1/0/0").root.children
        extra = header[-1]
        self.assertEqual(extra.label, "扩展字段")
        self.assertIn("5 个字段", extra.description)

        labels = self.labels(self.build(content, pointer="/1/0/0/11").root.children)
        self.assertEqual(
            labels,
            ["扩展时间戳", "Unix UID/GID", "Unicode 路径", "AES 加密头", "0x1234"],
        )

        stamps = self.build(content, pointer="/1/0/0/11/0").root.children
        self.assertEqual(
            self.labels(stamps), ["标志", "修改时间", "访问时间", "创建时间"]
        )
        self.assertIn("2023-11-14", stamps[1].description)
        self.assertTrue(stamps[1].description.endswith("UTC"))

        unix = self.build(content, pointer="/1/0/0/11/1").root.children
        self.assertEqual(self.labels(unix), ["版本", "UID", "GID"])
        self.assertEqual(unix[1].description, "1000")
        self.assertEqual(unix[2].description, "1001")

        unicode_path = self.build(content, pointer="/1/0/0/11/2").root.children
        self.assertEqual(self.labels(unicode_path), ["版本", "名称 CRC", "UTF-8 名称"])
        self.assertEqual(unicode_path[2].description, '"文档.txt"')

        aes = self.build(content, pointer="/1/0/0/11/3").root.children
        self.assertEqual(
            self.labels(aes), ["版本", "厂商", "强度", "实际压缩方法"]
        )
        self.assertEqual(aes[1].description, "AE")
        self.assertEqual(aes[2].description, "AES-256")
        self.assertEqual(aes[3].description, "deflate")

        unknown = self.build(content, pointer="/1/0/0/11/4").root
        self.assertEqual(unknown.label, "0x1234")
        self.assertIn("4 B", unknown.description)

    def test_truncated_extra_field(self):
        extra = struct.pack("<HH", 0x5455, 50) + b"\x01"
        content = manual_zip(extra)
        header = self.build(content, pointer="/1/0/0").root.children
        extra_node = header[-1]
        self.assertEqual(extra_node.label, "扩展字段")
        field_node = self.build(content, pointer="/1/0/0/11/0").root
        self.assertEqual(field_node.label, "扩展时间戳")
        self.assertTrue(field_node.extra["tree_truncated"])
        self.assertIn("扩展字段被截断", field_node.description)

    def test_eocd_fields_and_comment(self):
        content = build_zip([("a.txt", b"abc", zipfile.ZIP_STORED)], comment=b"filelancet")
        record = self.build(content).root.children[2]
        fields = self.build(content, pointer="/2").root.children
        self.assertEqual(
            self.labels(fields),
            [
                "磁盘号",
                "中央目录所在磁盘",
                "本盘条目数",
                "总条目数",
                "目录大小",
                "目录偏移",
                "注释长度",
                "注释",
            ],
        )
        by_label = {node.label: node for node in fields}
        self.assertEqual(by_label["总条目数"].description, "1")
        self.assertEqual(by_label["注释长度"].description, "10 B")
        self.assertEqual(by_label["注释"].description, '"filelancet"')
        self.assertIn("注释 10 B", record.description)


class ZipPagingTest(_TempCase):
    """条目分页：按 offset/limit 逐页返回，末页 has_more=false。"""

    def test_paging_through_many_entries(self):
        content = many_entries_zip_bytes(150)

        first = self.build(content, pointer="/1", limit=100)
        self.assertEqual(len(first.root.children), 100)
        self.assertTrue(first.has_more)
        self.assertEqual(first.next_offset, 100)
        self.assertEqual(first.root.children[0].label, "items/item-0000.txt")

        second = self.build(
            content, pointer="/1", offset=first.next_offset, limit=100
        )
        self.assertEqual(len(second.root.children), 50)
        self.assertFalse(second.has_more)
        self.assertEqual(second.root.children[-1].label, "items/item-0149.txt")
        # 子项路径按全局序号编号，翻页后仍然唯一
        self.assertEqual(second.root.children[0].extra["tree_path"], "/1/100")

    def test_limit_is_clamped(self):
        content = many_entries_zip_bytes(5)
        result = self.build(content, pointer="/1", limit=9999)
        self.assertEqual(len(result.root.children), 5)


class ZipErrorTest(_TempCase):
    """畸形输入：只产截断节点或可读错误，不抛原生异常。"""

    def test_empty_zip(self):
        content = build_zip([])
        result = self.build(content)
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "中央目录", "中央目录结束记录"],
        )
        self.assertIn("空压缩包", result.root.children[0].description)
        central = result.root.children[1]
        self.assertIn("0 个条目", central.description)
        self.assertFalse(central.extra["tree_has_children"])
        self.assertFalse(self.build(content, pointer="/1").root.children)

    def test_encrypted_entry_is_listed_not_inflated(self):
        content = encrypted_zip()
        path = self.write(content)
        entries = self.build(content, pointer="/1").root.children
        self.assertEqual(self.labels(entries), ["secret.txt"])
        self.assertIn("加密", entries[0].description)

        children = self.build(content, pointer="/1/0").root.children
        self.assertEqual(self.labels(children), ["本地文件头", "数据"])
        # 加密条目只在节点框里给 Hex，不提供预览
        info = node_view.node_info(zip_tree.build_result, path, "/1/0/1")
        self.assertIn("加密", info["note"])
        self.assertIsNone(info["preview"])
        self.assertIsNone(info["structure"])

    def test_out_of_range_local_offset(self):
        content = out_of_range_zip()
        entries = self.build(content, pointer="/1").root.children
        self.assertEqual(self.labels(entries), ["a.txt"])
        self.assertIn("越界", entries[0].description)
        self.assertTrue(entries[0].extra["tree_truncated"])

        children = self.build(content, pointer="/1/0").root.children
        self.assertEqual(self.labels(children), ["本地文件头"])
        self.assertIn("越界", children[0].description)
        # 越界节点仍可按需取该条目中央目录记录的字节
        value = self.build(content, pointer="/1/0/0", want_value=True)
        self.assertIn("50 4B", value.value)
        self.assertIn("01 02", value.value)

    def test_crc_mismatch_is_marked(self):
        content = bad_crc_zip()
        entries = self.build(content, pointer="/1").root.children
        self.assertIn("CRC 不符", entries[0].description)
        self.assertTrue(entries[0].extra["tree_has_children"])

        children = self.build(content, pointer="/1/0").root.children
        # 解压文本节点已移除，CRC 提示只留在条目行上
        self.assertEqual(self.labels(children), ["本地文件头", "数据"])

    def test_broken_central_directory_offset(self):
        content = broken_central_zip()
        result = self.build(content)
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "中央目录", "中央目录结束记录"],
        )
        central = result.root.children[1]
        self.assertIn("越界", central.description)
        self.assertTrue(central.extra["tree_truncated"])
        self.assertFalse(central.extra["tree_has_children"])
        self.assertFalse(self.build(content, pointer="/1").root.children)

    def test_missing_eocd_is_readable(self):
        result = self.build(truncated_zip())
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "中央目录结束记录"],
        )
        note = result.root.children[1]
        self.assertIn("未找到中央目录结束记录", note.description)
        self.assertTrue(note.extra["tree_truncated"])

    def test_zip64_eocd_is_followed(self):
        content = zip64_zip()
        result = self.build(content)
        self.assertIn("1 个条目", result.root.children[1].description)
        self.assertIn("Zip64", result.root.children[1].description)
        entries = self.build(content, pointer="/1").root.children
        self.assertEqual(self.labels(entries), ["a.txt"])

    def test_not_zip_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"\x00\x01\x02\x03" * 8 + b"not a zip")

    def test_empty_file_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(b"")

    def test_missing_path_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_zip_bytes(), pointer="/1/99")

    def test_value_on_container_raises(self):
        with self.assertRaises(LazyStructureError):
            self.build(sample_zip_bytes(), pointer="/1", want_value=True)


class ZipRegistryTest(_TempCase):
    """注册表与内容检测：ZIP 内容优先于扩展名，其他格式行为不变。"""

    def analyze(self, content: bytes, name: str):
        path = self.write(content, name)
        info = file_service._detect_type_info(path, name)
        return analysis_service.analyze(
            path, name, info["mime_type"], info["mime_type_detected"]
        )

    def test_valid_zip_has_structure(self):
        result = self.analyze(sample_zip_bytes(), "sample.zip")
        self.assertEqual(result.format, "zip")
        self.assertTrue(result.structure_available)
        self.assertEqual(result.structure_kind.value, "tree")
        self.assertIsNone(result.preview)

    def test_garbage_named_zip_has_no_structure(self):
        result = self.analyze(b"\x00\x01\x02\x03\x04\x05\x06\x07" * 8, "fake.zip")
        self.assertEqual(result.format, "zip")
        self.assertFalse(result.structure_available)

    def test_match_extension_and_content_priority(self):
        self.assertEqual(
            registry.match("a.zip", "application/zip", "application/zip").id, "zip"
        )
        self.assertEqual(
            registry.match(
                "a.ZIP", "application/x-zip-compressed", "application/zip"
            ).id,
            "zip",
        )
        # 内容检测优先于扩展名：ZIP 内容命名成 .txt 仍按压缩包解析
        self.assertEqual(
            registry.match("a.txt", "text/plain", "application/zip").id, "zip"
        )
        self.assertEqual(
            registry.match("a.html", "text/html", "application/zip").id, "zip"
        )

    def test_other_formats_unchanged(self):
        self.assertEqual(
            registry.match("a.png", "image/png", "image/png").id, "png"
        )
        self.assertEqual(
            registry.match("a.json", "application/json", "application/json").id,
            "json",
        )
        self.assertEqual(
            registry.match("a.html", "text/html", "text/html").id, "html"
        )
        self.assertEqual(
            registry.match("a.md", "text/markdown", "text/plain").id, "markdown"
        )


class ZipLargeFileTest(_TempCase):
    """大包首屏：只返回一层，扫描成本有界。"""

    def test_large_zip_first_screen_and_last_page(self):
        path = conftest.ensure_fixture("zip-20000.zip", large_zip_bytes)

        started = time.perf_counter()
        result = zip_tree.build_result(path, "", 0, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "中央目录", "中央目录结束记录"],
        )
        self.assertIn("20,000 个条目", result.root.children[1].description)

        started = time.perf_counter()
        last = zip_tree.build_result(path, "/1", 19_900, 100, False)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 5.0)
        self.assertEqual(len(last.root.children), 100)
        self.assertFalse(last.has_more)
        self.assertEqual(last.root.children[-1].label, "bulk/file-19999.bin")


if __name__ == "__main__":
    unittest.main()
