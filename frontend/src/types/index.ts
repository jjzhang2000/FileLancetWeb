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

/** 文本内容（全文，仅小文件使用） */
export interface TextContent {
  content: string;
  encoding: string;
}

/** 分页文本中的一行 */
export interface TextLine {
  line: number;
  text: string;
  /** 该行过长被截断 */
  truncated: boolean;
}

/** 分页文本内容 */
export interface TextPage {
  encoding: string;
  start_line: number;
  lines: TextLine[];
  has_more: boolean;
  /** 本页被截断的行数 */
  truncated_lines: number;
}

/** Hex 数据 */
export interface HexData {
  offset: number;
  total_size: number;
  bytes: number[];
  ascii: string;
  /** 统一格式的 hexdump 文本（与结构树字节节点预览共用同一实现） */
  dump: string;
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
  /** 命中过多被截断 */
  truncated?: boolean;
}

/** 数据节点点击时传给节点框的定位信息 */
export interface DataNodeTarget {
  path: string;
  label: string;
  /** label 的英文版；为空回退中文 */
  label_en?: string;
  offset: number;
  length: number;
}

/** 结构种类：树状 / 列表 / 字节序列 */
export type StructureKind = "tree" | "list" | "bytes";

/** 结构节点（三类结构的统一模型，可任意嵌套） */
export interface StructureNode {
  kind: StructureKind;
  name: string;
  label: string;
  /** label 的英文版（后端随节点一起下发，英文界面直接使用；为空回退中文） */
  label_en?: string;
  offset: number;
  length: number;
  description: string;
  /** description 的英文版；为空回退中文 */
  description_en?: string;
  children: StructureNode[];
  /** 格式专属字段（如 EXIF tag_id）；数据类节点带 tree_data 标记 */
  extra: Record<string, unknown>;
}

/** 结构规范链接 */
export interface StructureReference {
  label: string;
  label_en?: string;
  url: string;
}

/** 数据节点的预览能力（图片 / 文本 / HTML） */
export interface NodePreviewCapability {
  kind: "image" | "text" | "html";
  mime: string;
  note: string;
  note_en?: string;
}

/** 压缩条目解压后可用的结构分析格式 */
export interface NodeStructureCapability {
  format: string;
  label: string;
  label_en?: string;
  page_size: number;
}

/** 数据节点信息：字节区间与节点框可用的标签页能力 */
export interface DataNodeInfo {
  path: string;
  name: string;
  offset: number;
  length: number;
  page_size: number;
  preview: NodePreviewCapability | null;
  structure: NodeStructureCapability | null;
  note: string;
  note_en?: string;
}

/** 节点内的 Hex 分页：offset 相对节点起点，地址列取文件绝对偏移 */
export interface NodeHexData {
  offset: number;
  absolute_offset: number;
  total_size: number;
  page_size: number;
  bytes: number[];
  ascii: string;
  dump: string;
}

/** 数据节点的文本 / HTML 预览 */
export interface NodeTextPreview {
  kind: "text" | "html";
  mime: string;
  text: string;
  truncated: boolean;
  note: string;
  note_en?: string;
}

/** 节点预览结果：图片给可直接渲染的 Blob URL，文本 / HTML 给文本 */
export type NodePreview =
  | { kind: "image"; mime: string; url: string; note: string; note_en?: string }
  | (NodeTextPreview & { kind: "text" | "html" });

/** 文件结构解析结果 */
export interface FileStructure {
  format: string;
  kind: StructureKind;
  total_size: number;
  root: StructureNode;
  references: StructureReference[];
  /** 惰性结构：当前节点路径 */
  path?: string;
  /** 当前节点的子项是否还有下一页 */
  has_more?: boolean;
  /** 下一页子项的起始序号 */
  next_offset?: number;
  /** 按需展开的完整值（仅 value 请求返回） */
  value?: string | null;
  value_truncated?: boolean;
}

/** 文件分析结果：结构种类与可用能力 */
export interface FileAnalysis {
  structure_kind: StructureKind;
  format: string;
  format_label: string;
  /** format_label 的英文版 */
  format_label_en?: string;
  /** 附加预览能力：图片 / Markdown / EPUB、PDF 书籍 */
  preview: "image" | "markdown" | "epub" | "pdf" | null;
  /** 文本类文件的检测编码 */
  encoding: string | null;
  /** 是否可给出结构树 */
  structure_available: boolean;
}

/** EPUB 目录里的一章：阅读顺序里的序号、标题与原始 href */
export interface EpubChapterRef {
  index: number;
  title: string;
  href: string;
}

/** EPUB 书籍目录：按 OPF spine 串起的章节表与体积提示 */
export interface EpubOutline {
  title: string;
  chapters: EpubChapterRef[];
  chapter_count: number;
  declared_bytes: number;
  note: string;
  note_en?: string;
}

/** EPUB 章节内容：已净化的 HTML（图片走 data-epub-path）与可读提示 */
export interface EpubChapter {
  index: number;
  title: string;
  html: string;
  chapter_count: number;
  truncated: boolean;
  note: string;
  note_en?: string;
}

/** PDF 书籍目录：书名、页数与可读提示 */
export interface PdfOutline {
  title: string;
  page_count: number;
  encrypted: boolean;
  note: string;
  note_en?: string;
}

/** 大段字节属性展开后的节点（XMP 树 / ICC 头部与 tag / MakerNote IFD） */
export interface ExifDetailNode {
  label: string;
  label_en?: string;
  value: string;
  /** value 的英文版；为空回退中文 */
  value_en?: string;
  children?: ExifDetailNode[];
}

/** 大段字节属性的深入解析结果 */
export interface ExifDetail {
  kind: "xmp" | "icc" | "makernote" | string;
  note: string;
  note_en?: string;
  nodes: ExifDetailNode[];
}

/** EXIF 条目 */
export interface ExifEntry {
  tag_id: number;
  tag_name: string;
  value: string;
  /** value 的英文版；为空回退中文 */
  value_en?: string;
  ifd: string;
  /** XMP / ICC / MakerNote 等大段属性的展开详情 */
  detail?: ExifDetail | null;
}

/** EXIF 数据 */
export interface ExifData {
  entries: ExifEntry[];
}

/** 站点累计统计 */
export interface SiteStats {
  /** 上线以来累计分析的文件数 */
  analyzed_files: number;
}
