import { Fragment, useMemo, useRef, useState, type ReactNode } from "react";
import { Copy, Check, ChevronDown, ChevronRight } from "lucide-react";
import type { ExifDetail, ExifDetailNode, ExifEntry, FileInfo } from "@/types";
import { useLocale } from "@/i18n";
import type { MessageKey } from "@/i18n/zh";

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024)
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

function CopyButton({ value }: { value: string }) {
  const { t } = useLocale();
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
      title={t("props.copy")}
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
  /** 大段字节属性（XMP / ICC / MakerNote）的展开详情 */
  detail?: ExifDetail;
}

/** 展开树的一行：有子节点时可继续展开，缩进逐层累加 */
function DetailNode({ node, depth }: { node: ExifDetailNode; depth: number }) {
  const { t, pick } = useLocale();
  const children = node.children ?? [];
  const hasChildren = children.length > 0;
  // 默认展开前几层（XMP 的属性、ICC 的 tag 列表），更深的按需点开
  const [open, setOpen] = useState(depth < 3);

  return (
    <div className="min-w-0">
      <div
        className="flex min-w-0 items-baseline gap-1"
        style={{ paddingLeft: depth * 12 }}
      >
        {hasChildren ? (
          <button
            type="button"
            onClick={() => setOpen((prev) => !prev)}
            className="shrink-0 self-start mt-0.5 rounded p-0.5 hover:bg-muted"
            title={open ? t("props.collapse") : t("props.expand")}
          >
            {open ? (
              <ChevronDown className="size-3" />
            ) : (
              <ChevronRight className="size-3" />
            )}
          </button>
        ) : (
          <span className="size-3 shrink-0" />
        )}
        <span className="break-all text-muted-foreground">
          {pick(node.label, node.label_en)}
        </span>
        {node.value && (
          <span className="min-w-0 break-all text-foreground/90">
            {pick(node.value, node.value_en)}
          </span>
        )}
      </div>
      {hasChildren && open && (
        <div className="min-w-0">
          {children.map((child, i) => (
            <DetailNode key={i} node={child} depth={depth + 1} />
          ))}
        </div>
      )}
    </div>
  );
}

/** 属性展开面板：可选提示 + 节点树；ICC 走两列表格，其余保持缩进树 */
function DetailPanel({ detail }: { detail: ExifDetail }) {
  const { pick } = useLocale();
  return (
    <div className="mb-1 flex min-w-0 flex-col gap-1 rounded-md border border-border/60 bg-muted/30 px-2 py-1.5">
      {detail.note && (
        <span className="break-all text-[11px] text-amber-300">
          {pick(detail.note, detail.note_en)}
        </span>
      )}
      {detail.kind === "icc" ? (
        <IccTable nodes={detail.nodes} />
      ) : (
        <div className="flex min-w-0 flex-col gap-0.5">
          {detail.nodes.map((node, i) => (
            <DetailNode key={i} node={node} depth={0} />
          ))}
        </div>
      )}
    </div>
  );
}

/** ICC：名称列右对齐、值列左对齐，跨行对齐 */
function IccTable({ nodes }: { nodes: ExifDetailNode[] }) {
  const { pick } = useLocale();
  return (
    <div className="grid grid-cols-[max-content_minmax(0,1fr)] items-baseline gap-x-3 gap-y-0.5">
      {nodes.map((node, i) => (
        <Fragment key={i}>
          <span className="break-all text-right text-muted-foreground">
            {pick(node.label, node.label_en)}
          </span>
          <span className="min-w-0 break-all text-left text-foreground/90">
            {pick(node.value, node.value_en)}
          </span>
        </Fragment>
      ))}
    </div>
  );
}

