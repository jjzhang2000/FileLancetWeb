import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { LazyStructureTree } from "@/components/LazyStructureTree";
import {
  getDataNode,
  getDataNodeHex,
  getDataNodePreview,
  getDataNodeStructure,
  nodeResourceURL,
  type StructureQuery,
} from "@/services/api";
import type {
  DataNodeInfo,
  FileStructure,
  NodeHexData,
  NodePreview,
  NodePreviewCapability,
} from "@/types";

type NodeTab = "hex" | "preview" | "structure";

const TAB_LABELS: Record<NodeTab, string> = {
  hex: "Hex",
  preview: "预览",
  structure: "解压结构",
};

const BYTES_PER_ROW = 16;
/** 与文件级 Hex 视图一致：每页 16 行 × 16 字节 */
const HEX_ROWS_PER_PAGE = 16;
const NODE_HEX_PAGE = BYTES_PER_ROW * HEX_ROWS_PER_PAGE;

export interface NodeViewNode {
  path: string;
  label: string;
  offset: number;
  length: number;
}

interface NodeViewPanelProps {
  fileId: string;
  node: NodeViewNode;
  onClose: () => void;
}

function formatOffset(n: number): string {
  // 与结构框 / Hex 地址列统一：8 位小写十六进制
  return `0x${n.toString(16).padStart(8, "0")}`;
}

function formatSize(n: number): string {
  if (n <= 0) return "—";
  if (n < 1024) return `${n}B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)}KB`;
  return `${(n / 1048576).toFixed(1)}MB`;
}

function tabClass(active: boolean): string {
  return active
    ? "absolute inset-0 flex min-h-0 flex-col"
    : "pointer-events-none invisible absolute inset-0 flex min-h-0 flex-col overflow-hidden";
}

function Centered({ children, error }: { children: ReactNode; error?: boolean }) {
  return (
    <div
      className={`absolute inset-0 flex items-center justify-center p-4 text-center text-xs ${
        error ? "text-destructive" : "text-muted-foreground"
      }`}
    >
      {children}
    </div>
  );
}

/** Hex Tab：按节点区间分页读取，地址列取文件绝对偏移，页内固定 16 行 */
function NodeHexTab({
  fileId,
  nodePath,
  nodeLength,
}: {
  fileId: string;
  nodePath: string;
  nodeLength: number;
}) {
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<NodeHexData | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(
    async (next: number) => {
      setLoading(true);
      try {
        const page = await getDataNodeHex(fileId, nodePath, next, NODE_HEX_PAGE);
        setData(page);
        setOffset(next);
        setFailed(false);
      } catch {
        setFailed(true);
      } finally {
        setLoading(false);
      }
    },
    [fileId, nodePath]
  );

  useEffect(() => {
    setData(null);
    setOffset(0);
    void load(0);
  }, [load]);

  const lines = data ? data.dump.split("\n") : [];
  // 节点起点未按 16 字节对齐时一页可能占 17 行，按实际行数渲染，最少 16 行占位
  const rows: (string | null)[] = [];
  const rowCount = Math.max(HEX_ROWS_PER_PAGE, lines.length);
  for (let i = 0; i < rowCount; i += 1) rows.push(lines[i] ?? null);

  const total = data?.total_size ?? nodeLength;
  const canPrev = offset > 0;
  const canNext = offset + NODE_HEX_PAGE < total;
  const lastOffset = Math.max(0, Math.floor(Math.max(0, total - 1) / NODE_HEX_PAGE) * NODE_HEX_PAGE);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-auto">
        {failed ? (
          <p className="px-2 py-1 text-destructive">无法读取节点字节</p>
        ) : (
          rows.map((line, index) => (
            <div
              key={index}
              className="whitespace-pre py-0.5 pl-1.5 pr-4 hover:bg-muted/30"
            >
              {line ?? "\u00A0"}
            </div>
          ))
        )}
      </div>
      <div className="shrink-0 flex items-center gap-2 px-2 py-0.5 text-xs border-t border-border">
        <div className="flex gap-1">
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canPrev || loading}
            onClick={() => load(0)}
            title="首页"
          >
            <ChevronsLeft className="size-4" />
          </Button>
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canPrev || loading}
            onClick={() => load(Math.max(0, offset - NODE_HEX_PAGE))}
            title="上一页"
          >
            <ChevronLeft className="size-4" />
          </Button>
        </div>
        <span className="flex-1 text-center text-muted-foreground">
          节点内 0x{offset.toString(16).padStart(8, "0")} — 0x
          {Math.min(offset + NODE_HEX_PAGE, total)
            .toString(16)
            .padStart(8, "0")}{" "}
          / 0x{total.toString(16).padStart(8, "0")}
          {data ? `　文件偏移 0x${data.absolute_offset.toString(16).padStart(8, "0")}` : ""}
          {loading && "（加载中...）"}
        </span>
        <div className="flex gap-1">
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canNext || loading}
            onClick={() => load(offset + NODE_HEX_PAGE)}
            title="下一页"
          >
            <ChevronRight className="size-4" />
          </Button>
          <Button
            size="icon-xs"
            variant="ghost"
            disabled={!canNext || loading}
            onClick={() => load(lastOffset)}
            title="末页"
          >
            <ChevronsRight className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}

