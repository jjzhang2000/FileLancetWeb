import type { ReactNode } from "react";

/** 书籍预览的空态覆盖层：加载中 / 无内容 / 失败，盖在内容框上 */
export function PreviewState({
  children,
  error,
}: {
  children: ReactNode;
  error?: boolean;
}) {
  return (
    <div
      className={`absolute inset-0 flex items-center justify-center p-6 text-center text-sm ${
        error ? "text-destructive" : "text-muted-foreground"
      }`}
    >
      {children}
    </div>
  );
}
