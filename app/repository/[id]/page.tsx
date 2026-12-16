"use client";

import { Suspense, use, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Loader2,
  Sparkles,
  Flame,
  GitPullRequest,
  ShieldCheck,
  GitCompare,
  Info,
  FolderOpen,
} from "lucide-react";
import RepoSidebar from "@/components/repository/RepoSidebar";
import ChatMessage from "@/components/repository/ChatMessage";
import ChatInput from "@/components/repository/ChatInput";
import SourceViewerModal from "@/components/repository/SourceViewerModal";
import FileExplorer from "@/components/repository/FileExplorer";
import ImpactAnalysisModal from "@/components/repository/ImpactAnalysisModal";
import ChangeSetModal from "@/components/repository/ChangeSetModal";
import PullRequestsModal from "@/components/repository/PullRequestsModal";
import ReviewPoliciesModal from "@/components/repository/ReviewPoliciesModal";
import ArchitectureComparisonModal from "@/components/repository/ArchitectureComparisonModal";
import ConfirmDialog from "@/components/ui/confirm-dialog";
import {
  fetchApi,
  reindexRepository,
  generateRepositorySummary,
  getRepository,
  probeAuthMe,
  getAuthHeaders,
  RepositoryDetail,
  ChatMessageType,
  ChatSession,
  ChangeSetAnalysisResponse,
  getChatSessions,
  createChatSession,
  updateChatSession,
  getChatSessionDetail,
  deleteChatSession,
  API_BASE_URL,
} from "@/lib/api";
import { toast } from "sonner";

interface PageProps {
  params: Promise<{ id: string }>;
}

const statusBadgeConfig: Record<
  string,
  { label: string; bg: string; text: string; border: string }
> = {
  indexed: {
    label: "Indexed",
    bg: "bg-emerald-500/10",
    text: "text-emerald-700 dark:text-emerald-400",
    border: "border-emerald-500/25",
  },
  partially_indexed: {
    label: "Partially Indexed",
    bg: "bg-amber-500/10",
    text: "text-amber-700 dark:text-amber-400",
    border: "border-amber-500/25",
  },
  ingested: {
    label: "Ingested (Static Ready)",
    bg: "bg-amber-500/10",
    text: "text-amber-700 dark:text-amber-400",
    border: "border-amber-500/25",
  },
  completed: {
    label: "Ingested",
    bg: "bg-yellow-500/10",
    text: "text-yellow-700 dark:text-yellow-400",
    border: "border-yellow-500/25",
  },
  indexing: {
    label: "Indexing...",
    bg: "bg-blue-500/10",
    text: "text-blue-700 dark:text-blue-400",
    border: "border-blue-500/25",
  },
  pending: {
    label: "Pending",
    bg: "bg-[var(--surface)]",
    text: "text-[var(--secondary-text)]",
    border: "border-[var(--border)]",
  },
  processing: {
    label: "Processing",
    bg: "bg-blue-500/10",
    text: "text-blue-700 dark:text-blue-400",
    border: "border-blue-500/25",
  },
  failed: {
    label: "Failed",
    bg: "bg-red-500/10",
    text: "text-red-700 dark:text-red-400",
    border: "border-red-500/25",
  },
};

