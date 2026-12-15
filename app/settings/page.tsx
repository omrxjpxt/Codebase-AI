"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ApiError,
  BudgetPricing,
  BudgetSummary,
  User as UserType,
  changePassword,
  clearLegacyAuthToken,
  deleteGithubToken,
  fetchApi,
  getBudgetPricing,
  getBudgetSummary,
  getGithubTokenStatus,
  getUtf8ByteLength,
  logoutUser,
  saveGithubToken,
  updateUserProfile,
} from "@/lib/api";
import AppSidebar from "@/components/layout/AppSidebar";
import {
  User,
  LogOut,
  Trash2,
  ShieldAlert,
  Monitor,
  Moon,
  Sun,
  Database,
  KeyRound,
  Lock,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  DollarSign,
} from "lucide-react";
import { useTheme } from "next-themes";
import Link from "next/link";
import { toast } from "sonner";
import ConfirmDialog from "@/components/ui/confirm-dialog";

export default function SettingsPage() {
  const router = useRouter();
  const [user, setUser] = useState<UserType | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [dialogState, setDialogState] = useState<{
    type: "clear-history" | "delete-account" | "logout" | null;
  }>({ type: null });
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  // Profile name edit
  const [displayName, setDisplayName] = useState("");
  const [isSavingName, setIsSavingName] = useState(false);

  // Change password
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [isChangingPassword, setIsChangingPassword] = useState(false);

  // GitHub PAT
  const [githubConfigured, setGithubConfigured] = useState(false);
  const [githubPatInput, setGithubPatInput] = useState("");
  const [isSavingPat, setIsSavingPat] = useState(false);

  // Budget & pricing
  const [budgetSummary, setBudgetSummary] = useState<BudgetSummary | null>(null);
  const [budgetPricing, setBudgetPricing] = useState<BudgetPricing | null>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  const loadSettings = useCallback(async () => {
    setIsLoading(true);
    setLoadError("");
    try {
      const me: UserType = await fetchApi("/auth/me", { silent: true });
      setUser(me);
      setDisplayName(me.name || "");
      setGithubConfigured(Boolean(me.has_github_token));

      const [patRes, summaryRes, pricingRes] = await Promise.all([
        getGithubTokenStatus().catch(() => null),
        getBudgetSummary().catch(() => null),
        getBudgetPricing().catch(() => null),
      ]);

      if (patRes) {
        setGithubConfigured(Boolean(patRes.configured ?? patRes.has_token));
      }
      if (summaryRes) setBudgetSummary(summaryRes);
      if (pricingRes) setBudgetPricing(pricingRes);
    } catch (err: any) {
      if (err instanceof ApiError && err.status === 401) {
        clearLegacyAuthToken();
        router.replace("/login");
        return;
      }
      setLoadError(err?.message || "Failed to load account settings.");
    } finally {
      setIsLoading(false);
    }
  }, [router]);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  const handleSaveName = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSavingName(true);
    try {
      const updated = await updateUserProfile({ name: displayName.trim() });
      setUser(updated);
      setDisplayName(updated.name || "");
      toast.success("Profile name updated.");
    } catch (e: any) {
      toast.error(e.message || "Failed to update profile name.");
    } finally {
      setIsSavingName(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentPassword || !newPassword) {
      toast.error("Please fill in your current and new passwords.");
      return;
    }
    if (newPassword.length < 8) {
      toast.error("New password must be at least 8 characters long.");
      return;
    }
    if (getUtf8ByteLength(newPassword) > 72) {
      toast.error("New password cannot exceed 72 bytes.");
      return;
    }
    if (newPassword !== confirmNewPassword) {
      toast.error("New passwords do not match.");
      return;
    }

    setIsChangingPassword(true);
    try {
      const res = await changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmNewPassword("");
      toast.success(res.message || "Password changed successfully.");
    } catch (e: any) {
      toast.error(e.message || "Failed to change password.");
    } finally {
      setIsChangingPassword(false);
    }
  };

  const handleSavePat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!githubPatInput.trim()) {
      toast.error("Please enter a GitHub Personal Access Token.");
      return;
    }
    setIsSavingPat(true);
    try {
      const res = await saveGithubToken(githubPatInput.trim());
      setGithubConfigured(Boolean(res.configured ?? res.has_token));
      setGithubPatInput("");
      toast.success("GitHub token encrypted and saved.");
    } catch (e: any) {
      toast.error(e.message || "Failed to save GitHub token.");
    } finally {
      setIsSavingPat(false);
    }
  };

  const handleRemovePat = async () => {
    setIsSavingPat(true);
    try {
      await deleteGithubToken();
      setGithubConfigured(false);
      setGithubPatInput("");
      toast.success("GitHub token removed.");
    } catch (e: any) {
      toast.error(e.message || "Failed to remove GitHub token.");
    } finally {
      setIsSavingPat(false);
    }
  };

  const handleClearHistory = async () => {
    try {
      await fetchApi("/repositories/chat-sessions/all", { method: "DELETE" });
      toast.success("Chat history cleared successfully.");
      setDialogState({ type: null });
    } catch (e: any) {
      toast.error(e.message || "Failed to clear history.");
    }
  };

  const handleDeleteAccount = async () => {
    try {
      await fetchApi("/auth/me", { method: "DELETE" });
      await logoutUser().catch(() => {});
      toast.success("Account deleted successfully.");
      window.location.replace("/login");
    } catch (e: any) {
      toast.error(e.message || "Failed to delete account.");
    }
  };

  const handleLogout = async () => {
    await logoutUser().catch(() => {});
    window.location.replace("/login");
  };

  if (isLoading) {
    return (
      <div className="flex h-screen bg-[var(--background)] overflow-hidden">
        <AppSidebar />
        <div className="flex-1 ml-14 flex items-center justify-center">
          <Loader2 className="animate-spin text-[var(--muted-text)]" size={28} />
        </div>
      </div>
    );
  }

  if (loadError && !user) {
    return (
      <div className="flex h-screen bg-[var(--background)] overflow-hidden">
        <AppSidebar />
        <div className="flex-1 ml-14 flex items-center justify-center p-4">
          <div className="p-5 rounded-[12px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 max-w-md text-center">
            <p className="font-semibold text-[14px] mb-1">Unable to load settings</p>
            <p className="text-[13px] opacity-90 mb-4">{loadError}</p>
            <button
              type="button"
              onClick={loadSettings}
              className="px-4 py-2 bg-red-500/20 hover:bg-red-500/30 rounded-[8px] text-[13px] font-medium transition-colors"
            >
              Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const activeChatModel = budgetPricing?.active_models?.chat || "gemini-3.8-flash";
  const activeEmbedModel = budgetPricing?.active_models?.embedding || "gemini-embedding-2";
  const killSwitchActive = Boolean(
    budgetSummary?.kill_switch_active ?? budgetSummary?.emergency_kill_switch
  );

  return (
    <div className="flex min-h-screen bg-[var(--background)] text-[var(--primary-text)]">
      <AppSidebar user={user} />

      <div className="flex-1 ml-14 pb-20">
        <header className="border-b border-[var(--border)] bg-[var(--background)] sticky top-0 z-10">
          <div className="max-w-[820px] mx-auto px-6 h-16 flex items-center justify-between">
            <Link
              href="/dashboard"
              className="text-[14px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
            >
              ← Back to Dashboard
            </Link>
          </div>
        </header>

        <main className="max-w-[820px] mx-auto px-6 pt-10">
          <h1 className="text-[28px] font-bold text-[var(--primary-text)] mb-8 tracking-tight">Settings</h1>

          <div className="space-y-8">
            {/* Account Information */}
            <section>
              <h2 className="text-[16px] font-semibold text-[var(--primary-text)] mb-4 flex items-center gap-2">
                <User size={18} className="text-[var(--secondary-text)]" />
                Account Information
              </h2>
              <div className="bg-[var(--surface)] border border-[var(--border)] rounded-xl p-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-[var(--border)]">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">Email Address</p>
                    <p className="text-[13px] text-[var(--secondary-text)] mt-1">{user?.email}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="px-2.5 py-1 rounded-full text-[11px] font-medium bg-[var(--background)] border border-[var(--border)] text-[var(--secondary-text)] capitalize">
                      {user?.auth_provider || "local"} auth
                    </span>
                    {user?.is_verified ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-400">
                        <CheckCircle2 size={12} />
                        Verified
                      </span>
                    ) : (
                      <Link
                        href={`/verify-email?email=${encodeURIComponent(user?.email || "")}`}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-medium bg-amber-500/10 border border-amber-500/25 text-amber-700 dark:text-amber-400 hover:opacity-80"
                      >
                        <AlertTriangle size={12} />
                        Unverified — Verify
                      </Link>
                    )}
                  </div>
                </div>

                {/* Display Name */}
                <form onSubmit={handleSaveName} className="pb-4 border-b border-[var(--border)]">
                  <label
                    htmlFor="settings-display-name"
                    className="block text-[14px] font-medium text-[var(--primary-text)] mb-1"
                  >
                    Display Name
                  </label>
                  <p className="text-[12px] text-[var(--secondary-text)] mb-3">
                    Shown in your dashboard greeting and sidebar profile badge.
                  </p>
                  <div className="flex items-center gap-3">
                    <input
                      id="settings-display-name"
                      type="text"
                      maxLength={120}
                      value={displayName}
                      onChange={(e) => setDisplayName(e.target.value)}
                      placeholder="Your name"
                      className="flex-1 bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)]"
                    />
                    <button
                      type="submit"
                      disabled={isSavingName}
                      className="px-4 py-2 rounded-lg bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[13px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-colors disabled:opacity-60"
                    >
                      {isSavingName ? "Saving..." : "Save Name"}
                    </button>
                  </div>
                </form>

                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">Log out</p>
                    <p className="text-[13px] text-[var(--secondary-text)] mt-1">
                      Sign out of your account on this device.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setDialogState({ type: "logout" })}
                    className="px-4 py-2 bg-[var(--border)] hover:bg-[var(--border-hover)] text-[var(--primary-text)] text-[13px] font-medium rounded-lg transition-colors flex items-center gap-2"
                  >
                    <LogOut size={14} />
                    Log out
                  </button>
                </div>
              </div>
            </section>

            {/* Security & Password */}
            <section>
              <h2 className="text-[16px] font-semibold text-[var(--primary-text)] mb-4 flex items-center gap-2">
                <Lock size={18} className="text-[var(--secondary-text)]" />
                Password & Security
              </h2>
              <div className="bg-[var(--surface)] border border-[var(--border)] rounded-xl p-5">
                {user?.auth_provider === "github" ? (
                  <p className="text-[13px] text-[var(--secondary-text)]">
                    This account signs in via GitHub OAuth. Password changes apply to local email/password credentials only.
                  </p>
                ) : (
                  <form onSubmit={handleChangePassword} className="space-y-3">
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                      <div>
                        <label
                          htmlFor="current-password"
                          className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-wider mb-1.5"
                        >
                          Current Password
                        </label>
                        <input
                          id="current-password"
                          type="password"
                          value={currentPassword}
                          onChange={(e) => setCurrentPassword(e.target.value)}
                          placeholder="••••••••"
                          className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-[var(--input-focus-border)]"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="new-password"
                          className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-wider mb-1.5"
                        >
                          New Password
                        </label>
                        <input
                          id="new-password"
                          type="password"
                          value={newPassword}
                          onChange={(e) => setNewPassword(e.target.value)}
                          placeholder="8–72 bytes"
                          className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-[var(--input-focus-border)]"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="confirm-new-password"
                          className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-wider mb-1.5"
                        >
                          Confirm New Password
                        </label>
                        <input
                          id="confirm-new-password"
                          type="password"
                          value={confirmNewPassword}
                          onChange={(e) => setConfirmNewPassword(e.target.value)}
                          placeholder="Repeat new password"
                          className="w-full bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] text-[var(--primary-text)] focus:outline-none focus:border-[var(--input-focus-border)]"
                        />
                      </div>
                    </div>
                    <div className="flex justify-end pt-1">
                      <button
                        type="submit"
                        disabled={isChangingPassword}
                        className="px-4 py-2 rounded-lg bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[13px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-colors disabled:opacity-60"
                      >
                        {isChangingPassword ? "Updating..." : "Change Password"}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            </section>

            {/* GitHub Personal Access Token */}
            <section>
              <h2 className="text-[16px] font-semibold text-[var(--primary-text)] mb-4 flex items-center gap-2">
                <KeyRound size={18} className="text-[var(--secondary-text)]" />
                GitHub Integration
              </h2>
              <div className="bg-[var(--surface)] border border-[var(--border)] rounded-xl p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">
                      Personal Access Token (PAT)
                    </p>
                    <p className="text-[12px] text-[var(--secondary-text)] mt-1">
                      Stored encrypted server-side for read-only PR blast-radius analysis, private repo imports, and higher GitHub API rate limits.
                    </p>
                  </div>
                  <span
                    className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
                      githubConfigured
                        ? "bg-emerald-500/10 border-emerald-500/25 text-emerald-700 dark:text-emerald-400"
                        : "bg-[var(--background)] border-[var(--border)] text-[var(--secondary-text)]"
                    }`}
                  >
                    {githubConfigured ? "Configured" : "Not configured"}
                  </span>
                </div>

                <form onSubmit={handleSavePat} className="flex flex-wrap items-center gap-3">
                  <input
                    type="password"
                    value={githubPatInput}
                    onChange={(e) => setGithubPatInput(e.target.value)}
                    placeholder={githubConfigured ? "Enter new PAT to rotate..." : "ghp_... or github_pat_..."}
                    className="flex-1 min-w-[220px] bg-[var(--background)] border border-[var(--border)] rounded-lg px-3 py-2 text-[13px] font-mono text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)]"
                  />
                  <button
                    type="submit"
                    disabled={isSavingPat}
                    className="px-4 py-2 rounded-lg bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[13px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-colors disabled:opacity-60"
                  >
                    {isSavingPat ? "Saving..." : githubConfigured ? "Update Token" : "Save Token"}
                  </button>
                  {githubConfigured && (
                    <button
                      type="button"
                      onClick={handleRemovePat}
                      disabled={isSavingPat}
                      className="px-3 py-2 rounded-lg border border-red-500/30 text-red-600 dark:text-red-400 hover:bg-red-500/10 text-[13px] font-medium transition-colors disabled:opacity-60"
                    >
                      Remove
                    </button>
                  )}
                </form>
              </div>
            </section>

            {/* Preferences */}
            <section>
              <h2 className="text-[16px] font-semibold text-[var(--primary-text)] mb-4 flex items-center gap-2">
                <Monitor size={18} className="text-[var(--secondary-text)]" />
                Preferences
              </h2>
              <div className="bg-[var(--surface)] border border-[var(--border)] rounded-xl p-5 space-y-6">
                <div className="flex items-center justify-between gap-4">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">Theme</p>
                    <p className="text-[13px] text-[var(--secondary-text)] mt-1">
                      Select your preferred application theme.
                    </p>
                  </div>
                  <div className="flex bg-[var(--background)] border border-[var(--border)] rounded-lg p-1">
                    <button
                      type="button"
                      onClick={() => setTheme("light")}
                      className={`p-2 rounded-md transition-colors ${
                        mounted && theme === "light"
                          ? "bg-[var(--border)] text-[var(--primary-text)]"
                          : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                      }`}
                      title="Light mode"
                      aria-label="Light mode"
                    >
                      <Sun size={16} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setTheme("dark")}
                      className={`p-2 rounded-md transition-colors ${
                        mounted && theme === "dark"
                          ? "bg-[var(--border)] text-[var(--primary-text)]"
                          : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                      }`}
                      title="Dark mode"
                      aria-label="Dark mode"
                    >
                      <Moon size={16} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setTheme("system")}
                      className={`p-2 rounded-md transition-colors ${
                        mounted && theme === "system"
                          ? "bg-[var(--border)] text-[var(--primary-text)]"
                          : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
                      }`}
                      title="System theme"
                      aria-label="System theme"
                    >
                      <Monitor size={16} />
                    </button>
                  </div>
                </div>

                <div className="pt-6 border-t border-[var(--border)] flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">Active AI Models</p>
                    <p className="text-[13px] text-[var(--secondary-text)] mt-1">
                      Server-configured models for repository chat and semantic embeddings.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-[var(--background)] border border-[var(--border)] text-[var(--primary-text)] text-[12px] font-mono rounded-lg">
                      <Database size={13} className="text-[var(--secondary-text)]" />
                      {activeChatModel}
                    </span>
                    <span className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-[var(--background)] border border-[var(--border)] text-[var(--secondary-text)] text-[12px] font-mono rounded-lg">
                      {activeEmbedModel}
                    </span>
                  </div>
                </div>
              </div>
            </section>

            {/* AI Budget & Safeguards */}
            <section>
              <h2 className="text-[16px] font-semibold text-[var(--primary-text)] mb-4 flex items-center gap-2">
                <DollarSign size={18} className="text-[var(--secondary-text)]" />
                AI Budget & Safeguards
              </h2>
              <div className="bg-[var(--surface)] border border-[var(--border)] rounded-xl p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">
                      Emergency AI Spending Kill Switch
                    </p>
                    <p className="text-[12px] text-[var(--secondary-text)] mt-0.5">
                      When active, static AST analysis, search, and file exploration remain available while AI chat/embedding calls are paused.
                    </p>
                  </div>
                  <span
                    className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
                      killSwitchActive
                        ? "bg-amber-500/10 border-amber-500/25 text-amber-700 dark:text-amber-400"
                        : "bg-emerald-500/10 border-emerald-500/25 text-emerald-700 dark:text-emerald-400"
                    }`}
                  >
                    {killSwitchActive ? "Active (AI Paused)" : "Inactive (AI Enabled)"}
                  </span>
                </div>

                {budgetSummary && (
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-[var(--border)] text-[12px]">
                    <div className="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)]">
                      <p className="text-[var(--muted-text)] uppercase text-[10px] font-semibold tracking-wider">
                        Your Daily Spend
                      </p>
                      <p className="text-[15px] font-mono font-semibold text-[var(--primary-text)] mt-1">
                        ${Number(budgetSummary.user_daily_spend_usd ?? 0).toFixed(4)} / $
                        {Number(
                          budgetSummary.user_daily_limit_usd ??
                            budgetPricing?.limits?.user_daily_budget_usd ??
                            2.0
                        ).toFixed(2)}
                      </p>
                    </div>
                    <div className="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)]">
                      <p className="text-[var(--muted-text)] uppercase text-[10px] font-semibold tracking-wider">
                        Platform Daily Spend
                      </p>
                      <p className="text-[15px] font-mono font-semibold text-[var(--primary-text)] mt-1">
                        ${Number(budgetSummary.daily_spend_usd ?? 0).toFixed(4)} / $
                        {Number(
                          budgetSummary.daily_limit_usd ??
                            budgetPricing?.limits?.daily_budget_usd ??
                            10.0
                        ).toFixed(2)}
                      </p>
                    </div>
                    <div className="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)]">
                      <p className="text-[var(--muted-text)] uppercase text-[10px] font-semibold tracking-wider">
                        Monthly Spend
                      </p>
                      <p className="text-[15px] font-mono font-semibold text-[var(--primary-text)] mt-1">
                        ${Number(budgetSummary.monthly_spend_usd ?? 0).toFixed(4)} / $
                        {Number(
                          budgetSummary.monthly_limit_usd ??
                            budgetPricing?.limits?.monthly_budget_usd ??
                            50.0
                        ).toFixed(2)}
                      </p>
                    </div>
                  </div>
                )}
              </div>
            </section>

            {/* Danger Zone */}
            <section>
              <h2 className="text-[16px] font-semibold text-red-600 dark:text-red-500 mb-4 flex items-center gap-2">
                <ShieldAlert size={18} />
                Danger Zone
              </h2>
              <div className="bg-[var(--surface)] border border-red-500/20 rounded-xl p-5 space-y-6">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">Clear Chat History</p>
                    <p className="text-[13px] text-[var(--secondary-text)] mt-1">
                      Permanently delete all chat sessions across all repositories.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setDialogState({ type: "clear-history" })}
                    className="px-4 py-2 border border-[var(--border)] hover:border-red-500/50 hover:bg-red-500/10 hover:text-red-500 text-[var(--primary-text)] text-[13px] font-medium rounded-lg transition-colors flex items-center gap-2"
                  >
                    <Trash2 size={14} />
                    Clear History
                  </button>
                </div>

                <div className="pt-6 border-t border-red-500/20 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[14px] font-medium text-[var(--primary-text)]">Delete Account</p>
                    <p className="text-[13px] text-[var(--secondary-text)] mt-1">
                      Permanently delete your account and all associated data.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setDialogState({ type: "delete-account" })}
                    className="px-4 py-2 bg-red-500/10 hover:bg-red-500/20 text-red-600 dark:text-red-500 text-[13px] font-medium rounded-lg transition-colors flex items-center gap-2"
                  >
                    <Trash2 size={14} />
                    Delete Account
                  </button>
                </div>
              </div>
            </section>

            <div className="pt-6 text-center">
              <p className="text-[12px] text-[var(--muted-text)]">CodeBase AI • Workspace Settings</p>
            </div>
          </div>
        </main>
      </div>

      {/* Dialogs */}
      <ConfirmDialog
        isOpen={dialogState.type === "clear-history"}
        onClose={() => setDialogState({ type: null })}
        onConfirm={handleClearHistory}
        title="Clear chat history?"
        description="This will permanently delete all chat sessions across all repositories. This action cannot be undone."
        confirmText="Clear History"
        icon="trash"
        isDestructive={true}
      />

      <ConfirmDialog
        isOpen={dialogState.type === "delete-account"}
        onClose={() => setDialogState({ type: null })}
        onConfirm={handleDeleteAccount}
        title="Delete your account?"
        description="This will permanently delete your account and all associated repositories, files, embeddings, and chat history. This action cannot be undone."
        confirmText="Delete Account"
        icon="warning"
        isDestructive={true}
        requireInputMatch="DELETE"
      />

      <ConfirmDialog
        isOpen={dialogState.type === "logout"}
        onClose={() => setDialogState({ type: null })}
        onConfirm={handleLogout}
        title="Log out?"
        description="You will be signed out of your account on this device."
        confirmText="Log out"
        icon="warning"
        isDestructive={false}
      />
    </div>
  );
}