/** 一行属性：可展开时值列只显示字节数，行末右对齐「解析」开关 */
function PropRow({
  item,
  onToggle,
}: {
  item: PropItem;
  onToggle?: (open: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const { t } = useLocale();
  const detail = item.detail;
  const toggle = () => {
    const next = !open;
    setOpen(next);
    onToggle?.(next);
  };

  return (
    <>
      <tr>
        <td className="text-muted-foreground whitespace-nowrap pr-3 py-0.5 align-baseline">
          {item.label}
        </td>
        <td className="py-0.5 align-baseline">
          {detail ? (
            <div className="flex min-w-0 items-baseline gap-2">
              <span className="break-all">{item.value}</span>
              <button
                type="button"
                onClick={toggle}
                className="ml-auto inline-flex shrink-0 items-center gap-0.5 rounded px-1 py-0.5 text-[11px] text-muted-foreground hover:bg-muted hover:text-foreground"
                title={open ? t("props.collapseDetail") : t("props.expandDetail")}
              >
                {t("props.analyze")}
                {open ? (
                  <ChevronDown className="size-3" />
                ) : (
                  <ChevronRight className="size-3" />
                )}
              </button>
            </div>
          ) : (
            <span className="break-all">{item.value}</span>
          )}
        </td>
      </tr>
      {detail && open && (
        <tr>
          <td colSpan={2} className="pt-0.5 pb-2">
            <DetailPanel detail={detail} />
          </td>
        </tr>
      )}
    </>
  );
}

/** 属性名 / 属性值两列，标签列按最宽标签自适应 */
function PropTable({
  items,
  onDetailToggle,
}: {
  items: PropItem[];
  onDetailToggle?: (open: boolean) => void;
}) {
  return (
    <table className="w-full text-xs">
      <tbody>
        {items.map((item, i) => (
          <Fragment key={i}>
            <PropRow item={item} onToggle={onDetailToggle} />
          </Fragment>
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
function ifdTitle(ifd: string, t: (key: MessageKey, ...params: (string | number)[]) => string): string {
  if (ifd === "Image") return t("props.categoryImage");
  if (ifd === "Exif") return t("props.categoryExif");
  return t("props.categoryOther", ifd);
}

/** 一个属性类别：标题 + 属性表；可折叠的类别标题带展开箭头 */
function Category({
  title,
  items,
  collapsed = false,
  onToggle,
  onDetailToggle,
}: {
  title: string;
  items: PropItem[];
  collapsed?: boolean;
  onToggle?: () => void;
  onDetailToggle?: (open: boolean) => void;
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
          <PropTable items={items} onDetailToggle={onDetailToggle} />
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
  const { t, pick, formatNumber } = useLocale();

  const baseItems = useMemo<PropItem[]>(() => {
    const result: PropItem[] = [
      { label: t("props.filename"), value: info.filename },
      { label: t("props.size"), value: formatSize(info.size) },
      { label: t("props.mime"), value: info.mime_type || "—" },
      {
        label: t("props.detected"),
        value: info.mime_type_detected || t("props.unknown"),
      },
      ...(info.mime_mismatch
        ? [
            {
              label: t("props.mismatchLabel"),
              value: (
                <span className="text-amber-300">{t("props.mismatchValue")}</span>
              ),
            },
          ]
        : []),
      {
        label: t("props.md5"),
        value: (
          <>
            <span className="font-mono text-xs">{info.md5 || "—"}</span>
            <CopyButton value={info.md5} />
          </>
        ),
      },
      {
        label: t("props.sha256"),
        value: (
          <>
            <span className="font-mono text-xs">{info.sha256 || "—"}</span>
            <CopyButton value={info.sha256} />
          </>
        ),
      },
    ];
    if (lines !== undefined) {
      result.push({ label: t("props.lines"), value: formatNumber(lines) });
    }
    if (chars !== undefined) {
      result.push({ label: t("props.chars"), value: formatNumber(chars) });
    }
    return result;
  }, [info, lines, chars, t, formatNumber]);

  /** EXIF 按 IFD 分组，各自成为一个类别；无数据的 IFD 不出现 */
  const exifCategories = useMemo<PropCategory[]>(() => {
    const groups = exifEntries.reduce<Record<string, ExifEntry[]>>((acc, e) => {
      if (!acc[e.ifd]) acc[e.ifd] = [];
      acc[e.ifd].push(e);
      return acc;
    }, {});

    const build = (ifd: string): PropCategory => ({
      key: `ifd-${ifd}`,
      title: ifdTitle(ifd, t),
      items: groups[ifd].map((e) => ({
        label: e.tag_name,
        value: pick(e.value, e.value_en),
        detail: e.detail ?? undefined,
      })),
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
  }, [exifEntries, t, pick]);

  const categories: PropCategory[] = [
    { key: "base", title: t("props.categoryBase"), items: baseItems },
    ...exifCategories,
  ];

  const toggle = (key: string) => {
    // 折叠类别会卸载其中的展开状态，同步解除高度锁定，避免留下空白
    openDetails.current = 0;
    setFrozenHeight(null);
    setCollapsed((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  // 展开解析详情时锁住属性区高度：内容改为内部滚动，拖拽框及下方区域都不跳动
  const rootRef = useRef<HTMLDivElement>(null);
  const openDetails = useRef(0);
  const [frozenHeight, setFrozenHeight] = useState<number | null>(null);
  const handleDetailToggle = (opened: boolean) => {
    openDetails.current = Math.max(0, openDetails.current + (opened ? 1 : -1));
    if (opened && openDetails.current === 1) {
      const height = rootRef.current?.getBoundingClientRect().height;
      if (height) setFrozenHeight(height);
    } else if (openDetails.current === 0) {
      setFrozenHeight(null);
    }
  };

  return (
    <div
      ref={rootRef}
      className="flex flex-col overflow-y-auto"
      style={frozenHeight === null ? undefined : { height: frozenHeight }}
    >
      {categories.map((category) => (
        <Category
          key={category.key}
          title={category.title}
          items={category.items}
          collapsed={collapsed[category.key] ?? false}
          onToggle={() => toggle(category.key)}
          onDetailToggle={handleDetailToggle}
        />
      ))}
    </div>
  );
}
