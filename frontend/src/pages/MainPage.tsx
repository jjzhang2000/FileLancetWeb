import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { FileDropZone } from "@/components/FileDropZone";
import { FileProps } from "@/components/FileProperties";
import { EncodingSelector } from "@/components/EncodingSelector";
import { TextPreview } from "@/components/TextPreview";
import { HexViewer, HEX_ROWS_PER_PAGE } from "@/components/HexViewer";
import { MarkdownPreview } from "@/components/MarkdownPreview";
import { EpubPreview } from "@/components/EpubPreview";
import { PdfPreview } from "@/components/PdfPreview";
import { ImageViewer } from "@/components/ImageViewer";
import { StructureView } from "@/components/StructureView";
import { PanelNotice } from "@/components/PanelNotice";
import { NodeViewPanel } from "@/components/NodeViewPanel";
import { BugReport, Disclaimer, SupportFormats } from "@/components/SiteIntro";
import { SearchBar } from "@/components/SearchBar";
import { LocaleSwitcher } from "@/components/LocaleSwitcher";
import { Button } from "@/components/ui/button";
import { ChevronLeft } from "lucide-react";
import { useLocale } from "@/i18n";
import type { MessageKey } from "@/i18n/zh";
import {
  FILE_ANALYZED_EVENT,
  getFileAnalysis,
  getFileText,
  getFileTextPage,
  getFileStats,
  getFileMeta,
  getFileExif,
  getSiteStats,
  searchFile,
} from "@/services/api";
import type {
  DataNodeTarget,
  ExifEntry,
  FileAnalysis,
  FileInfo,
  FileUploadResponse,
  SearchMatch,
  TextPage,
} from "@/types";

/** 预览区标签页，由后端分析结果（结构种类 + 能力）推导 */
type TabKey = "source" | "markdown" | "epub" | "pdf" | "image" | "structure" | "bytes";

const TAB_LABEL_KEYS: Record<TabKey, MessageKey> = {
  source: "tab.source",
  markdown: "tab.markdown",
  epub: "tab.epub",
  pdf: "tab.pdf",
  image: "tab.image",
  structure: "tab.structure",
  bytes: "tab.bytes",
};

/** 单次请求的行数（与后端默认值保持一致）；实际展示行数按可视高度裁剪，支持软换行 */
const TEXT_FETCH_LINES = 200;

/** 超过该大小的文件不再做整篇 Markdown 渲染，避免一次性传输与渲染卡死 */
const MARKDOWN_FULL_MAX_BYTES = 2 * 1024 * 1024;

/** 分析接口不可用时的兜底：按字节序列处理 */
const FALLBACK_ANALYSIS: Omit<FileAnalysis, "format_label"> = {
  structure_kind: "bytes",
  format: "binary",
  preview: null,
  encoding: null,
  structure_available: false,
};

function buildTabs(analysis: FileAnalysis): TabKey[] {
  const tabs: TabKey[] = [];
  // 书籍预览（EPUB / PDF）与 Markdown 预览同为「预览」：置首并作为默认选中的标签页
  if (analysis.preview === "epub") tabs.push("epub");
  if (analysis.preview === "pdf") tabs.push("pdf");
  // 有结构解析能力时给出结构标签页（JSON、JPEG、EPUB 等），没有整体预览时默认停在结构
  if (analysis.structure_available) tabs.push("structure");
  // Markdown 文件的整体预览排在结构之后
  if (analysis.preview === "markdown") tabs.push("markdown");
  if (analysis.structure_kind === "list") tabs.push("source");
  if (analysis.preview === "image") tabs.push("image");
  // Hex 对所有文件常驻，且固定排在最后，作为类型识别失败时的兜底预览
  tabs.push("bytes");
  return tabs;
}

/** 单列布局的内容栏宽度：页首与所有框共用同一宽度 */
const CONTENT_MAX_WIDTH = "max-w-[800px]";

/** 页首右列 GitHub 入口：仓库地址本身不翻译，只有链接文案走字典 */
const GITHUB_REPO_URL = "https://github.com/jjzhang2000/FileLancetWeb";

