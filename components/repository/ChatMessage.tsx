"use client";

import React from "react";
import { useTheme } from "next-themes";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { vscDarkPlus, oneLight } from "react-syntax-highlighter/dist/esm/styles/prism";
import { ChatMessageType } from "@/lib/api";
import SourcePill from "./SourcePill";
import { cn } from "@/lib/utils";
import { toast } from "sonner";

interface ChatMessageProps {
  message: ChatMessageType;
  onSourceClick?: (source: any) => void;
  userInitial?: string;
  onRetry?: (question: string) => void;
}

function renderInline(text: string, sources?: ChatMessageType["sources"], onSourceClick?: ChatMessageProps["onSourceClick"]): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|\[\d+(?:,\s*\d+)*\])/g);
  return parts.map((part, i) => {
    // Models may group references. Resolve each number independently, keeping
    // unknown references as text and leaving code spans and markdown links alone.
    if (onSourceClick && /^\[\d+(?:,\s*\d+)*\]$/.test(part)) {
      return part.slice(1, -1).split(/,\s*/).map((number, index) => {
        const source = sources?.[Number(number) - 1];
        if (!source) return <React.Fragment key={index}>[{number}]</React.Fragment>;
        return (
          <button key={index} type="button" title={source.path}
            aria-label={`Source ${number} in ${source.path}, line ${source.start_line}`}
            onClick={() => onSourceClick(source)}
            className="font-mono text-xs text-indigo-600 dark:text-indigo-400 hover:underline">
            [{number}]
          </button>
        );
      });
    }
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={i} className="font-semibold text-[var(--primary-text)]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return <code key={i}>{part.slice(1, -1)}</code>;
    }
    const linkMatch = part.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
    if (linkMatch) {
      const [, label, href] = linkMatch;
      if (href.startsWith("https://") || href.startsWith("http://")) {
        return (
          <a
            key={i}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-indigo-600 dark:text-indigo-400 underline hover:opacity-80"
          >
            {label}
          </a>
        );
      }
      return label;
    }
    return part;
  });
}

