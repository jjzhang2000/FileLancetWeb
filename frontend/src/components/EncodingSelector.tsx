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
  // 检测结果可能是 ASCII 等未预置的编码，动态补入选项，避免下拉框显示错位
  const detected = detectedEncoding.toLowerCase();
  const options =
    detected && !ENCODINGS.includes(detected)
      ? [...ENCODINGS, detected]
      : ENCODINGS;

  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="text-muted-foreground whitespace-nowrap">编码:</span>
      <select
        className="px-2 py-1 border border-border rounded-md bg-secondary text-sm"
        value={currentEncoding.toLowerCase()}
        onChange={(e) => onEncodingChange(e.target.value)}
      >
        {options.map((enc) => (
          <option key={enc} value={enc}>
            {enc}
            {enc === detected ? " (检测)" : ""}
          </option>
        ))}
      </select>
    </div>
  );
}
