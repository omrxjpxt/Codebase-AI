"use client";

import { useState, useEffect } from "react";
import {
  X,
  Loader2,
  GitPullRequest,
  ArrowRight,
  AlertTriangle,
  FileCode,
  Layers,
  Sparkles,
  ExternalLink,
  ChevronRight,
  PlusCircle,
  Trash2,
  ShieldAlert,
  ShieldCheck,
  TestTube2,
  HelpCircle,
  FileDiff,
  Flame,
  Info,
  Server,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Slash,
} from "lucide-react";
import {
  ChangeSetAnalysisResponse,
  analyzeChangeSetImpact,
  MergedDependentFile,
} from "@/lib/api";

interface ChangeSetModalProps {
  isOpen: boolean;
  onClose: () => void;
  repositoryId: string;
  onNavigateToFile?: (fileId?: string, filePath?: string, line?: number) => void;
  initialData?: ChangeSetAnalysisResponse | null;
}

const SAMPLE_DIFF_TEMPLATE = `diff --git a/src/models/user.ts b/src/models/user.ts
--- a/src/models/user.ts
+++ b/src/models/user.ts
@@ -10,4 +10,6 @@ export interface UserProfile {
   id: string;
   email: string;
+  role?: string;
+  isVerified?: boolean;
 }
diff --git a/src/api/client.ts b/src/api/client.ts
--- a/src/api/client.ts
+++ b/src/api/client.ts
@@ -24,3 +24,5 @@ export async function fetchUser(id: string): Promise<UserProfile> {
   return request(\`/users/\${id}\`);
 }
`;

