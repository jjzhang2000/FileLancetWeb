import type { FileInfo } from "@/types";

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024)
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

interface FileMetaInfoProps {
  info: FileInfo;
}

export function FileMetaInfo({ info }: FileMetaInfoProps) {
  return (
    <div className="border rounded-lg p-4 grid grid-cols-2 md:grid-cols-5 gap-3 text-sm">
      <div>
        <span className="text-muted-foreground">文件名</span>
        <p className="font-medium truncate" title={info.filename}>
          {info.filename}
        </p>
      </div>
      <div>
        <span className="text-muted-foreground">大小</span>
        <p className="font-medium">{formatSize(info.size)}</p>
      </div>
      <div>
        <span className="text-muted-foreground">MIME</span>
        <p className="font-medium truncate" title={info.mime_type}>
          {info.mime_type || "—"}
        </p>
      </div>
      <div>
        <span className="text-muted-foreground">MD5</span>
        <p className="font-medium font-mono text-xs truncate" title={info.md5}>
          {info.md5 || "—"}
        </p>
      </div>
      <div>
        <span className="text-muted-foreground">SHA256</span>
        <p
          className="font-medium font-mono text-xs truncate"
          title={info.sha256}
        >
          {info.sha256 || "—"}
        </p>
      </div>
    </div>
  );
}
