import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Search, ArrowUp, ArrowDown, Regex } from "lucide-react";
import { useLocale } from "@/i18n";

interface SearchBarProps {
  onSearch: (query: string, regex: boolean) => void;
  /** 清空搜索串：退出搜索态，恢复普通浏览与翻页 */
  onClear: () => void;
  onNavigate: (direction: "prev" | "next") => void;
  matchCount: number;
  /** 父组件给出的状态提示（无结果、正则错误等） */
  message?: string | null;
  loading?: boolean;
}

export function SearchBar({
  onSearch,
  onClear,
  onNavigate,
  matchCount,
  message,
  loading,
}: SearchBarProps) {
  const [query, setQuery] = useState("");
  const [isRegex, setIsRegex] = useState(false);
  const { t, formatNumber } = useLocale();

  const handleSearch = () => {
    const trimmed = query.trim();
    // 空串即退出搜索态，不报错
    if (!trimmed) {
      onClear();
      return;
    }
    onSearch(trimmed, isRegex);
  };

  return (
    <div className="flex flex-1 min-w-0 items-center gap-1.5 text-xs">
      <div className="flex flex-1 min-w-0 items-center border border-border rounded-md bg-card overflow-hidden">
        <input
          type="text"
          value={query}
          onChange={(e) => {
            const value = e.target.value;
            setQuery(value);
            // 清空输入框立即退出搜索态
            if (!value.trim()) onClear();
          }}
          placeholder={t("search.placeholder")}
          className="flex-1 min-w-0 px-2 py-1 bg-transparent outline-none text-xs"
          onKeyDown={(e) => e.key === "Enter" && handleSearch()}
        />
        <button
          className={`shrink-0 px-1.5 py-1 transition-colors ${
            isRegex
              ? "bg-accent text-accent-foreground"
              : "text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setIsRegex(!isRegex)}
          title={t("search.regex")}
        >
          <Regex className="size-3.5" />
        </button>
      </div>
      <Button size="xs" onClick={handleSearch} className="shrink-0">
        <Search className="size-3.5" />
      </Button>
      {matchCount > 0 && (
        <>
          <span className="shrink-0 whitespace-nowrap text-xs text-muted-foreground">
            {formatNumber(matchCount)}
            <span className="hidden sm:inline"> {t("search.matches")}</span>
          </span>
          <Button
            size="xs"
            variant="outline"
            className="shrink-0"
            onClick={() => onNavigate("prev")}
          >
            <ArrowUp className="size-3.5" />
          </Button>
          <Button
            size="xs"
            variant="outline"
            className="shrink-0"
            onClick={() => onNavigate("next")}
          >
            <ArrowDown className="size-3.5" />
          </Button>
        </>
      )}
      {message && (
        <span
          className="min-w-0 truncate text-xs text-muted-foreground"
          title={message}
        >
          {message}
        </span>
      )}
      {loading && (
        <span className="shrink-0 whitespace-nowrap text-xs text-muted-foreground">
          {t("search.searching")}
        </span>
      )}
    </div>
  );
}
