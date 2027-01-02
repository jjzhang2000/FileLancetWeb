"""RAR / 7z 惰性结构适配器测试：头部链、条目字段、解压与容错。

样本按官方结构说明手工拼装（RAR 5.0 见 https://www.rarlab.com/technote.htm，
RAR 1.5–4.x 见 UnRAR 源码，7z 见 7-Zip 的 DOC/7zFormat.txt），因此断言的是
「字段位置 + 结构关系」，不依赖任何外部压缩工具。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import lzma
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.structure import node_view, registry  # noqa: E402
from app.structure.adapters import rar, seven_zip  # noqa: E402


# ---------------------------------------------------------------------------
# RAR 构造
# ---------------------------------------------------------------------------

RAR4_MARK = b"Rar!\x1a\x07\x00"
RAR5_MARK = b"Rar!\x1a\x07\x01\x00"
DOS_TIME = (2026 - 1980) << 9 | 12 << 5 | 24  # 2026-12-24
DOS_CLOCK = 10 << 11 | 30 << 5 | 0  # 10:30:00


def rar4_block(block_type: int, flags: int, body: bytes, data: bytes = b"") -> bytes:
    """一个 RAR 1.5–4.x 块：CRC16(2) + 类型(1) + 标志(2) + 头大小(2) + 正文 + 数据。"""
    head = struct.pack("<BHH", block_type, flags, 7 + len(body)) + body
    crc = zlib.crc32(head) & 0xFFFF
    return struct.pack("<H", crc) + head + data


def rar4_main(flags: int = 0) -> bytes:
    return rar4_block(0x73, flags, struct.pack("<HI", 0, 0))


def rar4_file(name: str, data: bytes, stored: bool = True, dir: bool = False) -> bytes:
    """RAR 1.5–4.x 文件头：25 字节定长正文 + UTF-8 名称。"""
    flags = 0x8000  # LONG_BLOCK
    flags |= 0x00E0 if dir else 0x0020  # 目录 / 字典 128 KB
    method = 0x30 if stored else 0x33
    body = struct.pack(
        "<IIBIIBBHI",
        len(data),
        len(data),
        3,  # HOST_UNIX
        zlib.crc32(data) & 0xFFFFFFFF,
        DOS_TIME << 16 | DOS_CLOCK,
        20,
        method,
        len(name.encode("utf-8")),
        0x81A4,
    ) + name.encode("utf-8")
    return rar4_block(0x74, flags, body, b"" if dir else data)


def rar4_end() -> bytes:
    return rar4_block(0x7B, 0, b"")


def rar4_archive(compressed: bool = False) -> bytes:
    payload = b"hello rar 4\n"
    return b"".join([
        RAR4_MARK,
        rar4_main(),
        rar4_file(dir=True, data=b"", name="docs"),
        rar4_file("docs/readme.txt", payload, stored=not compressed),
        rar4_end(),
    ])


def vint(value: int) -> bytes:
    """RAR 5.0 变长整数（低 7 位一个字节，最高位是续读标志）。"""
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def rar5_block(block_type: int, flags: int, body: bytes, data: bytes = b"",
               extra: bytes = b"") -> bytes:
    """一个 RAR 5.0 头部：CRC32(4) + 头大小 vint + [类型 + 标志 + …]。"""
    header = bytearray()
    header += vint(block_type)
    header += vint(flags)
    if flags & 0x0001:
        header += vint(len(extra))
    if flags & 0x0002:
        header += vint(len(data))
    header += body
    header += extra
    crc = zlib.crc32(bytes(header)) & 0xFFFFFFFF
    return struct.pack("<I", crc) + vint(len(header)) + bytes(header) + data


def rar5_main() -> bytes:
    return rar5_block(1, 0, vint(0))


def rar5_file(name: str, data: bytes, stored: bool = True, extra: bytes = b"") -> bytes:
    body = bytearray()
    file_flags = 0x0002 | 0x0004  # 带修改时间与 CRC32
    body += vint(file_flags)
    body += vint(len(data))
    body += vint(0x81A4)
    body += struct.pack("<I", 1_700_000_000)
    body += struct.pack("<I", zlib.crc32(data) & 0xFFFFFFFF)
    body += vint(0) if stored else vint(1)  # 压缩信息：方法 0 表示存储
    body += vint(1)  # HOST5_UNIX
    encoded = name.encode("utf-8")
    body += vint(len(encoded))
    body += encoded
    flags = 0x0002 | (0x0001 if extra else 0x0000)
    return rar5_block(2, flags, bytes(body), data, extra)


def rar5_archive(compressed: bool = False) -> bytes:
    payload = b"hello rar 5\n"
    return b"".join([
        RAR5_MARK,
        rar5_main(),
        rar5_file("readme.txt", payload, stored=not compressed),
        rar5_block(5, 0, vint(0)),
    ])


# ---------------------------------------------------------------------------
# 7z 构造
# ---------------------------------------------------------------------------


def seven_num(value: int) -> bytes:
    """7z 的 UINT64 编码（7zFormat.txt 的 UINT64 一节）。"""
    for extra in range(8):
        if value < (1 << (7 * (extra + 1))):
            prefix = (0xFF << (8 - extra)) & 0xFF
            first = prefix | (value >> (8 * extra))
            low = value & ((1 << (8 * extra)) - 1)
            return bytes([first]) + low.to_bytes(extra, "little")
    return b"\xff" + value.to_bytes(8, "little")


def seven_folder_copy() -> bytes:
    """单编码器（复制）文件夹：方法 ID 00，无属性。"""
    out = bytearray()
    out += seven_num(1)  # NumCoders
    out += bytes([0x01])  # idSize=1，非复合编码器，无属性
    out += bytes([0x00])  # 方法 ID：复制
    return bytes(out)


def seven_folder_lzma(props: bytes, unpack_size: int) -> bytes:
    """单编码器（LZMA）文件夹：方法 ID 030101 + 5 字节属性。"""
    out = bytearray()
    out += seven_num(1)
    out += bytes([0x23])  # idSize=3 + 有属性
    out += bytes([0x03, 0x01, 0x01])  # LZMA
    out += seven_num(len(props))
    out += props
    return bytes(out)


def seven_pack_info(pack_pos: int, sizes: list[int], crcs: list[int]) -> bytes:
    out = bytearray([0x06])
    out += seven_num(pack_pos)
    out += seven_num(len(sizes))
    out += bytes([0x09])
    for size in sizes:
        out += seven_num(size)
    out += bytes([0x0A, 0x01])  # kCRC：全部已定义
    for crc in crcs:
        out += struct.pack("<I", crc)
    out += b"\x00"
    return bytes(out)


def seven_folder_info(folder: bytes, unpack_sizes: list[int], folder_crc: int) -> bytes:
    out = bytearray([0x07, 0x0B])
    out += seven_num(1)  # NumFolders
    out += bytes([0x00])  # 不外部存放
    out += folder
    out += bytes([0x0C])
    for size in unpack_sizes:
        out += seven_num(size)
    out += bytes([0x0A, 0x01])
    out += struct.pack("<I", folder_crc)
    out += b"\x00"
    return bytes(out)


def seven_files_info(names: list[str], empty_stream: list[bool] | None = None,
                     mtime: int | None = None) -> bytes:
    out = bytearray([0x05])
    out += seven_num(len(names))
    if empty_stream is not None:
        bits = bytearray()
        current = 0
        mask = 0x80
        for flag in empty_stream:
            if flag:
                current |= mask
            mask >>= 1
            if mask == 0:
                bits.append(current)
                current = 0
                mask = 0x80
        if mask != 0x80:
            bits.append(current)
        out += bytes([0x0E])
        out += seven_num(len(bits))
        out += bytes(bits)
    name_data = bytearray([0x00])  # 名称不外部存放
    for name in names:
        name_data += name.encode("utf-16-le") + b"\x00\x00"
    out += bytes([0x11])
    out += seven_num(len(name_data))
    out += bytes(name_data)
    if mtime is not None:
        # AllAreDefined=1 时每个文件都有一个 REAL_UINT64 时间值
        time_data = bytes([0x01, 0x00]) + b"".join(
            struct.pack("<Q", mtime) for _ in names
        )
        out += bytes([0x14])
        out += seven_num(len(time_data))
        out += time_data
    out += b"\x00"
    return bytes(out)


def seven_archive(files: list[tuple[str, bytes]], dirs: list[str] = (),
                  encoded_header: bool = False) -> bytes:
    """按官方结构拼一个 7z：复制编码器存放数据，头部可选用 LZMA 压缩。"""
    payload = b"".join(data for _, data in files)
    names = list(dirs) + [name for name, _ in files]
    empty_stream = [True] * len(dirs) + [False] * len(files)

    header = bytearray([0x01])  # kHeader
    header += bytes([0x04])  # kMainStreamsInfo
    header += seven_pack_info(0, [len(payload)] if files else [], [zlib.crc32(payload) & 0xFFFFFFFF] if files else [])
    header += seven_folder_info(
        seven_folder_copy(),
        [len(payload)] if files else [],
        zlib.crc32(payload) & 0xFFFFFFFF,
    )
    if len(files) > 1:
        # 子流切分：最后一个子流的大小由文件夹总大小推算
        header += bytes([0x08, 0x0D])
        for _ in range(1):
            header += seven_num(len(files))
        header += bytes([0x09])
        for _, data in files[:-1]:
            header += seven_num(len(data))
        # 每个子流一个 CRC（文件夹有多个子流时都要给）
        header += bytes([0x0A, 0x01])
        for _, data in files:
            header += struct.pack("<I", zlib.crc32(data) & 0xFFFFFFFF)
        header += b"\x00"
    header += b"\x00"  # streams info 结束
    header += seven_files_info(names, empty_stream, mtime=1_300_000_000_000_000_000)
    header += b"\x00"  # header 结束

    body = bytearray()
    body += payload
    if encoded_header:
        filters = [{"id": lzma.FILTER_LZMA1, "preset": 6}]
        packed = lzma.compress(bytes(header), format=lzma.FORMAT_RAW, filters=filters)
        props = bytes([(2 * 5 + 0) * 9 + 3]) + struct.pack("<I", 1 << 23)
        encoded = bytearray([0x17])  # kEncodedHeader
        encoded += seven_pack_info(len(payload), [len(packed)], [zlib.crc32(packed) & 0xFFFFFFFF])
        encoded += seven_folder_info(seven_folder_lzma(props, len(header)), [len(header)], zlib.crc32(header) & 0xFFFFFFFF)
        encoded += b"\x00"
        body += packed
        next_header = bytes(encoded)
    else:
        next_header = bytes(header)

    start = bytearray()
    start += struct.pack("<Q", len(body))
    start += struct.pack("<Q", len(next_header))
    start += struct.pack("<I", zlib.crc32(next_header) & 0xFFFFFFFF)
    signature = bytearray(b"7z\xbc\xaf\x27\x1c")
    signature += bytes([0, 4])
    signature += struct.pack("<I", zlib.crc32(bytes(start)) & 0xFFFFFFFF)
    return bytes(signature) + bytes(start) + bytes(body) + next_header


class _TempCase(unittest.TestCase):
    """每个用例一个临时目录（.tmp/tmp 下，由 conftest 统一指定）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: bytes, name: str) -> Path:
        path = self.dir / name
        path.write_bytes(content)
        return path

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]

    def data_index(self, nodes) -> int:
        return [
            index
            for index, node in enumerate(nodes)
            if node.extra["tree_type"] == "data"
        ][0]


