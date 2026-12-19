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

interface PropCategory {
  key: string;
  title: string;
  items: PropItem[];
}

/** IFD 分组顺序；Image 是图片自身属性，Exif 及之后是拍摄参数与扩展信息 */
const EXIF_IFD_ORDER = ["Image", "Exif", "GPS", "Interop"];

/** IFD 名 → 类别标题：Image/Exif 用约定名，其余沿用「XX 属性」 */
function ifdTitle(ifd: string): string {
  if (ifd === "Image") return "图片属性";
  if (ifd === "Exif") return "EXIF";
  return `${ifd} 属性`;
}

/** 一个属性类别：标题 + 属性表；可折叠的类别标题带展开箭头 */
function Category({
  title,
  items,
  collapsed = false,
  onToggle,
}: {
  title: string;
  items: PropItem[];
  collapsed?: boolean;
  onToggle?: () => void;
}) {
  return (
    <div className="py-2 first:pt-0 last:pb-0">
      <button
        className="flex items-center gap-1 w-full text-left text-foreground py-0.5"
        onClick={onToggle}
      >
        {collapsed ? (
          <ChevronRight className="size-3.5 shrink-0" />
        ) : (
          <ChevronDown className="size-3.5 shrink-0" />
        )}
        <span className="text-xs font-medium">{title}</span>
      </button>
      {!collapsed && (
        <div className="mt-0.5">
          <PropTable items={items} />
        </div>
      )}
    </div>
  );
}

interface FilePropsProps {
  info: FileInfo;
  lines?: number;
  chars?: number;
  exifEntries?: ExifEntry[];
}

/** 属性区：拖拽框右栏内的单列分类属性，按 基础 → 图片 → EXIF → 其他 排列 */
export function FileProps({
  info,
  lines,
  chars,
  exifEntries = [],
}: FilePropsProps) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  const baseItems = useMemo<PropItem[]>(() => {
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

  /** EXIF 按 IFD 分组，各自成为一个类别；无数据的 IFD 不出现 */
  const exifCategories = useMemo<PropCategory[]>(() => {
    const groups = exifEntries.reduce<Record<string, ExifEntry[]>>((acc, e) => {
      if (!acc[e.ifd]) acc[e.ifd] = [];
      acc[e.ifd].push(e);
      return acc;
    }, {});

    const build = (ifd: string): PropCategory => ({
      key: `ifd-${ifd}`,
      title: ifdTitle(ifd),
      items: groups[ifd].map((e) => ({ label: e.tag_name, value: e.value })),
    });

    const result: PropCategory[] = [];
    for (const ifd of EXIF_IFD_ORDER) {
      if (groups[ifd]) result.push(build(ifd));
    }
    // 其余未分类的 IFD
    for (const ifd of Object.keys(groups)) {
      if (!EXIF_IFD_ORDER.includes(ifd)) result.push(build(ifd));
    }
    return result;
  }, [exifEntries]);

  const categories: PropCategory[] = [
    { key: "base", title: "基础属性", items: baseItems },
    ...exifCategories,
  ];

  const toggle = (key: string) =>
    setCollapsed((prev) => ({ ...prev, [key]: !prev[key] }));

  return (
    <div className="flex flex-col">
      {categories.map((category) => (
        <Category
          key={category.key}
          title={category.title}
          items={category.items}
          collapsed={collapsed[category.key] ?? false}
          onToggle={() => toggle(category.key)}
        />
      ))}
    </div>
  );
}
