import { useCallback, useEffect, useState } from "react";
import { getFileStructure, type StructureQuery } from "@/services/api";
import type { FileStructure } from "@/types";
import {
  LazyStructureTree,
  type DataNodeTarget,
} from "@/components/LazyStructureTree";

interface StructureViewProps {
  fileId: string;
  /** 当前打开的数据节点（节点框由 MainPage 挂在结构框下方） */
  openNode: DataNodeTarget | null;
  onOpenNodeChange: (node: DataNodeTarget | null) => void;
}

/** 结构视图：按格式适配器给出的统一节点模型渲染惰性结构树；数据节点点击后交给节点框。 */
export function StructureView({
  fileId,
  openNode,
  onOpenNodeChange,
}: StructureViewProps) {
  const [structure, setStructure] = useState<FileStructure | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setStructure(null);
    setFailed(false);
    getFileStructure(fileId)
      .then((data) => {
        if (!cancelled) setStructure(data);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [fileId]);

  const load = useCallback(
    (query: StructureQuery) => getFileStructure(fileId, query),
    [fileId]
  );

  // 再次点击同一数据节点即收起；节点框始终只有一个，由上层按当前选择渲染
  const handleDataNode = useCallback(
    (node: DataNodeTarget) => {
      onOpenNodeChange(openNode?.path === node.path ? null : node);
    },
    [onOpenNodeChange, openNode?.path]
  );

  if (failed) {
    return (
      <div className="flex h-full items-center justify-center rounded-2xl border border-border bg-card shadow-panel p-8 text-center text-sm text-muted-foreground">
        无法解析文件结构
      </div>
    );
  }

  if (!structure) {
    return (
      <div className="flex h-full items-center justify-center rounded-2xl border border-border bg-card shadow-panel p-8 text-center text-sm text-muted-foreground">
        正在解析结构...
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-panel p-2 text-xs font-mono">
      {structure.references.length > 0 && (
        <div className="mb-2 text-muted-foreground shrink-0">
          规范定义：
          {structure.references.map((ref, i) => (
            <span key={ref.url}>
              {i > 0 && " | "}
              <a
                href={ref.url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary hover:underline"
              >
                {ref.label}
              </a>
            </span>
          ))}
        </div>
      )}
      <LazyStructureTree
        structure={structure}
        load={load}
        onDataNodeClick={handleDataNode}
        activeDataPath={openNode?.path}
      />
    </div>
  );
}
