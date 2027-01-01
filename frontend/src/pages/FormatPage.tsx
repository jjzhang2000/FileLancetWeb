import { Blocks } from "@/components/SiteBlocks";
import { SiteFooter } from "@/components/SiteFooter";
import { SiteHeader } from "@/components/SiteHeader";
import { FORMAT_CONTENT, type FormatPageId } from "@/content/formats";
import { officialSpecSection } from "@/content/formats-specs";
import { useLocale } from "@/i18n";

/** 与工具页、常见问题页共用的内容栏宽度 */
const CONTENT_MAX_WIDTH = "max-w-[800px]";

/**
 * 格式介绍页（`/filelancet/formats/<格式>/`、`/filelancet/file-signature/` 及各自的 `/en/` 版本）：
 * 纯内容页。页首与页脚与工具页、常见问题页共用同一组件，正文沿用 800px 单列、深色卡片与字号层级，
 * 不引入任何交互组件。标题层级：页首 h1（File Lancet）→ 本页 h2（格式名）→ 各节 h3。
 * 末尾固定追加「官方规范与定义」一节（数据在 `content/formats-specs.ts`，与 noscript 同源）。
 */
export function FormatPage({ page }: { page: FormatPageId }) {
  const { locale } = useLocale();
  const content = FORMAT_CONTENT[locale].pages[page];
  const sections = [...content.sections, officialSpecSection(locale, page)];

  return (
    <div className="min-h-dvh flex flex-col text-foreground">
      <SiteHeader page={page} />

      <main
        className={`mx-auto flex w-full ${CONTENT_MAX_WIDTH} flex-col gap-3 p-4`}
      >
        <article className="rounded-2xl border border-border bg-card shadow-panel p-4 text-sm">
          <h2 className="mb-2 border-b pb-1 text-lg font-semibold">
            {content.heading}
          </h2>
          <p className="mb-3 leading-relaxed text-muted-foreground">
            {content.lead}
          </p>
          {sections.map((section) => (
            <section key={section.id} id={section.id} className="mb-4 last:mb-0">
              <h3 className="mb-2 border-b pb-1 text-base font-semibold">
                {section.heading}
              </h3>
              <Blocks blocks={section.blocks} />
            </section>
          ))}
        </article>
      </main>

      <SiteFooter />
    </div>
  );
}
