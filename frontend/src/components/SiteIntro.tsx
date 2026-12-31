import { useLocale } from "@/i18n";

/** 问题反馈收件地址：不随语言变化，正文里用 `{0}` 占位插入链接 */
const FEEDBACK_EMAIL = "artozi@outlook.com";

/** 问题反馈：仅在已有文件信息时插入，与预览框同批出现，无文件时不占位 */
export function BugReport() {
  const { t } = useLocale();
  // 文案里的 `{0}` 留给邮件地址：拆成前后两段，中间渲染 mailto 链接
  const [before, after] = t("about.bugReportText").split("{0}");

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-4 text-sm">
      <h2 className="mb-2 border-b pb-1 text-base font-semibold">
        {t("about.bugReportTitle")}
      </h2>
      <p className="leading-relaxed text-muted-foreground">
        {before}
        <a
          href={`mailto:${FEEDBACK_EMAIL}`}
          className="text-primary underline underline-offset-2 hover:text-accent-foreground"
        >
          {FEEDBACK_EMAIL}
        </a>
        {after}
      </p>
    </div>
  );
}
