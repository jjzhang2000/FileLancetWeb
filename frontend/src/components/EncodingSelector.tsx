interface EncodingSelectorProps {
  detectedEncoding: string;
  currentEncoding: string;
  onEncodingChange: (encoding: string) => void;
}

const ENCODINGS = [
  "utf-8",
  "utf-16",
  "gbk",
  "gb2312",
  "gb18030",
  "big5",
  "shift_jis",
  "euc_jp",
  "euc_kr",
  "latin-1",
  "windows-1252",
];

export function EncodingSelector({
  detectedEncoding,
  currentEncoding,
  onEncodingChange,
}: EncodingSelectorProps) {
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="text-muted-foreground whitespace-nowrap">编码:</span>
      <select
        className="px-2 py-1 border border-border rounded-md bg-secondary text-sm"
        value={currentEncoding}
        onChange={(e) => onEncodingChange(e.target.value)}
      >
        {ENCODINGS.map((enc) => (
          <option key={enc} value={enc}>
            {enc}
            {enc === detectedEncoding ? " (检测)" : ""}
          </option>
        ))}
      </select>
    </div>
  );
}
