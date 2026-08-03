import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { getFileBase64 } from "@/services/api";
import { Copy, Check } from "lucide-react";

interface Base64ViewerProps {
  fileId: string;
  fileSize: number;
}

const PAGE_SIZE = 4096;

export function Base64Viewer({ fileId, fileSize }: Base64ViewerProps) {
  const [offset, setOffset] = useState(0);
  const [content, setContent] = useState("");
  const [totalSize, setTotalSize] = useState(0);
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  const loadPage = useCallback(
    async (newOffset: number) => {
      setLoading(true);
      try {
        const data = await getFileBase64(fileId, newOffset, PAGE_SIZE);
        setContent(data.content);
        setTotalSize(data.total_size);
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

  const handleCopy = async () => {
    await navigator.clipboard.writeText(content);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const canPrev = offset > 0;
  const canNext = offset + PAGE_SIZE < totalSize;

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-sm">
        <span className="text-muted-foreground">
          字节范围: {offset} — {Math.min(offset + PAGE_SIZE, totalSize)} /{" "}
          {totalSize}
        </span>
        <div className="flex gap-2">
          <Button
            size="sm"
            variant="outline"
            disabled={!canPrev || loading}
            onClick={() => loadPage(Math.max(0, offset - PAGE_SIZE))}
          >
            上一页
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={!canNext || loading}
            onClick={() => loadPage(offset + PAGE_SIZE)}
          >
            下一页
          </Button>
          <Button size="sm" variant="outline" onClick={handleCopy}>
            {copied ? (
              <>
                <Check className="size-3 mr-1" /> 已复制
              </>
            ) : (
              <>
                <Copy className="size-3 mr-1" /> 复制
              </>
            )}
          </Button>
        </div>
      </div>

      <div className="border rounded-lg p-4 bg-muted/20 overflow-auto max-h-[60vh]">
        <pre className="text-xs font-mono whitespace-pre-wrap break-all text-muted-foreground">
          {content || "加载中..."}
        </pre>
      </div>

      {loading && (
        <p className="text-xs text-muted-foreground text-center">加载中...</p>
      )}
    </div>
  );
}
