"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowLeft, CheckCircle2, KeyRound, Loader2, Mail, XCircle } from "lucide-react";
import { ApiError, resendVerification, verifyEmail } from "@/lib/api";

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const urlToken = searchParams.get("token") || "";
  const urlEmail = searchParams.get("email") || "";

  const [token, setToken] = useState(urlToken);
  const [email, setEmail] = useState(urlEmail);
  const [status, setStatus] = useState<"idle" | "verifying" | "verified" | "error">(
    urlToken ? "verifying" : "idle"
  );
  const [message, setMessage] = useState("");
  const [resendStatus, setResendStatus] = useState("");
  const [isResending, setIsResending] = useState(false);

  const autoTriggeredRef = useRef(false);

  const runVerification = useCallback(async (tokenToVerify: string) => {
    if (!tokenToVerify.trim()) {
      setStatus("error");
      setMessage("Please enter a valid verification token.");
      return;
    }
    setStatus("verifying");
    setMessage("");
    try {
      const res = await verifyEmail(tokenToVerify.trim());
      setStatus("verified");
      setMessage(res.message || "Your email has been verified. You can now sign in.");
    } catch (error: any) {
      setStatus("error");
      if (error instanceof ApiError) {
        setMessage(error.message || "Invalid or expired verification token.");
      } else {
        setMessage("Cannot connect to server. Please ensure the backend is running.");
      }
    }
  }, []);

  useEffect(() => {
    if (urlToken && !autoTriggeredRef.current) {
      autoTriggeredRef.current = true;
      runVerification(urlToken);
    }
  }, [urlToken, runVerification]);

  const handleManualVerify = (e: React.FormEvent) => {
    e.preventDefault();
    runVerification(token);
  };

  const handleResend = async (e: React.FormEvent) => {
    e.preventDefault();
    setResendStatus("");
    if (!email.trim()) {
      setResendStatus("Please enter your email address.");
      return;
    }
    setIsResending(true);
    try {
      const res = await resendVerification(email.trim());
      setResendStatus(
        res.message || "If an unverified account exists for that email, a new link has been sent."
      );
    } catch (error: any) {
      setResendStatus(error?.message || "Failed to resend verification email.");
    } finally {
      setIsResending(false);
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

      <div className="flex-1 flex flex-col items-center justify-center px-4 py-10">
        <div className="text-center mb-8">
          <h1 className="text-[32px] font-bold text-[var(--primary-text)] leading-tight mb-2">
            Email Verification
          </h1>
          <p className="text-[14px] text-[var(--secondary-text)] leading-relaxed max-w-md">
            Confirm your email address to activate your CodeBase AI account.
          </p>
        </div>

        <div className="w-full max-w-[440px] bg-[var(--surface)] border border-[var(--border)] rounded-[14px] p-7 space-y-6">
          {status === "verifying" && (
            <div className="py-6 flex flex-col items-center text-center gap-3">
              <Loader2 size={28} className="animate-spin text-[var(--primary-text)]" />
              <p className="text-[14px] text-[var(--secondary-text)]">Verifying your email...</p>
            </div>
          )}

          {status === "verified" && (
            <div className="text-center space-y-4 py-2">
              <div className="w-12 h-12 rounded-full bg-emerald-500/10 border border-emerald-500/25 flex items-center justify-center mx-auto text-emerald-600 dark:text-emerald-400">
                <CheckCircle2 size={24} />
              </div>
              <h2 className="text-[18px] font-semibold text-[var(--primary-text)]">Email Verified</h2>
              <p className="text-[13px] text-[var(--secondary-text)]">{message}</p>
              <Link
                href="/login?verified=1"
                className="block w-full py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all"
              >
                Continue to Sign In
              </Link>
            </div>
          )}

          {status !== "verifying" && status !== "verified" && (
            <>
              {status === "error" && message && (
                <div className="p-3 rounded-[10px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-[13px] flex items-start gap-2">
                  <XCircle size={16} className="mt-0.5 flex-shrink-0" />
                  <span>{message}</span>
                </div>
              )}

              <form onSubmit={handleManualVerify} className="space-y-3">
                <label
                  htmlFor="verify-token"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest"
                >
                  Verification Token
                </label>
                <div className="relative">
                  <KeyRound size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--muted-text)]" />
                  <input
                    id="verify-token"
                    type="text"
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    placeholder="Paste verification token"
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] pl-10 pr-4 py-3 text-[13px] font-mono text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                </div>
                <button
                  type="submit"
                  className="w-full py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all"
                >
                  Verify Email
                </button>
              </form>

              <div className="flex items-center gap-3">
                <div className="flex-1 h-px bg-[var(--border)]" />
                <span className="text-[11px] text-[var(--muted-text)] tracking-widest uppercase">or resend</span>
                <div className="flex-1 h-px bg-[var(--border)]" />
              </div>

              <form onSubmit={handleResend} className="space-y-3">
                <label
                  htmlFor="resend-email"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest"
                >
                  Resend Verification Link
                </label>
                <div className="relative">
                  <Mail size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--muted-text)]" />
                  <input
                    id="resend-email"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="name@company.com"
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] pl-10 pr-4 py-2.5 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                </div>
                {resendStatus && (
                  <p className="text-[12px] text-[var(--secondary-text)]">{resendStatus}</p>
                )}
                <button
                  type="submit"
                  disabled={isResending}
                  className="w-full py-2.5 rounded-[10px] border border-[var(--border)] text-[var(--primary-text)] text-[13px] font-medium hover:bg-[var(--surface-hover)] transition-colors disabled:opacity-60"
                >
                  {isResending ? "Sending..." : "Resend Verification Email"}
                </button>
              </form>
            </>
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

export default function VerifyEmailPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
          <div className="w-6 h-6 border-2 border-[var(--border)] border-t-[var(--spinner-head)] rounded-full animate-spin" />
        </div>
      }
    >
      <VerifyEmailContent />
    </Suspense>
  );
}
