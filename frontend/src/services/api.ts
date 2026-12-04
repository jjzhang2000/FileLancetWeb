import type {
  FileInfo,
  FileUploadResponse,
  TextContent,
  HexData,
  TextStats,
  SearchRequest,
  SearchResult,
  EncodingResult,
  URLRequest,
  ExifData,
  JpegStructure,
  SiteStats,
} from "../types";

const BASE_URL = "/api";

/** 成功分析一个文件后派发的全局事件，用于刷新累计计数 */
export const FILE_ANALYZED_EVENT = "filelancet:file-analyzed";

/** 单文件上传上限（与后端 MAX_UPLOAD_BYTES 保持一致） */
export const MAX_UPLOAD_BYTES = 100 * 1024 * 1024;

/** 后端返回的业务错误 */
export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request<T>(
  path: string,
  options?: RequestInit
): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, options);
  if (!res.ok) {
    let message = `请求失败（HTTP ${res.status}）`;
    let code: string | undefined;
    try {
      const body = await res.json();
      const detail = body?.detail;
      if (typeof detail === "string") {
        message = detail;
      } else if (detail && typeof detail === "object") {
        if (typeof detail.message === "string") message = detail.message;
        if (typeof detail.code === "string") code = detail.code;
      }
    } catch {
      // 响应体不是 JSON 时沿用默认提示
    }
    throw new ApiError(message, res.status, code);
  }
  return res.json();
}

/** 上传文件 */
export async function uploadFile(file: File): Promise<FileUploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  return request<FileUploadResponse>("/file/upload", {
    method: "POST",
    body: formData,
  });
}

/** 通过 URL 加载文件 */
export async function loadFromURL(
  payload: URLRequest
): Promise<FileUploadResponse> {
  return request<FileUploadResponse>("/file/url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

/** 获取文件元信息 */
export async function getFileMeta(id: string): Promise<FileInfo> {
  return request<FileInfo>(`/file/${id}/meta`);
}

/** 获取文本内容 */
export async function getFileText(
  id: string,
  encoding?: string
): Promise<TextContent> {
  const params = encoding ? `?encoding=${encoding}` : "";
  return request<TextContent>(`/file/${id}/text${params}`);
}

/** 获取 Hex 数据 */
export async function getFileHex(
  id: string,
  offset = 0,
  length = 256
): Promise<HexData> {
  return request<HexData>(`/file/${id}/hex?offset=${offset}&length=${length}`);
}


/** 获取文本统计 */
export async function getFileStats(id: string, encoding?: string): Promise<TextStats> {
  const params = encoding ? `?encoding=${encoding}` : "";
  return request<TextStats>(`/file/${id}/stats${params}`);
}

/** 搜索文本 */
export async function searchFile(
  id: string,
  payload: SearchRequest,
  encoding?: string
): Promise<SearchResult> {
  const params = encoding ? `?encoding=${encoding}` : "";
  return request<SearchResult>(`/file/${id}/search${params}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

/** 检测文件编码 */
export async function detectEncoding(id: string): Promise<EncodingResult> {
  return request<EncodingResult>(`/file/${id}/detect-encoding`);
}

/** 获取 EXIF 数据 */
export async function getFileExif(id: string): Promise<ExifData> {
  return request<ExifData>(`/file/${id}/exif`);
}

/** 获取 JPEG 文件结构 */
export async function getJpegStructure(id: string): Promise<JpegStructure> {
  return request<JpegStructure>(`/file/${id}/jpeg-structure`);
}

/** 获取站点累计统计 */
export async function getSiteStats(): Promise<SiteStats> {
  return request<SiteStats>("/stats");
}

/** 健康检查 */
export async function healthCheck(): Promise<{ status: string }> {
  return request<{ status: string }>("/health");
}