# ---------------------------------------------------------------------------
# RAR 4.x
# ---------------------------------------------------------------------------


class Rar4StructureTest(_TempCase):
    def test_root_lists_signature_and_header_chain(self):
        content = rar4_archive()
        path = self.write(content, "sample.rar")
        result = rar.build_result(path)

        self.assertEqual(result.format, "rar")
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "主头部", "docs", "docs/readme.txt", "结束头"],
        )
        signature = result.root.children[0]
        self.assertEqual(signature.extra["tree_type"], "signature")
        self.assertIn("RAR 4.x 签名（7 字节）", signature.description)
        self.assertEqual(signature.offset, 0)
        self.assertEqual(signature.length, 7)

    def test_file_entry_fields_follow_unrar_layout(self):
        content = rar4_archive()
        path = self.write(content, "sample.rar")
        entries = rar.build_result(path, pointer="/3").root.children

        labels = self.labels(entries)
        self.assertEqual(
            labels[:4],
            ["头部 CRC16", "头部类型", "头部标志", "头部大小"],
        )
        self.assertIn("压缩大小", labels)
        self.assertIn("文件 CRC32", labels)
        self.assertIn("压缩方法", labels)
        self.assertEqual(self.labels(entries)[-1], "数据")

        description = rar.build_result(path).root.children[3].description
        self.assertIn("存储（无压缩）", description)
        self.assertIn("2026-12-24 10:30:00", description)
        self.assertIn(f"CRC {zlib.crc32(b'hello rar 4\n') & 0xFFFFFFFF:08X}", description)

    def test_directory_entry_has_no_children(self):
        content = rar4_archive()
        path = self.write(content, "sample.rar")
        directory = rar.build_result(path).root.children[2]
        self.assertEqual(directory.extra["tree_type"], "folder")
        self.assertFalse(directory.extra["tree_has_children"])
        self.assertIn("目录", directory.description)

    def test_stored_entry_preview_and_structure(self):
        content = rar4_archive()
        path = self.write(content, "sample.rar")
        entry = rar.build_result(path, pointer="/3", limit=50).root.children
        data_pointer = f"/3/{self.data_index(entry)}"

        preview = node_view.node_preview(rar.build_result, path, data_pointer)
        self.assertEqual(preview["kind"], "text")
        self.assertEqual(preview["text"], "hello rar 4\n")

        info = node_view.node_info(rar.build_result, path, data_pointer)
        self.assertEqual(info["length"], len(b"hello rar 4\n"))
        self.assertIsNone(info["structure"])

    def test_compressed_entry_is_not_extractable(self):
        content = rar4_archive(compressed=True)
        path = self.write(content, "sample.rar")
        entry = rar.build_result(path, pointer="/3", limit=50).root.children
        data_node = entry[self.data_index(entry)]
        self.assertNotIn("archive", data_node.extra["tree_data"])
        self.assertIn("压缩条目暂不支持解压", data_node.description)

        info = node_view.node_info(
            rar.build_result, path, f"/3/{self.data_index(entry)}"
        )
        self.assertIsNone(info["preview"])
        self.assertIsNone(info["structure"])

    def test_truncated_archive_keeps_readable_nodes(self):
        content = rar4_archive()[:40]
        path = self.write(content, "broken.rar")
        result = rar.build_result(path)
        self.assertEqual(result.root.children[0].label, "Signature")
        labels = self.labels(result.root.children)
        self.assertTrue(any("截断" in label or "头部" in label for label in labels))

    def test_bad_signature_is_rejected(self):
        path = self.write(b"not a rar file at all", "fake.rar")
        with self.assertRaises(rar.RarStructureError):
            rar.build_result(path)


