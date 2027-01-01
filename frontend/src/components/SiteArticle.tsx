import { Blocks } from "@/components/SiteBlocks";
import { SITE_CONTENT } from "@/content/site";
import { useLocale } from "@/i18n";

/**
 * 常见问题页正文（七个 H2 与各自内容）：内容来自 `src/content/site.ts`，
 * 与构建期注入的常见问题页 `<noscript>` 静态正文、`FAQPage` JSON-LD 同源。
 * 只渲染分节内容，卡片外壳、页首与页内标题由 `FaqPage` 提供；分节用 h3，
 * 与页首的 h1（File Lancet）和页内 h2（常见问题与使用说明）形成正确的大纲。
 * 正文块渲染（含字段表与相关页面）与格式介绍页共用 `SiteBlocks` 的 `Blocks`。
 */
export function SiteArticle() {
  const { locale } = useLocale();
  const site = SITE_CONTENT[locale];

  return (
    <>
      {site.sections.map((section) => (
        <section key={section.id} id={section.id} className="mb-4 last:mb-0">
          <h3 className="mb-2 border-b pb-1 text-base font-semibold">
            {section.heading}
          </h3>
          <Blocks blocks={section.blocks} />
        </section>
      ))}
    </>
  );
}
