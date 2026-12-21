import { useCallback, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { getFileStructure } from "@/services/api";
import type { FileStructure, StructureNode } from "@/types";

interface LazyStructureTreeProps {
  fileId: string;
  structure: FileStructure;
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
}

interface NodeMeta {
  path: string;
  type: string;
  container: boolean;
  hasChildren: boolean;
  truncated: boolean;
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
  subblock: "子块",
  extension: "扩展",
  application: "应用扩展",
  trailer: "结束符",
};

function indentFor(depth: number): number {
  return Math.min(depth, INDENT_MAX_DEPTH) * INDENT_STEP;
}

function formatOffset(n: number): string {
  return `0x${n.toString(16).toUpperCase().padStart(8, "0")}`;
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
  };
}

/**
 * 惰性结构树：JSON / XML / HTML / CSS / JPEG / TIFF / PNG / GIF 共用。
 * 每次只请求一层直接子项，展开与「加载更多」按需拉取，长值点开才取全文；
 * 字节节点（JPEG/TIFF/PNG/GIF 的 Data、Tag、Value）展示 hexdump 预览。
 */
export function LazyStructureTree({ fileId, structure }: LazyStructureTreeProps) {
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
        const result = await getFileStructure(fileId, { path, offset });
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
    [fileId]
  );

  const loadValue = useCallback(
    async (path: string) => {
      setLoading((prev) => ({ ...prev, [path]: true }));
      try {
        const result = await getFileStructure(fileId, { path, value: true });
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
    [fileId]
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
    if (!meta.container && meta.truncated && !values[meta.path]) {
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
        const expandable = meta.hasChildren || meta.truncated;
        const isExpanded = expanded.has(meta.path);
        const value = values[meta.path];
        const childNodes = appended[meta.path] ?? [];

        return (
          <div key={meta.path} className="min-w-0">
            <div
              className={`flex min-w-0 items-start gap-2 py-0.5 ${
                expandable ? "cursor-pointer hover:bg-muted/50" : ""
              }`}
              onClick={() => expandable && toggle(node)}
            >
              <div
                className="flex min-w-0 flex-1 items-start gap-1"
                style={{ paddingLeft: indentFor(depth) }}
              >
                {expandable ? (
                  isExpanded ? (
                    <ChevronDown className="mt-[3px] size-3 shrink-0" />
                  ) : (
                    <ChevronRight className="mt-[3px] size-3 shrink-0" />
                  )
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
            {node.preview && (
              <pre
                className="whitespace-pre rounded bg-muted/40 px-2 py-1 text-muted-foreground"
                style={{ marginLeft: indentFor(depth) + 16 }}
              >
                {node.preview}
              </pre>
            )}
            {isExpanded && value && (
              <pre
                className={`${
                  node.preview ? "whitespace-pre" : "whitespace-pre-wrap break-all"
                } rounded bg-muted/40 px-2 py-1 text-muted-foreground`}
                style={{ marginLeft: indentFor(depth) + 16 }}
              >
                {value.text}
                {value.truncated &&
                  (node.preview
                    ? "\n…（仅显示前 1K）"
                    : "\n…（已截断，仅显示前 200000 个字符）")}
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
