"""数据节点视图测试：按节点取 Hex、预览、解压结构，以及越界/加密/超限降级。

运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v
"""

import io
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest  # noqa: E402,F401  让 unittest 入口也把临时目录指到 .tmp/tmp

from app.structure import LazyStructureError, node_view, registry  # noqa: E402
from app.structure.adapters import epub, jpeg, png, zip_tree  # noqa: E402

CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

OPF_XML = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>节点框测试书</dc:title>
  </metadata>
  <manifest>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="img" href="images/cover.jpg" media-type="image/jpeg"/>
  </manifest>
  <spine><itemref idref="ch1"/></spine>
</package>
"""

# 内嵌 jpg：只要能识别出 JPEG 签名即可（预览只按 image/* 原样返回）
EMBEDDED_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    + b"\x00\x11\x22\x33" * 4
    + b"\xff\xd9"
)


def chapter_xhtml(paragraphs: int = 40) -> str:
    body = "".join(
        f"<p>第 {index} 段：节点框解压结构测试。</p>" for index in range(paragraphs)
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>第一章</title></head>"
        f"<body><h1>第一章</h1>{body}</body></html>"
    )


def build_epub(entries, mimetype: bytes | None = b"application/epub+zip") -> bytes:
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


def sample_epub() -> bytes:
    return build_epub([
        ("META-INF/container.xml", CONTAINER_XML),
        ("OEBPS/content.opf", OPF_XML),
        ("OEBPS/chapter1.xhtml", chapter_xhtml()),
        ("OEBPS/images/cover.jpg", EMBEDDED_JPEG),
        ("OEBPS/fonts/font.bin", bytes(range(64)) * 4),
    ])


def build_zip(entries) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data, method in entries:
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 24, 10, 30, 0))
            info.compress_type = method
            archive.writestr(info, data)
    return buffer.getvalue()


def png_chunk(ctype: bytes, payload: bytes) -> bytes:
    body = struct.pack(">I", len(payload)) + ctype + payload
    return body + struct.pack(">I", 0)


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

    def labels(self, nodes) -> list[str]:
        return [node.label for node in nodes]

    def entry_data_pointer(self, path: Path, entry_name: str) -> str:
        """中央目录 → 条目 → 数据节点的路径（EPUB/ZIP 共用）。"""
        root = epub.build_result(path, "", 0, 100, False)
        central = self.labels(root.root.children).index("中央目录")
        entries = epub.build_result(path, f"/{central}", 0, 100, False)
        index = self.labels(entries.root.children).index(entry_name)
        return f"/{central}/{index}/1"


class EpubNodeViewTest(_TempCase):
    """EPUB 内嵌 jpg / xhtml：三个 Tab 的能力与取数结果。"""

    def setUp(self):
        super().setUp()
        self.path = self.write(sample_epub())

    def test_image_entry_preview_and_capabilities(self):
        pointer = self.entry_data_pointer(self.path, "OEBPS/images/cover.jpg")
        info = node_view.node_info(epub.build_result, self.path, pointer)

        self.assertEqual(info["name"], "OEBPS/images/cover.jpg")
        self.assertGreater(info["length"], 0)
        self.assertEqual(info["page_size"], 256)
        self.assertEqual(info["preview"]["kind"], "image")
        self.assertEqual(info["preview"]["mime"], "image/jpeg")
        self.assertEqual(info["structure"]["format"], "jpeg")
        self.assertEqual(info["note"], "")

        preview = node_view.node_preview(epub.build_result, self.path, pointer)
        self.assertEqual(preview["kind"], "image")
        self.assertTrue(preview["data"].startswith(b"\xff\xd8\xff"))
        # 预览给的是解压后的图片本体，不是压缩数据
        self.assertEqual(preview["data"], EMBEDDED_JPEG)

    def test_html_entry_preview_and_structure(self):
        pointer = self.entry_data_pointer(self.path, "OEBPS/chapter1.xhtml")
        info = node_view.node_info(epub.build_result, self.path, pointer)
        self.assertEqual(info["preview"]["kind"], "html")
        self.assertEqual(info["preview"]["mime"], "application/xhtml+xml")
        self.assertEqual(info["structure"]["format"], "html")

        preview = node_view.node_preview(epub.build_result, self.path, pointer)
        self.assertEqual(preview["kind"], "html")
        self.assertIn("<h1>第一章</h1>", preview["text"])
        self.assertFalse(preview["truncated"])
        self.assertEqual(preview["note"], "")

        result = node_view.node_structure(
            epub.build_result, self.path, pointer, "", 0, 10, False
        )
        self.assertEqual(result.format, "html")
        self.assertEqual(result.root.extra["tree_type"], "html")
        labels = self.labels(result.root.children)
        self.assertIn("html", labels)

        # 解压结构内部按同一套 path 契约继续下钻
        html_index = labels.index("html")
        children = node_view.node_structure(
            epub.build_result, self.path, pointer, f"/{html_index}", 0, 10, False
        )
        self.assertIn("head", self.labels(children.root.children))

    def test_html_structure_pages(self):
        pointer = self.entry_data_pointer(self.path, "OEBPS/chapter1.xhtml")
        root = node_view.node_structure(
            epub.build_result, self.path, pointer, "", 0, 10, False
        )
        html_index = self.labels(root.root.children).index("html")
        html_children = self.labels(
            node_view.node_structure(
                epub.build_result, self.path, pointer, f"/{html_index}", 0, 10, False
            ).root.children
        )
        body_index = html_children.index("body")
        body_pointer = f"/{html_index}/{body_index}"
        # 子项分页：body 下的 p 段落超过一页时按 offset 续取
        result = node_view.node_structure(
            epub.build_result, self.path, pointer, body_pointer, 0, 20, False
        )
        self.assertEqual(len(result.root.children), 20)
        self.assertTrue(result.has_more)
        self.assertEqual(result.next_offset, 20)

        second = node_view.node_structure(
            epub.build_result,
            self.path,
            pointer,
            body_pointer,
            result.next_offset,
            20,
            False,
        )
        self.assertEqual(second.next_offset, 40)
        self.assertEqual(len(second.root.children), 20)

    def test_hex_pages_stay_inside_node(self):
        pointer = self.entry_data_pointer(self.path, "OEBPS/chapter1.xhtml")
        info = node_view.node_info(epub.build_result, self.path, pointer)
        first = node_view.node_hex(epub.build_result, self.path, pointer, 0, 256)
        self.assertEqual(first["offset"], 0)
        self.assertEqual(first["total_size"], info["length"])
        self.assertEqual(len(first["bytes"]), 256)
        # 节点起点未按 16 字节对齐时首行留空位，因此页内可能是 16 或 17 行
        self.assertIn(len(first["dump"].split("\n")), (16, 17))
        aligned = first["absolute_offset"] - first["absolute_offset"] % 16
        self.assertTrue(first["dump"].startswith(f"{aligned:08x}"))

        second = node_view.node_hex(epub.build_result, self.path, pointer, 256, 256)
        self.assertEqual(second["offset"], 256)
        self.assertEqual(second["absolute_offset"], first["absolute_offset"] + 256)

        # 越界偏移夹回节点末尾，不读到条目之后的字节
        tail = node_view.node_hex(epub.build_result, self.path, pointer, 10_000, 256)
        self.assertEqual(tail["offset"], info["length"])
        self.assertEqual(tail["bytes"], [])
        self.assertEqual(tail["dump"], "")

    def test_structure_offsets_are_rebased_to_node_start(self):
        """解压结构的偏移 = 节点数据起点 + 解压内容里的相对偏移。"""
        pointer = self.entry_data_pointer(self.path, "OEBPS/chapter1.xhtml")
        node = epub.build_result(self.path, pointer, 0, 1, False).root
        result = node_view.node_structure(
            epub.build_result, self.path, pointer, "", 0, 10, False
        )
        self.assertEqual(result.root.offset, node.offset)
        labels = self.labels(result.root.children)
        html = result.root.children[labels.index("html")]
        self.assertGreater(html.offset, node.offset)
        self.assertLess(html.offset, node.offset + node.length)

        # 下钻（inner path）后返回的根节点同样带基准
        deep = node_view.node_structure(
            epub.build_result, self.path, pointer, f"/{labels.index('html')}", 0, 10, False
        )
        self.assertEqual(deep.root.offset, html.offset)

    def test_non_text_binary_entry_has_no_preview(self):
        pointer = self.entry_data_pointer(self.path, "OEBPS/fonts/font.bin")
        info = node_view.node_info(epub.build_result, self.path, pointer)
        self.assertIsNone(info["preview"])
        self.assertIsNone(info["structure"])
        with self.assertRaises(LazyStructureError):
            node_view.node_preview(epub.build_result, self.path, pointer)

    def test_stored_entry_preview_without_structure(self):
        pointer = "/1/1"  # mimetype 是存储条目：数据区就是原文
        info = node_view.node_info(epub.build_result, self.path, pointer)
        self.assertEqual(info["preview"]["kind"], "text")
        self.assertIsNone(info["structure"])

        preview = node_view.node_preview(epub.build_result, self.path, pointer)
        self.assertEqual(preview["text"], "application/epub+zip")

    def test_non_data_node_is_rejected(self):
        for pointer in ("", "/0"):
            with self.assertRaises(LazyStructureError):
                node_view.node_info(epub.build_result, self.path, pointer)

    def test_missing_path_is_rejected(self):
        with self.assertRaises(LazyStructureError):
            node_view.node_info(epub.build_result, self.path, "/9/9")


class ZipNodeViewTest(_TempCase):
    """ZIP：加密条目、超大解压、非压缩条目与数据不兼容时的降级。"""

    def test_encrypted_entry_only_offers_hex(self):
        raw = bytearray(build_zip([("secret.txt", b"top secret", zipfile.ZIP_STORED)]))
        central = raw.find(b"PK\x01\x02")
        raw[central + 8] |= 0x01
        local = raw.find(b"PK\x03\x04")
        raw[local + 6] |= 0x01
        path = self.write(bytes(raw), "secret.zip")

        pointer = "/1/0/1"
        info = node_view.node_info(zip_tree.build_result, path, pointer)
        self.assertIsNone(info["preview"])
        self.assertIsNone(info["structure"])
        self.assertIn("加密", info["note"])
        self.assertGreater(info["length"], 0)

        hexed = node_view.node_hex(zip_tree.build_result, path, pointer, 0, 256)
        self.assertIn("74 6F 70", hexed["dump"])  # 存储的密文原样可读

        with self.assertRaises(LazyStructureError):
            node_view.node_preview(zip_tree.build_result, path, pointer)
        with self.assertRaises(LazyStructureError):
            node_view.node_structure(zip_tree.build_result, path, pointer)

    def test_oversized_decompressed_entry_is_refused(self):
        payload = b"<html>" + b"x" * (5 * 1024 * 1024) + b"</html>"
        path = self.write(
            build_zip([("big.html", payload, zipfile.ZIP_DEFLATED)]), "big.zip"
        )
        pointer = "/1/0/1"
        info = node_view.node_info(zip_tree.build_result, path, pointer)
        self.assertEqual(info["structure"]["format"], "html")
        # 预览只截断到 256 KB，结构分析则按 4 MB 上限拒绝
        preview = node_view.node_preview(zip_tree.build_result, path, pointer)
        self.assertTrue(preview["truncated"])
        self.assertIn("仅显示前", preview["note"])
        with self.assertRaises(LazyStructureError) as ctx:
            node_view.node_structure(zip_tree.build_result, path, pointer)
        self.assertIn("超过结构分析上限", str(ctx.exception))

    def test_stored_entry_offsets_are_real_positions(self):
        """非压缩条目的解压结构偏移就是文件里的真实位置。"""
        content = b"<html><body>stored</body></html>"
        path = self.write(
            build_zip([("a.html", content, zipfile.ZIP_STORED)]), "stored.zip"
        )
        pointer = "/1/0/1"
        node = zip_tree.build_result(path, pointer, 0, 1, False).root
        result = node_view.node_structure(
            zip_tree.build_result, path, pointer, "", 0, 10, False
        )
        self.assertEqual(result.root.offset, node.offset)
        labels = self.labels(result.root.children)
        html = result.root.children[labels.index("html")]
        raw = path.read_bytes()
        self.assertEqual(raw[html.offset:html.offset + 4], b"<htm")

    def test_html_entry_resolves_package_images(self):
        """ZIP 里的 HTML / XHTML 同样以条目目录为基准解析图片与占位。"""
        content = (
            "<html><body><h1>ZIP</h1>"
            '<img src="../shared/pic.png" alt="上级"/>'
            '<img src="missing.png" alt="缺失"/>'
            "</body></html>"
        )
        path = self.write(
            build_zip([
                ("docs/nav.xhtml", content.encode("utf-8"), zipfile.ZIP_DEFLATED),
                ("shared/pic.png", b"\x89PNG\r\n\x1a\nzip", zipfile.ZIP_STORED),
            ]),
            "docs.zip",
        )
        preview = node_view.node_preview(zip_tree.build_result, path, "/1/0/1")
        self.assertEqual(preview["kind"], "html")
        self.assertIn('<img data-node-path="shared/pic.png"', preview["text"])
        self.assertIn("资源不存在：missing.png", preview["text"])

        raw, mime = node_view.node_resource(path, "shared/pic.png")
        self.assertEqual(mime, "image/png")
        self.assertEqual(raw, b"\x89PNG\r\n\x1a\nzip")

    def test_corrupted_deflate_degrades_to_message(self):
        raw = bytearray(build_zip([("broken.xml", b"<a>" + b"y" * 64, zipfile.ZIP_DEFLATED)]))
        local = raw.find(b"PK\x03\x04")
        name_len = struct.unpack_from("<H", raw, local + 26)[0]
        extra_len = struct.unpack_from("<H", raw, local + 28)[0]
        data_pos = local + 30 + name_len + extra_len
        # 破坏压缩数据：写入非法的 deflate 头
        raw[data_pos:data_pos + 4] = b"\xff\xff\xff\xff"
        path = self.write(bytes(raw), "broken.zip")

        pointer = "/1/0/1"
        info = node_view.node_info(zip_tree.build_result, path, pointer)
        self.assertIn("无法解压", info["note"])
        self.assertIsNone(info["preview"])
        self.assertIsNone(info["structure"])
        with self.assertRaises(LazyStructureError):
            node_view.node_structure(zip_tree.build_result, path, pointer)


class EpubNodeResourceTest(_TempCase):
    """节点框 HTML 预览：包内相对图片按条目目录解析，缺失/超限/外链给占位。"""

    PNG_LOCAL = b"\x89PNG\r\n\x1a\nlocal-image"
    PNG_PARENT = b"\x89PNG\r\n\x1a\nparent-image"
    PNG_SPACE = b"\x89PNG\r\n\x1a\nspace-image"
    PNG_CN = b"\x89PNG\r\n\x1a\nchinese-image"

    RESOURCE_HTML = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<html xmlns="http://www.w3.org/1999/xhtml">'
        "<head><title>资源解析</title><style>img{width:10px}</style></head>"
        "<body>"
        "<h1>相对资源</h1>"
        '<p><img src="images/local.png" alt="同级"/></p>'
        '<p><img src="./images/local.png?v=2#top" alt="点查询锚点"/></p>'
        '<p><img src="../shared/parent.png" alt="上级"/></p>'
        '<p><img src="images/cover%202.jpg" alt="编码空格"/></p>'
        '<p><img src="images/封面 图.png" alt="中文空格"/></p>'
        '<p><img src="images/missing.jpg" alt="缺失"/></p>'
        '<p><img src="images/big.png" alt="超限"/></p>'
        '<p><img src="images/font.bin" alt="非图片"/></p>'
        '<p><img src="https://example.invalid/x.jpg" alt="外链"/></p>'
        '<p><a href="chapter1.xhtml#part">跳转链接</a></p>'
        "<script>alert(1)</script>"
        "</body></html>"
    )

    def setUp(self):
        super().setUp()
        self.path = self.write(
            build_epub([
                ("OEBPS/chapter1.xhtml", self.RESOURCE_HTML),
                ("OEBPS/images/local.png", self.PNG_LOCAL),
                ("shared/parent.png", self.PNG_PARENT),
                ("OEBPS/images/cover 2.jpg", EMBEDDED_JPEG),
                ("OEBPS/images/封面 图.png", self.PNG_CN),
                ("OEBPS/images/big.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * (8 * 1024 * 1024)),
                ("OEBPS/images/font.bin", bytes(range(64)) * 8),
            ]),
            "resource.epub",
        )
        self.pointer = self.entry_data_pointer(self.path, "OEBPS/chapter1.xhtml")

    def preview(self) -> dict:
        return node_view.node_preview(epub.build_result, self.path, self.pointer)

    def test_relative_images_resolve_against_entry_dir(self):
        preview = self.preview()
        self.assertEqual(preview["kind"], "html")
        text = preview["text"]
        self.assertIn('<img data-node-path="OEBPS/images/local.png"', text)
        self.assertIn('<img data-node-path="shared/parent.png"', text)
        # URL 编码与原始中文/空格都按同一套解析落到包内条目
        self.assertIn('<img data-node-path="OEBPS/images/cover 2.jpg"', text)
        self.assertIn('<img data-node-path="OEBPS/images/封面 图.png"', text)
        # 解析后的地址只指向包内条目，不带 http(s)
        self.assertNotIn('src="http', text)
        self.assertNotIn("data-epub-path", text)

    def test_missing_oversized_and_external_become_placeholders(self):
        text = self.preview()["text"]
        self.assertIn("资源不存在：images/missing.jpg", text)
        self.assertIn("超过预览上限", text)
        self.assertIn("images/big.png", text)
        self.assertIn("不是可预览的图片：images/font.bin", text)
        self.assertIn("外链图片不加载：https://example.invalid/x.jpg", text)
        self.assertIn('data-node-missing="1"', text)

    def test_sanitizer_drops_scripts_and_links(self):
        text = self.preview()["text"]
        self.assertNotIn("<script", text)
        self.assertNotIn("<style", text)
        self.assertNotIn("<a ", text)
        self.assertIn("跳转链接", text)
        self.assertIn("<h1>相对资源</h1>", text)

    def test_resource_endpoint_reads_only_package_images(self):
        raw, mime = node_view.node_resource(self.path, "OEBPS/images/local.png")
        self.assertEqual(mime, "image/png")
        self.assertEqual(raw, self.PNG_LOCAL)

        encoded, mime = node_view.node_resource(
            self.path, "/OEBPS/images/cover%202.jpg"
        )
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(encoded, EMBEDDED_JPEG)

        with self.assertRaises(LazyStructureError) as ctx:
            node_view.node_resource(self.path, "OEBPS/images/missing.png")
        self.assertIn("不在压缩包内", str(ctx.exception))

        # 跳出包根的相对路径折回包内后找不到条目，不会读到包外文件
        with self.assertRaises(LazyStructureError):
            node_view.node_resource(self.path, "../../images/local.png")

        with self.assertRaises(LazyStructureError) as ctx:
            node_view.node_resource(self.path, "https://example.invalid/x.png")
        self.assertIn("只允许读取压缩包内", str(ctx.exception))

        with self.assertRaises(LazyStructureError):
            node_view.node_resource(self.path, "OEBPS/images/font.bin")


class EpubSemanticDataNodesTest(_TempCase):
    """书籍结构里的资源引用节点（章节 / 清单 / 阅读顺序 / OPF 引用）也走节点框。"""

    OPF_WITH_TOC = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>节点框测试书</dc:title>
  </metadata>
  <manifest>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="img" href="images/cover.jpg" media-type="image/jpeg"/>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
  </manifest>
  <spine toc="ncx"><itemref idref="ch1"/></spine>
</package>
"""

    NCX = """<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <navMap>
    <navPoint id="np1" playOrder="1">
      <navLabel><text>第一章</text></navLabel>
      <content src="chapter1.xhtml"/>
      <navPoint id="np1-1" playOrder="2">
        <navLabel><text>第一节</text></navLabel>
        <content src="chapter1.xhtml"/>
      </navPoint>
    </navPoint>
  </navMap>
</ncx>
"""

    def setUp(self):
        super().setUp()
        self.path = self.write(
            build_epub([
                ("META-INF/container.xml", CONTAINER_XML),
                ("OEBPS/content.opf", self.OPF_WITH_TOC),
                ("OEBPS/chapter1.xhtml", chapter_xhtml(4)),
                ("OEBPS/images/cover.jpg", EMBEDDED_JPEG),
                ("OEBPS/toc.ncx", self.NCX),
            ]),
            "semantic.epub",
        )

    def semantic_index(self, label: str) -> str:
        """书籍结构里各语义分区的路径（root → 书籍结构 → 分区 → 子项）。"""
        root = epub.build_result(self.path, "", 0, 100, False)
        book = self.labels(root.root.children).index("书籍结构")
        sections = epub.build_result(self.path, f"/{book}", 0, 100, False)
        return f"/{book}/{self.labels(sections.root.children).index(label)}"

    def test_manifest_item_opens_node_box(self):
        pointer = f"{self.semantic_index('清单')}/0"
        node = epub.build_result(self.path, pointer, 0, 1, False).root
        self.assertEqual(node.label, "ch1")
        self.assertIsInstance(node.extra["tree_data"], dict)
        self.assertGreater(node.length, 0)

        info = node_view.node_info(epub.build_result, self.path, pointer)
        self.assertEqual(info["preview"]["kind"], "html")
        self.assertEqual(info["structure"]["format"], "html")
        preview = node_view.node_preview(epub.build_result, self.path, pointer)
        self.assertIn("<h1>第一章</h1>", preview["text"])
        structure = node_view.node_structure(
            epub.build_result, self.path, pointer, "", 0, 10, False
        )
        self.assertEqual(structure.format, "html")
        self.assertIn("html", self.labels(structure.root.children))

    def test_spine_and_rootfile_items_open_node_box(self):
        spine_pointer = f"{self.semantic_index('阅读顺序')}/0"
        spine = epub.build_result(self.path, spine_pointer, 0, 1, False).root
        self.assertEqual(spine.label, "ch1")
        self.assertIn("tree_data", spine.extra)
        self.assertEqual(
            node_view.node_info(epub.build_result, self.path, spine_pointer)["preview"]["kind"],
            "html",
        )

        container_pointer = f"{self.semantic_index('container.xml')}/0"
        ref = epub.build_result(self.path, container_pointer, 0, 1, False).root
        self.assertEqual(ref.label, "OEBPS/content.opf")
        self.assertIn("tree_data", ref.extra)
        self.assertEqual(
            node_view.node_info(epub.build_result, self.path, container_pointer)["preview"]["kind"],
            "text",
        )

    def test_toc_chapter_opens_node_box(self):
        pointer = f"{self.semantic_index('目录')}/0"
        chapter = epub.build_result(self.path, pointer, 0, 1, False).root
        self.assertEqual(chapter.label, "第一章")
        self.assertIn("tree_data", chapter.extra)
        self.assertTrue(chapter.extra["tree_has_children"])  # 有子章节仍可开节点框
        self.assertEqual(
            node_view.node_info(epub.build_result, self.path, pointer)["structure"]["format"],
            "html",
        )
        # 子章节同样绑定到被引用文档
        child_pointer = f"{pointer}/0"
        child = epub.build_result(self.path, child_pointer, 0, 1, False).root
        self.assertEqual(child.label, "第一节")
        self.assertIn("tree_data", child.extra)

    def test_container_and_toc_documents_open_node_box(self):
        """文档节点自身（container.xml / 目录 导航文档）也能进节点框，且保留子项。"""
        container_pointer = self.semantic_index("container.xml")
        container = epub.build_result(self.path, container_pointer, 0, 1, False).root
        self.assertIn("tree_data", container.extra)
        self.assertTrue(container.extra["tree_has_children"])
        info = node_view.node_info(epub.build_result, self.path, container_pointer)
        self.assertEqual(info["preview"]["kind"], "text")
        self.assertEqual(info["structure"]["format"], "xml")
        structure = node_view.node_structure(
            epub.build_result, self.path, container_pointer, "", 0, 10, False
        )
        self.assertIn("container", self.labels(structure.root.children))

        toc_pointer = self.semantic_index("目录")
        toc = epub.build_result(self.path, toc_pointer, 0, 1, False).root
        self.assertIn("tree_data", toc.extra)
        self.assertTrue(toc.extra["tree_has_children"])
        toc_info = node_view.node_info(epub.build_result, self.path, toc_pointer)
        self.assertEqual(toc_info["structure"]["format"], "xml")  # toc.ncx
        toc_structure = node_view.node_structure(
            epub.build_result, self.path, toc_pointer, "", 0, 10, False
        )
        # 根下是 XML 声明 + ncx 根元素，navMap 在 ncx 下
        self.assertIn("ncx", self.labels(toc_structure.root.children))
        ncx_index = self.labels(toc_structure.root.children).index("ncx")
        ncx = node_view.node_structure(
            epub.build_result, self.path, toc_pointer, f"/{ncx_index}", 0, 10, False
        )
        self.assertIn("navMap", self.labels(ncx.root.children))


