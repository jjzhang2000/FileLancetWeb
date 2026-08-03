import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Search, ArrowUp, ArrowDown, Regex } from "lucide-react";

interface SearchBarProps {
  onSearch: (query: string, regex: boolean) => void;
  onNavigate: (direction: "prev" | "next") => void;
  matchCount: number;
}

export function SearchBar({ onSearch, onNavigate, matchCount }: SearchBarProps) {
  const [query, setQuery] = useState("");
  const [isRegex, setIsRegex] = useState(false);

  const handleSearch = () => {
    if (query.trim()) {
      onSearch(query.trim(), isRegex);
    }
  };

  return (
    <div className="flex items-center gap-2 text-sm">
      <div className="flex items-center border rounded-md overflow-hidden flex-1">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索文本 (支持正则)..."
          className="flex-1 px-3 py-1.5 bg-transparent outline-none text-sm"
          onKeyDown={(e) => e.key === "Enter" && handleSearch()}
        />
        <button
          className={`px-2 py-1.5 text-xs transition-colors ${
            isRegex
              ? "bg-primary/10 text-primary"
              : "text-muted-foreground hover:text-foreground"
          }`}
          onClick={() => setIsRegex(!isRegex)}
          title="正则表达式"
        >
          <Regex className="size-4" />
        </button>
      </div>
      <Button size="sm" onClick={handleSearch} disabled={!query.trim()}>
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
    </div>
  );
}
