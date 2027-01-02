import type { Locale } from "@/i18n";
import type { ContentPageKey } from "@/content/site";

/** 构建基路径（`/filelancet/`）：站内链接一律由它拼出，部署到子路径也不会断 */
const BASE_URL = import.meta.env.BASE_URL;

/** 工具页：中文 `/filelancet/`，英文 `/filelancet/en/` */
export function toolHref(locale: Locale): string {
  return locale === "en" ? `${BASE_URL}en/` : BASE_URL;
}

/** 常见问题页：中文 `/filelancet/faq/`，英文 `/filelancet/en/faq/` */
export function faqHref(locale: Locale): string {
  return locale === "en" ? `${BASE_URL}en/faq/` : `${BASE_URL}faq/`;
}

/**
 * 格式介绍页的目录名：除文件头对照表是 `file-signature/` 外，
 * 其余一律 `formats/<页面标识>/`（与 `content/formats.ts` 里的绝对地址一一对应）。
 */
const FORMAT_SLUGS: Record<Exclude<ContentPageKey, "tool" | "faq">, string> = {
  psd: "formats/psd/",
  cr2: "formats/cr2/",
  crw: "formats/crw/",
  tiff: "formats/tiff/",
  dng: "formats/dng/",
  arw: "formats/arw/",
  nef: "formats/nef/",
  raf: "formats/raf/",
  jpeg: "formats/jpeg/",
  png: "formats/png/",
  gif: "formats/gif/",
  bmp: "formats/bmp/",
  pdf: "formats/pdf/",
  ai: "formats/ai/",
  cdr: "formats/cdr/",
  zip: "formats/zip/",
  rar: "formats/rar/",
  "7z": "formats/7z/",
  epub: "formats/epub/",
  text: "formats/text/",
  signature: "file-signature/",
};

/** 任意页面在本语言下的路径（`page` 是正文块里的页面标识） */
export function pageHref(locale: Locale, page: ContentPageKey): string {
  if (page === "tool") return toolHref(locale);
  if (page === "faq") return faqHref(locale);
  const slug = FORMAT_SLUGS[page];
  return locale === "en" ? `${BASE_URL}en/${slug}` : `${BASE_URL}${slug}`;
}

/** 目录名 → 页面标识（`resolveContentPage` 与构建期入口判定共用一张表） */
export function pageFromPath(pathname: string = window.location.pathname): ContentPageKey {
  const base = BASE_URL.replace(/\/+$/, "");
  if (!pathname.startsWith(base)) return "tool";
  // `?` 与 `#` 之后的片段不参与判定（整页跳转前也可能带查询串）
  const segments = pathname
    .slice(base.length)
    .split(/[?#]/)[0]
    .split("/")
    .filter(Boolean);
  const rest = segments[0] === "en" ? segments.slice(1) : segments;
  if (rest[0] === "faq") return "faq";
  if (rest[0] === "file-signature") return "signature";
  if (rest[0] === "formats") {
    const slug = rest[1];
    const match = (Object.keys(FORMAT_SLUGS) as Array<Exclude<ContentPageKey, "tool" | "faq">>).find(
      (key) => FORMAT_SLUGS[key] === `formats/${slug}/`
    );
    if (match) return match;
  }
  return "tool";
}

/** 是否为格式介绍页（除工具页与常见问题页之外都是格式页） */
export function isFormatPage(
  page: ContentPageKey
): page is Exclude<ContentPageKey, "tool" | "faq"> {
  return page !== "tool" && page !== "faq";
}

/** 当前地址对应哪个页面（工具页 / 常见问题页 / 各格式页） */
export function resolveContentPage(pathname?: string): ContentPageKey {
  return pageFromPath(pathname);
}

/** 当前地址是否为常见问题页（兼容旧调用点） */
export function isFaqPath(pathname?: string): boolean {
  return pageFromPath(pathname) === "faq";
}
