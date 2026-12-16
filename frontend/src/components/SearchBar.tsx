import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Search, ArrowUp, ArrowDown, Regex } from "lucide-react";

interface SearchBarProps {
  onSearch: (query: string, regex: boolean) => void;
  onNavigate: (direction: "prev" | "next") => void;
  matchCount: number;
  /** 父组件给出的状态提示（无结果、正则错误等） */
  message?: string | null;
  loading?: boolean;
}

export function SearchBar({
  onSearch,
  onNavigate,
  matchCount,
  message,
  loading,
}: SearchBarProps) {
  const [query, setQuery] = useState("");
  const [isRegex, setIsRegex] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const handleSearch = () => {
    if (!query.trim()) {
      setLocalError("请输入搜索内容");
      return;
    }
    setLocalError(null);
    onSearch(query.trim(), isRegex);
  };

  return (
    <div className="flex items-center gap-2 text-sm">
      <div className="flex items-center border border-border rounded-lg bg-card overflow-hidden flex-1">
        <input
          type="text"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            if (localError) setLocalError(null);
          }}
          placeholder="搜索(支持正则)..."
          className="flex-1 px-3 py-1.5 bg-transparent outline-none text-sm"
          onKeyDown={(e) => e.key === "Enter" && handleSearch()}
        />
        <button
          className={`px-2 py-1.5 text-xs transition-colors ${
            isRegex
              ? "bg-accent text-accent-foreground"
              : "text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setIsRegex(!isRegex)}
          title="正则"
        >
          <Regex className="size-4" />
        </button>
      </div>
      <Button size="sm" onClick={handleSearch}>
        <Search className="size-4" />
      </Button>
      {matchCount > 0 && (
        <>
          <span className="text-xs text-muted-foreground min-w-16 text-center">
            {matchCount} 个匹配
          </span>
          <Button size="sm" variant="outline" onClick={() => onNavigate("prev")}>
            <ArrowUp className="size-4" />
          </Button>
          <Button size="sm" variant="outline" onClick={() => onNavigate("next")}>
            <ArrowDown className="size-4" />
          </Button>
        </>
      )}
      {localError && (
        <span className="text-xs text-destructive whitespace-nowrap">
          {localError}
        </span>
      )}
      {!localError && message && (
        <span className="text-xs text-muted-foreground">{message}</span>
      )}
      {loading && (
        <span className="text-xs text-muted-foreground whitespace-nowrap">
          搜索中...
        </span>
      )}
    </div>
  );
}
