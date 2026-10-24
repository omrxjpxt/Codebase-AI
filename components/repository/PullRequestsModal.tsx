"use client";

import { useState, useEffect } from "react";
import {
  X,
  Loader2,
  GitPullRequest,
  ExternalLink,
  ArrowRight,
  AlertTriangle,
  CheckCircle2,
  HelpCircle,
  Link as LinkIcon,
  Search,
  Filter,
  KeyRound,
  ShieldCheck,
  ShieldAlert,
  ChevronRight,
  Layers,
  Sparkles
} from "lucide-react";
import {
  PullRequestItem,
  PullRequestListResponse,
  ChangeSetAnalysisResponse,
  listRepositoryPullRequests,
  analyzePullRequestImpact,
  linkRepositoryGithub
} from "@/lib/api";

interface PullRequestsModalProps {
  isOpen: boolean;
  onClose: () => void;
  repositoryId: string;
  repositoryName: string;
  githubUrl: string | null;
  commitSha?: string | null;
  onSelectAnalysis: (analysis: ChangeSetAnalysisResponse) => void;
  onRepositoryUpdated?: () => void;
}

export default function PullRequestsModal({
  isOpen,
  onClose,
  repositoryId,
  repositoryName,
  githubUrl,
  commitSha,
  onSelectAnalysis,
  onRepositoryUpdated
}: PullRequestsModalProps) {
  const [prState, setPrState] = useState<"open" | "closed" | "all">("open");
  const [pullRequests, setPullRequests] = useState<PullRequestItem[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rateLimitInfo, setRateLimitInfo] = useState<{ remaining?: number | null; reset?: number | null } | null>(null);

  // Link GitHub Repo form
  const [isEditingLink, setIsEditingLink] = useState(!githubUrl);
  const [linkInput, setLinkInput] = useState(githubUrl || "");
  const [commitShaInput, setCommitShaInput] = useState(commitSha || "");
  const [isLinking, setIsLinking] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(null);

  // Optional manual PAT token input for rate-limiting or private repos
  const [githubToken, setGithubToken] = useState("");
  const [showTokenInput, setShowTokenInput] = useState(false);

  // Search filter
  const [searchQuery, setSearchQuery] = useState("");

  // Analysis trigger state
  const [analyzingPrNumber, setAnalyzingPrNumber] = useState<number | null>(null);
  const [analysisError, setAnalysisError] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen) {
      if (githubUrl) {
        setIsEditingLink(false);
        setLinkInput(githubUrl);
        setCommitShaInput(commitSha || "");
        fetchPullRequests();
      } else {
        setIsEditingLink(true);
      }
    } else {
      setError(null);
      setAnalysisError(null);
      setAnalyzingPrNumber(null);
    }
  }, [isOpen, githubUrl, prState]);

  const fetchPullRequests = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const res: PullRequestListResponse = await listRepositoryPullRequests(
        repositoryId,
        prState,
        1,
        30,
        githubToken.trim() || undefined
      );
      setPullRequests(res.pull_requests || []);
      setRateLimitInfo({
        remaining: res.rate_limit_remaining,
        reset: res.rate_limit_reset
      });
    } catch (err: any) {
      setError(err?.message || "Failed to fetch pull requests from GitHub.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleSaveGithubLink = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!linkInput.trim()) return;

    setIsLinking(true);
    setLinkError(null);
    try {
      await linkRepositoryGithub(repositoryId, linkInput.trim(), commitShaInput.trim() || undefined);
      setIsEditingLink(false);
      if (onRepositoryUpdated) {
        onRepositoryUpdated();
      }
      await fetchPullRequests();
    } catch (err: any) {
      setLinkError(err?.message || "Failed to link GitHub repository.");
    } finally {
      setIsLinking(false);
    }
  };

  const handleAnalyzePr = async (pr: PullRequestItem) => {
    setAnalyzingPrNumber(pr.number);
    setAnalysisError(null);
    try {
      const response = await analyzePullRequestImpact(repositoryId, pr.number, {
        maxDepth: 3,
        includeAiExplanation: true,
        githubToken: githubToken.trim() || undefined
      });
      // Hand off to parent which opens the ChangeSetModal with bound PR metadata
      onSelectAnalysis(response);
    } catch (err: any) {
      setAnalysisError(`Failed to analyze PR #${pr.number}: ${err?.message || "Unknown error"}`);
      setAnalyzingPrNumber(null);
    }
  };

  if (!isOpen) return null;

  const filteredPrs = pullRequests.filter(pr => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    return (
      pr.title.toLowerCase().includes(q) ||
      pr.number.toString().includes(q) ||
      pr.author?.login.toLowerCase().includes(q)
    );
  });

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="relative w-full max-w-4xl max-h-[85vh] flex flex-col bg-[var(--surface-modal)] border border-[var(--border)] rounded-[14px] shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 border-b border-[var(--border)] flex items-center justify-between bg-[var(--surface)]">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-[10px] bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
              <GitPullRequest size={20} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-[17px] font-semibold text-[var(--primary-text)]">
                  GitHub Pull Requests
                </h2>
                <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/25">
                  Read-Only API
                </span>
              </div>
              <p className="text-[12px] text-[var(--secondary-text)] mt-0.5">
                Analyze live pull-request diffs against repository AST baseline dependencies.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {rateLimitInfo?.remaining !== undefined && rateLimitInfo?.remaining !== null && (
              <span
                title="GitHub REST API rate limit quota"
                className="text-[11px] px-2 py-1 rounded bg-[var(--surface-hover)] text-[var(--secondary-text)] border border-[var(--border)]"
              >
                API Quota: <strong className="text-[var(--primary-text)]">{rateLimitInfo.remaining}</strong> left
              </span>
            )}
            <button
              onClick={() => setShowTokenInput(prev => !prev)}
              className={`p-1.5 rounded-[8px] border text-[12px] flex items-center gap-1 transition-all ${
                showTokenInput || githubToken
                  ? "bg-indigo-500/20 border-indigo-500/40 text-indigo-300"
                  : "border-[var(--border)] text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
              }`}
              title="Configure Personal Access Token (for private repositories or higher rate limits)"
            >
              <KeyRound size={15} />
            </button>
            <button
              onClick={onClose}
              className="p-1.5 rounded-[8px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Token Input Drawer */}
        {showTokenInput && (
          <div className="px-6 py-2.5 bg-black/40 border-b border-[var(--border)] flex items-center justify-between gap-3 text-[12px]">
            <div className="flex items-center gap-2 flex-1 max-w-lg">
              <KeyRound size={14} className="text-indigo-400 flex-shrink-0" />
              <input
                type="password"
                value={githubToken}
                onChange={(e) => setGithubToken(e.target.value)}
                placeholder="GitHub Personal Access Token (PAT) — stored server-side only"
                className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-[6px] px-2.5 py-1 text-[11px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
              />
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => fetchPullRequests()}
                className="px-2.5 py-1 rounded-[6px] bg-indigo-600 text-white text-[11px] font-medium hover:bg-indigo-500 transition-all"
              >
                Apply Token
              </button>
              <button
                onClick={() => {
                  setGithubToken("");
                  setShowTokenInput(false);
                }}
                className="text-[11px] text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
              >
                Clear
              </button>
            </div>
          </div>
        )}

        {/* Repository GitHub Identity Bar */}
        <div className="px-6 py-2.5 bg-[var(--surface)]/70 border-b border-[var(--border)] flex items-center justify-between text-[12px]">
          <div className="flex items-center gap-2">
            <LinkIcon size={14} className="text-indigo-400" />
            <span className="text-[var(--secondary-text)]">Linked GitHub Repo:</span>
            {githubUrl ? (
              <span className="font-semibold text-[var(--primary-text)] font-mono">
                {githubUrl.replace(/^https?:\/\/github\.com\//, "")}
              </span>
            ) : (
              <span className="text-amber-400 font-medium">Not Linked</span>
            )}
            {commitSha ? (
              <span className="text-[11px] text-[var(--secondary-text)] font-mono bg-[var(--surface-hover)] px-2 py-0.5 rounded border border-[var(--border)]">
                Snapshot SHA: {commitSha.slice(0, 8)}
              </span>
            ) : (
              <span className="text-[11px] text-amber-400/80 bg-amber-500/10 px-2 py-0.5 rounded border border-amber-500/20">
                No Commit SHA
              </span>
            )}
          </div>
          <button
            onClick={() => setIsEditingLink(prev => !prev)}
            className="text-[11px] text-indigo-400 hover:text-indigo-300 font-medium hover:underline"
          >
            {isEditingLink ? "Cancel" : githubUrl ? "Edit Link" : "Link GitHub Repo"}
          </button>
        </div>

        {/* Link / Edit Repo Form */}
        {isEditingLink && (
          <form onSubmit={handleSaveGithubLink} className="p-5 bg-indigo-950/20 border-b border-indigo-900/40">
            <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-1">
              Link Repository to GitHub
            </h4>
            <p className="text-[12px] text-[var(--secondary-text)] mb-3">
              Enter the canonical GitHub repository (e.g. <code className="text-indigo-300">samayapp/samay</code> or <code className="text-indigo-300">https://github.com/samayapp/samay</code>). If known, enter the exact baseline commit SHA of your stored snapshot.
            </p>
            {linkError && (
              <div className="mb-3 p-2 rounded bg-rose-500/15 border border-rose-500/30 text-rose-300 text-[12px]">
                {linkError}
              </div>
            )}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
              <div>
                <label className="block text-[11px] font-medium text-[var(--secondary-text)] mb-1">
                  GitHub URL or owner/repo *
                </label>
                <input
                  type="text"
                  value={linkInput}
                  onChange={(e) => setLinkInput(e.target.value)}
                  placeholder="e.g. samayapp/samay"
                  required
                  className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-[8px] px-3 py-1.5 text-[12px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-[var(--secondary-text)] mb-1">
                  Baseline Commit SHA (Optional)
                </label>
                <input
                  type="text"
                  value={commitShaInput}
                  onChange={(e) => setCommitShaInput(e.target.value)}
                  placeholder="e.g. c0326cb3db6f54ba9dbba7e1086e24619965a398"
                  className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-[8px] px-3 py-1.5 text-[12px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              {githubUrl && (
                <button
                  type="button"
                  onClick={() => setIsEditingLink(false)}
                  className="px-3 py-1.5 rounded-[8px] border border-[var(--border)] text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                >
                  Cancel
                </button>
              )}
              <button
                type="submit"
                disabled={isLinking || !linkInput.trim()}
                className="px-4 py-1.5 rounded-[8px] bg-indigo-600 hover:bg-indigo-500 text-white text-[12px] font-medium transition-all flex items-center gap-1.5 disabled:opacity-50"
              >
                {isLinking && <Loader2 size={13} className="animate-spin" />}
                Save GitHub Link
              </button>
            </div>
          </form>
        )}

        {/* PR Controls & Filter Bar */}
        {!isEditingLink && (
          <div className="px-6 py-3 border-b border-[var(--border)] flex flex-wrap items-center justify-between gap-3 bg-[var(--surface)]/40">
            {/* State filter buttons */}
            <div className="flex items-center gap-1 p-0.5 bg-[var(--surface)] border border-[var(--border)] rounded-[8px]">
              <button
                onClick={() => setPrState("open")}
                className={`px-3 py-1 text-[11px] font-medium rounded-[6px] transition-all ${
                  prState === "open"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                Open PRs
              </button>
              <button
                onClick={() => setPrState("closed")}
                className={`px-3 py-1 text-[11px] font-medium rounded-[6px] transition-all ${
                  prState === "closed"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                Closed PRs
              </button>
              <button
                onClick={() => setPrState("all")}
                className={`px-3 py-1 text-[11px] font-medium rounded-[6px] transition-all ${
                  prState === "all"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                All
              </button>
            </div>

            {/* Search */}
            <div className="relative flex-1 max-w-xs">
              <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--secondary-text)]" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search PR number, title, author..."
                className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-[8px] pl-8 pr-3 py-1 text-[11px] text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>
        )}

        {/* Analysis Error Alert */}
        {analysisError && (
          <div className="mx-6 mt-4 p-3 rounded-[8px] bg-rose-500/15 border border-rose-500/30 text-rose-300 text-[12px] flex items-center justify-between">
            <div className="flex items-center gap-2">
              <AlertTriangle size={15} />
              <span>{analysisError}</span>
            </div>
            <button onClick={() => setAnalysisError(null)} className="text-rose-300 hover:text-white">
              <X size={14} />
            </button>
          </div>
        )}

        {/* PR List Body */}
        <div className="flex-1 overflow-y-auto p-6">
          {isLoading ? (
            <div className="flex flex-col items-center justify-center py-16 text-center">
              <Loader2 size={32} className="text-indigo-400 animate-spin mb-3" />
              <h3 className="text-[14px] font-semibold text-[var(--primary-text)]">
                Querying GitHub REST API...
              </h3>
              <p className="text-[12px] text-[var(--secondary-text)]">
                Fetching pull requests and evaluating baseline snapshot consistency.
              </p>
            </div>
          ) : error ? (
            <div className="p-6 rounded-[12px] bg-rose-950/20 border border-rose-900/40 text-center max-w-lg mx-auto">
              <AlertTriangle size={32} className="text-rose-400 mx-auto mb-2" />
              <h4 className="text-[14px] font-semibold text-rose-300 mb-1">
                Unable to Fetch Pull Requests
              </h4>
              <p className="text-[12px] text-rose-200/80 mb-4">{error}</p>
              <div className="flex justify-center gap-2">
                <button
                  onClick={() => setShowTokenInput(true)}
                  className="px-3 py-1.5 rounded-[8px] bg-indigo-600 hover:bg-indigo-500 text-white text-[12px] font-medium"
                >
                  Configure Access Token
                </button>
                <button
                  onClick={() => fetchPullRequests()}
                  className="px-3 py-1.5 rounded-[8px] border border-[var(--border)] text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                >
                  Retry
                </button>
              </div>
            </div>
          ) : filteredPrs.length === 0 ? (
            <div className="text-center py-16 text-[var(--secondary-text)]">
              <GitPullRequest size={36} className="mx-auto mb-2 opacity-40" />
              <h4 className="text-[14px] font-medium text-[var(--primary-text)] mb-1">
                No Pull Requests Found
              </h4>
              <p className="text-[12px]">
                {searchQuery ? "No pull requests match your search criteria." : `No ${prState} pull requests found in this repository.`}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {filteredPrs.map((pr) => {
                const isAnalyzing = analyzingPrNumber === pr.number;
                const consistency = pr.snapshot_consistency;
                const isConsistent = consistency?.is_consistent;

                return (
                  <div
                    key={pr.number}
                    className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] hover:border-indigo-500/40 transition-all flex flex-col md:flex-row md:items-center justify-between gap-4"
                  >
                    <div className="flex-1">
                      <div className="flex items-center gap-2 flex-wrap mb-1">
                        <span className="font-mono text-[12px] font-semibold text-indigo-400">
                          #{pr.number}
                        </span>
                        <a
                          href={pr.html_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-[14px] font-semibold text-[var(--primary-text)] hover:text-indigo-300 transition-colors inline-flex items-center gap-1"
                        >
                          {pr.title}
                          <ExternalLink size={12} className="opacity-60" />
                        </a>
                        <span
                          className={`text-[10px] font-semibold px-2 py-0.5 rounded-full capitalize ${
                            pr.state === "open"
                              ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/25"
                              : "bg-purple-500/15 text-purple-300 border border-purple-500/25"
                          }`}
                        >
                          {pr.state}
                        </span>
                        {pr.draft && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-500/15 text-slate-400 border border-slate-500/25">
                            Draft
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-3 text-[11px] text-[var(--secondary-text)] flex-wrap">
                        {pr.author && (
                          <span>by <strong>@{pr.author.login}</strong></span>
                        )}
                        <span className="font-mono">
                          {pr.base.ref} ({pr.base.sha.slice(0, 7)}) → {pr.head.ref} ({pr.head.sha.slice(0, 7)})
                        </span>
                      </div>

                      {/* Snapshot Consistency Badge */}
                      <div className="mt-2.5 flex items-center gap-2">
                        {consistency?.status === "verified_match" ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-emerald-500/10 border border-emerald-500/25 text-emerald-300 text-[11px] font-medium">
                            <CheckCircle2 size={12} className="text-emerald-400" />
                            Verified Baseline Match ({pr.base.sha.slice(0, 7)})
                          </span>
                        ) : consistency?.status === "partial_baseline" ? (
                          <span
                            title={consistency.warning || consistency.explanation}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-amber-500/10 border border-amber-500/25 text-amber-300 text-[11px] font-medium"
                          >
                            <AlertTriangle size={12} className="text-amber-400" />
                            Partial Baseline ({pr.base.sha.slice(0, 7)} — Unindexed PR Files)
                          </span>
                        ) : consistency?.status === "commit_mismatch" ? (
                          <span
                            title={consistency.explanation}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-amber-500/10 border border-amber-500/25 text-amber-300 text-[11px] font-medium"
                          >
                            <AlertTriangle size={12} className="text-amber-400" />
                            Snapshot Mismatch (PR base {pr.base.sha.slice(0, 7)} ≠ Snapshot {consistency.snapshot_sha?.slice(0, 7)})
                          </span>
                        ) : (
                          <span
                            title={consistency?.explanation}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-slate-500/10 border border-slate-500/25 text-slate-300 text-[11px]"
                          >
                            <HelpCircle size={12} className="text-slate-400" />
                            Unverified Baseline Snapshot (Partial)
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 flex-shrink-0">
                      <button
                        onClick={() => handleAnalyzePr(pr)}
                        disabled={analyzingPrNumber !== null}
                        className={`px-3.5 py-2 rounded-[8px] text-[12px] font-medium transition-all flex items-center gap-1.5 shadow-sm ${
                          isAnalyzing
                            ? "bg-indigo-600/50 text-white cursor-wait"
                            : "bg-indigo-600 hover:bg-indigo-500 text-white"
                        }`}
                      >
                        {isAnalyzing ? (
                          <>
                            <Loader2 size={13} className="animate-spin" />
                            <span>Analyzing Blast Radius...</span>
                          </>
                        ) : (
                          <>
                            <Layers size={14} />
                            <span>Analyze Blast Radius</span>
                            <ChevronRight size={14} className="opacity-70" />
                          </>
                        )}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
