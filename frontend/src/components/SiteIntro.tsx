import { useEffect, useState } from "react";
import { FILE_ANALYZED_EVENT, getSiteStats } from "@/services/api";

interface Block {
  type: "h1" | "h2" | "h3" | "p" | "li" | "ul";
  content?: string;
  children?: Block[];
}

function parseMarkdown(text: string): Block[] {
  const blocks: Block[] = [];
  const lines = text.split("\n");
  let pendingList: Block[] = [];

  function flushList() {
    if (pendingList.length > 0) {
      blocks.push({ type: "ul", children: [...pendingList] });
      pendingList = [];
    }
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    if (/^###\s/.test(line)) {
      flushList();
      blocks.push({ type: "h3", content: line.replace(/^###\s/, "") });
    } else if (/^##\s/.test(line)) {
      flushList();
      blocks.push({ type: "h2", content: line.replace(/^##\s/, "") });
    } else if (/^#\s/.test(line)) {
      flushList();
      blocks.push({ type: "h1", content: line.replace(/^#\s/, "") });
    } else if (/^-\s/.test(line)) {
      pendingList.push({ type: "li", content: line.replace(/^-\s/, "") });
    } else if (line.trim() === "") {
      flushList();
    } else {
      flushList();
      blocks.push({ type: "p", content: line });
    }
  }
  flushList();

  return blocks;
}

function renderInline(text: string): React.ReactNode {
  if (!text) return null;
  const parts = text.split(/(\*\*.*?\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={i} className="font-semibold">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return part;
  });
}

export function SiteIntro() {
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [analyzedFiles, setAnalyzedFiles] = useState<number | null>(null);

  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}about.md`)
      .then((res) => res.text())
      .then((text) => setBlocks(parseMarkdown(text)));
  }, []);

  // 加载累计分析计数，并在新文件分析完成后刷新
  useEffect(() => {
    const loadStats = () => {
      getSiteStats()
        .then((stats) => setAnalyzedFiles(stats.analyzed_files))
        .catch(() => {
          // 统计接口不可用时保持原值
        });
    };
    loadStats();
    window.addEventListener(FILE_ANALYZED_EVENT, loadStats);
    return () => window.removeEventListener(FILE_ANALYZED_EVENT, loadStats);
  }, []);

  if (blocks.length === 0 && analyzedFiles === null) return null;

  return (
    <div className="rounded-2xl border border-border bg-card shadow-panel p-6 space-y-3 text-sm">
      {blocks.map((block, i) => {
        switch (block.type) {
          case "h1":
            return (
              <h1 key={i} className="text-lg font-semibold text-foreground">
                {renderInline(block.content || "")}
              </h1>
            );
          case "h2":
            return (
              <h2 key={i} className="text-base font-semibold mt-4 mb-1 border-b border-border pb-1 text-foreground">
                {renderInline(block.content || "")}
              </h2>
            );
          case "h3":
            return (
              <h3 key={i} className="text-sm font-semibold text-foreground">
                {renderInline(block.content || "")}
              </h3>
            );
          case "p":
            return (
              <p key={i} className="text-muted-foreground leading-relaxed">
                {renderInline(block.content || "")}
              </p>
            );
          case "ul":
            return (
              <ul key={i} className="space-y-1 pl-4">
                {block.children?.map((li, j) => (
                  <li key={j} className="text-muted-foreground list-disc">
                    {renderInline(li.content || "")}
                  </li>
                ))}
              </ul>
            );
          default:
            return null;
        }
      })}
      {analyzedFiles !== null && (
        <p className="text-xs text-muted-foreground border-t border-border pt-2">
          自上线以来，本站已累计分析{" "}
          <span className="text-base font-bold text-accent-foreground">{analyzedFiles.toLocaleString()}</span>{" "}
          个文件
        </p>
      )}
    </div>
  );
}
