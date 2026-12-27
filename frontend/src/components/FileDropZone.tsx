import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  type DragEvent,
  type ReactNode,
} from "react";
import { Button } from "@/components/ui/button";
import { MAX_UPLOAD_BYTES, uploadFile } from "@/services/api";
import type { FileUploadResponse } from "@/types";
import { useLocale } from "@/i18n";

interface FileDropZoneProps {
  onFileLoaded?: (response: FileUploadResponse) => void;
  /** 右侧属性区：有内容时左侧拖拽区收窄到 1/3 */
  details?: ReactNode;
}

export function FileDropZone({ onFileLoaded, details }: FileDropZoneProps) {
  const { t } = useLocale();
  const [isDragging, setIsDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 空白态高度作为下限：有属性内容时框高随内容收缩，但不会比没上传文件时更矮
  const boxRef = useRef<HTMLDivElement>(null);
  const [emptyHeight, setEmptyHeight] = useState<number | null>(null);

  useLayoutEffect(() => {
    if (details) return;
    const measure = () => {
      const el = boxRef.current;
      if (el) setEmptyHeight(Math.ceil(el.getBoundingClientRect().height));
    };
    measure();
    // 字体加载完成后空白态高度可能变化，需要重新标定
    void document.fonts?.ready.then(measure);
  }, [details]);

  const handleFile = useCallback(
    async (file: File) => {
      if (file.size > MAX_UPLOAD_BYTES) {
        setError(t("upload.tooLarge", MAX_UPLOAD_BYTES / (1024 * 1024)));
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const response = await uploadFile(file);
        onFileLoaded?.(response);
      } catch (e) {
        setError(e instanceof Error ? e.message : t("upload.failed"));
      } finally {
        setLoading(false);
      }
    },
    [onFileLoaded, t]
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
        {isDragging ? t("upload.release") : t("upload.drag")}
      </p>
      <input
        type="file"
        id="file-upload"
        className="hidden"
        onChange={handleFileChange}
        disabled={loading}
      />
      {loading ? (
        <Button disabled>{t("upload.processing")}</Button>
      ) : (
        <Button
          render={
            <label htmlFor="file-upload" className="cursor-pointer">
              {t("upload.choose")}
            </label>
          }
        />
      )}
    </>
  );

  return (
    <div className="space-y-4">
      <div
        ref={boxRef}
        style={emptyHeight === null ? undefined : { minHeight: emptyHeight }}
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
          <div className="flex items-stretch">
            <div className="flex w-1/4 shrink-0 flex-col items-center justify-center gap-3 border-r border-dashed border-border px-3 py-4 text-center">
              {uploadPrompt}
            </div>
            <div className="w-3/4 min-w-0 max-h-[45vh] overflow-y-auto px-4 py-3">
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
