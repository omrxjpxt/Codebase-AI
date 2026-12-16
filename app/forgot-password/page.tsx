"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, CheckCircle2, Eye, EyeOff, KeyRound, Mail } from "lucide-react";
import { ApiError, forgotPassword, resetPassword, getUtf8ByteLength } from "@/lib/api";

function ForgotPasswordContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const urlToken = searchParams.get("token") || "";

  const [mode, setMode] = useState<"request" | "reset">(urlToken ? "reset" : "request");
  const [email, setEmail] = useState("");
  const [token, setToken] = useState(urlToken);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [successMsg, setSuccessMsg] = useState("");

  useEffect(() => {
    if (urlToken) {
      setToken(urlToken);
      setMode("reset");
    }
  }, [urlToken]);

  const handleRequestReset = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg("");
    setSuccessMsg("");

    if (!email.trim()) {
      setErrorMsg("Please enter your email address.");
      return;
    }

    setIsLoading(true);
    try {
      const res = await forgotPassword(email.trim());
      setSuccessMsg(
        res.message ||
          "If an account exists for that email address, password reset instructions have been sent."
      );
    } catch (error: any) {
      if (error instanceof ApiError) {
        setErrorMsg(error.message);
      } else {
        setErrorMsg("Cannot connect to server. Please ensure the backend is running.");
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleResetPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg("");
    setSuccessMsg("");

    if (!token.trim()) {
      setErrorMsg("Reset token is required.");
      return;
    }
    if (newPassword.length < 8) {
      setErrorMsg("Password must be at least 8 characters long.");
      return;
    }
    if (getUtf8ByteLength(newPassword) > 72) {
      setErrorMsg("Password cannot exceed 72 bytes.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMsg("Passwords do not match.");
      return;
    }

    setIsLoading(true);
    try {
      const res = await resetPassword(token.trim(), newPassword);
      setSuccessMsg(res.message || "Password reset successfully. Redirecting to sign in...");
      setTimeout(() => {
        router.replace("/login?reset=1");
      }, 1200);
    } catch (error: any) {
      if (error instanceof ApiError) {
        setErrorMsg(error.message || "Failed to reset password. The token may be invalid or expired.");
      } else {
        setErrorMsg("Cannot connect to server. Please ensure the backend is running.");
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--background)] flex flex-col">
      {/* Top logo */}
      <div className="flex justify-center pt-10">
        <Link href="/" className="flex items-center gap-2">
          <div className="w-7 h-7 bg-[var(--logo-bg)] rounded-[6px] flex items-center justify-center">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
              <rect x="1" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="8" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="1" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="8" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
            </svg>
          </div>
          <span className="text-[15px] font-semibold text-[var(--primary-text)]">CodeBase AI</span>
        </Link>
      </div>

      {/* Main content */}
      <div className="flex-1 flex flex-col items-center justify-center px-4 py-10">
        <div className="text-center mb-8">
          <h1 className="text-[32px] font-bold text-[var(--primary-text)] leading-tight mb-2">
            {mode === "request" ? "Reset Your Password" : "Choose a New Password"}
          </h1>
          <p className="text-[14px] text-[var(--secondary-text)] leading-relaxed max-w-md">
            {mode === "request"
              ? "Enter your account email and we'll send you a single-use password reset link."
              : "Enter your reset token and choose a new password (8–72 bytes)."}
          </p>
        </div>

        <div className="w-full max-w-[420px] bg-[var(--surface)] border border-[var(--border)] rounded-[14px] p-7">
          {errorMsg && (
            <div className="mb-4 p-3 rounded-[10px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-[13px]">
              {errorMsg}
            </div>
          )}

          {successMsg && (
            <div className="mb-4 p-3 rounded-[10px] bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-400 text-[13px] flex items-start gap-2">
              <CheckCircle2 size={16} className="mt-0.5 flex-shrink-0" />
              <span>{successMsg}</span>
            </div>
          )}

          {mode === "request" ? (
            <form onSubmit={handleRequestReset} className="space-y-4">
              <div>
                <label
                  htmlFor="reset-email"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                >
                  Email Address
                </label>
                <div className="relative">
                  <Mail size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--muted-text)]" />
                  <input
                    id="reset-email"
                    type="email"
                    autoComplete="email"
                    value={email}
                    onChange={(e) => {
                      setEmail(e.target.value);
                      setErrorMsg("");
                    }}
                    placeholder="name@company.com"
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] pl-10 pr-4 py-3 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={isLoading}
                className={`w-full py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold transition-all flex items-center justify-center gap-2 ${
                  isLoading ? "opacity-70 cursor-not-allowed" : "hover:bg-[var(--btn-primary-hover)]"
                }`}
              >
                {isLoading ? "Sending..." : "Send Reset Link"}
              </button>

              <div className="pt-2 text-center">
                <button
                  type="button"
                  onClick={() => {
                    setMode("reset");
                    setErrorMsg("");
                    setSuccessMsg("");
                  }}
                  className="text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] underline transition-colors"
                >
                  Already have a reset token?
                </button>
              </div>
            </form>
          ) : (
            <form onSubmit={handleResetPassword} className="space-y-4">
              <div>
                <label
                  htmlFor="reset-token"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                >
                  Reset Token
                </label>
                <div className="relative">
                  <KeyRound size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--muted-text)]" />
                  <input
                    id="reset-token"
                    type="text"
                    value={token}
                    onChange={(e) => {
                      setToken(e.target.value);
                      setErrorMsg("");
                    }}
                    placeholder="Paste token from email"
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] pl-10 pr-4 py-3 text-[13px] font-mono text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="new-password"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                >
                  New Password
                </label>
                <div className="relative">
                  <input
                    id="new-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    value={newPassword}
                    onChange={(e) => {
                      setNewPassword(e.target.value);
                      setErrorMsg("");
                    }}
                    placeholder="••••••••"
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] px-4 py-3 pr-11 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors"
                  >
                    {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
              </div>

              <div>
                <label
                  htmlFor="confirm-new-password"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                >
                  Confirm New Password
                </label>
                <input
                  id="confirm-new-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    setErrorMsg("");
                  }}
                  placeholder="••••••••"
                  className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] px-4 py-3 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                />
              </div>

              <button
                type="submit"
                disabled={isLoading}
                className={`w-full py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold transition-all flex items-center justify-center gap-2 ${
                  isLoading ? "opacity-70 cursor-not-allowed" : "hover:bg-[var(--btn-primary-hover)]"
                }`}
              >
                {isLoading ? "Updating..." : "Update Password"}
              </button>

              <div className="pt-2 text-center">
                <button
                  type="button"
                  onClick={() => {
                    setMode("request");
                    setErrorMsg("");
                    setSuccessMsg("");
                  }}
                  className="text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] underline transition-colors"
                >
                  Request a new reset link instead
                </button>
              </div>
            </form>
          )}
        </div>

        <Link
          href="/login"
          className="mt-6 inline-flex items-center gap-1.5 text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
        >
          <ArrowLeft size={14} />
          Back to Sign In
        </Link>
      </div>
    </div>
  );
}

export default function ForgotPasswordPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
          <div className="w-6 h-6 border-2 border-[var(--border)] border-t-[var(--spinner-head)] rounded-full animate-spin" />
        </div>
      }
    >
      <ForgotPasswordContent />
    </Suspense>
  );
}
