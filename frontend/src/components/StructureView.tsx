import { useEffect, useState } from "react";
import { getFileStructure } from "@/services/api";
import type { FileStructure } from "@/types";
import { StructureTree } from "@/components/StructureTree";
import { LazyStructureTree } from "@/components/LazyStructureTree";

interface StructureViewProps {
  fileId: string;
}

/** 使用惰性结构（按节点路径分页展开）的格式 */
const LAZY_FORMATS = new Set(["json", "xml", "html", "css"]);

/** 结构视图：按格式适配器给出的统一节点模型渲染结构树。 */
export function StructureView({ fileId }: StructureViewProps) {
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
    <div className="flex h-full flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-panel p-2 text-xs font-mono min-h-0">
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
      {LAZY_FORMATS.has(structure.format) ? (
        <LazyStructureTree fileId={fileId} structure={structure} />
      ) : (
        <StructureTree
          nodes={structure.root.children}
          totalSize={structure.total_size}
        />
      )}
    </div>
  );
}
