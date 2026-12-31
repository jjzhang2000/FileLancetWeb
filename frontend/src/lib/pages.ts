import type { Locale } from "@/i18n";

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

/** 当前地址是否为常见问题页：base 之后任意一段是 `faq`（中英两个路径都命中） */
export function isFaqPath(
  pathname: string = window.location.pathname
): boolean {
  const base = BASE_URL.replace(/\/+$/, "");
  if (!pathname.startsWith(base)) return false;
  return pathname
    .slice(base.length)
    .split("/")
    .includes("faq");
}
