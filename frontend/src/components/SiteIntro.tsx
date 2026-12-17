import { useEffect, useState } from "react";
import { FILE_ANALYZED_EVENT, getSiteStats } from "@/services/api";
import { MarkdownBody } from "@/components/MarkdownPreview";

export function SiteIntro() {
  const [content, setContent] = useState("");
  const [analyzedFiles, setAnalyzedFiles] = useState<number | null>(null);

  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}about.md`)
      .then((res) => res.text())
      .then((text) => setContent(text))
      .catch(() => {});
  }, []);

  // 加载累计分析计数，并在新文件分析完成后刷新
  useEffect(() => {
    const loadStats = () => {
      getSiteStats()
        .then((stats) => setAnalyzedFiles(stats.analyzed_files))
        .catch(() => {
          // 统计接口不可用时保持原值
        });
    };
    loadStats();
    window.addEventListener(FILE_ANALYZED_EVENT, loadStats);
    return () => window.removeEventListener(FILE_ANALYZED_EVENT, loadStats);
  }, []);

  if (!content && analyzedFiles === null) return null;

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-2">
      {content && (
        <MarkdownBody
          content={content}
          className="text-xs text-zinc-400 [&_h2]:text-sm [&_h3]:text-xs [&_li]:text-xs [&>*:first-child]:mt-0 [&>*:last-child]:mb-0"
        />
      )}
      {analyzedFiles !== null && (
        <p className="text-xs text-muted-foreground border-t border-border pt-2 mx-4 mt-1">
          自上线以来，本站已累计分析{" "}
          <span className="text-base font-bold text-accent-foreground">
            {analyzedFiles.toLocaleString()}
          </span>{" "}
          个文件
        </p>
      )}
    </div>
  );
}
