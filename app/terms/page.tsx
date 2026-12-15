import type { Metadata } from "next";
import Link from "next/link";
import Navbar from "@/components/layout/Navbar";
import { ArrowLeft } from "lucide-react";

export const metadata: Metadata = {
  title: "Terms of Service — CodeBase AI",
  description:
    "Terms governing use of CodeBase AI during public beta.",
};

export default function TermsPage() {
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
            Terms of Service
          </h1>
          <p className="text-[13px] text-[var(--muted-text)]">
            Last updated: December 2026
          </p>
        </div>

        <div className="space-y-10 text-[15px] text-[var(--secondary-text)] leading-relaxed">
          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              1. Public Beta Service
            </h2>
            <p>
              CodeBase AI is provided free of charge to developers during public beta. Features,
              rate limits, daily AI spending caps, and emergency kill-switch controls may be applied to
              maintain platform stability and cost safety.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              2. Acceptable Use
            </h2>
            <ul className="list-disc pl-5 space-y-2">
              <li>Only upload or import source code you own or are authorized to analyze.</li>
              <li>
                Do not attempt to bypass authentication, Row-Level Security boundaries, rate limits, or
                AI spending safeguards.
              </li>
              <li>
                Do not use automated scraping or abusive traffic against the service or linked GitHub
                integrations.
              </li>
            </ul>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              3. Ownership &amp; Generated Outputs
            </h2>
            <p>
              You retain all rights and ownership over the source code and repositories you upload or
              import. AI-generated explanations, AST impact analyses, and policy evaluations are
              provided as developer assistance tools and should be independently reviewed before making
              production changes.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              4. Disclaimer &amp; Availability
            </h2>
            <p>
              During public beta, CodeBase AI is provided &quot;as is&quot; without warranties of
              uninterrupted uptime or fitness for a particular purpose. We may suspend accounts that
              violate these terms or threaten service security.
            </p>
          </section>

          <section className="space-y-3">
            <h2 className="text-[20px] font-semibold text-[var(--primary-text)] tracking-tight">
              5. Contact
            </h2>
            <p>
              For questions about these terms, contact{" "}
              <a
                href="mailto:support@codebase-ai.dev"
                className="underline hover:text-[var(--primary-text)]"
              >
                support@codebase-ai.dev
              </a>
              . Review our{" "}
              <Link href="/privacy" className="underline hover:text-[var(--primary-text)]">
                Privacy Policy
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
