import { useMemo, useState, type ReactNode } from "react";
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

interface PropItem {
  label: string;
  value: ReactNode;
}

/** 属性名 / 属性值两列，标签列按最宽标签自适应 */
function PropTable({ items }: { items: PropItem[] }) {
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

interface FileBasePropsProps {
  info: FileInfo;
  lines?: number;
  chars?: number;
}

/** 基础属性：无标题行，直接嵌入拖拽框右侧 */
export function FileBaseProps({ info, lines, chars }: FileBasePropsProps) {
  const items = useMemo<PropItem[]>(() => {
    const result: PropItem[] = [
      { label: "文件名", value: info.filename },
      { label: "大小", value: formatSize(info.size) },
      { label: "MIME", value: info.mime_type || "—" },
      { label: "内容检测", value: info.mime_type_detected || "无法识别" },
      ...(info.mime_mismatch
        ? [
            {
              label: "类型告警",
              value: <span className="text-amber-300">扩展名与内容不符</span>,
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
      result.push({ label: "行数", value: lines.toLocaleString() });
    }
    if (chars !== undefined) {
      result.push({ label: "字符数", value: chars.toLocaleString() });
    }
    return result;
  }, [info, lines, chars]);

  return <PropTable items={items} />;
}

interface PropSection {
  name: string;
  items: PropItem[];
}

/** EXIF 属性：按 IFD 分组，可折叠 */
export function FileExifProps({ exifEntries }: { exifEntries: ExifEntry[] }) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  const sections = useMemo<PropSection[]>(() => {
    const groups = exifEntries.reduce<Record<string, ExifEntry[]>>((acc, e) => {
      if (!acc[e.ifd]) acc[e.ifd] = [];
      acc[e.ifd].push(e);
      return acc;
    }, {});

    const order = ["Image", "Exif", "GPS", "Interop"];
    const result: PropSection[] = [];
    for (const ifd of order) {
      const entries = groups[ifd];
      if (entries) {
        result.push({
          name: `${ifd} 属性`,
          items: entries.map((e) => ({ label: e.tag_name, value: e.value })),
        });
      }
    }
    // 其余未分类的 IFD
    for (const [ifd, entries] of Object.entries(groups)) {
      if (!order.includes(ifd)) {
        result.push({
          name: `${ifd} 属性`,
          items: entries.map((e) => ({ label: e.tag_name, value: e.value })),
        });
      }
    }
    return result;
  }, [exifEntries]);

  const toggle = (name: string) =>
    setCollapsed((prev) => ({ ...prev, [name]: !prev[name] }));

  if (sections.length === 0) return null;

  return (
    <div className="border border-border rounded-2xl bg-card shadow-panel p-4 max-h-[50vh] overflow-y-auto">
      {sections.map((section) => {
        const isCollapsed = collapsed[section.name] ?? false;
        return (
          <div key={section.name} className="mb-2 last:mb-0">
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
