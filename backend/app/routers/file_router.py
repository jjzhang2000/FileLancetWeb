"""File-related API routes."""

import httpx
from fastapi import APIRouter, File, HTTPException, UploadFile

from app.models.schemas import (
    EncodingResult,
    FileInfo,
    FileUploadResponse,
    HexData,
    SearchRequest,
    SearchResult,
    TextContent,
    TextStats,
    URLRequest,
)
from app.services import binary_service, file_service, text_service

router = APIRouter(tags=["file"])


@router.post("/file/upload")
async def upload_file(file: UploadFile = File(...)):
    """上传文件"""
    try:
        info = file_service.save_upload(file)
        return FileUploadResponse(**info)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/file/url")
async def load_from_url(req: URLRequest):
    """通过 URL 加载文件"""
    try:
        info = file_service.download_from_url(req.url)
        return FileUploadResponse(**info)
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=502, detail=f"下载失败: HTTP {e.response.status_code}"
        )
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"下载失败: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/file/{file_id}/meta")
async def get_meta(file_id: str):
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


@router.get("/file/{file_id}/text")
async def get_text(file_id: str, encoding: str = "utf-8"):
    """获取文本内容"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.read_text(path, encoding)
        return TextContent(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail=f"无法以 {encoding} 解码此文件")


@router.get("/file/{file_id}/hex")
async def get_hex(file_id: str, offset: int = 0, length: int = 256):
    """分页获取 Hex 数据"""
    try:
        path = file_service.get_file_path(file_id)
        result = binary_service.read_hex(path, offset, length)
        return HexData(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/file/{file_id}/base64")
async def get_base64(file_id: str, offset: int = 0, length: int = 4096):
    """获取 Base64 编码"""
    try:
        path = file_service.get_file_path(file_id)
        result = binary_service.get_base64(path, offset, length)
        return result
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/file/{file_id}/stats")
async def get_stats(file_id: str, encoding: str = "utf-8"):
    """获取文本统计"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.get_stats(path, encoding)
        return TextStats(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/file/{file_id}/search")
async def search(file_id: str, req: SearchRequest):
    """搜索文本"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.search(path, req.query, req.regex)
        return SearchResult(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/file/{file_id}/detect-encoding")
async def detect_encoding(file_id: str):
    """检测文件编码"""
    try:
        path = file_service.get_file_path(file_id)
        result = text_service.detect_encoding(path)
        return EncodingResult(**result)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
