"use client";

import { useState, useEffect, useCallback } from "react";
import {
  X,
  Loader2,
  ShieldCheck,
  ShieldAlert,
  Plus,
  Trash2,
  Edit2,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  ToggleLeft,
  ToggleRight,
  Info,
} from "lucide-react";
import {
  RepositoryPolicy,
  PolicyRuleType,
  PolicySeverity,
  PolicyCreateRequest,
  PolicyUpdateRequest,
  getRepositoryPolicies,
  createRepositoryPolicy,
  updateRepositoryPolicy,
  deleteRepositoryPolicy,
  seedStarterPolicies,
} from "@/lib/api";

interface ReviewPoliciesModalProps {
  isOpen: boolean;
  onClose: () => void;
  repositoryId: string;
}

const CANONICAL_INFRA_CATEGORIES = [
  "container_infrastructure",
  "ci_workflow",
  "deployment_script",
  "configuration_template",
] as const;

const DEFAULT_INFRA_CATEGORIES = CANONICAL_INFRA_CATEGORIES.join(",");

const RULE_METADATA: Record<
  PolicyRuleType,
  {
    name: string;
    description: string;
    hasThreshold?: boolean;
    defaultThreshold?: number;
    hasMaxAllowed?: boolean;
    defaultMaxAllowed?: number;
    hasCategories?: boolean;
  }
> = {
  operational_risk_threshold: {
    name: "Operational Risk Threshold",
    description: "Triggers if the operational infrastructure risk score meets or exceeds the configured threshold.",
    hasThreshold: true,
    defaultThreshold: 45,
  },
  code_impact_threshold: {
    name: "Code Impact Threshold",
    description: "Triggers if the static code dependency impact score meets or exceeds the configured threshold.",
    hasThreshold: true,
    defaultThreshold: 70,
  },
  overall_priority_threshold: {
    name: "Overall Priority Threshold",
    description: "Triggers if the overall combined heuristic risk prioritization score meets or exceeds the threshold.",
    hasThreshold: true,
    defaultThreshold: 60,
  },
  infrastructure_file_changed: {
    name: "Infrastructure File Changed",
    description: "Flags changes modifying Docker, container, CI workflows, deployment scripts, or configuration templates.",
    hasCategories: true,
  },
  exported_contract_modified: {
    name: "Exported Contract Modified",
    description: "Flags changes that modify exported types, interfaces, API routes, or shared system contracts.",
  },
  source_baseline_incomplete: {
    name: "Source Baseline Incomplete",
    description: "Flags pull requests whose base snapshot is partial, mismatched, or unverified against Git.",
  },
  unresolved_dependencies_present: {
    name: "Unresolved Dependencies Present",
    description: "Flags pull requests containing dynamic imports or unindexed files that cannot be statically resolved.",
    hasMaxAllowed: true,
    defaultMaxAllowed: 0,
  },
  verification_gap_present: {
    name: "Verification Gap Present",
    description: "Flags pull requests that lack automated test evidence or have open verification recommendations.",
  },
};

const SEVERITY_COLORS: Record<PolicySeverity, { bg: string; text: string; border: string }> = {
  critical: {
    bg: "bg-rose-500/10",
    text: "text-rose-700 dark:text-rose-400",
    border: "border-rose-500/25",
  },
  high: {
    bg: "bg-red-500/10",
    text: "text-red-700 dark:text-red-400",
    border: "border-red-500/25",
  },
  medium: {
    bg: "bg-amber-500/10",
    text: "text-amber-700 dark:text-amber-400",
    border: "border-amber-500/25",
  },
  low: {
    bg: "bg-blue-500/10",
    text: "text-blue-700 dark:text-blue-400",
    border: "border-blue-500/25",
  },
};

