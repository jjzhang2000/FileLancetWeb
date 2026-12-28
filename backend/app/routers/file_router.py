"""File-related API routes."""

import httpx
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

from app import i18n
from app.config import ENABLE_URL_IMPORT, MAX_UPLOAD_BYTES
from app.models.schemas import (
    EpubChapter,
    EpubOutline,
    FileInfo,
    FileUploadResponse,
    HexData,
    NodeHexData,
    NodeInfo,
    NodeTextPreview,
    PdfOutline,
    SearchRequest,
    SearchResult,
    SiteStats,
    TextContent,
    TextPage,
    TextStats,
    URLRequest,
)
from app.services import (
    analysis_service,
    binary_service,
    bytes_view,
    file_service,
    image_service,
    stats_service,
    text_service,
)
from app.structure import LazyStructureError, epub_book, node_view, pdf_book, registry
from app.structure.adapters import ai

router = APIRouter(tags=["file"])

# 路由层自有文案（中文模板 → 英文模板）
_M = i18n.Catalog({
    "文件大小超过上限（最大 {}MB）": "File exceeds the size limit ({} MB)",
    "URL 导入功能已关闭": "URL import is disabled",
    "下载失败: HTTP {}": "Download failed: HTTP {}",
    "下载失败: {}": "Download failed: {}",
    "不支持的编码: {}": "Unsupported encoding: {}",
    "无法解析该文件的结构": "Unable to parse the structure of this file",
    "无法读取该节点的数据": "Unable to read the data of this node",
    "无法读取该节点的字节": "Unable to read the bytes of this node",
    "无法预览该节点的数据": "Unable to preview the data of this node",
    "该文件不是压缩包，无法读取包内资源": (
        "This file is not an archive; bundled resources cannot be read"
    ),
    "无法读取该图片资源": "Unable to read the image resource",
    "无法生成图片预览": "Unable to generate the image preview",
    "无法生成该节点的解压结构": (
        "Unable to build the extracted structure of this node"
    ),
    "无法读取该电子书的目录": (
        "Unable to read the table of contents of this e-book"
    ),
    "无法读取该章节的内容": "Unable to read the content of this chapter",
    "无法读取该 PDF 的页信息": "Unable to read the page information of this PDF",
    "无法渲染该 PDF 页面": "Unable to render this PDF page",
    "无法读取 EXIF: {}": "Unable to read EXIF: {}",
    "该 AI 文件不是 PDF 兼容格式，无法按页预览": (
        "This AI file is not PDF compatible and cannot be previewed page by page"
    ),
    "文件不存在或已过期": "The file does not exist or has expired",
    "上传失败": "Upload failed",
})


def _detail(message: object, code: str = "", params: list | None = None) -> dict:
    """把一条消息组装成前端约定的 ``{code, message, message_en, params}``。"""
    text, text_en = i18n.split(message)
    return {
        "code": code,
        "message": text,
        "message_en": text_en,
        "params": list(params or []),
    }


def _error_detail(exc: Exception, code: str = "") -> dict:
    """把带双语消息的异常（MessageError 及其子类）转成 detail。"""
    return {
        "code": getattr(exc, "code", "") or code,
        "message": getattr(exc, "message", str(exc)),
        "message_en": getattr(exc, "message_en", ""),
        "params": list(getattr(exc, "params", []) or []),
    }


def _not_found(exc: Exception) -> HTTPException:
    """文件缺失：中文沿用底层消息（含文件名等上下文），英文给通用说明。"""
    return HTTPException(
        status_code=404,
        detail=_detail(
            i18n.Msg(((str(exc), _M("文件不存在或已过期").en),)), "FILE_NOT_FOUND"
        ),
    )


# 图片预览允许浏览器缓存的时长：预览字节是文件内容的纯函数，上传后不再变化，
# 由 ETag 兜底校验，过期后浏览器只发一个 304，不会重新传整份图片。
_IMAGE_PREVIEW_MAX_AGE = 600


