"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import {
  X,
  Loader2,
  GitPullRequest,
  ExternalLink,
  AlertTriangle,
  CheckCircle2,
  HelpCircle,
  Link as LinkIcon,
  Search,
  KeyRound,
  ShieldCheck,
  ChevronRight,
  ChevronLeft,
  Layers,
} from "lucide-react";
import {
  PullRequestItem,
  PullRequestListResponse,
  ChangeSetAnalysisResponse,
  ProvenanceReport,
  listRepositoryPullRequests,
  analyzePullRequestImpact,
  linkRepositoryGithub,
  getRepositoryProvenance,
  getGithubTokenStatus,
  saveGithubToken,
} from "@/lib/api";
import { toast } from "sonner";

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

const PER_PAGE = 20;

export default function PullRequestsModal({
  isOpen,
  onClose,
  repositoryId,
  githubUrl,
  commitSha,
  onSelectAnalysis,
  onRepositoryUpdated,
}: PullRequestsModalProps) {
  const [prState, setPrState] = useState<"open" | "closed" | "all">("open");
  const [page, setPage] = useState(1);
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

  // PAT handling
  const [githubToken, setGithubToken] = useState("");
  const githubTokenRef = useRef(githubToken);
  githubTokenRef.current = githubToken;
  const [hasSavedPat, setHasSavedPat] = useState(false);
  const [isSavingToken, setIsSavingToken] = useState(false);
  const [showTokenInput, setShowTokenInput] = useState(false);

  // Provenance report
  const [provenance, setProvenance] = useState<ProvenanceReport | null>(null);
  const [isVerifyingProvenance, setIsVerifyingProvenance] = useState(false);
  const [provenanceError, setProvenanceError] = useState<string | null>(null);

  // Search filter
  const [searchQuery, setSearchQuery] = useState("");

  // Analysis trigger state
  const [analyzingPrNumber, setAnalyzingPrNumber] = useState<number | null>(null);
  const [analysisError, setAnalysisError] = useState<string | null>(null);

  const fetchPullRequests = useCallback(
    async (targetPage: number) => {
      setIsLoading(true);
      setError(null);
      try {
        const res: PullRequestListResponse = await listRepositoryPullRequests(
          repositoryId,
          prState,
          targetPage,
          PER_PAGE,
          githubTokenRef.current.trim() || undefined
        );
        setPullRequests(res.pull_requests || []);
        setRateLimitInfo({
          remaining: res.rate_limit_remaining,
          reset: res.rate_limit_reset,
        });
      } catch (err: any) {
        setError(err?.message || "Failed to fetch pull requests from GitHub.");
      } finally {
        setIsLoading(false);
      }
    },
    [repositoryId, prState]
  );

  useEffect(() => {
    if (isOpen) {
      getGithubTokenStatus()
        .then((res) => setHasSavedPat(Boolean(res.configured ?? res.has_token)))
        .catch(() => {});

      if (githubUrl) {
        setIsEditingLink(false);
        setLinkInput(githubUrl);
        setCommitShaInput(commitSha || "");
        fetchPullRequests(page);
      } else {
        setIsEditingLink(true);
      }
    } else {
      setError(null);
      setAnalysisError(null);
      setAnalyzingPrNumber(null);
      setProvenance(null);
      setProvenanceError(null);
    }
  }, [isOpen, githubUrl, commitSha, page, fetchPullRequests]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  const handleSaveGithubLink = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!linkInput.trim()) return;

    setIsLinking(true);
    setLinkError(null);
    try {
      await linkRepositoryGithub(repositoryId, linkInput.trim(), commitShaInput.trim() || undefined);
      setIsEditingLink(false);
      if (onRepositoryUpdated) {
        await onRepositoryUpdated();
      }
      setPage(1);
      await fetchPullRequests(1);
    } catch (err: any) {
      setLinkError(err?.message || "Failed to link GitHub repository.");
    } finally {
      setIsLinking(false);
    }
  };

  const handleSavePatToAccount = async () => {
    if (!githubToken.trim()) return;
    setIsSavingToken(true);
    try {
      await saveGithubToken(githubToken.trim());
      setHasSavedPat(true);
      setGithubToken("");
      setShowTokenInput(false);
      toast.success("GitHub PAT encrypted and saved to your account.");
      if (githubUrl) {
        await fetchPullRequests(page);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to save GitHub PAT.");
    } finally {
      setIsSavingToken(false);
    }
  };

  const handleVerifyProvenance = async () => {
    setIsVerifyingProvenance(true);
    setProvenanceError(null);
    try {
      const report = await getRepositoryProvenance(repositoryId, githubToken.trim() || undefined);
      setProvenance(report);
    } catch (err: any) {
      setProvenanceError(err?.message || "Failed to verify repository provenance.");
    } finally {
      setIsVerifyingProvenance(false);
    }
  };

  const handleAnalyzePr = async (pr: PullRequestItem) => {
    setAnalyzingPrNumber(pr.number);
    setAnalysisError(null);
    try {
      const response = await analyzePullRequestImpact(repositoryId, pr.number, {
        maxDepth: 3,
        includeAiExplanation: true,
        githubToken: githubToken.trim() || undefined,
      });
      onSelectAnalysis(response);
    } catch (err: any) {
      setAnalysisError(`Failed to analyze PR #${pr.number}: ${err?.message || "Unknown error"}`);
      setAnalyzingPrNumber(null);
    }
  };

  if (!isOpen) return null;

  const filteredPrs = pullRequests.filter((pr) => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    return (
      pr.title.toLowerCase().includes(q) ||
      pr.number.toString().includes(q) ||
      pr.author?.login.toLowerCase().includes(q)
    );
  });

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[var(--modal-overlay)] backdrop-blur-sm animate-in fade-in duration-200"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="GitHub Pull Requests"
    >
      <div
        className="relative w-full max-w-4xl max-h-[88vh] flex flex-col bg-[var(--modal-bg)] border border-[var(--border)] rounded-[14px] shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b border-[var(--border)] flex items-center justify-between bg-[var(--surface)] gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="p-2 rounded-[10px] bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border border-indigo-500/25 flex-shrink-0">
              <GitPullRequest size={20} />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-[17px] font-semibold text-[var(--primary-text)]">
                  GitHub Pull Requests
                </h2>
                <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25">
                  Read-Only API
                </span>
              </div>
              <p className="text-[12px] text-[var(--secondary-text)] mt-0.5">
                Analyze live pull-request diffs against repository AST baseline dependencies.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-shrink-0">
            {rateLimitInfo?.remaining !== undefined && rateLimitInfo?.remaining !== null && (
              <span
                title="GitHub REST API rate limit quota"
                className="hidden sm:inline-block text-[11px] px-2 py-1 rounded bg-[var(--background)] text-[var(--secondary-text)] border border-[var(--border)]"
              >
                API Quota: <strong className="text-[var(--primary-text)]">{rateLimitInfo.remaining}</strong> left
              </span>
            )}
            <button
              type="button"
              onClick={() => setShowTokenInput((prev) => !prev)}
              className={`p-1.5 rounded-[8px] border text-[12px] flex items-center gap-1 transition-all ${
                showTokenInput || githubToken || hasSavedPat
                  ? "bg-indigo-500/15 border-indigo-500/35 text-indigo-700 dark:text-indigo-300"
                  : "border-[var(--border)] text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
              }`}
              title={hasSavedPat ? "Account PAT saved — click to override for this session" : "Configure GitHub Personal Access Token"}
              aria-label="Configure GitHub Personal Access Token"
            >
              <KeyRound size={15} />
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Pull Requests dialog"
              className="p-1.5 rounded-[8px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Token Input Drawer */}
        {showTokenInput && (
          <div className="px-6 py-3 bg-[var(--background)] border-b border-[var(--border)] space-y-2 text-[12px]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 flex-1 min-w-[220px]">
                <KeyRound size={14} className="text-indigo-600 dark:text-indigo-400 flex-shrink-0" />
                <input
                  type="password"
                  value={githubToken}
                  onChange={(e) => setGithubToken(e.target.value)}
                  placeholder="Optional session PAT (sent via X-GitHub-Token header; never stored in browser)"
                  className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-[6px] px-2.5 py-1.5 text-[11px] font-mono text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-indigo-500"
                />
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => fetchPullRequests(page)}
                  className="px-2.5 py-1 rounded-[6px] bg-indigo-600 text-white text-[11px] font-medium hover:bg-indigo-500 transition-all"
                >
                  Use for Session
                </button>
                <button
                  type="button"
                  onClick={handleSavePatToAccount}
                  disabled={!githubToken.trim() || isSavingToken}
                  className="px-2.5 py-1 rounded-[6px] border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-hover)] text-[var(--primary-text)] text-[11px] font-medium transition-all disabled:opacity-50"
                >
                  {isSavingToken ? "Saving..." : "Save to Account"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setGithubToken("");
                    setShowTokenInput(false);
                  }}
                  className="text-[11px] text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                >
                  Close
                </button>
              </div>
            </div>
            <p className="text-[11px] text-[var(--muted-text)]">
              {hasSavedPat
                ? "An encrypted GitHub PAT is already configured on your account and will be used automatically."
                : "No account PAT configured yet."}{" "}
              <Link href="/settings" className="underline hover:text-[var(--primary-text)]">
                Manage PAT in Settings
              </Link>
            </p>
          </div>
        )}

        {/* Repository GitHub Identity Bar */}
        <div className="px-6 py-2.5 bg-[var(--surface)] border-b border-[var(--border)] flex flex-wrap items-center justify-between gap-2 text-[12px]">
          <div className="flex items-center gap-2 flex-wrap">
            <LinkIcon size={14} className="text-indigo-600 dark:text-indigo-400" />
            <span className="text-[var(--secondary-text)]">Linked GitHub Repo:</span>
            {githubUrl ? (
              <span className="font-semibold text-[var(--primary-text)] font-mono">
                {githubUrl.replace(/^https?:\/\/github\.com\//, "")}
              </span>
            ) : (
              <span className="text-amber-700 dark:text-amber-400 font-medium">Not Linked</span>
            )}
            {commitSha ? (
              <span className="text-[11px] text-[var(--secondary-text)] font-mono bg-[var(--background)] px-2 py-0.5 rounded border border-[var(--border)]">
                Snapshot SHA: {commitSha.slice(0, 8)}
              </span>
            ) : (
              <span className="text-[11px] text-amber-700 dark:text-amber-400 bg-amber-500/10 px-2 py-0.5 rounded border border-amber-500/25">
                No Commit SHA
              </span>
            )}
          </div>
          <div className="flex items-center gap-3">
            {githubUrl && commitSha && (
              <button
                type="button"
                onClick={handleVerifyProvenance}
                disabled={isVerifyingProvenance}
                className="text-[11px] text-emerald-700 dark:text-emerald-400 hover:underline font-medium flex items-center gap-1 disabled:opacity-60"
              >
                {isVerifyingProvenance ? <Loader2 size={12} className="animate-spin" /> : <ShieldCheck size={12} />}
                Verify Provenance
              </button>
            )}
            <button
              type="button"
              onClick={() => setIsEditingLink((prev) => !prev)}
              className="text-[11px] text-indigo-600 dark:text-indigo-400 hover:underline font-medium"
            >
              {isEditingLink ? "Cancel" : githubUrl ? "Edit Link" : "Link GitHub Repo"}
            </button>
          </div>
        </div>

        {/* Provenance Report Drawer */}
        {(provenance || provenanceError) && (
          <div className="px-6 py-3 bg-[var(--background)] border-b border-[var(--border)] text-[12px]">
            {provenanceError ? (
              <div className="flex items-center justify-between text-red-600 dark:text-red-400">
                <span>Provenance check failed: {provenanceError}</span>
                <button
                  type="button"
                  onClick={() => setProvenanceError(null)}
                  className="hover:opacity-70"
                  aria-label="Dismiss provenance error"
                >
                  <X size={14} />
                </button>
              </div>
            ) : provenance ? (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ShieldCheck
                      size={15}
                      className={
                        provenance.is_fully_verified
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-amber-600 dark:text-amber-400"
                      }
                    />
                    <span className="font-semibold text-[var(--primary-text)]">
                      Git Tree Provenance: {provenance.provenance_status}
                    </span>
                    <span className="text-[11px] font-mono text-[var(--secondary-text)]">
                      ({provenance.verified_files_count}/{provenance.total_stored_files} files verified)
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setProvenance(null)}
                    aria-label="Close provenance report"
                    className="text-[var(--muted-text)] hover:text-[var(--primary-text)]"
                  >
                    <X size={14} />
                  </button>
                </div>
                <p className="text-[11px] text-[var(--secondary-text)]">{provenance.summary}</p>
                {(provenance.mismatched_files_count > 0 ||
                  provenance.missing_in_git_count > 0 ||
                  provenance.unstored_blobs_count > 0) && (
                  <p className="text-[11px] text-amber-700 dark:text-amber-400 font-mono">
                    Mismatched: {provenance.mismatched_files_count} • Missing in Git: {provenance.missing_in_git_count} • Unstored blobs: {provenance.unstored_blobs_count}
                  </p>
                )}
              </div>
            ) : null}
          </div>
        )}

        {/* Link / Edit Repo Form */}
        {isEditingLink && (
          <form onSubmit={handleSaveGithubLink} className="p-5 bg-indigo-500/5 border-b border-[var(--border)]">
            <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-1">
              Link Repository to GitHub
            </h4>
            <p className="text-[12px] text-[var(--secondary-text)] mb-3">
              Enter the canonical GitHub repository (e.g.{" "}
              <code className="text-indigo-600 dark:text-indigo-300">owner/repo</code> or{" "}
              <code className="text-indigo-600 dark:text-indigo-300">https://github.com/owner/repo</code>). If known, enter the exact baseline commit SHA of your stored snapshot.
            </p>
            {linkError && (
              <div className="mb-3 p-2 rounded bg-rose-500/10 border border-rose-500/25 text-rose-700 dark:text-rose-300 text-[12px]">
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
                  placeholder="e.g. owner/repo"
                  required
                  className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[8px] px-3 py-1.5 text-[12px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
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
                  placeholder="e.g. 40-char commit SHA"
                  className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[8px] px-3 py-1.5 text-[12px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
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
          <div className="px-6 py-3 border-b border-[var(--border)] flex flex-wrap items-center justify-between gap-3 bg-[var(--background)]">
            <div className="flex items-center gap-1 p-0.5 bg-[var(--surface)] border border-[var(--border)] rounded-[8px]">
              {(["open", "closed", "all"] as const).map((stateOption) => (
                <button
                  type="button"
                  key={stateOption}
                  onClick={() => {
                    setPrState(stateOption);
                    setPage(1);
                  }}
                  className={`px-3 py-1 text-[11px] font-medium rounded-[6px] capitalize transition-all ${
                    prState === stateOption
                      ? "bg-indigo-600 text-white shadow-sm"
                      : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                  }`}
                >
                  {stateOption === "all" ? "All" : `${stateOption} PRs`}
                </button>
              ))}
            </div>

            <div className="relative flex-1 max-w-xs">
              <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--secondary-text)]" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter PR number, title, author..."
                className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-[8px] pl-8 pr-3 py-1 text-[11px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>
        )}

        {/* Analysis Error Alert */}
        {analysisError && (
          <div className="mx-6 mt-4 p-3 rounded-[8px] bg-rose-500/10 border border-rose-500/25 text-rose-700 dark:text-rose-300 text-[12px] flex items-center justify-between">
            <div className="flex items-center gap-2">
              <AlertTriangle size={15} />
              <span>{analysisError}</span>
            </div>
            <button
              type="button"
              onClick={() => setAnalysisError(null)}
              aria-label="Dismiss error"
              className="hover:opacity-70"
            >
              <X size={14} />
            </button>
          </div>
        )}

        {/* PR List Body */}
        <div className="flex-1 overflow-y-auto p-6">
          {isLoading ? (
            <div className="flex flex-col items-center justify-center py-16 text-center">
              <Loader2 size={32} className="text-indigo-600 dark:text-indigo-400 animate-spin mb-3" />
              <h3 className="text-[14px] font-semibold text-[var(--primary-text)]">
                Querying GitHub REST API...
              </h3>
              <p className="text-[12px] text-[var(--secondary-text)]">
                Fetching pull requests and evaluating baseline snapshot consistency.
              </p>
            </div>
          ) : error ? (
            <div className="p-6 rounded-[12px] bg-rose-500/10 border border-rose-500/25 text-center max-w-lg mx-auto">
              <AlertTriangle size={32} className="text-rose-600 dark:text-rose-400 mx-auto mb-2" />
              <h4 className="text-[14px] font-semibold text-rose-700 dark:text-rose-300 mb-1">
                Unable to Fetch Pull Requests
              </h4>
              <p className="text-[12px] text-[var(--secondary-text)] mb-4">{error}</p>
              <div className="flex justify-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowTokenInput(true)}
                  className="px-3 py-1.5 rounded-[8px] bg-indigo-600 hover:bg-indigo-500 text-white text-[12px] font-medium"
                >
                  Configure Access Token
                </button>
                <button
                  type="button"
                  onClick={() => fetchPullRequests(page)}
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
                {searchQuery
                  ? "No pull requests match your search criteria."
                  : `No ${prState} pull requests found on page ${page}.`}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {filteredPrs.map((pr) => {
                const isAnalyzing = analyzingPrNumber === pr.number;
                const consistency = pr.snapshot_consistency;

                return (
                  <div
                    key={pr.number}
                    className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] hover:border-indigo-500/40 transition-all flex flex-col md:flex-row md:items-center justify-between gap-4"
                  >
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap mb-1">
                        <span className="font-mono text-[12px] font-semibold text-indigo-600 dark:text-indigo-400">
                          #{pr.number}
                        </span>
                        <a
                          href={pr.html_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-[14px] font-semibold text-[var(--primary-text)] hover:text-indigo-600 dark:hover:text-indigo-300 transition-colors inline-flex items-center gap-1"
                        >
                          {pr.title}
                          <ExternalLink size={12} className="opacity-60" />
                        </a>
                        <span
                          className={`text-[10px] font-semibold px-2 py-0.5 rounded-full capitalize ${
                            pr.state === "open"
                              ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25"
                              : "bg-purple-500/10 text-purple-700 dark:text-purple-300 border border-purple-500/25"
                          }`}
                        >
                          {pr.state}
                        </span>
                        {pr.draft && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--surface-hover)] text-[var(--secondary-text)] border border-[var(--border)]">
                            Draft
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-3 text-[11px] text-[var(--secondary-text)] flex-wrap">
                        {pr.author && (
                          <span>
                            by <strong>@{pr.author.login}</strong>
                          </span>
                        )}
                        <span className="font-mono">
                          {pr.base.ref} ({pr.base.sha.slice(0, 7)}) → {pr.head.ref} ({pr.head.sha.slice(0, 7)})
                        </span>
                      </div>

                      <div className="mt-2.5 flex items-center gap-2">
                        {consistency?.status === "verified_match" ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-300 text-[11px] font-medium">
                            <CheckCircle2 size={12} className="text-emerald-600 dark:text-emerald-400" />
                            Verified Baseline Match ({pr.base.sha.slice(0, 7)})
                          </span>
                        ) : consistency?.status === "partial_baseline" ? (
                          <span
                            title={consistency.warning || consistency.explanation}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-amber-500/10 border border-amber-500/25 text-amber-700 dark:text-amber-300 text-[11px] font-medium"
                          >
                            <AlertTriangle size={12} className="text-amber-600 dark:text-amber-400" />
                            Partial Baseline ({pr.base.sha.slice(0, 7)} — Unindexed PR Files)
                          </span>
                        ) : consistency?.status === "commit_mismatch" ? (
                          <span
                            title={consistency.explanation}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-amber-500/10 border border-amber-500/25 text-amber-700 dark:text-amber-300 text-[11px] font-medium"
                          >
                            <AlertTriangle size={12} className="text-amber-600 dark:text-amber-400" />
                            Snapshot Mismatch (PR base {pr.base.sha.slice(0, 7)} ≠ Snapshot{" "}
                            {consistency.snapshot_sha?.slice(0, 7)})
                          </span>
                        ) : (
                          <span
                            title={consistency?.explanation}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] bg-[var(--background)] border border-[var(--border)] text-[var(--secondary-text)] text-[11px]"
                          >
                            <HelpCircle size={12} className="text-[var(--muted-text)]" />
                            Unverified Baseline Snapshot (Partial)
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-2 flex-shrink-0">
                      <button
                        type="button"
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

        {/* Pagination Footer */}
        {!isEditingLink && !error && (
          <div className="px-6 py-3 border-t border-[var(--border)] bg-[var(--surface)] flex items-center justify-between text-[12px] text-[var(--secondary-text)]">
            <span>Page {page} • Showing {filteredPrs.length} pull requests</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page <= 1 || isLoading}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-2.5 py-1 rounded-[6px] border border-[var(--border)] bg-[var(--background)] text-[var(--primary-text)] hover:bg-[var(--surface-hover)] disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-1"
              >
                <ChevronLeft size={13} />
                Prev
              </button>
              <button
                type="button"
                disabled={pullRequests.length < PER_PAGE || isLoading}
                onClick={() => setPage((p) => p + 1)}
                className="px-2.5 py-1 rounded-[6px] border border-[var(--border)] bg-[var(--background)] text-[var(--primary-text)] hover:bg-[var(--surface-hover)] disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-1"
              >
                Next
                <ChevronRight size={13} />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
