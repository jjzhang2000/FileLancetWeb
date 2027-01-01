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
 * 格式介绍页：中文在 `/filelancet/` 下，英文在 `/filelancet/en/` 下，
 * 三条路径与 `content/formats.ts` 里的绝对地址一一对应。
 */
const FORMAT_PATHS: Record<Exclude<ContentPageKey, "tool" | "faq">, string> = {
  psd: "formats/psd/",
  cr2: "formats/cr2/",
  signature: "file-signature/",
};

/** 任意页面在本语言下的路径（`page` 是正文块里的页面标识） */
export function pageHref(locale: Locale, page: ContentPageKey): string {
  if (page === "tool") return toolHref(locale);
  if (page === "faq") return faqHref(locale);
  const path = FORMAT_PATHS[page];
  return locale === "en" ? `${BASE_URL}en/${path}` : `${BASE_URL}${path}`;
}

/** 当前地址对应哪个页面：`faq` / `formats/psd` / `formats/cr2` / `file-signature`，其余按工具页 */
export function resolveContentPage(
  pathname: string = window.location.pathname
): ContentPageKey {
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
  if (rest[0] === "formats") {
    if (rest[1] === "psd") return "psd";
    if (rest[1] === "cr2") return "cr2";
  }
  if (rest[0] === "file-signature") return "signature";
  return "tool";
}

/** 当前地址是否为常见问题页（兼容旧调用点） */
export function isFaqPath(pathname?: string): boolean {
  return resolveContentPage(pathname) === "faq";
}