class JpegDqtNodeViewTest(_TempCase):
    """回归：DQT 表 Data 是纯字节节点，没有声明类型，只提供 Hex。

    现场文件：《经理人》杂志封面 cover.jpg（221214 B），两个 DQT 的「表 0」
    与「表 1」Data 分别 64 B；修复前文本预览按 256 KB 上限从节点起点一直读到
    文件末尾（返回 209596 字符）。现在两处都只给 Hex，预览长度问题与「量化表
    被当成文本」一并消失。
    """

    # 与现场 DQT 表 1 相同的 64 字节（可打印字符占比足以骗过旧的文本嗅探）
    TABLE = bytes(
        [0x09, 0x09, 0x09, 0x0C, 0x0B, 0x0C, 0x18, 0x0D, 0x0D, 0x18, 0x32, 0x21]
        + [0x1C, 0x21]
        + [0x32] * 50
    )
    TABLE_B = bytes([0x10] * 64)

    def setUp(self):
        super().setUp()
        payload = b"\x00" + self.TABLE + b"\x01" + self.TABLE_B
        dqt = b"\xff\xdb" + struct.pack(">H", len(payload) + 2) + payload
        com_payload = b"\x00" * 4096
        com = b"\xff\xfe" + struct.pack(">H", len(com_payload) + 2) + com_payload
        self.path = self.write(b"\xff\xd8" + dqt + com + b"\xff\xd9", "dqt.jpg")

    def test_dqt_tables_have_no_preview_and_hex_stays_inside_node(self):
        tables = {"/1/0/0": self.TABLE, "/1/1/0": self.TABLE_B}
        for pointer, expected in tables.items():
            info = node_view.node_info(jpeg.build_result, self.path, pointer)
            self.assertEqual(info["length"], 64)
            self.assertIsNone(info["preview"], f"{pointer} 不应有预览能力")
            with self.assertRaises(node_view.NodeViewError):
                node_view.node_preview(jpeg.build_result, self.path, pointer)
            page = node_view.node_hex(
                jpeg.build_result, self.path, pointer, 0, 256
            )
            self.assertEqual(page["total_size"], 64)
            self.assertEqual(bytes(page["bytes"]), expected)


