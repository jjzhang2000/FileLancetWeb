import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useWheelPaging } from "@/lib/wheel-paging";
import { epubResourceURL, getEpubChapter, getEpubOutline } from "@/services/api";
import type { EpubChapter, EpubOutline } from "@/types";

/** 翻页目标：具体页码，或「本章末页」（等实测出页数后再定位） */
type PageTarget = number | "last";

interface EpubPreviewProps {
  fileId: string;
}

/**
 * EPUB 书籍预览：按 OPF 阅读顺序逐章加载，正文按内容框的实际宽高整页分页。
 *
 * - 分页：正文排进一个高度等于内容框、列宽等于内容框宽度的多列容器，浏览器按
 *   「不可分割单元」断列——段落、标题、图片、列表项都带 break-inside: avoid，
 *   绝不跨页劈开；图片与相邻文字的间距随断页自然留白，不出现半行、半张图；
 *   单块本身高过一页时按行/按块继续分（段落按行续、图片等比缩到一页内）；
 * - 一页一屏：外层内容框裁切溢出、容器整体按 translateX(-页码 × 页宽) 平移，
 *   页宽/页高都取内容框实测值（窗口或 Tab 变化、图片解码完成后重新标定），
 *   没有写死的尺寸，也不出现内部滚动条；
 * - 翻页：滚轮沿用 `useWheelPaging`（一次手势只翻一页）；本章末页继续翻即加载
 *   下一章并从它的第一页开始，上一页则回到上一章末页；首页/末页按章节表两端定位；
 * - 渲染：正文是后端白名单净化过的 HTML（脚本、样式、事件属性、链接均已剥离），
 *   图片经 `data-epub-path` 换成资源接口直链，不执行任何书籍自带脚本。
 */
