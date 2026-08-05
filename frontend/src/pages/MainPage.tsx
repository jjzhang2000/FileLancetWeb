import { useCallback, useEffect, useState } from "react";
import { FileDropZone } from "@/components/FileDropZone";
import { FileMetaInfo } from "@/components/FileMetaInfo";
import { EncodingSelector } from "@/components/EncodingSelector";
import { TextPreview } from "@/components/TextPreview";
import { TextStatistics } from "@/components/TextStatistics";
import { SearchBar } from "@/components/SearchBar";
import { HexViewer } from "@/components/HexViewer";
import {
  getFileMeta,
  getFileText,
  getFileStats,
  detectEncoding,
  searchFile,
} from "@/services/api";
import type {
  FileInfo,
  FileUploadResponse,
  FileViewMode,
  SearchMatch,
} from "@/types";

function getViewMode(filename: string): FileViewMode {
  const ext = filename.split(".").pop()?.toLowerCase();
  return ext === "txt" ? "txt" : "binary";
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
  const [stats, setStats] = useState({ lines: 0, chars: 0, words: 0 });
  const [matches, setMatches] = useState<SearchMatch[]>([]);
  const [activeMatchIndex, setActiveMatchIndex] = useState(-1);

  const loadTxtContent = useCallback(
    async (fileId: string, encoding: string) => {
      const [textData, statsData, encData] = await Promise.all([
        getFileText(fileId, encoding),
        getFileStats(fileId, encoding),
        detectEncoding(fileId),
      ]);
      setTextContent(textData.content);
      setCurrentEncoding(textData.encoding);
      setStats(statsData);
      setDetectedEnc(encData.encoding);
      setConfidence(encData.confidence);
      setMatches([]);
      setActiveMatchIndex(-1);
    },
    []
  );

  const handleFileLoaded = useCallback(
    async (response: FileUploadResponse) => {
      setLoading(true);
      try {
        const meta = await getFileMeta(response.id);
        setFileInfo(meta);
        const mode = getViewMode(response.filename);
        setViewMode(mode);

        if (mode === "txt") {
          try {
            await loadTxtContent(response.id, "utf-8");
          } catch {
            await loadTxtContent(response.id, "gbk");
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
      try {
        const result = await searchFile(fileInfo.id, { query, regex });
        setMatches(result.matches);
        setActiveMatchIndex(result.matches.length > 0 ? 0 : -1);
      } catch {
        // ignore
      }
    },
    [fileInfo]
  );

  const handleNavigate = useCallback(
    (direction: "prev" | "next") => {
      if (matches.length === 0) return;
      setActiveMatchIndex((prev) => {
        if (direction === "next") return (prev + 1) % matches.length;
        return prev <= 0 ? matches.length - 1 : prev - 1;
      });
    },
    [matches.length]
  );

  // 左侧/顶部面板
  const sidePanel = (
    <div
      className={`space-y-3 overflow-auto p-4 ${
        isLandscape
          ? "w-[700px] flex-shrink-0"
          : "flex-shrink-0 pb-4"
      }`}
    >
      <FileDropZone onFileLoaded={handleFileLoaded} />
      {loading && (
        <p className="text-sm text-muted-foreground text-center">正在加载...</p>
      )}
      {fileInfo && <FileMetaInfo info={fileInfo} />}
    </div>
  );

  // 预览面板
  const previewPanel = !fileInfo ? null : (
    <div className={`overflow-hidden p-4 space-y-3 ${isLandscape ? "w-[700px]" : ""}`}>
      {viewMode === "txt" && (
        <>
          <div className="flex items-center justify-between flex-wrap gap-2">
            <EncodingSelector
              detectedEncoding={detectedEnc}
              confidence={confidence}
              currentEncoding={currentEncoding}
              onEncodingChange={handleEncodingChange}
            />
            <TextStatistics stats={stats} />
          </div>
          <SearchBar
            onSearch={handleSearch}
            onNavigate={handleNavigate}
            matchCount={matches.length}
          />
          <TextPreview
            content={textContent}
            highlights={matches}
            activeIndex={activeMatchIndex >= 0 ? activeMatchIndex : undefined}
          />
        </>
      )}

      {viewMode === "binary" && (
        <HexViewer fileId={fileInfo.id} fileSize={fileInfo.size} />
      )}
    </div>
  );

  return (
    <div className="h-dvh flex flex-col bg-background text-foreground">
      <header className="flex-shrink-0 px-6 py-2 text-center">
        <h1 className="text-lg font-semibold tracking-tight">
          File Lancet - 文件分析与预览
        </h1>
      </header>
      <main
        className={`flex-1 flex ${
          isLandscape ? "flex-row justify-center" : "flex-col"
        } overflow-hidden`}>
        {sidePanel}
        {previewPanel}
      </main>
    </div>
  );
}