export function MainPage() {
  const { t, formatNumber } = useLocale();
  const [fileInfo, setFileInfo] = useState<FileInfo | null>(null);
  const [analysis, setAnalysis] = useState<FileAnalysis | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey | null>(null);
  // 页首累计分析计数：新文件分析完成后由 FILE_ANALYZED_EVENT 触发刷新
  const [analyzedFiles, setAnalyzedFiles] = useState<number | null>(null);

  useEffect(() => {
    const loadSiteStats = () => {
      getSiteStats()
        .then((stats) => setAnalyzedFiles(stats.analyzed_files))
        .catch(() => {
          // 统计接口不可用时保持原值
        });
    };
    loadSiteStats();
    window.addEventListener(FILE_ANALYZED_EVENT, loadSiteStats);
    return () => window.removeEventListener(FILE_ANALYZED_EVENT, loadSiteStats);
  }, []);

  // 预览框内容区高度 = Hex 单页行数 × 实测行高 + 底部工具栏 + 卡片上下边框，
  // 让 Hex 恰好容纳 16 行（不多留白、不挤压），其他标签页沿用同一高度
  const rulerRef = useRef<HTMLDivElement>(null);
  const [contentHeight, setContentHeight] = useState<number | null>(null);
  // 结构树里点开的数据节点：节点框挂在结构框下方，高度与结构框一致
  const [openNode, setOpenNode] = useState<DataNodeTarget | null>(null);
  // 图片预览首次切到「预览」后保持挂载（只隐藏不卸载）：对象 URL 与已解码位图
  // 直接复用，来回切 Tab 不再重新请求 /image-preview。换文件时 id 变化自然卸载。
  const [imageMountedFor, setImageMountedFor] = useState<string | null>(null);

  useEffect(() => {
    if (activeTab === "image" && fileInfo) setImageMountedFor(fileInfo.id);
  }, [activeTab, fileInfo]);

  // 换文件时收起节点框，避免上一份文件的节点挂在新结构上
  useEffect(() => {
    setOpenNode(null);
  }, [fileInfo?.id]);

  useLayoutEffect(() => {
    const measure = () => {
      const root = rulerRef.current;
      if (!root) return;
      const rows = root.firstElementChild as HTMLElement | null;
      const toolbar = root.lastElementChild as HTMLElement | null;
      if (!rows || !toolbar) return;
      setContentHeight(
        Math.ceil(rows.getBoundingClientRect().height) +
          Math.ceil(toolbar.getBoundingClientRect().height) +
          2
      );
    };
    measure();
    window.addEventListener("resize", measure);
    // 字体加载完成后行高可能变化，需要重新标定
    void document.fonts?.ready.then(measure);
    return () => window.removeEventListener("resize", measure);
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
        setTextError(e instanceof Error ? e.message : t("main.textLoadFailed"));
      } finally {
        if (token === textRequestRef.current) setTextLoading(false);
      }
    },
    [t]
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
      try {
        const [meta, result] = await Promise.all([
          getFileMeta(response.id),
          getFileAnalysis(response.id),
        ]);
        // EXIF 与基础属性同批提交，属性区一次成型，避免拖拽框二次长高
        let exif: ExifEntry[] = [];
        if (result.preview === "image") {
          try {
            exif = (await getFileExif(response.id)).entries;
          } catch {
            exif = [];
          }
        }
        setFileInfo(meta);
        setAnalysis(result);
        setExifEntries(exif);
        setActiveTab(buildTabs(result)[0] ?? null);

        if (result.structure_kind === "list") {
          const encoding = result.encoding ?? "utf-8";
          setCurrentEncoding(encoding.toLowerCase());
          // 首屏只等第一页，统计结果稍后异步补上
          await loadTextPage(response.id, encoding, 1);
          void loadStats(response.id, encoding);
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
        setAnalysis({ ...FALLBACK_ANALYSIS, format_label: t("main.fallbackFormatLabel") });
        setActiveTab("bytes");
        setExifEntries([]);
      }
    },
    [loadTextPage, loadStats, resetTextState, t]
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
          setSearchMessage(t("main.searchNoMatch"));
        } else if (result.truncated) {
          setSearchMessage(
            t("main.searchTruncated", formatNumber(result.matches.length))
          );
        }
      } catch (e) {
        if (token !== searchRequestRef.current) return;
        setSearchMatches([]);
        setSearchMessage(e instanceof Error ? e.message : t("main.searchFailed"));
      } finally {
        if (token === searchRequestRef.current) setSearching(false);
      }
    },
    [fileInfo, currentEncoding, t, formatNumber]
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
            e instanceof Error ? e.message : t("main.markdownLoadFailed")
          );
        }
      })
      .finally(() => {
        if (!cancelled) setFullContentLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeTab, fileInfo, currentEncoding, fullContent, t]);

  // 拖拽框：右侧属性区按类别（基础 → 图片 → EXIF → 其他）单列展示
  const filePanel = (
    <FileDropZone
      onFileLoaded={handleFileLoaded}
      details={
        fileInfo ? (
          <FileProps
            key={fileInfo.id}
            info={fileInfo}
            lines={analysis?.structure_kind === "list" ? txtLines : undefined}
            chars={analysis?.structure_kind === "list" ? txtChars : undefined}
            exifEntries={exifEntries}
          />
        ) : null
      }
    />
  );

  // 预览框：仅在有文件且分析结果就绪后整块出现；内容区高度由 Hex 行高推导，
  // 切换标签 / 翻页都不改变下方区域高度
  const previewPanel =
    fileInfo && analysis && contentHeight !== null ? (
      <div className="flex flex-col gap-2">
        {tabs.length > 0 && (
          <div className="flex shrink-0 items-center border-b">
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
                  {t(TAB_LABEL_KEYS[key])}
                </button>
              ))}
            </div>
          </div>
        )}

        <div
          className="relative flex min-h-0 flex-col gap-2"
          style={{ height: contentHeight }}
        >
          {activeTab === "source" && (
            <div className="flex min-w-0 shrink-0 items-center gap-2 px-1">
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

          {activeTab === "source" && textError && (
            <p className="shrink-0 text-xs text-destructive px-1">{textError}</p>
          )}

          <div className="flex min-h-0 flex-1 flex-col">
            {activeTab === "source" && (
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
            )}

            {activeTab === "markdown" &&
              (fileInfo.size > MARKDOWN_FULL_MAX_BYTES ? (
                <PanelNotice>{t("main.markdownTooLarge")}</PanelNotice>
              ) : fullContentError ? (
                <PanelNotice error>{fullContentError}</PanelNotice>
              ) : fullContentLoading || fullContent === null ? (
                <PanelNotice>{t("main.loading")}</PanelNotice>
              ) : (
                <MarkdownPreview content={fullContent} />
              ))}

            {activeTab === "epub" && <EpubPreview fileId={fileInfo.id} />}

            {activeTab === "pdf" && <PdfPreview fileId={fileInfo.id} />}

            {analysis.preview === "image" &&
              (imageMountedFor === fileInfo.id || activeTab === "image") && (
              <div
                aria-hidden={activeTab !== "image"}
                className={
                  activeTab === "image"
                    ? "absolute inset-0 flex min-h-0 flex-col"
                    : "pointer-events-none invisible absolute inset-0 flex min-h-0 flex-col overflow-hidden"
                }
              >
                <ImageViewer fileId={fileInfo.id} />
              </div>
            )}

            {activeTab === "bytes" && (
              <HexViewer fileId={fileInfo.id} fileSize={fileInfo.size} />
            )}
          </div>

          {/* 结构视图保留挂载：切走时只隐藏、不卸载，展开层级/已加载分页/滚动位置都保留。
              始终绝对定位于内容区，避免切换标签时高度变化导致内部滚动位置被截断。 */}
          {analysis.structure_available && (
            <div
              aria-hidden={activeTab !== "structure"}
              className={
                activeTab === "structure"
                  ? "absolute inset-0 flex min-h-0 flex-col"
                  : "pointer-events-none invisible absolute inset-0 flex min-h-0 flex-col overflow-hidden"
              }
            >
              <StructureView
                key={fileInfo.id}
                fileId={fileInfo.id}
                openNode={openNode}
                onOpenNodeChange={setOpenNode}
              />
            </div>
          )}
        </div>

        {/* 节点框：挂在结构框下方、与结构框同高；结构框本身不缩小，页面按需向下生长。
            非结构标签下用 hidden 收起（不占位），切回结构标签时节点框状态仍在。 */}
        {analysis.structure_available && openNode && (
          <div
            className={activeTab === "structure" ? "min-w-0" : "hidden"}
            style={{ height: contentHeight }}
          >
            <NodeViewPanel
              key={`${fileInfo.id}:${openNode.path}`}
              fileId={fileInfo.id}
              node={openNode}
              onClose={() => setOpenNode(null)}
            />
          </div>
        )}
      </div>
    ) : null;

  return (
    <div className="min-h-dvh flex flex-col text-foreground">
      <header className="flex-shrink-0 border-b border-border bg-background/60 backdrop-blur-xl">
        {/* 三列：左 logo（定宽）/ 中三行标题左对齐 / 右三行（语言切换、GitHub、计数器）；
            左右两栏都是 80px 高，底对齐即逐行对齐 */}
        <div className={`mx-auto flex w-full ${CONTENT_MAX_WIDTH} items-end gap-3 px-4 py-2`}>
          <span
            className="material-symbols-outlined shrink-0 text-primary"
            style={{ fontSize: 80, lineHeight: 1 }}
            aria-hidden="true"
          >
            quick_reference
          </span>
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-semibold tracking-tight leading-8">
              File Lancet
            </h1>
            <p className="text-base text-muted-foreground leading-6">v0.1.0</p>
            <p className="truncate text-base text-muted-foreground leading-6">
              {t("app.subtitle")}
            </p>
          </div>
          {/* 右列三行：语言切换 / GitHub 源码入口 / 累计计数。
              行高固定为 32 + 24 + 24 = 80px，与左侧标题三行（leading-8 + 2×leading-6）逐行对齐；
              计数器未就绪时仍占位，避免加载完成后页首高度变化。 */}
          <div className="flex shrink-0 flex-col items-end whitespace-nowrap leading-6">
            <div className="flex h-8 items-center justify-end">
              <LocaleSwitcher />
            </div>
            <a
              href={GITHUB_REPO_URL}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={t("main.githubRepo")}
              title={GITHUB_REPO_URL}
              className="flex h-6 items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
            >
              {/* GitHub mark：品牌 logo 不在 Material Symbols 里，按官方 16×16 mark 内联 */}
              <svg
                viewBox="0 0 16 16"
                aria-hidden="true"
                focusable="false"
                className="size-4 shrink-0 fill-current"
              >
                <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
              </svg>
              {t("main.githubSource")}
            </a>
            <div className="flex h-6 items-center justify-end">
              {analyzedFiles !== null && (
                <p className="text-right text-xs text-muted-foreground">
                  {t("main.counterPrefix")}{" "}
                  <span className="text-base font-bold text-accent-foreground">
                    {formatNumber(analyzedFiles)}
                  </span>{" "}
                  {t("main.counterSuffix")}
                </p>
              )}
            </div>
          </div>
        </div>
      </header>
      <div className={`mx-auto flex w-full ${CONTENT_MAX_WIDTH} flex-col gap-3 p-4`}>
        {/* 拖拽框 + 属性框 */}
        <div className="flex min-w-0 flex-col gap-3">{filePanel}</div>
        {/* 预览框 */}
        {previewPanel}
        {/* 行高标尺：不可见，仅用于实测 Hex 行高与底部工具栏高度，推导预览框内容区高度 */}
        <div
          ref={rulerRef}
          aria-hidden="true"
          className="pointer-events-none invisible absolute -left-[9999px] top-0"
        >
          <div className="font-mono text-sm">
            {Array.from({ length: HEX_ROWS_PER_PAGE }, (_, index) => (
              <div
                key={index}
                className="whitespace-pre py-0.5 pl-1.5 pr-4"
              >
                00000000  00 00 00 00 00 00 00 00 - 00 00 00 00 00 00 00 00  | ................{" "}
              </div>
            ))}
          </div>
          <div className="flex items-center gap-2 px-2 py-0.5 text-xs border-t border-border">
            <Button size="icon-xs" variant="ghost">
              <ChevronLeft className="size-4" />
            </Button>
            <span className="flex-1 text-center text-muted-foreground">0–0</span>
          </div>
        </div>
        {/* 问题反馈：与预览框同批插入，无文件时不渲染、不占位 */}
        {fileInfo && <BugReport />}
        {/* 支持的文件格式 */}
        <SupportFormats />
        {/* 免责声明（含累计分析计数） */}
        <Disclaimer />
      </div>
      <footer className="mt-auto px-6 py-4 flex flex-wrap items-center justify-center gap-x-4 gap-y-2 text-xs text-faint border-t border-border bg-background/60 backdrop-blur-xl">
        <span>© {new Date().getFullYear()} File Lancet</span>
        <a
          href="https://artozi.com/"
          className="hover:text-foreground transition-colors"
        >
          {t("footer.moreTools")}
        </a>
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
            alt={t("main.policeBadgeAlt")}
            className="h-4 w-auto"
          />
          沪公网安备31010702011005号
        </a>
      </footer>
    </div>
  );
}
