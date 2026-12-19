import type {
  FileAnalysis,
  FileInfo,
  FileStructure,
  FileUploadResponse,
  TextContent,
  TextPage,
  HexData,
  TextStats,
  SearchRequest,
  SearchResult,
  URLRequest,
  ExifData,
  SiteStats,
} from "../types";

/** 接口根路径：跟随站点子路径（生产为 /filelancet/api，开发由 Vite 代理转发到后端 /api） */
export const API_BASE_URL = `${import.meta.env.BASE_URL}api`.replace(/\/+$/, "");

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
  const res = await fetch(`${API_BASE_URL}${path}`, options);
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

/** 分页获取文本内容（按行寻址，首屏只需一页） */
export async function getFileTextPage(
  id: string,
  encoding: string,
  start = 1,
  lines = 200
): Promise<TextPage> {
  const params = new URLSearchParams({
    encoding,
    start: String(start),
    lines: String(lines),
  });
  return request<TextPage>(`/file/${id}/text?${params.toString()}`);
}

/** 获取全文（仅小文件，供 Markdown 整体渲染） */
export async function getFileText(
  id: string,
  encoding?: string
): Promise<TextContent> {
  const params = encoding ? `?encoding=${encoding}` : "";
  return request<TextContent>(`/file/${id}/text/full${params}`);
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

/** 获取文件分析结果（结构种类与可用能力） */
export async function getFileAnalysis(id: string): Promise<FileAnalysis> {
  return request<FileAnalysis>(`/file/${id}/analysis`);
}

/** 结构查询：按节点路径定位、子项分页或按需取完整值 */
export interface StructureQuery {
  /** 节点路径（从根开始的子项序号，如 /1/0） */
  path?: string;
  /** 子项起始序号 */
  offset?: number;
  /** 单页子项数量 */
  limit?: number;
  /** 是否返回该节点的完整值 */
  value?: boolean;
}

/** 获取文件结构树（JSON / XML / HTML / CSS / JPEG / TIFF 均为按节点分页的惰性结构） */
export async function getFileStructure(
  id: string,
  query?: StructureQuery
): Promise<FileStructure> {
  const params = new URLSearchParams();
  if (query?.path) params.set("path", query.path);
  if (query?.offset) params.set("offset", String(query.offset));
  if (query?.limit) params.set("limit", String(query.limit));
  if (query?.value) params.set("value", "1");
  const qs = params.toString();
  return request<FileStructure>(`/file/${id}/structure${qs ? `?${qs}` : ""}`);
}

/** 获取 EXIF 数据 */
export async function getFileExif(id: string): Promise<ExifData> {
  return request<ExifData>(`/file/${id}/exif`);
}

/** 获取站点累计统计 */
export async function getSiteStats(): Promise<SiteStats> {
  return request<SiteStats>("/stats");
}

/** 健康检查 */
export async function healthCheck(): Promise<{ status: string }> {
  return request<{ status: string }>("/health");
}
