/**
 * 格式介绍页的类型定义（单独成文件，避免各家族的正文模块反过来 import 汇总模块造成循环依赖）。
 *
 * `formats.ts` 只做汇总与地址映射，正文按家族拆在 `formats-*.ts`：
 * - `formats.ts`：PSD / PSB、CR2、文件头对照表（第一批）
 * - `formats-images.ts`：JPEG、PNG、GIF、BMP
 * - `formats-raw.ts`：TIFF、CRW、DNG、ARW、NEF、RAF
 * - `formats-docs.ts`：PDF、AI、CDR
 * - `formats-archive.ts`：ZIP、RAR、7z、EPUB
 * - `formats-text.ts`：结构化文本与纯文本（JSON / XML / HTML / CSS / Markdown / TXT）
 *
 * 所有正文模块与 `vite.config.ts` 一样是「纯数据」：不 import 任何 React / 浏览器 API。
 */

import type { SiteSection } from "./site.ts"

/** 全部格式介绍页的页面标识（同时是 `ContentPageKey` 的子集与 URL 目录名的来源） */
export type FormatPageId =
  | "psd"
  | "cr2"
  | "crw"
  | "tiff"
  | "dng"
  | "arw"
  | "nef"
  | "raf"
  | "jpeg"
  | "png"
  | "gif"
  | "bmp"
  | "pdf"
  | "ai"
  | "cdr"
  | "zip"
  | "rar"
  | "7z"
  | "epub"
  | "text"
  | "signature"

/** 单个格式介绍页的正文：页内标题 + 导语 + 各节（h3） */
export interface FormatPageContent {
  heading: string
  lead: string
  sections: SiteSection[]
}

/** 一个家族模块的导出形状：中英各一份，键为页面标识 */
export interface FormatFamilyContent {
  zh: Partial<Record<FormatPageId, FormatPageContent>>
  en: Partial<Record<FormatPageId, FormatPageContent>>
}