function RepositoryWorkspace({ id }: { id: string }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialQuery = searchParams.get("q");
  const urlChatId = searchParams.get("chat");
  const urlTab = searchParams.get("tab");
  const urlFileId = searchParams.get("fileId");
  const urlFilePath = searchParams.get("file");
  const urlLine = searchParams.get("line");

  const [repo, setRepo] = useState<RepositoryDetail | null>(null);
  const [userInitial, setUserInitial] = useState("U");
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  const [chatSessions, setChatSessions] = useState<ChatSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageType[]>([]);
  const [suggestions] = useState<string[]>([
    "Explain the architecture",
    "What dependencies does this use?",
    "How does authentication and data flow work?",
  ]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [activeTab, setActiveTab] = useState<string>(urlTab || "chat");

  // Source Viewer state
  const [isViewerOpen, setIsViewerOpen] = useState(false);
  const [viewerSource, setViewerSource] = useState<any>(null);

  // Impact Analysis state
  const [isImpactOpen, setIsImpactOpen] = useState(false);
  const [impactFilePath, setImpactFilePath] = useState("");

  // Modals
  const [isChangeSetOpen, setIsChangeSetOpen] = useState(false);
  const [isPullRequestsOpen, setIsPullRequestsOpen] = useState(false);
  const [isPoliciesOpen, setIsPoliciesOpen] = useState(false);
  const [isCompareOpen, setIsCompareOpen] = useState(false);
  const [selectedPrAnalysis, setSelectedPrAnalysis] = useState<ChangeSetAnalysisResponse | null>(null);

  // Reindex confirmation & summary generation state
  const [showReindexConfirm, setShowReindexConfirm] = useState(false);
  const [isGeneratingSummary, setIsGeneratingSummary] = useState(false);

  const abortControllerRef = useRef<AbortController | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const initialQuerySentRef = useRef(false);
  const activeSessionIdRef = useRef<string | null>(null);
  activeSessionIdRef.current = activeSessionId;
  const isStreamingRef = useRef(false);
  isStreamingRef.current = isStreaming;

  const loadSession = useCallback(async (sessionId: string): Promise<string | null> => {
    if (abortControllerRef.current) abortControllerRef.current.abort();
    setIsStreaming(false);

    try {
      const detail = await getChatSessionDetail(sessionId);
      setActiveSessionId(detail.id);
      activeSessionIdRef.current = detail.id;
      setMessages(
        detail.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          timestamp: m.created_at || "",
          sources: m.sources || [],
        }))
      );
      return detail.id;
    } catch (err: any) {
      toast.error(err?.message || "Failed to load chat session.");
      return null;
    }
  }, []);

  const sendMessage = useCallback(
    async (text: string, explicitSessionId?: string | null) => {
      if (isStreamingRef.current) return;

      let currentSessionId = explicitSessionId ?? activeSessionIdRef.current;
      if (!currentSessionId) {
        try {
          const session = await createChatSession(
            id,
            text.slice(0, 30) + (text.length > 30 ? "..." : "")
          );
          setChatSessions((prev) => [session, ...prev]);
          setActiveSessionId(session.id);
          activeSessionIdRef.current = session.id;
          currentSessionId = session.id;
        } catch (err: any) {
          toast.error(err?.message || "Failed to create chat session.");
          return;
        }
      }

      const userMsg: ChatMessageType = {
        id: `msg-${Date.now()}-user`,
        role: "user",
        content: text,
        timestamp: new Date().toISOString(),
      };
      const aiMsgId = `msg-${Date.now()}-ai`;
      const aiMsg: ChatMessageType = {
        id: aiMsgId,
        role: "assistant",
        content: "",
        timestamp: new Date().toISOString(),
        sources: [],
      };

      setMessages((prev) => [...prev, userMsg, aiMsg]);
      setIsStreaming(true);

      abortControllerRef.current = new AbortController();

      const processStreamLine = (rawLine: string) => {
        const trimmed = rawLine.trim();
        if (!trimmed) return;
        try {
          const data = JSON.parse(trimmed);
          if (data.type === "sources") {
            setMessages((prev) =>
              prev.map((m) => (m.id === aiMsgId ? { ...m, sources: data.data } : m))
            );
          } else if (data.type === "readiness") {
            if (data.data) {
              setRepo((prev) =>
                prev
                  ? {
                      ...prev,
                      indexed_chunk_count: data.data.indexed_chunks,
                      chunk_count: data.data.total_chunks,
                      is_indexed: data.data.is_indexed,
                    }
                  : prev
              );
            }
          } else if (data.type === "chunk") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === aiMsgId ? { ...m, content: m.content + data.text } : m
              )
            );
          } else if (data.type === "error") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === aiMsgId
                  ? { ...m, content: m.content + `\n\n[Error: ${data.message}]` }
                  : m
              )
            );
          }
        } catch {
          // Ignore malformed stream frame
        }
      };

      try {
        const headers = getAuthHeaders({}, true);
        const res = await fetch(
          `${API_BASE_URL}/repositories/chat-sessions/${currentSessionId}/ask`,
          {
            method: "POST",
            headers,
            credentials: "include",
            body: JSON.stringify({ question: text }),
            signal: abortControllerRef.current.signal,
          }
        );

        if (!res.ok) {
          const errorData = await res.json().catch(() => ({}));
          throw new Error(errorData.detail || `Failed to stream: ${res.statusText || res.status}`);
        }

        const reader = res.body?.getReader();
        const decoder = new TextDecoder("utf-8");

        if (!reader) throw new Error("Streaming response body unavailable.");

        let buffer = "";
        while (true) {
          const { done, value } = await reader.read();
          if (done) {
            buffer += decoder.decode();
            break;
          }

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() ?? "";

          for (const line of lines) {
            processStreamLine(line);
          }
        }

        if (buffer.trim()) {
          processStreamLine(buffer);
        }
      } catch (err: any) {
        if (err.name !== "AbortError") {
          const errorDetail =
            err instanceof TypeError
              ? "Cannot connect to server. Please ensure the backend is running."
              : err.message;
          setMessages((prev) =>
            prev.map((msg) =>
              msg.id === aiMsgId
                ? { ...msg, content: msg.content + `\n\n[Stream Error: ${errorDetail}]` }
                : msg
            )
          );
        }
      } finally {
        setIsStreaming(false);
        abortControllerRef.current = null;
      }
    },
    [id]
  );

  useEffect(() => {
    initialQuerySentRef.current = false;
  }, [id]);

  useEffect(() => {
    if (urlTab && ["chat", "files", "overview"].includes(urlTab)) {
      setActiveTab(urlTab);
    }
  }, [urlTab]);

  useEffect(() => {
    if (urlFileId || urlFilePath) {
      const parsedLine = urlLine ? Number(urlLine) : undefined;
      setViewerSource({
        file_id: urlFileId || undefined,
        path: urlFilePath || undefined,
        start_line: parsedLine && !isNaN(parsedLine) ? parsedLine : undefined,
        end_line: parsedLine && !isNaN(parsedLine) ? parsedLine : undefined,
      });
      setIsViewerOpen(true);
    }
  }, [urlFileId, urlFilePath, urlLine]);

  useEffect(() => {
    let active = true;

    const loadRepo = async () => {
      setIsLoading(true);
      setError("");
      try {
        const uuidRegex = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
        if (!uuidRegex.test(id)) {
          setError("Invalid repository ID.");
          setIsLoading(false);
          return;
        }

        const [repoData, sessions, me] = await Promise.all([
          fetchApi(`/repositories/${id}`),
          getChatSessions(id),
          probeAuthMe().catch(() => null),
        ]);

        if (!active) return;

        if (me) {
          const initial = (me.name?.trim()?.[0] || me.email?.trim()?.[0] || "U").toUpperCase();
          setUserInitial(initial);
        }

        setRepo(repoData);
        setChatSessions(sessions);

        let resolvedSessionId: string | null = null;
        if (urlChatId && sessions.some((s) => s.id === urlChatId)) {
          resolvedSessionId = await loadSession(urlChatId);
        } else if (sessions.length > 0 && !initialQuery) {
          resolvedSessionId = await loadSession(sessions[0].id);
        }

        if (active && initialQuery && !initialQuerySentRef.current) {
          initialQuerySentRef.current = true;
          setActiveTab("chat");
          await sendMessage(initialQuery, resolvedSessionId);
        }
      } catch (err: any) {
        if (!active) return;
        const msg = err.message || "";
        if (msg.includes("404") || msg.includes("422") || msg.includes("valid UUID")) {
          setError("Repository not found.");
        } else {
          setError(msg || "Failed to load repository.");
        }
      } finally {
        if (active) setIsLoading(false);
      }
    };

    loadRepo();

    return () => {
      active = false;
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, [id, urlChatId, initialQuery, loadSession, sendMessage]);

  // Polling while repository is actively indexing or processing
  useEffect(() => {
    if (repo?.status === "indexing" || repo?.status === "processing" || repo?.status === "pending") {
      const interval = setInterval(async () => {
        try {
          const updatedRepo = await fetchApi(`/repositories/${id}`, { silent: true });
          if (updatedRepo) setRepo(updatedRepo);
        } catch {
          // Ignore transient poll errors
        }
      }, 3000);
      return () => clearInterval(interval);
    }
  }, [repo?.status, id]);

  // Polling briefly after Regenerate Summary is triggered
  useEffect(() => {
    if (!isGeneratingSummary) return;
    const prevSummary = repo?.summary || "";
    let attempts = 0;
    const interval = setInterval(async () => {
      attempts += 1;
      try {
        const updated = await getRepository(id);
        if (updated.summary && updated.summary !== prevSummary) {
          setRepo(updated);
          setIsGeneratingSummary(false);
          toast.success("Repository summary updated.");
          return;
        }
      } catch {
        // Ignore transient poll error
      }
      if (attempts >= 12) {
        setIsGeneratingSummary(false);
      }
    }, 2500);
    return () => clearInterval(interval);
  }, [isGeneratingSummary, id, repo?.summary]);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, isStreaming]);

  const handleNewSession = async () => {
    try {
      const session = await createChatSession(id, "New Chat");
      setChatSessions((prev) => [session, ...prev]);
      setActiveSessionId(session.id);
      activeSessionIdRef.current = session.id;
      setMessages([]);
      setActiveTab("chat");
    } catch (err: any) {
      toast.error(err?.message || "Failed to create session.");
    }
  };

  const handleRenameSession = async (sessionId: string, newTitle: string) => {
    try {
      const updated = await updateChatSession(sessionId, newTitle);
      setChatSessions((prev) => prev.map((s) => (s.id === sessionId ? updated : s)));
    } catch (err: any) {
      toast.error(err?.message || "Failed to rename session.");
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    try {
      await deleteChatSession(sessionId);
      setChatSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (activeSessionId === sessionId) {
        setMessages([]);
        setActiveSessionId(null);
        activeSessionIdRef.current = null;
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete session.");
    }
  };

  const handleSourceClick = (source: any) => {
    setViewerSource(source);
    setIsViewerOpen(true);
  };

  const handleReindex = async (confirm = false) => {
    try {
      const updatedRepo = await reindexRepository(id, confirm);
      setRepo((prev) => (prev ? { ...prev, ...updatedRepo } : prev));
      setShowReindexConfirm(false);
      toast.success("Repository re-indexing started.");
    } catch (err: any) {
      const msg = err?.message || "";
      if (!confirm && err?.status === 400 && msg.includes("confirm=true")) {
        setShowReindexConfirm(true);
        return;
      }
      toast.error(msg || "Failed to re-index repository.");
    }
  };

  const handleRegenerateSummary = async () => {
    if (!repo || isGeneratingSummary) return;
    setIsGeneratingSummary(true);
    try {
      const updatedRepo = await generateRepositorySummary(repo.id);
      setRepo((prev) => (prev ? { ...prev, ...updatedRepo } : prev));
      toast.info("Generating repository summary...");
    } catch (err: any) {
      setIsGeneratingSummary(false);
      toast.error(err?.message || "Failed to trigger summary generation.");
    }
  };

  if (isLoading) {
    return (
      <div className="flex h-screen bg-[var(--background)] items-center justify-center">
        <Loader2 className="animate-spin text-[var(--muted-text)]" size={32} />
      </div>
    );
  }

  if (error || !repo) {
    return (
      <div className="flex h-screen bg-[var(--background)] items-center justify-center flex-col p-4">
        <div className="p-6 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] max-w-md text-center">
          <h2 className="text-[18px] font-semibold text-[var(--primary-text)] mb-2">Error</h2>
          <p className="text-[14px] text-[var(--secondary-text)] mb-6">
            {error || "Repository not found."}
          </p>
          <button
            type="button"
            onClick={() => router.push("/dashboard")}
            className="px-4 py-2 bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] font-medium rounded-[6px] text-[13px] hover:bg-[var(--btn-primary-hover)] transition-colors"
          >
            Back to Dashboard
          </button>
        </div>
      </div>
    );
  }

  const dateStr = new Date(repo.upload_date).toLocaleDateString();
  const badge = statusBadgeConfig[repo.status] || {
    label: repo.status,
    bg: "bg-[var(--surface)]",
    text: "text-[var(--secondary-text)]",
    border: "border-[var(--border)]",
  };
  const badgeLabel =
    repo.status === "partially_indexed" &&
    repo.chunk_count &&
    repo.indexed_chunk_count !== undefined
      ? `Partially Indexed (${repo.indexed_chunk_count}/${repo.chunk_count})`
      : badge.label;

  return (
    <div className="flex h-screen bg-[var(--background)] overflow-hidden">
      <RepoSidebar
        repo={repo}
        chatSessions={chatSessions}
        activeSessionId={activeSessionId}
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        onSelectSession={loadSession}
        onNewSession={handleNewSession}
        onRenameSession={handleRenameSession}
        onDeleteSession={handleDeleteSession}
      />

      <div className="flex-1 flex flex-col overflow-hidden min-w-0">
        {/* Responsive Header */}
        <header className="flex flex-wrap items-center justify-between gap-3 px-4 sm:px-6 min-h-14 py-2.5 border-b border-[var(--border)] bg-[var(--background)] flex-shrink-0">
          <div className="flex items-center gap-3 flex-wrap min-w-0">
            <h1 className="text-[15px] font-semibold text-[var(--primary-text)] truncate">
              {repo.name}
            </h1>
            <div className="flex items-center gap-2 flex-wrap text-[12px] sm:text-[13px] text-[var(--secondary-text)]">
              {repo.file_count !== undefined && (
                <>
                  <span>{repo.file_count} files</span>
                  <span className="text-[var(--placeholder-text)]">•</span>
                </>
              )}
              <span
                className={`px-2 py-0.5 rounded-full ${badge.bg} ${badge.text} text-[11px] font-medium border ${badge.border} flex items-center gap-1.5`}
              >
                {repo.status === "indexing" && <Loader2 size={10} className="animate-spin" />}
                {badgeLabel}
              </span>
              {repo.languages && repo.languages.length > 0 && (
                <>
                  <span className="text-[var(--placeholder-text)] hidden sm:inline">•</span>
                  <span className="hidden sm:inline">{repo.languages.slice(0, 3).join(" • ")}</span>
                </>
              )}
              <span className="text-[var(--placeholder-text)] hidden md:inline">•</span>
              <span className="hidden md:inline">Uploaded {dateStr}</span>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {repo.status === "failed" && (
              <span
                className="text-red-600 dark:text-red-400 text-[12px] mr-1"
                title={repo.error_message || ""}
              >
                Indexing Failed
              </span>
            )}
            <button
              type="button"
              onClick={() => setIsPoliciesOpen(true)}
              className="px-3 py-1.5 rounded-[8px] border border-cyan-500/30 bg-cyan-500/10 text-cyan-700 dark:text-cyan-300 text-[12px] font-medium hover:bg-cyan-500/20 hover:border-cyan-500/50 transition-all flex items-center gap-1.5"
            >
              <ShieldCheck size={14} className="text-cyan-600 dark:text-cyan-400" />
              Review Policies
            </button>
            <button
              type="button"
              onClick={() => setIsCompareOpen(true)}
              className="px-3 py-1.5 rounded-[8px] border border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300 text-[12px] font-medium hover:bg-blue-500/20 hover:border-blue-500/50 transition-all flex items-center gap-1.5"
            >
              <GitCompare size={14} className="text-blue-600 dark:text-blue-400" />
              Compare Architecture
            </button>
            <button
              type="button"
              onClick={() => setIsPullRequestsOpen(true)}
              className="px-3 py-1.5 rounded-[8px] border border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-[12px] font-medium hover:bg-emerald-500/20 hover:border-emerald-500/50 transition-all flex items-center gap-1.5"
            >
              <GitPullRequest size={14} className="text-emerald-600 dark:text-emerald-400" />
              Pull Requests
            </button>
            <button
              type="button"
              onClick={() => {
                setSelectedPrAnalysis(null);
                setIsChangeSetOpen(true);
              }}
              className="px-3 py-1.5 rounded-[8px] border border-indigo-500/30 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 text-[12px] font-medium hover:bg-indigo-500/20 hover:border-indigo-500/50 transition-all flex items-center gap-1.5"
            >
              <Flame size={14} className="text-indigo-600 dark:text-indigo-400" />
              Analyze Changes
            </button>
            <button
              type="button"
              onClick={() => handleReindex(false)}
              disabled={repo.status === "indexing"}
              className="px-3 py-1.5 rounded-[8px] border border-[var(--border)] text-[var(--secondary-text)] text-[12px] hover:text-[var(--primary-text)] hover:bg-[var(--surface)] transition-all disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {repo.status === "indexing" ? "Indexing..." : "Re-index"}
            </button>
          </div>
        </header>

        {/* Readiness notice banners */}
        {repo.status === "partially_indexed" && (
          <div className="bg-amber-500/10 border-b border-amber-500/25 px-6 py-2 flex items-center justify-between text-[12px] text-amber-800 dark:text-amber-300 flex-shrink-0">
            <span>
              ⚠️ <strong>Partially Indexed:</strong> Only {repo.indexed_chunk_count || 0} of{" "}
              {repo.chunk_count || 0} code chunks are embedded. AI responses are grounded only in the indexed portions.
            </span>
            <button
              type="button"
              onClick={() => handleReindex(false)}
              className="underline hover:opacity-80 font-medium ml-4 transition-colors flex-shrink-0"
            >
              Resume Indexing
            </button>
          </div>
        )}
        {(repo.status === "ingested" || repo.status === "completed") && (
          <div className="bg-amber-500/10 border-b border-amber-500/25 px-6 py-2 flex flex-wrap items-center justify-between gap-2 text-[12px] text-amber-800 dark:text-amber-300 flex-shrink-0">
            <span className="flex items-center gap-1.5">
              <Info size={14} className="flex-shrink-0" />
              <span>
                <strong>
                  {repo.status === "ingested"
                    ? "Ingested (AI Spending Kill Switch Active):"
                    : "Ingestion Complete:"}
                </strong>{" "}
                File Explorer, Search, AST Impact Analysis, Change-Set Blast Radius, PR Reviews, and Architecture Comparison are ready.
                {repo.error_message ? ` (${repo.error_message})` : ` ${repo.chunk_count || 0} chunks awaiting embeddings.`}
              </span>
            </span>
            <button
              type="button"
              onClick={() => handleReindex(false)}
              className="underline hover:opacity-80 font-medium transition-colors flex-shrink-0"
            >
              {repo.status === "ingested" ? "Try Re-index" : "Start Indexing"}
            </button>
          </div>
        )}

        {/* Main Content Area */}
        <div className="flex flex-1 overflow-hidden">
          {activeTab === "chat" && (
            <div className="flex-1 flex flex-col overflow-hidden relative">
              <div className="flex-1 overflow-y-auto px-5 sm:px-8 py-8 space-y-10">
                {repo.status === "ingested" && (
                  <div className="p-4 rounded-[12px] bg-amber-500/10 border border-amber-500/25 text-[13px] text-[var(--primary-text)] flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="font-semibold text-amber-800 dark:text-amber-300">
                        AI Chat &amp; Embeddings Paused (Kill Switch Active)
                      </p>
                      <p className="text-[12px] text-[var(--secondary-text)] mt-0.5">
                        Static AST tools remain fully available while AI spending safeguards are enabled.
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setActiveTab("files")}
                        className="px-3 py-1.5 rounded-[8px] border border-[var(--border)] bg-[var(--background)] text-[12px] font-medium hover:bg-[var(--surface-hover)] flex items-center gap-1.5"
                      >
                        <FolderOpen size={13} />
                        Browse Files
                      </button>
                      <button
                        type="button"
                        onClick={() => setIsChangeSetOpen(true)}
                        className="px-3 py-1.5 rounded-[8px] border border-[var(--border)] bg-[var(--background)] text-[12px] font-medium hover:bg-[var(--surface-hover)] flex items-center gap-1.5"
                      >
                        <Flame size={13} />
                        Analyze Changes
                      </button>
                    </div>
                  </div>
                )}

                {messages.length === 0 ? (
                  <div className="flex flex-col items-center justify-center h-full text-center">
                    <div className="w-16 h-16 bg-[var(--surface-hover)] rounded-full flex items-center justify-center mb-6">
                      <Sparkles size={32} className="text-[var(--secondary-text)]" />
                    </div>
                    <h3 className="text-[20px] font-semibold text-[var(--primary-text)] mb-2">
                      Ask anything about {repo.name}
                    </h3>
                    <p className="text-[14px] text-[var(--secondary-text)] max-w-md">
                      CodeBase AI has analyzed your repository. You can ask questions about architecture, logic, or request specific code explanations.
                    </p>
                    <div className="mt-8 flex flex-wrap justify-center gap-2 max-w-2xl">
                      {suggestions.map((q, i) => (
                        <button
                          type="button"
                          key={i}
                          onClick={() => sendMessage(q)}
                          className="px-4 py-2 rounded-[8px] border border-[var(--border)] bg-[var(--surface)] text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:border-[var(--border-hover)] transition-all"
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  <>
                    {messages.map((msg) => (
                      <ChatMessage
                        key={msg.id}
                        message={msg}
                        onSourceClick={handleSourceClick}
                        userInitial={userInitial}
                      />
                    ))}

                    {isStreaming && (
                      <div className="flex items-center gap-2 text-[var(--secondary-text)] text-[12px] animate-pulse">
                        <div
                          className="w-1.5 h-1.5 rounded-full bg-[var(--secondary-text)] animate-bounce"
                          style={{ animationDelay: "0ms" }}
                        />
                        <div
                          className="w-1.5 h-1.5 rounded-full bg-[var(--secondary-text)] animate-bounce"
                          style={{ animationDelay: "150ms" }}
                        />
                        <div
                          className="w-1.5 h-1.5 rounded-full bg-[var(--secondary-text)] animate-bounce"
                          style={{ animationDelay: "300ms" }}
                        />
                      </div>
                    )}

                    <div ref={messagesEndRef} />
                  </>
                )}
              </div>

              <div className="px-5 sm:px-8 pb-6 flex-shrink-0">
                <ChatInput
                  onSend={(msg) => sendMessage(msg)}
                  disabled={isStreaming}
                  repositoryId={repo.id}
                />
              </div>
            </div>
          )}

          {activeTab === "overview" && (
            <div className="flex-1 overflow-y-auto px-5 sm:px-8 py-8">
              <div className="max-w-3xl mx-auto">
                <div className="flex items-center justify-between mb-8 gap-3 flex-wrap">
                  <h2 className="text-[24px] font-bold text-[var(--primary-text)]">
                    Repository Overview
                  </h2>
                  <button
                    type="button"
                    onClick={handleRegenerateSummary}
                    disabled={isGeneratingSummary}
                    className="px-3 py-1.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] text-[var(--secondary-text)] text-[12px] hover:text-[var(--primary-text)] hover:border-[var(--border-hover)] transition-all flex items-center gap-1.5 disabled:opacity-60"
                  >
                    {isGeneratingSummary && <Loader2 size={12} className="animate-spin" />}
                    {isGeneratingSummary ? "Generating..." : "Regenerate Summary"}
                  </button>
                </div>

                {repo.summary ? (
                  <div className="p-6 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] text-[14px] text-[var(--primary-text)]">
                    <div className="whitespace-pre-wrap leading-relaxed">{repo.summary}</div>
                  </div>
                ) : (
                  <div className="text-center py-20 text-[var(--secondary-text)] text-[14px] border border-dashed border-[var(--border)] rounded-[12px]">
                    No summary generated yet. Click &apos;Regenerate Summary&apos; to create one.
                  </div>
                )}
              </div>
            </div>
          )}

          {activeTab === "files" && (
            <div className="flex-1 overflow-y-auto px-5 sm:px-8 py-8 flex">
              <FileExplorer
                repositoryId={repo.id}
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
        </div>
      </div>

      <SourceViewerModal
        isOpen={isViewerOpen}
        onClose={() => setIsViewerOpen(false)}
        repositoryId={id}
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
        repositoryId={id}
        filePath={impactFilePath}
        onNavigateToFile={(fileId, path, line) => {
          setIsImpactOpen(false);
          setViewerSource({ file_id: fileId, path, start_line: line, end_line: line });
          setIsViewerOpen(true);
        }}
      />

      <PullRequestsModal
        isOpen={isPullRequestsOpen}
        onClose={() => setIsPullRequestsOpen(false)}
        repositoryId={id}
        repositoryName={repo.name}
        githubUrl={repo.github_url}
        commitSha={repo.commit_sha}
        onRepositoryUpdated={async () => {
          const updated = await getRepository(id);
          setRepo((prev) => (prev ? { ...prev, ...updated } : prev));
        }}
        onSelectAnalysis={(analysis) => {
          setSelectedPrAnalysis(analysis);
          setIsPullRequestsOpen(false);
          setIsChangeSetOpen(true);
        }}
      />

      <ChangeSetModal
        isOpen={isChangeSetOpen}
        onClose={() => {
          setIsChangeSetOpen(false);
          setSelectedPrAnalysis(null);
        }}
        repositoryId={id}
        initialData={selectedPrAnalysis}
        onNavigateToFile={(fileId, path, line) => {
          setIsChangeSetOpen(false);
          setViewerSource({ file_id: fileId, path, start_line: line, end_line: line });
          setIsViewerOpen(true);
        }}
      />

      <ReviewPoliciesModal
        isOpen={isPoliciesOpen}
        onClose={() => setIsPoliciesOpen(false)}
        repositoryId={id}
      />

      {isCompareOpen && repo && (
        <ArchitectureComparisonModal
          isOpen={isCompareOpen}
          onClose={() => setIsCompareOpen(false)}
          currentRepo={repo}
          onOpenFile={(path) => {
            setIsCompareOpen(false);
            setViewerSource({ path, start_line: 1, end_line: 1 });
            setIsViewerOpen(true);
          }}
        />
      )}

      <ConfirmDialog
        isOpen={showReindexConfirm}
        onClose={() => setShowReindexConfirm(false)}
        onConfirm={() => handleReindex(true)}
        title="Confirm repository re-indexing?"
        description={`This repository contains ${repo.chunk_count ?? "over 150"} code chunks, which exceeds the standard free re-index threshold. Proceed with embedding generation?`}
        confirmText="Confirm Re-index"
        icon="warning"
        isDestructive={false}
      />
    </div>
  );
}

export default function RepositoryPage({ params }: PageProps) {
  const { id } = use(params);
  return (
    <Suspense
      fallback={
        <div className="flex h-screen bg-[var(--background)] items-center justify-center">
          <Loader2 className="animate-spin text-[var(--muted-text)]" size={32} />
        </div>
      }
    >
      <RepositoryWorkspace id={id} />
    </Suspense>
  );
}
