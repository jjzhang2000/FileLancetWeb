import { useCallback, useEffect, useRef, useState } from "react";
import { useWheelPaging } from "@/lib/wheel-paging";
import { Pager } from "@/components/Pager";
import { PreviewState } from "@/components/PreviewState";
import { getPdfOutline, pdfPageURL } from "@/services/api";
import type { PdfOutline } from "@/types";
import { useLocale } from "@/i18n";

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
  const { t, pick } = useLocale();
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
          setError(pick(data.note, data.note_en) || t("pdf.noPages"));
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : t("pdf.outlineFailed"));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [fileId, t, pick]);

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
    ? t("pdf.readingOutline")
    : imageError || pick(outline?.note ?? "", outline?.note_en) || error || "";
  const emptyMessage = error
    ? error
    : loading
      ? t("pdf.readingPages")
      : !src
        ? t("pdf.measuring")
        : "";

  return (
    <div
      ref={cardRef}
      className="flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-panel"
    >
      <div className="relative min-h-0 flex-1 overflow-hidden px-4">
        {emptyMessage && (
          <PreviewState error={Boolean(error)}>{emptyMessage}</PreviewState>
        )}
        {/* 内容框：一页一屏、裁切溢出，不出现内部滚动条 */}
        <div ref={clipRef} className="relative h-full overflow-hidden">
          {src && !error && (
            <div className="absolute inset-0 flex items-center justify-center">
              <img
                key={src}
                src={src}
                alt={t("pdf.pageAlt", page + 1)}
                className="max-h-full max-w-full object-contain"
                onLoad={() => {
                  setImageLoading(false);
                  setImageError(null);
                }}
                onError={() => {
                  setImageLoading(false);
                  setImageError(t("pdf.pageFailed", page + 1));
                }}
              />
            </div>
          )}
          {src && !error && imageLoading && (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">
              {t("pdf.rendering", page + 1)}
            </div>
          )}
        </div>
      </div>
      <Pager
        canPrev={canPrev}
        canNext={canNext}
        onFirst={goFirst}
        onPrev={goPrev}
        onNext={goNext}
        onLast={goLast}
        title={[outline?.title, hint].filter(Boolean).join(" · ")}
      >
        {`${t("pdf.position", pageCount > 0 ? page + 1 : 0, pageCount)}${
          outline?.title ? `　${outline.title}` : ""
        }${hint ? `　${hint}` : ""}`}
      </Pager>
    </div>
  );
}
