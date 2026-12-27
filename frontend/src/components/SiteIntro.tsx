import { useEffect, useState } from "react";
import { MarkdownBody } from "@/components/MarkdownPreview";
import { message, useLocale, type Locale } from "@/i18n";
import type { MessageKey } from "@/i18n/zh";

/** 已解析的 about 内容：文本 + 实际使用的语言（英文缺失时回退中文） */
interface AboutDoc {
  text: string;
  locale: Locale;
}

/** 每种语言只请求一次；支持列表与免责声明两块框共用 */
const aboutPromises = new Map<Locale, Promise<AboutDoc>>();

/**
 * 加载 `about.{locale}.md`，缺失时回退 `about.zh.md`。
 * 回退时连语言一起回退：节标题按实际内容语言取，才能正确切段。
 */
function loadAbout(locale: Locale): Promise<AboutDoc> {
  const cached = aboutPromises.get(locale);
  if (cached) return cached;

  const base = import.meta.env.BASE_URL;
  const fetchText = (name: string) =>
    fetch(`${base}${name}`).then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.text();
    });

  const promise: Promise<AboutDoc> = fetchText(`about.${locale}.md`)
    .then((text) => ({ text, locale }))
    .catch(async () => ({ text: await fetchText("about.zh.md"), locale: "zh" as Locale }))
    .catch(() => ({ text: "", locale }));

  aboutPromises.set(locale, promise);
  return promise;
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

function useAboutSection(titleKey: MessageKey) {
  const { locale } = useLocale();
  const [content, setContent] = useState("");
  useEffect(() => {
    let cancelled = false;
    setContent("");
    loadAbout(locale)
      .then((doc) => {
        if (cancelled) return;
        setContent(extractSection(doc.text, message(doc.locale, titleKey)));
      })
      .catch(() => {
        // about 文件不可用时该框不渲染
      });
    return () => {
      cancelled = true;
    };
  }, [locale, titleKey]);
  return content;
}

const SECTION_CLASS =
  "p-2 text-xs text-zinc-400 [&_h2]:text-sm [&_h3]:text-xs [&_li]:text-xs [&>*:first-child]:mt-0 [&>*:last-child]:mb-0";

/** 支持的文件格式（about 的「支持的文件格式」一节） */
export function SupportFormats() {
  const content = useAboutSection("about.supportTitle");
  if (!content) return null;

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-2">
      <MarkdownBody content={content} className={SECTION_CLASS} />
    </div>
  );
}

/** 免责声明（about 的「免责声明」一节） */
export function Disclaimer() {
  const content = useAboutSection("about.disclaimerTitle");
  if (!content) return null;

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-2">
      <MarkdownBody content={content} className={SECTION_CLASS} />
    </div>
  );
}

/** 问题反馈：仅在已有文件信息时插入，与预览框同批出现，无文件时不占位 */
export function BugReport() {
  const { t } = useLocale();
  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-2">
      <MarkdownBody content={t("about.bugReport")} className={SECTION_CLASS} />
    </div>
  );
}
