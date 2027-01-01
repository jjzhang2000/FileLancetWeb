import { SiteArticle } from "@/components/SiteArticle";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { SITE_CONTENT } from "@/content/site";
import { useLocale } from "@/i18n";
import { toolHref } from "@/lib/pages";

/** 与工具页共用的内容栏宽度 */
const CONTENT_MAX_WIDTH = "max-w-[800px]";

/**
 * 常见问题页（`/filelancet/faq/`、`/filelancet/en/faq/`）：纯内容页。
 * 页首与工具页共用 `SiteHeader`（logo、三行标题、右列语言切换 / GitHub / 计数完全一致）；
 * 正文沿用工具页的 800px 单列、深色卡片与字号层级，但不引入任何交互组件。
 * 标题层级：页首 h1（File Lancet）→ 本页 h2（常见问题与使用说明）→ 各节 h3。
 * 三个格式介绍页的入口不做独立一行，而是做进「支持的文件格式」列表里的格式名
 * （见 `content/site.ts` 的 `groups` 块与 `SiteBlocks`）。
 */
export function FaqPage() {
  const { locale } = useLocale();
  const site = SITE_CONTENT[locale];

  return (
    <div className="min-h-dvh flex flex-col text-foreground">
      <SiteHeader page="faq" />

      <main
        className={`mx-auto flex w-full ${CONTENT_MAX_WIDTH} flex-col gap-3 p-4`}
      >
        <article className="rounded-2xl border border-border bg-card shadow-panel p-4 text-sm">
          <h2 className="mb-2 border-b pb-1 text-lg font-semibold">
            {site.faq.heading}
          </h2>
          <p className="mb-3 leading-relaxed text-muted-foreground">
            {site.summary}
          </p>
          <SiteArticle />
          <p className="mt-4 border-t pt-3">
            <a
              href={toolHref(locale)}
              className="text-primary underline underline-offset-2 hover:text-accent-foreground"
            >
              {site.faq.backLink}
            </a>
          </p>
        </article>
      </main>

      <SiteFooter />
    </div>
  );
}
