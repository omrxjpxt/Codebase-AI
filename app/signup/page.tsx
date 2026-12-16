"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Eye, EyeOff, Github, MailCheck } from "lucide-react";
import {
  API_BASE_URL,
  ApiError,
  probeAuthMe,
  registerUser,
  resendVerification,
  getUtf8ByteLength,
} from "@/lib/api";

export default function SignupPage() {
  const router = useRouter();
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [form, setForm] = useState({
    name: "",
    email: "",
    password: "",
    confirm: "",
  });
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [successMsg, setSuccessMsg] = useState("");
  const [verificationSentEmail, setVerificationSentEmail] = useState<string | null>(null);
  const [isResending, setIsResending] = useState(false);
  const [resendMsg, setResendMsg] = useState("");
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);

  useEffect(() => {
    let active = true;
    probeAuthMe()
      .then((user) => {
        if (!active) return;
        if (user) {
          router.replace("/dashboard");
        } else {
          setIsCheckingAuth(false);
        }
      })
      .catch((error: any) => {
        if (!active) return;
        if (error instanceof ApiError && error.isNetworkError) {
          setErrorMsg("Cannot connect to server. Please ensure the backend is running.");
        } else {
          setErrorMsg("An unexpected error occurred while checking authentication.");
        }
        setIsCheckingAuth(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  const update = (field: string) => (e: React.ChangeEvent<HTMLInputElement>) => {
    setForm((f) => ({ ...f, [field]: e.target.value }));
    setErrorMsg("");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg("");
    setSuccessMsg("");

    const trimmedEmail = form.email.trim();
    if (!trimmedEmail) {
      setErrorMsg("Email is required.");
      return;
    }
    if (form.password.length < 8) {
      setErrorMsg("Password must be at least 8 characters long.");
      return;
    }
    if (getUtf8ByteLength(form.password) > 72) {
      setErrorMsg("Password cannot exceed 72 bytes.");
      return;
    }
    if (form.password !== form.confirm) {
      setErrorMsg("Passwords do not match.");
      return;
    }
    if (!agreed) {
      setErrorMsg("You must agree to the Terms of Service and Privacy Policy.");
      return;
    }

    setIsLoading(true);
    try {
      const res = await registerUser({
        email: trimmedEmail,
        password: form.password,
        ...(form.name.trim() ? { name: form.name.trim() } : {}),
      });

      if (res.verification_required) {
        setVerificationSentEmail(res.email || trimmedEmail);
        setSuccessMsg(
          res.message ||
            "Account created! Please check your email and click the verification link before signing in."
        );
      } else {
        setSuccessMsg(res.message || "Account created and verified! Redirecting to sign in...");
        setTimeout(() => {
          router.replace("/login?verified=1");
        }, 1200);
      }
    } catch (error: any) {
      if (error instanceof ApiError) {
        setErrorMsg(error.message || "Registration failed. Please try again.");
      } else {
        setErrorMsg("Cannot connect to server. Please ensure the backend is running.");
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleResend = async () => {
    if (!verificationSentEmail || isResending) return;
    setIsResending(true);
    setResendMsg("");
    try {
      const res = await resendVerification(verificationSentEmail);
      setResendMsg(
        res.message || "If an account is awaiting verification, a new email has been sent."
      );
    } catch (error: any) {
      setResendMsg(error?.message || "Failed to resend verification email.");
    } finally {
      setIsResending(false);
    }
  };

  if (isCheckingAuth) {
    return (
      <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
        <div className="w-6 h-6 border-2 border-[var(--border)] border-t-[var(--spinner-head)] rounded-full animate-spin" />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[var(--background)] flex flex-col">
      {/* Top nav */}
      <header className="flex items-center justify-between px-6 h-14 border-b border-[var(--border)]">
        <Link href="/" className="flex items-center gap-2">
          <div className="w-7 h-7 bg-[var(--logo-bg)] rounded-[6px] flex items-center justify-center">
            <svg width="12" height="12" viewBox="0 0 14 14" fill="none" aria-hidden="true">
              <rect x="1" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="8" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="1" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="8" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
            </svg>
          </div>
          <span className="text-[14px] font-semibold text-[var(--primary-text)]">CodeBase AI</span>
        </Link>
        <Link
          href="/login"
          className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
        >
          Sign In
        </Link>
      </header>

      {/* Main */}
      <div className="flex-1 flex flex-col items-center justify-center px-4 py-10">
        {/* Heading */}
        <div className="text-center mb-8">
          <h1 className="text-[40px] font-bold text-[var(--primary-text)] leading-tight mb-2">
            Create Your<br />Workspace
          </h1>
          <p className="text-[14px] text-[var(--secondary-text)] leading-relaxed">
            Upload repositories, ask questions, and<br />understand code faster.
          </p>
        </div>

        {/* Card */}
        <div className="w-full max-w-[420px] bg-[var(--surface)] border border-[var(--border)] rounded-[14px] p-7">
          {verificationSentEmail ? (
            <div className="text-center space-y-4">
              <div className="w-12 h-12 rounded-full bg-emerald-500/10 border border-emerald-500/25 flex items-center justify-center mx-auto text-emerald-600 dark:text-emerald-400">
                <MailCheck size={24} />
              </div>
              <h2 className="text-[18px] font-semibold text-[var(--primary-text)]">
                Verify your email
              </h2>
              <p className="text-[13px] text-[var(--secondary-text)] leading-relaxed">
                {successMsg}
              </p>
              <p className="text-[12px] font-mono text-[var(--primary-text)] bg-[var(--background)] border border-[var(--border)] rounded-[8px] px-3 py-2">
                {verificationSentEmail}
              </p>
              {resendMsg && (
                <p className="text-[12px] text-[var(--secondary-text)]">{resendMsg}</p>
              )}
              <div className="flex flex-col gap-2.5 pt-2">
                <Link
                  href={`/verify-email?email=${encodeURIComponent(verificationSentEmail)}`}
                  className="w-full py-2.5 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[13px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all"
                >
                  Enter Verification Token
                </Link>
                <button
                  type="button"
                  onClick={handleResend}
                  disabled={isResending}
                  className="w-full py-2.5 rounded-[10px] border border-[var(--border)] text-[var(--primary-text)] text-[13px] font-medium hover:bg-[var(--surface-hover)] transition-colors disabled:opacity-60"
                >
                  {isResending ? "Sending..." : "Resend Verification Email"}
                </button>
                <Link
                  href="/login"
                  className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors pt-1"
                >
                  Back to Sign In
                </Link>
              </div>
            </div>
          ) : (
            <>
              <form className="space-y-4" onSubmit={handleSubmit}>
                {errorMsg && (
                  <div className="p-3 rounded-[10px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-[13px]">
                    {errorMsg}
                  </div>
                )}
                {successMsg && (
                  <div className="p-3 rounded-[10px] bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-400 text-[13px]">
                    {successMsg}
                  </div>
                )}

                {/* Full Name */}
                <div>
                  <label
                    htmlFor="fullname"
                    className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                  >
                    Full Name
                  </label>
                  <input
                    id="fullname"
                    type="text"
                    autoComplete="name"
                    value={form.name}
                    onChange={update("name")}
                    placeholder="Linus Torvalds"
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] px-4 py-3 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                </div>

                {/* Email */}
                <div>
                  <label
                    htmlFor="email"
                    className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                  >
                    Email Address
                  </label>
                  <input
                    id="email"
                    type="email"
                    autoComplete="email"
                    value={form.email}
                    onChange={update("email")}
                    placeholder="name@company.com"
                    className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] px-4 py-3 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                </div>

                {/* Password */}
                <div>
                  <label
                    htmlFor="password"
                    className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                  >
                    Password
                  </label>
                  <div className="relative">
                    <input
                      id="password"
                      type={showPassword ? "text" : "password"}
                      autoComplete="new-password"
                      value={form.password}
                      onChange={update("password")}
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
                  <p className="mt-1.5 text-[11px] text-[var(--muted-text)]">
                    8–72 characters (UTF-8 bytes).
                  </p>
                </div>

                {/* Confirm Password */}
                <div>
                  <label
                    htmlFor="confirm-password"
                    className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest mb-2"
                  >
                    Confirm Password
                  </label>
                  <div className="relative">
                    <input
                      id="confirm-password"
                      type={showConfirm ? "text" : "password"}
                      autoComplete="new-password"
                      value={form.confirm}
                      onChange={update("confirm")}
                      placeholder="••••••••"
                      className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] px-4 py-3 pr-11 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                    />
                    <button
                      type="button"
                      onClick={() => setShowConfirm(!showConfirm)}
                      aria-label={showConfirm ? "Hide confirm password" : "Show confirm password"}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors"
                    >
                      {showConfirm ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                  </div>
                </div>

                {/* Terms */}
                <div className="flex items-start gap-2.5 pt-1">
                  <button
                    type="button"
                    id="agree-terms"
                    role="checkbox"
                    aria-checked={agreed}
                    onClick={() => setAgreed(!agreed)}
                    className={`w-4 h-4 rounded-[4px] border flex items-center justify-center cursor-pointer flex-shrink-0 mt-0.5 transition-all ${
                      agreed
                        ? "bg-[var(--checkbox-checked-bg)] border-[var(--checkbox-checked-bg)]"
                        : "border-[var(--border)] hover:border-[var(--border-hover)] bg-[var(--background)]"
                    }`}
                  >
                    {agreed && (
                      <svg width="10" height="8" viewBox="0 0 10 8" fill="none" aria-hidden="true">
                        <path
                          d="M1 4L3.5 6.5L9 1"
                          stroke="var(--checkbox-checked-fill)"
                          strokeWidth="1.5"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                        />
                      </svg>
                    )}
                  </button>
                  <label
                    htmlFor="agree-terms"
                    className="text-[13px] text-[var(--secondary-text)] leading-snug cursor-pointer select-none"
                  >
                    I agree to the{" "}
                    <Link href="/terms" className="text-[var(--primary-text)] hover:underline">
                      Terms of Service
                    </Link>{" "}
                    and{" "}
                    <Link href="/privacy" className="text-[var(--primary-text)] hover:underline">
                      Privacy Policy
                    </Link>
                  </label>
                </div>

                {/* Create Account */}
                <button
                  type="submit"
                  id="create-account-btn"
                  disabled={isLoading}
                  className={`w-full py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold transition-all mt-1 flex items-center justify-center gap-2 ${
                    isLoading ? "opacity-70 cursor-not-allowed" : "hover:bg-[var(--btn-primary-hover)]"
                  }`}
                >
                  {isLoading ? (
                    <>
                      <svg
                        className="animate-spin h-4 w-4 text-[var(--btn-primary-text)]"
                        xmlns="http://www.w3.org/2000/svg"
                        fill="none"
                        viewBox="0 0 24 24"
                      >
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path
                          className="opacity-75"
                          fill="currentColor"
                          d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                        />
                      </svg>
                      Creating...
                    </>
                  ) : (
                    "Create Account"
                  )}
                </button>
              </form>

              {/* Divider */}
              <div className="flex items-center gap-3 my-5">
                <div className="flex-1 h-px bg-[var(--border)]" />
                <span className="text-[11px] text-[var(--muted-text)] tracking-widest uppercase">or</span>
                <div className="flex-1 h-px bg-[var(--border)]" />
              </div>

              {/* GitHub */}
              <a
                href={`${API_BASE_URL}/auth/github/login`}
                id="github-signup-btn"
                className="w-full flex items-center justify-center gap-2.5 py-3 rounded-[10px] border border-[var(--border)] text-[14px] text-[var(--primary-text)] font-medium hover:bg-[var(--surface-hover)] hover:border-[var(--border-hover)] transition-all"
              >
                <Github size={18} />
                Continue with GitHub
              </a>

              {/* Footer link */}
              <p className="mt-5 text-center text-[13px] text-[var(--secondary-text)]">
                Already have an account?{" "}
                <Link href="/login" className="text-[var(--primary-text)] font-semibold hover:underline">
                  Sign In
                </Link>
              </p>
            </>
          )}
        </div>
      </div>

      {/* Page footer */}
      <div className="border-t border-[var(--border)] py-5 px-6">
        <div className="max-w-lg mx-auto flex items-center justify-between flex-wrap gap-4">
          <Link href="/" className="flex items-center gap-1.5">
            <div className="w-5 h-5 bg-[var(--logo-bg)] rounded-[4px] flex items-center justify-center">
              <svg width="9" height="9" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                <rect x="1" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
                <rect x="8" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
                <rect x="1" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
                <rect x="8" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              </svg>
            </div>
            <span className="text-[12px] text-[var(--muted-text)]">CodeBase AI</span>
          </Link>
          <div className="flex items-center gap-5">
            <Link href="/privacy" className="text-[12px] text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors">
              Privacy Policy
            </Link>
            <Link href="/terms" className="text-[12px] text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors">
              Terms of Service
            </Link>
            <Link href="/docs" className="text-[12px] text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors">
              Docs
            </Link>
          </div>
          <span className="text-[12px] text-[var(--muted-text)]">© 2026 CodeBase AI. All rights reserved.</span>
        </div>
      </div>
    </div>
  );
}
