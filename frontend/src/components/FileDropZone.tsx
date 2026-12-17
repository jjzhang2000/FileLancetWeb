import { useCallback, useState, type DragEvent } from "react";
import { Button } from "@/components/ui/button";
import { MAX_UPLOAD_BYTES, uploadFile } from "@/services/api";
import type { FileUploadResponse } from "@/types";

interface FileDropZoneProps {
  onFileLoaded?: (response: FileUploadResponse) => void;
}

export function FileDropZone({ onFileLoaded }: FileDropZoneProps) {
  const [isDragging, setIsDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFile = useCallback(
    async (file: File) => {
      if (file.size > MAX_UPLOAD_BYTES) {
        setError(
          `文件大小超过上限（最大 ${MAX_UPLOAD_BYTES / (1024 * 1024)}MB）`
        );
        return;
      }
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
      // 清空 value，保证重复选择同一个文件仍能触发 change
      e.target.value = "";
    },
    [handleFile]
  );

  return (
    <div className="space-y-4">
      {/* 拖拽上传区域 */}
      <div
        className={`border-2 border-dashed rounded-2xl p-6 text-center transition-colors ${
          isDragging
            ? "border-primary bg-accent"
            : "border-border bg-card hover:border-muted-foreground/40"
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
          disabled={loading}
        />
        {loading ? (
          <Button disabled>正在处理...</Button>
        ) : (
          <Button render={<label htmlFor="file-upload" className="cursor-pointer">选择文件</label>} />
        )}
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
