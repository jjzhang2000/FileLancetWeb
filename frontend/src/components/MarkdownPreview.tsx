import Markdown from "react-markdown";
import type { Components } from "react-markdown";
import { cn } from "@/lib/utils";
import { useT } from "@/i18n";

interface MarkdownPreviewProps {
  content: string;
}

const components: Components = {
  h1: ({ children }) => (
    <h1 className="text-lg font-semibold mb-3 mt-4">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="text-base font-semibold mb-2 mt-4 border-b pb-1">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="text-sm font-semibold mb-2 mt-3">{children}</h3>
  ),
  p: ({ children }) => (
    <p className="mb-2 leading-relaxed">{children}</p>
  ),
  ul: ({ children }) => (
    <ul className="list-disc pl-5 mb-2 space-y-1">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="list-decimal pl-5 mb-2 space-y-1">{children}</ol>
  ),
  li: ({ children }) => (
    <li className="text-sm">{children}</li>
  ),
  a: ({ href, children }) => {
    // mailto 直接在当前页唤起邮件客户端；新窗口打开只会留下空白标签页
    const isMailto = Boolean(href?.startsWith("mailto:"));
    return (
      <a
        href={href}
        className="text-primary underline underline-offset-2 hover:text-accent-foreground"
        {...(isMailto ? {} : { target: "_blank", rel: "noopener noreferrer" })}
      >
        {children}
      </a>
    );
  },
  code: ({ className, children, ...props }) => {
    // 围栏代码块即使不写语言，内容也带结尾换行；行内代码通常没有换行也没有 language 类
    const isBlock =
      Boolean(className?.includes("language-")) || String(children).includes("\n");
    if (!isBlock) {
      return <code className="bg-muted px-1 py-0.5 rounded text-xs font-mono" {...props}>{children}</code>;
    }
    return (
      <pre className="bg-muted rounded-md p-3 mb-2 overflow-auto text-xs font-mono whitespace-pre">
        <code className={cn("whitespace-pre", className)} {...props}>{children}</code>
      </pre>
    );
  },
  pre: ({ children }) => <>{children}</>,
  blockquote: ({ children }) => (
    <blockquote className="border-l-2 border-muted-foreground/30 pl-3 italic text-muted-foreground mb-2">
      {children}
    </blockquote>
  ),
  hr: () => <hr className="my-4 border-muted-foreground/20" />,
  img: ({ src, alt }) => (
    <img src={src} alt={alt} className="max-w-full rounded-md my-2" />
  ),
  table: ({ children }) => (
    <div className="overflow-auto mb-2">
      <table className="w-full border-collapse border text-sm">{children}</table>
    </div>
  ),
  th: ({ children }) => (
    <th className="border bg-muted px-3 py-1 text-left font-semibold">{children}</th>
  ),
  td: ({ children }) => (
    <td className="border px-3 py-1">{children}</td>
  ),
};

/** 统一的 Markdown 渲染主体：预览面板与网站简介共用同一套组件映射。 */
export function MarkdownBody({ content, className }: { content: string; className?: string }) {
  if (!content) return null;
  return (
    <div className={cn("p-4 text-sm leading-relaxed", className)}>
      <Markdown components={components}>{content}</Markdown>
    </div>
  );
}

export function MarkdownPreview({ content }: MarkdownPreviewProps) {
  const t = useT();
  if (!content) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground p-8">
        {t("markdown.empty")}
      </div>
    );
  }

  return (
    <div className="h-full border border-border rounded-2xl shadow-panel overflow-auto bg-card">
      <MarkdownBody content={content} />
    </div>
  );
}
