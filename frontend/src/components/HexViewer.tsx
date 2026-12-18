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
  const rows: (number | null)[][] = [];
  for (let i = 0; i < PAGE_SIZE; i += BYTES_PER_ROW) {
    const row: (number | null)[] = hexData
      ? hexData.bytes.slice(i, i + BYTES_PER_ROW)
      : [];
    while (row.length < BYTES_PER_ROW) row.push(null);
    rows.push(row);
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
      {/* Hex 表格 */}
      <div className="flex-1 min-h-0 overflow-auto font-mono text-sm">
        <table className="w-full border-collapse">
          <tbody>
            {rows.map((row, rowIdx) => (
              <tr key={rowIdx} className="hover:bg-muted/30">
                <td className="text-faint select-none pl-1.5 pr-4 py-0.5 border-r whitespace-nowrap bg-muted/40 text-right">
                  {hexData
                    ? (offset + rowIdx * BYTES_PER_ROW)
                        .toString(16)
                        .padStart(8, "0")
                    : "\u00A0"}
                </td>
                <td className="pl-4 pr-1.5 py-0.5 whitespace-nowrap">
                  {row.map((b, j) => (
                    <span key={j}>
                      {j > 0 && j % 8 === 0 ? " - " : " "}
                      <span
                        className={
                          b === null
                            ? "text-muted-foreground/30"
                            : "text-foreground"
                        }
                      >
                        {/* 占位行用不换行空格撑出行高，保证加载态与数据态卡片等高 */}
                        {b === null ? "\u00A0\u00A0" : b.toString(16).padStart(2, "0")}
                      </span>
                    </span>
                  ))}
                </td>
                <td className="pl-1.5 pr-1.5 py-0.5 border-l text-muted-foreground">
                  {row.map((b) =>
                    b === null
                      ? "\u00A0"
                      : b >= 32 && b <= 126
                        ? String.fromCharCode(b)
                        : "."
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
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
