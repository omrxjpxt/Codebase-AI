import Link from "next/link";
import Navbar from "@/components/layout/Navbar";
import StatCard from "@/components/ui/StatCard";
import FeatureCard from "@/components/ui/FeatureCard";
import {
  landingStats,
  landingFeatures,
  workflowSteps,
} from "@/lib/mock-data";
import { ArrowRight, Check } from "lucide-react";

const betaFeatures = [
  "ZIP archive uploads (up to 200 MB) & GitHub URL / commit SHA imports",
  "Hybrid semantic vector search (pgvector) & lexical file/snippet search",
  "Source-cited AI Q&A within beta daily spending safeguards",
  "AST dependency impact analysis & multi-file change-set blast radius",
  "Live GitHub Pull Request risk analysis & custom review policies",
  "Cross-repo architecture comparison & Markdown / PDF chat export",
];

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-[var(--background)]">
      <Navbar />

      {/* ── Hero ── */}
      <section className="relative pt-32 pb-20 px-6 text-center max-w-5xl mx-auto">
        {/* Badge */}
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-[var(--border)] bg-[var(--surface)] text-[12px] text-[var(--secondary-text)] mb-8">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-600 dark:bg-emerald-400 animate-pulse" />
          Now in public beta — free for developers
        </div>

        <h1 className="text-[42px] sm:text-[52px] md:text-[72px] font-bold text-[var(--primary-text)] leading-[1.05] tracking-tight mb-6">
          Understand Any Codebase<br className="hidden md:block" /> in Minutes.
        </h1>
        <p className="text-[17px] md:text-[19px] text-[var(--secondary-text)] leading-relaxed max-w-2xl mx-auto mb-10">
          Upload a repository and ask questions in plain English.
          Instantly discover architecture, authentication flows,
          database schemas and implementation details.
        </p>

        <div className="flex items-center justify-center gap-3 flex-wrap">
          <Link
            href="/signup"
            className="inline-flex items-center gap-2 px-6 py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all"
          >
            Start Free
            <ArrowRight size={15} />
          </Link>
          <Link
            href="/#demo"
            className="inline-flex items-center gap-2 px-6 py-3 rounded-[10px] border border-[var(--border)] text-[var(--secondary-text)] text-[14px] font-medium hover:text-[var(--primary-text)] hover:border-[var(--border-hover)] transition-all"
          >
            View Demo
          </Link>
        </div>
      </section>

      {/* ── Product Preview ── */}
      <section id="demo" className="scroll-mt-20 px-6 pb-24 max-w-5xl mx-auto">
        <div className="rounded-[16px] border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
          {/* Browser chrome */}
          <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--border)]">
            <div className="w-3 h-3 rounded-full bg-[var(--border)] flex-shrink-0" />
            <div className="w-3 h-3 rounded-full bg-[var(--border)] flex-shrink-0" />
            <div className="w-3 h-3 rounded-full bg-[var(--border)] flex-shrink-0" />
            <div className="ml-2 sm:ml-4 flex-1 min-w-0 h-6 rounded-[6px] bg-[var(--surface-hover)] border border-[var(--border)] flex items-center px-3">
              <span className="text-[11px] text-[var(--muted-text)] truncate">
                codebase.ai / repository / chat
              </span>
            </div>
          </div>

          {/* App mockup */}
          <div className="flex flex-col md:flex-row min-h-[360px] md:min-h-[400px]">
            {/* Left sidebar mockup */}
            <div className="hidden md:flex w-[180px] border-r border-[var(--border)] flex-col p-3 gap-1 flex-shrink-0">
              <div className="flex items-center gap-2 px-2 py-1.5 mb-2">
                <div className="w-4 h-4 rounded-[3px] bg-[var(--surface-hover)] border border-[var(--border)]" />
                <span className="text-[11px] text-[var(--muted-text)]">auth-service</span>
              </div>
              {[
                { label: "AI Chat", active: true },
                { label: "Files Explorer", active: false },
                { label: "Overview", active: false },
                { label: "Pull Requests", active: false },
              ].map((item) => (
                <div
                  key={item.label}
                  className={`flex items-center gap-2 px-2 py-1.5 rounded-[6px] ${
                    item.active ? "bg-[var(--surface-hover)]" : ""
                  }`}
                >
                  <div className={`w-3 h-3 rounded-[2px] ${item.active ? "bg-[var(--border-hover)]" : "bg-[var(--border)]"}`} />
                  <span className={`text-[11px] ${item.active ? "text-[var(--primary-text)]" : "text-[var(--muted-text)]"}`}>
                    {item.label}
                  </span>
                </div>
              ))}
            </div>

            {/* Chat area */}
            <div className="flex-1 flex flex-col p-5 sm:p-6 min-w-0">
              {/* User message */}
              <div className="flex items-center gap-2 mb-5">
                <div className="w-5 h-5 rounded-full bg-[var(--border)] flex-shrink-0" />
                <div className="min-w-0">
                  <div className="text-[10px] text-[var(--muted-text)] mb-0.5">You</div>
                  <div className="text-[16px] sm:text-[18px] font-semibold text-[var(--primary-text)]">
                    How does authentication work?
                  </div>
                </div>
              </div>

              {/* AI response */}
              <div className="flex gap-2">
                <div className="w-5 h-5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] flex-shrink-0 mt-0.5" />
                <div className="min-w-0">
                  <div className="text-[10px] text-[var(--muted-text)] mb-2">CodeBase AI</div>
                  <div className="text-[10px] text-[var(--muted-text)] uppercase tracking-widest mb-1.5">Overview</div>
                  <p className="text-[13px] text-[var(--code-text)] leading-relaxed mb-4">
                    Authentication is implemented using{" "}
                    <span className="font-semibold text-[var(--primary-text)]">JWT (JSON Web Tokens)</span>{" "}
                    with HttpOnly cookies and CSRF protection across protected API routes.
                  </p>

                  <div className="text-[10px] text-[var(--muted-text)] uppercase tracking-widest mb-1.5">Implementation Flow</div>
                  <div className="space-y-1.5 mb-4">
                    {[
                      "The login flow starts in auth.py and issues signed tokens",
                      "Token verification occurs in dependencies.py using HS256",
                      "State-changing routes enforce CSRF checks via X-CSRF-Token",
                    ].map((item, i) => (
                      <div key={i} className="flex items-start gap-1.5">
                        <div className="w-1 h-1 rounded-full bg-[var(--border-hover)] mt-1.5 flex-shrink-0" />
                        <span className="text-[12px] text-[var(--code-text)]">{item}</span>
                      </div>
                    ))}
                  </div>

                  <div className="text-[10px] text-[var(--muted-text)] uppercase tracking-widest mb-1.5">Key Files</div>
                  <div className="flex flex-wrap gap-2">
                    {["auth.py", "dependencies.py", "security.py"].map((f) => (
                      <div
                        key={f}
                        className="flex items-center gap-1 px-2.5 py-1 rounded-[6px] bg-[var(--surface-hover)] border border-[var(--border)] text-[11px] font-mono text-[var(--secondary-text)]"
                      >
                        <div className="w-2 h-2 rounded-[1px] bg-[var(--border)]" />
                        {f}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>

            {/* Right sidebar mockup */}
            <div className="w-[180px] border-l border-[var(--border)] p-4 flex-shrink-0 hidden lg:block">
              <div className="text-[10px] text-[var(--muted-text)] uppercase tracking-widest mb-3">Repository Context</div>
              <div className="space-y-2">
                <div className="flex justify-between text-[11px]">
                  <span className="text-[var(--muted-text)]">Files</span>
                  <span className="text-[var(--secondary-text)]">142</span>
                </div>
                <div className="flex justify-between text-[11px]">
                  <span className="text-[var(--muted-text)]">Languages</span>
                  <span className="text-[var(--secondary-text)]">Python, TS</span>
                </div>
              </div>
            </div>
          </div>

          {/* Input bar */}
          <div className="border-t border-[var(--border)] p-4">
            <div className="flex items-center gap-3 px-4 py-2.5 rounded-[10px] bg-[var(--surface-hover)] border border-[var(--border)]">
              <span className="text-[13px] text-[var(--muted-text)] flex-1 truncate">
                Ask anything about this repository...
              </span>
              <div className="w-6 h-6 rounded-[6px] bg-[var(--border)] flex items-center justify-center flex-shrink-0">
                <ArrowRight size={12} className="text-[var(--muted-text)]" />
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Stats ── */}
      <section className="py-16 px-6 border-y border-[var(--border)]">
        <div className="max-w-4xl mx-auto grid grid-cols-1 sm:grid-cols-3 gap-8 md:gap-12">
          {landingStats.map((stat) => (
            <StatCard key={stat.label} value={stat.value} label={stat.label} />
          ))}
        </div>
      </section>

      {/* ── Features ── */}
      <section id="features" className="scroll-mt-20 py-24 px-6 max-w-5xl mx-auto">
        <div className="text-center mb-14">
          <p className="text-[13px] text-[var(--secondary-text)] uppercase tracking-widest mb-3 font-medium">
            Deep insights for deep thinkers.
          </p>
          <h2 className="text-[32px] md:text-[44px] font-bold text-[var(--primary-text)] leading-tight tracking-tight">
            Skip the stale docs and jump straight to how your code actually works.
          </h2>
        </div>
        <div className="grid md:grid-cols-3 gap-4">
          {landingFeatures.map((feature) => (
            <FeatureCard key={feature.title} {...feature} />
          ))}
        </div>
      </section>

      {/* ── Workflow ── */}
      <section className="py-24 px-6 border-t border-[var(--border)]">
        <div className="max-w-5xl mx-auto">
          <div className="text-center mb-14">
            <h2 className="text-[32px] md:text-[40px] font-bold text-[var(--primary-text)] tracking-tight leading-tight">
              Built for the modern development workflow.
            </h2>
          </div>

          <div className="grid md:grid-cols-2 gap-12 items-center">
            {/* Steps */}
            <div className="space-y-8">
              {workflowSteps.map((step) => (
                <div key={step.step} className="flex gap-4">
                  <div className="w-7 h-7 rounded-full border border-[var(--border)] bg-[var(--surface)] flex items-center justify-center text-[12px] font-semibold text-[var(--secondary-text)] flex-shrink-0 mt-0.5">
                    {step.step}
                  </div>
                  <div>
                    <h3 className="text-[15px] font-semibold text-[var(--primary-text)] mb-1">
                      {step.title}
                    </h3>
                    <p className="text-[13px] text-[var(--secondary-text)] leading-relaxed">
                      {step.description}
                    </p>
                  </div>
                </div>
              ))}
            </div>

            {/* Preview card */}
            <div className="hidden md:block rounded-[14px] border border-[var(--border)] bg-[var(--surface)] p-6">
              <div className="space-y-3">
                {[
                  "Repository uploaded successfully",
                  "AST dependency graph & 142 files parsed",
                  "Vector index created",
                  "Ready for Q&A and blast-radius analysis",
                ].map((line, i) => (
                  <div key={i} className="flex items-center gap-3">
                    <div className="w-5 h-5 rounded-full bg-[var(--surface-hover)] border border-[var(--border)] flex items-center justify-center">
                      <Check size={10} className="text-emerald-600 dark:text-emerald-400" />
                    </div>
                    <span className="text-[13px] text-[var(--secondary-text)]">{line}</span>
                  </div>
                ))}
                <div className="mt-6 p-3 rounded-[8px] bg-[var(--surface-hover)] border border-[var(--border)]">
                  <p className="text-[12px] text-[var(--muted-text)] mb-1.5">How does auth work?</p>
                  <p className="text-[12px] text-[var(--code-text)] leading-relaxed">
                    Authentication uses JWT tokens issued from{" "}
                    <code>auth.py</code> and validated in{" "}
                    <code>dependencies.py</code>...
                  </p>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Pricing ── */}
      <section id="pricing" className="scroll-mt-20 py-24 px-6 border-t border-[var(--border)]">
        <div className="max-w-4xl mx-auto">
          <div className="text-center mb-12">
            <p className="text-[13px] text-[var(--secondary-text)] uppercase tracking-widest mb-3 font-medium">
              Simple, transparent pricing
            </p>
            <h2 className="text-[32px] md:text-[42px] font-bold text-[var(--primary-text)] tracking-tight leading-tight mb-4">
              100% Free During Public Beta
            </h2>
            <p className="text-[15px] text-[var(--secondary-text)] max-w-2xl mx-auto">
              Every developer gets full access to codebase ingestion, semantic search, AST impact analysis,
              PR blast radius, and review policy gates with built-in AI spending safeguards.
            </p>
          </div>

          <div className="max-w-2xl mx-auto rounded-[16px] border border-[var(--border)] bg-[var(--surface)] p-6 sm:p-8">
            <div className="flex flex-col sm:flex-row sm:items-baseline sm:justify-between gap-4 pb-6 border-b border-[var(--border)]">
              <div>
                <div className="inline-flex items-center gap-2 px-2.5 py-0.5 rounded-full border border-[var(--border)] bg-[var(--background)] text-[11px] font-medium text-[var(--secondary-text)] mb-3">
                  Public Beta Access
                </div>
                <h3 className="text-[22px] font-bold text-[var(--primary-text)]">Free Developer</h3>
                <p className="text-[13px] text-[var(--secondary-text)] mt-1">
                  Everything included to explore, analyze, and review your repositories.
                </p>
              </div>
              <div className="flex items-baseline gap-1.5 flex-shrink-0">
                <span className="text-[40px] font-bold text-[var(--primary-text)] tracking-tight">$0</span>
                <span className="text-[13px] text-[var(--muted-text)]">/ month</span>
              </div>
            </div>

            <ul className="grid sm:grid-cols-2 gap-3.5 py-6">
              {betaFeatures.map((item) => (
                <li key={item} className="flex items-start gap-2.5 text-[13px] text-[var(--secondary-text)] leading-relaxed">
                  <span className="w-5 h-5 rounded-full bg-[var(--surface-hover)] border border-[var(--border)] flex items-center justify-center flex-shrink-0 mt-0.5">
                    <Check size={11} className="text-emerald-600 dark:text-emerald-400" />
                  </span>
                  <span>{item}</span>
                </li>
              ))}
            </ul>

            <div className="pt-2 flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
              <Link
                href="/signup"
                className="inline-flex items-center justify-center gap-2 px-6 py-3 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all"
              >
                Start Free
                <ArrowRight size={15} />
              </Link>
              <Link
                href="/docs#budget-safeguards"
                className="inline-flex items-center justify-center px-5 py-3 rounded-[10px] border border-[var(--border)] text-[var(--secondary-text)] text-[14px] font-medium hover:text-[var(--primary-text)] hover:border-[var(--border-hover)] transition-all"
              >
                Learn about beta limits
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* ── CTA ── */}
      <section className="py-24 px-6 border-t border-[var(--border)]">
        <div className="max-w-3xl mx-auto text-center">
          <h2 className="text-[36px] md:text-[52px] font-bold text-[var(--primary-text)] tracking-tight leading-tight mb-5">
            Ready to Understand Any Codebase?
          </h2>
          <p className="text-[16px] text-[var(--secondary-text)] mb-10 leading-relaxed">
            Stop searching through hundreds of files. Ask questions in plain English, trace AST dependencies,
            and understand unfamiliar codebases in minutes.
          </p>
          <div className="flex items-center justify-center">
            <Link
              href="/signup"
              className="inline-flex items-center gap-2 px-7 py-3.5 rounded-[10px] bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[14px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-all"
            >
              Get Started Free
              <ArrowRight size={15} />
            </Link>
          </div>
        </div>
      </section>

      {/* ── Footer ── */}
      <footer className="border-t border-[var(--border)] py-12 px-6">
        <div className="max-w-6xl mx-auto">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-8 mb-4">
            {/* Brand */}
            <div className="col-span-2 md:col-span-1">
              <div className="flex items-center gap-2 mb-3">
                <div className="w-6 h-6 bg-[var(--logo-bg)] rounded-[5px] flex items-center justify-center">
                  <svg width="11" height="11" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                    <rect x="1" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
                    <rect x="8" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
                    <rect x="1" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
                    <rect x="8" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
                  </svg>
                </div>
                <span className="text-[14px] font-semibold text-[var(--primary-text)]">CodeBase AI</span>
              </div>
              <p className="text-[12px] text-[var(--muted-text)] leading-relaxed">
                © 2026 CodeBase AI. Built for developers who want clarity across complex repositories.
              </p>
            </div>

            {/* Product */}
            <div>
              <p className="text-[12px] font-semibold text-[var(--primary-text)] uppercase tracking-wide mb-3">Product</p>
              <div className="space-y-2">
                <Link href="/#features" className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors">
                  Features
                </Link>
                <Link href="/#pricing" className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors">
                  Pricing
                </Link>
                <Link href="/docs" className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors">
                  Documentation
                </Link>
              </div>
            </div>

            {/* Resources */}
            <div>
              <p className="text-[12px] font-semibold text-[var(--primary-text)] uppercase tracking-wide mb-3">Resources</p>
              <div className="space-y-2">
                <Link href="/docs#getting-started" className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors">
                  Getting Started
                </Link>
                <Link href="/docs#api-reference" className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors">
                  API Reference
                </Link>
                <a
                  href="https://github.com/omrxjpxt/Codebase-AI"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors"
                >
                  GitHub
                </a>
              </div>
            </div>

            {/* Legal */}
            <div>
              <p className="text-[12px] font-semibold text-[var(--primary-text)] uppercase tracking-wide mb-3">Legal</p>
              <div className="space-y-2">
                <Link href="/privacy" className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors">
                  Privacy
                </Link>
                <Link href="/terms" className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors">
                  Terms
                </Link>
                <a
                  href="mailto:support@codebase-ai.dev"
                  className="block text-[13px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors"
                >
                  Contact
                </a>
              </div>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
