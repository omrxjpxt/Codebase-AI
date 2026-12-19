"use client";

import { useState, useRef, useEffect, KeyboardEvent } from "react";
import { ArrowUp, Plus, AtSign, Hash, FileCode } from "lucide-react";
import { cn } from "@/lib/utils";
import { fetchApi, File as RepoFile } from "@/lib/api";

interface ChatInputProps {
  onSend: (message: string) => void;
  placeholder?: string;
  disabled?: boolean;
  repositoryId?: string;
}

const CONTEXT_SNIPPETS = [
  { label: "Architecture overview", text: "Explain the high-level architecture and module boundaries of " },
  { label: "Auth & security flow", text: "Trace authentication, authorization, and session handling in " },
  { label: "Database & models", text: "Describe the data models and database access patterns in " },
  { label: "Error handling", text: "How are errors and edge cases handled across " },
];

const SYMBOL_PROMPTS = [
  { label: "#function", text: "#function " },
  { label: "#class", text: "#class " },
  { label: "#endpoint", text: "#endpoint " },
  { label: "#interface", text: "#interface " },
  { label: "#schema", text: "#schema " },
];

export default function ChatInput({
  onSend,
  placeholder = "Ask anything about this repository...",
  disabled = false,
  repositoryId,
}: ChatInputProps) {
  const [value, setValue] = useState("");
  const [activePopover, setActivePopover] = useState<"context" | "files" | "symbols" | null>(null);
  const [repoFiles, setRepoFiles] = useState<RepoFile[]>([]);
  const [fileFilter, setFileFilter] = useState("");
  const [isLoadingFiles, setIsLoadingFiles] = useState(false);

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleOutsideClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setActivePopover(null);
      }
    };
    const handleEscape = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        setActivePopover(null);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  useEffect(() => {
    if (disabled) setActivePopover(null);
  }, [disabled]);

  const openFilesPopover = async () => {
    if (activePopover === "files") {
      setActivePopover(null);
      return;
    }
    setActivePopover("files");
    setFileFilter("");
    if (repositoryId && repoFiles.length === 0 && !isLoadingFiles) {
      setIsLoadingFiles(true);
      try {
        const files = await fetchApi(`/repositories/${repositoryId}/files`, { silent: true });
        if (Array.isArray(files)) {
          setRepoFiles(files);
        }
      } catch {
        // Ignore gracefully
      } finally {
        setIsLoadingFiles(false);
      }
    }
  };

  const insertText = (snippet: string) => {
    setValue((prev) => {
      const needsSpace = prev.length > 0 && !prev.endsWith(" ") && !prev.endsWith("\n");
      return prev + (needsSpace ? " " : "") + snippet;
    });
    setActivePopover(null);
    setTimeout(() => {
      textareaRef.current?.focus();
    }, 0);
  };

  const handleSend = () => {
    if (!value.trim() || disabled) return;
    onSend(value.trim());
    setValue("");
    setActivePopover(null);
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInput = () => {
    const ta = textareaRef.current;
    if (ta) {
      ta.style.height = "auto";
      ta.style.height = Math.min(ta.scrollHeight, 120) + "px";
    }
  };

  const filteredFiles = repoFiles
    .filter((f) => !fileFilter.trim() || f.path.toLowerCase().includes(fileFilter.toLowerCase()))
    .slice(0, 20);

  return (
    <div className={cn("relative", disabled && "opacity-60 [&_button]:cursor-not-allowed [&_textarea]:cursor-not-allowed")} ref={containerRef}>
      {/* Interactive Popover */}
      {!disabled && activePopover && (
        <div className="absolute bottom-full left-0 mb-2 w-full max-w-md bg-[var(--modal-bg)] border border-[var(--border)] rounded-[12px] shadow-2xl z-30 overflow-hidden">
          {activePopover === "context" && (
            <div className="p-2">
              <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-widest text-[var(--muted-text)]">
                Add Prompt Context
              </div>
              {CONTEXT_SNIPPETS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => insertText(item.text)}
                  className="w-full text-left px-3 py-2 rounded-[8px] text-[13px] text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-colors flex items-center justify-between"
                >
                  <span>{item.label}</span>
                  <span className="text-[11px] text-[var(--muted-text)]">Insert</span>
                </button>
              ))}
            </div>
          )}

          {activePopover === "files" && (
            <div className="p-2">
              <input
                type="text"
                value={fileFilter}
                onChange={(e) => setFileFilter(e.target.value)}
                placeholder="Filter repository files..."
                autoFocus
                className="w-full mb-2 px-3 py-1.5 rounded-[8px] bg-[var(--background)] border border-[var(--border)] text-[12px] text-[var(--primary-text)] placeholder:text-[var(--muted-text)] focus:outline-none focus:border-[var(--input-focus-border)]"
              />
              <div className="max-h-48 overflow-y-auto space-y-0.5">
                {isLoadingFiles ? (
                  <p className="text-[12px] text-[var(--muted-text)] px-3 py-3">Loading files...</p>
                ) : filteredFiles.length === 0 ? (
                  <p className="text-[12px] text-[var(--muted-text)] px-3 py-3">
                    {repositoryId ? "No matching files found." : "Select a repository to reference files."}
                  </p>
                ) : (
                  filteredFiles.map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => insertText(`@${f.path} `)}
                      className="w-full text-left px-3 py-1.5 rounded-[6px] text-[12px] font-mono text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-colors flex items-center gap-2 truncate"
                    >
                      <FileCode size={13} className="text-[var(--secondary-text)] flex-shrink-0" />
                      <span className="truncate">{f.path}</span>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}

          {activePopover === "symbols" && (
            <div className="p-2">
              <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-widest text-[var(--muted-text)]">
                Reference Symbol Type
              </div>
              <div className="flex flex-wrap gap-1.5 p-2">
                {SYMBOL_PROMPTS.map((sym) => (
                  <button
                    key={sym.label}
                    type="button"
                    onClick={() => insertText(sym.text)}
                    className="px-2.5 py-1 rounded-[6px] bg-[var(--surface)] border border-[var(--border)] hover:border-[var(--border-hover)] text-[12px] font-mono text-[var(--primary-text)] transition-colors"
                  >
                    {sym.label}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      <div
        className={cn(
          "flex flex-col rounded-[12px] bg-[var(--surface)] border transition-colors",
          value ? "border-[var(--border-hover)]" : "border-[var(--border)]",
          "focus-within:border-[var(--input-focus-border)]"
        )}
      >
        {/* Textarea */}
        <textarea
          ref={textareaRef}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={handleKeyDown}
          onInput={handleInput}
          placeholder={placeholder}
          disabled={disabled}
          rows={1}
          className="w-full bg-transparent px-4 pt-3.5 pb-2 text-[14px] text-[var(--primary-text)] placeholder:text-[var(--muted-text)] resize-none focus:outline-none leading-relaxed"
        />

        {/* Bottom bar */}
        <div className="flex items-center justify-between px-3 pb-2.5 pt-1">
          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={disabled}
              onClick={() => setActivePopover((prev) => (prev === "context" ? null : "context"))}
              className={cn(
                "flex items-center gap-1.5 px-2.5 py-1 rounded-[6px] text-[12px] transition-all",
                activePopover === "context"
                  ? "bg-[var(--surface-hover)] text-[var(--primary-text)]"
                  : "text-[var(--muted-text)] hover:text-[var(--secondary-text)] hover:bg-[var(--surface-hover)]"
              )}
            >
              <Plus size={12} />
              Add Context
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={openFilesPopover}
              className={cn(
                "flex items-center gap-1 px-2.5 py-1 rounded-[6px] text-[12px] transition-all",
                activePopover === "files"
                  ? "bg-[var(--surface-hover)] text-[var(--primary-text)]"
                  : "text-[var(--muted-text)] hover:text-[var(--secondary-text)] hover:bg-[var(--surface-hover)]"
              )}
            >
              <AtSign size={12} />
              Files
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => setActivePopover((prev) => (prev === "symbols" ? null : "symbols"))}
              className={cn(
                "flex items-center gap-1 px-2.5 py-1 rounded-[6px] text-[12px] transition-all",
                activePopover === "symbols"
                  ? "bg-[var(--surface-hover)] text-[var(--primary-text)]"
                  : "text-[var(--muted-text)] hover:text-[var(--secondary-text)] hover:bg-[var(--surface-hover)]"
              )}
            >
              <Hash size={12} />
              Symbols
            </button>
          </div>

          {/* Send button */}
          <button
            type="button"
            onClick={handleSend}
            disabled={!value.trim() || disabled}
            aria-label="Send message"
            className={cn(
              "w-7 h-7 rounded-[7px] flex items-center justify-center transition-all",
              value.trim() && !disabled
                ? "bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] hover:bg-[var(--btn-primary-hover)] cursor-pointer"
                : "bg-[var(--surface-hover)] text-[var(--muted-text)] cursor-not-allowed"
            )}
          >
            <ArrowUp size={14} />
          </button>
        </div>
      </div>
    </div>
  );
}
