import { useMemo, useState } from "react";
import { Copy, Check, ChevronDown, ChevronRight } from "lucide-react";
import type { ExifEntry, FileInfo } from "@/types";

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024)
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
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
        <Check className="size-3 text-emerald-400" />
      ) : (
        <Copy className="size-3 text-muted-foreground" />
      )}
    </button>
  );
}

/** 属性表格：所有标签列统一按最宽标签自适应 */
function PropTable({ items }: { items: { label: string; value: React.ReactNode }[] }) {
  return (
    <table className="text-xs">
      <tbody>
        {items.map((item, i) => (
          <tr key={i}>
            <td className="text-muted-foreground whitespace-nowrap pr-3 py-0.5 align-baseline">
              {item.label}
            </td>
            <td className="break-all py-0.5 align-baseline">{item.value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

interface PropSection {
  name: string;
  items: { label: string; value: React.ReactNode }[];
}

interface FileMetaInfoProps {
  info: FileInfo;
  lines?: number;
  chars?: number;
  exifEntries?: ExifEntry[];
}

export function FileMetaInfo({ info, lines, chars, exifEntries }: FileMetaInfoProps) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  const sections = useMemo<PropSection[]>(() => {
    const result: PropSection[] = [];

    // 基础属性
    const baseItems: PropSection["items"] = [
      { label: "文件名", value: info.filename },
      { label: "大小", value: formatSize(info.size) },
      { label: "MIME", value: info.mime_type || "—" },
      {
        label: "内容检测",
        value: info.mime_type_detected || "无法识别",
      },
      ...(info.mime_mismatch
        ? [
            {
              label: "类型告警",
              value: (
                <span className="text-amber-300">
                  扩展名与内容不符
                </span>
              ),
            },
          ]
        : []),
      {
        label: "MD5",
        value: (
          <>
            <span className="font-mono text-xs">{info.md5 || "—"}</span>
            <CopyButton value={info.md5} />
          </>
        ),
      },
      {
        label: "SHA256",
        value: (
          <>
            <span className="font-mono text-xs">{info.sha256 || "—"}</span>
            <CopyButton value={info.sha256} />
          </>
        ),
      },
    ];
    if (lines !== undefined) {
      baseItems.push({ label: "行数", value: lines.toLocaleString() });
    }
    if (chars !== undefined) {
      baseItems.push({ label: "字符数", value: chars.toLocaleString() });
    }
    result.push({ name: "基础属性", items: baseItems });

    // EXIF 分组
    if (exifEntries && exifEntries.length > 0) {
      const groups = exifEntries.reduce<Record<string, ExifEntry[]>>((acc, e) => {
        if (!acc[e.ifd]) acc[e.ifd] = [];
        acc[e.ifd].push(e);
        return acc;
      }, {});

      const order = ["Image", "Exif", "GPS", "Interop"];
      for (const ifd of order) {
        const entries = groups[ifd];
        if (entries) {
          result.push({
            name: `${ifd} 属性`,
            items: entries.map((e) => ({
              label: e.tag_name,
              value: e.value,
            })),
          });
        }
      }
      // 其余未分类的 IFD
      for (const [ifd, entries] of Object.entries(groups)) {
        if (!order.includes(ifd)) {
          result.push({
            name: `${ifd} 属性`,
            items: entries.map((e) => ({
              label: e.tag_name,
              value: e.value,
            })),
          });
        }
      }
    }

    return result;
  }, [info, lines, chars, exifEntries]);

  const toggle = (name: string) =>
    setCollapsed((prev) => ({ ...prev, [name]: !prev[name] }));

  return (
    <div className="border border-border rounded-2xl bg-card shadow-panel p-4 max-h-[50vh] overflow-y-auto">
      {sections.map((section) => {
        const isCollapsed = collapsed[section.name] ?? false;
        return (
          <div key={section.name} className="mb-2">
            <button
              className="flex items-center gap-1 w-full text-left hover:text-foreground text-muted-foreground transition-colors py-0.5"
              onClick={() => toggle(section.name)}
            >
              {isCollapsed ? (
                <ChevronRight className="size-3.5 shrink-0" />
              ) : (
                <ChevronDown className="size-3.5 shrink-0" />
              )}
              <span className="text-xs font-medium">{section.name}</span>
            </button>
            {!isCollapsed && (
              <div className="ml-4 mt-0.5">
                <PropTable items={section.items} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
