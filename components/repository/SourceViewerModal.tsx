"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { X, Loader2, FileCode2, GitFork } from "lucide-react";
import { useTheme } from "next-themes";
import { fetchApi, File as RepoFile } from "@/lib/api";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { vscDarkPlus, oneLight } from "react-syntax-highlighter/dist/esm/styles/prism";

interface SourceViewerModalProps {
  isOpen: boolean;
  onClose: () => void;
  repositoryId: string;
  fileId?: string;
  filePath?: string;
  startLine?: number;
  endLine?: number;
  onAnalyzeImpact?: (filePath: string) => void;
}

interface FileContent {
  filename: string;
  path?: string;
  language: string;
  content: string;
}

export default function SourceViewerModal({
  isOpen,
  onClose,
  repositoryId,
  fileId,
  filePath,
  startLine,
  endLine,
  onAnalyzeImpact,
}: SourceViewerModalProps) {
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === "light";

  const [fileContent, setFileContent] = useState<FileContent | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const contentRef = useRef<HTMLDivElement>(null);

  const loadContent = useCallback(async () => {
    setIsLoading(true);
    setError("");
    setFileContent(null);
    try {
      let resolvedFileId = fileId;

      if (!resolvedFileId && filePath) {
        const files: RepoFile[] = await fetchApi(`/repositories/${repositoryId}/files`);
        const normalizedTarget = filePath.replace(/^\/+/, "");
        const match =
          files.find((f) => f.path === filePath || f.path === normalizedTarget) ||
          files.find(
            (f) =>
              f.path.endsWith(`/${normalizedTarget}`) ||
              normalizedTarget.endsWith(`/${f.path}`)
          );
        if (!match) {
          setError(`File "${filePath}" was not found in this repository snapshot.`);
          return;
        }
        resolvedFileId = match.id;
      }

      if (!resolvedFileId) {
        setError("No file identifier or path provided.");
        return;
      }

      const data = await fetchApi(`/repositories/${repositoryId}/files/${resolvedFileId}/content`);
      if (data.content == null) {
        setError(data.skip_reason || "Only metadata is available for this file.");
        return;
      }
      setFileContent(data);
    } catch (err: any) {
      setError(err.message || "Failed to load file content.");
    } finally {
      setIsLoading(false);
    }
  }, [repositoryId, fileId, filePath]);

  useEffect(() => {
    if (isOpen && repositoryId && (fileId || filePath)) {
      loadContent();
    } else if (!isOpen) {
      setFileContent(null);
      setError("");
    }
  }, [isOpen, repositoryId, fileId, filePath, loadContent]);

  // Close on Escape
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  // Scroll to startLine after content renders
  useEffect(() => {
    if (!isOpen || !fileContent || !startLine || startLine < 1) return;
    const frame = requestAnimationFrame(() => {
      const targetEl = contentRef.current?.querySelector(`[data-line-number="${startLine}"]`);
      if (targetEl && "scrollIntoView" in targetEl) {
        (targetEl as HTMLElement).scrollIntoView({ block: "center", behavior: "smooth" });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [isOpen, fileContent, startLine]);

  const mapLanguage = (langOrExt: string) => {
    if (!langOrExt) return "javascript";
    const clean = langOrExt.replace(".", "").toLowerCase().trim();
    const map: Record<string, string> = {
      js: "javascript",
      javascript: "javascript",
      jsx: "jsx",
      ts: "typescript",
      typescript: "typescript",
      tsx: "tsx",
      py: "python",
      python: "python",
      java: "java",
      dart: "dart",
      go: "go",
      rust: "rust",
      cpp: "cpp",
      c: "c",
      "c#": "csharp",
      csharp: "csharp",
      html: "html",
      css: "css",
      json: "json",
      md: "markdown",
      markdown: "markdown",
      sql: "sql",
      yaml: "yaml",
      yml: "yaml",
      bash: "bash",
      shell: "bash",
    };
    return map[clean] || "javascript";
  };

  if (!isOpen) return null;

  const displayName = fileContent?.filename || filePath?.split("/").pop() || (isLoading ? "Loading..." : "Source Viewer");

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-[var(--modal-overlay)] backdrop-blur-sm p-4 sm:p-8"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Source Viewer"
    >
      <div
        className="bg-[var(--modal-bg)] border border-[var(--border)] rounded-[12px] w-full max-w-5xl h-full max-h-[90vh] flex flex-col shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-[8px] bg-[var(--surface-hover)] flex items-center justify-center flex-shrink-0">
              <FileCode2 size={16} className="text-[var(--secondary-text)]" />
            </div>
            <div className="min-w-0">
              <h2 className="text-[14px] font-semibold text-[var(--primary-text)] truncate">
                {displayName}
              </h2>
              {(fileContent?.path || filePath) && (
                <p className="text-[11px] font-mono text-[var(--muted-text)] truncate">
                  {fileContent?.path || filePath}
                  {startLine ? ` • Line ${startLine}${endLine && endLine !== startLine ? `–${endLine}` : ""}` : ""}
                </p>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2 flex-shrink-0">
            {onAnalyzeImpact && fileContent && (fileContent.path || filePath) && (
              <button
                type="button"
                onClick={() => onAnalyzeImpact(fileContent?.path || filePath || "")}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] bg-indigo-500/10 border border-indigo-500/25 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/20 text-[12px] font-medium transition-colors"
                title="Analyze change impact for this file"
              >
                <GitFork size={14} />
                <span>Analyze Impact</span>
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close source viewer"
              className="w-8 h-8 flex items-center justify-center rounded-[8px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-colors"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-auto bg-[var(--background)] relative p-4" ref={contentRef}>
          {isLoading && (
            <div className="absolute inset-0 flex items-center justify-center">
              <Loader2 className="animate-spin text-[var(--muted-text)]" size={32} />
            </div>
          )}

          {error && (
            <div className="absolute inset-0 flex items-center justify-center p-6">
              <div className="text-center max-w-md">
                <p className="text-red-600 dark:text-red-400 font-medium text-[14px] mb-2">
                  Source unavailable
                </p>
                <p className="text-[13px] text-[var(--secondary-text)]">{error}</p>
              </div>
            </div>
          )}

          {fileContent && (
            <SyntaxHighlighter
              language={mapLanguage(fileContent.language)}
              style={isLight ? oneLight : vscDarkPlus}
              showLineNumbers={true}
              wrapLines={true}
              customStyle={{
                margin: 0,
                padding: "1rem",
                background: "transparent",
                fontSize: "13px",
                lineHeight: "1.5",
              }}
              lineProps={(lineNumber) => {
                const style: React.CSSProperties = { display: "block", padding: "0 4px" };
                const highlightEnd = endLine || startLine;
                if (startLine && highlightEnd && lineNumber >= startLine && lineNumber <= highlightEnd) {
                  style.backgroundColor = "rgba(99, 102, 241, 0.14)";
                  style.borderLeft = "2px solid #6366f1";
                }
                return {
                  style,
                  "data-line-number": lineNumber,
                } as React.HTMLProps<HTMLElement>;
              }}
            >
              {fileContent.content}
            </SyntaxHighlighter>
          )}
        </div>
      </div>
    </div>
  );
}
