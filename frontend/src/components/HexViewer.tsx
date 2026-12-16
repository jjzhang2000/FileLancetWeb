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
      <div className="text-sm text-muted-foreground text-center p-8">
        加载中...
      </div>
    );
  }

  const rows: number[][] = [];
  for (let i = 0; i < hexData.bytes.length; i += BYTES_PER_ROW) {
    rows.push(hexData.bytes.slice(i, i + BYTES_PER_ROW));
  }

  const canPrev = offset > 0;
  const canNext = offset + PAGE_SIZE < fileSize;

  return (
    <div className="flex flex-col min-h-0 space-y-2">
      {/* 分页控制 */}
      <div className="flex items-center text-sm">
        <div className="flex gap-1">
          <Button
            size="icon"
            variant="ghost"
            disabled={!canPrev || loading}
            onClick={() => loadPage(0)}
          >
            <ChevronsLeft className="size-4" />
          </Button>
          <Button
            size="icon"
            variant="ghost"
            disabled={!canPrev || loading}
            onClick={() => loadPage(Math.max(0, offset - PAGE_SIZE))}
          >
            <ChevronLeft className="size-4" />
          </Button>
        </div>
        <span className="text-muted-foreground flex-1 text-center">
          地址: 0x{offset.toString(16).padStart(8, "0")} — 0x
          {Math.min(offset + PAGE_SIZE, fileSize)
            .toString(16)
            .padStart(8, "0")}{" "}
          / 0x{fileSize.toString(16).padStart(8, "0")}
        </span>
        <div className="flex gap-1">
          <Button
            size="icon"
            variant="ghost"
            disabled={!canNext || loading}
            onClick={() => loadPage(offset + PAGE_SIZE)}
          >
            <ChevronRight className="size-4" />
          </Button>
          <Button
            size="icon"
            variant="ghost"
            disabled={!canNext || loading}
            onClick={() => loadPage(Math.max(0, Math.floor((fileSize - 1) / PAGE_SIZE) * PAGE_SIZE))}
          >
            <ChevronsRight className="size-4" />
          </Button>
        </div>
      </div>

      {/* Hex 表格 */}
      <div className="border border-border rounded-2xl bg-card shadow-panel overflow-auto font-mono text-sm">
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
                      <span className="text-foreground">
                        {b.toString(16).padStart(2, "0")}
                      </span>
                    </span>
                  ))}
                  {row.length < BYTES_PER_ROW &&
                    Array.from({ length: BYTES_PER_ROW - row.length }).map(
                      (_, j) => (
                        <span key={`pad-${j}`}>
                          {(row.length + j) % 8 === 0 ? "   " : " "}
                          <span className="text-muted-foreground/30">  </span>
                        </span>
                      )
                    )}
                </td>
                <td className="px-2 py-0.5 border-l text-muted-foreground">
                  {row.map((b) =>
                    b >= 32 && b <= 126 ? String.fromCharCode(b) : "."
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {loading && (
        <p className="text-xs text-muted-foreground text-center">加载中...</p>
      )}
    </div>
  );
}
