import { useCallback, useState } from "react";
import { FileDropZone } from "@/components/FileDropZone";
import { FileMetaInfo } from "@/components/FileMetaInfo";
import { EncodingSelector } from "@/components/EncodingSelector";
import { TextPreview } from "@/components/TextPreview";
import { TextStatistics } from "@/components/TextStatistics";
import { SearchBar } from "@/components/SearchBar";
import { HexViewer } from "@/components/HexViewer";
import { Base64Viewer } from "@/components/Base64Viewer";
import { Button } from "@/components/ui/button";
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

  // TXT 状态
  const [textContent, setTextContent] = useState("");
  const [currentEncoding, setCurrentEncoding] = useState("utf-8");
  const [detectedEnc, setDetectedEnc] = useState("");
  const [confidence, setConfidence] = useState(0);
  const [stats, setStats] = useState({ lines: 0, chars: 0, words: 0 });
  const [matches, setMatches] = useState<SearchMatch[]>([]);
  const [activeMatchIndex, setActiveMatchIndex] = useState(-1);

  // 二进制模式 tab
  const [binaryTab, setBinaryTab] = useState<"hex" | "base64">("hex");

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
          // 先用默认编码快速加载，同时检测最佳编码
          try {
            await loadTxtContent(response.id, "utf-8");
          } catch {
            // 后退到 gbk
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
        const result = await searchFile(fileInfo.id, {
          query,
          regex,
        });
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
        if (direction === "next") {
          return (prev + 1) % matches.length;
        }
        return prev <= 0 ? matches.length - 1 : prev - 1;
      });
    },
    [matches.length]
  );

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b px-6 py-3">
        <h1 className="text-xl font-semibold tracking-tight">FileLancetWeb</h1>
        <p className="text-sm text-muted-foreground">文件预览与分析工具</p>
      </header>
      <main className="max-w-5xl mx-auto p-6 space-y-4">
        <FileDropZone onFileLoaded={handleFileLoaded} />

        {loading && (
          <p className="text-sm text-muted-foreground text-center">
            正在加载...
          </p>
        )}

        {fileInfo && viewMode === "txt" && (
          <>
            <FileMetaInfo info={fileInfo} />
            <div className="flex items-center justify-between">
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
              activeIndex={
                activeMatchIndex >= 0 ? activeMatchIndex : undefined
              }
            />
          </>
        )}

        {fileInfo && viewMode === "binary" && (
          <>
            <FileMetaInfo info={fileInfo} />
            <div className="flex gap-2 border-b">
              <Button
                variant={binaryTab === "hex" ? "default" : "ghost"}
                size="sm"
                onClick={() => setBinaryTab("hex")}
              >
                Hex 视图
              </Button>
              <Button
                variant={binaryTab === "base64" ? "default" : "ghost"}
                size="sm"
                onClick={() => setBinaryTab("base64")}
              >
                Base64
              </Button>
            </div>
            {binaryTab === "hex" && (
              <HexViewer fileId={fileInfo.id} fileSize={fileInfo.size} />
            )}
            {binaryTab === "base64" && (
              <Base64Viewer fileId={fileInfo.id} fileSize={fileInfo.size} />
            )}
          </>
        )}
      </main>
    </div>
  );
}