def _image_preview_headers(file_id: str, size: int, variant: str) -> dict:
    """图片预览的缓存头：id 与大小唯一标识本次上传，variant 区分原字节与内嵌 JPEG。"""
    return {
        "ETag": f'"{file_id}-{size}-{variant}"',
        "Cache-Control": f"private, max-age={_IMAGE_PREVIEW_MAX_AGE}",
    }


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """按 RFC 9110 判断 If-None-Match 是否命中（兼容弱校验与逗号列表）。"""
    if not if_none_match:
        return False
    for candidate in if_none_match.split(","):
        candidate = candidate.strip()
        if candidate in ("*", etag, f"W/{etag}"):
            return True
    return False


@router.post("/file/upload")
def upload_file(file: UploadFile = File(...)):
    """上传文件"""
    try:
        info = file_service.save_upload(file)
        stats_service.increment_analyzed_files()
        return FileUploadResponse(**info)
    except file_service.FileTooLargeError:
        raise HTTPException(
            status_code=413,
            detail=_detail(
                _M("文件大小超过上限（最大 {}MB）", MAX_UPLOAD_BYTES // (1024 * 1024)),
                "FILE_TOO_LARGE",
            ),
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=_detail(
                i18n.Msg(((str(e), _M("上传失败").en),)), "UPLOAD_FAILED"
            ),
        )


@router.post("/file/url")
def load_from_url(req: URLRequest):
    """通过 URL 加载文件"""
    if not ENABLE_URL_IMPORT:
        # 关闭状态直接短路：不解析 URL、不发起任何出站请求，避免 SSRF
        raise HTTPException(
            status_code=403,
            detail=_detail(_M("URL 导入功能已关闭"), "URL_IMPORT_DISABLED"),
        )
    try:
        info = file_service.download_from_url(req.url)
        stats_service.increment_analyzed_files()
        return FileUploadResponse(**info)
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=502,
            detail=_detail(
                _M("下载失败: HTTP {}", e.response.status_code), "DOWNLOAD_FAILED"
            ),
        )
    except httpx.RequestError as e:
        raise HTTPException(
            status_code=502,
            detail=_detail(_M("下载失败: {}", str(e)), "DOWNLOAD_FAILED"),
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=_detail(i18n.Msg(((str(e), str(e)),)), "DOWNLOAD_FAILED"),
        )


@router.get("/stats")
async def get_site_stats():
    """获取站点累计统计"""
    return SiteStats(analyzed_files=stats_service.get_analyzed_files())


@router.get("/file/{file_id}/meta")
def get_meta(file_id: str):
    """获取文件元信息"""
    try:
        info = file_service.get_file_info(file_id)
        path = file_service.get_file_path(file_id)
        hashes = binary_service.compute_hashes(path)
        info["md5"] = hashes["md5"]
        info["sha256"] = hashes["sha256"]
        return FileInfo(**info)
    except FileNotFoundError as e:
        raise _not_found(e)


@router.get("/file/{file_id}/analysis")
def get_analysis(file_id: str):
    """获取文件分析结果：结构种类（tree/list/bytes）与可用能力"""
    try:
        info = file_service.get_file_info(file_id)
        path = file_service.get_file_path(file_id)
        return analysis_service.analyze(
            path,
            info["filename"],
            info["mime_type"],
            info["mime_type_detected"],
        )
    except FileNotFoundError as e:
        raise _not_found(e)


