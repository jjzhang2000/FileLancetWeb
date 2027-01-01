import { LOCALES, useLocale } from "@/i18n"
import { pageHref } from "@/lib/pages"
import type { ContentPageKey } from "@/content/site"

/**
 * 语言切换器：页首右列，与累计计数同一行右对齐。
 * 两态切换（中 / EN），当前语言高亮；切换即跳转到对应语言的独立 URL，
 * 语言由路径决定（不再依赖手选存储，分享出去的中英链接各自稳定）。
 *
 * `page` 决定切到哪一页的同语言版本：工具页、常见问题页与三个格式介绍页都在
 * 各自语言的同一页之间互切，不会把用户从正文页弹回工具页。
 */
export function LocaleSwitcher({ page = "tool" }: { page?: ContentPageKey }) {
  const { locale, t } = useLocale()

  return (
    <div
      role="group"
      aria-label={t("locale.switch")}
      className="flex shrink-0 items-center gap-0.5 rounded-md border border-border p-0.5"
    >
      {LOCALES.map((item) => {
        const active = locale === item
        return (
          <a
            key={item}
            href={pageHref(item, page)}
            hrefLang={item === "zh" ? "zh-CN" : "en"}
            aria-current={active ? "page" : undefined}
            className={`rounded px-1.5 py-0.5 text-xs leading-4 transition-colors ${
              active
                ? "bg-accent text-accent-foreground font-medium"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t(item === "zh" ? "locale.zh" : "locale.en")}
          </a>
        )
      })}
    </div>
  )
}
