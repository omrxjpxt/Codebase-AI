"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Eye, EyeOff, Github, ShieldCheck, AlertTriangle } from "lucide-react";
import { API_BASE_URL, ApiError, confirmAccountLink, getChallengeStatus } from "@/lib/api";

function LinkAccountContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const challengeToken = searchParams.get("challenge_token") || undefined;

  const [email, setEmail] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [isChecking, setIsChecking] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [challengeError, setChallengeError] = useState("");
  const [submitError, setSubmitError] = useState("");

  useEffect(() => {
    let active = true;
    getChallengeStatus()
      .then((res) => {
        if (!active) return;
        setEmail(res.email);
        setIsChecking(false);
      })
      .catch((error: any) => {
        if (!active) return;
        if (challengeToken) {
          // Allow token fallback if cookie session is unavailable
          setIsChecking(false);
          return;
        }
        if (error instanceof ApiError && error.isNetworkError) {
          setChallengeError("Cannot connect to server. Please ensure the backend is running.");
        } else {
          setChallengeError(
            error?.message || "Your GitHub linking session has expired or was not initiated."
          );
        }
        setIsChecking(false);
      });
    return () => {
      active = false;
    };
  }, [challengeToken]);

  const handleConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError("");

    if (!password) {
      setSubmitError("Please enter your local account password.");
      return;
    }

    setIsSubmitting(true);
    try {
      await confirmAccountLink(password, challengeToken);
      router.replace("/dashboard");
    } catch (error: any) {
      if (error instanceof ApiError) {
        setSubmitError(error.message || "Failed to verify password and link GitHub account.");
      } else {
        setSubmitError("Cannot connect to server. Please ensure the backend is running.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isChecking) {
    return (
      <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
        <div className="w-6 h-6 border-2 border-[var(--border)] border-t-[var(--spinner-head)] rounded-full animate-spin" />
      </div>
    );
  }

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
            Link GitHub Account
          </h1>
          <p className="text-[14px] text-[var(--secondary-text)] leading-relaxed max-w-md">
            Confirm password ownership of your existing account to safely connect GitHub sign-in.
          </p>
        </div>

        <div className="w-full max-w-[440px] bg-[var(--surface)] border border-[var(--border)] rounded-[14px] p-7">
          {challengeError ? (
            <div className="text-center space-y-4">
              <div className="w-12 h-12 rounded-full bg-amber-500/10 border border-amber-500/25 flex items-center justify-center mx-auto text-amber-600 dark:text-amber-400">
                <AlertTriangle size={22} />
              </div>
              <h2 className="text-[17px] font-semibold text-[var(--primary-text)]">
                Linking Session Unavailable
              </h2>
              <p className="text-[13px] text-[var(--secondary-text)] leading-relaxed">
                {challengeError}
              </p>
              <div className="flex flex-col gap-2.5 pt-2">
                <a
                  href={`${API_BASE_URL}/auth/github/login`}
                  className="w-full py-2.5 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[13px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all flex items-center justify-center gap-2"
                >
                  <Github size={16} />
                  Restart GitHub Sign-In
                </a>
                <Link
                  href="/login"
                  className="w-full py-2.5 rounded-[10px] border border-[var(--border)] text-[var(--primary-text)] text-[13px] font-medium hover:bg-[var(--surface-hover)] transition-colors"
                >
                  Back to Sign In
                </Link>
              </div>
            </div>
          ) : (
            <form onSubmit={handleConfirm} className="space-y-5">
              <div className="p-3.5 rounded-[10px] bg-indigo-500/10 border border-indigo-500/25 flex items-start gap-2.5 text-[13px] text-[var(--primary-text)]">
                <ShieldCheck size={18} className="text-indigo-500 dark:text-indigo-400 flex-shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">Existing account detected</p>
                  <p className="text-[12px] text-[var(--secondary-text)] mt-0.5">
                    {email ? (
                      <>
                        Account <span className="font-mono text-[var(--primary-text)]">{email}</span> already exists. Enter its password to link your GitHub profile.
                      </>
                    ) : (
                      "Enter your local account password to link your GitHub profile."
                    )}
                  </p>
                </div>
              </div>

              {submitError && (
                <div className="p-3 rounded-[10px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-[13px]">
                  {submitError}
                </div>
              )}

              <div>
                <label
                  htmlFor="link-password"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                >
                  Account Password
                </label>
                <div className="relative">
                  <input
                    id="link-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      setSubmitError("");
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

              <button
                type="submit"
                disabled={isSubmitting}
                className={`w-full py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold transition-all flex items-center justify-center gap-2 ${
                  isSubmitting ? "opacity-70 cursor-not-allowed" : "hover:bg-[var(--btn-primary-hover)]"
                }`}
              >
                {isSubmitting ? "Linking Account..." : "Verify & Link GitHub Account"}
              </button>

              <div className="text-center">
                <Link
                  href="/login"
                  className="text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                >
                  Cancel and return to Sign In
                </Link>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}

export default function LinkAccountPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
          <div className="w-6 h-6 border-2 border-[var(--border)] border-t-[var(--spinner-head)] rounded-full animate-spin" />
        </div>
      }
    >
      <LinkAccountContent />
    </Suspense>
  );
}
