import type { Metadata } from "next";
import Link from "next/link";
import Navbar from "@/components/layout/Navbar";
import { ArrowLeft } from "lucide-react";

export const metadata: Metadata = {
  title: "Privacy Policy — CodeBase AI",
  description:
    "How CodeBase AI collects, stores, isolates, and protects your account information and repository data.",
};

export default function PrivacyPage() {
  return (
    <div className="min-h-screen bg-[var(--background)]">
      <Navbar />

      <main className="max-w-3xl mx-auto px-6 pt-28 pb-24">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors mb-8"
        >
          <ArrowLeft size={14} />
          Back to Home
        </Link>

        <div className="pb-8 border-b border-[var(--border)] mb-10">
          <h1 className="text-[32px] sm:text-[40px] font-bold text-[var(--primary-text)] tracking-tight leading-tight mb-3">
            Privacy Policy
          </h1>
          <p className="text-[13px] text-[var(--muted-text)]">
            Last updated: December 2026
          </p>
        </div>

        <div className="space-y-10 text-[15px] text-[var(--secondary-text)] leading-relaxed">
          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              1. Information We Collect
            </h2>
            <p>
              When you register or sign in to CodeBase AI, we collect your account email address,
              authentication credentials (hashed passwords or GitHub OAuth account identifiers), and
              any repository archives, GitHub URLs, chat prompts, or review policies you upload.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              2. How Your Code and Data Are Protected
            </h2>
            <ul className="list-disc pl-5 space-y-2">
              <li>
                <strong className="text-[var(--primary-text)]">Tenant Isolation:</strong> Repository
                records, files, vector chunks, and chat sessions are scoped per user and enforced at the
                database layer with PostgreSQL Row-Level Security.
              </li>
              <li>
                <strong className="text-[var(--primary-text)]">Credential Encryption:</strong> Optional
                GitHub Personal Access Tokens and OAuth tokens are encrypted at rest using authenticated
                symmetric encryption (Fernet AES-128-CBC + HMAC-SHA256) and redacted from application logs.
              </li>
              <li>
                <strong className="text-[var(--primary-text)]">Session Cookies:</strong> Browser
                authentication uses <code>HttpOnly</code> session cookies paired with CSRF validation
                cookies.
              </li>
            </ul>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              3. AI Model Processing
            </h2>
            <p>
              When AI indexing or Q&amp;A is enabled, relevant code chunks and prompts are transmitted over
              encrypted HTTPS connections to the configured model provider (Google Gemini API) solely to
              generate embeddings, repository summaries, and answers. When the emergency AI spending kill
              switch is active, external AI calls are blocked and only local deterministic analysis runs.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              4. Data Retention and Deletion
            </h2>
            <p>
              Temporary uploaded ZIP archives are deleted immediately after extraction when configured.
              You can delete individual repositories, clear all chat history, or permanently delete your
              entire account and all associated records at any time from{" "}
              <Link href="/settings" className="underline hover:text-[var(--primary-text)]">
                Settings
              </Link>
              .
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              5. Contact
            </h2>
            <p>
              Questions about this policy or data deletion requests can be sent to{" "}
              <a
                href="mailto:support@codebase-ai.dev"
                className="underline hover:text-[var(--primary-text)]"
              >
                support@codebase-ai.dev
              </a>
              . See also our{" "}
              <Link href="/terms" className="underline hover:text-[var(--primary-text)]">
                Terms of Service
              </Link>{" "}
              and{" "}
              <Link href="/docs" className="underline hover:text-[var(--primary-text)]">
                Documentation
              </Link>
              .
            </p>
          </section>
        </div>
      </main>
    </div>
  );
}