export default function ChangeSetModal({
  isOpen,
  onClose,
  repositoryId,
  onNavigateToFile,
  initialData,
}: ChangeSetModalProps) {
  const [inputMode, setInputMode] = useState<"diff" | "manual">("diff");
  const [diffText, setDiffText] = useState("");
  const [manualFiles, setManualFiles] = useState<Array<{ path: string; changeType: string; symbols: string }>>([
    { path: "", changeType: "modified", symbols: "" },
  ]);
  const [maxDepth, setMaxDepth] = useState<number>(3);
  const [includeAi, setIncludeAi] = useState<boolean>(true);

  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [data, setData] = useState<ChangeSetAnalysisResponse | null>(initialData || null);
  const [activeTab, setActiveTab] = useState<
    "blast_radius" | "changed_files" | "ai" | "tests" | "verifications" | "gates" | "limitations"
  >("blast_radius");

  useEffect(() => {
    if (!isOpen) return;
    setError("");
    if (initialData) {
      setData(initialData);
      setActiveTab("blast_radius");
    } else {
      setData(null);
      setActiveTab("blast_radius");
    }
  }, [initialData, isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !isLoading) {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, isLoading, onClose]);

  if (!isOpen) return null;

  const handleAddManualRow = () => {
    setManualFiles((prev) => [...prev, { path: "", changeType: "modified", symbols: "" }]);
  };

  const handleRemoveManualRow = (index: number) => {
    setManualFiles((prev) => prev.filter((_, i) => i !== index));
  };

  const handleManualRowChange = (index: number, field: "path" | "changeType" | "symbols", value: string) => {
    setManualFiles((prev) => {
      const copy = [...prev];
      copy[index] = { ...copy[index], [field]: value };
      return copy;
    });
  };

  const runAnalysis = async () => {
    setIsLoading(true);
    setError("");
    setData(null);

    try {
      const payload: any = {
        max_depth: maxDepth,
        include_ai_explanation: includeAi,
      };

      if (inputMode === "diff") {
        if (!diffText.trim()) {
          setError("Please paste a unified git diff or insert the example diff.");
          setIsLoading(false);
          return;
        }
        payload.diff_text = diffText.trim();
      } else {
        const validFiles = manualFiles
          .map((f) => ({
            path: f.path.trim(),
            change_type: f.changeType,
            symbols: f.symbols
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
          }))
          .filter((f) => f.path.length > 0);

        if (validFiles.length === 0) {
          setError("Please specify at least one changed file path.");
          setIsLoading(false);
          return;
        }
        payload.changed_files = validFiles;
      }

      const res = await analyzeChangeSetImpact(repositoryId, payload);
      setData(res);
      setActiveTab("blast_radius");
    } catch (err: any) {
      setError(err.message || "Failed to analyze change set blast radius.");
    } finally {
      setIsLoading(false);
    }
  };

  const getRiskBadge = (level: string) => {
    switch (level) {
      case "CRITICAL":
        return "bg-rose-500/10 text-rose-700 dark:text-rose-400 border-rose-500/30";
      case "HIGH":
        return "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30";
      case "MEDIUM":
        return "bg-yellow-500/10 text-yellow-700 dark:text-yellow-400 border-yellow-500/30";
      default:
        return "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30";
    }
  };

  const getChangeTypeBadge = (changeType: string) => {
    switch (changeType.toLowerCase()) {
      case "added":
        return "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/25";
      case "deleted":
        return "bg-rose-500/10 text-rose-700 dark:text-rose-400 border-rose-500/25";
      case "renamed":
        return "bg-blue-500/10 text-blue-700 dark:text-blue-400 border-blue-500/25";
      default:
        return "bg-indigo-500/10 text-indigo-700 dark:text-indigo-400 border-indigo-500/25";
    }
  };

  const getCategoryBadge = (category?: string) => {
    switch (category) {
      case "container_infrastructure":
        return "bg-cyan-500/10 text-cyan-700 dark:text-cyan-400 border-cyan-500/25";
      case "ci_workflow":
        return "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/25";
      case "configuration_template":
        return "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/25";
      case "deployment_script":
        return "bg-rose-500/10 text-rose-700 dark:text-rose-400 border-rose-500/25";
      case "package_dependency":
        return "bg-yellow-500/10 text-yellow-700 dark:text-yellow-400 border-yellow-500/25";
      case "compiler_build_config":
        return "bg-violet-500/10 text-violet-700 dark:text-violet-400 border-violet-500/25";
      case "api_route_or_endpoint":
        return "bg-purple-500/10 text-purple-700 dark:text-purple-400 border-purple-500/25";
      case "shared_type_contract":
        return "bg-sky-500/10 text-sky-700 dark:text-sky-400 border-sky-500/25";
      case "stylesheet_or_asset":
        return "bg-pink-500/10 text-pink-700 dark:text-pink-400 border-pink-500/25";
      default:
        return "bg-[var(--surface-hover)] text-[var(--secondary-text)] border-[var(--border)]";
    }
  };

  return (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center bg-[var(--modal-overlay)] backdrop-blur-md p-3 sm:p-6 animate-in fade-in duration-200"
      onClick={() => !isLoading && onClose()}
      role="dialog"
      aria-modal="true"
      aria-label="Change Set Blast Radius Analysis"
    >
      <div
        className="bg-[var(--modal-bg)] border border-[var(--border)] rounded-[14px] w-full max-w-6xl h-full max-h-[94vh] flex flex-col shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b border-[var(--border)] bg-[var(--surface)] flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-10 h-10 rounded-[10px] bg-indigo-500/10 border border-indigo-500/25 flex items-center justify-center text-indigo-600 dark:text-indigo-400 flex-shrink-0">
              <Flame size={20} />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-[17px] font-semibold text-[var(--primary-text)]">
                  {data?.pr_metadata
                    ? `PR #${data.pr_metadata.pr_number} Blast Radius Analysis`
                    : "Git Diff Blast Radius Analysis"}
                </h2>
                <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border border-indigo-500/25">
                  Static Graph + AI
                </span>
                {data?.analysis_completeness === "complete" ? (
                  <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/25">
                    ✓ Verified Baseline
                  </span>
                ) : data?.analysis_completeness === "partial" ? (
                  <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-500/25">
                    ⚠ Partial Analysis
                  </span>
                ) : null}
              </div>
              <p className="text-[12px] text-[var(--secondary-text)] mt-0.5">
                {data?.pr_metadata
                  ? `Analyzing GitHub PR #${data.pr_metadata.pr_number} against the repository snapshot AST dependency graph.`
                  : "Analyze proposed changes, merge multi-file dependent trees, classify risk, and recommend verification."}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 flex-wrap">
            <div className="flex items-center gap-1.5 text-[12px] text-[var(--secondary-text)]">
              <span>Depth:</span>
              <select
                value={maxDepth}
                onChange={(e) => setMaxDepth(Number(e.target.value))}
                className="bg-[var(--background)] border border-[var(--border)] rounded-[6px] px-2 py-1 text-[12px] text-[var(--primary-text)] focus:outline-none"
              >
                <option value={1}>1 hop (Direct only)</option>
                <option value={2}>2 hops</option>
                <option value={3}>3 hops (Recommended)</option>
                <option value={4}>4 hops</option>
                <option value={5}>5 hops (Deep)</option>
              </select>
            </div>

            <label className="flex items-center gap-2 text-[12px] text-[var(--secondary-text)] cursor-pointer select-none">
              <input
                type="checkbox"
                checked={includeAi}
                onChange={(e) => setIncludeAi(e.target.checked)}
                className="rounded border-[var(--border)] bg-[var(--background)] text-indigo-600 focus:ring-0"
              />
              <span className="flex items-center gap-1">
                <Sparkles size={13} className="text-amber-500 dark:text-amber-400" />
                AI Explanation
              </span>
            </label>

            <button
              type="button"
              onClick={onClose}
              aria-label="Close Change Set Modal"
              className="p-1.5 rounded-[8px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all ml-1"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Content Body */}
        {!data && !isLoading ? (
          <div className="flex-1 overflow-y-auto p-6 flex flex-col max-w-4xl mx-auto w-full">
            <div className="flex items-center gap-2 mb-4 p-1 bg-[var(--surface)] border border-[var(--border)] rounded-[10px] w-fit">
              <button
                type="button"
                onClick={() => setInputMode("diff")}
                className={`px-3 py-1.5 text-[12px] font-medium rounded-[8px] transition-all flex items-center gap-1.5 ${
                  inputMode === "diff"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <FileDiff size={14} />
                Paste Unified Diff
              </button>
              <button
                type="button"
                onClick={() => setInputMode("manual")}
                className={`px-3 py-1.5 text-[12px] font-medium rounded-[8px] transition-all flex items-center gap-1.5 ${
                  inputMode === "manual"
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <FileCode size={14} />
                Select Changed Files
              </button>
            </div>

            {inputMode === "diff" ? (
              <div className="flex flex-col flex-1">
                <div className="flex items-center justify-between mb-2">
                  <label className="text-[13px] font-medium text-[var(--primary-text)]">
                    Unified Diff Payload
                  </label>
                  <button
                    type="button"
                    onClick={() => setDiffText(SAMPLE_DIFF_TEMPLATE)}
                    className="text-[11px] px-2.5 py-1 rounded border border-[var(--border)] text-indigo-600 dark:text-indigo-400 hover:bg-[var(--surface)] transition-all"
                  >
                    Insert Example Diff
                  </button>
                </div>
                <textarea
                  value={diffText}
                  onChange={(e) => setDiffText(e.target.value)}
                  placeholder={`diff --git a/src/api.ts b/src/api.ts\n--- a/src/api.ts\n+++ b/src/api.ts\n@@ -10,3 +10,4 @@ export function fetchUser() {\n+  console.log("fetching");\n }`}
                  rows={14}
                  className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-[10px] p-3 text-[12px] font-mono text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-indigo-500 resize-none"
                />
                <p className="text-[11px] text-[var(--secondary-text)] mt-2">
                  Supports standard git diff formats. Detects modified, added, deleted, and renamed files, correlating line ranges with TypeScript/Python AST exports. Max payload: 500 KB.
                </p>
              </div>
            ) : (
              <div className="flex flex-col flex-1">
                <label className="text-[13px] font-medium text-[var(--primary-text)] mb-2">
                  Changed Files &amp; Symbols
                </label>
                <div className="space-y-2 mb-3">
                  {manualFiles.map((row, idx) => (
                    <div key={idx} className="flex flex-wrap sm:flex-nowrap items-center gap-2">
                      <input
                        type="text"
                        value={row.path}
                        onChange={(e) => handleManualRowChange(idx, "path", e.target.value)}
                        placeholder="e.g. src/api/client.ts"
                        className="flex-1 min-w-[180px] bg-[var(--surface)] border border-[var(--border)] rounded-[8px] px-3 py-1.5 text-[12px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
                      />
                      <select
                        value={row.changeType}
                        onChange={(e) => handleManualRowChange(idx, "changeType", e.target.value)}
                        className="bg-[var(--surface)] border border-[var(--border)] rounded-[8px] px-2.5 py-1.5 text-[12px] text-[var(--primary-text)] focus:outline-none"
                      >
                        <option value="modified">Modified</option>
                        <option value="added">Added</option>
                        <option value="deleted">Deleted</option>
                        <option value="renamed">Renamed</option>
                      </select>
                      <input
                        type="text"
                        value={row.symbols}
                        onChange={(e) => handleManualRowChange(idx, "symbols", e.target.value)}
                        placeholder="Optional symbols (comma-separated)"
                        className="w-full sm:w-64 bg-[var(--surface)] border border-[var(--border)] rounded-[8px] px-3 py-1.5 text-[12px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-indigo-500"
                      />
                      {manualFiles.length > 1 && (
                        <button
                          type="button"
                          onClick={() => handleRemoveManualRow(idx)}
                          aria-label="Remove file row"
                          className="p-1.5 text-[var(--secondary-text)] hover:text-rose-500 transition-colors"
                        >
                          <Trash2 size={16} />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={handleAddManualRow}
                  className="flex items-center gap-1.5 text-[12px] text-indigo-600 dark:text-indigo-400 hover:underline w-fit transition-colors mb-4"
                >
                  <PlusCircle size={14} />
                  Add another file
                </button>
              </div>
            )}

            {error && (
              <div className="p-3 mb-4 rounded-[8px] bg-rose-500/10 border border-rose-500/25 text-rose-700 dark:text-rose-400 text-[12px] flex items-center gap-2">
                <AlertTriangle size={15} className="flex-shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <div className="flex items-center justify-end gap-3 mt-4 pt-4 border-t border-[var(--border)]">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-[8px] border border-[var(--border)] text-[var(--secondary-text)] text-[13px] hover:bg-[var(--surface)] transition-all"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={runAnalysis}
                className="px-5 py-2 rounded-[8px] bg-indigo-600 hover:bg-indigo-500 text-white text-[13px] font-medium transition-all flex items-center gap-2"
              >
                <Flame size={15} />
                Analyze Blast Radius
              </button>
            </div>
          </div>
        ) : isLoading ? (
          <div className="flex-1 flex flex-col items-center justify-center p-12 text-center">
            <Loader2 size={36} className="text-indigo-600 dark:text-indigo-400 animate-spin mb-4" />
            <h3 className="text-[16px] font-semibold text-[var(--primary-text)] mb-1">
              Analyzing Change Set Blast Radius
            </h3>
            <p className="text-[13px] text-[var(--secondary-text)] max-w-md">
              Parsing AST trees, resolving imports, merging transitive dependents, computing deterministic risk, and preparing grounded explanation...
            </p>
          </div>
        ) : data ? (
          /* Results View */
          <div className="flex-1 flex flex-col overflow-hidden">
            {/* GitHub Pull Request Metadata Banner */}
            {data.pr_metadata && (
              <div
                className={`px-6 py-3 border-b text-[12px] flex flex-col md:flex-row md:items-center justify-between gap-3 ${
                  data.analysis_completeness === "complete"
                    ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-800 dark:text-emerald-300"
                    : "bg-amber-500/10 border-amber-500/25 text-amber-800 dark:text-amber-300"
                }`}
              >
                <div className="flex items-center gap-2.5 flex-wrap">
                  <GitPullRequest
                    size={16}
                    className={
                      data.analysis_completeness === "complete"
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-amber-600 dark:text-amber-400"
                    }
                  />
                  <span className="font-semibold text-[var(--primary-text)]">
                    GitHub PR #{data.pr_metadata.pr_number}: {data.pr_metadata.title}
                  </span>
                  {data.pr_metadata.author && (
                    <span className="text-[11px] text-[var(--secondary-text)]">
                      by @{data.pr_metadata.author}
                    </span>
                  )}
                  {data.pr_metadata.html_url && (
                    <a
                      href={data.pr_metadata.html_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="hover:underline flex items-center gap-1 text-[11px] text-indigo-600 dark:text-indigo-400 ml-1"
                    >
                      View PR <ExternalLink size={11} />
                    </a>
                  )}
                  <div className="flex items-center gap-1.5 text-[11px] text-[var(--secondary-text)] font-mono ml-2">
                    <span>
                      {data.pr_metadata.base_ref} ({data.pr_metadata.base_sha.slice(0, 7)})
                    </span>
                    <ArrowRight size={11} />
                    <span>
                      {data.pr_metadata.head_ref} ({data.pr_metadata.head_sha.slice(0, 7)})
                    </span>
                  </div>
                </div>

                <div className="flex items-center gap-2 flex-shrink-0">
                  {data.pr_metadata.snapshot_consistency_status && (
                    <span className="px-2 py-0.5 rounded-[6px] bg-[var(--background)] border border-[var(--border)] text-[var(--secondary-text)] font-mono text-[10px]">
                      {data.pr_metadata.snapshot_consistency_status}
                    </span>
                  )}
                  {data.analysis_completeness === "complete" ? (
                    <span className="px-2 py-0.5 rounded-[6px] bg-emerald-500/15 border border-emerald-500/30 text-emerald-700 dark:text-emerald-300 font-medium text-[11px]">
                      ✓ Complete Analysis
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded-[6px] bg-amber-500/15 border border-amber-500/30 text-amber-700 dark:text-amber-300 font-medium text-[11px]">
                      ⚠ Partial Analysis
                    </span>
                  )}
                </div>
              </div>
            )}

            {/* Snapshot Warning */}
            {data.pr_metadata?.consistency_warning && (
              <div className="mx-6 mt-3 p-3 rounded-[8px] bg-amber-500/10 border border-amber-500/25 text-amber-800 dark:text-amber-200 text-[12px] flex items-start gap-2.5">
                <AlertTriangle size={16} className="text-amber-600 dark:text-amber-400 flex-shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold">Baseline Snapshot Warning: </span>
                  {data.pr_metadata.consistency_warning}
                </div>
              </div>
            )}

            {/* Risk Prioritization & Summary Banner */}
            <div className="px-6 py-4 bg-[var(--surface)] border-b border-[var(--border)] flex flex-wrap items-center justify-between gap-4">
              <div className="flex flex-wrap items-center gap-4">
                <div
                  className={`px-3 py-1.5 rounded-[10px] border font-bold text-[14px] flex items-center gap-2 ${getRiskBadge(
                    data.risk_prioritization.risk_level
                  )}`}
                >
                  <ShieldAlert size={18} />
                  <span>{data.risk_prioritization.risk_level}</span>
                  <span className="text-[12px] font-mono opacity-80">
                    ({data.risk_prioritization.score}/100)
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] px-2.5 py-1 rounded-[8px] bg-[var(--background)] border border-[var(--border)] text-[var(--secondary-text)] flex items-center gap-1.5">
                    <Layers size={13} className="text-indigo-600 dark:text-indigo-400" />
                    Code Impact:{" "}
                    <strong className="text-[var(--primary-text)] font-mono">
                      {data.risk_prioritization.code_impact_score ?? 0}/100
                    </strong>
                    <span className="opacity-75 font-semibold text-[10px]">
                      ({data.risk_prioritization.code_impact_level || "LOW"})
                    </span>
                  </span>

                  <span className="text-[11px] px-2.5 py-1 rounded-[8px] bg-[var(--background)] border border-[var(--border)] text-[var(--secondary-text)] flex items-center gap-1.5">
                    <Server size={13} className="text-amber-600 dark:text-amber-400" />
                    Operational Risk:{" "}
                    <strong className="text-[var(--primary-text)] font-mono">
                      {data.risk_prioritization.operational_risk_score ?? 0}/100
                    </strong>
                    <span className="opacity-75 font-semibold text-[10px]">
                      ({data.risk_prioritization.operational_risk_level || "LOW"})
                    </span>
                  </span>
                </div>

                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h4 className="text-[14px] font-semibold text-[var(--primary-text)]">
                      {data.risk_prioritization.summary_headline}
                    </h4>
                    <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-[var(--surface-hover)] text-[var(--secondary-text)] border border-[var(--border)]">
                      Heuristic Priority Index
                    </span>
                  </div>
                  <p className="text-[12px] text-[var(--secondary-text)] mt-0.5">
                    {data.summary.total_blast_radius} affected downstream file(s) (
                    {data.summary.direct_dependents_count} direct,{" "}
                    {data.summary.transitive_dependents_count} transitive) across{" "}
                    {data.summary.changed_files_count} changed file(s) • Max depth:{" "}
                    {data.summary.max_depth_reached}
                  </p>
                </div>
              </div>

              <button
                type="button"
                onClick={() => setData(null)}
                className="px-3 py-1.5 rounded-[8px] border border-[var(--border)] bg-[var(--background)] text-[var(--secondary-text)] text-[12px] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all"
              >
                Edit Changes
              </button>
            </div>

            {/* Score Factors Breakdown Bar */}
            {data.risk_prioritization.factors.length > 0 && (
              <div className="px-6 py-2.5 bg-[var(--background)] border-b border-[var(--border)] flex items-center gap-2 overflow-x-auto text-[11px]">
                <span className="text-[var(--secondary-text)] flex-shrink-0 font-medium">
                  Risk Factors:
                </span>
                {data.risk_prioritization.factors.map((f, i) => (
                  <span
                    key={i}
                    title={f.reason}
                    className="flex-shrink-0 px-2 py-0.5 rounded-[6px] bg-[var(--surface)] border border-[var(--border)] text-[var(--primary-text)] flex items-center gap-1.5"
                  >
                    {f.dimension === "operational" ? (
                      <span className="text-[9px] uppercase font-bold px-1 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300">
                        Ops
                      </span>
                    ) : f.dimension === "boundary" ? (
                      <span className="text-[9px] uppercase font-bold px-1 rounded bg-[var(--surface-hover)] text-[var(--secondary-text)]">
                        Scale
                      </span>
                    ) : (
                      <span className="text-[9px] uppercase font-bold px-1 rounded bg-indigo-500/15 text-indigo-700 dark:text-indigo-300">
                        Code
                      </span>
                    )}
                    <span
                      className={`font-semibold ${
                        f.points < 0
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-indigo-600 dark:text-indigo-400"
                      }`}
                    >
                      {f.points > 0 ? `+${f.points}` : f.points}
                    </span>
                    <span>{f.factor}</span>
                  </span>
                ))}
              </div>
            )}

            {/* Sub-tabs */}
            <div className="flex items-center gap-1 px-6 border-b border-[var(--border)] bg-[var(--surface)] overflow-x-auto flex-shrink-0">
              <button
                type="button"
                onClick={() => setActiveTab("blast_radius")}
                className={`py-3 px-3 text-[13px] font-medium border-b-2 transition-all flex items-center gap-2 whitespace-nowrap ${
                  activeTab === "blast_radius"
                    ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Layers size={14} />
                Merged Blast Radius
                <span className="px-1.5 py-0.5 rounded-full bg-[var(--background)] border border-[var(--border)] text-[10px]">
                  {data.summary.total_blast_radius}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("changed_files")}
                className={`py-3 px-3 text-[13px] font-medium border-b-2 transition-all flex items-center gap-2 whitespace-nowrap ${
                  activeTab === "changed_files"
                    ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <FileCode size={14} />
                Changed Files
                <span className="px-1.5 py-0.5 rounded-full bg-[var(--background)] border border-[var(--border)] text-[10px]">
                  {data.summary.changed_files_count}
                </span>
              </button>

              {data.ai_explanation && (
                <button
                  type="button"
                  onClick={() => setActiveTab("ai")}
                  className={`py-3 px-3 text-[13px] font-medium border-b-2 transition-all flex items-center gap-2 whitespace-nowrap ${
                    activeTab === "ai"
                      ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                      : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                  }`}
                >
                  <Sparkles size={14} className="text-amber-500 dark:text-amber-400" />
                  AI Explanation
                </button>
              )}

              <button
                type="button"
                onClick={() => setActiveTab("tests")}
                className={`py-3 px-3 text-[13px] font-medium border-b-2 transition-all flex items-center gap-2 whitespace-nowrap ${
                  activeTab === "tests"
                    ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <TestTube2 size={14} />
                Suggested Tests
                <span className="px-1.5 py-0.5 rounded-full bg-[var(--background)] border border-[var(--border)] text-[10px]">
                  {data.suggested_tests.length}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("verifications")}
                className={`py-3 px-3 text-[13px] font-medium border-b-2 transition-all flex items-center gap-2 whitespace-nowrap ${
                  activeTab === "verifications"
                    ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <ShieldCheck size={14} />
                Verification Checks
                <span className="px-1.5 py-0.5 rounded-full bg-[var(--background)] border border-[var(--border)] text-[10px]">
                  {data.verification_recommendations?.length || 0}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("gates")}
                className={`py-3 px-3 text-[13px] font-medium border-b-2 transition-all flex items-center gap-2 whitespace-nowrap ${
                  activeTab === "gates"
                    ? "border-cyan-500 text-cyan-600 dark:text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <ShieldAlert
                  size={14}
                  className={
                    data.policy_evaluation && data.policy_evaluation.summary.triggered_count > 0
                      ? "text-rose-600 dark:text-rose-400"
                      : "text-cyan-600 dark:text-cyan-400"
                  }
                />
                Review Gates
                {data.policy_evaluation && (
                  <span
                    className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold ${
                      data.policy_evaluation.summary.triggered_count > 0
                        ? "bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/30"
                        : "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30"
                    }`}
                  >
                    {data.policy_evaluation.summary.triggered_count > 0
                      ? `${data.policy_evaluation.summary.triggered_count} Triggered`
                      : `${data.policy_evaluation.summary.passed_count} Passed`}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("limitations")}
                className={`py-3 px-3 text-[13px] font-medium border-b-2 transition-all flex items-center gap-2 whitespace-nowrap ${
                  activeTab === "limitations"
                    ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <HelpCircle size={14} />
                Analysis Scope &amp; Gaps
                {data.unresolved_dependencies.length > 0 && (
                  <span className="px-1.5 py-0.5 rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300 text-[10px]">
                    {data.unresolved_dependencies.length}
                  </span>
                )}
              </button>
            </div>

            {/* Tab Panels */}
            <div className="flex-1 overflow-y-auto p-6">
              {/* TAB 1: Merged Blast Radius */}
              {activeTab === "blast_radius" && (
                <div>
                  {data.merged_dependents.length === 0 ? (
                    <div className="text-center py-16 text-[var(--secondary-text)]">
                      <Layers size={36} className="mx-auto mb-3 opacity-40" />
                      <p className="text-[14px] font-semibold text-[var(--primary-text)]">
                        No downstream dependents statically detected
                      </p>
                      <p className="text-[12px] max-w-md mx-auto mt-1">
                        The static dependency graph found no imports of these files. Note: dynamic imports, reflection, or runtime events may still exist.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {data.merged_dependents.map((dep: MergedDependentFile, idx: number) => (
                        <div
                          key={idx}
                          className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] hover:border-indigo-500/40 transition-all flex flex-col gap-3"
                        >
                          <div className="flex items-center justify-between gap-2 flex-wrap">
                            <div className="flex items-center gap-2 min-w-0">
                              <span
                                className={`text-[10px] font-bold px-2 py-0.5 rounded-full uppercase tracking-wider ${
                                  dep.relationship === "direct"
                                    ? "bg-indigo-500/10 text-indigo-700 dark:text-indigo-400 border border-indigo-500/25"
                                    : "bg-purple-500/10 text-purple-700 dark:text-purple-400 border border-purple-500/25"
                                }`}
                              >
                                {dep.relationship} (Hop {dep.min_depth})
                              </span>
                              <span className="font-mono text-[13px] font-medium text-[var(--primary-text)] truncate">
                                {dep.path}
                              </span>
                            </div>

                            <button
                              type="button"
                              onClick={() => onNavigateToFile?.(dep.file_id, dep.path, dep.import_lines[0])}
                              className="px-2.5 py-1 rounded-[6px] border border-[var(--border)] bg-[var(--background)] text-[11px] text-indigo-600 dark:text-indigo-400 hover:bg-[var(--surface-hover)] transition-all flex items-center gap-1"
                            >
                              <ExternalLink size={12} />
                              View Source
                            </button>
                          </div>

                          <div className="bg-[var(--background)] rounded-[8px] p-2.5 border border-[var(--border)] text-[12px]">
                            <div className="text-[11px] font-medium text-[var(--secondary-text)] mb-1.5 flex items-center gap-1">
                              <Info size={12} />
                              Impacted because of:
                            </div>
                            <div className="space-y-1.5">
                              {dep.caused_by.map((cause, cIdx) => (
                                <div key={cIdx} className="flex flex-wrap items-center gap-2 text-[11px]">
                                  <span className="font-mono text-indigo-700 dark:text-indigo-300">
                                    {cause.changed_file}
                                  </span>
                                  <ArrowRight size={11} className="text-[var(--secondary-text)]" />
                                  <span className="text-[var(--secondary-text)]">
                                    {cause.relationship} dependency (depth {cause.depth}, line {cause.import_line})
                                  </span>
                                  {cause.changed_symbols && cause.changed_symbols.length > 0 && (
                                    <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 font-mono text-[10px]">
                                      symbols: {cause.changed_symbols.join(", ")}
                                    </span>
                                  )}
                                </div>
                              ))}
                            </div>
                          </div>

                          {dep.dependency_path && dep.dependency_path.length > 1 && (
                            <div className="flex items-center gap-1.5 text-[11px] font-mono text-[var(--secondary-text)] overflow-x-auto">
                              <span className="font-sans font-medium text-[var(--secondary-text)]">Path:</span>
                              {dep.dependency_path.map((node, nIdx) => (
                                <span key={nIdx} className="flex items-center gap-1">
                                  <span
                                    className={
                                      nIdx === dep.dependency_path.length - 1
                                        ? "text-[var(--primary-text)] font-semibold"
                                        : ""
                                    }
                                  >
                                    {node.split("/").pop()}
                                  </span>
                                  {nIdx < dep.dependency_path.length - 1 && (
                                    <ChevronRight size={12} className="text-[var(--secondary-text)]" />
                                  )}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: Changed Files */}
              {activeTab === "changed_files" && (
                <div className="space-y-3">
                  {data.changed_files.map((cf, idx) => (
                    <div
                      key={idx}
                      className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] flex flex-col gap-2.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`text-[10px] font-bold px-2 py-0.5 rounded-full uppercase border ${getChangeTypeBadge(
                              cf.change_type
                            )}`}
                          >
                            {cf.change_type}
                          </span>
                          {cf.category_label && (
                            <span
                              className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border ${getCategoryBadge(
                                cf.category
                              )}`}
                            >
                              {cf.category_label}
                            </span>
                          )}
                          <span className="font-mono text-[13px] font-medium text-[var(--primary-text)]">
                            {cf.path}
                          </span>
                        </div>
                        {cf.is_public_api_modified && (
                          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/25">
                            Public API / Contract Modified
                          </span>
                        )}
                      </div>

                      {cf.classification_reason && (
                        <p className="text-[12px] text-[var(--secondary-text)]">{cf.classification_reason}</p>
                      )}

                      {cf.evidence_details && cf.evidence_details.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 mt-0.5">
                          {cf.evidence_details.map((ev, eIdx) => (
                            <span
                              key={eIdx}
                              className="px-2 py-0.5 rounded bg-[var(--background)] border border-[var(--border)] text-[11px] text-[var(--secondary-text)] font-mono"
                            >
                              • {ev}
                            </span>
                          ))}
                        </div>
                      )}

                      {cf.operational_risks && cf.operational_risks.length > 0 && (
                        <div className="p-2.5 rounded-[8px] bg-amber-500/10 border border-amber-500/25 text-[12px]">
                          <div className="text-[11px] font-semibold text-amber-700 dark:text-amber-300 mb-1 flex items-center gap-1.5">
                            <AlertTriangle size={12} />
                            Operational / Configuration Risks:
                          </div>
                          <ul className="space-y-1 text-[var(--primary-text)] pl-4 list-disc text-[11px]">
                            {cf.operational_risks.map((op, oIdx) => (
                              <li key={oIdx}>{op}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {cf.recommended_validations && cf.recommended_validations.length > 0 && (
                        <div className="p-2.5 rounded-[8px] bg-emerald-500/10 border border-emerald-500/25 text-[12px]">
                          <div className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300 mb-1 flex items-center gap-1.5">
                            <ShieldCheck size={12} />
                            Recommended Validations:
                          </div>
                          <ul className="space-y-1 text-[var(--primary-text)] pl-4 list-disc text-[11px]">
                            {cf.recommended_validations.map((val, vIdx) => (
                              <li key={vIdx}>{val}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {cf.changed_symbols && cf.changed_symbols.length > 0 && (
                        <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                          <span className="text-[11px] text-[var(--secondary-text)]">Changed Symbols:</span>
                          <div className="flex flex-wrap gap-1">
                            {cf.changed_symbols.map((sym, sIdx) => (
                              <span
                                key={sIdx}
                                className="px-2 py-0.5 rounded bg-[var(--background)] border border-[var(--border)] font-mono text-[11px] text-indigo-700 dark:text-indigo-300"
                              >
                                {sym}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}

                      {cf.imports_from_changed_files && cf.imports_from_changed_files.length > 0 && (
                        <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                          <span className="text-[11px] text-[var(--secondary-text)]">
                            Imports from Changed Files:
                          </span>
                          <div className="flex flex-wrap gap-1">
                            {cf.imports_from_changed_files.map((p, pIdx) => (
                              <span
                                key={pIdx}
                                className="px-2 py-0.5 rounded bg-purple-500/10 border border-purple-500/25 font-mono text-[11px] text-purple-700 dark:text-purple-300"
                              >
                                {p.split("/").pop()}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}

                      {cf.diff_snippet && (
                        <div className="mt-2 bg-[var(--background)] rounded-[8px] p-3 border border-[var(--border)] font-mono text-[11px] overflow-x-auto text-[var(--primary-text)]">
                          <pre>{cf.diff_snippet}</pre>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {/* TAB 3: Grounded AI Explanation */}
              {activeTab === "ai" && data.ai_explanation && (
                <div className="space-y-6 max-w-4xl">
                  <div className="p-4 rounded-[10px] bg-indigo-500/10 border border-indigo-500/25">
                    <div className="flex items-center justify-between gap-2 mb-2 flex-wrap">
                      <h4 className="text-[14px] font-semibold text-indigo-700 dark:text-indigo-300 flex items-center gap-2">
                        <Sparkles size={16} />
                        Grounded Change Impact Assessment
                      </h4>
                      {data.ai_explanation.validation_status === "validated" ? (
                        <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border border-emerald-500/30">
                          Evidence Validated ({data.change_set_id})
                        </span>
                      ) : data.ai_explanation.is_fallback ? (
                        <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-400 border border-amber-500/30">
                          Static Evidence Grounded ({data.change_set_id})
                        </span>
                      ) : null}
                    </div>
                    {data.ai_explanation.validation_notes && (
                      <div className="mb-2 p-2 rounded bg-amber-500/10 border border-amber-500/25 text-amber-800 dark:text-amber-300 text-[11px]">
                        ℹ️ {data.ai_explanation.validation_notes}
                      </div>
                    )}
                    <p className="text-[13px] text-[var(--primary-text)] leading-relaxed">
                      {data.ai_explanation.summary}
                    </p>
                  </div>

                  {data.ai_explanation.breaking_risks && data.ai_explanation.breaking_risks.length > 0 && (
                    <div>
                      <h4 className="text-[14px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                        <AlertTriangle size={16} className="text-amber-600 dark:text-amber-400" />
                        Potential Breaking Changes &amp; Contract Regressions
                      </h4>
                      <ul className="space-y-2">
                        {data.ai_explanation.breaking_risks.map((risk, rIdx) => (
                          <li
                            key={rIdx}
                            className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] text-[12px] text-[var(--primary-text)] flex items-start gap-2"
                          >
                            <span className="text-amber-600 dark:text-amber-400 mt-0.5">•</span>
                            <span>{risk}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {data.ai_explanation.component_impacts && data.ai_explanation.component_impacts.length > 0 && (
                    <div>
                      <h4 className="text-[14px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                        <Layers size={16} className="text-indigo-600 dark:text-indigo-400" />
                        Per-Component Downstream Impact
                      </h4>
                      <div className="grid grid-cols-1 gap-3">
                        {data.ai_explanation.component_impacts.map((ci, cIdx) => (
                          <div
                            key={cIdx}
                            className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]"
                          >
                            <div className="font-mono text-[12px] font-semibold text-indigo-700 dark:text-indigo-300 mb-1">
                              {ci.component}
                            </div>
                            <p className="text-[12px] text-[var(--secondary-text)]">{ci.risk}</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {data.ai_explanation.verification_checklist &&
                    data.ai_explanation.verification_checklist.length > 0 && (
                      <div>
                        <h4 className="text-[14px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                          <TestTube2 size={16} className="text-emerald-600 dark:text-emerald-400" />
                          Recommended Verification Checklist
                        </h4>
                        <ul className="space-y-2">
                          {data.ai_explanation.verification_checklist.map((item, vIdx) => (
                            <li
                              key={vIdx}
                              className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] text-[12px] text-[var(--primary-text)] flex items-start gap-2"
                            >
                              <span className="text-emerald-600 dark:text-emerald-400 font-bold mt-0.5">✓</span>
                              <span>{item}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                </div>
              )}

              {/* TAB 4: Suggested Tests */}
              {activeTab === "tests" && (
                <div>
                  <div className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] mb-4 text-[12px] text-[var(--secondary-text)] flex items-center justify-between gap-2 flex-wrap">
                    <span>
                      Tests identified via AST dependency traversal that exercise the changed files or their direct dependents.
                    </span>
                    <span className="text-[11px] font-medium text-amber-700 dark:text-amber-400 px-2 py-0.5 rounded bg-amber-500/10 border border-amber-500/25">
                      Suggested (Not Executed)
                    </span>
                  </div>

                  {data.suggested_tests.length === 0 ? (
                    <div className="text-center py-16 text-[var(--secondary-text)]">
                      <TestTube2 size={36} className="mx-auto mb-3 opacity-40" />
                      <p className="text-[14px] font-semibold text-[var(--primary-text)]">
                        No directly importing test files found
                      </p>
                      <p className="text-[12px] max-w-md mx-auto mt-1">
                        None of the existing test suites directly import the modified modules. Consider adding unit or integration tests for the changed symbols.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {data.suggested_tests.map((t, idx) => (
                        <div
                          key={idx}
                          className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] flex items-center justify-between gap-4"
                        >
                          <div>
                            <div className="font-mono text-[13px] font-medium text-[var(--primary-text)]">
                              {t.path}
                            </div>
                            <p className="text-[12px] text-[var(--secondary-text)] mt-1">{t.reason}</p>
                          </div>
                          <span className="px-2.5 py-1 rounded-[6px] bg-indigo-500/10 border border-indigo-500/25 text-indigo-700 dark:text-indigo-300 text-[11px] font-medium flex-shrink-0">
                            Suggested Test
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 5: Verification Recommendations */}
              {activeTab === "verifications" && (
                <div className="space-y-4">
                  <div className="p-4 rounded-[10px] bg-indigo-500/10 border border-indigo-500/25 flex items-start gap-3">
                    <ShieldCheck size={18} className="text-indigo-600 dark:text-indigo-400 mt-0.5 flex-shrink-0" />
                    <div>
                      <h4 className="text-[13px] font-semibold text-indigo-700 dark:text-indigo-300">
                        Analysis-Only Recommendations &amp; Safety Policy
                      </h4>
                      <p className="text-[12px] text-[var(--secondary-text)] mt-1">
                        {data.checks_execution_policy ||
                          "Untrusted pull-request scripts, shell commands, and Docker builds are never executed automatically. These checks are recommended for developer or CI validation in an isolated environment."}
                      </p>
                      <div className="flex items-center gap-2 mt-2 text-[11px] text-[var(--secondary-text)]">
                        <span className="font-medium text-[var(--primary-text)]">Executed Checks:</span>
                        {data.executed_checks && data.executed_checks.length > 0 ? (
                          <span className="text-emerald-600 dark:text-emerald-400">
                            {data.executed_checks.join(", ")}
                          </span>
                        ) : (
                          <span className="text-[var(--muted-text)] italic">None (analysis-only mode)</span>
                        )}
                      </div>
                    </div>
                  </div>

                  {!data.verification_recommendations || data.verification_recommendations.length === 0 ? (
                    <div className="text-center py-16 text-[var(--secondary-text)]">
                      <ShieldCheck size={36} className="mx-auto mb-3 opacity-40" />
                      <p className="text-[14px] font-semibold text-[var(--primary-text)]">
                        No specific verification checks recommended
                      </p>
                      <p className="text-[12px] max-w-md mx-auto mt-1">
                        Standard testing and review apply. No specialized container, workflow, environment, or script checks were triggered.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {data.verification_recommendations.map((rec, rIdx) => (
                        <div
                          key={rIdx}
                          className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] flex flex-col gap-3"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full uppercase bg-indigo-500/10 text-indigo-700 dark:text-indigo-400 border border-indigo-500/25">
                                {rec.category.replace(/_/g, " ")}
                              </span>
                              <h4 className="text-[13px] font-semibold text-[var(--primary-text)]">
                                {rec.title}
                              </h4>
                            </div>
                            <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/25">
                              {rec.status === "recommended_not_executed"
                                ? "Recommended (Not Executed)"
                                : rec.status}
                            </span>
                          </div>

                          <p className="text-[12px] text-[var(--secondary-text)]">{rec.description}</p>

                          {rec.target_files && rec.target_files.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                              <span className="text-[var(--secondary-text)] font-medium">Target Files:</span>
                              {rec.target_files.map((tf, tIdx) => (
                                <span
                                  key={tIdx}
                                  className="px-2 py-0.5 rounded bg-[var(--background)] border border-[var(--border)] font-mono text-indigo-700 dark:text-indigo-300"
                                >
                                  {tf}
                                </span>
                              ))}
                            </div>
                          )}

                          {rec.execution_notes && (
                            <div className="flex items-start gap-1.5 text-[11px] text-amber-800 dark:text-amber-300 bg-amber-500/10 rounded-[6px] px-2.5 py-1.5 border border-amber-500/25">
                              <ShieldAlert
                                size={13}
                                className="flex-shrink-0 mt-0.5 text-amber-600 dark:text-amber-400"
                              />
                              <span>{rec.execution_notes}</span>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 6: Review Gates & Policies */}
              {activeTab === "gates" && (
                <div className="space-y-6">
                  {data.policy_evaluation ? (
                    <>
                      <div className="flex flex-wrap items-center justify-between p-3 rounded-[8px] border border-[var(--border)] bg-[var(--surface)] text-[12px] gap-2">
                        <div className="flex items-center gap-2 flex-wrap">
                          {data.policy_evaluation.is_authoritative ? (
                            <span className="px-2.5 py-1 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold border border-emerald-500/30 flex items-center gap-1.5 text-[11px]">
                              <ShieldCheck size={13} className="text-emerald-600 dark:text-emerald-400" />
                              Authoritative PR Review Gate
                            </span>
                          ) : data.policy_evaluation.evaluation_mode === "change_set_preview" ? (
                            <span className="px-2.5 py-1 rounded-full bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 font-semibold border border-indigo-500/30 flex items-center gap-1.5 text-[11px]">
                              <ShieldCheck size={13} className="text-indigo-600 dark:text-indigo-400" />
                              Change-Set Preview Gate
                            </span>
                          ) : (
                            <span className="px-2.5 py-1 rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300 font-semibold border border-amber-500/30 flex items-center gap-1.5 text-[11px]">
                              <AlertCircle size={13} className="text-amber-600 dark:text-amber-400" />
                              Simulation / Preview (Non-Authoritative)
                            </span>
                          )}
                          {data.policy_evaluation.target_pr_number && (
                            <span className="text-[var(--secondary-text)]">
                              GitHub PR #{data.policy_evaluation.target_pr_number}
                            </span>
                          )}
                          {data.policy_evaluation.target_commit_sha && (
                            <span className="font-mono text-[11px] text-[var(--muted-text)]">
                              commit {data.policy_evaluation.target_commit_sha.slice(0, 8)}
                            </span>
                          )}
                        </div>
                        <span className="text-[11px] text-[var(--secondary-text)]">
                          {data.policy_evaluation.summary.evaluated_count} active gates •{" "}
                          {data.policy_evaluation.summary.disabled_count || 0} skipped
                        </span>
                      </div>

                      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                        <div className="p-3.5 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] flex flex-col">
                          <span className="text-[11px] text-[var(--secondary-text)] uppercase tracking-wider font-semibold">
                            Total Configured
                          </span>
                          <span className="text-[20px] font-bold text-[var(--primary-text)] mt-1 font-mono">
                            {data.policy_evaluation.summary.total_policies}
                          </span>
                          <span className="text-[11px] text-[var(--secondary-text)] mt-0.5">
                            {data.policy_evaluation.summary.evaluated_count} evaluated
                          </span>
                        </div>

                        <div className="p-3.5 rounded-[10px] bg-[var(--surface)] border border-rose-500/25 flex flex-col">
                          <span className="text-[11px] text-rose-600 dark:text-rose-400 uppercase tracking-wider font-semibold">
                            Triggered
                          </span>
                          <span className="text-[20px] font-bold text-rose-700 dark:text-rose-300 mt-1 font-mono">
                            {data.policy_evaluation.summary.triggered_count}
                          </span>
                          <span className="text-[11px] text-rose-600/80 dark:text-rose-400/80 mt-0.5">
                            {data.policy_evaluation.summary.has_blocking_violations
                              ? "Blocking violations"
                              : "No blocking violations"}
                          </span>
                        </div>

                        <div className="p-3.5 rounded-[10px] bg-[var(--surface)] border border-emerald-500/25 flex flex-col">
                          <span className="text-[11px] text-emerald-600 dark:text-emerald-400 uppercase tracking-wider font-semibold">
                            Passed
                          </span>
                          <span className="text-[20px] font-bold text-emerald-700 dark:text-emerald-300 mt-1 font-mono">
                            {data.policy_evaluation.summary.passed_count}
                          </span>
                          <span className="text-[11px] text-emerald-600/80 dark:text-emerald-400/80 mt-0.5">
                            Active gates satisfied
                          </span>
                        </div>

                        <div className="p-3.5 rounded-[10px] bg-[var(--surface)] border border-amber-500/25 flex flex-col">
                          <span className="text-[11px] text-amber-600 dark:text-amber-400 uppercase tracking-wider font-semibold">
                            Unevaluable
                          </span>
                          <span className="text-[20px] font-bold text-amber-700 dark:text-amber-300 mt-1 font-mono">
                            {data.policy_evaluation.summary.unevaluable_count}
                          </span>
                          <span className="text-[11px] text-amber-600/80 dark:text-amber-400/80 mt-0.5">
                            Missing/unverified data
                          </span>
                        </div>

                        <div className="p-3.5 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] flex flex-col">
                          <span className="text-[11px] text-[var(--secondary-text)] uppercase tracking-wider font-semibold">
                            Disabled
                          </span>
                          <span className="text-[20px] font-bold text-[var(--secondary-text)] mt-1 font-mono">
                            {data.policy_evaluation.summary.disabled_count || 0}
                          </span>
                          <span className="text-[11px] text-[var(--muted-text)] mt-0.5">
                            Skipped (Inactive)
                          </span>
                        </div>
                      </div>

                      <div className="p-3 rounded-[8px] bg-cyan-500/10 border border-cyan-500/25 text-cyan-800 dark:text-cyan-300 text-[12px] flex items-start gap-2.5">
                        <Info size={16} className="text-cyan-600 dark:text-cyan-400 flex-shrink-0 mt-0.5" />
                        <span className="leading-relaxed">
                          {data.policy_evaluation.disclaimer ||
                            "Policies provide deterministic review guidance based on repository configuration and change-set evidence. They do not automatically approve, block, or modify GitHub pull requests."}
                        </span>
                      </div>

                      <div className="space-y-3">
                        <h4 className="text-[14px] font-semibold text-[var(--primary-text)] flex items-center justify-between">
                          <span>Evaluated Review Gate Results</span>
                          <span className="text-[12px] font-normal text-[var(--secondary-text)]">
                            Deterministic analysis output
                          </span>
                        </h4>

                        {data.policy_evaluation.results.map((rule, rIdx) => {
                          const isTriggered = rule.outcome === "triggered";
                          const isUnevaluable = rule.outcome === "unevaluable";
                          const isDisabled = rule.outcome === "disabled" || !rule.is_enabled;

                          const borderColor = isTriggered
                            ? "border-rose-500/35 bg-rose-500/5"
                            : isUnevaluable
                            ? "border-amber-500/35 bg-amber-500/5"
                            : isDisabled
                            ? "border-[var(--border)] bg-[var(--background)] opacity-70"
                            : "border-[var(--border)] bg-[var(--surface)]";

                          const outcomeBadge = isTriggered ? (
                            <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/30 flex items-center gap-1">
                              <XCircle size={12} />
                              TRIGGERED
                            </span>
                          ) : isUnevaluable ? (
                            <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 flex items-center gap-1">
                              <AlertCircle size={12} />
                              UNEVALUABLE
                            </span>
                          ) : isDisabled ? (
                            <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-[var(--surface-hover)] text-[var(--secondary-text)] border border-[var(--border)] flex items-center gap-1">
                              <Slash size={12} />
                              DISABLED
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 flex items-center gap-1">
                              <CheckCircle2 size={12} />
                              PASSED
                            </span>
                          );

                          return (
                            <div
                              key={rIdx}
                              className={`p-4 rounded-[10px] border ${borderColor} space-y-2.5 transition-all`}
                            >
                              <div className="flex items-start justify-between gap-3">
                                <div className="space-y-1">
                                  <div className="flex items-center gap-2.5 flex-wrap">
                                    <span className="text-[14px] font-semibold text-[var(--primary-text)]">
                                      {rule.name}
                                    </span>
                                    {outcomeBadge}
                                    <span className="px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-[var(--background)] text-[var(--secondary-text)] border border-[var(--border)]">
                                      {rule.severity}
                                    </span>
                                    <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-[var(--background)] text-[var(--muted-text)] border border-[var(--border)]">
                                      {rule.rule_type}
                                    </span>
                                  </div>
                                  <p className="text-[12px] text-[var(--secondary-text)] leading-relaxed">
                                    {rule.explanation}
                                  </p>
                                </div>
                              </div>

                              {/* Configured Condition vs Observed Value (Canonical Contract) */}
                              <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px]">
                                {rule.configured_condition && (
                                  <span className="px-2 py-0.5 rounded bg-[var(--background)] border border-[var(--border)] font-mono text-[var(--primary-text)]">
                                    Config: {rule.configured_condition}
                                  </span>
                                )}
                                {rule.observed_value !== undefined && rule.observed_value !== null && (
                                  <span
                                    className={`px-2 py-0.5 rounded border font-mono ${
                                      isTriggered
                                        ? "bg-rose-500/15 border-rose-500/30 text-rose-700 dark:text-rose-300 font-semibold"
                                        : "bg-[var(--background)] border-[var(--border)] text-[var(--primary-text)]"
                                    }`}
                                  >
                                    Observed:{" "}
                                    {typeof rule.observed_value === "object"
                                      ? JSON.stringify(rule.observed_value)
                                      : String(rule.observed_value)}
                                  </span>
                                )}
                              </div>

                              {/* Actual Evidence List (Canonical Contract) */}
                              {rule.actual_evidence && rule.actual_evidence.length > 0 && (
                                <div className="pt-2 border-t border-[var(--border)] space-y-1.5">
                                  <span className="text-[11px] font-medium text-[var(--secondary-text)]">
                                    Technical Evidence ({rule.actual_evidence.length} items):
                                  </span>
                                  <div className="space-y-1 max-h-36 overflow-y-auto">
                                    {rule.actual_evidence.map((ev, eIdx) => (
                                      <div
                                        key={eIdx}
                                        className="text-[11px] font-mono bg-[var(--background)] p-1.5 rounded border border-[var(--border)] text-[var(--primary-text)]"
                                      >
                                        {typeof ev === "string" ? ev : JSON.stringify(ev)}
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              )}

                              {rule.recommended_action && (
                                <div className="p-2.5 rounded-[6px] bg-indigo-500/10 border border-indigo-500/25 text-[12px] text-indigo-800 dark:text-indigo-300 flex items-start gap-2">
                                  <ArrowRight
                                    size={14}
                                    className="text-indigo-600 dark:text-indigo-400 flex-shrink-0 mt-0.5"
                                  />
                                  <span>
                                    <strong>Recommended Action:</strong> {rule.recommended_action}
                                  </span>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </>
                  ) : (
                    <div className="py-12 text-center border border-dashed border-[var(--border)] rounded-xl p-6 bg-[var(--surface)]">
                      <ShieldCheck size={36} className="mx-auto mb-2 text-[var(--muted-text)]" />
                      <h4 className="text-[14px] font-medium text-[var(--primary-text)] mb-1">
                        No review policies configured for this repository
                      </h4>
                      <p className="text-[12px] text-[var(--secondary-text)] max-w-md mx-auto">
                        Repository owners can configure review gates via the <strong>Review Policies</strong> button in the repository header.
                      </p>
                    </div>
                  )}
                </div>
              )}

              {/* TAB 7: Limitations */}
              {activeTab === "limitations" && (
                <div className="space-y-6">
                  <div>
                    <h4 className="text-[14px] font-semibold text-[var(--primary-text)] mb-3">
                      Static Analysis Boundaries
                    </h4>
                    <ul className="space-y-2">
                      {data.limitations.map((lim, idx) => (
                        <li
                          key={idx}
                          className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] text-[12px] text-[var(--secondary-text)] flex items-start gap-2"
                        >
                          <span className="text-indigo-600 dark:text-indigo-400 mt-0.5">•</span>
                          <span>{lim}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  {data.unresolved_dependencies.length > 0 && (
                    <div>
                      <h4 className="text-[14px] font-semibold text-[var(--primary-text)] mb-3">
                        Unresolved Dynamic &amp; Non-Literal Imports ({data.unresolved_dependencies.length})
                      </h4>
                      <div className="space-y-2">
                        {data.unresolved_dependencies.map((unres, idx) => (
                          <div
                            key={idx}
                            className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] text-[12px] flex items-center justify-between gap-2 flex-wrap"
                          >
                            <div>
                              <span className="font-mono text-[var(--primary-text)] font-medium">
                                {unres.source_file}:{unres.line}
                              </span>
                              <span className="text-[var(--secondary-text)] ml-2">
                                import {unres.specifier}
                              </span>
                            </div>
                            <span className="text-[11px] text-amber-700 dark:text-amber-400">
                              {unres.reason}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
