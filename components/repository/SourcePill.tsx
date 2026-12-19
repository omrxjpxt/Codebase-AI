"use client";

import { File } from "lucide-react";
import { cn } from "@/lib/utils";

interface SourcePillProps {
  source: any;
  number?: number;
  onClick?: (source: any) => void;
  className?: string;
}

const langColors: Record<string, string> = {
  Python: "text-blue-600 dark:text-blue-400",
  TypeScript: "text-cyan-600 dark:text-cyan-400",
  JavaScript: "text-amber-600 dark:text-yellow-400",
  Go: "text-sky-600 dark:text-sky-400",
  Rust: "text-orange-600 dark:text-orange-400",
};

export default function SourcePill({ source, number, onClick, className }: SourcePillProps) {
  return (
    <button
      type="button"
      title={source.path}
      onClick={() => onClick?.(source)}
      className={cn(
        "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] hover:border-[var(--border-hover)] transition-all text-[12px] font-mono group",
        className
      )}
    >
      <File
        size={12}
        className={cn(
          "flex-shrink-0",
          source.language
            ? langColors[source.language] ?? "text-[var(--muted-text)]"
            : "text-[var(--muted-text)]"
        )}
      />
      <span className="text-[var(--secondary-text)] group-hover:text-[var(--primary-text)] transition-colors">
        {number && `[${number}] `}{source.file || source.path || source.name}
        {source.start_line && `:${source.start_line}`}
        {source.end_line > source.start_line && `–${source.end_line}`}
      </span>
      {source.score !== undefined && (
        <span className="text-[10px] text-[var(--secondary-text)] ml-1 bg-[var(--surface-hover)] border border-[var(--border)] px-1.5 py-0.5 rounded-[4px]">
          {(source.score * 100).toFixed(1)}%
        </span>
      )}
    </button>
  );
}
