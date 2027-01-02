import { useCallback, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { StructureQuery } from "@/services/api";
import type { DataNodeTarget, FileStructure, StructureNode } from "@/types";
import { formatOffset, formatSize } from "@/lib/format";
import { useLocale } from "@/i18n";
import type { MessageKey } from "@/i18n/zh";

interface LazyStructureTreeProps {
  structure: FileStructure;
  /** 按节点路径 / 分页 / 取值加载：结构框用文件结构接口，节点框用解压结构接口 */
  load: (query: StructureQuery) => Promise<FileStructure>;
  /** 数据类节点点击：在结构框下方打开节点框（不传则该树里的数据节点不可点） */
  onDataNodeClick?: (node: DataNodeTarget) => void;
  /** 当前打开的节点路径：行高亮，同时用于「再次点击收起」的判定 */
  activeDataPath?: string;
}

/** 节点上由惰性适配器附带的结构信息（JSON 为 json_*，其余格式为 tree_*） */
interface LazyNodeExtra {
  json_path?: string;
  json_type?: string;
  json_container?: boolean;
  json_has_children?: boolean;
  json_truncated?: boolean;
  tree_path?: string;
  tree_type?: string;
  tree_container?: boolean;
  tree_has_children?: boolean;
  tree_truncated?: boolean;
  /** 数据类节点标记：字节内容由节点框按需读取 */
  tree_data?: Record<string, unknown>;
}

interface NodeMeta {
  path: string;
  type: string;
  container: boolean;
  hasChildren: boolean;
  truncated: boolean;
  isData: boolean;
}

interface ChildPage {
  hasMore: boolean;
  nextOffset: number;
}

/** 每层缩进，最多累计到 INDENT_MAX_DEPTH 层，更深不再增加，避免撑破宽度 */
const INDENT_STEP = 12;
const INDENT_MAX_DEPTH = 8;

/** 节点类型 → 文案键；未收录的类型（如 JSON 的数值类型）原样展示 */
const TYPE_LABEL_KEYS: Record<string, MessageKey> = {
  element: "tree.type.element",
  attribute: "tree.type.attribute",
  text: "tree.type.text",
  comment: "tree.type.comment",
  doctype: "tree.type.doctype",
  "processing-instruction": "tree.type.processing-instruction",
  cdata: "tree.type.cdata",
  bom: "tree.type.bom",
  rule: "tree.type.rule",
  "at-rule": "tree.type.at-rule",
  declaration: "tree.type.declaration",
  stylesheet: "tree.type.stylesheet",
  segment: "tree.type.segment",
  table: "tree.type.table",
  header: "tree.type.header",
  tiff: "tree.type.tiff",
  cr2: "tree.type.cr2",
  crw: "tree.type.crw",
  dng: "tree.type.dng",
  arw: "tree.type.arw",
  nef: "tree.type.nef",
  raf: "tree.type.raf",
  ifd: "tree.type.ifd",
  entry: "tree.type.entry",
  data: "tree.type.data",
  strip: "tree.type.strip",
  tile: "tree.type.tile",
  signature: "tree.type.signature",
  chunk: "tree.type.chunk",
  field: "tree.type.field",
  color: "tree.type.color",
  crc: "tree.type.crc",
  screen: "tree.type.screen",
  palette: "tree.type.palette",
  image: "tree.type.image",
  "image-data": "tree.type.image-data",
  bmp: "tree.type.bmp",
  dib: "tree.type.dib",
  "bit-masks": "tree.type.bit-masks",
  "pixel-data": "tree.type.pixel-data",
  trailing: "tree.type.trailing",
  psd: "tree.type.psd",
  psb: "tree.type.psb",
  "color-mode-data": "tree.type.color-mode-data",
  "image-resources": "tree.type.image-resources",
  resource: "tree.type.resource",
  "layer-mask": "tree.type.layer-mask",
  "layer-info": "tree.type.layer-info",
  layer: "tree.type.layer",
  channel: "tree.type.channel",
  "global-mask": "tree.type.global-mask",
  "additional-info": "tree.type.additional-info",
  subblock: "tree.type.subblock",
  extension: "tree.type.extension",
  application: "tree.type.application",
  trailer: "tree.type.trailer",
  zip: "tree.type.zip",
  "central-directory": "tree.type.central-directory",
  record: "tree.type.record",
  folder: "tree.type.folder",
  "local-header": "tree.type.local-header",
  extra: "tree.type.extra",
  epub: "tree.type.epub",
  container: "tree.type.container",
  rootfile: "tree.type.rootfile",
  metadata: "tree.type.metadata",
  manifest: "tree.type.manifest",
  spine: "tree.type.spine",
  guide: "tree.type.guide",
  toc: "tree.type.toc",
  chapter: "tree.type.chapter",
  item: "tree.type.item",
  itemref: "tree.type.itemref",
  reference: "tree.type.reference",
  pdf: "tree.type.pdf",
  xref: "tree.type.xref",
  "xref-row": "tree.type.xref-row",
  object: "tree.type.object",
  objstm: "tree.type.objstm",
  pages: "tree.type.pages",
  page: "tree.type.page",
  encryption: "tree.type.encryption",
  eof: "tree.type.eof",
  ai: "tree.type.ai",
  "ai-private": "tree.type.ai-private",
  dsc: "tree.type.dsc",
  "dsc-comment": "tree.type.dsc-comment",
  "ps-pages": "tree.type.ps-pages",
  cdr: "tree.type.cdr",
};

function indentFor(depth: number): number {
  return Math.min(depth, INDENT_MAX_DEPTH) * INDENT_STEP;
}

function nodeMeta(node: StructureNode): NodeMeta {
  const extra = (node.extra ?? {}) as LazyNodeExtra;
  const type = extra.tree_type ?? extra.json_type ?? node.name;
  return {
    path: extra.tree_path ?? extra.json_path ?? "",
    type,
    container: Boolean(extra.tree_container ?? extra.json_container),
    hasChildren: Boolean(
      extra.tree_has_children ?? extra.json_has_children
    ),
    truncated: Boolean(extra.tree_truncated ?? extra.json_truncated),
    isData: extra.tree_data !== undefined,
  };
}

/**
 * 惰性结构树：JSON / XML / HTML / CSS / JPEG / TIFF / PNG / GIF / BMP / PSD /
 * AI / CDR / ZIP / EPUB / PDF / RAW（CR2 / CRW / DNG / ARW / NEF / RAF）共用。
 * 每次只请求一层直接子项，展开与「加载更多」按需拉取，长值点开才取全文；
 * 数据类节点只显示偏移与大小，点击后在结构框下方的节点框里按需查看
 * Hex / 预览 / 解压结构。
 */
export function LazyStructureTree({
  structure,
  load,
  onDataNodeClick,
  activeDataPath,
}: LazyStructureTreeProps) {
  const { t, pick } = useLocale();
  /** 类型展示名：已收录的类型走字典，其余（如 JSON 数值类型）原样展示 */
  const typeLabel = (type: string): string => {
    const key = TYPE_LABEL_KEYS[type];
    return key ? t(key) : type;
  };
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  // 各节点已加载的子项（根节点额外页也记在 "" 下）
  const [appended, setAppended] = useState<Record<string, StructureNode[]>>({});
  const [paging, setPaging] = useState<Record<string, ChildPage>>({
    "": {
      hasMore: structure.has_more ?? false,
      nextOffset: structure.next_offset ?? 0,
    },
  });
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [values, setValues] = useState<
    Record<string, { text: string; truncated: boolean }>
  >({});

  const loadChildren = useCallback(
    async (path: string, offset: number) => {
      setLoading((prev) => ({ ...prev, [path]: true }));
      try {
        const result = await load({ path, offset });
        const nodes = result.root.children;
        setAppended((prev) => ({
          ...prev,
          [path]: offset === 0 ? nodes : [...(prev[path] ?? []), ...nodes],
        }));
        setPaging((prev) => ({
          ...prev,
          [path]: {
            hasMore: result.has_more ?? false,
            nextOffset: result.next_offset ?? offset + nodes.length,
          },
        }));
      } catch {
        setPaging((prev) => ({
          ...prev,
          [path]: { hasMore: false, nextOffset: offset },
        }));
      } finally {
        setLoading((prev) => {
          const next = { ...prev };
          delete next[path];
          return next;
        });
      }
    },
    [load]
  );

  const loadValue = useCallback(
    async (path: string) => {
      setLoading((prev) => ({ ...prev, [path]: true }));
      try {
        const result = await load({ path, value: true });
        setValues((prev) => ({
          ...prev,
          [path]: {
            text: result.value ?? "",
            truncated: result.value_truncated ?? false,
          },
        }));
      } catch {
        setValues((prev) => ({
          ...prev,
          [path]: { text: t("tree.valueFailed"), truncated: false },
        }));
      } finally {
        setLoading((prev) => {
          const next = { ...prev };
          delete next[path];
          return next;
        });
      }
    },
    [load, t]
  );

  const toggle = (node: StructureNode) => {
    const meta = nodeMeta(node);
    if (!meta.hasChildren && !meta.truncated) return;

    const willExpand = !expanded.has(meta.path);
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(meta.path)) next.delete(meta.path);
      else next.add(meta.path);
      return next;
    });
    if (!willExpand) return;
    if (meta.hasChildren && !appended[meta.path]) {
      void loadChildren(meta.path, 0);
    }
    if (!meta.container && !values[meta.path] && meta.truncated) {
      void loadValue(meta.path);
    }
  };

  const renderRows = (
    nodes: StructureNode[],
    parentPath: string,
    depth: number
  ): ReactNode => (
    <>
      {nodes.map((node) => {
        const meta = nodeMeta(node);
        // 数据类节点不再内联展开：点击后交给结构框下方的节点框
        const dataClickable = meta.isData && Boolean(onDataNodeClick);
        // 数据节点也可能带子项（如 container.xml / 目录 文档自身的 XML 子树）：
        // 点行开节点框，点箭头就地展开，两者互不抢动作
        const expandable = meta.hasChildren || (!meta.isData && meta.truncated);
        const isExpanded = expanded.has(meta.path);
        const value = values[meta.path];
        const childNodes = appended[meta.path] ?? [];
        const active = dataClickable && activeDataPath === meta.path;

        return (
          <div key={meta.path} className="min-w-0">
            <div
              className={`flex min-w-0 items-start gap-2 py-0.5 ${
                dataClickable || expandable
                  ? `cursor-pointer hover:bg-muted/50 ${
                      active ? "bg-accent/60" : ""
                    }`
                  : ""
              }`}
              onClick={() => {
                if (dataClickable) {
                  onDataNodeClick?.({
                    path: meta.path,
                    label: node.label,
                    label_en: node.label_en,
                    offset: node.offset,
                    length: node.length,
                  });
                  return;
                }
                if (expandable) toggle(node);
              }}
            >
              <div
                className="flex min-w-0 flex-1 items-start gap-1"
                style={{ paddingLeft: indentFor(depth) }}
              >
                {expandable ? (
                  <span
                    className="-m-0.5 shrink-0 cursor-pointer p-0.5"
                    title={isExpanded ? t("tree.collapse") : t("tree.expand")}
                    onClick={(event) => {
                      event.stopPropagation();
                      toggle(node);
                    }}
                  >
                    {isExpanded ? (
                      <ChevronDown className="mt-[3px] size-3" />
                    ) : (
                      <ChevronRight className="mt-[3px] size-3" />
                    )}
                  </span>
                ) : (
                  <span className="size-3 shrink-0" />
                )}
                <span
                  className="truncate text-foreground"
                  title={pick(node.label, node.label_en)}
                >
                  {pick(node.label, node.label_en)}
                </span>
              </div>
              <span className="w-[64px] shrink-0 truncate text-emerald-300">
                {typeLabel(meta.type)}
              </span>
              <span className="w-[76px] shrink-0 text-right text-muted-foreground">
                {formatOffset(node.offset)}
              </span>
              <span className="w-[56px] shrink-0 text-right text-muted-foreground">
                {formatSize(node.length)}
              </span>
              <span
                className="min-w-0 flex-[2] truncate text-muted-foreground"
                title={pick(node.description, node.description_en)}
              >
                {pick(node.description, node.description_en)}
              </span>
            </div>
            {/* 文本类节点的完整值按需加载；数据节点一律走节点框，树里不再渲染字节 */}
            {isExpanded && value && (
              <pre
                className="whitespace-pre-wrap break-all rounded bg-muted/40 px-2 py-1 text-muted-foreground"
                style={{ marginLeft: indentFor(depth) + 16 }}
              >
                {value.text}
                {value.truncated && t("tree.valueTruncated")}
              </pre>
            )}
            {isExpanded && meta.hasChildren && (
              <>{renderRows(childNodes, meta.path, depth + 1)}</>
            )}
          </div>
        );
      })}
      {loading[parentPath] && (
        <div
          className="py-0.5 text-muted-foreground"
          style={{ paddingLeft: indentFor(depth) + 16 }}
        >
          {t("tree.loading")}
        </div>
      )}
      {!loading[parentPath] && paging[parentPath]?.hasMore && (
        <button
          type="button"
          className="block py-0.5 text-primary hover:underline"
          style={{ paddingLeft: indentFor(depth) + 16 }}
          onClick={() =>
            void loadChildren(parentPath, paging[parentPath].nextOffset)
          }
        >
          {t("tree.loadMore")}
        </button>
      )}
    </>
  );

  const rootMeta = nodeMeta(structure.root);
  const rootNodes = [...structure.root.children, ...(appended[""] ?? [])];

  return (
    <div className="flex flex-1 flex-col min-h-0">
      <div className="flex items-center gap-2 py-1 border-b border-border text-muted-foreground font-medium shrink-0">
        <span className="min-w-0 flex-1">{t("tree.colName")}</span>
        <span className="w-[64px] shrink-0">{t("tree.colType")}</span>
        <span className="w-[76px] shrink-0 text-right">{t("tree.colOffset")}</span>
        <span className="w-[56px] shrink-0 text-right">{t("tree.colSize")}</span>
        <span className="min-w-0 flex-[2]">{t("tree.colValue")}</span>
      </div>
      <div className="flex-1 overflow-auto">
        {rootMeta.container ? (
          renderRows(rootNodes, "", 0)
        ) : (
          <div className="flex items-start gap-2 py-0.5">
            <span className="w-[64px] shrink-0 truncate text-emerald-300">
              {typeLabel(rootMeta.type)}
            </span>
            <span className="w-[76px] shrink-0 text-right text-muted-foreground">
              {formatOffset(structure.root.offset)}
            </span>
            <span className="w-[56px] shrink-0 text-right text-muted-foreground">
              {formatSize(structure.root.length)}
            </span>
            <span className="min-w-0 flex-1 break-all text-muted-foreground">
              {pick(structure.root.description, structure.root.description_en)}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

