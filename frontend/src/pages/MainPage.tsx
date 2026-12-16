import { useCallback, useEffect, useMemo, useState } from "react";
import { FileDropZone } from "@/components/FileDropZone";
import { FileMetaInfo } from "@/components/FileMetaInfo";
import { EncodingSelector } from "@/components/EncodingSelector";
import { TextPreview } from "@/components/TextPreview";
import { HexViewer } from "@/components/HexViewer";
import { MarkdownPreview } from "@/components/MarkdownPreview";
import { ImageViewer } from "@/components/ImageViewer";
import { StructureView } from "@/components/StructureView";
import { SiteIntro } from "@/components/SiteIntro";
import { SearchBar } from "@/components/SearchBar";
import {
  FILE_ANALYZED_EVENT,
  getFileAnalysis,
  getFileText,
  getFileStats,
  getFileMeta,
  getFileExif,
  searchFile,
} from "@/services/api";
import type {
  ExifEntry,
  FileAnalysis,
  FileInfo,
  FileUploadResponse,
  SearchMatch,
} from "@/types";

/** 预览区标签页，由后端分析结果（结构种类 + 能力）推导 */
type TabKey = "source" | "markdown" | "image" | "structure" | "bytes";

const TAB_LABELS: Record<TabKey, string> = {
  source: "源文",
  markdown: "预览",
  image: "预览",
  structure: "结构",
  bytes: "字节",
};

/** 分析接口不可用时的兜底：按字节序列处理 */
const FALLBACK_ANALYSIS: FileAnalysis = {
  structure_kind: "bytes",
  format: "binary",
  format_label: "二进制文件",
  preview: null,
  encoding: null,
  structure_available: false,
};

function buildTabs(analysis: FileAnalysis): TabKey[] {
  const tabs: TabKey[] = [];
  if (analysis.structure_kind === "list") tabs.push("source");
  if (analysis.preview === "markdown") tabs.push("markdown");
  if (analysis.preview === "image") tabs.push("image");
  if (analysis.structure_available) tabs.push("structure");
  if (analysis.structure_kind === "bytes") tabs.push("bytes");
  return tabs;
}

export function MainPage() {
  const [fileInfo, setFileInfo] = useState<FileInfo | null>(null);
  const [analysis, setAnalysis] = useState<FileAnalysis | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey | null>(null);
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

  // 文本（列表结构）状态
  const [textContent, setTextContent] = useState("");
  const [currentEncoding, setCurrentEncoding] = useState("utf-8");
  const [txtLines, setTxtLines] = useState(0);
  const [txtChars, setTxtChars] = useState(0);

  // 搜索状态
  const [searchMatches, setSearchMatches] = useState<SearchMatch[]>([]);
  const [activeMatch, setActiveMatch] = useState(0);
  const [searchMessage, setSearchMessage] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);

  // 图片属性状态
  const [exifEntries, setExifEntries] = useState<ExifEntry[]>([]);

  const tabs = useMemo(
    () => (analysis ? buildTabs(analysis) : []),
    [analysis]
  );

  const loadTxtContent = useCallback(
    async (fileId: string, encoding: string) => {
      const [textData, statsData] = await Promise.all([
        getFileText(fileId, encoding),
        getFileStats(fileId, encoding),
      ]);
      setTextContent(textData.content);
      setCurrentEncoding(textData.encoding.toLowerCase());
      setTxtLines(statsData.lines);
      setTxtChars(statsData.chars);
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
        const [meta, result] = await Promise.all([
          getFileMeta(response.id),
          getFileAnalysis(response.id),
        ]);
        setFileInfo(meta);
        setAnalysis(result);
        setActiveTab(buildTabs(result)[0] ?? null);

        if (result.structure_kind === "list") {
          await loadTxtContent(response.id, result.encoding ?? "utf-8");
        }

        if (result.preview === "image") {
          try {
            const exifData = await getFileExif(response.id);
            setExifEntries(exifData.entries);
          } catch {
            setExifEntries([]);
          }
        } else {
          setExifEntries([]);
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
        setAnalysis(FALLBACK_ANALYSIS);
        setActiveTab("bytes");
        setExifEntries([]);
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
          lines={analysis?.structure_kind === "list" ? txtLines : undefined}
          chars={analysis?.structure_kind === "list" ? txtChars : undefined}
          exifEntries={analysis?.preview === "image" ? exifEntries : undefined}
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
        analysis && (
          <>
            {(tabs.length > 1 || analysis.structure_kind === "list") && (
              <div className="flex items-center justify-between border-b">
                <div className="flex">
                  {tabs.map((key) => (
                    <button
                      key={key}
                      className={`px-3 py-1 text-sm font-medium border-b-2 -mb-[1px] ${
                        activeTab === key
                          ? "border-primary"
                          : "border-transparent text-muted-foreground"
                      }`}
                      onClick={() => setActiveTab(key)}
                    >
                      {TAB_LABELS[key]}
                    </button>
                  ))}
                </div>
                {analysis.structure_kind === "list" && (
                  <EncodingSelector
                    detectedEncoding={analysis.encoding ?? ""}
                    currentEncoding={currentEncoding}
                    onEncodingChange={handleEncodingChange}
                  />
                )}
              </div>
            )}

            {activeTab === "source" && (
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

            {activeTab === "source" && (
              <TextPreview
                content={textContent}
                highlights={searchMatches}
                activeIndex={activeMatch}
              />
            )}

            {activeTab === "markdown" && (
              <MarkdownPreview content={textContent} />
            )}

            {activeTab === "image" && <ImageViewer fileId={fileInfo.id} />}

            {activeTab === "structure" && (
              <StructureView fileId={fileInfo.id} />
            )}

            {activeTab === "bytes" && (
              <HexViewer fileId={fileInfo.id} fileSize={fileInfo.size} />
            )}
          </>
        )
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
