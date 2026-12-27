import { LOCALES, useLocale } from "@/i18n"

/**
 * 语言切换器：页首右列，与累计计数同一行右对齐。
 * 两态切换（中 / EN），当前语言高亮；只在用户点击时写入存储。
 */
export function LocaleSwitcher() {
  const { locale, setLocale, t } = useLocale()

  return (
    <div
      role="group"
      aria-label={t("locale.switch")}
      className="flex shrink-0 items-center gap-0.5 rounded-md border border-border p-0.5"
    >
      {LOCALES.map((item) => {
        const active = locale === item
        return (
          <button
            key={item}
            type="button"
            aria-pressed={active}
            onClick={() => setLocale(item)}
            className={`rounded px-1.5 py-0.5 text-xs leading-4 transition-colors ${
              active
                ? "bg-accent text-accent-foreground font-medium"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            {t(item === "zh" ? "locale.zh" : "locale.en")}
          </button>
        )
      })}
    </div>
  )
}
