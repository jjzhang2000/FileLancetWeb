import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { getJpegStructure } from "@/services/api";
import type { JpegSegment } from "@/types";

interface ImageViewerProps {
  fileId: string;
}

export function ImageViewer({ fileId }: ImageViewerProps) {
  const [activeTab, setActiveTab] = useState<"preview" | "structure">("preview");
  const [objectUrl, setObjectUrl] = useState<string>("");
  const [segments, setSegments] = useState<JpegSegment[]>([]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [hexWidth, setHexWidth] = useState(4);

  useEffect(() => {
    let url = "";
    fetch(`/api/file/${fileId}/raw`)
      .then(async (res) => {
        if (res.ok) {
          const blob = await res.blob();
          url = URL.createObjectURL(blob);
          setObjectUrl(url);
        }
      })
      .catch(() => {});

    getJpegStructure(fileId)
      .then((data) => {
        setSegments(data.segments);
        // 根据文件总大小计算偏移的 hex 宽度（至少4位）
        const w = Math.max(4, Math.ceil(Math.log2(data.file_size) / 4));
        setHexWidth(w);
      })
      .catch(() => {});

    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [fileId]);

  const toggle = (key: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <div className="border border-border rounded-2xl bg-card shadow-panel flex flex-col flex-1 min-h-0">
      <div className="flex items-center border-b px-1">
        <button
          className={`px-3 py-1.5 text-sm font-medium border-b-2 -mb-[1px] ${
            activeTab === "preview"
              ? "border-primary"
              : "border-transparent text-muted-foreground"
          }`}
          onClick={() => setActiveTab("preview")}
        >
          预览
        </button>
        <button
          className={`px-3 py-1.5 text-sm font-medium border-b-2 -mb-[1px] ${
            activeTab === "structure"
              ? "border-primary"
              : "border-transparent text-muted-foreground"
          }`}
          onClick={() => setActiveTab("structure")}
        >
          结构
        </button>
      </div>

      <div className="flex-1 min-h-0 overflow-auto bg-background/40">
        {activeTab === "preview" && (
          <div className="w-full h-full flex items-center justify-center p-2">
            {objectUrl ? (
              <img
                src={objectUrl}
                alt="Image preview"
                className="object-contain max-w-full max-h-full"
              />
            ) : (
              <p className="text-sm text-muted-foreground">无法加载图片</p>
            )}
          </div>
        )}

        {activeTab === "structure" && (
          <div className="p-2 text-xs font-mono flex flex-col min-h-0">
            <div className="mb-2 text-muted-foreground shrink-0">
              规范定义：{" "}
              <a href="https://www.w3.org/Graphics/JPEG/jfif3.pdf" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">JFIF v1.02</a>
              {" | "}
              <a href="https://www.itu.int/rec/T-REC-T.81" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">ITU-T T.81</a>
              {" | "}
              <a href="https://www.cipa.jp/std/documents/e/DC-008-2012_E.pdf" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">EXIF 2.3</a>
            </div>
            <div className="flex items-center gap-2 py-1 border-b border-border text-muted-foreground font-medium shrink-0">
              <span className="w-[84px] shrink-0">标记</span>
              <span className="w-[64px] shrink-0">名称</span>
              <span className="w-[72px] shrink-0 text-right">偏移</span>
              <span className="w-[64px] shrink-0 text-right">大小</span>
              <span className="truncate">说明</span>
            </div>
            <div className="flex-1 overflow-auto">
              <TreeNode segments={segments} expanded={expanded} toggle={toggle} path="" depth={0} hexWidth={hexWidth} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function TreeNode({
  segments,
  expanded,
  toggle,
  path,
  depth,
  hexWidth,
}: {
  segments: JpegSegment[];
  expanded: Set<string>;
  toggle: (key: string) => void;
  path: string;
  depth: number;
  hexWidth: number;
}) {
  return (
    <>
      {segments.map((seg, i) => {
        const key = path ? `${path}.${i}` : `${i}`;
        const hasChildren = seg.children.length > 0;
        const isExpanded = expanded.has(key);

        return (
          <div key={key}>
            <div
              className="flex items-start gap-2 py-0.5 hover:bg-muted/50 cursor-pointer"
              onClick={() => hasChildren && toggle(key)}
            >
              {/* 树控件区：固定宽度，箭头位置随 depth 偏移 */}
              <div className="shrink-0 flex items-center gap-2 w-[84px]">
                {hasChildren ? (
                  isExpanded ? (
                    <ChevronDown className="size-3 shrink-0" style={{ marginLeft: depth * 4 }} />
                  ) : (
                    <ChevronRight className="size-3 shrink-0" style={{ marginLeft: depth * 4 }} />
                  )
                ) : (
                  <span className="shrink-0" style={{ width: 12 + depth * 4 }} />
                )}
                <span className="text-primary w-[60px] shrink-0">
                  {seg.marker || "—"}
                </span>
              </div>
              {/* 数据区：始终固定起始位置 */}
              <span className="text-emerald-300 w-[64px] shrink-0">
                {seg.marker_name}
              </span>
              <span className="text-muted-foreground w-[72px] shrink-0 text-right">
                {formatOffset(seg.offset, hexWidth)}
              </span>
              <span className="text-muted-foreground w-[64px] shrink-0 text-right">
                {formatSize(seg.length)}
              </span>
              <span className="text-muted-foreground whitespace-pre-wrap min-w-0">
                {seg.description}
              </span>
            </div>
            {hasChildren && isExpanded && (
              <TreeNode
                segments={seg.children}
                expanded={expanded}
                toggle={toggle}
                path={key}
                depth={depth + 1}
                hexWidth={hexWidth}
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
