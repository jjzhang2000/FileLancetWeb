import { SITE_CONTENT } from "@/content/site";
import { useLocale } from "@/i18n";
import { faqHref } from "@/lib/pages";

/**
 * 工具页的站点定位段：只保留一句话定位、支持格式概览与常见问题页入口。
 * 完整正文（七个 H2）与 FAQ 已迁到独立的常见问题页，避免两页内容重复。
 */
export function SiteSummary() {
  const { locale } = useLocale();
  const site = SITE_CONTENT[locale];

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-4 text-sm">
      <p className="leading-relaxed text-muted-foreground">{site.summary}</p>
      <p className="mt-2 leading-relaxed text-muted-foreground">
        {site.formatLine}
      </p>
      <p className="mt-3">
        <a
          href={faqHref(locale)}
          className="text-primary underline underline-offset-2 hover:text-accent-foreground"
        >
          {site.faqLink}
        </a>
      </p>
    </div>
  );
}
