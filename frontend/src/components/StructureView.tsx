import { useEffect, useState } from "react";
import { getFileStructure } from "@/services/api";
import type { FileStructure } from "@/types";
import { StructureTree } from "@/components/StructureTree";

interface StructureViewProps {
  fileId: string;
}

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
      <p className="text-sm text-muted-foreground text-center p-8">
        无法解析文件结构
      </p>
    );
  }

  if (!structure) {
    return (
      <p className="text-sm text-muted-foreground text-center p-8">
        正在解析结构...
      </p>
    );
  }

  return (
    <div className="border border-border rounded-2xl bg-card shadow-panel p-2 text-xs font-mono flex flex-col min-h-0">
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
      <StructureTree
        nodes={structure.root.children}
        totalSize={structure.total_size}
      />
    </div>
  );
}
