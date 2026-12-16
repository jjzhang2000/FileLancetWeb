import type { TextStats } from "@/types";

interface TextStatisticsProps {
  stats: TextStats;
}

export function TextStatistics({ stats }: TextStatisticsProps) {
  return (
    <div className="flex gap-6 text-sm border border-border rounded-2xl p-3 bg-card">
      <div>
        <span className="text-muted-foreground">行数</span>
        <p className="font-semibold">{stats.lines.toLocaleString()}</p>
      </div>
      <div>
        <span className="text-muted-foreground">字符数</span>
        <p className="font-semibold">{stats.chars.toLocaleString()}</p>
      </div>
      <div>
        <span className="text-muted-foreground">字数(不含空格)</span>
        <p className="font-semibold">{stats.words.toLocaleString()}</p>
      </div>
    </div>
  );
}
