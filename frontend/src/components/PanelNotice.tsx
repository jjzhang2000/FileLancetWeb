import type { ReactNode } from "react";

/** 内容区的整块提示卡：加载中 / 解析失败 / 空内容，结构框与 Markdown 预览共用 */
export function PanelNotice({
  children,
  error,
}: {
  children: ReactNode;
  error?: boolean;
}) {
  return (
    <div
      className={`flex h-full items-center justify-center rounded-2xl border border-border bg-card shadow-panel p-8 text-center text-sm ${
        error ? "text-destructive" : "text-muted-foreground"
      }`}
    >
      {children}
    </div>
  );
}