function renderMarkdownBlocks(text: string, isLight: boolean, sources?: ChatMessageType["sources"], onSourceClick?: ChatMessageProps["onSourceClick"]): React.ReactNode {
  const inline = (value: string) => renderInline(value, sources, onSourceClick);
  const segments: Array<{ type: "text" | "code"; lang?: string; content: string }> = [];
  const codeBlockRegex = /```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = codeBlockRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ type: "text", content: text.slice(lastIndex, match.index) });
    }
    segments.push({
      type: "code",
      lang: match[1] || "text",
      content: match[2].replace(/\n$/, ""),
    });
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    segments.push({ type: "text", content: text.slice(lastIndex) });
  }

  return segments.map((seg, sIdx) => {
    if (seg.type === "code") {
      return (
        <div
          key={`code-${sIdx}`}
          className="my-3 rounded-[10px] border border-[var(--border)] bg-[var(--surface)] overflow-hidden"
        >
          <div className="flex items-center justify-between px-3 py-1.5 border-b border-[var(--border)] bg-[var(--background)] text-[11px] text-[var(--muted-text)] font-mono">
            <span>{seg.lang || "code"}</span>
            <button
              type="button"
              onClick={() => {
                navigator.clipboard.writeText(seg.content);
                toast.success("Code copied");
              }}
              className="hover:text-[var(--primary-text)] transition-colors"
            >
              Copy
            </button>
          </div>
          <SyntaxHighlighter
            language={seg.lang || "text"}
            style={isLight ? oneLight : vscDarkPlus}
            customStyle={{
              margin: 0,
              padding: "0.75rem 1rem",
              background: "transparent",
              fontSize: "12.5px",
              lineHeight: "1.55",
            }}
          >
            {seg.content}
          </SyntaxHighlighter>
        </div>
      );
    }

    const lines = seg.content.split("\n");
    const elements: React.ReactNode[] = [];
    let listItems: Array<{ ordered: boolean; text: string }> = [];

    const flushList = (keyPrefix: string) => {
      if (listItems.length === 0) return;
      const ordered = listItems[0].ordered;
      const Tag = ordered ? "ol" : "ul";
      elements.push(
        <Tag
          key={`${keyPrefix}-list-${elements.length}`}
          className={cn(
            "my-2 space-y-1.5 pl-5 text-[14px] text-[var(--code-text)] leading-relaxed",
            ordered ? "list-decimal" : "list-disc"
          )}
        >
          {listItems.map((item, idx) => (
            <li key={idx}>{inline(item.text)}</li>
          ))}
        </Tag>
      );
      listItems = [];
    };

    lines.forEach((line, lIdx) => {
      const key = `${sIdx}-${lIdx}`;
      const h3 = line.match(/^###\s+(.+)/);
      const h2 = line.match(/^##\s+(.+)/);
      const h1 = line.match(/^#\s+(.+)/);
      const ul = line.match(/^\s*[-*]\s+(.+)/);
      const ol = line.match(/^\s*\d+\.\s+(.+)/);

      if (h3) {
        flushList(key);
        elements.push(
          <h4 key={key} className="text-[14px] font-semibold text-[var(--primary-text)] mt-4 mb-1.5">
            {inline(h3[1])}
          </h4>
        );
      } else if (h2) {
        flushList(key);
        elements.push(
          <h3 key={key} className="text-[15px] font-semibold text-[var(--primary-text)] mt-4 mb-2">
            {inline(h2[1])}
          </h3>
        );
      } else if (h1) {
        flushList(key);
        elements.push(
          <h2 key={key} className="text-[17px] font-bold text-[var(--primary-text)] mt-4 mb-2">
            {inline(h1[1])}
          </h2>
        );
      } else if (ul) {
        if (listItems.length > 0 && listItems[0].ordered) flushList(key);
        listItems.push({ ordered: false, text: ul[1] });
      } else if (ol) {
        if (listItems.length > 0 && !listItems[0].ordered) flushList(key);
        listItems.push({ ordered: true, text: ol[1] });
      } else if (line.trim() === "") {
        flushList(key);
      } else {
        flushList(key);
        elements.push(
          <p key={key} className="text-[14px] text-[var(--code-text)] leading-relaxed whitespace-pre-wrap my-1.5">
            {inline(line)}
          </p>
        );
      }
    });

    flushList(`end-${sIdx}`);
    return <React.Fragment key={`seg-${sIdx}`}>{elements}</React.Fragment>;
  });
}

export default function ChatMessage({
  message,
  onSourceClick,
  userInitial = "U",
  onRetry,
}: ChatMessageProps) {
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === "light";

  if (message.role === "user") {
    return (
      <div className="flex items-start gap-3 animate-fade-in">
        {/* Avatar */}
        <div className="w-7 h-7 rounded-full bg-[var(--sidebar-avatar-bg)] border border-[var(--sidebar-avatar-border)] flex items-center justify-center text-[11px] font-medium text-[var(--sidebar-avatar-text)] flex-shrink-0 mt-0.5">
          {userInitial}
        </div>
        <div className="min-w-0">
          <p className="text-[12px] text-[var(--muted-text)] mb-1 font-medium">You</p>
          <h2 className="text-[20px] sm:text-[22px] font-semibold text-[var(--primary-text)] leading-tight whitespace-pre-wrap break-words">
            {message.content}
          </h2>
        </div>
      </div>
    );
  }

  if (message.error) {
    return (
      <div role="alert" className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-[var(--primary-text)]">
        <p>{message.error}</p>
        {onRetry && message.retryQuestion && (
          <button type="button" className="mt-2 font-medium underline underline-offset-4"
            onClick={() => onRetry(message.retryQuestion!)}>
            Try again
          </button>
        )}
      </div>
    );
  }

  // Assistant message
  return (
    <div className="flex items-start gap-3 animate-slide-up">
      {/* AI Avatar */}
      <div className="w-7 h-7 rounded-[6px] bg-[var(--logo-bg)] flex items-center justify-center flex-shrink-0 mt-0.5">
        <svg width="12" height="12" viewBox="0 0 14 14" fill="none" aria-hidden="true">
          <rect x="1" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
          <rect x="8" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
          <rect x="1" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
          <rect x="8" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
        </svg>
      </div>

      <div className="flex-1 min-w-0">
        <p className="text-[12px] text-[var(--muted-text)] mb-3 font-medium">CodeBase AI</p>

        {/* Sections */}
        {message.sections?.map((section, idx) => (
          <div key={idx} className={cn("mb-6")}>
            <p className="text-[11px] uppercase tracking-widest text-[var(--muted-text)] mb-2 font-medium">
              {section.title}
            </p>

            {section.content && <div>{renderMarkdownBlocks(section.content, isLight)}</div>}

            {section.items && (
              <ul className="space-y-3 mt-2">
                {section.items.map((item, iIdx) => (
                  <li key={iIdx} className="flex items-start gap-2.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-[var(--border-hover)] flex-shrink-0 mt-2" />
                    <span className="text-[14px] text-[var(--code-text)] leading-relaxed whitespace-pre-wrap">
                      {renderInline(item)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}

        {/* Markdown content */}
        {!message.sections && <div>{renderMarkdownBlocks(message.content, isLight, message.sources, onSourceClick)}</div>}

        {/* Sources */}
        {message.sources && message.sources.length > 0 && (
          <div className="mt-4">
            <p className="text-[11px] uppercase tracking-widest text-[var(--muted-text)] mb-2.5 font-medium">
              Key Files
            </p>
            <div className="flex flex-wrap gap-2">
              {message.sources.map((src, i) => (
                <SourcePill key={i} number={i + 1} source={src} onClick={onSourceClick} />
              ))}
            </div>
          </div>
        )}

        {/* Export Actions */}
        {!message.pending && message.content && (
          <div className="mt-6 flex items-center gap-3 border-t border-[var(--border)] pt-4">
            <button
              type="button"
              onClick={() => {
                navigator.clipboard.writeText(message.content);
                toast.success("Copied to clipboard");
              }}
              className="flex items-center gap-1.5 text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
              Copy Text
            </button>

            <button
              type="button"
              onClick={() => {
                const blob = new Blob([message.content], { type: "text/markdown" });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = `chat-${message.id.slice(0, 8)}.md`;
                a.click();
                URL.revokeObjectURL(url);
              }}
              className="flex items-center gap-1.5 text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" y1="15" x2="12" y2="3" />
              </svg>
              Export MD
            </button>

            <button
              type="button"
              onClick={async () => {
                try {
                  toast.info("Generating PDF...");
                  const html2pdf = (await import("html2pdf.js")).default;
                  const DOMPurify = (await import("dompurify")).default;

                  const container = document.createElement("div");
                  container.style.padding = "20px";
                  container.style.fontFamily = "sans-serif";
                  container.style.color = "#000";
                  container.style.backgroundColor = "#fff";

                  const safeContent = DOMPurify.sanitize(message.content, {
                    ALLOWED_TAGS: [],
                  });

                  const formattedText = safeContent
                    .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
                    .replace(
                      /`(.*?)`/g,
                      '<code style="background:#f4f4f5;padding:2px 4px;border-radius:4px;font-family:monospace;">$1</code>'
                    )
                    .replace(/\n/g, "<br/>");

                  const sanitizedHtml = DOMPurify.sanitize(
                    `
                    <h2 style="margin-bottom: 20px; font-size: 18px;">CodeBase AI - Chat Export</h2>
                    <div style="font-size: 14px; line-height: 1.6;">${formattedText}</div>
                  `,
                    {
                      ALLOWED_TAGS: ["h2", "div", "strong", "code", "br"],
                      ALLOWED_ATTR: ["style"],
                      ALLOWED_URI_REGEXP: /^(?:(?:https?):|[^a-z]|[a-z+.\-]+(?:[^a-z+.\-:]|$))/i,
                    }
                  );

                  container.innerHTML = sanitizedHtml;

                  const opt = {
                    margin: 0.5,
                    filename: `chat-${message.id.slice(0, 8)}.pdf`,
                    image: { type: "jpeg" as const, quality: 0.98 },
                    html2canvas: { scale: 2 },
                    jsPDF: { unit: "in", format: "letter", orientation: "portrait" as const },
                  };

                  html2pdf()
                    .set(opt)
                    .from(container)
                    .save()
                    .then(() => {
                      toast.success("PDF exported successfully");
                    });
                } catch {
                  toast.error("Failed to generate PDF");
                }
              }}
              className="flex items-center gap-1.5 text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                <polyline points="14 2 14 8 20 8" />
                <line x1="16" y1="13" x2="8" y2="13" />
                <line x1="16" y1="17" x2="8" y2="17" />
                <polyline points="10 9 9 9 8 9" />
              </svg>
              Export PDF
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
