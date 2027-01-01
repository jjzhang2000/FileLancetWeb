import { useEffect, useState } from "react";
import { LocaleSwitcher } from "@/components/LocaleSwitcher";
import type { ContentPageKey } from "@/content/site";
import { useLocale } from "@/i18n";
import { toolHref } from "@/lib/pages";
import { FILE_ANALYZED_EVENT, getSiteStats } from "@/services/api";

/** 单列布局的内容栏宽度：页首与所有框共用同一宽度 */
const CONTENT_MAX_WIDTH = "max-w-[800px]";

/** 页首右列 GitHub 入口：仓库地址本身不翻译，只有链接文案走字典 */
const GITHUB_REPO_URL = "https://github.com/jjzhang2000/FileLancetWeb";

/**
 * 站点页首（工具页与常见问题页共用）：保证两页的 logo、三行标题、右列三行
 * 的尺寸、行高与基线完全一致——页首总高 80px + 边框，工具页与常见问题页不差一像素。
 *
 * - 左：logo（80px 定宽）；中：File Lancet / 版本号 / 简介三行；右：语言切换 / GitHub / 累计计数。
 * - `page` 决定语言切换的去向：`tool` 切到对应语言的工具页，`faq` 切到对应语言的常见问题页。
 * - 计数器未就绪（接口失败或未返回）时仍占位 `h-6`，页首高度不抖动。
 */
export function SiteHeader({ page = "tool" }: { page?: ContentPageKey }) {
  const { locale, t, formatNumber } = useLocale();
  // 累计分析计数：新文件分析完成后由 FILE_ANALYZED_EVENT 触发刷新
  const [analyzedFiles, setAnalyzedFiles] = useState<number | null>(null);

  useEffect(() => {
    const loadSiteStats = () => {
      getSiteStats()
        .then((stats) => setAnalyzedFiles(stats.analyzed_files))
        .catch(() => {
          // 统计接口不可用时保持占位（右列高度不变）
        });
    };
    loadSiteStats();
    window.addEventListener(FILE_ANALYZED_EVENT, loadSiteStats);
    return () => window.removeEventListener(FILE_ANALYZED_EVENT, loadSiteStats);
  }, []);

  return (
    <header className="flex-shrink-0 border-b border-border bg-background/60 backdrop-blur-xl">
      {/* 三列：左 logo（定宽）/ 中三行标题左对齐 / 右三行（语言切换、GitHub、计数器）；
          左右两栏都是 80px 高，底对齐即逐行对齐。
          logo 与 H1 各自包在指向本语言工具页的链接里（各自独立链接，不嵌套）：工具页是自链接，
          常见问题页据此回到工具页，两者视觉与交互一致。 */}
      <div
        className={`mx-auto flex w-full ${CONTENT_MAX_WIDTH} items-end gap-3 px-4 py-2`}
      >
        <a
          href={toolHref(locale)}
          aria-label={t("header.homeLabel")}
          className="flex shrink-0 rounded-md hover:text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          <span
            className="material-symbols-outlined shrink-0 text-primary"
            style={{ fontSize: 80, lineHeight: 1 }}
            aria-hidden="true"
          >
            quick_reference
          </span>
        </a>
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-semibold tracking-tight leading-8">
            <a
              href={toolHref(locale)}
              className="rounded-md hover:text-primary hover:underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
            >
              File Lancet
            </a>
          </h1>
          <p className="text-base text-muted-foreground leading-6">v0.1.0</p>
          <p className="truncate text-base text-muted-foreground leading-6">
            {t("app.subtitle")}
          </p>
        </div>
        {/* 右列三行：语言切换 / GitHub 源码入口 / 累计计数。
            行高固定为 32 + 24 + 24 = 80px，与左侧标题三行（leading-8 + 2×leading-6）逐行对齐；
            计数器未就绪时仍占位，避免加载完成后页首高度变化。 */}
        <div className="flex shrink-0 flex-col items-end whitespace-nowrap leading-6">
          <div className="flex h-8 items-center justify-end">
            <LocaleSwitcher page={page} />
          </div>
          <a
            href={GITHUB_REPO_URL}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={t("main.githubRepo")}
            title={GITHUB_REPO_URL}
            className="flex h-6 items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
          >
            {/* GitHub mark：品牌 logo 不在 Material Symbols 里，按官方 16×16 mark 内联 */}
            <svg
              viewBox="0 0 16 16"
              aria-hidden="true"
              focusable="false"
              className="size-4 shrink-0 fill-current"
            >
              <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
            </svg>
            {t("main.githubSource")}
          </a>
          <div className="flex h-6 items-center justify-end">
            {analyzedFiles !== null && (
              <p className="text-right text-xs text-muted-foreground">
                {t("main.counterPrefix")}{" "}
                <span className="text-base font-bold text-accent-foreground">
                  {formatNumber(analyzedFiles)}
                </span>{" "}
                {t("main.counterSuffix")}
              </p>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}
