import type {
  DataNodeInfo,
  EpubChapter,
  EpubOutline,
  FileAnalysis,
  FileInfo,
  FileStructure,
  FileUploadResponse,
  NodeHexData,
  NodePreview,
  NodeTextPreview,
  PdfOutline,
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
  if (!res.ok) throw await failure(res);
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

/** 数据节点信息：字节区间与 Hex / 预览 / 解压结构的可用能力 */
export async function getDataNode(
  id: string,
  path: string
): Promise<DataNodeInfo> {
  const params = new URLSearchParams({ path });
  return request<DataNodeInfo>(`/file/${id}/node?${params.toString()}`);
}

/** 节点内 Hex 分页（offset 相对节点起点，每页 16 行） */
export async function getDataNodeHex(
  id: string,
  path: string,
  offset = 0,
  length = 256
): Promise<NodeHexData> {
  const params = new URLSearchParams({
    path,
    offset: String(offset),
    length: String(length),
  });
  return request<NodeHexData>(`/file/${id}/node/hex?${params.toString()}`);
}

/** 节点预览：图片取 Blob URL，文本 / HTML 取解码后的文本 */
export async function getDataNodePreview(
  id: string,
  path: string
): Promise<NodePreview> {
  const params = new URLSearchParams({ path });
  const res = await fetch(
    `${API_BASE_URL}/file/${id}/node/preview?${params.toString()}`
  );
  if (!res.ok) throw await failure(res);
  const contentType = res.headers.get("content-type") ?? "";
  if (contentType.startsWith("image/")) {
    const blob = await res.blob();
    return {
      kind: "image",
      mime: contentType.split(";")[0],
      url: URL.createObjectURL(blob),
      note: "",
    };
  }
  const body = (await res.json()) as NodeTextPreview;
  return body;
}

/** 节点框 HTML 预览里包内图片的直链（按包内路径取，浏览器按缓存头复用） */
export function nodeResourceURL(id: string, path: string): string {
  const params = new URLSearchParams({ path });
  return `${API_BASE_URL}/file/${id}/node/resource?${params.toString()}`;
}

/** 压缩条目解压后的结构树：nodePath 定位数据节点，query.path 定位解压内容里的子项 */export async function getDataNodeStructure(
  id: string,
  nodePath: string,
  query?: StructureQuery
): Promise<FileStructure> {
  const params = new URLSearchParams({ path: nodePath });
  if (query?.path) params.set("inner", query.path);
  if (query?.offset) params.set("offset", String(query.offset));
  if (query?.limit) params.set("limit", String(query.limit));
  if (query?.value) params.set("value", "1");
  return request<FileStructure>(
    `/file/${id}/node/structure?${params.toString()}`
  );
}

/** 读取失败响应的业务提示（与 request 保持同一口径） */
async function failure(res: Response): Promise<ApiError> {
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
  return new ApiError(message, res.status, code);
}

/** 获取 EXIF 数据 */
export async function getFileExif(id: string): Promise<ExifData> {
  return request<ExifData>(`/file/${id}/exif`);
}

/** EPUB 书籍目录：按 OPF spine 顺序的章节表 */
export async function getEpubOutline(id: string): Promise<EpubOutline> {
  return request<EpubOutline>(`/file/${id}/epub`);
}

/** EPUB 单章内容：已净化的 HTML（禁脚本），图片由 epubResourceURL 提供 */
export async function getEpubChapter(
  id: string,
  index: number
): Promise<EpubChapter> {
  return request<EpubChapter>(`/file/${id}/epub/chapter?index=${index}`);
}

/** EPUB 章节内嵌图片的直链（按包内路径取，浏览器负责缓存与解码） */
export function epubResourceURL(id: string, path: string): string {
  const params = new URLSearchParams({ path });
  return `${API_BASE_URL}/file/${id}/epub/resource?${params.toString()}`;
}

/** PDF 书籍目录：书名与页数 */
export async function getPdfOutline(id: string): Promise<PdfOutline> {
  return request<PdfOutline>(`/file/${id}/pdf`);
}

/** PDF 单页渲染直链：width 为内容框实测宽度，后端按原页宽等比缩放 */
export function pdfPageURL(id: string, index: number, width: number): string {
  const params = new URLSearchParams({
    index: String(index),
    width: String(Math.round(width)),
  });
  return `${API_BASE_URL}/file/${id}/pdf/page?${params.toString()}`;
}

/** 获取站点累计统计 */
export async function getSiteStats(): Promise<SiteStats> {
  return request<SiteStats>("/stats");
}

/** 健康检查 */
export async function healthCheck(): Promise<{ status: string }> {
  return request<{ status: string }>("/health");
}
