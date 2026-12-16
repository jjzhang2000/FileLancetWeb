import { useCallback, useEffect, useState } from "react";
import { FileDropZone } from "@/components/FileDropZone";
import { FileMetaInfo } from "@/components/FileMetaInfo";
import { EncodingSelector } from "@/components/EncodingSelector";
import { TextPreview } from "@/components/TextPreview";
import { HexViewer } from "@/components/HexViewer";
import { MarkdownPreview } from "@/components/MarkdownPreview";
import { ImageViewer } from "@/components/ImageViewer";
import { SiteIntro } from "@/components/SiteIntro";
import { SearchBar } from "@/components/SearchBar";
import {
  FILE_ANALYZED_EVENT,
  getFileMeta,
  getFileText,
  getFileStats,
  getFileExif,
  detectEncoding,
  searchFile,
} from "@/services/api";
import type {
  ExifEntry,
  FileInfo,
  FileUploadResponse,
  FileViewMode,
  SearchMatch,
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
  const [txtLines, setTxtLines] = useState(0);
  const [txtChars, setTxtChars] = useState(0);
  const [previewTab, setPreviewTab] = useState<"source" | "preview">("source");

  // 搜索状态
  const [searchMatches, setSearchMatches] = useState<SearchMatch[]>([]);
  const [activeMatch, setActiveMatch] = useState(0);
  const [searchMessage, setSearchMessage] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);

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
      setPreviewTab("source");
      // 切换文件或编码后旧的搜索结果已失效
      setSearchMatches([]);
      setActiveMatch(0);
      setSearchMessage(null);
    },
    []
  );

  const handleFileLoaded = useCallback(
    async (response: FileUploadResponse) => {
      // 后端已完成分析计数，通知累计计数器刷新
      window.dispatchEvent(new Event(FILE_ANALYZED_EVENT));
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

  const handleSearch = useCallback(
    async (query: string, regex: boolean) => {
      if (!fileInfo) return;
      setSearching(true);
      setSearchMessage(null);
      try {
        const result = await searchFile(
          fileInfo.id,
          { query, regex },
          currentEncoding
        );
        setSearchMatches(result.matches);
        setActiveMatch(0);
        if (result.matches.length === 0) {
          setSearchMessage("未找到匹配项");
        }
      } catch (e) {
        setSearchMatches([]);
        setSearchMessage(e instanceof Error ? e.message : "搜索失败");
      } finally {
        setSearching(false);
      }
    },
    [fileInfo, currentEncoding]
  );

  const handleSearchNavigate = useCallback(
    (direction: "prev" | "next") => {
      if (searchMatches.length === 0) return;
      setActiveMatch((prev) =>
        direction === "next"
          ? (prev + 1) % searchMatches.length
          : (prev - 1 + searchMatches.length) % searchMatches.length
      );
    },
    [searchMatches.length]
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
        <div className="border border-border rounded-2xl bg-card shadow-panel flex-1" />
      ) : (
        <>
          {viewMode === "txt" && (
            <>
              <div className="flex items-center justify-between border-b">
                <div className="flex">
                  <button
                    className={`px-3 py-1 text-sm font-medium border-b-2 -mb-[1px] ${
                      previewTab === "source"
                        ? "border-primary"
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
                          ? "border-primary"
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
              {previewTab === "source" && (
                <div className="px-1">
                  <SearchBar
                    onSearch={handleSearch}
                    onNavigate={handleSearchNavigate}
                    matchCount={searchMatches.length}
                    message={searchMessage}
                    loading={searching}
                  />
                </div>
              )}
              {previewTab === "source" || !isMdFile(fileInfo.filename) ? (
                <TextPreview
                  content={textContent}
                  highlights={searchMatches}
                  activeIndex={activeMatch}
                />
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
    <div className="min-h-dvh flex flex-col text-foreground">
      <header className="flex-shrink-0 border-b border-border bg-background/60 backdrop-blur-xl">
        <div className={`px-6 py-2 text-center ${isLandscape ? "max-w-[1372px] mx-auto w-full" : ""}`}>
          <div className="inline-flex items-center gap-3 text-left">
            <span
              className="material-symbols-outlined shrink-0 text-primary"
              style={{ fontSize: 48, lineHeight: 1 }}
              aria-hidden="true"
            >
              quick_reference
            </span>
            <div>
              <h1 className="text-lg font-semibold tracking-tight leading-7">
                File Lancet - 文件分析与预览
              </h1>
              <p className="text-xs text-muted-foreground leading-5">v0.1.0</p>
            </div>
          </div>
        </div>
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
      <footer className="mt-auto px-6 py-4 flex flex-wrap items-center justify-center gap-x-4 gap-y-2 text-xs text-faint border-t border-border bg-background/60 backdrop-blur-xl">
        <a
          href="https://beian.miit.gov.cn/"
          target="_blank"
          rel="noopener noreferrer"
          className="hover:text-foreground transition-colors"
        >
          沪ICP备2026063802号-1
        </a>
        <a
          href="https://beian.mps.gov.cn/#/query/webSearch?code=31010702011005"
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 hover:text-foreground transition-colors"
        >
          <img
            src="/assets/police-badge.png"
            alt="公安备案"
            className="h-4 w-auto"
          />
          沪公网安备31010702011005号
        </a>
      </footer>
    </div>
  );
}