export function EpubPreview({ fileId }: EpubPreviewProps) {
  const [outline, setOutline] = useState<EpubOutline | null>(null);
  const [chapter, setChapter] = useState<EpubChapter | null>(null);
  const [chapterIndex, setChapterIndex] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // 当前页序号 + 内容框实测的页宽/页高/正文宽度：页数完全由实测值推导
  const [page, setPage] = useState(0);
  const [pageWidth, setPageWidth] = useState(0);
  const [pageHeight, setPageHeight] = useState(0);
  const [contentWidth, setContentWidth] = useState(0);

  const cardRef = useRef<HTMLDivElement>(null);
  const clipRef = useRef<HTMLDivElement>(null);
  const flowRef = useRef<HTMLDivElement>(null);
  const pendingPage = useRef<PageTarget>(0);
  // 请求令牌：换章或换文件后，旧响应直接丢弃
  const requestRef = useRef(0);

  const totalChapters = Math.max(outline?.chapter_count ?? 0, 0);

  const loadChapter = useCallback(
    async (index: number, target: PageTarget = 0) => {
      pendingPage.current = target;
      const token = ++requestRef.current;
      setLoading(true);
      try {
        const data = await getEpubChapter(fileId, index);
        if (token !== requestRef.current) return;
        setChapter(data);
        setChapterIndex(index);
        setPage(target === "last" ? 0 : target);
        setError(null);
      } catch (e) {
        if (token !== requestRef.current) return;
        setChapter(null);
        setError(e instanceof Error ? e.message : "章节加载失败");
      } finally {
        if (token === requestRef.current) setLoading(false);
      }
    },
    [fileId]
  );

  // 目录：换文件后重新取章节表，再加载第一章
  useEffect(() => {
    let cancelled = false;
    requestRef.current += 1;
    pendingPage.current = 0;
    setOutline(null);
    setChapter(null);
    setChapterIndex(0);
    setPage(0);
    setError(null);
    setLoading(true);
    getEpubOutline(fileId)
      .then((data) => {
        if (!cancelled) setOutline(data);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : "目录加载失败");
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [fileId]);

  useEffect(() => {
    if (!outline) return;
    if (outline.chapter_count <= 0) {
      setError("这本电子书没有可预览的章节");
      setLoading(false);
      return;
    }
    void loadChapter(0, 0);
  }, [outline, loadChapter]);

  /**
   * 标定一次分页：页宽/页高取内容框实测值，正文宽度按列内元素的真实边界量
   * （多列布局下元素可能被拆成多个列片段，必须用 clientRects 而不是范围盒）。
   */
  const settle = useCallback((resolveLast: boolean) => {
    const clip = clipRef.current;
    const flow = flowRef.current;
    if (!clip || !flow) return;
    const width = clip.clientWidth;
    const height = clip.clientHeight;
    const origin = flow.getBoundingClientRect().left;
    let right = 0;
    flow.querySelectorAll<HTMLElement>("*").forEach((element) => {
      for (const rect of element.getClientRects()) {
        if (rect.right - origin > right) right = rect.right - origin;
      }
    });
    setPageWidth(width);
    setPageHeight(height);
    setContentWidth(right);
    // 1px 级的取整误差不应多出一张空白页
    const count =
      width > 0 && right > 0 ? Math.max(1, Math.ceil(right / width - 0.01)) : 1;
    if (resolveLast && pendingPage.current === "last") {
      pendingPage.current = 0;
      setPage(count - 1);
    }
    setPage((current) => (current > count - 1 ? count - 1 : current));
  }, []);

  // 内容框尺寸：窗口缩放、切 Tab、卡片高度变化都要重新分页（rAF 合并连续变化）
  useLayoutEffect(() => {
    settle(false);
    const clip = clipRef.current;
    if (typeof ResizeObserver === "undefined" || !clip) return;
    let frame = 0;
    const observer = new ResizeObserver(() => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        settle(false);
      });
    });
    observer.observe(clip);
    return () => {
      if (frame) cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [settle, chapter]);

  // 图片按包内路径换资源直链：只绑定一次，重新渲染不重复赋值
  useLayoutEffect(() => {
    const flow = flowRef.current;
    if (!flow) return;
    flow.querySelectorAll<HTMLImageElement>("img[data-epub-path]").forEach((img) => {
      const path = img.getAttribute("data-epub-path");
      if (!path || img.dataset.epubBound === "1") return;
      img.dataset.epubBound = "1";
      img.src = epubResourceURL(fileId, path);
    });
  }, [chapter, fileId]);

  // 等本章图片解码（或失败）与字体就绪后再标定：页数必须以最终排版为准
  useEffect(() => {
    const flow = flowRef.current;
    if (!flow) return;
    let cancelled = false;
    const images = Array.from(flow.querySelectorAll<HTMLImageElement>("img")).map(
      (img) =>
        img.complete
          ? Promise.resolve()
          : new Promise<void>((resolve) => {
              img.addEventListener("load", () => resolve(), { once: true });
              img.addEventListener("error", () => resolve(), { once: true });
            })
    );
    const fonts = document.fonts?.ready ?? Promise.resolve();
    void Promise.all([...images, fonts]).then(() => {
      if (!cancelled) settle(true);
    });
    return () => {
      cancelled = true;
    };
  }, [chapter, settle]);

  // 页数 = 正文实际占用的列数（每列即一页）
  const pageCount =
    pageWidth > 0 && contentWidth > 0
      ? Math.max(1, Math.ceil(contentWidth / pageWidth - 0.01))
      : 1;

  const canPrev = !loading && (page > 0 || chapterIndex > 0);
  const canNext =
    !loading &&
    (page + 1 < pageCount || (totalChapters > 0 && chapterIndex + 1 < totalChapters));

  const goNext = useCallback(() => {
    if (loading) return;
    if (page + 1 < pageCount) setPage(page + 1);
    else if (chapterIndex + 1 < totalChapters) void loadChapter(chapterIndex + 1, 0);
  }, [loading, page, pageCount, chapterIndex, totalChapters, loadChapter]);

  const goPrev = useCallback(() => {
    if (loading) return;
    if (page > 0) setPage(page - 1);
    else if (chapterIndex > 0) void loadChapter(chapterIndex - 1, "last");
  }, [loading, page, chapterIndex, loadChapter]);

  const goFirst = useCallback(() => {
    if (loading) return;
    if (chapterIndex === 0) setPage(0);
    else void loadChapter(0, 0);
  }, [loading, chapterIndex, loadChapter]);

  const goLast = useCallback(() => {
    if (loading || totalChapters <= 0) return;
    if (chapterIndex === totalChapters - 1) setPage(Math.max(0, pageCount - 1));
    else void loadChapter(totalChapters - 1, "last");
  }, [loading, chapterIndex, totalChapters, pageCount, loadChapter]);

  // 滚轮翻页：向下滚翻下一页，向上滚翻上一页（一次手势只翻一页）
  useWheelPaging(
    cardRef,
    { canPrev, canNext, onPrev: goPrev, onNext: goNext },
    chapter
  );

  const chapterTitle =
    chapter?.title || outline?.chapters[chapterIndex]?.title || "";
  const hint = loading ? "加载中..." : chapter?.note || outline?.note || "";
  // 内容为空（解析/解压失败、章节缺失）时给可读提示，整页不报错
  const emptyMessage = error
    ? error
    : loading
      ? "正在加载章节..."
      : chapter && !chapter.html
        ? chapter.note || "该章节没有可显示的内容"
        : "";

  // 整章只排一次多列布局：宽度取足够多的列位，浏览器只创建正文用到的列
  const flowWidth = pageWidth > 0 ? Math.min(pageWidth * 2048, 20_000_000) : 1;
  const markup = chapter?.html
    ? `<div class="epub-page-content">${chapter.html}</div>`
    : "";

  return (
    <div
      ref={cardRef}
      className="flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-panel"
    >
      <div className="relative min-h-0 flex-1 overflow-hidden px-4">
        {emptyMessage && (
          <div
            className={`absolute inset-0 flex items-center justify-center p-6 text-center text-sm ${
              error ? "text-destructive" : "text-muted-foreground"
            }`}
          >
            {emptyMessage}
          </div>
        )}
        {/* 内容框：裁切溢出，一页一屏、不出现内部滚动条 */}
        <div
          ref={clipRef}
          className="relative h-full overflow-hidden"
          style={{ ["--epub-page-height" as string]: `${pageHeight}px` }}
        >
          {/* 多列排版容器：列宽即页宽、容器高度即页高，按不可分割单元断列 */}
          <div
            ref={flowRef}
            aria-hidden={Boolean(emptyMessage)}
            className={`epub-flow epub-paged text-sm leading-relaxed ${
              emptyMessage ? "invisible" : ""
            }`}
            style={{
              width: `${flowWidth}px`,
              height: `${Math.max(pageHeight, 1)}px`,
              columnWidth: `${Math.max(pageWidth, 1)}px`,
              transform: `translateX(${-page * pageWidth}px)`,
            }}
            dangerouslySetInnerHTML={{ __html: markup }}
          />
        </div>
      </div>
      <div className="shrink-0 flex items-center gap-2 px-2 py-0.5 text-xs border-t border-border">
        <div className="flex gap-1">
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canPrev}
            onClick={goFirst}
            title="首页"
          >
            <ChevronsLeft className="size-4" />
          </Button>
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canPrev}
            onClick={goPrev}
            title="上一页"
          >
            <ChevronLeft className="size-4" />
          </Button>
        </div>
        <span
          className="min-w-0 flex-1 truncate text-center text-muted-foreground"
          title={[chapterTitle, hint].filter(Boolean).join(" · ")}
        >
          第 {page + 1} / {pageCount} 页 · 第 {chapterIndex + 1} /{" "}
          {Math.max(totalChapters, 1)} 章
          {chapterTitle ? `　${chapterTitle}` : ""}
          {hint ? `　${hint}` : ""}
        </span>
        <div className="flex gap-1">
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canNext}
            onClick={goNext}
            title="下一页"
          >
            <ChevronRight className="size-4" />
          </Button>
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canNext}
            onClick={goLast}
            title="末页"
          >
            <ChevronsRight className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
