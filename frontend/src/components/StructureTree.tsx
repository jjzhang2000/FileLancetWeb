import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { StructureNode } from "@/types";

interface StructureTreeProps {
  nodes: StructureNode[];
  totalSize: number;
}

/** 通用结构树：渲染统一节点模型（tree/list/bytes），不绑定具体格式。 */
export function StructureTree({ nodes, totalSize }: StructureTreeProps) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  // 偏移列宽随文件大小自适应，至少 4 位
  const offsetWidth = Math.max(
    4,
    Math.ceil(Math.log2(Math.max(totalSize, 1)) / 4)
  );

  const toggle = (key: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <div className="flex flex-1 flex-col min-h-0">
      <div className="flex items-center gap-2 py-1 border-b border-border text-muted-foreground font-medium shrink-0">
        <span className="w-[84px] shrink-0">标记</span>
        <span className="w-[64px] shrink-0">名称</span>
        <span className="w-[72px] shrink-0 text-right">偏移</span>
        <span className="w-[64px] shrink-0 text-right">大小</span>
        <span className="truncate">说明</span>
      </div>
      <div className="flex-1 overflow-auto">
        <NodeRows
          nodes={nodes}
          expanded={expanded}
          toggle={toggle}
          path=""
          depth={0}
          offsetWidth={offsetWidth}
        />
      </div>
    </div>
  );
}

function NodeRows({
  nodes,
  expanded,
  toggle,
  path,
  depth,
  offsetWidth,
}: {
  nodes: StructureNode[];
  expanded: Set<string>;
  toggle: (key: string) => void;
  path: string;
  depth: number;
  offsetWidth: number;
}) {
  return (
    <>
      {nodes.map((node, i) => {
        const key = path ? `${path}.${i}` : `${i}`;
        const hasChildren = node.children.length > 0;
        const isExpanded = expanded.has(key);

        return (
          <div key={key}>
            <div
              className={`flex items-start gap-2 py-0.5 hover:bg-muted/50 ${
                hasChildren ? "cursor-pointer" : ""
              }`}
              onClick={() => hasChildren && toggle(key)}
            >
              {/* 树控件区：固定宽度，箭头位置随 depth 偏移 */}
              <div className="shrink-0 flex items-center gap-2 w-[84px]">
                {hasChildren ? (
                  isExpanded ? (
                    <ChevronDown
                      className="size-3 shrink-0"
                      style={{ marginLeft: depth * 4 }}
                    />
                  ) : (
                    <ChevronRight
                      className="size-3 shrink-0"
                      style={{ marginLeft: depth * 4 }}
                    />
                  )
                ) : (
                  <span className="shrink-0" style={{ width: 12 + depth * 4 }} />
                )}
                <span className="text-primary w-[60px] shrink-0 truncate">
                  {node.label || "—"}
                </span>
              </div>
              {/* 数据区：始终固定起始位置 */}
              <span className="text-emerald-300 w-[64px] shrink-0 truncate">
                {node.name}
              </span>
              <span className="text-muted-foreground w-[72px] shrink-0 text-right">
                {formatOffset(node.offset, offsetWidth)}
              </span>
              <span className="text-muted-foreground w-[64px] shrink-0 text-right">
                {formatSize(node.length)}
              </span>
              <div className="text-muted-foreground whitespace-pre-wrap min-w-0">
                {node.description}
                {node.preview && (
                  <pre className="whitespace-pre-wrap font-mono">
                    {node.preview}
                  </pre>
                )}
              </div>
            </div>
            {hasChildren && isExpanded && (
              <NodeRows
                nodes={node.children}
                expanded={expanded}
                toggle={toggle}
                path={key}
                depth={depth + 1}
                offsetWidth={offsetWidth}
              />
            )}
          </div>
        );
      })}
    </>
  );
}

function formatOffset(n: number, width: number): string {
  return `0x${n.toString(16).toUpperCase().padStart(width, "0")}`;
}

function formatSize(n: number): string {
  if (n < 1024) return `${n}B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)}KB`;
  return `${(n / 1048576).toFixed(1)}MB`;
}
