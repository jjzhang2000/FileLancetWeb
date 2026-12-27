"""国际化（i18n）一致性检查。

界面支持中英双语：后端每条文案都由 ``app.i18n.Catalog`` 同时给出中英两份
（见 ``app/i18n.py``）。本模块守住三条底线：

1. 各模块文案表里的英文不能为空、不能残留中文；
2. 结构树节点的中文 label / description 必须有对应的英文（且英文不含中文）；
3. 分析结果里的格式名（``format_label``）有英文版本。

中文仍是默认语言，248 条中文断言继续验证内容，这里只补「英文侧不漏译」。
"""

import importlib
import json
import pkgutil
import re
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import i18n  # noqa: E402
from app.services import analysis_service  # noqa: E402
from app.structure import registry  # noqa: E402


def has_cjk(text: str) -> bool:
    """是否含中日韩文字或全角标点（用于发现漏译的英文）。"""
    for ch in text:
        code = ord(ch)
        if 0x3000 <= code <= 0x303F or 0x4E00 <= code <= 0x9FFF:
            return True
        if 0xFF00 <= code <= 0xFF65:
            return True
    return False


def _catalogs() -> list[tuple[str, i18n.Catalog]]:
    """收集所有登记了 ``_M`` 文案表的模块。"""
    found: list[tuple[str, i18n.Catalog]] = []
    adapters = importlib.import_module("app.structure.adapters")
    for module_info in pkgutil.iter_modules(adapters.__path__):
        name = f"app.structure.adapters.{module_info.name}"
        module = importlib.import_module(name)
        catalog = getattr(module, "_M", None)
        if isinstance(catalog, i18n.Catalog):
            found.append((module_info.name, catalog))

    for name in (
        "app.structure.node_view",
        "app.structure.epub_book",
        "app.structure.pdf_book",
        "app.routers.file_router",
        "app.services.analysis_service",
        "app.services.text_service",
        "app.services.exif_tags",
        "app.services.meta_detail",
        "app.services.image_service",
    ):
        module = importlib.import_module(name)
        catalog = getattr(module, "_M", None)
        if isinstance(catalog, i18n.Catalog):
            found.append((name.rsplit(".", 1)[-1], catalog))
    return found


# ---------------------------------------------------------------------------
# 夹具：PNG（含文本块）/ ZIP / JSON，覆盖三种结构树
# ---------------------------------------------------------------------------


def _crc32(buffer: bytes) -> int:
    return zlib.crc32(buffer) & 0xFFFFFFFF


def _chunk(kind: bytes, payload: bytes) -> bytes:
    length = len(payload).to_bytes(4, "big")
    body = kind + payload
    return length + body + _crc32(body).to_bytes(4, "big")


def _png() -> bytes:
    ihdr = (
        (1).to_bytes(4, "big")
        + (1).to_bytes(4, "big")
        + bytes([8, 2, 0, 0, 0])
    )
    return b"".join([
        b"\x89PNG\r\n\x1a\n",
        _chunk(b"IHDR", ihdr),
        _chunk(b"gAMA", (45455).to_bytes(4, "big")),
        _chunk(b"tEXt", b"Comment\x00hello"),
        _chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")),
        _chunk(b"IEND", b""),
    ])


def _zip() -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("hello.txt", "hello")
    return buffer.getvalue()


def _json() -> bytes:
    return json.dumps(
        {"name": "demo", "count": 3, "items": [1, 2], "ok": True},
        ensure_ascii=False,
    ).encode("utf-8")


FIXTURES = {"png": _png, "zip": _zip, "json": _json}


def _spec(format_id: str) -> registry.FormatSpec:
    return next(spec for spec in registry.FORMATS if spec.id == format_id)


def _walk(spec, path: Path, pointer: str = "", depth: int = 0):
    """按需展开结构树（只递归有子项的节点）。"""
    result = analysis_service.build_structure(spec, path, pointer, 0, 200)
    yield result.root
    for child in result.root.children:
        yield child
        if child.extra.get("tree_has_children") and depth < 3:
            yield from _walk(spec, path, child.extra["tree_path"], depth + 1)


class CatalogCoverageTest(unittest.TestCase):
    """每个文案表都要中英齐全。"""

    def test_every_catalog_has_english(self):
        catalogs = _catalogs()
        self.assertGreaterEqual(len(catalogs), 15, "文案表数量异常")

        problems: list[str] = []
        for name, catalog in catalogs:
            for template, english in catalog.table.items():
                if not english.strip():
                    problems.append(f"{name}: 缺少英文 → {template}")
                elif has_cjk(english):
                    problems.append(f"{name}: 英文里残留中文 → {english}")
                if "\x00" in template:
                    problems.append(f"{name}: 模板含空字符 → {template}")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_catalog_templates_use_positional_slots(self):
        """模板必须用 `{}` / `{:,.0f}` 这类位置槽，不能写 `{0}`（调用方只传位置参数）。"""
        problems: list[str] = []
        for name, catalog in _catalogs():
            for template, english in catalog.table.items():
                for text in (template, english):
                    if re.search(r"\{\s*\d", text):
                        problems.append(f"{name}: 使用了编号占位符 → {text}")
                    if "\x00" in text:
                        problems.append(f"{name}: 模板含空字符 → {text}")
        self.assertEqual(problems, [], "\n".join(problems))


class StructureTranslationTest(unittest.TestCase):
    """结构树的中英字段必须成对出现。"""

    def test_nodes_have_english_text(self):
        import tempfile

        problems: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            for format_id, build in FIXTURES.items():
                spec = _spec(format_id)
                path = Path(tmp) / f"fixture.{format_id}"
                path.write_bytes(build())
                seen = 0
                for node in _walk(spec, path):
                    seen += 1
                    if has_cjk(node.description) and not node.description_en:
                        problems.append(
                            f"{format_id}: 缺少 description_en → {node.description}"
                        )
                    if node.description_en and has_cjk(node.description_en):
                        problems.append(
                            f"{format_id}: description_en 残留中文 → {node.description_en}"
                        )
                    if has_cjk(node.label) and not node.label_en:
                        problems.append(
                            f"{format_id}: 缺少 label_en → {node.label}"
                        )
                    if node.label_en and has_cjk(node.label_en):
                        problems.append(
                            f"{format_id}: label_en 残留中文 → {node.label_en}"
                        )
                    # extra 要能序列化成 JSON（Msg 不能漏进 extra）
                    json.dumps(node.model_dump(mode="json"), ensure_ascii=False)
                self.assertGreater(seen, 3, f"{format_id} 夹具节点过少")
        self.assertEqual(problems, [], "\n".join(problems))


class FormatLabelTest(unittest.TestCase):
    """分析结果里的格式名要中英齐全。"""

    def test_format_specs_have_english_label(self):
        problems = [
            spec.id
            for spec in registry.FORMATS
            if not spec.label_en or has_cjk(spec.label_en)
        ]
        self.assertEqual(problems, [], f"缺少英文格式名：{problems}")


if __name__ == "__main__":
    unittest.main()