@router.get("/file/{file_id}/structure")
def get_structure(
    file_id: str,
    path: str = "",
    offset: int = 0,
    limit: int = analysis_service.DEFAULT_PAGE_SIZE,
    value: bool = False,
):
    """获取文件结构树。

    所有可结构解析的格式（JSON / XML / HTML / CSS / JPEG / TIFF / PNG / GIF）都按
    同一套契约工作：path 定位节点、offset/limit 分页返回直接子项、value=1 取该节点
    的完整值。
    """
    try:
        info = file_service.get_file_info(file_id)
        file_path = file_service.get_file_path(file_id)
        spec = registry.match(
            info["filename"], info["mime_type"], info["mime_type_detected"]
        )
        return analysis_service.build_structure(
            spec,
            file_path,
            pointer=path,
            offset=offset,
            limit=limit,
            want_value=value,
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        # 结构无法解析（格式错误、路径不存在、节点没有值）：给出可读原因
        raise HTTPException(status_code=400, detail=_error_detail(e, "STRUCTURE_ERROR"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=_error_detail(e, "STRUCTURE_ERROR"))
    except Exception:
        # 兜底：不把 Python 异常原文暴露给前端
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法解析该文件的结构"), "STRUCTURE_ERROR"),
        )


def _data_builder(file_id: str):
    """定位文件的结构构建函数：数据节点视图复用同一套惰性适配器。"""
    info = file_service.get_file_info(file_id)
    file_path = file_service.get_file_path(file_id)
    spec = registry.match(
        info["filename"], info["mime_type"], info["mime_type_detected"]
    )
    if spec.paged_builder is None:
        raise node_view.NodeViewError(
            i18n.Msg((
                (
                    f"{spec.label}不支持结构解析",
                    f"Structure parsing is not supported for {spec.label_en or spec.label}",
                ),
            )),
            "NODE_STRUCTURE_UNSUPPORTED",
        )
    return spec.paged_builder, file_path


@router.get("/file/{file_id}/node")
def get_data_node(file_id: str, path: str = ""):
    """数据节点信息：字节区间与节点框可用的预览 / 解压结构能力。"""
    try:
        builder, file_path = _data_builder(file_id)
        return NodeInfo(**node_view.node_info(builder, file_path, path))
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(status_code=400, detail=_error_detail(e, "NODE_DATA_ERROR"))
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取该节点的数据"), "NODE_DATA_ERROR"),
        )


@router.get("/file/{file_id}/node/hex")
def get_data_node_hex(
    file_id: str,
    path: str = "",
    offset: int = 0,
    length: int = 256,
):
    """节点内 Hex 分页：offset 相对节点起点，地址列仍取文件绝对偏移。"""
    try:
        builder, file_path = _data_builder(file_id)
        return NodeHexData(
            **node_view.node_hex(
                builder, file_path, path, offset, min(max(length, 1), 4096)
            )
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(status_code=400, detail=_error_detail(e, "NODE_HEX_ERROR"))
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取该节点的字节"), "NODE_HEX_ERROR"),
        )


@router.get("/file/{file_id}/node/preview")
def get_data_node_preview(file_id: str, path: str = ""):
    """节点预览：图片按 image/* 返回原始字节，文本/HTML 返回解码后的文本。"""
    try:
        builder, file_path = _data_builder(file_id)
        preview = node_view.node_preview(builder, file_path, path)
        if preview["kind"] == "image":
            return Response(
                content=preview["data"],
                media_type=preview["mime"],
                headers={"Cache-Control": "no-store"},
            )
        return NodeTextPreview(
            kind=preview["kind"],
            mime=preview["mime"],
            text=preview["text"],
            truncated=preview["truncated"],
            note=preview["note"],
            note_en=preview.get("note_en", ""),
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "NODE_PREVIEW_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法预览该节点的数据"), "NODE_PREVIEW_ERROR"),
        )


@router.get("/file/{file_id}/node/resource")
def get_data_node_resource(file_id: str, path: str = ""):
    """节点框 HTML 预览里的包内图片：按包内路径按需解压，只服务图片类型。"""
    try:
        info = file_service.get_file_info(file_id)
        spec = registry.match(
            info["filename"], info["mime_type"], info["mime_type_detected"]
        )
        if spec.id not in ("zip", "epub"):
            raise node_view.NodeViewError(
                _M("该文件不是压缩包，无法读取包内资源"), "NODE_RESOURCE_ERROR"
            )
        raw, mime = node_view.node_resource(
            file_service.get_file_path(file_id), path
        )
        return Response(
            content=raw,
            media_type=mime,
            headers={"Cache-Control": "private, max-age=600"},
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "NODE_RESOURCE_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取该图片资源"), "NODE_RESOURCE_ERROR"),
        )


