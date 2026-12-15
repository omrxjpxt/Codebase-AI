import Link from "next/link";
import { FolderOpen } from "lucide-react";
import { Repository } from "@/lib/api";
import { cn } from "@/lib/utils";

interface RepositoryCardProps {
  repo: Repository;
}

const statusConfig: Record<string, { label: string; color: string; dot: string }> = {
  indexed: { label: "Indexed", color: "text-emerald-600 dark:text-emerald-400", dot: "bg-emerald-500 dark:bg-emerald-400" },
  partially_indexed: { label: "Partially Indexed", color: "text-amber-600 dark:text-amber-400", dot: "bg-amber-500 dark:bg-amber-400" },
  indexing: { label: "Indexing", color: "text-blue-600 dark:text-blue-400", dot: "bg-blue-500 dark:bg-blue-400" },
  ingested: { label: "Ingested (Static Ready)", color: "text-amber-600 dark:text-amber-400", dot: "bg-amber-500 dark:bg-amber-400" },
  completed: { label: "Ingested", color: "text-yellow-600 dark:text-yellow-400", dot: "bg-yellow-500 dark:bg-yellow-400" },
  processing: { label: "Processing", color: "text-blue-600 dark:text-blue-400", dot: "bg-blue-500 dark:bg-blue-400" },
  pending: { label: "Pending", color: "text-zinc-600 dark:text-zinc-400", dot: "bg-zinc-500 dark:bg-zinc-400" },
  failed: { label: "Failed", color: "text-red-600 dark:text-red-400", dot: "bg-red-500 dark:bg-red-400" },
};

export default function RepositoryCard({ repo }: RepositoryCardProps) {
  const status = statusConfig[repo.status] || {
    label: repo.status,
    color: "text-[var(--secondary-text)]",
    dot: "bg-[var(--muted-text)]",
  };

  const dateStr = new Date(repo.upload_date).toLocaleDateString();
  const statusLabel =
    repo.status === "partially_indexed" &&
    repo.chunk_count !== undefined &&
    repo.indexed_chunk_count !== undefined
      ? `Partially Indexed (${repo.indexed_chunk_count}/${repo.chunk_count})`
      : status.label;

  return (
    <Link href={`/repository/${repo.id}`}>
      <div className="flex items-center gap-4 px-4 py-3.5 rounded-[10px] hover:bg-[var(--surface)] transition-all group cursor-pointer border border-transparent hover:border-[var(--border)]">
        {/* Icon */}
        <div className="w-9 h-9 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] flex items-center justify-center flex-shrink-0 group-hover:border-[var(--border-hover)] transition-colors">
          <FolderOpen size={16} className="text-[var(--muted-text)]" />
        </div>

        {/* Info */}
        <div className="flex-1 min-w-0">
          <p className="text-[14px] font-medium text-[var(--primary-text)] truncate">{repo.name}</p>
          <div className="flex items-center flex-wrap gap-2 mt-0.5">
            <span className="text-[12px] text-[var(--secondary-text)]">{dateStr}</span>
            {repo.file_count !== undefined && (
              <>
                <span className="text-[var(--placeholder-text)]">•</span>
                <span className="text-[12px] text-[var(--secondary-text)]">{repo.file_count} files</span>
              </>
            )}
            <span className="text-[var(--placeholder-text)]">•</span>
            <span
              className={cn("text-[12px] flex items-center gap-1", status.color)}
              title={repo.status === "failed" && repo.error_message ? repo.error_message : undefined}
            >
              <span className={cn("w-1.5 h-1.5 rounded-full inline-block", status.dot)} />
              {statusLabel}
              {repo.status === "failed" && repo.error_message && (
                <span className="ml-1 text-[11px] truncate max-w-[200px] opacity-80" title={repo.error_message}>
                  - {repo.error_message}
                </span>
              )}
            </span>
          </div>
        </div>
      </div>
    </Link>
  );
}
