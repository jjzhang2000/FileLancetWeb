import { useCallback, useState, type DragEvent, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { MAX_UPLOAD_BYTES, uploadFile } from "@/services/api";
import type { FileUploadResponse } from "@/types";

interface FileDropZoneProps {
  onFileLoaded?: (response: FileUploadResponse) => void;
  /** 右侧属性区：有内容时左侧拖拽区收窄到 1/3 */
  details?: ReactNode;
}

export function FileDropZone({ onFileLoaded, details }: FileDropZoneProps) {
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

  // 拖拽提示 + 选择文件按钮，两种布局共用
  const uploadPrompt = (
    <>
      <p className="text-muted-foreground text-sm">
        {isDragging ? "释放以导入文件" : "拖拽文件到此处"}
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
        <Button
          render={
            <label htmlFor="file-upload" className="cursor-pointer">
              选择文件
            </label>
          }
        />
      )}
    </>
  );

  return (
    <div className="space-y-4">
      <div
        className={`border-2 border-dashed rounded-2xl transition-colors ${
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
        {details ? (
          // 已上传：左侧 1/3 拖拽区，右侧 2/3 基础属性
          <div className="flex min-h-[200px] items-stretch">
            <div className="flex w-1/3 shrink-0 flex-col items-center justify-center gap-3 border-r border-dashed border-border px-3 py-4 text-center">
              {uploadPrompt}
            </div>
            <div className="w-2/3 min-w-0 max-h-[45vh] overflow-y-auto px-4 py-3">
              {details}
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 p-6 text-center">
            {uploadPrompt}
          </div>
        )}
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
