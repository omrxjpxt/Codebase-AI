"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  X,
  GitCompare,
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
  const selectedCandidateRef = useRef(selectedCandidateId);
  selectedCandidateRef.current = selectedCandidateId;

  const [includeAi, setIncludeAi] = useState<boolean>(false);
  const [isLoadingRepos, setIsLoadingRepos] = useState<boolean>(false);
  const [isComparing, setIsComparing] = useState<boolean>(false);
  const [comparison, setComparison] = useState<ArchitectureComparisonResponse | null>(null);
  const [activeTab, setActiveTab] = useState<
    "overview" | "files_symbols" | "dependencies" | "infra_api" | "coverage" | "ai"
  >("overview");
  const [fileFilter, setFileFilter] = useState<string>("all");

  useEffect(() => {
    if (!isOpen) return;

    const loadCandidates = async () => {
      setIsLoadingRepos(true);
      try {
        const repos: RepositoryDetail[] = await fetchApi("/repositories");
        const otherRepos = repos.filter((r) => r.id !== currentRepo.id);
        setCandidateRepos(otherRepos);
        if (otherRepos.length > 0 && !selectedCandidateRef.current) {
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
  }, [isOpen, currentRepo.id, currentRepo.name]);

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
          bg: "bg-rose-500/10",
          text: "text-rose-700 dark:text-rose-400",
          border: "border-rose-500/25",
          icon: <ShieldAlert size={13} className="text-rose-600 dark:text-rose-400" />,
        };
      case "medium":
        return {
          bg: "bg-amber-500/10",
          text: "text-amber-700 dark:text-amber-400",
          border: "border-amber-500/25",
          icon: <AlertTriangle size={13} className="text-amber-600 dark:text-amber-400" />,
        };
      case "low":
        return {
          bg: "bg-blue-500/10",
          text: "text-blue-700 dark:text-blue-400",
          border: "border-blue-500/25",
          icon: <Info size={13} className="text-blue-600 dark:text-blue-400" />,
        };
      default:
        return {
          bg: "bg-[var(--surface-hover)]",
          text: "text-[var(--secondary-text)]",
          border: "border-[var(--border)]",
          icon: <CheckCircle2 size={13} className="text-[var(--secondary-text)]" />,
        };
    }
  };

  const filteredFiles = (comparison?.file_changes || []).filter((f) => {
    if (fileFilter === "all") return true;
    return f.change_type === fileFilter;
  });

  const infraApiCount = comparison
    ? comparison.infrastructure_changes.length +
      comparison.api_route_changes.added.length +
      comparison.api_route_changes.removed.length +
      comparison.api_route_changes.modified.length
    : 0;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[var(--modal-overlay)] backdrop-blur-sm animate-in fade-in duration-200"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Architecture Comparison"
    >
      <div
        className="bg-[var(--modal-bg)] border border-[var(--border)] rounded-[16px] w-full max-w-6xl h-[92vh] flex flex-col shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="px-6 py-4 border-b border-[var(--border)] flex items-center justify-between bg-[var(--surface)] gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-[10px] bg-cyan-500/10 border border-cyan-500/25 flex items-center justify-center text-cyan-600 dark:text-cyan-400 flex-shrink-0">
              <GitCompare size={18} />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-[17px] font-semibold text-[var(--primary-text)]">
                  Architecture Comparison & Drift Analysis
                </h2>
                {comparison && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-cyan-500/10 border border-cyan-500/25 text-cyan-700 dark:text-cyan-400">
                    {comparison.comparison_mode_label}
                  </span>
                )}
              </div>
              <p className="text-[12px] text-[var(--secondary-text)] truncate">
                Compare structural drift, API contracts, dependency fan-in/fan-out, and infrastructure boundaries across snapshots.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Architecture Comparison"
            className="p-1.5 rounded-[8px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all flex-shrink-0"
          >
            <X size={18} />
          </button>
        </div>

        {/* Comparison Selector Control Bar */}
        <div className="px-6 py-3 border-b border-[var(--border)] bg-[var(--background)] flex flex-wrap items-center justify-between gap-4 text-[13px]">
          <div className="flex items-center gap-3 flex-wrap">
            {/* Baseline Badge */}
            <div className="flex items-center gap-2 px-3 py-1.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
              <span className="text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-wider">
                Baseline:
              </span>
              <span className="font-medium text-[var(--primary-text)]">{currentRepo.name}</span>
              {currentRepo.commit_sha && (
                <span className="font-mono text-[11px] text-[var(--secondary-text)] bg-[var(--background)] border border-[var(--border)] px-1.5 py-0.5 rounded">
                  {currentRepo.commit_sha.slice(0, 8)}
                </span>
              )}
            </div>

            <ArrowRight size={14} className="text-[var(--muted-text)]" />

            {/* Candidate Selector */}
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-wider">
                Candidate:
              </span>
              <select
                value={selectedCandidateId}
                onChange={(e) => setSelectedCandidateId(e.target.value)}
                disabled={isLoadingRepos || isComparing || candidateRepos.length === 0}
                className="px-3 py-1.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] text-[var(--primary-text)] text-[13px] focus:outline-none focus:border-cyan-500 disabled:opacity-50"
              >
                {candidateRepos.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} {r.commit_sha ? `(${r.commit_sha.slice(0, 8)})` : ""} — {r.file_count || 0} files
                  </option>
                ))}
              </select>
            </div>

            {/* AI Explanation Toggle */}
            <label className="flex items-center gap-2 cursor-pointer text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] ml-2 select-none">
              <input
                type="checkbox"
                checked={includeAi}
                onChange={(e) => setIncludeAi(e.target.checked)}
                className="rounded border-[var(--border)] bg-[var(--surface)] text-cyan-600 focus:ring-0"
              />
              <span className="flex items-center gap-1">
                <Sparkles
                  size={12}
                  className={includeAi ? "text-cyan-600 dark:text-cyan-400" : "text-[var(--muted-text)]"}
                />
                AI Explanation
              </span>
            </label>
          </div>

          <button
            type="button"
            onClick={() => handleRunComparison()}
            disabled={isComparing || !selectedCandidateId}
            className="px-4 py-1.5 rounded-[8px] bg-cyan-600 hover:bg-cyan-500 text-white font-medium text-[13px] flex items-center gap-2 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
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
                  ? "bg-amber-500/10 border-amber-500/25 text-amber-800 dark:text-amber-300"
                  : comparison.coverage_summary.coverage_verdict === "genuine_drift"
                  ? "bg-cyan-500/10 border-cyan-500/25 text-cyan-800 dark:text-cyan-300"
                  : comparison.coverage_summary.coverage_verdict === "identical_snapshots"
                  ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-800 dark:text-emerald-300"
                  : "bg-purple-500/10 border-purple-500/25 text-purple-800 dark:text-purple-300"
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
                  {comparison.coverage_summary.coverage_verdict === "coverage_difference" &&
                    "Source Coverage Difference at Identical Commit"}
                  {comparison.coverage_summary.coverage_verdict === "genuine_drift" &&
                    "Genuine Snapshot Drift Across Commits"}
                  {comparison.coverage_summary.coverage_verdict === "identical_snapshots" &&
                    "Identical Snapshots (Zero Drift)"}
                  {comparison.coverage_summary.coverage_verdict === "cross_repository" &&
                    "Cross-Repository Comparative Findings"}
                </div>
                <div>{comparison.coverage_summary.verdict_explanation}</div>
              </div>
            </div>

            {/* Metric Summary Ribbon */}
            <div className="px-6 py-3 border-b border-[var(--border)] bg-[var(--background)] grid grid-cols-2 md:grid-cols-5 gap-3 text-[12px] flex-shrink-0">
              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Stored Files</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)] flex items-center justify-between">
                  <span>
                    {comparison.metrics.baseline_file_count} → {comparison.metrics.candidate_file_count}
                  </span>
                  <span className="text-[11px] font-normal text-[var(--secondary-text)]">
                    ~{comparison.metrics.modified_files_count} mod
                  </span>
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Exported Contracts</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)] flex items-center gap-1.5">
                  <span className="text-emerald-600 dark:text-emerald-400">
                    +{comparison.metrics.added_exports_count}
                  </span>
                  <span className="text-rose-600 dark:text-rose-400">
                    -{comparison.metrics.removed_exports_count}
                  </span>
                  <span className="text-amber-600 dark:text-amber-400 font-normal text-[11px]">
                    ~{comparison.metrics.modified_exports_count} mod
                  </span>
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Dependency Edges</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)] flex items-center gap-1.5">
                  <span className="text-emerald-600 dark:text-emerald-400">
                    +{comparison.metrics.added_dependency_edges_count}
                  </span>
                  <span className="text-rose-600 dark:text-rose-400">
                    -{comparison.metrics.removed_dependency_edges_count}
                  </span>
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">API Route Inventory</div>
                <div className="text-[14px] font-semibold text-[var(--primary-text)]">
                  {comparison.metrics.baseline_api_routes_count} →{" "}
                  {comparison.metrics.candidate_api_routes_count}
                </div>
              </div>

              <div className="p-2.5 rounded-[8px] bg-[var(--surface)] border border-[var(--border)]">
                <div className="text-[11px] text-[var(--secondary-text)] mb-0.5">Cycles & Unresolved</div>
                <div className="text-[14px] font-semibold flex items-center gap-2">
                  <span
                    className={
                      comparison.metrics.cycles_detected_in_candidate > 0
                        ? "text-rose-600 dark:text-rose-400"
                        : "text-emerald-600 dark:text-emerald-400"
                    }
                  >
                    {comparison.metrics.cycles_detected_in_candidate} cycles
                  </span>
                  <span className="text-[11px] font-normal text-[var(--secondary-text)]">
                    {comparison.metrics.candidate_unresolved_imports_count} unres
                  </span>
                </div>
              </div>
            </div>

            {/* Sub-Tabs Navigation */}
            <div className="px-6 border-b border-[var(--border)] flex items-center gap-2 bg-[var(--surface)] text-[13px] flex-shrink-0 overflow-x-auto">
              <button
                type="button"
                onClick={() => setActiveTab("overview")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 whitespace-nowrap ${
                  activeTab === "overview"
                    ? "border-cyan-500 text-cyan-600 dark:text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Cpu size={14} />
                Overview & Indicators
                {comparison.drift_indicators.length > 0 && (
                  <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-[var(--background)] border border-[var(--border)] text-[var(--primary-text)]">
                    {comparison.drift_indicators.length}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("files_symbols")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 whitespace-nowrap ${
                  activeTab === "files_symbols"
                    ? "border-cyan-500 text-cyan-600 dark:text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <FileCode size={14} />
                Files & Exports
                <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-[var(--background)] border border-[var(--border)] text-[var(--primary-text)]">
                  {comparison.file_changes.length}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("dependencies")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 whitespace-nowrap ${
                  activeTab === "dependencies"
                    ? "border-cyan-500 text-cyan-600 dark:text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Layers size={14} />
                Dependency Shifts
                <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-[var(--background)] border border-[var(--border)] text-[var(--primary-text)]">
                  {comparison.dependency_edge_changes.length}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("infra_api")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 whitespace-nowrap ${
                  activeTab === "infra_api"
                    ? "border-cyan-500 text-cyan-600 dark:text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Server size={14} />
                Infrastructure & APIs
                <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-[var(--background)] border border-[var(--border)] text-[var(--primary-text)]">
                  {infraApiCount}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("coverage")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 whitespace-nowrap ${
                  activeTab === "coverage"
                    ? "border-cyan-500 text-cyan-600 dark:text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <FolderGit2 size={14} />
                Coverage & Provenance
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("ai")}
                className={`py-3 px-3 font-medium border-b-2 transition-all flex items-center gap-1.5 whitespace-nowrap ${
                  activeTab === "ai"
                    ? "border-cyan-500 text-cyan-600 dark:text-cyan-400"
                    : "border-transparent text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                }`}
              >
                <Sparkles size={14} className="text-cyan-600 dark:text-cyan-400" />
                AI Architecture Summary
              </button>
            </div>

            {/* Tab Panes */}
            <div className="flex-1 overflow-y-auto p-6 space-y-6">
              {/* TAB 1: OVERVIEW & INDICATORS */}
              {activeTab === "overview" && (
                <div className="space-y-6">
                  <div>
                    <h3 className="text-[14px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Cpu size={16} className="text-cyan-600 dark:text-cyan-400" />
                      Deterministic Architecture Drift Indicators ({comparison.drift_indicators.length})
                    </h3>

                    {comparison.drift_indicators.length === 0 ? (
                      <div className="p-6 rounded-[12px] border border-dashed border-[var(--border)] text-center text-[var(--secondary-text)] text-[13px]">
                        No architecture drift indicators triggered between these snapshots.
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        {comparison.drift_indicators.map((ind) => {
                          const badge = severityBadge(ind.severity);
                          return (
                            <div
                              key={ind.id}
                              className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] hover:border-[var(--border-hover)] transition-all flex flex-col justify-between"
                            >
                              <div>
                                <div className="flex items-center justify-between gap-2 mb-2">
                                  <span
                                    className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase tracking-wider border flex items-center gap-1 ${badge.bg} ${badge.text} ${badge.border}`}
                                  >
                                    {badge.icon}
                                    {ind.severity}
                                  </span>
                                  <span className="font-mono text-[11px] text-[var(--muted-text)]">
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
                                <div className="pt-2 border-t border-[var(--border)] text-[11px] text-[var(--secondary-text)] space-y-1">
                                  {ind.evidence.map((ev, i) => (
                                    <div key={i} className="flex items-start gap-1.5 font-mono">
                                      <span className="text-cyan-600 dark:text-cyan-400">•</span>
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

                  <div className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] text-[12px] space-y-2">
                    <div className="font-semibold text-[var(--primary-text)] flex items-center gap-1.5">
                      <HelpCircle size={14} className="text-[var(--muted-text)]" />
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
                  <div className="flex items-center justify-between gap-4 flex-wrap">
                    <div className="flex items-center gap-1.5 bg-[var(--surface)] p-1 rounded-[8px] border border-[var(--border)] text-[12px] flex-wrap">
                      {["all", "modified", "added", "removed", "coverage_only"].map((filter) => (
                        <button
                          type="button"
                          key={filter}
                          onClick={() => setFileFilter(filter)}
                          className={`px-3 py-1 rounded-[6px] capitalize transition-all ${
                            fileFilter === filter
                              ? "bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 font-medium"
                              : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                          }`}
                        >
                          {filter.replace("_", " ")}
                        </button>
                      ))}
                    </div>
                    <span className="text-[12px] text-[var(--secondary-text)]">
                      Showing {filteredFiles.length} of {comparison.file_changes.length} file changes
                    </span>
                  </div>

                  <div className="space-y-2">
                    {filteredFiles.length === 0 ? (
                      <div className="p-8 rounded-[12px] border border-dashed border-[var(--border)] text-center text-[var(--secondary-text)] text-[13px]">
                        No files matching this filter.
                      </div>
                    ) : (
                      filteredFiles.map((f, i) => (
                        <div
                          key={i}
                          className="px-4 py-3 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] flex items-center justify-between gap-4 text-[12px]"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            {f.change_type === "modified" && (
                              <FileEdit size={16} className="text-amber-600 dark:text-amber-400 flex-shrink-0" />
                            )}
                            {f.change_type === "added" && (
                              <FilePlus size={16} className="text-emerald-600 dark:text-emerald-400 flex-shrink-0" />
                            )}
                            {f.change_type === "removed" && (
                              <FileMinus size={16} className="text-rose-600 dark:text-rose-400 flex-shrink-0" />
                            )}
                            {f.change_type === "coverage_only" && (
                              <FolderGit2 size={16} className="text-[var(--muted-text)] flex-shrink-0" />
                            )}

                            <div className="min-w-0">
                              <div className="font-mono font-medium text-[var(--primary-text)] truncate">
                                {f.path}
                              </div>
                              <div className="text-[11px] text-[var(--secondary-text)] flex items-center gap-2 mt-0.5 flex-wrap">
                                <span>{f.category_label}</span>
                                <span>•</span>
                                <span>{f.details}</span>
                              </div>
                            </div>
                          </div>

                          <div className="flex items-center gap-2 flex-shrink-0">
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase ${
                                f.change_type === "modified"
                                  ? "bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/25"
                                  : f.change_type === "added"
                                  ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-500/25"
                                  : f.change_type === "removed"
                                  ? "bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-500/25"
                                  : "bg-[var(--background)] text-[var(--secondary-text)] border border-[var(--border)]"
                              }`}
                            >
                              {f.change_type}
                            </span>
                            {onOpenFile && (
                              <button
                                type="button"
                                onClick={() => onOpenFile(f.path)}
                                className="p-1 rounded text-[var(--secondary-text)] hover:text-cyan-600 dark:hover:text-cyan-400 hover:bg-[var(--surface-hover)] transition-colors"
                                title="Open in Source Viewer"
                                aria-label={`Open ${f.path} in Source Viewer`}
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
                      <Boxes size={15} className="text-cyan-600 dark:text-cyan-400" />
                      Changed Exported Symbols & Contracts ({comparison.symbol_changes.length})
                    </h4>

                    {comparison.symbol_changes.length === 0 ? (
                      <div className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] text-[var(--secondary-text)] text-[12px]">
                        No exported classes, functions, or interface changes detected across analyzed files.
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[12px]">
                        {comparison.symbol_changes.map((sym, i) => (
                          <div
                            key={i}
                            className="p-3 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] flex items-start justify-between gap-3"
                          >
                            <div className="min-w-0">
                              <div className="font-mono font-semibold text-[var(--primary-text)] flex items-center gap-2 flex-wrap">
                                <span>{sym.symbol_name}</span>
                                <span className="text-[10px] font-normal text-[var(--secondary-text)] px-1.5 py-0.5 rounded bg-[var(--background)] border border-[var(--border)]">
                                  {sym.symbol_kind}
                                </span>
                              </div>
                              <div className="text-[11px] text-[var(--muted-text)] font-mono mt-1 truncate max-w-sm">
                                {sym.file_path}
                              </div>
                              <div className="text-[11px] text-[var(--secondary-text)] mt-1">{sym.details}</div>
                            </div>
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase flex-shrink-0 ${
                                sym.change_type === "added"
                                  ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-500/25"
                                  : sym.change_type === "removed"
                                  ? "bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-500/25"
                                  : "bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/25"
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
                  {comparison.dependency_cycles.length > 0 && (
                    <div className="p-4 rounded-[12px] bg-rose-500/10 border border-rose-500/25 text-[12px] space-y-2">
                      <div className="font-semibold text-rose-700 dark:text-rose-400 flex items-center gap-2">
                        <AlertTriangle size={15} />
                        Circular Dependency Cycles Detected ({comparison.dependency_cycles.length})
                      </div>
                      <div className="space-y-1.5 font-mono text-[11px] text-[var(--primary-text)]">
                        {comparison.dependency_cycles.map((cyc, i) => (
                          <div
                            key={i}
                            className="p-2 rounded bg-[var(--background)] border border-rose-500/25"
                          >
                            {cyc.map((p) => p.split("/").pop()).join(" → ")}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Layers size={15} className="text-cyan-600 dark:text-cyan-400" />
                      Dependency Edges Added & Removed ({comparison.dependency_edge_changes.length})
                    </h4>

                    {comparison.dependency_edge_changes.length === 0 ? (
                      <div className="p-6 rounded-[12px] border border-dashed border-[var(--border)] text-center text-[var(--secondary-text)] text-[13px]">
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
                              <ArrowRight size={13} className="text-[var(--muted-text)] flex-shrink-0" />
                              <span className="text-cyan-700 dark:text-cyan-300 font-semibold truncate max-w-xs">
                                {edge.target_path}
                              </span>
                              {edge.imported_symbols.length > 0 && (
                                <span className="text-[var(--secondary-text)] text-[10px] bg-[var(--background)] border border-[var(--border)] px-1.5 py-0.5 rounded font-sans">
                                  symbols: {edge.imported_symbols.slice(0, 3).join(", ")}
                                </span>
                              )}
                            </div>
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase flex-shrink-0 ${
                                edge.change_type === "added"
                                  ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-500/25"
                                  : "bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-500/25"
                              }`}
                            >
                              {edge.change_type}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Unresolved Imports (with newly unresolved & resolved lists) */}
                  {comparison.unresolved_import_changes && (
                    <div className="pt-4 border-t border-[var(--border)] space-y-3">
                      <h4 className="text-[13px] font-semibold text-[var(--primary-text)] flex items-center gap-2">
                        <HelpCircle size={15} className="text-[var(--muted-text)]" />
                        Unresolved Relative Imports
                      </h4>
                      <div className="text-[12px] text-[var(--secondary-text)]">
                        Candidate has{" "}
                        <strong className="text-[var(--primary-text)]">
                          {comparison.unresolved_import_changes.candidate_count || 0}
                        </strong>{" "}
                        unresolved imports (Baseline had{" "}
                        <strong className="text-[var(--primary-text)]">
                          {comparison.unresolved_import_changes.baseline_count || 0}
                        </strong>
                        ).
                      </div>

                      {comparison.unresolved_import_changes.newly_unresolved?.length > 0 && (
                        <div className="p-3 rounded-[10px] bg-amber-500/10 border border-amber-500/25 space-y-1.5">
                          <div className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                            Newly Unresolved ({comparison.unresolved_import_changes.newly_unresolved.length})
                          </div>
                          <div className="space-y-1 max-h-40 overflow-y-auto font-mono text-[11px] text-[var(--primary-text)]">
                            {comparison.unresolved_import_changes.newly_unresolved.map((u, idx) => (
                              <div key={idx}>
                                {u.source}
                                {u.line ? `:${u.line}` : ""} → <code>{u.specifier}</code>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {comparison.unresolved_import_changes.resolved?.length > 0 && (
                        <div className="p-3 rounded-[10px] bg-emerald-500/10 border border-emerald-500/25 space-y-1.5">
                          <div className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
                            Resolved ({comparison.unresolved_import_changes.resolved.length})
                          </div>
                          <div className="space-y-1 max-h-40 overflow-y-auto font-mono text-[11px] text-[var(--primary-text)]">
                            {comparison.unresolved_import_changes.resolved.map((u, idx) => (
                              <div key={idx}>
                                {u.source}
                                {u.line ? `:${u.line}` : ""} → <code>{u.specifier}</code>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 4: INFRASTRUCTURE & APIS */}
              {activeTab === "infra_api" && (
                <div className="space-y-6">
                  <div>
                    <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Server size={15} className="text-cyan-600 dark:text-cyan-400" />
                      API Route Inventory Changes
                    </h4>

                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-[12px]">
                      <div className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)]">
                        <div className="font-semibold text-emerald-700 dark:text-emerald-400 mb-2">
                          Added Routes ({comparison.api_route_changes.added.length})
                        </div>
                        {comparison.api_route_changes.added.length === 0 ? (
                          <div className="text-[var(--muted-text)] text-[11px]">None</div>
                        ) : (
                          <div className="space-y-1 font-mono text-[11px] text-[var(--primary-text)]">
                            {comparison.api_route_changes.added.map((r, i) => (
                              <div key={i} className="truncate">
                                • {r}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <div className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)]">
                        <div className="font-semibold text-rose-700 dark:text-rose-400 mb-2">
                          Removed Routes ({comparison.api_route_changes.removed.length})
                        </div>
                        {comparison.api_route_changes.removed.length === 0 ? (
                          <div className="text-[var(--muted-text)] text-[11px]">None</div>
                        ) : (
                          <div className="space-y-1 font-mono text-[11px] text-[var(--primary-text)]">
                            {comparison.api_route_changes.removed.map((r, i) => (
                              <div key={i} className="truncate">
                                • {r}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <div className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)]">
                        <div className="font-semibold text-amber-700 dark:text-amber-400 mb-2">
                          Modified Routes ({comparison.api_route_changes.modified.length})
                        </div>
                        {comparison.api_route_changes.modified.length === 0 ? (
                          <div className="text-[var(--muted-text)] text-[11px]">None</div>
                        ) : (
                          <div className="space-y-1 font-mono text-[11px] text-[var(--primary-text)]">
                            {comparison.api_route_changes.modified.map((r, i) => (
                              <div key={i} className="truncate">
                                • {r}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-[var(--border)]">
                    <h4 className="text-[13px] font-semibold text-[var(--primary-text)] mb-3 flex items-center gap-2">
                      <Cpu size={15} className="text-cyan-600 dark:text-cyan-400" />
                      Infrastructure & Build Configuration Shifts ({comparison.infrastructure_changes.length})
                    </h4>

                    {comparison.infrastructure_changes.length === 0 ? (
                      <div className="p-6 rounded-[12px] border border-dashed border-[var(--border)] text-center text-[var(--secondary-text)] text-[13px]">
                        No infrastructure or CI workflow changes between snapshots.
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {comparison.infrastructure_changes.map((inf, i) => (
                          <div
                            key={i}
                            className="p-4 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] text-[12px] space-y-2"
                          >
                            <div className="flex items-center justify-between gap-2 flex-wrap">
                              <div className="font-mono font-medium text-[var(--primary-text)]">
                                {inf.path}
                              </div>
                              <span className="px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-[var(--background)] border border-[var(--border)] text-[var(--secondary-text)]">
                                {inf.category_label}
                              </span>
                            </div>

                            {inf.operational_risks && inf.operational_risks.length > 0 && (
                              <div className="text-[11px] text-rose-700 dark:text-rose-300 space-y-0.5">
                                {inf.operational_risks.map((risk: string, idx: number) => (
                                  <div key={idx} className="flex items-start gap-1">
                                    <span>⚠️</span>
                                    <span>{risk}</span>
                                  </div>
                                ))}
                              </div>
                            )}

                            {inf.recommended_validations && inf.recommended_validations.length > 0 && (
                              <div className="text-[11px] text-emerald-700 dark:text-emerald-300 space-y-0.5 pt-1 border-t border-[var(--border)]">
                                {inf.recommended_validations.map((val: string, idx: number) => (
                                  <div key={idx} className="flex items-start gap-1">
                                    <span>✓</span>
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
                    <div className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] space-y-2">
                      <div className="font-semibold text-[var(--primary-text)] flex items-center gap-2">
                        <FolderGit2 size={15} className="text-[var(--muted-text)]" />
                        Baseline: {comparison.baseline_repository_name}
                      </div>
                      <div className="text-[12px] text-[var(--secondary-text)] space-y-1">
                        <div>
                          Commit SHA:{" "}
                          <span className="font-mono text-[var(--primary-text)]">
                            {comparison.baseline_commit_sha || "Not recorded"}
                          </span>
                        </div>
                        <div>
                          Total Stored Files:{" "}
                          <span className="text-[var(--primary-text)]">
                            {comparison.coverage_summary.baseline_total_files}
                          </span>
                        </div>
                        <div>
                          Analyzed Code Files:{" "}
                          <span className="text-[var(--primary-text)]">
                            {comparison.coverage_summary.baseline_code_files}
                          </span>
                        </div>
                        <div>
                          Provenance Status:{" "}
                          <span className="text-[var(--primary-text)]">
                            {comparison.coverage_summary.baseline_provenance_status}
                          </span>
                        </div>
                      </div>
                    </div>

                    <div className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] space-y-2">
                      <div className="font-semibold text-[var(--primary-text)] flex items-center gap-2">
                        <FolderGit2 size={15} className="text-cyan-600 dark:text-cyan-400" />
                        Candidate: {comparison.candidate_repository_name}
                      </div>
                      <div className="text-[12px] text-[var(--secondary-text)] space-y-1">
                        <div>
                          Commit SHA:{" "}
                          <span className="font-mono text-[var(--primary-text)]">
                            {comparison.candidate_commit_sha || "Not recorded"}
                          </span>
                        </div>
                        <div>
                          Total Stored Files:{" "}
                          <span className="text-[var(--primary-text)]">
                            {comparison.coverage_summary.candidate_total_files}
                          </span>
                        </div>
                        <div>
                          Analyzed Code Files:{" "}
                          <span className="text-[var(--primary-text)]">
                            {comparison.coverage_summary.candidate_code_files}
                          </span>
                        </div>
                        <div>
                          Provenance Status:{" "}
                          <span className="text-[var(--primary-text)]">
                            {comparison.coverage_summary.candidate_provenance_status}
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="p-4 rounded-[12px] bg-[var(--surface)] border border-[var(--border)] text-[12px] space-y-2">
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
                      <div className="p-4 rounded-[12px] bg-cyan-500/10 border border-cyan-500/25 text-[13px] space-y-2">
                        <div className="font-semibold text-cyan-700 dark:text-cyan-300 flex items-center gap-2">
                          <Sparkles size={16} />
                          Architectural Summary
                        </div>
                        <p className="text-[var(--primary-text)] leading-relaxed">
                          {comparison.ai_explanation.overall_summary}
                        </p>
                      </div>

                      {comparison.ai_explanation.structural_changes.length > 0 && (
                        <div className="space-y-2">
                          <h4 className="text-[13px] font-semibold text-[var(--primary-text)]">
                            Key Structural Changes
                          </h4>
                          <ul className="space-y-1.5 text-[12px] text-[var(--secondary-text)]">
                            {comparison.ai_explanation.structural_changes.map((sc, i) => (
                              <li key={i} className="flex items-start gap-2">
                                <span className="text-cyan-600 dark:text-cyan-400">•</span>
                                <span>{sc}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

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

                      {comparison.ai_explanation.engineering_review_recommendations.length > 0 && (
                        <div className="p-4 rounded-[12px] bg-emerald-500/10 border border-emerald-500/25 text-[12px] space-y-2">
                          <div className="font-semibold text-emerald-700 dark:text-emerald-400">
                            Engineering Review Recommendations
                          </div>
                          <ul className="space-y-1 text-[var(--primary-text)]">
                            {comparison.ai_explanation.engineering_review_recommendations.map((rec, i) => (
                              <li key={i} className="flex items-start gap-2">
                                <span className="text-emerald-600 dark:text-emerald-400">✓</span>
                                <span>{rec}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="p-8 rounded-[12px] border border-dashed border-[var(--border)] text-center text-[var(--secondary-text)] text-[13px] space-y-3">
                      <Sparkles size={24} className="mx-auto text-[var(--muted-text)]" />
                      <div>
                        AI Explanation was not requested, or AI operations are currently paused (kill switch / missing key).
                      </div>
                      <p className="text-[12px] text-[var(--muted-text)] max-w-md mx-auto">
                        Enable &quot;AI Explanation&quot; above and click &quot;Compare Architecture&quot; to generate grounded summaries when AI is enabled.
                      </p>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center p-8 text-center">
            <div className="w-14 h-14 rounded-full bg-cyan-500/10 border border-cyan-500/25 flex items-center justify-center text-cyan-600 dark:text-cyan-400 mb-4">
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
                type="button"
                onClick={() => handleRunComparison()}
                className="px-4 py-2 rounded-[8px] bg-cyan-600 hover:bg-cyan-500 text-white font-medium text-[13px] flex items-center gap-2 transition-all"
              >
                <GitCompare size={14} />
                Compare with {candidateRepos.find((r) => r.id === selectedCandidateId)?.name || "Candidate"}
              </button>
            ) : (
              <div className="text-[12px] text-[var(--muted-text)]">
                No other repositories found in your workspace to compare against.
              </div>
            )}
          </div>
        )}

        {/* Modal Footer */}
        <div className="px-6 py-3 border-t border-[var(--border)] bg-[var(--surface)] flex items-center justify-between text-[11px] text-[var(--secondary-text)]">
          <div>Analyzed using syntax-aware AST parsers & canonical Git tree provenance.</div>
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-1 rounded-[6px] border border-[var(--border)] bg-[var(--background)] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-all"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
