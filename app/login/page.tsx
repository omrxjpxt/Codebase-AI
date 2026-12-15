"use client";

import { Suspense, useState, useEffect } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Eye, EyeOff, Github } from "lucide-react";
import { API_BASE_URL, ApiError, probeAuthMe, loginUser } from "@/lib/api";

function LoginFormContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [infoMsg, setInfoMsg] = useState("");
  const [needsVerification, setNeedsVerification] = useState(false);
  const [isCheckingAuth, setIsCheckingAuth] = useState(true);

  useEffect(() => {
    const oauthError = searchParams.get("error");
    const verified = searchParams.get("verified");
    const reset = searchParams.get("reset");
    if (oauthError) {
      setErrorMsg(oauthError);
    } else if (verified === "1") {
      setInfoMsg("Your account is verified. You can now sign in.");
    } else if (reset === "1") {
      setInfoMsg("Your password has been reset. Please sign in with your new password.");
    }
  }, [searchParams]);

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

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg("");
    setInfoMsg("");
    setNeedsVerification(false);

    if (!email.trim() || !password) {
      setErrorMsg("Please enter both email and password.");
      return;
    }

    setIsLoading(true);
    try {
      await loginUser({
        email: email.trim(),
        password,
        remember_me: rememberMe,
      });
      router.replace("/dashboard");
    } catch (error: any) {
      if (error instanceof ApiError) {
        if (error.status === 403) {
          setNeedsVerification(true);
        }
        setErrorMsg(error.message || "Invalid email or password.");
      } else {
        setErrorMsg("Cannot connect to server. Please ensure the backend is running.");
      }
    } finally {
      setIsLoading(false);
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
        {/* Heading */}
        <div className="text-center mb-8">
          <h1 className="text-[36px] font-bold text-[var(--primary-text)] leading-tight mb-2">
            Welcome Back
          </h1>
          <p className="text-[14px] text-[var(--secondary-text)] leading-relaxed">
            Sign in to continue exploring your repositories.
          </p>
        </div>

        {/* Card */}
        <div className="w-full max-w-[420px] bg-[var(--surface)] border border-[var(--border)] rounded-[14px] p-7">
          <form className="space-y-5" onSubmit={handleSubmit}>
            {infoMsg && (
              <div className="p-3 rounded-[10px] bg-emerald-500/10 border border-emerald-500/25 text-emerald-700 dark:text-emerald-400 text-[13px]">
                {infoMsg}
              </div>
            )}

            {errorMsg && (
              <div className="p-3 rounded-[10px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-[13px] space-y-1.5">
                <p>{errorMsg}</p>
                {needsVerification && (
                  <Link
                    href={`/verify-email${email.trim() ? `?email=${encodeURIComponent(email.trim())}` : ""}`}
                    className="inline-block font-semibold underline hover:opacity-80"
                  >
                    Verify email or resend link →
                  </Link>
                )}
              </div>
            )}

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
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  setErrorMsg("");
                }}
                placeholder="name@company.com"
                className="w-full bg-[var(--background)] border border-[var(--border)] rounded-[10px] px-4 py-3 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
              />
            </div>

            {/* Password */}
            <div>
              <div className="flex items-center justify-between mb-2">
                <label
                  htmlFor="password"
                  className="block text-[11px] font-semibold text-[var(--secondary-text)] uppercase tracking-widest"
                >
                  Password
                </label>
                <Link
                  href="/forgot-password"
                  className="text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                >
                  Forgot password?
                </Link>
              </div>
              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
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

            {/* Remember me */}
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                id="remember-me"
                role="checkbox"
                aria-checked={rememberMe}
                onClick={() => setRememberMe(!rememberMe)}
                className={`w-4 h-4 rounded-[4px] border flex items-center justify-center cursor-pointer transition-all ${
                  rememberMe
                    ? "bg-[var(--checkbox-checked-bg)] border-[var(--checkbox-checked-bg)]"
                    : "border-[var(--border)] hover:border-[var(--border-hover)] bg-[var(--background)]"
                }`}
              >
                {rememberMe && (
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
                htmlFor="remember-me"
                onClick={() => setRememberMe(!rememberMe)}
                className="text-[13px] text-[var(--secondary-text)] cursor-pointer select-none"
              >
                Remember me for 30 days
              </label>
            </div>

            {/* Sign In */}
            <button
              type="submit"
              id="signin-btn"
              disabled={isLoading}
              className={`w-full py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold transition-all flex items-center justify-center gap-2 ${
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
                  Signing In...
                </>
              ) : (
                "Sign In"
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
            id="github-signin-btn"
            className="w-full flex items-center justify-center gap-2.5 py-3 rounded-[10px] border border-[var(--border)] text-[14px] text-[var(--primary-text)] font-medium hover:bg-[var(--surface-hover)] hover:border-[var(--border-hover)] transition-all"
          >
            <Github size={18} />
            Continue with GitHub
          </a>
        </div>

        {/* Footer link */}
        <p className="mt-6 text-[13px] text-[var(--secondary-text)]">
          Don&apos;t have an account?{" "}
          <Link href="/signup" className="text-[var(--primary-text)] font-semibold hover:underline">
            Create Account
          </Link>
        </p>
      </div>

      {/* Page footer */}
      <div className="border-t border-[var(--border)] py-5 px-6">
        <div className="max-w-lg mx-auto flex items-center justify-center gap-6 flex-wrap">
          <Link href="/terms" className="text-[12px] text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors">
            Terms
          </Link>
          <Link href="/privacy" className="text-[12px] text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors">
            Privacy
          </Link>
          <Link href="/docs" className="text-[12px] text-[var(--muted-text)] hover:text-[var(--secondary-text)] transition-colors">
            Docs
          </Link>
          <span className="text-[12px] text-[var(--muted-text)]">© 2026 CodeBase AI. All rights reserved.</span>
        </div>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
          <div className="w-6 h-6 border-2 border-[var(--border)] border-t-[var(--spinner-head)] rounded-full animate-spin" />
        </div>
      }
    >
      <LoginFormContent />
    </Suspense>
  );
}
