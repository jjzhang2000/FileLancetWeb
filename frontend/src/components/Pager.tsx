import type { ReactNode } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";

interface PagerProps {
  canPrev: boolean;
  canNext: boolean;
  onFirst: () => void;
  onPrev: () => void;
  onNext: () => void;
  onLast: () => void;
  /** 中间状态文本的排版：Hex / 节点框与书籍预览的截断策略不同 */
  centerClassName?: string;
  title?: string;
  children: ReactNode;
}

/** 翻页栏：首页 / 上一页 / 下一页 / 末页 + 中间状态文本，Hex、节点框、PDF、EPUB 共用 */
export function Pager({
  canPrev,
  canNext,
  onFirst,
  onPrev,
  onNext,
  onLast,
  centerClassName = "min-w-0 flex-1 truncate text-center text-muted-foreground",
  title,
  children,
}: PagerProps) {
  const t = useT();
  return (
    <div className="shrink-0 flex items-center gap-2 px-2 py-0.5 text-xs border-t border-border">
      <div className="flex gap-1">
        <Button
          size="icon-xs"
          variant="ghost"
          disabled={!canPrev}
          onClick={onFirst}
          title={t("pager.first")}
        >
          <ChevronsLeft className="size-4" />
        </Button>
        <Button
          size="icon-xs"
          variant="ghost"
          disabled={!canPrev}
          onClick={onPrev}
          title={t("pager.prev")}
        >
          <ChevronLeft className="size-4" />
        </Button>
      </div>
      <span className={centerClassName} title={title}>
        {children}
      </span>
      <div className="flex gap-1">
        <Button
          size="icon-xs"
          variant="ghost"
          disabled={!canNext}
          onClick={onNext}
          title={t("pager.next")}
        >
          <ChevronRight className="size-4" />
        </Button>
        <Button
          size="icon-xs"
          variant="ghost"
          disabled={!canNext}
          onClick={onLast}
          title={t("pager.last")}
        >
          <ChevronsRight className="size-4" />
        </Button>
      </div>
    </div>
  );
}
