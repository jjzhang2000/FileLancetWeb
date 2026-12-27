"""PDF 书籍预览：按页渲染成 PNG，交给前端逐页展示。

结构层（``adapters/pdf.py``）回答「这份 PDF 由哪些对象和页面组成」，本模块回答
「读起来是什么样」：用 pypdfium2（PDFium 绑定，Apache-2.0 / BSD-3-Clause）把
指定页渲染成图片，页宽由前端按内容框实测尺寸请求，后端按原页宽等比缩放。

约定：

- 只渲染当前请求的一页，不整本转换、不落盘缓存；
- 页宽夹在 120–1600 px，渲染失败、页码越界、文件损坏或加密都给可读说明
  （``PdfBookError``），不抛原生异常；
- 加密与标题的探测走本地容错解析（``adapters.pdf.probe``），不依赖渲染组件；
- pypdfium2 缺失时（例如尚未 pip install）同样降级为可读说明，接口不 500。
"""

from __future__ import annotations

import io
import threading
from pathlib import Path

from app import i18n
from app.structure.adapters import pdf
from app.structure.adapters.lazy_common import LazyStructureError

# 本模块自有文案（中文模板 → 英文模板）
_M = i18n.Catalog({
    "未安装 PDF 渲染组件（pypdfium2），暂时无法按页预览": (
        "The PDF rendering component (pypdfium2) is not installed; "
        "page preview is unavailable"
    ),
    "该 PDF 已加密，无法预览页面": (
        "This PDF is encrypted and its pages cannot be previewed"
    ),
    "无法打开该 PDF（文件损坏或格式不支持）": (
        "Cannot open this PDF (damaged file or unsupported format)"
    ),
    "该 PDF 没有可显示的页面": "This PDF has no displayable page",
    "该 PDF 已加密，只能预览空口令可读的部分": (
        "This PDF is encrypted; only the part readable with an empty password is shown"
    ),
    "该 PDF 已加密，无法渲染页面": (
        "This PDF is encrypted and its pages cannot be rendered"
    ),
    "页码 {} 超出范围（共 {} 页）": "Page {} is out of range ({} pages in total)",
    "页面尺寸异常，无法渲染": "The page size is invalid and cannot be rendered",
})

# 页宽范围：太窄看不清，太宽浪费带宽（前端按内容框宽度请求）
MIN_PAGE_WIDTH = 120
MAX_PAGE_WIDTH = 1600
DEFAULT_PAGE_WIDTH = 800

# PDFium 不是线程安全的：FastAPI 的同步端点在线程池里并发执行，统一串行化
_RENDER_LOCK = threading.Lock()


class PdfBookError(LazyStructureError):
    """PDF 无法按页预览（不是 PDF、已加密、页码越界或渲染组件缺失）。"""


def _pdfium():
    try:
        import pypdfium2 as pdfium  # noqa: PLC0415 - 缺失时降级为可读说明
    except Exception:  # noqa: BLE001 - 导入失败一律按组件缺失处理
        raise PdfBookError(_M("未安装 PDF 渲染组件（pypdfium2），暂时无法按页预览")) from None
    return pdfium


def outline(path: Path) -> dict:
    """书籍目录：书名、页数与提示；加密文件给出可读说明。"""
    probe = pdf.probe(path)
    pdfium = _pdfium()
    with _RENDER_LOCK:
        try:
            document = pdfium.PdfDocument(str(path))
        except Exception:  # noqa: BLE001 - PDFium 的异常类型随版本变化
            if probe["encrypted"]:
                raise PdfBookError(_M("该 PDF 已加密，无法预览页面")) from None
            raise PdfBookError(_M("无法打开该 PDF（文件损坏或格式不支持）")) from None
        try:
            count = len(document)
            title = probe["title"]
            if not title:
                try:
                    title = str((document.get_metadata_dict() or {}).get("Title") or "").strip()[:200]
                except Exception:  # noqa: BLE001 - 元数据缺失不影响预览
                    title = ""
        finally:
            document.close()

    note = ""
    if count <= 0:
        note = _M("该 PDF 没有可显示的页面")
    elif probe["encrypted"]:
        note = _M("该 PDF 已加密，只能预览空口令可读的部分")
    note_text, note_en = i18n.split(note)
    return {
        "title": title,
        "page_count": count,
        "encrypted": bool(probe["encrypted"]),
        "note": note_text,
        "note_en": note_en,
    }


def page_png(path: Path, index: int, width: int = DEFAULT_PAGE_WIDTH) -> bytes:
    """渲染第 index 页（从 0 开始）为 PNG；页宽按前端实测宽度等比缩放。"""
    pdfium = _pdfium()
    width = min(max(int(width or DEFAULT_PAGE_WIDTH), MIN_PAGE_WIDTH), MAX_PAGE_WIDTH)

    with _RENDER_LOCK:
        try:
            document = pdfium.PdfDocument(str(path))
        except Exception:  # noqa: BLE001
            if pdf.probe(path)["encrypted"]:
                raise PdfBookError(_M("该 PDF 已加密，无法渲染页面")) from None
            raise PdfBookError(_M("无法打开该 PDF（文件损坏或格式不支持）")) from None
        try:
            count = len(document)
            if index < 0 or index >= count:
                raise PdfBookError(_M("页码 {} 超出范围（共 {} 页）", index + 1, count))
            page = document[index]
            try:
                page_width, _page_height = page.get_size()
                if page_width <= 0:
                    raise PdfBookError(_M("页面尺寸异常，无法渲染"))
                scale = width / page_width
                bitmap = page.render(scale=scale)
                try:
                    image = bitmap.to_pil()
                finally:
                    bitmap.close()
                try:
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                finally:
                    image.close()
                return buffer.getvalue()
            finally:
                page.close()
        finally:
            document.close()
