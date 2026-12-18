import { useCallback, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { getFileStructure } from "@/services/api";
import type { FileStructure, StructureNode } from "@/types";

interface JsonStructureTreeProps {
  fileId: string;
  structure: FileStructure;
}

/** 节点上由 JSON 适配器附带的结构信息 */
interface JsonNodeExtra {
  json_path?: string;
  json_type?: string;
  json_container?: boolean;
  json_has_children?: boolean;
  json_truncated?: boolean;
}

interface ChildPage {
  hasMore: boolean;
  nextOffset: number;
}

/** 每层缩进，最多累计到 INDENT_MAX_DEPTH 层，更深不再增加，避免撑破宽度 */
const INDENT_STEP = 12;
const INDENT_MAX_DEPTH = 8;

function indentFor(depth: number): number {
  return Math.min(depth, INDENT_MAX_DEPTH) * INDENT_STEP;
}

function jsonExtra(node: StructureNode): JsonNodeExtra {
  return (node.extra ?? {}) as JsonNodeExtra;
}

/** JSON 结构树：每次只请求一层直接子项，展开与「加载更多」按需拉取。 */
export function JsonStructureTree({ fileId, structure }: JsonStructureTreeProps) {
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
    const extra = jsonExtra(node);
    const path = extra.json_path ?? "";
    const isContainer = Boolean(extra.json_container);
    const hasChildren = isContainer && Boolean(extra.json_has_children);
    const truncated = Boolean(extra.json_truncated);
    if (!hasChildren && !truncated) return;

    const willExpand = !expanded.has(path);
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
    if (!willExpand) return;
    if (hasChildren && !appended[path]) void loadChildren(path, 0);
    if (!isContainer && truncated && !values[path]) void loadValue(path);
  };

  const renderRows = (
    nodes: StructureNode[],
    parentPath: string,
    depth: number
  ): ReactNode => (
    <>
      {nodes.map((node) => {
        const extra = jsonExtra(node);
        const path = extra.json_path ?? "";
        const hasChildren = Boolean(extra.json_container && extra.json_has_children);
        const truncated = Boolean(extra.json_truncated);
        const expandable = hasChildren || truncated;
        const isExpanded = expanded.has(path);
        const value = values[path];
        const childNodes = appended[path] ?? [];

        return (
          <div key={path} className="min-w-0">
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
                {extra.json_type ?? node.name}
              </span>
              <span className="w-[56px] shrink-0 text-right text-muted-foreground">
                {formatSize(node.length)}
              </span>              <span
                className="min-w-0 flex-[2] truncate text-muted-foreground"
                title={node.description}
              >
                {node.description}
              </span>
            </div>
            {isExpanded && value && (
              <pre
                className="whitespace-pre-wrap break-all rounded bg-muted/40 px-2 py-1 text-muted-foreground"
                style={{ marginLeft: indentFor(depth) + 16 }}
              >
                {value.text}
                {value.truncated && "\n…（已截断，仅显示前 200000 个字符）"}
              </pre>
            )}
            {isExpanded && hasChildren && (
              <>{renderRows(childNodes, path, depth + 1)}</>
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
          onClick={() => void loadChildren(parentPath, paging[parentPath].nextOffset)}
        >
          加载更多…
        </button>
      )}
    </>
  );

  const rootExtra = jsonExtra(structure.root);
  const rootNodes = [
    ...structure.root.children,
    ...(appended[""] ?? []),
  ];

  return (
    <div className="flex flex-1 flex-col min-h-0">
      <div className="flex items-center gap-2 py-1 border-b border-border text-muted-foreground font-medium shrink-0">
        <span className="min-w-0 flex-1">名称 / 索引</span>
        <span className="w-[64px] shrink-0">类型</span>
        <span className="w-[56px] shrink-0 text-right">大小</span>
        <span className="min-w-0 flex-[2]">值</span>
      </div>
      <div className="flex-1 overflow-auto">
        {rootExtra.json_container ? (
          renderRows(rootNodes, "", 0)
        ) : (
          <div className="flex items-start gap-2 py-0.5">
            <span className="w-[64px] shrink-0 truncate text-emerald-300">
              {rootExtra.json_type ?? "value"}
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
  // 超大子项未做完整跳过时长度未知（返回 0），用占位符表示
  if (n <= 0) return "—";
  if (n < 1024) return `${n}B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)}KB`;
  return `${(n / 1048576).toFixed(1)}MB`;
}
