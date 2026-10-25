"use client";

import React, { useState, useEffect } from "react";
import {
  X,
  GitCompare,
  GitCommit,
  Layers,
  ArrowRight,
  ShieldAlert,
  AlertTriangle,
  Info,
  CheckCircle2,
  RefreshCw,
  Sparkles,
  FileCode,
  FilePlus,
  FileMinus,
  FileEdit,
  ExternalLink,
  Cpu,
  Server,
  FolderGit2,
  Boxes,
  HelpCircle,
  Eye,
} from "lucide-react";
import {
  RepositoryDetail,
  ArchitectureComparisonResponse,
  ArchitectureDriftIndicator,
  FileChangeItem,
  SymbolChangeItem,
  DependencyEdgeChangeItem,
  compareRepositoryArchitectures,
  fetchApi,
} from "@/lib/api";
import { toast } from "sonner";

interface ArchitectureComparisonModalProps {
  isOpen: boolean;
  onClose: () => void;
  currentRepo: RepositoryDetail;
  onOpenFile?: (path: string) => void;
}

export default function ArchitectureComparisonModal({
  isOpen,
  onClose,
  currentRepo,
  onOpenFile,
}: ArchitectureComparisonModalProps) {
  const [candidateRepos, setCandidateRepos] = useState<RepositoryDetail[]>([]);
  const [selectedCandidateId, setSelectedCandidateId] = useState<string>("");
  const [includeAi, setIncludeAi] = useState<boolean>(false);
  const [isLoadingRepos, setIsLoadingRepos] = useState<boolean>(false);
  const [isComparing, setIsComparing] = useState<boolean>(false);
  const [comparison, setComparison] = useState<ArchitectureComparisonResponse | null>(null);
  const [activeTab, setActiveTab] = useState<
    "overview" | "files_symbols" | "dependencies" | "infra_api" | "coverage" | "ai"
  >("overview");
  const [fileFilter, setFileFilter] = useState<string>("all");

  // Load available repositories for candidate selector
  useEffect(() => {
    if (!isOpen) return;

    const loadCandidates = async () => {
      setIsLoadingRepos(true);
      try {
        const repos: RepositoryDetail[] = await fetchApi("/repositories");
        // Filter out current repo
        const otherRepos = repos.filter((r) => r.id !== currentRepo.id);
        setCandidateRepos(otherRepos);
        if (otherRepos.length > 0 && !selectedCandidateId) {
          // Default to a repo with matching name prefix if available (e.g. samay-exact)
          const currPrefix = currentRepo.name.split("-")[0].toLowerCase();
          const match = otherRepos.find((r) => r.name.toLowerCase().startsWith(currPrefix));
          setSelectedCandidateId(match ? match.id : otherRepos[0].id);
        }
      } catch (err: any) {
        toast.error("Failed to load candidate repositories: " + (err.message || err));
      } finally {
        setIsLoadingRepos(false);
      }
    };

    loadCandidates();
  }, [isOpen, currentRepo.id]);

  const handleRunComparison = async (overrideCandidateId?: string) => {
    const targetId = overrideCandidateId || selectedCandidateId;
    if (!targetId) {
      toast.error("Please select a candidate repository to compare.");
      return;
    }

    setIsComparing(true);
    try {
      const res = await compareRepositoryArchitectures(currentRepo.id, targetId, includeAi);
      setComparison(res);
      setActiveTab("overview");
      toast.success("Architecture comparison completed!");
    } catch (err: any) {
      toast.error("Comparison failed: " + (err.message || err));
    } finally {
      setIsComparing(false);
    }
  };

  if (!isOpen) return null;

  const severityBadge = (severity: string) => {
    switch (severity) {
      case "high":
        return {
          bg: "bg-rose-950/60",
          text: "text-rose-400",
          border: "border-rose-900/60",
          icon: <ShieldAlert size={13} className="text-rose-400" />,
        };
      case "medium":
        return {
          bg: "bg-amber-950/60",
          text: "text-amber-400",
          border: "border-amber-900/60",
          icon: <AlertTriangle size={13} className="text-amber-400" />,
        };
      case "low":
        return {
          bg: "bg-blue-950/60",
          text: "text-blue-400",
          border: "border-blue-900/60",
          icon: <Info size={13} className="text-blue-400" />,
        };
      default:
        return {
          bg: "bg-zinc-900",
          text: "text-zinc-400",
          border: "border-zinc-800",
          icon: <CheckCircle2 size={13} className="text-zinc-400" />,
        };
    }
  };

  const filteredFiles = (comparison?.file_changes || []).filter((f) => {
    if (fileFilter === "all") return true;
    if (fileFilter === "modified") return f.change_type === "modified";
    if (fileFilter === "added") return f.change_type === "added";
    if (fileFilter === "removed") return f.change_type === "removed";
    if (fileFilter === "coverage_only") return f.change_type === "coverage_only";
    return true;
  });

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="bg-[var(--surface)] border border-[var(--border)] rounded-[16px] w-full max-w-6xl h-[92vh] flex flex-col shadow-2xl overflow-hidden">
        {/* Modal Header */}
        <div className="px-6 py-4 border-b border-[var(--border)] flex items-center justify-between bg-[var(--surface-hover)]/30">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-[10px] bg-cyan-500/10 border border-cyan-500/20 flex items-center justify-center text-cyan-400">
              <GitCompare size={18} />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-[17px] font-semibold text-[var(--primary-text)]">
                  Architecture Comparison & Drift Analysis
                </h2>
                {comparison && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-cyan-950/60 border border-cyan-900/60 text-cyan-400">
                    {comparison.comparison_mode_label}
                  </span>
                )}
              </div>
              <p className="text-[12px] text-[var(--secondary-text)]">
                Compare structural drift, API contracts, dependency fan-in/fan-out, and infrastructure boundaries across snapshots.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-[8px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all"
          >
            <X size={18} />
          </button>
        </div>

        {/* Comparison Selector Control Bar */}
        <div className="px-6 py-3 border-b border-[var(--border)] bg-[var(--surface)] flex flex-wrap items-center justify-between gap-4 text-[13px]">
          <div className="flex items-center gap-3 flex-wrap">
            {/* Baseline Badge */}
            <div className="flex items-center gap-2 px-3 py-1.5 rounded-[8px] bg-zinc-900 border border-zinc-800">
              <span className="text-[11px] font-semibold text-zinc-400 uppercase tracking-wider">Baseline:</span>
              <span className="font-medium text-[var(--primary-text)]">{currentRepo.name}</span>
              {currentRepo.commit_sha && (
                <span className="font-mono text-[11px] text-zinc-400 bg-black/40 px-1.5 py-0.5 rounded">
                  {currentRepo.commit_sha.slice(0, 8)}
                </span>
              )}
            </div>

            <ArrowRight size={14} className="text-zinc-500" />

            {/* Candidate Selector */}
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-semibold text-zinc-400 uppercase tracking-wider">Candidate:</span>
              <select
                value={selectedCandidateId}
                onChange={(e) => setSelectedCandidateId(e.target.value)}
                disabled={isLoadingRepos || isComparing || candidateRepos.length === 0}
                className="px-3 py-1.5 rounded-[8px] bg-[var(--surface-hover)] border border-[var(--border)] text-[var(--primary-text)] text-[13px] focus:outline-none focus:border-cyan-500 disabled:opacity-50"
              >
                {candidateRepos.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} {r.commit_sha ? `(${r.commit_sha.slice(0, 8)})` : ""} — {r.file_count || 0} files
                  </option>
                ))}
              </select>
            </div>

            {/* AI Explanation Toggle */}
            <label className="flex items-center gap-2 cursor-pointer text-[12px] text-zinc-400 hover:text-zinc-300 ml-2 select-none">
              <input
                type="checkbox"
                checked={includeAi}
                onChange={(e) => setIncludeAi(e.target.checked)}
                className="rounded border-zinc-700 bg-zinc-900 text-cyan-500 focus:ring-0"
              />
              <span className="flex items-center gap-1">
                <Sparkles size={12} className={includeAi ? "text-cyan-400" : "text-zinc-500"} />
                AI Explanation
              </span>
            </label>
          </div>

          {/* Action Button */}
          <button
            onClick={() => handleRunComparison()}
            disabled={isComparing || !selectedCandidateId}
            className="px-4 py-1.5 rounded-[8px] bg-cyan-600 hover:bg-cyan-500 text-white font-medium text-[13px] flex items-center gap-2 transition-all shadow-md shadow-cyan-900/20 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {isComparing ? (
              <>
                <RefreshCw size={14} className="animate-spin" />
                Analyzing Drift...
              </>
            ) : (
              <>
                <GitCompare size={14} />
                Compare Architecture
              </>
            )}
          </button>
        </div>

        {/* Content Body */}
        {comparison ? (
          <div className="flex-1 flex flex-col overflow-hidden">
            {/* Verdict Status Banner */}
            <div
              className={`px-6 py-2.5 border-b text-[12px] flex items-start gap-3 flex-shrink-0 ${
                comparison.coverage_summary.coverage_verdict === "coverage_difference"
                  ? "bg-amber-950/40 border-amber-900/50 text-amber-300"
                  : comparison.coverage_summary.coverage_verdict === "genuine_drift"
                  ? "bg-cyan-950/40 border-cyan-900/50 text-cyan-300"
                  : comparison.coverage_summary.coverage_verdict === "identical_snapshots"
                  ? "bg-emerald-950/40 border-emerald-900/50 text-emerald-300"
                  : "bg-purple-950/40 border-purple-900/50 text-purple-300"
              }`}
            >
              <div className="mt-0.5 flex-shrink-0">
                {comparison.coverage_summary.coverage_verdict === "coverage_difference" ? (
                  <AlertTriangle size={15} />
                ) : comparison.coverage_summary.coverage_verdict === "identical_snapshots" ? (
                  <CheckCircle2 size={15} />
                ) : (
                  <Info size={15} />
                )}
              </div>
              <div className="flex-1">
                <div className="font-semibold uppercase tracking-wider text-[11px] mb-0.5">
                  {comparison.coverage_summary.coverage_verdict === "coverage_difference" && "Source Coverage Difference at Identical Commit"}
                  {comparison.coverage_summary.coverage_verdict === "genuine_drift" && "Genuine Snapshot Drift Across Commits"}
                  {comparison.coverage_summary.coverage_verdict === "identical_snapshots" && "Identical Snapshots (Zero Drift)"}
                  {comparison.coverage_summary.coverage_verdict === "cross_repository" && "Cross-Repository Comparative Findings"}
                </div>
                <div>{comparison.coverage_summary.verdict_explanation}</div>
              </div>
            </div>

            {/* Metric Summary Ribbon */}
            <div className="px-6 py-3 border-b border-[var(--border)] bg-[var(--surface-hover)]/20 grid grid-cols-2 md:grid-cols-5 gap-3 text-[12px] flex-shrink-0">
              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Stored Files</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)] flex items-center justify-between">
                  <span>{comparison.metrics.baseline_file_count} → {comparison.metrics.candidate_file_count}</span>
                  <span className="text-[11px] font-normal text-zinc-400">
                    ~{comparison.metrics.modified_files_count} mod
                  </span>
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Exported Contracts</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)] flex items-center gap-1.5">
                  <span className="text-emerald-400">+{comparison.metrics.added_exports_count}</span>
                  <span className="text-rose-400">-{comparison.metrics.removed_exports_count}</span>
                  <span className="text-amber-400 font-normal text-[11px]">~{comparison.metrics.modified_exports_count} mod</span>
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Dependency Edges</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)] flex items-center gap-1.5">
                  <span className="text-emerald-400">+{comparison.metrics.added_dependency_edges_count}</span>
                  <span className="text-rose-400">-{comparison.metrics.removed_dependency_edges_count}</span>
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">API Route Inventory</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)]">
                  {comparison.metrics.baseline_api_routes_count} → {comparison.metrics.candidate_api_routes_count}
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Cycles & Unresolved</div>
                <div className="text-[14px] font-semibold flex items-center gap-2">
                  <span className={comparison.metrics.cycles_detected_in_candidate > 0 ? "text-rose-400" : "text-emerald-400"}>
                    {comparison.metrics.cycles_detected_in_candidate} cycles
                  </span>
                  <span className="text-[11px] font-normal text-zinc-400">
                    {comparison.metrics.candidate_unresolved_imports_count} unres
                  </span>
                </div>
              </div>
            </div>

            {/* Sub-Tabs Navigation */}
            <div className="px-6 border-b border-[var(--border)] flex items-center gap-2 bg-[var(--surface)] text-[13px] flex-shrink-0">
              <button
                onClick={() => setActiveTab("overview")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 ${
                  activeTab === "overview"
                    ? "border-cyan-500 text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Cpu size={14} />
                Overview & Indicators
                {comparison.drift_indicators.length > 0 && (
                  <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-zinc-800 text-zinc-300">
                    {comparison.drift_indicators.length}
                  </span>
                )}
              </button>

              <button
                onClick={() => setActiveTab("files_symbols")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 ${
                  activeTab === "files_symbols"
                    ? "border-cyan-500 text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <FileCode size={14} />
                Files & Exports
                <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-zinc-800 text-zinc-300">
                  {comparison.file_changes.length}
                </span>
              </button>

              <button
                onClick={() => setActiveTab("dependencies")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 ${
                  activeTab === "dependencies"
                    ? "border-cyan-500 text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Layers size={14} />
                Dependency Shifts
                <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-zinc-800 text-zinc-300">
                  {comparison.dependency_edge_changes.length}
                </span>
              </button>

              <button
                onClick={() => setActiveTab("infra_api")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 ${
                  activeTab === "infra_api"
                    ? "border-cyan-500 text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Server size={14} />
                Infrastructure & APIs
                <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-zinc-800 text-zinc-300">
                  {comparison.infrastructure_changes.length + comparison.api_route_changes.added.length}
                </span>
              </button>

              <button
                onClick={() => setActiveTab("coverage")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 ${
                  activeTab === "coverage"
                    ? "border-cyan-500 text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <FolderGit2 size={14} />
                Coverage & Provenance
              </button>

              <button
                onClick={() => setActiveTab("ai")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 ${
                  activeTab === "ai"
                    ? "border-cyan-500 text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Sparkles size={14} className="text-cyan-400" />
                AI Architecture Summary
              </button>
            </div>

            {/* Tab Panes */}
            <div className="flex-1 overflow-y-auto p-6 space-y-6">
              {/* TAB 1: OVERVIEW & INDICATORS */}
              {activeTab === "overview" && (
                <div className="space-y-6">
                  {/* Indicators Section */}
                  <div>
                    <h3 className="text-[14px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Cpu size={16} className="text-cyan-400" />
                      Deterministic Architecture Drift Indicators ({comparison.drift_indicators.length})
                    </h3>

                    {comparison.drift_indicators.length === 0 ? (
                      <div className="p-6 rounded-[12px] border border-dashed border-[var(--border)] text-center text-zinc-400 text-[13px]">
                        No architecture drift indicators triggered between these snapshots.
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        {comparison.drift_indicators.map((ind) => {
                          const badge = severityBadge(ind.severity);
                          return (
                            <div
                              key={ind.id}
                              className="p-4 rounded-[12px] bg-[var(--surface-hover)]/30 border border-[var(--border)] hover:border-zinc-700 transition-all flex flex-col justify-between"
                            >
                              <div>
                                <div className="flex items-center justify-between gap-2 mb-2">
                                  <span
                                    className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider border flex items-center gap-1 ${badge.bg} ${badge.text} ${badge.border}`}
                                  >
                                    {badge.icon}
                                    {ind.severity}
                                  </span>
                                  <span className="font-mono text-[11px] text-zinc-400">
                                    {ind.indicator_type}
                                  </span>
                                </div>
                                <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-1">
                                  {ind.title}
                                </h4>
                                <p className="text-[12px] text-[var(--secondary-text)] mb-3">
                                  {ind.description}
                                </p>
                              </div>

                              {ind.evidence && ind.evidence.length > 0 && (
                                <div className="pt-2 border-t border-[var(--border)]/60 text-[11px] text-zinc-400 space-y-1">
                                  {ind.evidence.map((ev, i) => (
                                    <div key={i} className="flex items-start gap-1.5 font-mono">
                                      <span className="text-cyan-500">•</span>
                                      <span>{ev}</span>
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* Summary Notes */}
                  <div className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] text-[12px] space-y-2">
                    <div className="font-semibold text-[var(--primary-text)] flex items-center gap-1.5">
                      <HelpCircle size={14} className="text-zinc-400" />
                      About Architecture Drift Analysis
                    </div>
                    <p className="text-[var(--secondary-text)] leading-relaxed">
                      This analysis evaluates AST dependency graphs, exported interfaces, and infrastructure configurations deterministically.
                      Observed shifts in module fan-in, contract changes, or circular dependency introductions are reported as technical evidence
                      to guide engineering review.
                    </p>
                  </div>
                </div>
              )}

              {/* TAB 2: FILES & SYMBOLS */}
              {activeTab === "files_symbols" && (
                <div className="space-y-6">
                  {/* File Filter Controls */}
                  <div className="flex items-center justify-between gap-4 flex-wrap">
                    <div className="flex items-center gap-1.5 bg-zinc-900 p-1 rounded-[8px] border border-zinc-800 text-[12px]">
                      {["all", "modified", "added", "removed", "coverage_only"].map((filter) => (
                        <button
                          key={filter}
                          onClick={() => setFileFilter(filter)}
                          className={`px-3 py-1 rounded-[6px] capitalize transition-all ${
                            fileFilter === filter
                              ? "bg-cyan-950/80 text-cyan-300 font-medium"
                              : "text-zinc-400 hover:text-zinc-200"
                          }`}
                        >
                          {filter.replace("_", " ")}
                        </button>
                      ))}
                    </div>
                    <span className="text-[12px] text-zinc-400">
                      Showing {filteredFiles.length} of {comparison.file_changes.length} file changes
                    </span>
                  </div>

                  {/* Files List */}
                  <div className="space-y-2">
                    {filteredFiles.length === 0 ? (
                      <div className="p-8 rounded-[12px] border border-dashed border-[var(--border)] text-center text-zinc-400 text-[13px]">
                        No files matching this filter.
                      </div>
                    ) : (
                      filteredFiles.map((f, i) => (
                        <div
                          key={i}
                          className="px-4 py-3 rounded-[10px] bg-[var(--surface-hover)]/20 border border-[var(--border)] flex items-center justify-between gap-4 text-[12px]"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            {f.change_type === "modified" && <FileEdit size={16} className="text-amber-400 flex-shrink-0" />}
                            {f.change_type === "added" && <FilePlus size={16} className="text-emerald-400 flex-shrink-0" />}
                            {f.change_type === "removed" && <FileMinus size={16} className="text-rose-400 flex-shrink-0" />}
                            {f.change_type === "coverage_only" && <FolderGit2 size={16} className="text-zinc-400 flex-shrink-0" />}

                            <div className="min-w-0">
                              <div className="font-mono font-medium text-[var(--primary-text)] truncate">
                                {f.path}
                              </div>
                              <div className="text-[11px] text-[var(--secondary-text)] flex items-center gap-2 mt-0.5">
                                <span className="text-zinc-400">{f.category_label}</span>
                                <span>•</span>
                                <span>{f.details}</span>
                              </div>
                            </div>
                          </div>

                          <div className="flex items-center gap-2 flex-shrink-0">
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase ${
                                f.change_type === "modified"
                                  ? "bg-amber-950/60 text-amber-400 border border-amber-900/60"
                                  : f.change_type === "added"
                                  ? "bg-emerald-950/60 text-emerald-400 border border-emerald-900/60"
                                  : f.change_type === "removed"
                                  ? "bg-rose-950/60 text-rose-400 border border-rose-900/60"
                                  : "bg-zinc-800 text-zinc-400"
                              }`}
                            >
                              {f.change_type}
                            </span>
                            {onOpenFile && (
                              <button
                                onClick={() => onOpenFile(f.path)}
                                className="p-1 rounded text-zinc-400 hover:text-cyan-400 hover:bg-zinc-800 transition-colors"
                                title="Open in Source Viewer"
                              >
                                <Eye size={14} />
                              </button>
                            )}
                          </div>
                        </div>
                      ))
                    )}
                  </div>

                  {/* Exported Symbol Changes */}
                  <div className="pt-4 border-t border-[var(--border)]">
                    <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Boxes size={15} className="text-cyan-400" />
                      Changed Exported Symbols & Contracts ({comparison.symbol_changes.length})
                    </h4>

                    {comparison.symbol_changes.length === 0 ? (
                      <div className="p-4 rounded-[10px] bg-[var(--surface-hover)]/20 border border-[var(--border)] text-zinc-400 text-[12px]">
                        No exported classes, functions, or interface changes detected across analyzed files.
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[12px]">
                        {comparison.symbol_changes.map((sym, i) => (
                          <div
                            key={i}
                            className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] flex items-start justify-between gap-3"
                          >
                            <div>
                              <div className="font-mono font-semibold text-[var(--primary-text)] flex items-center gap-2">
                                <span>{sym.symbol_name}</span>
                                <span className="text-[10px] font-normal text-zinc-400 px-1.5 py-0.2 rounded bg-zinc-800">
                                  {sym.symbol_kind}
                                </span>
                              </div>
                              <div className="text-[11px] text-zinc-400 font-mono mt-1 truncate max-w-sm">
                                {sym.file_path}
                              </div>
                              <div className="text-[11px] text-[var(--secondary-text)] mt-1">
                                {sym.details}
                              </div>
                            </div>
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase flex-shrink-0 ${
                                sym.change_type === "added"
                                  ? "bg-emerald-950/60 text-emerald-400 border border-emerald-900/60"
                                  : sym.change_type === "removed"
                                  ? "bg-rose-950/60 text-rose-400 border border-rose-900/60"
                                  : "bg-amber-950/60 text-amber-400 border border-amber-900/60"
                              }`}
                            >
                              {sym.change_type}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* TAB 3: DEPENDENCY GRAPH SHIFTS */}
              {activeTab === "dependencies" && (
                <div className="space-y-6">
                  {/* Cycles Banner */}
                  {comparison.dependency_cycles.length > 0 && (
                    <div className="p-4 rounded-[12px] bg-rose-950/30 border border-rose-900/50 text-[12px] space-y-2">
                      <div className="font-semibold text-rose-400 flex items-center gap-2">
                        <AlertTriangle size={15} />
                        Circular Dependency Cycles Detected ({comparison.dependency_cycles.length})
                      </div>
                      <div className="space-y-1.5 font-mono text-[11px] text-rose-200">
                        {comparison.dependency_cycles.map((cyc, i) => (
                          <div key={i} className="p-2 rounded bg-black/40 border border-rose-900/40">
                            {cyc.map((p) => p.split("/").pop()).join(" → ")}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Edges Added & Removed */}
                  <div>
                    <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Layers size={15} className="text-cyan-400" />
                      Dependency Edges Added & Removed ({comparison.dependency_edge_changes.length})
                    </h4>

                    {comparison.dependency_edge_changes.length === 0 ? (
                      <div className="p-6 rounded-[12px] border border-dashed border-[var(--border)] text-center text-zinc-400 text-[13px]">
                        No import edges added or removed between snapshots.
                      </div>
                    ) : (
                      <div className="space-y-2 text-[12px]">
                        {comparison.dependency_edge_changes.map((edge, i) => (
                          <div
                            key={i}
                            className="px-4 py-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] flex items-center justify-between gap-4"
                          >
                            <div className="min-w-0 font-mono text-[11px] flex items-center gap-2 flex-wrap">
                              <span className="text-[var(--primary-text)] font-semibold truncate max-w-xs">
                                {edge.importer_path}
                              </span>
                              <ArrowRight size={13} className="text-zinc-500 flex-shrink-0" />
                              <span className="text-cyan-300 font-semibold truncate max-w-xs">
                                {edge.target_path}
                              </span>
                              {edge.imported_symbols.length > 0 && (
                                <span className="text-zinc-400 text-[10px] bg-zinc-800 px-1.5 py-0.5 rounded font-sans">
                                  symbols: {edge.imported_symbols.slice(0, 3).join(", ")}
                                </span>
                              )}
                            </div>
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase flex-shrink-0 ${
                                edge.change_type === "added"
                                  ? "bg-emerald-950/60 text-emerald-400 border border-emerald-900/60"
                                  : "bg-rose-950/60 text-rose-400 border border-rose-900/60"
                              }`}
                            >
                              {edge.change_type}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Unresolved Imports */}
                  {comparison.unresolved_import_changes && (
                    <div className="pt-4 border-t border-[var(--border)]">
                      <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-2 flex items-center gap-2">
                        <HelpCircle size={15} className="text-zinc-400" />
                        Unresolved Relative Imports
                      </h4>
                      <div className="text-[12px] text-zinc-400">
                        Candidate has {comparison.unresolved_import_changes.candidate_count || 0} unresolved imports
                        (Baseline had {comparison.unresolved_import_changes.baseline_count || 0}).
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* TAB 4: INFRASTRUCTURE & APIS */}
              {activeTab === "infra_api" && (
                <div className="space-y-6">
                  {/* API Routes */}
                  <div>
                    <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Server size={15} className="text-cyan-400" />
                      API Route Inventory Changes
                    </h4>

                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-[12px]">
                      {/* Added */}
                      <div className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)]">
                        <div className="font-semibold text-emerald-400 mb-2">
                          Added Routes ({comparison.api_route_changes.added.length})
                        </div>
                        {comparison.api_route_changes.added.length === 0 ? (
                          <div className="text-zinc-500 text-[11px]">None</div>
                        ) : (
                          <div className="space-y-1 font-mono text-[11px] text-zinc-300">
                            {comparison.api_route_changes.added.map((r, i) => (
                              <div key={i} className="truncate">• {r}</div>
                            ))}
                          </div>
                        )}
                      </div>

                      {/* Removed */}
                      <div className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)]">
                        <div className="font-semibold text-rose-400 mb-2">
                          Removed Routes ({comparison.api_route_changes.removed.length})
                        </div>
                        {comparison.api_route_changes.removed.length === 0 ? (
                          <div className="text-zinc-500 text-[11px]">None</div>
                        ) : (
                          <div className="space-y-1 font-mono text-[11px] text-zinc-300">
                            {comparison.api_route_changes.removed.map((r, i) => (
                              <div key={i} className="truncate">• {r}</div>
                            ))}
                          </div>
                        )}
                      </div>

                      {/* Modified */}
                      <div className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)]">
                        <div className="font-semibold text-amber-400 mb-2">
                          Modified Routes ({comparison.api_route_changes.modified.length})
                        </div>
                        {comparison.api_route_changes.modified.length === 0 ? (
                          <div className="text-zinc-500 text-[11px]">None</div>
                        ) : (
                          <div className="space-y-1 font-mono text-[11px] text-zinc-300">
                            {comparison.api_route_changes.modified.map((r, i) => (
                              <div key={i} className="truncate">• {r}</div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Infrastructure Configuration */}
                  <div className="pt-4 border-t border-[var(--border)]">
                    <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Cpu size={15} className="text-cyan-400" />
                      Infrastructure & Build Configuration Shifts ({comparison.infrastructure_changes.length})
                    </h4>

                    {comparison.infrastructure_changes.length === 0 ? (
                      <div className="p-6 rounded-[12px] border border-dashed border-[var(--border)] text-center text-zinc-400 text-[13px]">
                        No infrastructure or CI workflow changes between snapshots.
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {comparison.infrastructure_changes.map((inf, i) => (
                          <div
                            key={i}
                            className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] text-[12px] space-y-2"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="font-mono font-medium text-[var(--primary-text)]">
                                {inf.path}
                              </div>
                              <span className="px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-zinc-800 text-zinc-300">
                                {inf.category_label}
                              </span>
                            </div>

                            {inf.operational_risks && inf.operational_risks.length > 0 && (
                              <div className="text-[11px] text-rose-300/90 space-y-0.5">
                                {inf.operational_risks.map((risk: string, idx: number) => (
                                  <div key={idx} className="flex items-start gap-1">
                                    <span className="text-rose-400">⚠️</span>
                                    <span>{risk}</span>
                                  </div>
                                ))}
                              </div>
                            )}

                            {inf.recommended_validations && inf.recommended_validations.length > 0 && (
                              <div className="text-[11px] text-emerald-300/90 space-y-0.5 pt-1 border-t border-zinc-800">
                                {inf.recommended_validations.map((val: string, idx: number) => (
                                  <div key={idx} className="flex items-start gap-1">
                                    <span className="text-emerald-400">✓</span>
                                    <span>{val}</span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* TAB 5: COVERAGE & PROVENANCE */}
              {activeTab === "coverage" && (
                <div className="space-y-6 text-[13px]">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {/* Baseline */}
                    <div className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] space-y-2">
                      <div className="font-semibold text-[var(--primary-text)] flex items-center gap-2">
                        <FolderGit2 size={15} className="text-zinc-400" />
                        Baseline: {comparison.baseline_repository_name}
                      </div>
                      <div className="text-[12px] text-zinc-400 space-y-1">
                        <div>Commit SHA: <span className="font-mono text-zinc-200">{comparison.baseline_commit_sha || "Not recorded"}</span></div>
                        <div>Total Stored Files: <span className="text-zinc-200">{comparison.coverage_summary.baseline_total_files}</span></div>
                        <div>Analyzed Code Files: <span className="text-zinc-200">{comparison.coverage_summary.baseline_code_files}</span></div>
                        <div>Provenance Status: <span className="text-zinc-200">{comparison.coverage_summary.baseline_provenance_status}</span></div>
                      </div>
                    </div>

                    {/* Candidate */}
                    <div className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] space-y-2">
                      <div className="font-semibold text-[var(--primary-text)] flex items-center gap-2">
                        <FolderGit2 size={15} className="text-cyan-400" />
                        Candidate: {comparison.candidate_repository_name}
                      </div>
                      <div className="text-[12px] text-zinc-400 space-y-1">
                        <div>Commit SHA: <span className="font-mono text-zinc-200">{comparison.candidate_commit_sha || "Not recorded"}</span></div>
                        <div>Total Stored Files: <span className="text-zinc-200">{comparison.coverage_summary.candidate_total_files}</span></div>
                        <div>Analyzed Code Files: <span className="text-zinc-200">{comparison.coverage_summary.candidate_code_files}</span></div>
                        <div>Provenance Status: <span className="text-zinc-200">{comparison.coverage_summary.candidate_provenance_status}</span></div>
                      </div>
                    </div>
                  </div>

                  <div className="p-4 rounded-[12px] bg-[var(--surface-hover)]/30 border border-[var(--border)] text-[12px] space-y-2">
                    <div className="font-semibold text-[var(--primary-text)]">
                      Coverage vs Git Drift Classification
                    </div>
                    <p className="text-[var(--secondary-text)] leading-relaxed">
                      {comparison.coverage_summary.verdict_explanation}
                    </p>
                  </div>
                </div>
              )}

              {/* TAB 6: AI EXPLANATION */}
              {activeTab === "ai" && (
                <div className="space-y-6">
                  {comparison.ai_explanation ? (
                    <div className="space-y-6">
                      {/* Overall Summary */}
                      <div className="p-4 rounded-[12px] bg-cyan-950/20 border border-cyan-900/40 text-[13px] space-y-2">
                        <div className="font-semibold text-cyan-300 flex items-center gap-2">
                          <Sparkles size={16} />
                          Architectural Summary
                        </div>
                        <p className="text-zinc-200 leading-relaxed">
                          {comparison.ai_explanation.overall_summary}
                        </p>
                      </div>

                      {/* Structural Changes */}
                      {comparison.ai_explanation.structural_changes.length > 0 && (
                        <div className="space-y-2">
                          <h4 className="text-[13px] font-semibold text-[var(--primary-text)]">
                            Key Structural Changes
                          </h4>
                          <ul className="space-y-1.5 text-[12px] text-zinc-300">
                            {comparison.ai_explanation.structural_changes.map((sc, i) => (
                              <li key={i} className="flex items-start gap-2">
                                <span className="text-cyan-400">•</span>
                                <span>{sc}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* Affected Components */}
                      {comparison.ai_explanation.affected_components.length > 0 && (
                        <div className="space-y-2">
                          <h4 className="text-[13px] font-semibold text-[var(--primary-text)]">
                            Affected Components & Impact
                          </h4>
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[12px]">
                            {comparison.ai_explanation.affected_components.map((comp, i) => (
                              <div
                                key={i}
                                className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] space-y-1"
                              >
                                <div className="font-mono font-semibold text-[var(--primary-text)]">
                                  {comp.component}
                                </div>
                                <div className="text-[var(--secondary-text)]">{comp.impact}</div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Recommendations */}
                      {comparison.ai_explanation.engineering_review_recommendations.length > 0 && (
                        <div className="p-4 rounded-[12px] bg-emerald-950/20 border border-emerald-900/40 text-[12px] space-y-2">
                          <div className="font-semibold text-emerald-400">
                            Engineering Review Recommendations
                          </div>
                          <ul className="space-y-1 text-zinc-200">
                            {comparison.ai_explanation.engineering_review_recommendations.map((rec, i) => (
                              <li key={i} className="flex items-start gap-2">
                                <span className="text-emerald-400">✓</span>
                                <span>{rec}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="p-8 rounded-[12px] border border-dashed border-[var(--border)] text-center text-zinc-400 text-[13px] space-y-3">
                      <Sparkles size={24} className="mx-auto text-zinc-600" />
                      <div>
                        AI Explanation was not requested or GEMINI_API_KEY is not configured in backend.
                      </div>
                      <p className="text-[12px] text-zinc-500 max-w-md mx-auto">
                        Enable &quot;AI Explanation&quot; above and click &quot;Compare Architecture&quot; to generate grounded Gemini summaries.
                      </p>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        ) : (
          /* Empty / Initial State */
          <div className="flex-1 flex flex-col items-center justify-center p-8 text-center">
            <div className="w-14 h-14 rounded-full bg-cyan-500/10 border border-cyan-500/20 flex items-center justify-center text-cyan-400 mb-4">
              <GitCompare size={24} />
            </div>
            <h3 className="text-[16px] font-semibold text-[var(--primary-text)] mb-2">
              Ready to Compare Architecture
            </h3>
            <p className="text-[13px] text-[var(--secondary-text)] max-w-md mb-6 leading-relaxed">
              Select a candidate repository snapshot from the selector above to compare structural dependencies,
              exported interface shifts, API contracts, and infrastructure boundaries.
            </p>
            {candidateRepos.length > 0 ? (
              <button
                onClick={() => handleRunComparison()}
                className="px-4 py-2 rounded-[8px] bg-cyan-600 hover:bg-cyan-500 text-white font-medium text-[13px] flex items-center gap-2 transition-all shadow-md shadow-cyan-900/20"
              >
                <GitCompare size={14} />
                Compare with {candidateRepos.find((r) => r.id === selectedCandidateId)?.name || "Candidate"}
              </button>
            ) : (
              <div className="text-[12px] text-zinc-500">
                No other repositories found in your workspace to compare against.
              </div>
            )}
          </div>
        )}

        {/* Modal Footer */}
        <div className="px-6 py-3 border-t border-[var(--border)] bg-[var(--surface-hover)]/30 flex items-center justify-between text-[11px] text-[var(--secondary-text)]">
          <div>
            Analyzed using syntax-aware AST parsers & canonical Git tree provenance.
          </div>
          <button
            onClick={onClose}
            className="px-3 py-1 rounded-[6px] border border-[var(--border)] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
