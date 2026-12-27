import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useWheelPaging } from "@/lib/wheel-paging";
import type { TextPage } from "@/types";
import { useLocale } from "@/i18n";

interface TextPreviewProps {
  /** 当前页文本（只包含一页，避免整篇渲染卡死主线程） */
  page: TextPage | null;
  loading?: boolean;
  /** 全文行数（统计结果，后台异步返回） */
  totalLines?: number;
  onPrev: () => void;
  /** 下一页的起始行号（按实际渲染高度算出的下一行） */
  onNext: (nextStartLine: number) => void;
  /** 当前页实际可见的行范围（受软换行影响，行数不固定） */
  onVisibleRangeChange?: (startLine: number, endLine: number) => void;
  /** start：从数据块首行开始展示；end：从数据块末行向前凑满一页 */
  align?: "start" | "end";
  highlights?: {
    line: number;
    col: number;
    text: string;
  }[];
  activeIndex?: number;
}

export function TextPreview({
  page,
  loading,
  totalLines,
  onPrev,
  onNext,
  onVisibleRangeChange,
  align = "start",
  highlights,
  activeIndex,
}: TextPreviewProps) {
  const bodyRef = useRef<HTMLDivElement>(null);
  const { t, formatNumber } = useLocale();
  // 按实际渲染高度（含软换行占用的视觉行）计算出的可见区间
  const [layout, setLayout] = useState({
    fromIndex: 0,
    offsetTop: 0,
    count: 0,
  });
  const [measureTick, setMeasureTick] = useState(0);

  // 窗口尺寸变化会改变折行高度，需要重新测量
  useEffect(() => {
    const onResize = () => setMeasureTick((tick) => tick + 1);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // 内容框高度由 Hex 行高推导，可能在字体加载后才稳定，需要跟着重新测量可见行数
  useEffect(() => {
    const el = bodyRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() =>
      setMeasureTick((tick) => tick + 1)
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [page]);

  // 逐行累加实际高度，凑满可视区域约 16 个视觉行；
  // align=end 时从数据块末行向前凑，用于「上一页」精确停在当前页前一行
  useLayoutEffect(() => {
    const el = bodyRef.current;
    if (!el) return;
    const available = el.clientHeight;
    const rows = el.querySelectorAll<HTMLElement>("tbody > tr");
    if (rows.length === 0) return;
    const heights = Array.from(rows, (row) =>
      row.getBoundingClientRect().height
    );

    if (align === "end") {
      let used = 0;
      let fromIndex = rows.length;
      for (let i = rows.length - 1; i >= 0; i -= 1) {
        if (used > 0 && used + heights[i] > available) break;
        used += heights[i];
        fromIndex = i;
      }
      let offsetTop = 0;
      for (let i = 0; i < fromIndex; i += 1) offsetTop += heights[i];
      setLayout({ fromIndex, offsetTop, count: rows.length - fromIndex });
      return;
    }

    let used = 0;
    let count = 0;
    for (let i = 0; i < heights.length; i += 1) {
      if (count > 0 && used + heights[i] > available) break;
      used += heights[i];
      count += 1;
    }
    setLayout({ fromIndex: 0, offsetTop: 0, count });
  }, [page, align, measureTick]);

  const pageStart = page && page.lines.length > 0 ? page.start_line : 0;
  const pageLineCount = page ? page.lines.length : 0;
  const fromIndex = align === "end" ? layout.fromIndex : 0;
  const shownCount =
    pageLineCount > 0
      ? Math.min(layout.count || pageLineCount, pageLineCount - fromIndex)
      : 0;
  const visibleStart = pageStart + fromIndex;
  const visibleEnd = visibleStart + shownCount - 1;

  const cardRef = useRef<HTMLDivElement>(null);
  const canPrev = visibleStart > 1 && !loading;
  const canNext =
    (fromIndex + shownCount < pageLineCount || Boolean(page?.has_more)) &&
    !loading;

  // 滚轮翻页：向下滚翻下一页，向上滚翻上一页（一次手势只翻一页）
  useWheelPaging(
    cardRef,
    { canPrev, canNext, onPrev, onNext: () => onNext(visibleEnd + 1) },
    page
  );

  // 把可见范围回报给父组件，供搜索定位与翻页使用
  useEffect(() => {
    if (!page || page.lines.length === 0) return;
    onVisibleRangeChange?.(visibleStart, visibleEnd);
  }, [page, visibleStart, visibleEnd, onVisibleRangeChange]);

  if (!page) {
    return (
      <div ref={cardRef} className="flex h-full flex-col border border-border rounded-2xl bg-card shadow-panel">
        <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground p-8">
          {loading ? t("text.loading") : t("text.empty")}
        </div>
      </div>
    );
  }

  if (page.lines.length === 0) {
    return (
      <div ref={cardRef} className="flex h-full flex-col border border-border rounded-2xl bg-card shadow-panel">
        <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground p-8">
          {t("text.empty")}
        </div>
      </div>
    );
  }

  // 构建高亮行索引: { [lineNumber]: [{ col, text }] }
  const highlightMap: Record<
    number,
    { col: number; text: string; idx: number }[]
  > = {};
  highlights?.forEach((h, idx) => {
    if (!highlightMap[h.line]) highlightMap[h.line] = [];
    highlightMap[h.line].push({ col: h.col, text: h.text, idx });
  });

  return (
    <div ref={cardRef} className="flex h-full flex-col border border-border rounded-2xl bg-card shadow-panel overflow-hidden">
      <div
        ref={bodyRef}
        className="font-mono text-sm overflow-hidden flex-1 min-h-0"
      >
        <table
          className="w-full border-collapse"
          style={{ marginTop: -layout.offsetTop }}
        >
          <tbody>
            {page.lines.map((item) => {
              const lineNo = item.line;
              const lineHighlights = highlightMap[lineNo] || [];
              return (
                <tr key={lineNo} className="hover:bg-muted/30">
                  <td className="text-right text-faint select-none px-2 py-0.5 border-r align-top w-12 whitespace-nowrap bg-muted/40">
                    {lineNo}
                  </td>
                  <td className="px-3 py-0.5 whitespace-pre-wrap break-all align-top">
                    {renderLineWithHighlights(
                      item.text,
                      lineHighlights,
                      activeIndex
                    )}
                    {item.truncated && (
                      <span className="text-amber-300/80 select-none">
                        {t("text.truncatedLine")}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {page.truncated_lines > 0 && (
        <div className="shrink-0 px-3 py-1 text-xs text-amber-300/80 border-t border-border">
          {t("text.truncatedLines", formatNumber(page.truncated_lines))}
        </div>
      )}

      {/* 分页控制（固定在源文框底部） */}
      <div className="shrink-0 flex items-center gap-2 px-2 py-0.5 text-xs border-t border-border">
        <Button
          size="icon-xs"
          variant="ghost"
          disabled={!canPrev}
          onClick={onPrev}
          title={t("text.prev")}
        >
          <ChevronLeft className="size-4" />
        </Button>
        <span className="flex-1 text-center text-muted-foreground">
          {t("text.range", formatNumber(visibleStart), formatNumber(visibleEnd))}
          {totalLines !== undefined &&
            t("text.total", formatNumber(totalLines))}
          {loading && t("text.loadingSuffix")}
        </span>
        <Button
          size="icon-xs"
          variant="ghost"
          disabled={!canNext}
          onClick={() => onNext(visibleEnd + 1)}
          title={t("text.next")}
        >
          <ChevronRight className="size-4" />
        </Button>
      </div>
    </div>
  );
}

function renderLineWithHighlights(
  line: string,
  highlights: { col: number; text: string; idx: number }[],
  activeIndex?: number
) {
  if (highlights.length === 0) return line;

  // 按 col 排序
  const sorted = [...highlights].sort((a, b) => a.col - b.col);

  const elements: React.ReactNode[] = [];
  let lastIndex = 0;

  sorted.forEach((h) => {
    const start = h.col - 1; // col 从 1 开始
    if (start > lastIndex) {
      elements.push(line.slice(lastIndex, start));
    }
    const isActive = activeIndex !== undefined && h.idx === activeIndex;
    elements.push(
      <mark
        key={h.idx}
        data-active={isActive ? "true" : undefined}
        className={`rounded-sm ${
          isActive
            ? "bg-primary text-primary-foreground"
            : "bg-accent text-accent-foreground"
        }`}
      >
        {line.slice(start, start + h.text.length)}
      </mark>
    );
    lastIndex = start + h.text.length;
  });

  if (lastIndex < line.length) {
    elements.push(line.slice(lastIndex));
  }

  return elements.length > 0 ? elements : line;
}
