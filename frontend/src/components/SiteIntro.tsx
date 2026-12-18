import { useEffect, useState } from "react";
import { MarkdownBody } from "@/components/MarkdownPreview";

/** about.md 只请求一次，支持列表与免责声明两块框共用 */
let aboutPromise: Promise<string> | null = null;

function loadAbout(): Promise<string> {
  if (!aboutPromise) {
    aboutPromise = fetch(`${import.meta.env.BASE_URL}about.md`).then((res) =>
      res.text()
    );
  }
  return aboutPromise;
}

/** 取出「## 标题」到下一个二级标题之间的 Markdown 段落 */
function extractSection(markdown: string, title: string): string {
  const lines = markdown.split("\n");
  const start = lines.findIndex((line) => line.trim() === `## ${title}`);
  if (start === -1) return "";
  const body: string[] = [];
  for (let i = start; i < lines.length; i += 1) {
    if (i > start && /^##\s/.test(lines[i])) break;
    body.push(lines[i]);
  }
  return body.join("\n").trim();
}

function useAboutSection(title: string) {
  const [content, setContent] = useState("");
  useEffect(() => {
    let cancelled = false;
    loadAbout()
      .then((text) => {
        if (!cancelled) setContent(extractSection(text, title));
      })
      .catch(() => {
        // about.md 不可用时该框不渲染
      });
    return () => {
      cancelled = true;
    };
  }, [title]);
  return content;
}

const SECTION_CLASS =
  "p-2 text-xs text-zinc-400 [&_h2]:text-sm [&_h3]:text-xs [&_li]:text-xs [&>*:first-child]:mt-0 [&>*:last-child]:mb-0";

/** 支持的文件格式（about.md 的「支持的文件格式」一节） */
export function SupportFormats() {
  const content = useAboutSection("支持的文件格式");
  if (!content) return null;

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-2">
      <MarkdownBody content={content} className={SECTION_CLASS} />
    </div>
  );
}

/** 免责声明（about.md 的「免责声明」一节） */
export function Disclaimer() {
  const content = useAboutSection("免责声明");
  if (!content) return null;

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-2">
      <MarkdownBody content={content} className={SECTION_CLASS} />
    </div>
  );
}
