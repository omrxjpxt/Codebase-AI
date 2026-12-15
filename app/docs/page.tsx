"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import Navbar from "@/components/layout/Navbar";
import { ArrowLeft, ChevronRight, Menu, X } from "lucide-react";
import { cn } from "@/lib/utils";

const SECTIONS = [
  { id: "getting-started", label: "Getting Started" },
  { id: "ingestion-status", label: "Ingestion & Statuses" },
  { id: "ai-chat", label: "AI Chat & Export" },
  { id: "impact-and-pr", label: "AST Impact, PRs & Policies" },
  { id: "code-search", label: "Search & Shortcuts" },
  { id: "budget-safeguards", label: "Budget & Kill Switch" },
  { id: "api-reference", label: "API Reference" },
  { id: "troubleshooting", label: "Troubleshooting" },
];

const REPO_STATUSES = [
  {
    name: "Pending / Processing",
    desc: "Archive or GitHub clone is being extracted and parsed into files and code chunks.",
  },
  {
    name: "Ingested (completed)",
    desc: "Files and chunks are saved, so File Explorer, lexical search, AST impact, PR blast radius, policies, and architecture comparison all work. Vector embeddings have not generated yet.",
  },
  {
    name: "Indexing",
    desc: "Vector embeddings are actively being generated for semantic RAG retrieval.",
  },
  {
    name: "Partially Indexed",
    desc: "Only a subset of chunks (indexed / total) is embedded. Use Resume Indexing in the repository header to embed remaining chunks.",
  },
  {
    name: "Indexed",
    desc: "All chunks have vector embeddings and the repository is ready for full semantic Q&A.",
  },
  {
    name: "Failed",
    desc: "Ingestion or indexing encountered an error. Inspect the status tooltip on the repository card or retry once fixed.",
  },
];

const API_GROUPS = [
  {
    group: "Authentication & Account",
    endpoints:
      "/auth/register, /auth/login, /auth/me, /auth/logout, /auth/github/login, /auth/github-token",
  },
  {
    group: "Repositories & Ingestion",
    endpoints:
      "/repositories/upload, /repositories/github-import, /repositories/import-commit, /repositories/{id}/reindex, /repositories/{id}/generate-summary",
  },
  {
    group: "Chat & Search",
    endpoints:
      "/repositories/{id}/chat-sessions, /repositories/chat-sessions/{session_id}/ask, /search",
  },
  {
    group: "AST, PRs, Policies & Compare",
    endpoints:
      "/repositories/{id}/impact-analysis, /repositories/{id}/change-set-impact, /repositories/{id}/github/pulls, /repositories/{id}/policies, /repositories/{id}/compare-architecture",
  },
  {
    group: "Budget Governance",
    endpoints: "/budget/summary, /budget/pricing",
  },
];