@router.get("/file/{file_id}/node/structure")
def get_data_node_structure(
    file_id: str,
    path: str = "",
    inner: str = "",
    offset: int = 0,
    limit: int = analysis_service.DEFAULT_PAGE_SIZE,
    value: bool = False,
):
    """压缩条目按需解压后用现有结构适配器生成结构树：path 定位节点，
    inner 定位解压内容里的子项路径，offset/limit 分页，value=1 取完整值。"""
    try:
        builder, file_path = _data_builder(file_id)
        return node_view.node_structure(
            builder,
            file_path,
            path,
            inner=inner,
            offset=offset,
            limit=limit,
            want_value=value,
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "NODE_STRUCTURE_ERROR")
        )
    except ValueError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "NODE_STRUCTURE_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法生成该节点的解压结构"), "NODE_STRUCTURE_ERROR"),
        )


def _epub_path(file_id: str):
    """EPUB 预览的入口校验：非 EPUB 直接给可读原因，不进入 ZIP 语义解析。"""
    info = file_service.get_file_info(file_id)
    path = file_service.get_file_path(file_id)
    spec = registry.match_path(
        path, info["filename"], info["mime_type"], info["mime_type_detected"]
    )
    if spec.id != "epub":
        raise epub_book.EpubBookError(
            i18n.Msg((
                (
                    f"{spec.label}不是 EPUB，无法按书籍预览",
                    f"{spec.label_en or spec.label} is not an EPUB and cannot be previewed as a book",
                ),
            )),
            "EPUB_BOOK_UNSUPPORTED",
        )
    return path


@router.get("/file/{file_id}/epub")
def get_epub_outline(file_id: str):
    """EPUB 书籍目录：按 OPF spine 串起的章节表，供预览按章取内容。"""
    try:
        path = _epub_path(file_id)
        return EpubOutline(**epub_book.outline(path))
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "EPUB_OUTLINE_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取该电子书的目录"), "EPUB_OUTLINE_ERROR"),
        )


@router.get("/file/{file_id}/epub/chapter")
def get_epub_chapter(file_id: str, index: int = 0):
    """EPUB 章节内容：已净化的 HTML（禁脚本），图片由 /epub/resource 提供。"""
    try:
        path = _epub_path(file_id)
        return EpubChapter(**epub_book.chapter(path, index))
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "EPUB_CHAPTER_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取该章节的内容"), "EPUB_CHAPTER_ERROR"),
        )


@router.get("/file/{file_id}/epub/resource")
def get_epub_resource(file_id: str, path: str = ""):
    """EPUB 章节内嵌图片：按包内路径按需解压，只服务图片类型。"""
    try:
        file_path = _epub_path(file_id)
        raw, mime = epub_book.resource(file_path, path)
        return Response(
            content=raw,
            media_type=mime,
            headers={"Cache-Control": "private, max-age=600"},
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "EPUB_RESOURCE_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取该图片资源"), "EPUB_RESOURCE_ERROR"),
        )


def _pdf_path(file_id: str):
    """PDF 预览的入口校验：非 PDF 直接给可读原因，不进入渲染组件。

    PDF 兼容的 AI（Illustrator 9 起的 .ai 本身就是 PDF）同样可以按页渲染；
    PostScript 版 AI 没有渲染能力，直接给可读原因。
    """
    info = file_service.get_file_info(file_id)
    path = file_service.get_file_path(file_id)
    spec = registry.match_path(
        path, info["filename"], info["mime_type"], info["mime_type_detected"]
    )
    if spec.id == "ai":
        if not ai.is_pdf_compatible(path):
            raise pdf_book.PdfBookError(
                _M("该 AI 文件不是 PDF 兼容格式，无法按页预览"), "PDF_BOOK_UNSUPPORTED"
            )
        return path
    if spec.id != "pdf":
        raise pdf_book.PdfBookError(
            i18n.Msg((
                (
                    f"{spec.label}不是 PDF，无法按书籍预览",
                    f"{spec.label_en or spec.label} is not a PDF and cannot be previewed as a book",
                ),
            )),
            "PDF_BOOK_UNSUPPORTED",
        )
    return path


