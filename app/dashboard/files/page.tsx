"use client";

import { useEffect, useState } from "react";
import AppSidebar from "@/components/layout/AppSidebar";
import FileExplorer from "@/components/repository/FileExplorer";
import SourceViewerModal from "@/components/repository/SourceViewerModal";
import ImpactAnalysisModal from "@/components/repository/ImpactAnalysisModal";
import { fetchApi, Repository } from "@/lib/api";
import { FolderOpen, Folder, Trash2, Loader2, ChevronDown } from "lucide-react";
import { toast } from "sonner";
import ConfirmDialog from "@/components/ui/confirm-dialog";

const EXPLORABLE_STATUSES = new Set([
  "indexed",
  "partially_indexed",
  "ingested",
  "completed",
  "failed",
]);

export default function FilesPage() {
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [selectedRepoId, setSelectedRepoId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const [isViewerOpen, setIsViewerOpen] = useState(false);
  const [viewerSource, setViewerSource] = useState<{
    file_id?: string;
    path?: string;
    start_line?: number;
    end_line?: number;
  } | null>(null);

  const [isImpactOpen, setIsImpactOpen] = useState(false);
  const [impactFilePath, setImpactFilePath] = useState("");

  const [showRepoDropdown, setShowRepoDropdown] = useState(false);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);

  useEffect(() => {
    const loadRepos = async () => {
      try {
        const repos: Repository[] = await fetchApi("/repositories");
        const explorableRepos = repos.filter(
          (r) => EXPLORABLE_STATUSES.has(r.status) || (r.file_count ?? 0) > 0
        );
        setRepositories(explorableRepos);

        if (explorableRepos.length > 0) {
          const lastRepoId = localStorage.getItem("last_selected_repo_files");
          if (lastRepoId && explorableRepos.some((r) => r.id === lastRepoId)) {
            setSelectedRepoId(lastRepoId);
          } else {
            setSelectedRepoId(explorableRepos[0].id);
          }
        }
      } catch {
        toast.error("Failed to load repositories.");
      } finally {
        setIsLoading(false);
      }
    };
    loadRepos();
  }, []);

  const handleSelectRepo = (id: string) => {
    setSelectedRepoId(id);
    localStorage.setItem("last_selected_repo_files", id);
    setShowRepoDropdown(false);
  };

  const handleDeleteRepoClick = () => {
    if (!selectedRepoId) return;
    setShowDeleteConfirm(true);
  };

  const handleConfirmDelete = async () => {
    if (!selectedRepoId) return;
    try {
      await fetchApi(`/repositories/${selectedRepoId}`, { method: "DELETE" });
      toast.success("Repository deleted.");
      const remaining = repositories.filter((r) => r.id !== selectedRepoId);
      setRepositories(remaining);
      localStorage.removeItem("last_selected_repo_files");
      setSelectedRepoId(remaining.length > 0 ? remaining[0].id : null);
      setShowDeleteConfirm(false);
    } catch (e: any) {
      toast.error(e.message || "Failed to delete repository.");
    }
  };

  const selectedRepo = repositories.find((r) => r.id === selectedRepoId);

  return (
    <div className="flex h-screen bg-[var(--background)] overflow-hidden">
      <AppSidebar />
      <div className="flex-1 flex flex-col ml-14 overflow-hidden">
        <header className="flex flex-wrap items-center justify-between gap-3 px-4 sm:px-8 min-h-16 py-2 border-b border-[var(--border)] bg-[var(--background)] flex-shrink-0 z-10 relative">
          <h1 className="text-[16px] font-semibold text-[var(--primary-text)] flex items-center gap-2">
            <FolderOpen size={18} className="text-[var(--secondary-text)]" />
            File Explorer
          </h1>

          <div className="flex items-center gap-3 flex-wrap">
            {selectedRepo && (
              <>
                <button
                  type="button"
                  onClick={handleDeleteRepoClick}
                  className="px-3 py-1.5 rounded-[8px] bg-red-500/10 text-red-600 dark:text-red-400 text-[12px] font-medium hover:bg-red-500/20 transition-all flex items-center gap-1.5"
                >
                  <Trash2 size={14} />
                  Delete Repository
                </button>

                <div className="relative">
                  <button
                    type="button"
                    onClick={() => setShowRepoDropdown(!showRepoDropdown)}
                    className="flex items-center gap-2 px-3 py-1.5 rounded-[8px] border border-[var(--border)] bg-[var(--surface)] text-[13px] text-[var(--primary-text)] hover:border-[var(--border-hover)] transition-colors min-w-[180px] sm:min-w-[200px]"
                  >
                    <Folder size={14} className="text-blue-500 dark:text-blue-400" />
                    <span className="flex-1 text-left truncate">{selectedRepo.name}</span>
                    <ChevronDown size={14} className="text-[var(--muted-text)]" />
                  </button>

                  {showRepoDropdown && (
                    <>
                      <div className="fixed inset-0 z-10" onClick={() => setShowRepoDropdown(false)} />
                      <div className="absolute top-full mt-2 right-0 w-[260px] bg-[var(--modal-bg)] border border-[var(--border)] rounded-xl overflow-hidden shadow-2xl z-20 max-h-[300px] overflow-y-auto p-1">
                        {repositories.map((repo) => (
                          <button
                            type="button"
                            key={repo.id}
                            onClick={() => handleSelectRepo(repo.id)}
                            className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-lg text-[13px] text-left transition-colors ${
                              repo.id === selectedRepoId
                                ? "bg-[var(--surface-hover)] text-[var(--primary-text)] font-medium"
                                : "text-[var(--secondary-text)] hover:bg-[var(--surface-hover)] hover:text-[var(--primary-text)]"
                            }`}
                          >
                            <span className="flex items-center gap-2 min-w-0">
                              <Folder
                                size={14}
                                className={
                                  repo.id === selectedRepoId
                                    ? "text-blue-500 dark:text-blue-400 flex-shrink-0"
                                    : "text-[var(--muted-text)] flex-shrink-0"
                                }
                              />
                              <span className="truncate">{repo.name}</span>
                            </span>
                            <span className="text-[10px] text-[var(--muted-text)] uppercase flex-shrink-0">
                              {repo.status}
                            </span>
                          </button>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              </>
            )}
          </div>
        </header>

        <main className="flex-1 overflow-hidden p-4 sm:p-8 flex justify-center">
          {isLoading ? (
            <div className="flex items-center justify-center h-full">
              <Loader2 className="animate-spin text-[var(--muted-text)]" size={24} />
            </div>
          ) : !selectedRepoId ? (
            <div className="flex items-center justify-center h-full text-center text-[var(--secondary-text)] text-[14px]">
              No repositories with stored files available. Upload a repository to explore files.
            </div>
          ) : (
            <div className="w-full max-w-4xl h-full flex flex-col">
              <FileExplorer
                repositoryId={selectedRepoId}
                onFileClick={(fileId, filePath) => {
                  setViewerSource({ file_id: fileId, path: filePath });
                  setIsViewerOpen(true);
                }}
                onAnalyzeImpact={(_fileId, filePath) => {
                  setImpactFilePath(filePath);
                  setIsImpactOpen(true);
                }}
              />
            </div>
          )}
        </main>
      </div>

      <SourceViewerModal
        isOpen={isViewerOpen}
        onClose={() => setIsViewerOpen(false)}
        repositoryId={selectedRepoId || ""}
        fileId={viewerSource?.file_id}
        filePath={viewerSource?.path}
        startLine={viewerSource?.start_line}
        endLine={viewerSource?.end_line}
        onAnalyzeImpact={(path) => {
          setIsViewerOpen(false);
          setImpactFilePath(path);
          setIsImpactOpen(true);
        }}
      />

      <ImpactAnalysisModal
        isOpen={isImpactOpen}
        onClose={() => setIsImpactOpen(false)}
        repositoryId={selectedRepoId || ""}
        filePath={impactFilePath}
        onNavigateToFile={(fileId, path, line) => {
          setIsImpactOpen(false);
          setViewerSource({
            file_id: fileId,
            path,
            start_line: line,
            end_line: line,
          });
          setIsViewerOpen(true);
        }}
      />

      <ConfirmDialog
        isOpen={showDeleteConfirm}
        onClose={() => setShowDeleteConfirm(false)}
        onConfirm={handleConfirmDelete}
        title="Delete repository?"
        description="Are you sure you want to permanently delete this repository and all its files, embeddings, and chat history? This action cannot be undone."
        confirmText="Delete Repository"
        icon="trash"
        isDestructive={true}
      />
    </div>
  );
}
