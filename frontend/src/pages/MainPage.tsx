import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FileDropZone } from "@/components/FileDropZone";
import { FileBaseProps, FileExifProps } from "@/components/FileProperties";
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
  getFileTextPage,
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
  TextPage,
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

/** 单次请求的行数（与后端默认值保持一致）；实际展示行数按可视高度裁剪，支持软换行 */
const TEXT_FETCH_LINES = 200;

/** 超过该大小的文件不再做整篇 Markdown 渲染，避免一次性传输与渲染卡死 */
const MARKDOWN_FULL_MAX_BYTES = 2 * 1024 * 1024;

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

/** 双列布局（640+640）所需的最小可视宽度，窄于此宽度改为单列堆叠，避免横向溢出挤压 */
const MULTI_COLUMN_MIN_WIDTH = 1340;

export function MainPage() {
  const [fileInfo, setFileInfo] = useState<FileInfo | null>(null);
  const [analysis, setAnalysis] = useState<FileAnalysis | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey | null>(null);
  const [loading, setLoading] = useState(false);
  const [isWide, setIsWide] = useState(
    () => window.innerWidth >= MULTI_COLUMN_MIN_WIDTH
  );

  // 监听窗口尺寸变化，宽度足够时才启用双列布局
  useEffect(() => {
    const check = () => setIsWide(window.innerWidth >= MULTI_COLUMN_MIN_WIDTH);
    window.addEventListener("resize", check);
    return () => window.removeEventListener("resize", check);
  }, []);

  // 文本（列表结构）状态：只保存当前页，不把整篇文本放入内存/React 树
  const [textPage, setTextPage] = useState<TextPage | null>(null);
  const [textLoading, setTextLoading] = useState(false);
  const [textError, setTextError] = useState<string | null>(null);
  const [currentEncoding, setCurrentEncoding] = useState("utf-8");
  const [txtLines, setTxtLines] = useState<number | undefined>(undefined);
  const [txtChars, setTxtChars] = useState<number | undefined>(undefined);
  // 当前页实际可见的行范围（由 TextPreview 按渲染高度实测回报）
  const [visibleStartLine, setVisibleStartLine] = useState(1);
  const [visibleEndLine, setVisibleEndLine] = useState(0);
  // 数据块对齐方式：向后翻页从块首开始，向前翻页从块末向前回溯
  const [pageAlign, setPageAlign] = useState<"start" | "end">("start");

  // Markdown 整体渲染所需的全文（仅小文件、切到预览标签时懒加载）
  const [fullContent, setFullContent] = useState<string | null>(null);
  const [fullContentLoading, setFullContentLoading] = useState(false);
  const [fullContentError, setFullContentError] = useState<string | null>(null);

  // 请求令牌：新请求或切换文件后，旧响应直接丢弃
  const textRequestRef = useRef(0);
  const statsRequestRef = useRef(0);
  const searchRequestRef = useRef(0);

  // 搜索状态
  const [searchMatches, setSearchMatches] = useState<SearchMatch[]>([]);
  const [activeMatch, setActiveMatch] = useState(0);
  const [searchMessage, setSearchMessage] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  // 仅在「新搜索」或「上一处/下一处命中」时自动翻到命中页；
  // 手动翻页不置位，避免被搜索定位逻辑拉回命中页
  const pendingMatchJumpRef = useRef(false);

  // 图片属性状态
  const [exifEntries, setExifEntries] = useState<ExifEntry[]>([]);

  const tabs = useMemo(
    () => (analysis ? buildTabs(analysis) : []),
    [analysis]
  );

  /** 加载一个文本数据块；展示行数由 TextPreview 按可视高度裁剪 */
  const loadTextPage = useCallback(
    async (
      fileId: string,
      encoding: string,
      startLine: number,
      lineCount: number = TEXT_FETCH_LINES,
      align: "start" | "end" = "start"
    ) => {
      const token = ++textRequestRef.current;
      setTextLoading(true);
      try {
        const page = await getFileTextPage(
          fileId,
          encoding,
          startLine,
          lineCount
        );
        if (token !== textRequestRef.current) return;
        // 数据与对齐方式同批更新，避免加载期间旧数据被新对齐方式重排
        setPageAlign(align);
        setTextPage(page);
        setCurrentEncoding(page.encoding.toLowerCase());
        setTextError(null);
      } catch (e) {
        if (token !== textRequestRef.current) return;
        setTextError(e instanceof Error ? e.message : "文本加载失败");
      } finally {
        if (token === textRequestRef.current) setTextLoading(false);
      }
    },
    []
  );

  /** 行数/字符数需要全文扫描，放到首屏之后再算，不阻塞源文展示 */
  const loadStats = useCallback(async (fileId: string, encoding: string) => {
    const token = ++statsRequestRef.current;
    try {
      const stats = await getFileStats(fileId, encoding);
      if (token !== statsRequestRef.current) return;
      setTxtLines(stats.lines);
      setTxtChars(stats.chars);
    } catch {
      // 统计失败不影响源文分页展示
    }
  }, []);

  /** 清理上一份文件的文本相关状态，并让在途请求失效 */
  const resetTextState = useCallback(() => {
    textRequestRef.current += 1;
    statsRequestRef.current += 1;
    searchRequestRef.current += 1;
    pendingMatchJumpRef.current = false;
    setPageAlign("start");
    setVisibleStartLine(1);
    setVisibleEndLine(0);
    setTextPage(null);
    setTextLoading(false);
    setTextError(null);
    setTxtLines(undefined);
    setTxtChars(undefined);
    setFullContent(null);
    setFullContentLoading(false);
    setFullContentError(null);
    setSearchMatches([]);
    setActiveMatch(0);
    setSearchMessage(null);
    setSearching(false);
  }, []);

  const handleFileLoaded = useCallback(
    async (response: FileUploadResponse) => {
      // 后端已完成分析计数，通知累计计数器刷新
      window.dispatchEvent(new Event(FILE_ANALYZED_EVENT));
      resetTextState();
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
          const encoding = result.encoding ?? "utf-8";
          setCurrentEncoding(encoding.toLowerCase());
          // 首屏只等第一页，统计结果稍后异步补上
          await loadTextPage(response.id, encoding, 1);
          void loadStats(response.id, encoding);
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
    [loadTextPage, loadStats, resetTextState]
  );

  const handleEncodingChange = useCallback(
    async (encoding: string) => {
      if (!fileInfo) return;
      // 切换编码只重新取第一页 + 后台重算统计，不整篇解码/传输，也不触发整页 loading
      searchRequestRef.current += 1;
      pendingMatchJumpRef.current = false;
      setVisibleStartLine(1);
      setVisibleEndLine(0);
      setSearchMatches([]);
      setActiveMatch(0);
      setSearchMessage(null);
      setSearching(false);
      setFullContent(null);
      setFullContentError(null);
      await loadTextPage(fileInfo.id, encoding, 1);
      void loadStats(fileInfo.id, encoding);
    },
    [fileInfo, loadTextPage, loadStats]
  );

  const handlePrevPage = useCallback(() => {
    if (!fileInfo || visibleStartLine <= 1) return;
    // 取「当前页之前」的一段数据块，由 TextPreview 从块末向前凑满一页，
    // 这样无论当前页来自翻页还是搜索命中，上一页都是紧邻的前一页
    const start = Math.max(1, visibleStartLine - TEXT_FETCH_LINES);
    void loadTextPage(
      fileInfo.id,
      currentEncoding,
      start,
      visibleStartLine - start,
      "end"
    );
  }, [fileInfo, currentEncoding, visibleStartLine, loadTextPage]);

  const handleNextPage = useCallback(
    (nextStartLine: number) => {
      if (!fileInfo) return;
      void loadTextPage(fileInfo.id, currentEncoding, nextStartLine);
    },
    [fileInfo, currentEncoding, loadTextPage]
  );

  const handleVisibleRangeChange = useCallback(
    (startLine: number, endLine: number) => {
      setVisibleStartLine(startLine);
      setVisibleEndLine(endLine);
    },
    []
  );

  const handleSearch = useCallback(
    async (query: string, regex: boolean) => {
      if (!fileInfo) return;
      const token = ++searchRequestRef.current;
      setSearching(true);
      setSearchMessage(null);
      try {
        const result = await searchFile(
          fileInfo.id,
          { query, regex },
          currentEncoding
        );
        if (token !== searchRequestRef.current) return;
        setSearchMatches(result.matches);
        setActiveMatch(0);
        // 新搜索结果：允许自动定位到第一处命中
        pendingMatchJumpRef.current = result.matches.length > 0;
        if (result.matches.length === 0) {
          setSearchMessage("未找到匹配项");
        } else if (result.truncated) {
          setSearchMessage(
            `匹配项过多，仅显示前 ${result.matches.length} 条`
          );
        }
      } catch (e) {
        if (token !== searchRequestRef.current) return;
        setSearchMatches([]);
        setSearchMessage(e instanceof Error ? e.message : "搜索失败");
      } finally {
        if (token === searchRequestRef.current) setSearching(false);
      }
    },
    [fileInfo, currentEncoding]
  );

  /** 清空搜索：退出搜索态，保留当前页，翻页恢复普通行为 */
  const handleClearSearch = useCallback(() => {
    searchRequestRef.current += 1;
    pendingMatchJumpRef.current = false;
    setSearchMatches([]);
    setActiveMatch(0);
    setSearchMessage(null);
    setSearching(false);
  }, []);

  const handleSearchNavigate = useCallback(
    (direction: "prev" | "next") => {
      if (searchMatches.length === 0) return;
      pendingMatchJumpRef.current = true;
      setActiveMatch((prev) =>
        direction === "next"
          ? (prev + 1) % searchMatches.length
          : (prev - 1 + searchMatches.length) % searchMatches.length
      );
    },
    [searchMatches.length]
  );

  // 命中项被显式切换时（新搜索 / 上一处 / 下一处），若不在当前可视范围则把命中行作为新页起点加载。
  // 手动翻页不会置位 pendingMatchJumpRef，因此不会被拉回命中页。
  useEffect(() => {
    if (!pendingMatchJumpRef.current) return;
    if (!fileInfo || !textPage || searchMatches.length === 0) return;
    const match = searchMatches[activeMatch];
    if (!match) {
      pendingMatchJumpRef.current = false;
      return;
    }
    if (match.line >= visibleStartLine && match.line <= visibleEndLine) {
      pendingMatchJumpRef.current = false;
      return;
    }
    // 以命中行为页起点，保证命中一定落在首屏；已在起点则无需重复加载
    if (match.line === textPage.start_line && pageAlign === "start") {
      pendingMatchJumpRef.current = false;
      return;
    }
    void loadTextPage(fileInfo.id, currentEncoding, match.line);
  }, [
    activeMatch,
    searchMatches,
    textPage,
    visibleStartLine,
    visibleEndLine,
    pageAlign,
    fileInfo,
    currentEncoding,
    loadTextPage,
  ]);

  // Markdown 预览需要全文：仅在小文件且切到预览标签时懒加载
  useEffect(() => {
    if (activeTab !== "markdown" || !fileInfo) return;
    if (fileInfo.size > MARKDOWN_FULL_MAX_BYTES) return;
    if (fullContent !== null) return;

    let cancelled = false;
    setFullContentLoading(true);
    setFullContentError(null);
    getFileText(fileInfo.id, currentEncoding)
      .then((data) => {
        if (!cancelled) setFullContent(data.content);
      })
      .catch((e) => {
        if (!cancelled) {
          setFullContentError(
            e instanceof Error ? e.message : "Markdown 预览加载失败"
          );
        }
      })
      .finally(() => {
        if (!cancelled) setFullContentLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeTab, fileInfo, currentEncoding, fullContent]);

  // 左侧/顶部面板：基础属性并入拖拽框右侧，EXIF 分组仍在拖拽框下方
  const filePanel = (
    <>
      <FileDropZone
        onFileLoaded={handleFileLoaded}
        details={
          fileInfo ? (
            <FileBaseProps
              info={fileInfo}
              lines={analysis?.structure_kind === "list" ? txtLines : undefined}
              chars={analysis?.structure_kind === "list" ? txtChars : undefined}
            />
          ) : null
        }
      />
      {loading && (
        <p className="text-sm text-muted-foreground text-center">正在加载...</p>
      )}
      {analysis?.preview === "image" && exifEntries.length > 0 && (
        <FileExifProps exifEntries={exifEntries} />
      )}
    </>
  );

  // 预览面板
  const previewPanel = !fileInfo && !isWide ? null : (
    <div
      className={`flex flex-col gap-3 ${
        isWide ? "w-[640px]" : ""
      }`}
    >
      {!fileInfo ? (
        <div className="border border-border rounded-2xl bg-card shadow-panel flex-1" />
      ) : (
        analysis && (
          <>
            {(tabs.length > 1 || analysis.structure_kind === "list") && (
              <div className="flex items-center border-b">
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
              </div>
            )}

            {activeTab === "source" && (
              <div className="flex min-w-0 items-center gap-2 px-1">
                <SearchBar
                  onSearch={handleSearch}
                  onClear={handleClearSearch}
                  onNavigate={handleSearchNavigate}
                  matchCount={searchMatches.length}
                  message={searchMessage}
                  loading={searching}
                />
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
              <>
                {textError && (
                  <p className="text-xs text-destructive px-1">{textError}</p>
                )}
                <TextPreview
                  page={textPage}
                  loading={textLoading}
                  totalLines={txtLines}
                  align={pageAlign}
                  onPrev={handlePrevPage}
                  onNext={handleNextPage}
                  onVisibleRangeChange={handleVisibleRangeChange}
                  highlights={searchMatches}
                  activeIndex={activeMatch}
                />
              </>
            )}

            {activeTab === "markdown" && (
              <>
                {fileInfo.size > MARKDOWN_FULL_MAX_BYTES ? (
                  <div className="border border-border rounded-2xl bg-card shadow-panel text-sm text-muted-foreground text-center p-8">
                    文件较大，已关闭 Markdown 整体预览，请切换到「源文」分页查看。
                  </div>
                ) : fullContentError ? (
                  <div className="border border-border rounded-2xl bg-card shadow-panel text-sm text-destructive text-center p-8">
                    {fullContentError}
                  </div>
                ) : fullContentLoading || fullContent === null ? (
                  <div className="border border-border rounded-2xl bg-card shadow-panel text-sm text-muted-foreground text-center p-8">
                    正在加载...
                  </div>
                ) : (
                  <MarkdownPreview content={fullContent} />
                )}
              </>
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
        <div className={`px-6 py-2 text-center ${isWide ? "max-w-[1372px] mx-auto w-full" : ""}`}>
          <div className="inline-flex items-center gap-3 text-left">
            <span
              className="material-symbols-outlined shrink-0 text-primary"
              style={{ fontSize: 68, lineHeight: 1 }}
              aria-hidden="true"
            >
              quick_reference
            </span>
            <div>
              <h1 className="text-lg font-semibold tracking-tight leading-7">
                File Lancet
              </h1>
              <p className="text-xs text-muted-foreground leading-5">v0.1.0</p>
              <p className="text-xs text-muted-foreground leading-5">
                深入解析文件结构，查阅预览文件内容
              </p>
            </div>
          </div>
        </div>
      </header>
      <div className={`flex flex-col p-4 gap-3 ${isWide ? "max-w-[1372px] mx-auto w-full" : ""}`}>
        <div
          className={`grid gap-3 ${
            isWide ? "grid-cols-[640px_640px]" : "grid-cols-1"
          }`}
        >
          {/* 拖拽框 + 属性框 */}
          <div className="flex flex-col gap-3 min-w-0">
            {filePanel}
          </div>
          {/* 预览框 */}
          {previewPanel}
          {/* about 框：宽屏时跨两列，宽度等于两个框之和（含列间距） */}
          <div className={isWide ? "col-span-2" : ""}>
            <SiteIntro />
          </div>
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
