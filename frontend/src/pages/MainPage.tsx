import { useCallback, useEffect, useState } from "react";
import { FileDropZone } from "@/components/FileDropZone";
import { FileMetaInfo } from "@/components/FileMetaInfo";
import { EncodingSelector } from "@/components/EncodingSelector";
import { TextPreview } from "@/components/TextPreview";
import { HexViewer } from "@/components/HexViewer";
import { MarkdownPreview } from "@/components/MarkdownPreview";
import { ImageViewer } from "@/components/ImageViewer";
import { SiteIntro } from "@/components/SiteIntro";
import {
  getFileMeta,
  getFileText,
  getFileStats,
  getFileExif,
  detectEncoding,
} from "@/services/api";
import type {
  ExifEntry,
  FileInfo,
  FileUploadResponse,
  FileViewMode,
} from "@/types";

function isTextMime(mime: string): boolean {
  if (mime.startsWith("text/")) return true;
  if (["application/json", "application/xml"].includes(mime)) return true;
  return false;
}

/** 支持 EXIF 的图片格式 */
const IMAGE_EXTS = new Set([
  "jpg", "jpeg", "tiff", "tif", "webp", "heic", "heif", "png",
  "cr2", "nef", "arw", "dng", "orf", "rw2", "raf", "pef",
]);

function getViewMode(filename: string): FileViewMode {
  const ext = filename.split(".").pop()?.toLowerCase();
  if (ext === "txt" || ext === "md") return "txt";
  if (ext && IMAGE_EXTS.has(ext)) return "image";
  return "binary";
}

function isMdFile(filename: string): boolean {
  return filename.split(".").pop()?.toLowerCase() === "md";
}