@router.get("/file/{file_id}/pdf")
def get_pdf_outline(file_id: str):
    """PDF 书籍目录：书名、页数与可读提示，供预览按页取图。"""
    try:
        path = _pdf_path(file_id)
        return PdfOutline(**pdf_book.outline(path))
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "PDF_OUTLINE_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取该 PDF 的页信息"), "PDF_OUTLINE_ERROR"),
        )


@router.get("/file/{file_id}/pdf/page")
def get_pdf_page(file_id: str, index: int = 0, width: int = pdf_book.DEFAULT_PAGE_WIDTH):
    """PDF 单页渲染：按前端实测页宽等比缩放，返回 PNG。"""
    try:
        path = _pdf_path(file_id)
        png = pdf_book.page_png(path, index, width)
        return Response(
            content=png,
            media_type="image/png",
            headers={"Cache-Control": "private, max-age=600"},
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400, detail=_error_detail(e, "PDF_PAGE_ERROR")
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法渲染该 PDF 页面"), "PDF_PAGE_ERROR"),
        )


@router.get("/file/{file_id}/text")
def get_text(
    file_id: str,
    encoding: str = "utf-8",
    start: int = 1,
    lines: int = text_service.TEXT_PAGE_LINES,
):
    """分页获取文本内容：按行寻址，只解码当前页所需范围"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.read_page(
            path, encoding, start, min(max(lines, 1), 1000)
        )
        return TextPage(**result)
    except FileNotFoundError as e:
        raise _not_found(e)
    except LookupError:
        raise HTTPException(
            status_code=400,
            detail=_detail(
                _M("不支持的编码: {}", encoding), "TEXT_ENCODING_UNSUPPORTED"
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=_error_detail(e, "TEXT_ERROR"))


@router.get("/file/{file_id}/text/full")
def get_full_text(file_id: str, encoding: str = "utf-8"):
    """一次性获取全文（仅用于需要整体渲染的 Markdown 预览等小文件场景）"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.read_text(path, encoding)
        return TextContent(**result)
    except FileNotFoundError as e:
        raise _not_found(e)
    except LookupError:
        raise HTTPException(
            status_code=400,
            detail=_detail(
                _M("不支持的编码: {}", encoding), "TEXT_ENCODING_UNSUPPORTED"
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=_error_detail(e, "TEXT_ERROR"))


@router.get("/file/{file_id}/hex")
def get_hex(file_id: str, offset: int = 0, length: int = 256):
    """分页获取 Hex 数据"""
    try:
        path = file_service.get_file_path(file_id)
        result = bytes_view.read_hex(path, offset, length)
        return HexData(**result)
    except FileNotFoundError as e:
        raise _not_found(e)


@router.get("/file/{file_id}/stats")
def get_stats(file_id: str, encoding: str = "utf-8"):
    """获取文本统计"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.get_stats(path, encoding)
        return TextStats(**result)
    except FileNotFoundError as e:
        raise _not_found(e)
    except LookupError:
        raise HTTPException(
            status_code=400,
            detail=_detail(
                _M("不支持的编码: {}", encoding), "TEXT_ENCODING_UNSUPPORTED"
            ),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=_error_detail(e, "TEXT_ERROR"))


@router.post("/file/{file_id}/search")
def search(file_id: str, req: SearchRequest, encoding: str = "utf-8"):
    """搜索文本"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.search(path, req.query, req.regex, encoding)
        return SearchResult(**result)
    except FileNotFoundError as e:
        raise _not_found(e)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=_error_detail(e, "SEARCH_ERROR"))


