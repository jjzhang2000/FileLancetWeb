import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useWheelPaging } from "@/lib/wheel-paging";
import { getPdfOutline, pdfPageURL } from "@/services/api";
import type { PdfOutline } from "@/types";

interface PdfPreviewProps {
  fileId: string;
}

/** 渲染宽度上限：与后端 pdf_book.MAX_PAGE_WIDTH 保持一致 */
const MAX_RENDER_WIDTH = 1600;
const MIN_RENDER_WIDTH = 320;

/**
 * PDF 书籍预览：按页渲染，页面铺在内容框内、翻页栏与 EPUB / Hex 同构。
 *
 * - 页宽页高都取内容框实测尺寸：渲染宽度按内容框宽度 × 设备像素比请求，
 *   图片用 contain 居中，绝不撑出内容框、也不产生内部滚动条或横向滚动；
 * - 翻页：滚轮沿用 `useWheelPaging`（一次手势只翻一页），四个按钮按
 *   首页 / 上一页 / 下一页 / 末页定位，末页与首页对应按钮自动禁用；
 * - 渲染由后端 pypdfium2 完成（`/file/{id}/pdf/page`），前端只负责按需取图，
 *   并预取相邻页，翻页时不会闪白；
 * - 加密、损坏、页码越界都显示后端给出的可读说明，整页不报错。
 */
export function PdfPreview({ fileId }: PdfPreviewProps) {
  const [outline, setOutline] = useState<PdfOutline | null>(null);
  const [page, setPage] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [imageLoading, setImageLoading] = useState(true);
  const [imageError, setImageError] = useState<string | null>(null);
  // 内容框实测尺寸：渲染宽度与页面展示都以它为准
  const [box, setBox] = useState({ width: 0, height: 0 });
  const cardRef = useRef<HTMLDivElement>(null);
  const clipRef = useRef<HTMLDivElement>(null);

  // 目录：换文件后重新取页数，失败给出可读原因
  useEffect(() => {
    let cancelled = false;
    setOutline(null);
    setPage(0);
    setError(null);
    setImageError(null);
    setLoading(true);
    getPdfOutline(fileId)
      .then((data) => {
        if (cancelled) return;
        setOutline(data);
        if (data.page_count <= 0) {
          setError(data.note || "该 PDF 没有可显示的页面");
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "页信息加载失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [fileId]);

  // 内容框尺寸：窗口缩放、切 Tab、字体变化都重新标定（rAF 合并连续变化）
  useEffect(() => {
    const clip = clipRef.current;
    if (!clip) return;
    const update = () =>
      setBox({ width: clip.clientWidth, height: clip.clientHeight });
    update();
    if (typeof ResizeObserver === "undefined") return;
    let frame = 0;
    const observer = new ResizeObserver(() => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        update();
      });
    });
    observer.observe(clip);
    return () => {
      if (frame) cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, []);

  const pageCount = Math.max(outline?.page_count ?? 0, 0);
  const ratio =
    typeof window === "undefined" ? 1 : Math.min(window.devicePixelRatio || 1, 2);
  const renderWidth = Math.min(
    Math.max(Math.round((box.width || 0) * ratio), MIN_RENDER_WIDTH),
    MAX_RENDER_WIDTH
  );
  const src =
    pageCount > 0 && box.width > 0
      ? pdfPageURL(fileId, page, renderWidth)
      : "";

  // 换页（或换渲染宽度）时重置图片状态；相邻页预取，翻页时直接命中缓存
  useEffect(() => {
    if (!src) return;
    setImageLoading(true);
    setImageError(null);
    const preloads: HTMLImageElement[] = [];
    for (const index of [page - 1, page + 1]) {
      if (index < 0 || index >= pageCount) continue;
      const image = new Image();
      image.src = pdfPageURL(fileId, index, renderWidth);
      preloads.push(image);
    }
    return () => {
      preloads.length = 0;
    };
  }, [src, page, pageCount, fileId, renderWidth]);

  const canPrev = !loading && page > 0;
  const canNext = !loading && page + 1 < pageCount;

  const goNext = useCallback(() => {
    if (!loading) setPage((current) => (current + 1 < pageCount ? current + 1 : current));
  }, [loading, pageCount]);

  const goPrev = useCallback(() => {
    if (!loading) setPage((current) => (current > 0 ? current - 1 : 0));
  }, [loading]);

  const goFirst = useCallback(() => {
    if (!loading) setPage(0);
  }, [loading]);

  const goLast = useCallback(() => {
    if (!loading) setPage(Math.max(0, pageCount - 1));
  }, [loading, pageCount]);

  // 滚轮翻页：向下滚翻下一页，向上滚翻上一页（一次手势只翻一页）
  useWheelPaging(
    cardRef,
    { canPrev, canNext, onPrev: goPrev, onNext: goNext },
    outline
  );

  const hint = loading
    ? "读取页信息..."
    : imageError || outline?.note || error || "";
  const emptyMessage = error
    ? error
    : loading
      ? "正在读取 PDF 页信息..."
      : !src
        ? "正在测量内容框..."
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
        {/* 内容框：一页一屏、裁切溢出，不出现内部滚动条 */}
        <div ref={clipRef} className="relative h-full overflow-hidden">
          {src && !error && (
            <div className="absolute inset-0 flex items-center justify-center">
              <img
                key={src}
                src={src}
                alt={`第 ${page + 1} 页`}
                className="max-h-full max-w-full object-contain"
                onLoad={() => {
                  setImageLoading(false);
                  setImageError(null);
                }}
                onError={() => {
                  setImageLoading(false);
                  setImageError(`第 ${page + 1} 页渲染失败`);
                }}
              />
            </div>
          )}
          {src && !error && imageLoading && (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">
              正在渲染第 {page + 1} 页...
            </div>
          )}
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
          title={[outline?.title, hint].filter(Boolean).join(" · ")}
        >
          第 {pageCount > 0 ? page + 1 : 0} / {pageCount} 页
          {outline?.title ? `　${outline.title}` : ""}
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
