import { SITE_CONTENT, type SiteBlock } from "@/content/site";
import { useLocale } from "@/i18n";

/** 正文块渲染：段落 / 列表 / 按类别展开的格式说明 / 问答 */
function Blocks({ blocks }: { blocks: SiteBlock[] }) {
  return (
    <>
      {blocks.map((block, index) => {
        if (block.type === "p") {
          return (
            <p key={index} className="mb-2 leading-relaxed text-muted-foreground">
              {block.text}
            </p>
          );
        }
        if (block.type === "ul") {
          return (
            <ul
              key={index}
              className="mb-3 list-disc space-y-1 pl-5 text-muted-foreground"
            >
              {block.items.map((item) => (
                <li key={item} className="leading-relaxed">
                  {item}
                </li>
              ))}
            </ul>
          );
        }
        if (block.type === "qa") {
          return (
            <dl key={index} className="mb-3 space-y-2">
              {block.items.map(({ q, a }) => (
                <div key={q}>
                  <dt className="font-medium text-foreground">{q}</dt>
                  <dd className="text-muted-foreground leading-relaxed">{a}</dd>
                </div>
              ))}
            </dl>
          );
        }
        return (
          <div key={index} className="mb-3 space-y-3">
            {block.groups.map((group) => (
              <div key={group.title}>
                <h4 className="mb-1 text-sm font-semibold">{group.title}</h4>
                <dl className="space-y-1">
                  {group.items.map(({ name, detail }) => (
                    <div key={name}>
                      <dt className="font-mono text-xs text-foreground">{name}</dt>
                      <dd className="pl-3 leading-relaxed text-muted-foreground">
                        {detail}
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        );
      })}
    </>
  );
}

/**
 * 常见问题页正文（七个 H2 与各自内容）：内容来自 `src/content/site.ts`，
 * 与构建期注入的常见问题页 `<noscript>` 静态正文、`FAQPage` JSON-LD 同源。
 * 只渲染分节内容，卡片外壳、页首与页内标题由 `FaqPage` 提供；分节用 h3，
 * 与页首的 h1（File Lancet）和页内 h2（常见问题与使用说明）形成正确的大纲。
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
