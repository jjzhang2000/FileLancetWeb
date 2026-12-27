import { useT } from "@/i18n";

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
  const t = useT();
  // 检测结果可能是 ASCII 等未预置的编码，动态补入选项，避免下拉框显示错位
  const detected = detectedEncoding.toLowerCase();
  const options =
    detected && !ENCODINGS.includes(detected)
      ? [...ENCODINGS, detected]
      : ENCODINGS;

  return (
    <div className="flex shrink-0 items-center gap-1.5 text-xs">
      <span className="hidden sm:inline whitespace-nowrap text-xs text-muted-foreground">
        {t("encoding.label")}
      </span>
      <select
        className="min-w-0 max-w-[11rem] px-1.5 py-0.5 border border-border rounded-md bg-secondary text-xs"
        value={currentEncoding.toLowerCase()}
        onChange={(e) => onEncodingChange(e.target.value)}
        title={t("encoding.current", currentEncoding.toLowerCase())}
      >
        {options.map((enc) => (
          <option key={enc} value={enc}>
            {enc}
            {enc === detected ? t("encoding.detected") : ""}
          </option>
        ))}
      </select>
    </div>
  );
}
