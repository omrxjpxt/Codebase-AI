"use client";

import { useEffect, useState, useCallback, useMemo } from "react";
import AppSidebar from "@/components/layout/AppSidebar";
import RepositoryCard from "@/components/dashboard/RepositoryCard";
import UploadModal from "@/components/dashboard/UploadModal";
import SearchModal from "@/components/dashboard/SearchModal";
import HeaderActions from "@/components/dashboard/HeaderActions";
import ActivityItem from "@/components/dashboard/ActivityItem";
import { Sparkles, Upload, ArrowRight, Loader2, FolderPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { fetchApi, Repository, User, ChatSessionWithRepo } from "@/lib/api";
import QuestionCard from "@/components/dashboard/QuestionCard";
import AskAiModal from "@/components/dashboard/AskAiModal";

function getTimeGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good Morning";
  if (hour < 18) return "Good Afternoon";
  return "Good Evening";
}

export default function DashboardPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [chatSessions, setChatSessions] = useState<ChatSessionWithRepo[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [isUploadModalOpen, setIsUploadModalOpen] = useState(false);
  const [isAskAiModalOpen, setIsAskAiModalOpen] = useState(false);
  const [showAllRepos, setShowAllRepos] = useState(false);

  const loadData = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const [userData, reposData, chatsData] = await Promise.all([
        fetchApi("/auth/me"),
        fetchApi("/repositories"),
        fetchApi("/chat-sessions").catch(() => []),
      ]);
      setUser(userData);

      const sortedRepos = [...(reposData || [])].sort(
        (a: Repository, b: Repository) =>
          new Date(b.upload_date).getTime() - new Date(a.upload_date).getTime()
      );
      setRepositories(sortedRepos);

      const sortedChats = [...(chatsData || [])].sort(
        (a: ChatSessionWithRepo, b: ChatSessionWithRepo) =>
          new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
      );
      setChatSessions(sortedChats);
    } catch (err: any) {
      setError(err.message || "Failed to load dashboard data.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const hasActiveIndexing = useMemo(
    () =>
      repositories.some((r) =>
        ["pending", "indexing", "processing", "embedding"].includes(r.status)
      ),
    [repositories]
  );

  // Polling for pending/indexing repositories
  useEffect(() => {
    if (!hasActiveIndexing) return;
    const interval = setInterval(async () => {
      try {
        const reposData = await fetchApi("/repositories", { silent: true });
        if (Array.isArray(reposData)) {
          const sortedRepos = [...reposData].sort(
            (a: Repository, b: Repository) =>
              new Date(b.upload_date).getTime() - new Date(a.upload_date).getTime()
          );
          setRepositories(sortedRepos);
        }
      } catch {
        // Ignore transient polling failures
      }
    }, 5000);
    return () => clearInterval(interval);
  }, [hasActiveIndexing]);

  const handleUploadSuccess = () => {
    setIsUploadModalOpen(false);
    loadData();
  };

  const handleChatClick = (chatId: string, repoId: string) => {
    router.push(`/repository/${repoId}?chat=${chatId}`);
  };

  const recentActivityItems = useMemo(() => {
    const events: Array<{
      id: string;
      text: string;
      time: string;
      timestamp: number;
      type: "indexed" | "refactored" | "summarized" | "asked";
    }> = [];

    for (const repo of repositories.slice(0, 6)) {
      const ts = new Date(repo.upload_date).getTime();
      const label =
        repo.status === "indexed"
          ? `Indexed ${repo.name}`
          : repo.status === "ingested"
          ? `Ingested ${repo.name} (static analysis ready)`
          : repo.status === "partially_indexed"
          ? `Partially indexed ${repo.name}`
          : repo.status === "failed"
          ? `Failed indexing ${repo.name}`
          : `Processing ${repo.name}`;
      events.push({
        id: `repo-${repo.id}`,
        text: label,
        time: new Date(repo.upload_date).toLocaleDateString(),
        timestamp: ts,
        type: repo.summary ? "summarized" : "indexed",
      });
    }

    for (const chat of chatSessions.slice(0, 4)) {
      events.push({
        id: `chat-${chat.id}`,
        text: `Asked "${chat.title}" in ${chat.repository_name || "repository"}`,
        time: new Date(chat.created_at).toLocaleDateString(),
        timestamp: new Date(chat.created_at).getTime(),
        type: "asked",
      });
    }

    return events.sort((a, b) => b.timestamp - a.timestamp).slice(0, 6);
  }, [repositories, chatSessions]);

  const indexedCount = repositories.filter((r) => r.status === "indexed").length;
  const displayRepos = showAllRepos ? repositories : repositories.slice(0, 5);
  const displayName = user?.name?.trim() || user?.email?.split("@")[0] || "Developer";

  return (
    <div className="flex h-screen bg-[var(--background)] overflow-hidden">
      <AppSidebar user={user} />

      {/* Main area */}
      <div className="flex-1 flex flex-col ml-14 overflow-hidden">
        {/* Top bar */}
        <header className="flex items-center gap-4 px-4 sm:px-6 h-14 border-b border-[var(--border)] bg-[var(--background)] flex-shrink-0">
          <SearchModal />
          <HeaderActions repositories={repositories} />
        </header>

        {/* Page content */}
        <main className="flex-1 overflow-y-auto p-5 sm:p-8 relative">
          {isLoading ? (
            <div className="absolute inset-0 flex items-center justify-center">
              <Loader2 className="animate-spin text-[var(--muted-text)]" size={32} />
            </div>
          ) : error ? (
            <div className="absolute inset-0 flex items-center justify-center flex-col p-4">
              <div className="p-5 rounded-[10px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 max-w-md text-center">
                <p className="font-semibold text-[14px] mb-1">Failed to load dashboard</p>
                <p className="text-[13px] opacity-90">{error}</p>
                <button
                  type="button"
                  onClick={loadData}
                  className="mt-4 px-4 py-2 bg-red-500/20 hover:bg-red-500/30 rounded-[6px] text-[13px] font-medium transition-colors"
                >
                  Retry
                </button>
              </div>
            </div>
          ) : (
            <>
              {/* Greeting */}
              <div className="flex flex-wrap items-start justify-between gap-4 mb-10">
                <div>
                  <h1 className="text-[28px] sm:text-[32px] font-bold text-[var(--primary-text)] tracking-tight leading-tight">
                    {getTimeGreeting()}, {displayName}
                  </h1>
                  <p className="text-[14px] text-[var(--secondary-text)] mt-1">
                    {indexedCount} indexed • {repositories.length} total{" "}
                    {repositories.length === 1 ? "repository" : "repositories"}
                  </p>
                </div>
                <div className="flex items-center gap-2.5 flex-shrink-0">
                  <button
                    type="button"
                    id="ask-ai-btn"
                    onClick={() => setIsAskAiModalOpen(true)}
                    className="flex items-center gap-2 px-4 py-2 rounded-[8px] border border-[var(--border)] text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:border-[var(--border-hover)] transition-all font-medium"
                  >
                    <Sparkles size={14} />
                    Ask AI
                  </button>
                  <button
                    type="button"
                    onClick={() => setIsUploadModalOpen(true)}
                    id="upload-repo-btn"
                    className="flex items-center gap-2 px-4 py-2 rounded-[8px] border border-[var(--border)] text-[13px] text-[var(--primary-text)] hover:border-[var(--border-hover)] hover:bg-[var(--surface)] transition-all font-medium"
                  >
                    <Upload size={14} />
                    Upload
                  </button>
                </div>
              </div>

              {repositories.length === 0 ? (
                /* Empty state */
                <div className="flex flex-col items-center justify-center py-20 px-4 border-2 border-dashed border-[var(--border)] rounded-[14px] bg-[var(--surface)] mt-10">
                  <div className="w-16 h-16 bg-[var(--surface-hover)] rounded-full flex items-center justify-center mb-6">
                    <FolderPlus size={32} className="text-[var(--secondary-text)]" />
                  </div>
                  <h3 className="text-[18px] font-semibold text-[var(--primary-text)] mb-2">No repositories yet</h3>
                  <p className="text-[14px] text-[var(--secondary-text)] text-center max-w-sm mb-8">
                    Upload a codebase ZIP or import from GitHub to start exploring, searching, and analyzing your code.
                  </p>
                  <button
                    type="button"
                    onClick={() => setIsUploadModalOpen(true)}
                    className="px-6 py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all flex items-center gap-2"
                  >
                    <Upload size={16} />
                    Upload Repository
                  </button>
                </div>
              ) : (
                /* Responsive Two-column layout */
                <div className="grid grid-cols-1 lg:grid-cols-[1fr_280px] gap-8">
                  {/* Left column */}
                  <div className="min-w-0">
                    {/* Active Repositories */}
                    <div className="mb-10">
                      <div className="flex items-center justify-between mb-4">
                        <h2 className="text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest">
                          {showAllRepos ? `All Repositories (${repositories.length})` : "Active Repositories"}
                        </h2>
                        <div className="flex items-center gap-3">
                          {repositories.length > 5 && (
                            <button
                              type="button"
                              onClick={() => setShowAllRepos((prev) => !prev)}
                              className="flex items-center gap-1 text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                            >
                              {showAllRepos ? "Show Recent" : `View All (${repositories.length})`}
                              <ArrowRight size={12} />
                            </button>
                          )}
                          <Link
                            href="/dashboard/files"
                            className="flex items-center gap-1 text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                          >
                            Browse Files
                            <ArrowRight size={12} />
                          </Link>
                        </div>
                      </div>
                      <div className="space-y-1">
                        {displayRepos.map((repo) => (
                          <RepositoryCard key={repo.id} repo={repo} />
                        ))}
                      </div>
                    </div>

                    {/* Recent Questions */}
                    <div>
                      <div className="flex items-center justify-between mb-4">
                        <h2 className="text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest">
                          Recent Questions
                        </h2>
                        {chatSessions.length > 0 && (
                          <Link
                            href="/dashboard/chats"
                            className="flex items-center gap-1 text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                          >
                            All Chats
                            <ArrowRight size={12} />
                          </Link>
                        )}
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        {chatSessions.length === 0 ? (
                          <div className="sm:col-span-2 text-[12px] text-[var(--muted-text)] italic">
                            No chat sessions yet. Ask AI to start one.
                          </div>
                        ) : (
                          chatSessions.slice(0, 4).map((c) => (
                            <button
                              type="button"
                              key={c.id}
                              onClick={() => handleChatClick(c.id, c.repository_id)}
                              className="text-left"
                            >
                              <QuestionCard
                                question={{
                                  title: c.title,
                                  time: new Date(c.created_at).toLocaleDateString(),
                                }}
                              />
                            </button>
                          ))
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Right column — Recent Activity */}
                  <div className="min-w-0">
                    <h2 className="text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest mb-4">
                      Recent Activity
                    </h2>
                    <div>
                      {recentActivityItems.length === 0 ? (
                        <p className="text-[13px] text-[var(--muted-text)] italic">No recent activity.</p>
                      ) : (
                        recentActivityItems.map((item) => (
                          <ActivityItem key={item.id} item={item} />
                        ))
                      )}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </main>
      </div>

      <UploadModal
        isOpen={isUploadModalOpen}
        onClose={() => setIsUploadModalOpen(false)}
        onSuccess={handleUploadSuccess}
      />
      <AskAiModal
        isOpen={isAskAiModalOpen}
        onClose={() => setIsAskAiModalOpen(false)}
        repositories={repositories}
        onUploadClick={() => setIsUploadModalOpen(true)}
      />
    </div>
  );
}
