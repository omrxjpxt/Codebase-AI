import type { FeatureIconName } from "@/components/ui/FeatureCard";

// ─────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────

export interface ActivityItem {
  id: string;
  text: string;
  time: string;
  type: "indexed" | "refactored" | "summarized" | "asked";
}

export interface LandingStat {
  value: string;
  label: string;
}

export interface LandingFeature {
  icon: FeatureIconName;
  title: string;
  description: string;
}

export interface WorkflowStep {
  step: number;
  title: string;
  description: string;
}

// ─────────────────────────────────────────────
// Landing Page Data
// ─────────────────────────────────────────────

export const landingStats: LandingStat[] = [
  { value: "200 MB", label: "Max Archive Size" },
  { value: "AST + RAG", label: "Hybrid Code Analysis" },
  { value: "25+", label: "Languages Supported" },
];

export const landingFeatures: LandingFeature[] = [
  {
    icon: "GitBranch",
    title: "Repository Understanding",
    description:
      "Upload a ZIP archive (up to 200MB) or paste a GitHub URL or commit SHA. CodeBase AI builds a semantic vector index and AST dependency map across Python, TypeScript, JS, Go, Rust, and more.",
  },
  {
    icon: "Search",
    title: "Semantic Search & Blast Radius",
    description:
      "Search files, snippets, and chat history, trace single-file AST dependencies, evaluate multi-file change-set blast radius, and review GitHub Pull Requests against custom policies.",
  },
  {
    icon: "FileCheck",
    title: "Source-Cited Answers",
    description:
      "Every AI explanation links directly to exact file paths and line ranges, with one-click source inspection and Markdown or PDF export.",
  },
];

export const workflowSteps: WorkflowStep[] = [
  {
    step: 1,
    title: "Upload or Import Repository",
    description:
      "Upload a ZIP archive (up to 200MB) or paste a GitHub URL or exact commit SHA. Support for Python, TypeScript, JS, Go, Rust, and more.",
  },
  {
    step: 2,
    title: "AST Parsing & Vector Indexing",
    description:
      "Files are chunked, parsed into an AST dependency graph, and embedded into pgvector for semantic and structural exploration.",
  },
  {
    step: 3,
    title: "Ask Questions & Analyze Impact",
    description:
      "Ask plain-English questions, inspect file blast radius, analyze GitHub PRs, and compare repository architectures.",
  },
  {
    step: 4,
    title: "Verify with Source Citations",
    description:
      "Open referenced files at exact line ranges, enforce review policies, and export answers as Markdown or PDF.",
  },
];
