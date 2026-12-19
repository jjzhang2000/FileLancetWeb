"""File-related API routes."""

import httpx
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import ENABLE_URL_IMPORT, MAX_UPLOAD_BYTES
from app.models.schemas import (
    FileInfo,
    FileUploadResponse,
    HexData,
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
from app.structure import LazyStructureError, registry

router = APIRouter(tags=["file"])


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
            detail={
                "code": "FILE_TOO_LARGE",
                "message": f"文件大小超过上限（最大 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB）",
            },
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/file/url")
def load_from_url(req: URLRequest):
    """通过 URL 加载文件"""
    if not ENABLE_URL_IMPORT:
        # 关闭状态直接短路：不解析 URL、不发起任何出站请求，避免 SSRF
        raise HTTPException(
            status_code=403,
            detail={
                "code": "URL_IMPORT_DISABLED",
                "message": "URL 导入功能已关闭",
            },
        )
    try:
        info = file_service.download_from_url(req.url)
        stats_service.increment_analyzed_files()
        return FileUploadResponse(**info)
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=502, detail=f"下载失败: HTTP {e.response.status_code}"
        )
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"下载失败: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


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
        raise HTTPException(status_code=404, detail=str(e))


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
        raise HTTPException(status_code=404, detail=str(e))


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
        raise HTTPException(status_code=404, detail=str(e))
    except LazyStructureError as e:
        # 结构无法解析（格式错误、路径不存在、节点没有值）：给出可读原因
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        # 兜底：不把 Python 异常原文暴露给前端
        raise HTTPException(status_code=400, detail="无法解析该文件的结构")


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
        raise HTTPException(status_code=404, detail=str(e))
    except LookupError:
        raise HTTPException(status_code=400, detail=f"不支持的编码: {encoding}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/file/{file_id}/text/full")
def get_full_text(file_id: str, encoding: str = "utf-8"):
    """一次性获取全文（仅用于需要整体渲染的 Markdown 预览等小文件场景）"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.read_text(path, encoding)
        return TextContent(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except LookupError:
        raise HTTPException(status_code=400, detail=f"不支持的编码: {encoding}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/file/{file_id}/hex")
def get_hex(file_id: str, offset: int = 0, length: int = 256):
    """分页获取 Hex 数据"""
    try:
        path = file_service.get_file_path(file_id)
        result = bytes_view.read_hex(path, offset, length)
        return HexData(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/file/{file_id}/stats")
def get_stats(file_id: str, encoding: str = "utf-8"):
    """获取文本统计"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.get_stats(path, encoding)
        return TextStats(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except LookupError:
        raise HTTPException(status_code=400, detail=f"不支持的编码: {encoding}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/file/{file_id}/search")
def search(file_id: str, req: SearchRequest, encoding: str = "utf-8"):
    """搜索文本"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.search(path, req.query, req.regex, encoding)
        return SearchResult(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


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
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"无法读取 EXIF: {str(e)}")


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
        raise HTTPException(status_code=404, detail=str(e))