# ---------------------------------------------------------------------------
# RAR 5.0
# ---------------------------------------------------------------------------


class Rar5StructureTest(_TempCase):
    def test_root_and_fields(self):
        content = rar5_archive()
        path = self.write(content, "sample5.rar")
        result = rar.build_result(path)

        self.assertEqual(result.format, "rar")
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "主头部", "readme.txt", "结束头"],
        )
        self.assertIn("RAR 5.0 签名（8 字节）", result.root.children[0].description)

        entry = rar.build_result(path, pointer="/2", limit=50).root.children
        labels = self.labels(entry)
        self.assertIn("文件标志", labels)
        self.assertIn("原始大小", labels)
        self.assertIn("数据 CRC32", labels)
        self.assertIn("修改时间", labels)
        self.assertIn("压缩信息", labels)
        self.assertIn("文件名", labels)

    def test_stored_entry_extraction_matches_payload(self):
        content = rar5_archive()
        path = self.write(content, "sample5.rar")
        entry = rar.build_result(path, pointer="/2", limit=50).root.children
        data_pointer = f"/2/{self.data_index(entry)}"
        preview = node_view.node_preview(rar.build_result, path, data_pointer)
        self.assertEqual(preview["text"], "hello rar 5\n")

    def test_extra_area_records_are_split(self):
        # 扩展记录：Size(1) = Type(1) + 标志(1) + Unix 时间(4)
        extra = bytes([0x06, 0x03, 0x03]) + struct.pack("<I", 1_700_000_000)
        content = b"".join([
            RAR5_MARK,
            rar5_main(),
            rar5_file("readme.txt", b"hello rar 5\n", extra=extra),
            rar5_block(5, 0, vint(0)),
        ])
        path = self.write(content, "extra.rar")
        entry = rar.build_result(path, pointer="/2", limit=50).root.children
        areas = [node for node in entry if node.label == "扩展区"]
        self.assertEqual(len(areas), 1)
        index = entry.index(areas[0])
        records = rar.build_result(path, pointer=f"/2/{index}", limit=20).root.children
        self.assertEqual(records[0].label, "文件时间")
        fields = rar.build_result(path, pointer=f"/2/{index}/0", limit=20).root.children
        self.assertEqual(fields[0].label, "时间标志")
        self.assertIn("修改时间", self.labels(fields))