/** HTML 预览的基础排版：图片不撑破宽度，长串不产生横向滚动 */
const NODE_PREVIEW_STYLE = [
  "html,body{margin:0;padding:8px;background:#fff;color:#1f2328;",
  "font:14px/1.6 system-ui,-apple-system,'Segoe UI',sans-serif;",
  "overflow-wrap:anywhere}",
  "img{max-width:100%;height:auto}",
  "span[data-node-missing]{color:#b45309;font-size:12px}",
].join("");

/**
 * 把后端下发的 data-node-path 换成包内资源直链。
 * 相对地址已由后端按条目所在目录解析好；缺失/超限/外链在 HTML 里就是占位
 * 文本，因此 iframe 内不会出现浏览器默认断链图标，也不会发出外部请求。
 */
function bindNodeResources(html: string, fileId: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll<HTMLImageElement>("img[data-node-path]").forEach((img) => {
    const path = img.getAttribute("data-node-path");
    img.removeAttribute("data-node-path");
    if (!path) {
      img.remove();
      return;
    }
    img.src = new URL(nodeResourceURL(fileId, path), window.location.href).href;
  });
  return `<!DOCTYPE html><html><head><style>${NODE_PREVIEW_STYLE}</style></head><body>${doc.body.innerHTML}</body></html>`;
}

/** 预览 Tab：图片按 Blob 渲染，文本用等宽 pre，HTML 放进无脚本沙箱 iframe */
function NodePreviewTab({
  fileId,
  nodePath,
  capability,
}: {
  fileId: string;
  nodePath: string;
  capability: NodePreviewCapability;
}) {
  const [preview, setPreview] = useState<NodePreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setPreview(null);
    setError(null);
    getDataNodePreview(fileId, nodePath)
      .then((result) => {
        if (cancelled) {
          if (result.kind === "image") URL.revokeObjectURL(result.url);
          return;
        }
        if (result.kind === "image") objectUrl = result.url;
        setPreview(result);
      })
      .catch((e) => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "预览加载失败");
        }
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [fileId, nodePath]);

  const htmlDoc = useMemo(
    () => (preview?.kind === "html" ? bindNodeResources(preview.text, fileId) : ""),
    [preview, fileId]
  );

  if (error) return <Centered error>{error}</Centered>;
  if (!preview) return <Centered>正在加载预览...</Centered>;

  const note = preview.note || capability.note;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {note && (
        <div className="shrink-0 border-b border-border px-2 py-0.5 text-muted-foreground">
          {note}
        </div>
      )}
      {preview.kind === "image" && (
        <div className="flex min-h-0 flex-1 items-center justify-center overflow-auto p-2">
          <img
            src={preview.url}
            alt="节点预览"
            className="max-h-full max-w-full object-contain"
          />
        </div>
      )}
      {preview.kind === "text" && (
        <pre className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap break-all px-2 py-1 text-muted-foreground">
          {preview.text}
        </pre>
      )}
      {preview.kind === "html" && (
        <iframe
          title="节点 HTML 预览"
          // 空 sandbox：脚本、表单、同源访问全部禁用，只做静态渲染
          sandbox=""
          srcDoc={htmlDoc}
          className="min-h-0 flex-1 w-full border-0 bg-white"
        />
      )}
    </div>
  );
}

