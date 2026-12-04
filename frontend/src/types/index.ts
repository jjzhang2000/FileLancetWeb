/** 文件基本信息 */
export interface FileInfo {
  id: string;
  filename: string;
  size: number;
  mime_type: string;
  /** 按文件头检测出的 MIME，无法识别时为 null */
  mime_type_detected?: string | null;
  /** 扩展名推断类型与内容检测类型是否不符 */
  mime_mismatch?: boolean;
  md5: string;
  sha256: string;
}

/** 文件上传/URL加载响应 */
export interface FileUploadResponse {
  id: string;
  filename: string;
  size: number;
}

/** 文本内容 */
export interface TextContent {
  content: string;
  encoding: string;
}

/** Hex 数据 */
export interface HexData {
  offset: number;
  total_size: number;
  bytes: number[];
  ascii: string;
}

/** 文本统计 */
export interface TextStats {
  lines: number;
  chars: number;
  words: number;
}

/** 搜索匹配项 */
export interface SearchMatch {
  line: number;
  col: number;
  text: string;
}

/** 搜索请求 */
export interface SearchRequest {
  query: string;
  regex: boolean;
}

/** 搜索响应 */
export interface SearchResult {
  matches: SearchMatch[];
}

/** 编码检测结果 */
export interface EncodingResult {
  encoding: string;
  confidence: number;
}

/** URL 加载请求 */
export interface URLRequest {
  url: string;
}

/** 文件类型枚举 */
export type FileViewMode = "txt" | "binary" | "image" | null;

/** EXIF 条目 */
export interface ExifEntry {
  tag_id: number;
  tag_name: string;
  value: string;
  ifd: string;
}

/** EXIF 数据 */
export interface ExifData {
  entries: ExifEntry[];
}

/** JPEG 结构段 */
export interface JpegSegment {
  marker: string;
  marker_name: string;
  offset: number;
  length: number;
  description: string;
  children: JpegSegment[];
}

/** JPEG 文件结构 */
export interface JpegStructure {
  file_size: number;
  segments: JpegSegment[];
}

/** 站点累计统计 */
export interface SiteStats {
  /** 上线以来累计分析的文件数 */
  analyzed_files: number;
}