# ---------------------------------------------------------------------------
# 7z
# ---------------------------------------------------------------------------


class SevenZipStructureTest(_TempCase):
    def test_root_sections_and_files(self):
        content = seven_archive([("a.txt", b"alpha"), ("b.txt", b"beta!")])
        path = self.write(content, "sample.7z")
        result = seven_zip.build_result(path)

        self.assertEqual(result.format, "7z")
        self.assertEqual(
            self.labels(result.root.children),
            ["Signature", "起始头", "压缩数据区", "文件夹", "文件条目", "头部"],
        )
        signature = result.root.children[0]
        self.assertIn("7z 签名（6 字节）", signature.description)
        self.assertIn("格式版本 0.4", signature.description)

        start = seven_zip.build_result(path, pointer="/1", limit=10).root.children
        self.assertEqual(
            self.labels(start),
            ["起始头 CRC32", "下一头部偏移", "下一头部大小", "下一头部 CRC32"],
        )

    def test_files_carry_names_sizes_and_crc(self):
        content = seven_archive([("a.txt", b"alpha"), ("b.txt", b"beta!")])
        path = self.write(content, "sample.7z")
        self.assertEqual(
            self.labels(seven_zip.build_result(path, pointer="/4").root.children),
            ["a.txt", "b.txt"],
        )
        entry = seven_zip.build_result(path, pointer="/4/0", limit=20).root.children
        labels = self.labels(entry)
        self.assertIn("名称", labels)
        self.assertIn("大小", labels)
        self.assertIn("CRC", labels)
        self.assertIn("修改时间", labels)
        self.assertEqual(labels[-1], "数据")

    def test_copy_entry_extraction_matches_payload(self):
        content = seven_archive([("a.txt", b"alpha"), ("b.txt", b"beta!")])
        path = self.write(content, "sample.7z")
        entry = seven_zip.build_result(path, pointer="/4/1", limit=20).root.children
        data_pointer = f"/4/1/{self.data_index(entry)}"
        preview = node_view.node_preview(seven_zip.build_result, path, data_pointer)
        self.assertEqual(preview["text"], "beta!")

    def test_directory_entry_has_no_children(self):
        content = seven_archive([("a.txt", b"alpha")], dirs=["docs"])
        path = self.write(content, "dirs.7z")
        entries = seven_zip.build_result(path, pointer="/4").root.children
        self.assertEqual(self.labels(entries), ["docs", "a.txt"])
        self.assertEqual(entries[0].extra["tree_type"], "folder")
        self.assertFalse(entries[0].extra["tree_has_children"])
        self.assertEqual(entries[1].extra["tree_type"], "entry")

    def test_encoded_header_is_decoded(self):
        content = seven_archive([("a.txt", b"alpha")], encoded_header=True)
        path = self.write(content, "encoded.7z")
        result = seven_zip.build_result(path)
        self.assertEqual(result.root.children[-1].label, "压缩的头部")
        self.assertIn("解压后", result.root.children[-1].description)
        self.assertEqual(
            self.labels(seven_zip.build_result(path, pointer="/4").root.children),
            ["a.txt"],
        )
        entry = seven_zip.build_result(path, pointer="/4/0", limit=20).root.children
        data_pointer = f"/4/0/{self.data_index(entry)}"
        self.assertEqual(
            node_view.node_preview(seven_zip.build_result, path, data_pointer)["text"],
            "alpha",
        )

    def test_pack_stream_offsets_are_real(self):
        content = seven_archive([("a.txt", b"alpha")])
        path = self.write(content, "pack.7z")
        streams = seven_zip.build_result(path, pointer="/2").root.children
        self.assertEqual(streams[0].label, "打包流 0")
        self.assertEqual(streams[0].offset, 32)
        self.assertEqual(streams[0].length, len(b"alpha"))

    def test_bad_signature_is_rejected(self):
        path = self.write(b"7zX\xbc\xaf\x27\x1czzzzzzzz", "fake.7z")
        with self.assertRaises(seven_zip.SevenZipStructureError):
            seven_zip.build_result(path)

    def test_corrupt_header_reports_readable_error(self):
        content = bytearray(seven_archive([("a.txt", b"alpha")]))
        # 头部 region 的 ID 改成未知值：只给可读说明，不抛原生异常
        struct.pack_into("<Q", content, 12, len(b"alpha"))
        struct.pack_into("<Q", content, 20, 6)
        path = self.write(bytes(content), "corrupt.7z")
        result = seven_zip.build_result(path)
        self.assertIn("头部", result.root.children[-1].label)
        self.assertTrue(result.root.children[-1].extra["tree_truncated"])


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------


class ArchiveFormatRegistryTest(unittest.TestCase):
    def test_rar_and_7z_are_matched_by_extension_and_content(self):
        self.assertEqual(registry.match("a.rar", "application/x-compressed", None).id, "rar")
        self.assertEqual(registry.match("a.7z", "application/x-compressed", None).id, "7z")
        self.assertEqual(
            registry.match("a.bin", "", "application/x-rar-compressed").id, "rar"
        )
        self.assertEqual(
            registry.match("a.bin", "", "application/x-7z-compressed").id, "7z"
        )

    def test_structures_are_exposed(self):
        for spec in (registry.RAR_FORMAT, registry.SEVEN_ZIP_FORMAT):
            self.assertIsNotNone(spec.paged_builder)
            self.assertTrue(spec.signatures)
            self.assertTrue(spec.references)


if __name__ == "__main__":
    unittest.main()
