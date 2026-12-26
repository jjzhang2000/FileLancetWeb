interface HexDumpRowsProps {
  /** 后端统一格式化的 hexdump 文本；未加载时为 null */
  dump: string | null;
  /** 固定行数：不足用不换行空格补齐，保证加载态与数据态等高 */
  rows: number;
}

/** Hex 行渲染：Hex 视图与节点框共用的等宽行 + 占位行 */
export function HexDumpRows({ dump, rows }: HexDumpRowsProps) {
  const lines = dump ? dump.split("\n") : [];
  return (
    <>
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          className="whitespace-pre py-0.5 pl-1.5 pr-4 hover:bg-muted/30"
        >
          {lines[index] ?? "\u00A0"}
        </div>
      ))}
    </>
  );
}