@router.get("/file/{file_id}/exif")
def get_exif(file_id: str, debug: bool = False):
    """获取 JPEG 文件的 EXIF 数据"""
    try:
        path = file_service.get_file_path(file_id)
        entries = image_service.extract_exif(path)
        result: dict = {"entries": entries}
        if debug:
            # 附加原始 Pillow 类型信息用于调试
            from PIL import Image
            img = Image.open(path)
            exif_obj = img.getexif()
            raw_info = {}
            for ifd_id, ifd_name in [(0, "IFD"), (0x8769, "Exif"), (0x8825, "GPS"), (0xA005, "Interop")]:
                try:
                    if ifd_id == 0:
                        items = exif_obj.items()
                    else:
                        ifd = exif_obj.get_ifd(ifd_id)
                        items = ifd.items() if ifd else []
                except Exception:
                    items = []
                for tag_id, value in items:
                    if tag_id is None:
                        continue
                    raw_info[f"{ifd_name}/{tag_id}"] = {
                        "type": type(value).__name__,
                        "repr": repr(value)[:200],
                        "str": str(value)[:200],
                        "is_bytes": isinstance(value, bytes),
                        "is_str": isinstance(value, str),
                        "is_int": isinstance(value, int),
                    }
            result["_debug"] = raw_info
        return result
    except FileNotFoundError as e:
        raise _not_found(e)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法读取 EXIF: {}", str(e)), "EXIF_ERROR"),
        )


@router.get("/file/{file_id}/raw")
def get_raw(file_id: str):
    """获取原始文件内容"""
    try:
        path = file_service.get_file_path(file_id)
        info = file_service.get_file_info(file_id)
        return FileResponse(
            path,
            media_type=info.get("mime_type", "application/octet-stream"),
            filename=info.get("filename", ""),
        )
    except FileNotFoundError as e:
        raise _not_found(e)


@router.get("/file/{file_id}/image-preview")
def get_image_preview(file_id: str, request: Request):
    """图片预览：浏览器不能直接解码的 RAW（CR2 / CRW）取内嵌 JPEG。

    普通图片仍按原始字节下发（与 ``/raw`` 一致，但不带下载文件名）；RAW 容器
    直接下发会让 ``<img>`` 断链，因此由注册表的 ``image_preview_provider`` 按
    真实偏移/长度取出完整内嵌 JPEG，并声明正确的 ``image/jpeg``。

    预览字节只由文件内容决定，按 ETag + ``private, max-age`` 允许浏览器复用；
    条件命中时在读取/切片文件之前就返回 304，避免重复整份字节传输。
    """
    try:
        info = file_service.get_file_info(file_id)
        path = file_service.get_file_path(file_id)
        spec = registry.match(
            info["filename"], info["mime_type"], info["mime_type_detected"]
        )
        provider = spec.image_preview_provider if spec.image_preview else None
        headers = _image_preview_headers(
            file_id, info["size"], spec.id if provider else "source"
        )
        if _etag_matches(request.headers.get("if-none-match"), headers["ETag"]):
            return Response(status_code=304, headers=headers)
        if provider is None:
            return FileResponse(
                path,
                media_type=info.get("mime_type") or "application/octet-stream",
                headers=headers,
            )
        raw, mime = provider(path)
        return Response(
            content=raw,
            media_type=mime,
            headers=headers,
        )
    except FileNotFoundError as e:
        raise _not_found(e)
    except LazyStructureError as e:
        raise HTTPException(
            status_code=400,
            detail=_error_detail(e, "IMAGE_PREVIEW_ERROR"),
        )
    except Exception:
        raise HTTPException(
            status_code=400,
            detail=_detail(_M("无法生成图片预览"), "IMAGE_PREVIEW_ERROR"),
        )