export function MainPage() {
  const [fileInfo, setFileInfo] = useState<FileInfo | null>(null);
  const [viewMode, setViewMode] = useState<FileViewMode>(null);
  const [loading, setLoading] = useState(false);
  const [isLandscape, setIsLandscape] = useState(
    () => window.innerWidth >= window.innerHeight
  );

  // 监听窗口尺寸变化，判断横竖屏
  useEffect(() => {
    const check = () => setIsLandscape(window.innerWidth >= window.innerHeight);
    window.addEventListener("resize", check);
    return () => window.removeEventListener("resize", check);
  }, []);

  // TXT 状态
  const [textContent, setTextContent] = useState("");
  const [currentEncoding, setCurrentEncoding] = useState("utf-8");
  const [detectedEnc, setDetectedEnc] = useState("");
  const [confidence, setConfidence] = useState(0);
  const [txtLines, setTxtLines] = useState(0);
  const [txtChars, setTxtChars] = useState(0);
  const [previewTab, setPreviewTab] = useState<"source" | "preview">("source");

  // Image 状态
  const [exifEntries, setExifEntries] = useState<ExifEntry[]>([]);

  const loadTxtContent = useCallback(
    async (fileId: string, encoding: string) => {
      const [textData, statsData, encData] = await Promise.all([
        getFileText(fileId, encoding),
        getFileStats(fileId, encoding),
        detectEncoding(fileId),
      ]);
      setTextContent(textData.content);
      setCurrentEncoding(textData.encoding);
      setTxtLines(statsData.lines);
      setTxtChars(statsData.chars);
      setDetectedEnc(encData.encoding);
      setConfidence(encData.confidence);
      setPreviewTab("source");
    },
    []
  );

  const handleFileLoaded = useCallback(
    async (response: FileUploadResponse) => {
      setLoading(true);
      try {
        const meta = await getFileMeta(response.id);
        setFileInfo(meta);
        let mode = getViewMode(response.filename);
        // 所有纯文本类型均按 TXT 处理
        if (mode !== "txt" && isTextMime(meta.mime_type)) {
          mode = "txt";
        }
        setViewMode(mode);

        if (mode === "txt") {
          try {
            await loadTxtContent(response.id, "utf-8");
          } catch {
            await loadTxtContent(response.id, "gbk");
          }
        }

        if (mode === "image") {
          try {
            const exifData = await getFileExif(response.id);
            setExifEntries(exifData.entries);
          } catch {
            setExifEntries([]);
          }
        }
      } catch {
        setFileInfo({
          id: response.id,
          filename: response.filename,
          size: response.size,
          mime_type: "",
          md5: "",
          sha256: "",
        });
        setViewMode(getViewMode(response.filename));
      } finally {
        setLoading(false);
      }
    },
    [loadTxtContent]
  );

  const handleEncodingChange = useCallback(
    async (encoding: string) => {
      if (!fileInfo) return;
      setLoading(true);
      try {
        await loadTxtContent(fileInfo.id, encoding);
      } catch {
        // ignore
      } finally {
        setLoading(false);
      }
    },
    [fileInfo, loadTxtContent]
  );

  // 左侧/顶部面板
  const filePanel = (
    <>
      <FileDropZone onFileLoaded={handleFileLoaded} />
      {loading && (
        <p className="text-sm text-muted-foreground text-center">正在加载...</p>
      )}
      {fileInfo && (
        <FileMetaInfo
          info={fileInfo}
          lines={viewMode === "txt" ? txtLines : undefined}
          chars={viewMode === "txt" ? txtChars : undefined}
          exifEntries={viewMode === "image" ? exifEntries : undefined}
        />
      )}
    </>
  );

  // 预览面板
  const previewPanel = !fileInfo && !isLandscape ? null : (
    <div
      className={`flex flex-col gap-3 ${
        isLandscape ? "w-[640px]" : ""
      }`}
    >
      {!fileInfo ? (
        <div className="border rounded-lg bg-muted/20 flex-1" />
      ) : (
        <>
          {viewMode === "txt" && (
            <>
              <div className="flex items-center justify-between border-b">
                <div className="flex">
                  <button
                    className={`px-3 py-1 text-sm font-medium border-b-2 -mb-[1px] ${
                      previewTab === "source"
                        ? "border-foreground"
                        : "border-transparent text-muted-foreground"
                    }`}
                    onClick={() => setPreviewTab("source")}
                  >
                    源文
                  </button>
                  {fileInfo && isMdFile(fileInfo.filename) && (
                    <button
                      className={`px-3 py-1 text-sm font-medium border-b-2 -mb-[1px] ${
                        previewTab === "preview"
                          ? "border-foreground"
                          : "border-transparent text-muted-foreground"
                      }`}
                      onClick={() => setPreviewTab("preview")}
                    >
                      预览
                    </button>
                  )}
                </div>
                <EncodingSelector
                  detectedEncoding={detectedEnc}
                  currentEncoding={currentEncoding}
                  onEncodingChange={handleEncodingChange}
                />
              </div>
              {previewTab === "source" || !isMdFile(fileInfo.filename) ? (
                <TextPreview content={textContent} />
              ) : (
                <MarkdownPreview content={textContent} />
              )}
            </>
          )}

          {viewMode === "binary" && (
            <HexViewer fileId={fileInfo.id} fileSize={fileInfo.size} />
          )}

          {viewMode === "image" && (
            <ImageViewer fileId={fileInfo.id} />
          )}
        </>
      )}
    </div>
  );

  return (
    <div className="min-h-dvh flex flex-col bg-background text-foreground">
      <header className={`flex-shrink-0 px-6 py-2 text-center ${isLandscape ? "max-w-[1372px] mx-auto w-full" : ""}`}>
        <h1 className="text-lg font-semibold tracking-tight">
          File Lancet - 文件分析与预览
        </h1>
      </header>
      <div className={`flex flex-col p-4 gap-3 ${isLandscape ? "max-w-[1372px] mx-auto w-full" : ""}`}>
        <div
          className={`flex gap-3 ${
            isLandscape ? "flex-row" : "flex-col"
          }`}
        >
          {/* 拖拽框 + 属性框 */}
          <div
            className={`flex flex-col gap-3 ${
              isLandscape ? "w-[640px] flex-shrink-0" : ""
            }`}
          >
            {filePanel}
          </div>
          {/* 预览框 */}
          {previewPanel}
        </div>
        {/* about 框 */}
        <div className={isLandscape ? "w-[1280px]" : ""}>
          <SiteIntro />
        </div>
      </div>
    </div>
  );
}
