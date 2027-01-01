import { SITE_CONTENT, type SiteInlinePart } from "@/content/site";
import { useLocale } from "@/i18n";
import { pageHref } from "@/lib/pages";

/** 链接样式：与站内其它链接一致（可点即看得出可点） */
const LINK_CLASS =
  "text-primary underline underline-offset-2 hover:text-accent-foreground";

/**
 * 工具页的概览段：四段文案（定位 → 怎么判断格式 → 支持格式概览 → 常见问题入口），
 * 一段一行，仍是简短概览；长文只在常见问题页。
 * 链接只落在数据里标了 `page` 的片段上：第二段的「文件头（魔数）对照表」、
 * 第三段的 `PSD/PSB` 与 `CR2`（`CR2/CRW` 只链 CR2，CRW 保持纯文本）、第四段整句指 FAQ 页。
 */
export function SiteSummary() {
  const { locale } = useLocale();
  const site = SITE_CONTENT[locale];

  /** 行内片段：带 `page` 的是站内链接，其余按纯文本输出 */
  const renderPart = (part: SiteInlinePart, index: number) =>
    part.page ? (
      <a key={index} href={pageHref(locale, part.page)} className={LINK_CLASS}>
        {part.text}
      </a>
    ) : (
      <span key={index}>{part.text}</span>
    );

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-4 text-sm">
      {site.overview.map((paragraph, index) => (
        <p
          key={index}
          className={`leading-relaxed text-muted-foreground${
            index > 0 ? " mt-2" : ""
          }`}
        >
          {paragraph.map(renderPart)}
        </p>
      ))}
    </div>
  );
}