class PngNodeViewTest(_TempCase):
    """PNG 块数据：非图片内容只给 Hex，不亮出预览与解压结构。"""

    def build(self, payload: int = 300) -> bytes:
        ihdr = png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        return (
            b"\x89PNG\r\n\x1a\n"
            + ihdr
            + png_chunk(b"IDAT", bytes([7]) * payload)
            + png_chunk(b"IEND", b"")
        )

    def test_idat_data_node_hex_only(self):
        path = self.write(self.build(), "sample.png")
        children = png.build_result(path, "/2/0", 0, 100, False).root.children
        self.assertEqual(children[0].label, "Data")
        self.assertIsInstance(children[0].extra["tree_data"], dict)
        pointer = "/2/0/0"

        info = node_view.node_info(png.build_result, path, pointer)
        self.assertIsNone(info["preview"])
        self.assertIsNone(info["structure"])
        self.assertEqual(info["name"], "Data")

        first = node_view.node_hex(png.build_result, path, pointer, 0, 256)
        second = node_view.node_hex(png.build_result, path, pointer, 256, 256)
        self.assertEqual(first["total_size"], 300)
        self.assertEqual(len(first["bytes"]), 256)
        self.assertEqual(second["offset"], 256)
        self.assertEqual(len(second["bytes"]), 44)

        with self.assertRaises(LazyStructureError):
            node_view.node_preview(png.build_result, path, pointer)
        with self.assertRaises(LazyStructureError):
            node_view.node_structure(png.build_result, path, pointer)

    def test_spec_resolution_uses_signature(self):
        self.assertIs(registry.PNG_FORMAT, registry.match("sample.png", "image/png", None))
        self.assertIs(registry.HTML_FORMAT, registry.match("a.xhtml", "", None))
        self.assertIsNone(registry.match("a.bin", "", None).paged_builder)


if __name__ == "__main__":
    unittest.main()
