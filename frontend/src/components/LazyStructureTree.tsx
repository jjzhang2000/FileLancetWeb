import { useCallback, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { StructureQuery } from "@/services/api";
import type { FileStructure, StructureNode } from "@/types";

interface LazyStructureTreeProps {
  structure: FileStructure;
  /** 按节点路径 / 分页 / 取值加载：结构框用文件结构接口，节点框用解压结构接口 */
  load: (query: StructureQuery) => Promise<FileStructure>;
  /** 数据类节点点击：在结构框下方打开节点框（不传则该树里的数据节点不可点） */
  onDataNodeClick?: (node: DataNodeTarget) => void;
  /** 当前打开的节点路径：行高亮，同时用于「再次点击收起」的判定 */
  activeDataPath?: string;
}

/** 数据节点点击时传给节点框的定位信息 */
export interface DataNodeTarget {
  path: string;
  label: string;
  offset: number;
  length: number;
}

/** 节点上由惰性适配器附带的结构信息（JSON 为 json_*，其余格式为 tree_*） */
interface LazyNodeExtra {
  json_path?: string;
  json_type?: string;
  json_container?: boolean;
  json_has_children?: boolean;
  json_truncated?: boolean;
  tree_path?: string;
  tree_type?: string;
  tree_container?: boolean;
  tree_has_children?: boolean;
  tree_truncated?: boolean;
  /** 数据类节点标记：字节内容由节点框按需读取 */
  tree_data?: Record<string, unknown>;
}

interface NodeMeta {
  path: string;
  type: string;
  container: boolean;
  hasChildren: boolean;
  truncated: boolean;
  isData: boolean;
}

interface ChildPage {
  hasMore: boolean;
  nextOffset: number;
}

/** 每层缩进，最多累计到 INDENT_MAX_DEPTH 层，更深不再增加，避免撑破宽度 */
const INDENT_STEP = 12;
const INDENT_MAX_DEPTH = 8;

/** 节点类型的中文展示名；JSON 数值类型沿用原有英文名 */
const TYPE_LABELS: Record<string, string> = {
  element: "元素",
  attribute: "属性",
  text: "文本",
  comment: "注释",
  doctype: "文档类型",
  "processing-instruction": "处理指令",
  cdata: "CDATA",
  bom: "BOM",
  rule: "规则",
  "at-rule": "@规则",
  declaration: "声明",
  stylesheet: "样式表",
  segment: "段",
  table: "表",
  header: "头部",
  tiff: "TIFF",
  ifd: "IFD",
  entry: "条目",
  data: "数据",
  strip: "条带",
  tile: "瓦片",
  signature: "签名",
  chunk: "块",
  field: "字段",
  color: "颜色",
  crc: "CRC",
  screen: "逻辑屏幕",
  palette: "调色板",
  image: "图像",
  "image-data": "图像数据",
  bmp: "BMP",
  dib: "DIB 头",
  "bit-masks": "位掩码",
  "pixel-data": "像素数据",
  trailing: "尾部数据",
  psd: "PSD",
  psb: "PSB",
  "color-mode-data": "颜色模式数据",
  "image-resources": "图像资源",
  resource: "资源",
  "layer-mask": "图层与蒙版",
  "layer-info": "图层信息",
  layer: "图层",
  channel: "通道",
  "global-mask": "全局蒙版",
  "additional-info": "附加信息",
  subblock: "子块",
  extension: "扩展",
  application: "应用扩展",
  trailer: "结束符",
  zip: "ZIP",
  "central-directory": "中央目录",
  record: "记录",
  folder: "目录",
  "local-header": "本地文件头",
  epub: "EPUB",
  container: "容器",
  rootfile: "OPF 引用",
  metadata: "元数据",
  manifest: "清单",
  spine: "阅读顺序",
  guide: "指南",
  toc: "目录",
  chapter: "章节",
  item: "资源",
  itemref: "顺序项",
  reference: "指南项",
  pdf: "PDF",
  xref: "交叉引用",
  "xref-row": "表项",
  object: "对象",
  objstm: "对象流",
  pages: "页面树",
  page: "页面",
  encryption: "加密",
  eof: "文件尾",
};

function indentFor(depth: number): number {
  return Math.min(depth, INDENT_MAX_DEPTH) * INDENT_STEP;
}

function formatOffset(n: number): string {
  // 与 Hex 地址列统一：8 位小写十六进制
  return `0x${n.toString(16).padStart(8, "0")}`;
}

function nodeMeta(node: StructureNode): NodeMeta {
  const extra = (node.extra ?? {}) as LazyNodeExtra;
  const type = extra.tree_type ?? extra.json_type ?? node.name;
  return {
    path: extra.tree_path ?? extra.json_path ?? "",
    type: TYPE_LABELS[type] ?? type,
    container: Boolean(extra.tree_container ?? extra.json_container),
    hasChildren: Boolean(
      extra.tree_has_children ?? extra.json_has_children
    ),
    truncated: Boolean(extra.tree_truncated ?? extra.json_truncated),
    isData: extra.tree_data !== undefined,
  };
}

/**
 * 惰性结构树：JSON / XML / HTML / CSS / JPEG / TIFF / PNG / GIF / BMP / PSD /
 * ZIP / EPUB 共用。
 * 每次只请求一层直接子项，展开与「加载更多」按需拉取，长值点开才取全文；
 * 数据类节点只显示偏移与大小，点击后在结构框下方的节点框里按需查看
 * Hex / 预览 / 解压结构。
 */
export function LazyStructureTree({
  structure,
  load,
  onDataNodeClick,
  activeDataPath,
}: LazyStructureTreeProps) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  // 各节点已加载的子项（根节点额外页也记在 "" 下）
  const [appended, setAppended] = useState<Record<string, StructureNode[]>>({});
  const [paging, setPaging] = useState<Record<string, ChildPage>>({
    "": {
      hasMore: structure.has_more ?? false,
      nextOffset: structure.next_offset ?? 0,
    },
  });
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [values, setValues] = useState<
    Record<string, { text: string; truncated: boolean }>
  >({});

  const loadChildren = useCallback(
    async (path: string, offset: number) => {
      setLoading((prev) => ({ ...prev, [path]: true }));
      try {
        const result = await load({ path, offset });
        const nodes = result.root.children;
        setAppended((prev) => ({
          ...prev,
          [path]: offset === 0 ? nodes : [...(prev[path] ?? []), ...nodes],
        }));
        setPaging((prev) => ({
          ...prev,
          [path]: {
            hasMore: result.has_more ?? false,
            nextOffset: result.next_offset ?? offset + nodes.length,
          },
        }));
      } catch {
        setPaging((prev) => ({
          ...prev,
          [path]: { hasMore: false, nextOffset: offset },
        }));
      } finally {
        setLoading((prev) => {
          const next = { ...prev };
          delete next[path];
          return next;
        });
      }
    },
    [load]
  );

  const loadValue = useCallback(
    async (path: string) => {
      setLoading((prev) => ({ ...prev, [path]: true }));
      try {
        const result = await load({ path, value: true });
        setValues((prev) => ({
          ...prev,
          [path]: {
            text: result.value ?? "",
            truncated: result.value_truncated ?? false,
          },
        }));
      } catch {
        setValues((prev) => ({
          ...prev,
          [path]: { text: "（无法读取完整值）", truncated: false },
        }));
      } finally {
        setLoading((prev) => {
          const next = { ...prev };
          delete next[path];
          return next;
        });
      }
    },
    [load]
  );

  const toggle = (node: StructureNode) => {
    const meta = nodeMeta(node);
    if (!meta.hasChildren && !meta.truncated) return;

    const willExpand = !expanded.has(meta.path);
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(meta.path)) next.delete(meta.path);
      else next.add(meta.path);
      return next;
    });
    if (!willExpand) return;
    if (meta.hasChildren && !appended[meta.path]) {
      void loadChildren(meta.path, 0);
    }
    if (!meta.container && !values[meta.path] && meta.truncated) {
      void loadValue(meta.path);
    }
  };

  const renderRows = (
    nodes: StructureNode[],
    parentPath: string,
    depth: number
  ): ReactNode => (
    <>
      {nodes.map((node) => {
        const meta = nodeMeta(node);
        // 数据类节点不再内联展开：点击后交给结构框下方的节点框
        const dataClickable = meta.isData && Boolean(onDataNodeClick);
        // 数据节点也可能带子项（如 container.xml / 目录 文档自身的 XML 子树）：
        // 点行开节点框，点箭头就地展开，两者互不抢动作
        const expandable = meta.hasChildren || (!meta.isData && meta.truncated);
        const isExpanded = expanded.has(meta.path);
        const value = values[meta.path];
        const childNodes = appended[meta.path] ?? [];
        const active = dataClickable && activeDataPath === meta.path;

        return (
          <div key={meta.path} className="min-w-0">
            <div
              className={`flex min-w-0 items-start gap-2 py-0.5 ${
                dataClickable || expandable
                  ? `cursor-pointer hover:bg-muted/50 ${
                      active ? "bg-accent/60" : ""
                    }`
                  : ""
              }`}
              onClick={() => {
                if (dataClickable) {
                  onDataNodeClick?.({
                    path: meta.path,
                    label: node.label,
                    offset: node.offset,
                    length: node.length,
                  });
                  return;
                }
                if (expandable) toggle(node);
              }}
            >
              <div
                className="flex min-w-0 flex-1 items-start gap-1"
                style={{ paddingLeft: indentFor(depth) }}
              >
                {expandable ? (
                  <span
                    className="-m-0.5 shrink-0 cursor-pointer p-0.5"
                    title={isExpanded ? "收起子项" : "展开子项"}
                    onClick={(event) => {
                      event.stopPropagation();
                      toggle(node);
                    }}
                  >
                    {isExpanded ? (
                      <ChevronDown className="mt-[3px] size-3" />
                    ) : (
                      <ChevronRight className="mt-[3px] size-3" />
                    )}
                  </span>
                ) : (
                  <span className="size-3 shrink-0" />
                )}
                <span className="truncate text-foreground" title={node.label}>
                  {node.label}
                </span>
              </div>
              <span className="w-[64px] shrink-0 truncate text-emerald-300">
                {meta.type}
              </span>
              <span className="w-[76px] shrink-0 text-right text-muted-foreground">
                {formatOffset(node.offset)}
              </span>
              <span className="w-[56px] shrink-0 text-right text-muted-foreground">
                {formatSize(node.length)}
              </span>
              <span
                className="min-w-0 flex-[2] truncate text-muted-foreground"
                title={node.description}
              >
                {node.description}
              </span>
            </div>
            {/* 文本类节点的完整值按需加载；数据节点一律走节点框，树里不再渲染字节 */}
            {isExpanded && value && (
              <pre
                className="whitespace-pre-wrap break-all rounded bg-muted/40 px-2 py-1 text-muted-foreground"
                style={{ marginLeft: indentFor(depth) + 16 }}
              >
                {value.text}
                {value.truncated && "\n…（已截断，仅显示前 200000 个字符）"}
              </pre>
            )}
            {isExpanded && meta.hasChildren && (
              <>{renderRows(childNodes, meta.path, depth + 1)}</>
            )}
          </div>
        );
      })}
      {loading[parentPath] && (
        <div
          className="py-0.5 text-muted-foreground"
          style={{ paddingLeft: indentFor(depth) + 16 }}
        >
          加载中...
        </div>
      )}
      {!loading[parentPath] && paging[parentPath]?.hasMore && (
        <button
          type="button"
          className="block py-0.5 text-primary hover:underline"
          style={{ paddingLeft: indentFor(depth) + 16 }}
          onClick={() =>
            void loadChildren(parentPath, paging[parentPath].nextOffset)
          }
        >
          加载更多…
        </button>
      )}
    </>
  );

  const rootMeta = nodeMeta(structure.root);
  const rootNodes = [...structure.root.children, ...(appended[""] ?? [])];

  return (
    <div className="flex flex-1 flex-col min-h-0">
      <div className="flex items-center gap-2 py-1 border-b border-border text-muted-foreground font-medium shrink-0">
        <span className="min-w-0 flex-1">名称 / 索引</span>
        <span className="w-[64px] shrink-0">类型</span>
        <span className="w-[76px] shrink-0 text-right">偏移</span>
        <span className="w-[56px] shrink-0 text-right">大小</span>
        <span className="min-w-0 flex-[2]">值</span>
      </div>
      <div className="flex-1 overflow-auto">
        {rootMeta.container ? (
          renderRows(rootNodes, "", 0)
        ) : (
          <div className="flex items-start gap-2 py-0.5">
            <span className="w-[64px] shrink-0 truncate text-emerald-300">
              {rootMeta.type}
            </span>
            <span className="w-[76px] shrink-0 text-right text-muted-foreground">
              {formatOffset(structure.root.offset)}
            </span>
            <span className="w-[56px] shrink-0 text-right text-muted-foreground">
              {formatSize(structure.root.length)}
            </span>
            <span className="min-w-0 flex-1 break-all text-muted-foreground">
              {structure.root.description}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

function formatSize(n: number): string {
  // 超大子项未做完整扫描时长度未知（返回 0），用占位符表示
  if (n <= 0) return "—";
  if (n < 1024) return `${n}B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)}KB`;
  return `${(n / 1048576).toFixed(1)}MB`;
}