export default function DocsPage() {
  const [activeSection, setActiveSection] = useState("getting-started");
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const mobileMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            setActiveSection(entry.target.id);
          }
        });
      },
      { rootMargin: "-20% 0px -70% 0px" }
    );

    SECTIONS.forEach(({ id }) => {
      const element = document.getElementById(id);
      if (element) observer.observe(element);
    });

    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!isMobileMenuOpen) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setIsMobileMenuOpen(false);
      }
    };

    const handleClickOutside = (e: MouseEvent) => {
      if (mobileMenuRef.current && !mobileMenuRef.current.contains(e.target as Node)) {
        setIsMobileMenuOpen(false);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handleClickOutside);

    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handleClickOutside);
    };
  }, [isMobileMenuOpen]);

  const scrollToSection = (id: string) => {
    setIsMobileMenuOpen(false);
    const element = document.getElementById(id);
    if (element) {
      element.scrollIntoView({ behavior: "smooth" });
    }
  };

  return (
    <div className="min-h-screen bg-[var(--background)]">
      <Navbar />

      {/* Sub-navigation bar below fixed Navbar */}
      <div
        ref={mobileMenuRef}
        className="sticky top-14 z-30 border-b border-[var(--border)] bg-[var(--bg-translucent)] backdrop-blur-sm mt-14"
      >
        <div className="max-w-7xl mx-auto px-6 h-12 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 text-[13px] min-w-0">
            <Link
              href="/"
              className="flex items-center gap-1.5 text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors flex-shrink-0"
            >
              <ArrowLeft size={14} />
              <span>Home</span>
            </Link>
            <ChevronRight size={14} className="text-[var(--muted-text)] flex-shrink-0" />
            <span className="text-[var(--primary-text)] font-medium truncate">Documentation</span>
          </div>

          <div className="flex items-center gap-3">
            <Link
              href="/dashboard"
              className="hidden sm:inline-flex text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
            >
              Open Dashboard →
            </Link>
            <button
              type="button"
              aria-label={isMobileMenuOpen ? "Close table of contents" : "Open table of contents"}
              aria-expanded={isMobileMenuOpen}
              aria-controls="docs-mobile-toc"
              className="md:hidden p-1.5 rounded-[6px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-colors"
              onClick={() => setIsMobileMenuOpen((prev) => !prev)}
            >
              {isMobileMenuOpen ? <X size={18} /> : <Menu size={18} />}
            </button>
          </div>
        </div>

        {/* Mobile TOC Dropdown */}
        {isMobileMenuOpen && (
          <div
            id="docs-mobile-toc"
            className="md:hidden border-t border-[var(--border)] bg-[var(--surface)] px-6 py-4 flex flex-col gap-1 shadow-xl"
          >
            <span className="text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest mb-2 px-2">
              Contents
            </span>
            {SECTIONS.map((section) => (
              <button
                key={section.id}
                type="button"
                onClick={() => scrollToSection(section.id)}
                className={cn(
                  "text-left px-3 py-2 text-[13px] rounded-[6px] transition-colors",
                  activeSection === section.id
                    ? "text-[var(--primary-text)] bg-[var(--surface-hover)] font-medium"
                    : "text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)]"
                )}
              >
                {section.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Main Docs Layout */}
      <div className="max-w-7xl mx-auto px-6 flex gap-10">
        {/* Sidebar TOC (Desktop) */}
        <aside className="hidden md:block w-60 flex-shrink-0 py-10">
          <div className="sticky top-32">
            <span className="text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest block mb-4 px-3">
              Contents
            </span>
            <nav aria-label="Documentation sections" className="flex flex-col gap-1">
              {SECTIONS.map((section) => (
                <button
                  key={section.id}
                  type="button"
                  onClick={() => scrollToSection(section.id)}
                  className={cn(
                    "text-left px-3 py-2 text-[13px] rounded-[6px] transition-colors",
                    activeSection === section.id
                      ? "text-[var(--primary-text)] bg-[var(--surface-hover)] font-medium"
                      : "text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)]"
                  )}
                >
                  {section.label}
                </button>
              ))}
            </nav>
          </div>
        </aside>

        {/* Documentation Content */}
        <main className="flex-1 min-w-0 py-10 pb-28">
          <div className="max-w-3xl">
            <div className="mb-12 pb-8 border-b border-[var(--border)]">
              <h1 className="text-[32px] sm:text-[40px] font-bold text-[var(--primary-text)] tracking-tight leading-tight mb-4">
                Documentation
              </h1>
              <p className="text-[16px] text-[var(--secondary-text)] leading-relaxed">
                Everything you need to ingest repositories, run semantic Q&amp;A, analyze AST blast radius,
                evaluate GitHub Pull Requests, and understand spending safeguards in CodeBase AI.
              </p>
            </div>

            <div className="space-y-16">
              {/* 1. Getting Started */}
              <section id="getting-started" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  Getting Started
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-4 leading-relaxed">
                  <p>Follow these steps to analyze your first codebase:</p>
                  <ol className="list-decimal pl-5 space-y-3">
                    <li>
                      <strong className="text-[var(--primary-text)]">Create an account or sign in.</strong>{" "}
                      Register at{" "}
                      <Link href="/signup" className="underline hover:text-[var(--primary-text)]">
                        /signup
                      </Link>{" "}
                      with email and password or continue with GitHub OAuth.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Import a repository.</strong>{" "}
                      From the Dashboard, click <em>Upload Repository</em> and either upload a <code>.zip</code> archive
                      (up to <strong>200 MB</strong>) or paste a GitHub repository URL.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Review ingestion &amp; index status.</strong>{" "}
                      CodeBase AI extracts source files, builds AST dependency data, and generates vector embeddings
                      when AI indexing is active.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Explore &amp; ask questions.</strong>{" "}
                      Open any repository to browse files, run single-file or multi-file impact analysis, analyze
                      Pull Requests, or ask plain-English questions in AI Chat.
                    </li>
                  </ol>
                </div>
              </section>

              {/* 2. Ingestion & Statuses */}
              <section id="ingestion-status" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  Ingestion &amp; Repository Statuses
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-4 leading-relaxed">
                  <p>
                    CodeBase AI supports three ingestion paths so you can analyze local snapshots and hosted repositories:
                  </p>
                  <ul className="list-disc pl-5 space-y-2">
                    <li>
                      <strong className="text-[var(--primary-text)]">ZIP Archive Upload:</strong> Upload a{" "}
                      <code>.zip</code> archive up to <strong>200 MB</strong> (<code>MAX_UPLOAD_SIZE_MB = 200</code>).
                      Binary assets and media are filtered out automatically while text/code files are parsed and chunked.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">GitHub URL Import:</strong> Paste a public GitHub
                      repository URL (or configure a Personal Access Token in Settings for private repos and higher rate limits).
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Commit-Pinned Snapshot Import:</strong> Import an
                      exact 7–40 character commit SHA via <code>/repositories/import-commit</code> to lock baseline provenance.
                    </li>
                  </ul>

                  <div className="p-5 bg-[var(--surface)] border border-[var(--border)] rounded-[10px] my-6 space-y-3">
                    <h3 className="text-[14px] font-semibold text-[var(--primary-text)]">
                      Repository Status Lifecycle
                    </h3>
                    <div className="space-y-2.5 text-[14px]">
                      {REPO_STATUSES.map((status) => (
                        <div key={status.name}>
                          <span className="font-medium text-[var(--primary-text)]">{status.name}:</span>{" "}
                          <span>{status.desc}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </section>

              {/* 3. AI Chat & Export */}
              <section id="ai-chat" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  AI Chat &amp; Export
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-4 leading-relaxed">
                  <p>
                    AI Chat retrieves the most relevant semantic chunks from your indexed repository via{" "}
                    <code>pgvector</code> and streams grounded explanations with clickable source pills. Clicking any
                    source pill opens the Source Viewer modal directly at the cited file and line range.
                  </p>
                  <p>
                    Every repository supports multiple named chat sessions (create, rename, switch, or delete from the
                    repository sidebar), an AI-generated <strong>Repository Overview</strong> summary, and one-click{" "}
                    <strong>Export MD</strong> or <strong>Export PDF</strong> on any assistant message.
                  </p>
                  <p className="mb-2">Example prompts you can try:</p>
                  <div className="grid gap-3">
                    <div className="p-3 bg-[var(--surface)] border border-[var(--border)] rounded-[8px] text-[14px] text-[var(--primary-text)]">
                      &quot;How does authentication and CSRF protection work across the API?&quot;
                    </div>
                    <div className="p-3 bg-[var(--surface)] border border-[var(--border)] rounded-[8px] text-[14px] text-[var(--primary-text)]">
                      &quot;Where are repository files parsed and chunked during ingestion?&quot;
                    </div>
                    <div className="p-3 bg-[var(--surface)] border border-[var(--border)] rounded-[8px] text-[14px] text-[var(--primary-text)]">
                      &quot;Trace the dependency chain for pull request blast-radius analysis.&quot;
                    </div>
                  </div>
                </div>
              </section>

              {/* 4. AST Impact, PRs, Policies & Architecture */}
              <section id="impact-and-pr" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  AST Impact, Change Sets, PRs &amp; Policies
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-4 leading-relaxed">
                  <p>
                    Beyond chat Q&amp;A, CodeBase AI performs deterministic static analysis using language-aware AST
                    parsers (Python <code>ast</code> and a TypeScript Compiler API parser for JS/TS):
                  </p>
                  <ul className="list-disc pl-5 space-y-2.5">
                    <li>
                      <strong className="text-[var(--primary-text)]">Single-File Impact Analysis:</strong> Launch from
                      the File Explorer or Source Viewer to inspect direct dependents, transitive blast radius,
                      exported contracts, and risk scores.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Change-Set Blast Radius:</strong> Evaluate a
                      multi-file patch or proposed set of changed paths for combined code impact, operational risk, and
                      downstream dependencies.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">GitHub Pull Request Analysis:</strong> Link a
                      GitHub repository (optionally storing a PAT in Settings), inspect open or closed PRs, verify
                      commit baseline provenance, and evaluate PR blast radius.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Review Policies:</strong> Create custom review
                      gates or seed starter templates covering risk thresholds, exported contract changes, incomplete
                      baselines, and sensitive infrastructure categories (<code>container_infrastructure</code>,{" "}
                      <code>ci_workflow</code>, <code>deployment_script</code>, <code>configuration_template</code>).
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Architecture Comparison:</strong> Compare two
                      repositories across structural topology, API routes, data models, infrastructure files, and
                      unresolved import differences.
                    </li>
                  </ul>
                </div>
              </section>

              {/* 5. Search & Keyboard Shortcuts */}
              <section id="code-search" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  Search &amp; Keyboard Shortcuts
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-4 leading-relaxed">
                  <p>
                    Authenticated users have two fast navigation tools:
                  </p>
                  <ul className="list-disc pl-5 space-y-2">
                    <li>
                      <strong className="text-[var(--primary-text)]">Workspace Search (Dashboard):</strong> Queries the{" "}
                      <code>/search</code> API across <strong>Repositories</strong> (by name), <strong>Files</strong>{" "}
                      (by path), <strong>Code Snippets</strong> (indexed chunk content), and{" "}
                      <strong>Chat Sessions</strong> (by title). Selecting a result navigates to that repository or
                      directly to the matching chat session.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Global Command Palette:</strong> Press{" "}
                      <code>⌘K</code> / <code>Ctrl+K</code> inside the workspace to jump quickly between repositories,
                      Dashboard, and Settings using arrow keys and <code>Enter</code>.
                    </li>
                  </ul>

                  <div className="border border-[var(--border)] rounded-[8px] overflow-hidden mt-6">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="bg-[var(--surface)] border-b border-[var(--border)]">
                          <th className="px-4 py-3 text-[13px] font-medium text-[var(--primary-text)]">Action</th>
                          <th className="px-4 py-3 text-[13px] font-medium text-[var(--primary-text)]">Shortcut</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border)]">
                        <tr>
                          <td className="px-4 py-3 text-[13px] text-[var(--secondary-text)]">
                            Open Search / Command Palette
                          </td>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-1">
                              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border-hover)] text-[11px] text-[var(--primary-text)] font-mono">
                                ⌘ / Ctrl
                              </kbd>
                              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border-hover)] text-[11px] text-[var(--primary-text)] font-mono">
                                K
                              </kbd>
                            </div>
                          </td>
                        </tr>
                        <tr>
                          <td className="px-4 py-3 text-[13px] text-[var(--secondary-text)]">Close Active Modal</td>
                          <td className="px-4 py-3">
                            <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border-hover)] text-[11px] text-[var(--primary-text)] font-mono">
                              Esc
                            </kbd>
                          </td>
                        </tr>
                        <tr>
                          <td className="px-4 py-3 text-[13px] text-[var(--secondary-text)]">
                            Navigate Command Palette Items
                          </td>
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-1">
                              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border-hover)] text-[11px] text-[var(--primary-text)] font-mono">
                                ↑
                              </kbd>
                              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border-hover)] text-[11px] text-[var(--primary-text)] font-mono">
                                ↓
                              </kbd>
                            </div>
                          </td>
                        </tr>
                        <tr>
                          <td className="px-4 py-3 text-[13px] text-[var(--secondary-text)]">
                            Open Selected Command Item
                          </td>
                          <td className="px-4 py-3">
                            <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border-hover)] text-[11px] text-[var(--primary-text)] font-mono">
                              Enter
                            </kbd>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>

              {/* 6. Budget & Kill Switch */}
              <section id="budget-safeguards" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  AI Budget Caps &amp; Kill Switch
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-4 leading-relaxed">
                  <p>
                    During public beta, CodeBase AI enforces strict financial safeguards around every embedding and LLM
                    call using preflight token estimation and an immutable usage ledger:
                  </p>
                  <ul className="list-disc pl-5 space-y-2">
                    <li>
                      <strong className="text-[var(--primary-text)]">Default Spending Limits:</strong> Global caps of{" "}
                      <strong>$10/day</strong> and <strong>$50/month</strong>, a per-user cap of{" "}
                      <strong>$2.00/day</strong>, and a <strong>$0.50</strong> maximum estimated cost per request.
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Re-index Confirmation Guard:</strong> Re-indexing
                      up to <strong>150 chunks</strong> runs immediately; repositories above 150 chunks (up to the{" "}
                      <code>5,000</code>-chunk run limit) require explicit confirmation (<code>confirm=true</code>).
                    </li>
                    <li>
                      <strong className="text-[var(--primary-text)]">Emergency Kill Switch:</strong> When{" "}
                      <code>AI_SPENDING_KILL_SWITCH</code> is enabled, paid embedding and Gemini generation requests
                      fail closed with HTTP <code>503</code>. Repositories stay safely in{" "}
                      <strong>Ingested</strong> (<code>completed</code>) state, and all deterministic features
                      (File Explorer, lexical search, AST Impact Analysis, Change-Set Blast Radius, Pull Requests,
                      Review Policies, and Architecture Comparison) remain available.
                    </li>
                  </ul>
                </div>
              </section>

              {/* 7. API Reference */}
              <section id="api-reference" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  API Reference
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-4 leading-relaxed">
                  <p>
                    The FastAPI backend exposes REST endpoints grouped below. State-changing requests using browser
                    cookies require the <code>X-CSRF-Token</code> header matching the <code>csrf_token</code> cookie;
                    API clients may also authenticate with an <code>Authorization: Bearer</code> token.
                  </p>
                  <div className="border border-[var(--border)] rounded-[8px] overflow-hidden">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="bg-[var(--surface)] border-b border-[var(--border)]">
                          <th className="px-4 py-3 text-[13px] font-medium text-[var(--primary-text)]">Domain</th>
                          <th className="px-4 py-3 text-[13px] font-medium text-[var(--primary-text)]">Endpoints</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border)]">
                        {API_GROUPS.map((item) => (
                          <tr key={item.group}>
                            <td className="px-4 py-3 text-[13px] font-medium text-[var(--primary-text)] align-top whitespace-nowrap">
                              {item.group}
                            </td>
                            <td className="px-4 py-3 text-[12px] font-mono text-[var(--secondary-text)] leading-relaxed">
                              {item.endpoints}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>

              {/* 8. Troubleshooting */}
              <section id="troubleshooting" className="scroll-mt-32">
                <h2 className="text-[24px] font-semibold text-[var(--primary-text)] mb-5 tracking-tight">
                  Troubleshooting
                </h2>
                <div className="text-[15px] text-[var(--secondary-text)] space-y-6 leading-relaxed">
                  <div>
                    <h3 className="text-[15px] font-medium text-[var(--primary-text)] mb-2">
                      Repository shows &quot;Ingested&quot; or &quot;Failed&quot; instead of &quot;Indexed&quot;
                    </h3>
                    <p>
                      Verify the archive is a valid <code>.zip</code> under 200 MB containing readable source files, or
                      that the GitHub repository is public (or accessible via your configured GitHub token). If the
                      emergency AI spending kill switch is active, files are stored as <strong>Ingested</strong>{" "}
                      without embeddings until AI indexing is enabled.
                    </p>
                  </div>

                  <div>
                    <h3 className="text-[15px] font-medium text-[var(--primary-text)] mb-2">
                      Re-indexing asks for confirmation or returns HTTP 503
                    </h3>
                    <p>
                      Repositories with more than 150 chunks require explicit confirmation before re-indexing. HTTP{" "}
                      <code>503</code> indicates the spending kill switch is active or a daily/monthly AI budget cap has
                      been reached.
                    </p>
                  </div>

                  <div>
                    <h3 className="text-[15px] font-medium text-[var(--primary-text)] mb-2">
                      AI cannot answer my question
                    </h3>
                    <p>
                      Ensure the repository status is <strong>Indexed</strong> or <strong>Partially Indexed</strong>.
                      If your question is broad, mention specific module paths, routes, or symbol names to improve
                      semantic retrieval precision.
                    </p>
                  </div>

                  <div>
                    <h3 className="text-[15px] font-medium text-[var(--primary-text)] mb-2">
                      Authentication expired or CSRF errors
                    </h3>
                    <p>
                      CodeBase AI uses <code>HttpOnly</code> session cookies paired with a <code>csrf_token</code>{" "}
                      cookie (plus Bearer token support). Ensure you access the frontend and API consistently via the
                      same host (for example <code>localhost</code> rather than mixing <code>localhost</code> and{" "}
                      <code>127.0.0.1</code>). Your uploaded repositories and chat history are preserved if you need to
                      sign in again.
                    </p>
                  </div>
                </div>
              </section>
            </div>
          </div>
        </main>
      </div>
    </div>
  );
}
