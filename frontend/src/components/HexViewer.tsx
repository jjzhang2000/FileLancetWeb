import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { getFileHex } from "@/services/api";
import { useWheelPaging } from "@/lib/wheel-paging";
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import type { HexData } from "@/types";

interface HexViewerProps {
  fileId: string;
  fileSize: number;
}

const BYTES_PER_ROW = 16;
/** 单页字节行数，同时决定预览框内容区高度（见 MainPage 的行高标尺） */
export const HEX_ROWS_PER_PAGE = 16;
const PAGE_SIZE = BYTES_PER_ROW * HEX_ROWS_PER_PAGE; // 256

export function HexViewer({ fileId, fileSize }: HexViewerProps) {
  const [offset, setOffset] = useState(0);
  const [hexData, setHexData] = useState<HexData | null>(null);
  // 首次渲染即为加载态：卡片从第一帧起就是满页高度，避免首屏先画矮占位再撑高
  const [loading, setLoading] = useState(true);

  const loadPage = useCallback(
    async (newOffset: number) => {
      setLoading(true);
      try {
        const data = await getFileHex(fileId, newOffset, PAGE_SIZE);
        setHexData(data);
        setOffset(newOffset);
      } catch {
        // ignore
      } finally {
        setLoading(false);
      }
    },
    [fileId]
  );

  useEffect(() => {
    loadPage(0);
  }, [loadPage]);

  // 始终渲染满一页的行数：末页不足或数据未就绪时用空行补齐。
  // 加载态与翻页态行数一致，卡片高度不随数据到达/翻页变化，
  // 否则同排的拖拽框会因页面高度短暂变矮（滚动条出现/消失）而横向抖动。
  // 行文本由后端 bytes_view.format_hexdump 统一格式化（与结构树字节节点预览同一实现）。
  const lines = hexData ? hexData.dump.split("\n") : [];
  const rows: (string | null)[] = [];
  for (let i = 0; i < HEX_ROWS_PER_PAGE; i += 1) {
    rows.push(lines[i] ?? null);
  }

  const canPrev = hexData !== null && offset > 0;
  const canNext = hexData !== null && offset + PAGE_SIZE < fileSize;

  const cardRef = useRef<HTMLDivElement>(null);
  // 滚轮翻页：向下滚翻下一页，向上滚翻上一页（一次手势只翻一页）
  useWheelPaging(cardRef, {
    canPrev: canPrev && !loading,
    canNext: canNext && !loading,
    onPrev: () => loadPage(Math.max(0, offset - PAGE_SIZE)),
    onNext: () => loadPage(offset + PAGE_SIZE),
  });

  return (
    <div ref={cardRef} className="flex h-full flex-col border border-border rounded-2xl bg-card shadow-panel overflow-hidden">
      {/* Hex 表格：整行文本由后端统一格式化，列宽与结构树字节节点预览一致 */}
      <div className="flex-1 min-h-0 overflow-auto font-mono text-sm">
        {rows.map((line, rowIdx) => (
          <div
            key={rowIdx}
            className="whitespace-pre py-0.5 pl-1.5 pr-4 hover:bg-muted/30"
          >
            {/* 占位行用不换行空格撑出行高，保证加载态与数据态卡片等高 */}
            {line ?? "\u00A0"}
          </div>
        ))}
      </div>

      {/* 地址与分页控制（固定在 Hex 框底部） */}
      <div className="shrink-0 flex items-center gap-2 px-2 py-0.5 text-xs border-t border-border">
        <div className="flex gap-1">
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canPrev || loading}
            onClick={() => loadPage(0)}
            title="首页"
          >
            <ChevronsLeft className="size-4" />
          </Button>
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canPrev || loading}
            onClick={() => loadPage(Math.max(0, offset - PAGE_SIZE))}
            title="上一页"
          >
            <ChevronLeft className="size-4" />
          </Button>
        </div>
        <span className="flex-1 text-center text-muted-foreground">
          地址: 0x{offset.toString(16).padStart(8, "0")} — 0x
          {Math.min(offset + PAGE_SIZE, fileSize)
            .toString(16)
            .padStart(8, "0")}{" "}
          / 0x{fileSize.toString(16).padStart(8, "0")}
          {loading && "（加载中...）"}
        </span>
        <div className="flex gap-1">
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canNext || loading}
            onClick={() => loadPage(offset + PAGE_SIZE)}
            title="下一页"
          >
            <ChevronRight className="size-4" />
          </Button>
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canNext || loading}
            onClick={() =>
              loadPage(Math.max(0, Math.floor((fileSize - 1) / PAGE_SIZE) * PAGE_SIZE))
            }
            title="末页"
          >
            <ChevronsRight className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
