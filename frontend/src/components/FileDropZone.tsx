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
        className={`border-2 border-dashed rounded-lg p-12 text-center transition-colors ${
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
        <p className="text-muted-foreground mb-4">
          {isDragging ? "释放以导入文件" : "拖拽文件到此处，或点击下方按钮选择文件"}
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
      </div>

      {/* URL 输入 */}
      <div className="flex gap-2">
        <input
          type="text"
          value={urlInput}
          onChange={(e) => setUrlInput(e.target.value)}
          placeholder="或输入文件 URL..."
          className="flex-1 px-3 py-2 border rounded-md bg-background text-sm"
          onKeyDown={(e) => e.key === "Enter" && handleUrlLoad()}
        />
        <Button onClick={handleUrlLoad} disabled={loading || !urlInput.trim()}>
          加载
        </Button>
      </div>

      {loading && (
        <p className="text-sm text-muted-foreground">正在处理...</p>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
