import { useLocale } from "@/i18n";

/**
 * 站脚：版权、站点回链、ICP 备案与公安备案。
 * 工具页与说明页共用同一份，避免两页的备案信息各自漂移。
 */
export function SiteFooter() {
  const { t } = useLocale();

  return (
    <footer className="mt-auto px-6 py-4 flex flex-wrap items-center justify-center gap-x-4 gap-y-2 text-xs text-faint border-t border-border bg-background/60 backdrop-blur-xl">
      <span>© {new Date().getFullYear()} File Lancet</span>
      <a
        href="https://artozi.com/"
        className="hover:text-foreground transition-colors"
      >
        {t("footer.moreTools")}
      </a>
      <a
        href="https://beian.miit.gov.cn/"
        target="_blank"
        rel="noopener noreferrer"
        className="hover:text-foreground transition-colors"
      >
        沪ICP备2026063802号-1
      </a>
      <a
        href="https://beian.mps.gov.cn/#/query/webSearch?code=31010702011005"
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1 hover:text-foreground transition-colors"
      >
        <img
          src="/assets/police-badge.png"
          alt={t("main.policeBadgeAlt")}
          className="h-4 w-auto"
        />
        沪公网安备31010702011005号
      </a>
    </footer>
  );
}