export default function ReviewPoliciesModal({
  isOpen,
  onClose,
  repositoryId,
}: ReviewPoliciesModalProps) {
  const [policies, setPolicies] = useState<RepositoryPolicy[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  // Form states (Create / Edit)
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [editingPolicy, setEditingPolicy] = useState<RepositoryPolicy | null>(null);
  const [formName, setFormName] = useState("");
  const [formDescription, setFormDescription] = useState("");
  const [formRuleType, setFormRuleType] = useState<PolicyRuleType>("operational_risk_threshold");
  const [formSeverity, setFormSeverity] = useState<PolicySeverity>("high");
  const [formThreshold, setFormThreshold] = useState<number>(45);
  const [formMaxAllowed, setFormMaxAllowed] = useState<number>(0);
  const [formCategories, setFormCategories] = useState<string>(DEFAULT_INFRA_CATEGORIES);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Delete confirmation
  const [deletingPolicyId, setDeletingPolicyId] = useState<string | null>(null);

  const loadPolicies = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await getRepositoryPolicies(repositoryId);
      setPolicies(data);
    } catch (err: any) {
      setError(err.message || "Failed to load review policies.");
    } finally {
      setIsLoading(false);
    }
  }, [repositoryId]);

  useEffect(() => {
    if (isOpen) {
      loadPolicies();
    } else {
      setIsFormOpen(false);
      setDeletingPolicyId(null);
      setError(null);
    }
  }, [isOpen, loadPolicies]);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        if (deletingPolicyId) {
          setDeletingPolicyId(null);
        } else if (isFormOpen) {
          setIsFormOpen(false);
        } else {
          onClose();
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, deletingPolicyId, isFormOpen, onClose]);

  const handleSeedStarters = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const seeded = await seedStarterPolicies(repositoryId);
      setPolicies(seeded);
      setActionSuccess("Standard starter policies enabled successfully.");
      setTimeout(() => setActionSuccess(null), 4000);
    } catch (err: any) {
      setError(err.message || "Failed to seed starter policies.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleToggleEnabled = async (policy: RepositoryPolicy) => {
    try {
      const updated = await updateRepositoryPolicy(repositoryId, policy.id, {
        is_enabled: !policy.is_enabled,
      });
      setPolicies((prev) => prev.map((p) => (p.id === policy.id ? updated : p)));
    } catch (err: any) {
      setError(err.message || "Failed to toggle policy.");
    }
  };

  const openCreateForm = () => {
    setEditingPolicy(null);
    setFormName(RULE_METADATA["operational_risk_threshold"].name);
    setFormDescription(RULE_METADATA["operational_risk_threshold"].description);
    setFormRuleType("operational_risk_threshold");
    setFormSeverity("high");
    setFormThreshold(45);
    setFormMaxAllowed(0);
    setFormCategories(DEFAULT_INFRA_CATEGORIES);
    setFormError(null);
    setIsFormOpen(true);
  };

  const openEditForm = (policy: RepositoryPolicy) => {
    setEditingPolicy(policy);
    setFormName(policy.name);
    setFormDescription(policy.description || "");
    setFormRuleType(policy.rule_type);
    setFormSeverity(policy.severity);
    setFormThreshold(
      policy.parameters?.threshold ?? RULE_METADATA[policy.rule_type]?.defaultThreshold ?? 45
    );
    setFormMaxAllowed(
      policy.parameters?.max_allowed ?? RULE_METADATA[policy.rule_type]?.defaultMaxAllowed ?? 0
    );
    setFormCategories(
      Array.isArray(policy.parameters?.categories)
        ? policy.parameters.categories.join(",")
        : DEFAULT_INFRA_CATEGORIES
    );
    setFormError(null);
    setIsFormOpen(true);
  };

  const handleFormRuleTypeChange = (ruleType: PolicyRuleType) => {
    setFormRuleType(ruleType);
    const meta = RULE_METADATA[ruleType];
    if (!editingPolicy) {
      setFormName(meta.name);
      setFormDescription(meta.description);
    }
    if (meta.hasThreshold) {
      setFormThreshold(meta.defaultThreshold ?? 50);
    }
    if (meta.hasMaxAllowed) {
      setFormMaxAllowed(meta.defaultMaxAllowed ?? 0);
    }
    if (meta.hasCategories) {
      setFormCategories(DEFAULT_INFRA_CATEGORIES);
    }
  };

  const toggleCategoryChip = (cat: string) => {
    const current = formCategories
      .split(",")
      .map((c) => c.trim())
      .filter(Boolean);
    const next = current.includes(cat) ? current.filter((c) => c !== cat) : [...current, cat];
    setFormCategories(next.join(","));
  };

  const handleFormSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!formName.trim()) {
      setFormError("Policy name is required.");
      return;
    }

    const params: Record<string, any> = {};
    if (RULE_METADATA[formRuleType].hasThreshold) {
      if (isNaN(formThreshold) || formThreshold < 0 || formThreshold > 100) {
        setFormError("Threshold must be a valid number between 0 and 100.");
        return;
      }
      params.threshold = Number(formThreshold);
    }
    if (RULE_METADATA[formRuleType].hasMaxAllowed) {
      if (isNaN(formMaxAllowed) || formMaxAllowed < 0) {
        setFormError("Max allowed must be a non-negative integer.");
        return;
      }
      params.max_allowed = Number(formMaxAllowed);
    }
    if (RULE_METADATA[formRuleType].hasCategories) {
      const cats = formCategories
        .split(",")
        .map((c) => c.trim().toLowerCase())
        .filter(Boolean);
      if (cats.length === 0) {
        setFormError("Select at least one infrastructure file category.");
        return;
      }
      params.categories = cats;
    }

    setIsSubmitting(true);
    try {
      if (editingPolicy) {
        const payload: PolicyUpdateRequest = {
          name: formName.trim(),
          description: formDescription.trim() || undefined,
          rule_type: formRuleType,
          severity: formSeverity,
          parameters: params,
        };
        const updated = await updateRepositoryPolicy(repositoryId, editingPolicy.id, payload);
        setPolicies((prev) => prev.map((p) => (p.id === editingPolicy.id ? updated : p)));
        setActionSuccess("Policy updated successfully.");
      } else {
        const payload: PolicyCreateRequest = {
          name: formName.trim(),
          description: formDescription.trim() || undefined,
          rule_type: formRuleType,
          severity: formSeverity,
          is_enabled: true,
          parameters: params,
        };
        const created = await createRepositoryPolicy(repositoryId, payload);
        setPolicies((prev) => [...prev, created]);
        setActionSuccess("New review policy created.");
      }
      setIsFormOpen(false);
      setTimeout(() => setActionSuccess(null), 4000);
    } catch (err: any) {
      setFormError(err.message || "Failed to save policy.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDeletePolicy = async (policyId: string) => {
    try {
      await deleteRepositoryPolicy(repositoryId, policyId);
      setPolicies((prev) => prev.filter((p) => p.id !== policyId));
      setDeletingPolicyId(null);
      setActionSuccess("Policy deleted.");
      setTimeout(() => setActionSuccess(null), 3000);
    } catch (err: any) {
      setError(err.message || "Failed to delete policy.");
    }
  };

  if (!isOpen) return null;

  const selectedCats = new Set(
    formCategories
      .split(",")
      .map((c) => c.trim().toLowerCase())
      .filter(Boolean)
  );

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-[var(--modal-overlay)] backdrop-blur-sm animate-in fade-in duration-200"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Pull Request Review Policies"
    >
      <div
        className="relative w-full max-w-4xl max-h-[90vh] bg-[var(--modal-bg)] border border-[var(--border)] rounded-xl shadow-2xl flex flex-col overflow-hidden text-[var(--primary-text)]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-4 border-b border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-cyan-500/10 border border-cyan-500/25 text-cyan-600 dark:text-cyan-400">
              <ShieldCheck size={20} />
            </div>
            <div>
              <h2 className="text-[17px] font-semibold text-[var(--primary-text)] flex items-center gap-2">
                Pull Request Review Policies & Gates
              </h2>
              <p className="text-[12px] text-[var(--secondary-text)]">
                Define deterministic repository risk thresholds and verification gates for PR reviews.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleSeedStarters}
              disabled={isLoading}
              title="Populate recommended starter review gates"
              className="px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:bg-[var(--surface-hover)] text-[var(--primary-text)] text-[12px] font-medium transition-all flex items-center gap-1.5"
            >
              <Sparkles size={13} className="text-amber-500 dark:text-amber-400" />
              Seed Starters
            </button>
            <button
              type="button"
              onClick={openCreateForm}
              className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-[12px] font-semibold transition-all flex items-center gap-1.5"
            >
              <Plus size={14} />
              Add Policy
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Review Policies"
              className="p-1.5 rounded-lg text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-colors ml-1"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Informational Guidance Notice */}
        <div className="bg-[var(--background)] border-b border-[var(--border)] px-6 py-2.5 flex items-center gap-2.5 text-[12px] text-[var(--secondary-text)]">
          <Info size={14} className="text-cyan-600 dark:text-cyan-400 flex-shrink-0" />
          <span>
            Policies provide <strong>review guidance and risk findings</strong>. They do not automatically approve, block, or modify GitHub pull requests.
          </span>
        </div>

        {/* Alerts */}
        {actionSuccess && (
          <div className="mx-6 mt-4 p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-300 text-[12px] flex items-center gap-2">
            <CheckCircle2 size={15} />
            <span>{actionSuccess}</span>
          </div>
        )}
        {error && (
          <div className="mx-6 mt-4 p-3 rounded-lg bg-rose-500/10 border border-rose-500/25 text-rose-700 dark:text-rose-300 text-[12px] flex items-center gap-2">
            <AlertCircle size={15} />
            <span>{error}</span>
          </div>
        )}

        {/* Content Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {isLoading && policies.length === 0 ? (
            <div className="py-20 flex flex-col items-center justify-center text-[var(--muted-text)]">
              <Loader2 size={28} className="animate-spin mb-3 text-cyan-600 dark:text-cyan-400" />
              <p className="text-[13px]">Loading repository review policies...</p>
            </div>
          ) : policies.length === 0 ? (
            <div className="py-16 text-center border border-dashed border-[var(--border)] rounded-xl p-8 bg-[var(--surface)]">
              <ShieldAlert size={36} className="mx-auto mb-3 text-[var(--muted-text)]" />
              <h3 className="text-[15px] font-medium text-[var(--primary-text)] mb-1">
                No review policies configured
              </h3>
              <p className="text-[13px] text-[var(--secondary-text)] max-w-md mx-auto mb-6">
                Configure deterministic risk policies to flag high operational risks, breaking contracts, or unverified Git snapshots.
              </p>
              <div className="flex items-center justify-center gap-3 flex-wrap">
                <button
                  type="button"
                  onClick={handleSeedStarters}
                  className="px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-[13px] font-medium transition-colors flex items-center gap-2"
                >
                  <Sparkles size={15} />
                  Enable Starter Policies
                </button>
                <button
                  type="button"
                  onClick={openCreateForm}
                  className="px-4 py-2 rounded-lg border border-[var(--border)] bg-[var(--background)] hover:bg-[var(--surface-hover)] text-[var(--primary-text)] text-[13px] font-medium transition-colors"
                >
                  Create Custom Policy
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {policies.map((policy) => {
                const meta = RULE_METADATA[policy.rule_type] || {
                  name: policy.rule_type,
                  description: "",
                };
                const sevStyle = SEVERITY_COLORS[policy.severity] || SEVERITY_COLORS.high;
                return (
                  <div
                    key={policy.id}
                    className={`p-4 rounded-xl border transition-all ${
                      policy.is_enabled
                        ? "bg-[var(--surface)] border-[var(--border)] hover:border-[var(--border-hover)]"
                        : "bg-[var(--background)] border-[var(--border)] opacity-65"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-4">
                      <div className="space-y-1.5 flex-1 min-w-0">
                        <div className="flex items-center gap-2.5 flex-wrap">
                          <span className="font-semibold text-[14px] text-[var(--primary-text)]">
                            {policy.name}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded text-[11px] font-semibold border ${sevStyle.bg} ${sevStyle.text} ${sevStyle.border} uppercase`}
                          >
                            {policy.severity}
                          </span>
                          <span className="px-2 py-0.5 rounded bg-[var(--background)] text-[var(--secondary-text)] text-[11px] font-mono border border-[var(--border)]">
                            {policy.rule_type}
                          </span>
                          {!policy.is_enabled && (
                            <span className="px-2 py-0.5 rounded bg-[var(--surface-hover)] text-[var(--muted-text)] text-[11px] font-semibold border border-[var(--border)]">
                              DISABLED (SKIPPED)
                            </span>
                          )}
                        </div>
                        <p className="text-[12px] text-[var(--secondary-text)] leading-relaxed">
                          {policy.description || meta.description}
                        </p>

                        <div className="flex items-center flex-wrap gap-2 pt-1 text-[11px] text-[var(--secondary-text)]">
                          {policy.parameters?.threshold !== undefined && (
                            <span className="bg-[var(--background)] px-2 py-0.5 rounded border border-[var(--border)] font-mono">
                              Threshold: &ge; {policy.parameters.threshold}
                            </span>
                          )}
                          {policy.parameters?.max_allowed !== undefined && (
                            <span className="bg-[var(--background)] px-2 py-0.5 rounded border border-[var(--border)] font-mono">
                              Max Allowed: {policy.parameters.max_allowed}
                            </span>
                          )}
                          {policy.parameters?.categories && (
                            <span className="bg-[var(--background)] px-2 py-0.5 rounded border border-[var(--border)] font-mono">
                              Categories:{" "}
                              {Array.isArray(policy.parameters.categories)
                                ? policy.parameters.categories.join(", ")
                                : policy.parameters.categories}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-2 flex-shrink-0 pt-1">
                        <button
                          type="button"
                          onClick={() => handleToggleEnabled(policy)}
                          title={policy.is_enabled ? "Disable policy" : "Enable policy"}
                          aria-label={policy.is_enabled ? "Disable policy" : "Enable policy"}
                          className="p-1 text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                        >
                          {policy.is_enabled ? (
                            <ToggleRight size={26} className="text-cyan-600 dark:text-cyan-400" />
                          ) : (
                            <ToggleLeft size={26} className="text-[var(--muted-text)]" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => openEditForm(policy)}
                          title="Edit policy"
                          aria-label="Edit policy"
                          className="p-1.5 rounded-lg border border-[var(--border)] hover:border-[var(--border-hover)] hover:bg-[var(--surface-hover)] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                        >
                          <Edit2 size={14} />
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeletingPolicyId(policy.id)}
                          title="Delete policy"
                          aria-label="Delete policy"
                          className="p-1.5 rounded-lg border border-[var(--border)] hover:border-rose-500/40 hover:bg-rose-500/10 text-[var(--muted-text)] hover:text-rose-600 dark:hover:text-rose-400 transition-colors"
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-[var(--border)] bg-[var(--surface)] flex items-center justify-between text-[12px] text-[var(--secondary-text)]">
          <span>
            {policies.filter((p) => p.is_enabled).length} active •{" "}
            {policies.filter((p) => !p.is_enabled).length} disabled of {policies.length} total review policies
          </span>
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-1.5 rounded-lg bg-[var(--background)] border border-[var(--border)] hover:bg-[var(--surface-hover)] text-[var(--primary-text)] text-[12px] font-medium transition-colors"
          >
            Close
          </button>
        </div>
      </div>

      {/* Create / Edit Policy Form Modal */}
      {isFormOpen && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center p-4 bg-[var(--modal-overlay)] backdrop-blur-sm animate-in fade-in duration-150"
          onClick={() => setIsFormOpen(false)}
        >
          <div
            className="w-full max-w-lg bg-[var(--modal-bg)] border border-[var(--border)] rounded-xl shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-6 py-4 border-b border-[var(--border)] bg-[var(--surface)]">
              <h3 className="text-[16px] font-semibold text-[var(--primary-text)]">
                {editingPolicy ? "Edit Review Policy" : "Create Review Policy"}
              </h3>
              <button
                type="button"
                onClick={() => setIsFormOpen(false)}
                aria-label="Close form"
                className="text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
              >
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleFormSubmit} className="p-6 space-y-4">
              {formError && (
                <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/25 text-rose-700 dark:text-rose-300 text-[12px] flex items-center gap-2">
                  <AlertCircle size={15} />
                  <span>{formError}</span>
                </div>
              )}

              <div>
                <label className="block text-[12px] font-medium text-[var(--secondary-text)] mb-1.5">
                  Rule Gate Type
                </label>
                <select
                  value={formRuleType}
                  onChange={(e) => handleFormRuleTypeChange(e.target.value as PolicyRuleType)}
                  disabled={!!editingPolicy}
                  className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-cyan-500 disabled:opacity-60"
                >
                  {Object.entries(RULE_METADATA).map(([key, meta]) => (
                    <option key={key} value={key}>
                      {meta.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-[12px] font-medium text-[var(--secondary-text)] mb-1.5">
                  Policy Name
                </label>
                <input
                  type="text"
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  placeholder="e.g., Flag High Operational Risk"
                  className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-cyan-500"
                  required
                />
              </div>

              <div>
                <label className="block text-[12px] font-medium text-[var(--secondary-text)] mb-1.5">
                  Description
                </label>
                <textarea
                  value={formDescription}
                  onChange={(e) => setFormDescription(e.target.value)}
                  rows={2}
                  placeholder="Explain why this review gate is enforced..."
                  className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-cyan-500 resize-none"
                />
              </div>

              <div>
                <label className="block text-[12px] font-medium text-[var(--secondary-text)] mb-1.5">
                  Gate Severity
                </label>
                <select
                  value={formSeverity}
                  onChange={(e) => setFormSeverity(e.target.value as PolicySeverity)}
                  className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-cyan-500"
                >
                  <option value="low">Low (Advisory)</option>
                  <option value="medium">Medium (Warning)</option>
                  <option value="high">High (Requires Senior Review)</option>
                  <option value="critical">Critical (Blocking Risk)</option>
                </select>
              </div>

              {RULE_METADATA[formRuleType].hasThreshold && (
                <div>
                  <div className="flex justify-between items-center mb-1.5">
                    <label className="text-[12px] font-medium text-[var(--secondary-text)]">
                      Score Threshold (&ge; value triggers gate)
                    </label>
                    <span className="font-mono text-[12px] text-cyan-600 dark:text-cyan-400 font-semibold">
                      {formThreshold}/100
                    </span>
                  </div>
                  <input
                    type="range"
                    min="0"
                    max="100"
                    value={formThreshold}
                    onChange={(e) => setFormThreshold(Number(e.target.value))}
                    className="w-full accent-cyan-500"
                  />
                  <div className="flex justify-between text-[10px] text-[var(--muted-text)] mt-1">
                    <span>0 (Triggers always)</span>
                    <span>50 (Moderate)</span>
                    <span>100 (Max strictness)</span>
                  </div>
                </div>
              )}

              {RULE_METADATA[formRuleType].hasMaxAllowed && (
                <div>
                  <label className="block text-[12px] font-medium text-[var(--secondary-text)] mb-1.5">
                    Max Allowed Unresolved Dependencies
                  </label>
                  <input
                    type="number"
                    min="0"
                    max="50"
                    value={formMaxAllowed}
                    onChange={(e) => setFormMaxAllowed(Number(e.target.value))}
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-cyan-500"
                  />
                  <p className="text-[11px] text-[var(--muted-text)] mt-1">
                    0 means any unresolved dynamic import triggers this gate.
                  </p>
                </div>
              )}

              {RULE_METADATA[formRuleType].hasCategories && (
                <div>
                  <label className="block text-[12px] font-medium text-[var(--secondary-text)] mb-1.5">
                    Watched Infrastructure Categories
                  </label>
                  <div className="flex flex-wrap gap-1.5 mb-2">
                    {CANONICAL_INFRA_CATEGORIES.map((cat) => {
                      const active = selectedCats.has(cat);
                      return (
                        <button
                          key={cat}
                          type="button"
                          onClick={() => toggleCategoryChip(cat)}
                          className={`px-2 py-1 rounded text-[11px] font-mono border transition-colors ${
                            active
                              ? "bg-cyan-500/15 border-cyan-500/40 text-cyan-700 dark:text-cyan-300 font-semibold"
                              : "bg-[var(--background)] border-[var(--border)] text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                          }`}
                        >
                          {cat}
                        </button>
                      );
                    })}
                  </div>
                  <input
                    type="text"
                    value={formCategories}
                    onChange={(e) => setFormCategories(e.target.value)}
                    placeholder={DEFAULT_INFRA_CATEGORIES}
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[12px] font-mono text-[var(--primary-text)] focus:outline-none focus:border-cyan-500"
                  />
                  <p className="text-[11px] text-[var(--muted-text)] mt-1">
                    Canonical categories: {CANONICAL_INFRA_CATEGORIES.join(", ")}
                  </p>
                </div>
              )}

              <div className="flex items-center justify-end gap-3 pt-3 border-t border-[var(--border)]">
                <button
                  type="button"
                  onClick={() => setIsFormOpen(false)}
                  className="px-4 py-2 rounded-lg bg-[var(--surface)] border border-[var(--border)] hover:bg-[var(--surface-hover)] text-[var(--secondary-text)] text-[13px] font-medium transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-[13px] font-semibold transition-colors flex items-center gap-1.5"
                >
                  {isSubmitting && <Loader2 size={14} className="animate-spin" />}
                  {editingPolicy ? "Save Changes" : "Create Policy"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deletingPolicyId && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center p-4 bg-[var(--modal-overlay)] backdrop-blur-sm animate-in fade-in duration-150"
          onClick={() => setDeletingPolicyId(null)}
        >
          <div
            className="w-full max-w-sm bg-[var(--modal-bg)] border border-[var(--border)] rounded-xl p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <h4 className="text-[15px] font-semibold text-[var(--primary-text)] mb-2">
              Delete Review Policy?
            </h4>
            <p className="text-[12px] text-[var(--secondary-text)] mb-5 leading-relaxed">
              Are you sure you want to remove this policy? Future PR change sets will no longer be evaluated against this gate.
            </p>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeletingPolicyId(null)}
                className="px-3 py-1.5 rounded-lg bg-[var(--surface)] border border-[var(--border)] hover:bg-[var(--surface-hover)] text-[var(--primary-text)] text-[12px] font-medium"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => handleDeletePolicy(deletingPolicyId)}
                className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-[12px] font-medium"
              >
                Delete Policy
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
