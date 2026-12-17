import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { getFileHex } from "@/services/api";
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import type { HexData } from "@/types";

interface HexViewerProps {
  fileId: string;
  fileSize: number;
}

const BYTES_PER_ROW = 16;
const ROWS_PER_PAGE = 16;
const PAGE_SIZE = BYTES_PER_ROW * ROWS_PER_PAGE; // 256

export function HexViewer({ fileId, fileSize }: HexViewerProps) {
  const [offset, setOffset] = useState(0);
  const [hexData, setHexData] = useState<HexData | null>(null);
  const [loading, setLoading] = useState(false);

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

  if (!hexData) {
    return (
      <div className="border border-border rounded-2xl bg-card shadow-panel">
        <div className="text-sm text-muted-foreground text-center p-8">
          加载中...
        </div>
      </div>
    );
  }

  // 始终渲染满一页的行数：末页不足时用空行补齐，避免翻页时面板高度变化带动下方内容反复重排
  const rows: (number | null)[][] = [];
  for (let i = 0; i < PAGE_SIZE; i += BYTES_PER_ROW) {
    const row: (number | null)[] = hexData.bytes.slice(i, i + BYTES_PER_ROW);
    while (row.length < BYTES_PER_ROW) row.push(null);
    rows.push(row);
  }

  const canPrev = offset > 0;
  const canNext = offset + PAGE_SIZE < fileSize;

  return (
    <div className="border border-border rounded-2xl bg-card shadow-panel overflow-hidden">
      {/* Hex 表格 */}
      <div className="overflow-auto font-mono text-sm">
        <table className="w-full border-collapse">
          <tbody>
            {rows.map((row, rowIdx) => (
              <tr key={rowIdx} className="hover:bg-muted/30">
                <td className="text-faint select-none px-2 py-0.5 border-r whitespace-nowrap bg-muted/40 text-right">
                  {(offset + rowIdx * BYTES_PER_ROW)
                    .toString(16)
                    .padStart(8, "0")}
                </td>
                <td className="px-2 py-0.5 whitespace-nowrap">
                  {row.map((b, j) => (
                    <span key={j}>
                      {j > 0 && j % 8 === 0 ? "  " : " "}
                      <span
                        className={
                          b === null
                            ? "text-muted-foreground/30"
                            : "text-foreground"
                        }
                      >
                        {b === null ? "  " : b.toString(16).padStart(2, "0")}
                      </span>
                    </span>
                  ))}
                </td>
                <td className="px-2 py-0.5 border-l text-muted-foreground">
                  {row.map((b) =>
                    b === null
                      ? ""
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
      <div className="flex items-center gap-2 px-2 py-0.5 text-xs border-t border-border">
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
