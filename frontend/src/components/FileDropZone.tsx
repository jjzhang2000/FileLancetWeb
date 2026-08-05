import { useCallback, useState, type DragEvent } from "react";
import { Button } from "@/components/ui/button";
import { uploadFile, loadFromURL } from "@/services/api";
import type { FileUploadResponse } from "@/types";

interface FileDropZoneProps {
  onFileLoaded?: (response: FileUploadResponse) => void;
}

export function FileDropZone({ onFileLoaded }: FileDropZoneProps) {
  const [isDragging, setIsDragging] = useState(false);
  const [urlInput, setUrlInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFile = useCallback(
    async (file: File) => {
      setLoading(true);
      setError(null);
      try {
        const response = await uploadFile(file);
        onFileLoaded?.(response);
      } catch (e) {
        setError(e instanceof Error ? e.message : "上传失败");
      } finally {
        setLoading(false);
      }
    },
    [onFileLoaded]
  );

  const handleDrop = useCallback(
    (e: DragEvent) => {
      e.preventDefault();
      setIsDragging(false);
      const file = e.dataTransfer.files[0];
      if (file) handleFile(file);
    },
    [handleFile]
  );

  const handleFileChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (file) handleFile(file);
    },
    [handleFile]
  );

  const handleUrlLoad = useCallback(async () => {
    if (!urlInput.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const response = await loadFromURL({ url: urlInput.trim() });
      onFileLoaded?.(response);
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [urlInput, onFileLoaded]);

  return (
    <div className="space-y-4">
      {/* 拖拽上传区域 */}
      <div
        className={`border-2 border-dashed rounded-lg p-6 text-center transition-colors ${
          isDragging
            ? "border-primary bg-primary/5"
            : "border-muted-foreground/25 hover:border-muted-foreground/50"
        }`}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
      >
        <p className="text-muted-foreground mb-3 text-sm">
          {isDragging
            ? "释放以导入文件"
            : "拖拽文件到此处"}
        </p>
        <input
          type="file"
          id="file-upload"
          className="hidden"
          onChange={handleFileChange}
        />
        <Button asChild>
          <label htmlFor="file-upload" className="cursor-pointer">
            选择文件
          </label>
        </Button>

        {/* URL 输入 */}
        <div className="flex items-center gap-2 mt-3">
          <input
            type="text"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="https://..."
            className="flex-1 px-2 py-1 border rounded-md bg-background text-xs"
            onKeyDown={(e) => e.key === "Enter" && handleUrlLoad()}
            onClick={(e) => e.stopPropagation()}
          />
          <Button
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              handleUrlLoad();
            }}
            disabled={loading || !urlInput.trim()}
          >
            加载
          </Button>
        </div>
      </div>

      {loading && (
        <p className="text-sm text-muted-foreground">正在处理...</p>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