/** 解压结构 Tab：压缩条目按需解压后，用同一套惰性结构树展示 */
function NodeStructureTab({
  fileId,
  nodePath,
}: {
  fileId: string;
  nodePath: string;
}) {
  const [structure, setStructure] = useState<FileStructure | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    (query: StructureQuery) => getDataNodeStructure(fileId, nodePath, query),
    [fileId, nodePath]
  );

  useEffect(() => {
    let cancelled = false;
    setStructure(null);
    setError(null);
    getDataNodeStructure(fileId, nodePath)
      .then((data) => {
        if (!cancelled) setStructure(data);
      })
      .catch((e) => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "解压结构加载失败");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [fileId, nodePath]);

  if (error) return <Centered error>{error}</Centered>;
  if (!structure) return <Centered>正在解压并解析结构...</Centered>;

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden p-0.5">
      <LazyStructureTree structure={structure} load={load} />
    </div>
  );
}

/**
 * 节点框：结构树里的数据节点点击后挂在结构框下方。
 * 固定挂载、固定高度，Hex / 预览 / 解压结构按能力出现，Tab 切换不改变外部区域高度。
 */
export function NodeViewPanel({ fileId, node, onClose }: NodeViewPanelProps) {
  const [info, setInfo] = useState<DataNodeInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  // 默认选中第一个可用 Tab：预览 → 解压结构 → Hex（无预览能力的节点自动退到下一个）
  const [activeTab, setActiveTab] = useState<NodeTab | null>(null);
  // 已访问过的 Tab 保持挂载：切回时保留分页 / 滚动位置，避免重复请求与跳动
  const [visited, setVisited] = useState<Set<NodeTab>>(new Set());

  useEffect(() => {
    let cancelled = false;
    setInfo(null);
    setError(null);
    getDataNode(fileId, node.path)
      .then((data) => {
        if (!cancelled) setInfo(data);
      })
      .catch((e) => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "无法读取节点数据");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [fileId, node.path]);

  const tabs = useMemo<NodeTab[]>(() => {
    const list: NodeTab[] = [];
    if (info?.preview) list.push("preview");
    if (info?.structure) list.push("structure");
    list.push("hex");
    return list;
  }, [info]);

  const currentTab: NodeTab =
    activeTab && tabs.includes(activeTab) ? activeTab : tabs[0];

  useEffect(() => {
    setVisited((prev) => {
      if (prev.has(currentTab)) return prev;
      const next = new Set(prev);
      next.add(currentTab);
      return next;
    });
  }, [currentTab]);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-panel text-xs font-mono">
      <div className="flex shrink-0 items-center gap-2 border-b border-border px-2 py-1">
        <span className="min-w-0 truncate text-foreground" title={node.label}>
          {node.label}
        </span>
        <span className="shrink-0 text-muted-foreground">
          {formatOffset(node.offset)} · {formatSize(node.length)}
        </span>
        <span
          className="min-w-0 flex-1 truncate text-muted-foreground"
          title={info?.name}
        >
          {info && info.name && info.name !== node.label ? info.name : ""}
        </span>
        <button
          type="button"
          onClick={onClose}
          title="收起节点框"
          className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted/60 hover:text-foreground"
        >
          <X className="size-3.5" />
        </button>
      </div>
      <div className="flex shrink-0 items-center border-b border-border">
        {tabs.map((key) => (
          <button
            key={key}
            type="button"
            className={`px-3 py-1 text-xs font-medium border-b-2 -mb-[1px] ${
              currentTab === key
                ? "border-primary"
                : "border-transparent text-muted-foreground"
            }`}
            onClick={() => setActiveTab(key)}
          >
            {TAB_LABELS[key]}
          </button>
        ))}
        {info?.note && (
          <span
            className="min-w-0 flex-1 truncate px-2 text-right text-muted-foreground"
            title={info.note}
          >
            {info.note}
          </span>
        )}
      </div>
      <div className="relative min-h-0 flex-1">
        {error ? (
          <Centered error>{error}</Centered>
        ) : (
          <>
            <div className={tabClass(currentTab === "hex")}>
              <NodeHexTab fileId={fileId} nodePath={node.path} nodeLength={node.length} />
            </div>
            {visited.has("preview") && info?.preview && (
              <div className={tabClass(currentTab === "preview")}>
                <NodePreviewTab
                  fileId={fileId}
                  nodePath={node.path}
                  capability={info.preview}
                />
              </div>
            )}
            {visited.has("structure") && info?.structure && (
              <div className={tabClass(currentTab === "structure")}>
                <NodeStructureTab fileId={fileId} nodePath={node.path} />
              </div>
            )}
          </>
        )}
        {!info && !error && <Centered>正在读取节点数据...</Centered>}
      </div>
    </div>
  );
}
