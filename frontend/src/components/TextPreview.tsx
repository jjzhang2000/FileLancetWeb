interface TextPreviewProps {
  content: string;
  highlights?: {
    line: number;
    col: number;
    text: string;
  }[];
  activeIndex?: number;
}

export function TextPreview({
  content,
  highlights,
  activeIndex,
}: TextPreviewProps) {
  if (!content) {
    return (
      <div className="text-sm text-muted-foreground text-center p-8">
        暂无文本内容
      </div>
    );
  }

  const lines = content.split("\n");

  // 构建高亮行索引: { [lineNumber]: [{ col, text }] }
  const highlightMap: Record<number, { col: number; text: string; idx: number }[]> =
    {};
  highlights?.forEach((h, idx) => {
    if (!highlightMap[h.line]) highlightMap[h.line] = [];
    highlightMap[h.line].push({ col: h.col, text: h.text, idx });
  });

  return (
    <div className="border border-border rounded-2xl bg-card shadow-panel overflow-hidden">
      <div className="font-mono text-sm overflow-auto h-[400px]">
        <table className="w-full border-collapse">
          <tbody>
            {lines.map((line, i) => {
              const lineNo = i + 1;
              const lineHighlights = highlightMap[lineNo] || [];
              return (
                <tr
                  key={lineNo}
                  className="hover:bg-muted/30"
                >
                  <td className="text-right text-faint select-none px-2 py-0.5 border-r align-top w-12 whitespace-nowrap bg-muted/40">
                    {lineNo}
                  </td>
                  <td className="px-3 py-0.5 whitespace-pre-wrap break-all align-top">
                    {renderLineWithHighlights(
                      line,
                      lineHighlights,
                      activeIndex
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function renderLineWithHighlights(
  line: string,
  highlights: { col: number; text: string; idx: number }[],
  activeIndex?: number
) {
  if (highlights.length === 0) return line;

  // 按 col 排序
  const sorted = [...highlights].sort((a, b) => a.col - b.col);

  const elements: React.ReactNode[] = [];
  let lastIndex = 0;

  sorted.forEach((h) => {
    const start = h.col - 1; // col 从 1 开始
    if (start > lastIndex) {
      elements.push(line.slice(lastIndex, start));
    }
    const isActive = activeIndex !== undefined && h.idx === activeIndex;
    elements.push(
      <mark
        key={h.idx}
        className={`rounded-sm ${
          isActive ? "bg-primary text-primary-foreground" : "bg-accent text-accent-foreground"
        }`}
      >
        {line.slice(start, start + h.text.length)}
      </mark>
    );
    lastIndex = start + h.text.length;
  });

  if (lastIndex < line.length) {
    elements.push(line.slice(lastIndex));
  }

  return elements.length > 0 ? elements : line;
}
