import { useState } from "react";
import { Copy, Check } from "lucide-react";
import type { FileInfo } from "@/types";

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024)
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

function Row({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex gap-3 py-1">
      <span className="text-muted-foreground text-right w-16 shrink-0 text-sm">
        {label}
      </span>
      <span className="text-sm truncate">{children}</span>
    </div>
  );
}

function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(value);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  if (!value || value === "—") return null;

  return (
    <button
      onClick={handleCopy}
      className="ml-1 p-0.5 rounded hover:bg-muted transition-colors shrink-0"
      title="复制"
    >
      {copied ? (
        <Check className="size-3 text-green-500" />
      ) : (
        <Copy className="size-3 text-muted-foreground" />
      )}
    </button>
  );
}

interface FileMetaInfoProps {
  info: FileInfo;
  lines?: number;
  chars?: number;
}

export function FileMetaInfo({ info, lines, chars }: FileMetaInfoProps) {
  const hasFormatProps = lines !== undefined || chars !== undefined;

  return (
    <div className="border rounded-lg p-3">
      <div className="space-y-0.5">
        <Row label="文件名">{info.filename}</Row>
        <Row label="大小">{formatSize(info.size)}</Row>
        <Row label="MIME">{info.mime_type || "—"}</Row>
        <Row label="MD5">
          <span className="font-mono text-xs">{info.md5 || "—"}</span>
          <CopyButton value={info.md5} />
        </Row>
        <Row label="SHA256">
          <span className="font-mono text-xs">{info.sha256 || "—"}</span>
          <CopyButton value={info.sha256} />
        </Row>
      </div>
      {hasFormatProps && (
        <>
          <div className="my-3" />
          <div className="space-y-0.5">
            {lines !== undefined && (
              <Row label="行数">{lines.toLocaleString()}</Row>
            )}
            {chars !== undefined && (
              <Row label="字符数">{chars.toLocaleString()}</Row>
            )}
          </div>
        </>
      )}
    </div>
  );
}
