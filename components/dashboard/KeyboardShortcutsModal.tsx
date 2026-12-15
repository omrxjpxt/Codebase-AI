"use client";

import { useEffect } from "react";
import { X } from "lucide-react";

interface KeyboardShortcutsModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export default function KeyboardShortcutsModal({ isOpen, onClose }: KeyboardShortcutsModalProps) {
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

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--modal-overlay)] backdrop-blur-sm p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="shortcuts-modal-title"
    >
      <div
        className="bg-[var(--modal-bg)] border border-[var(--border)] rounded-[14px] w-full max-w-[400px] shadow-2xl flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-4 border-b border-[var(--border)] flex items-center justify-between">
          <h2 id="shortcuts-modal-title" className="text-[16px] font-semibold text-[var(--primary-text)]">
            Keyboard Shortcuts
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Keyboard Shortcuts"
            className="text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors"
          >
            <X size={16} />
          </button>
        </div>

        <div className="p-4 space-y-4">
          <div className="flex items-center justify-between">
            <span className="text-[13px] text-[var(--secondary-text)]">Global Search</span>
            <div className="flex items-center gap-1">
              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[11px] text-[var(--primary-text)] font-mono">
                ⌘
              </kbd>
              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[11px] text-[var(--primary-text)] font-mono">
                K
              </kbd>
            </div>
          </div>

          <div className="flex items-center justify-between">
            <span className="text-[13px] text-[var(--secondary-text)]">Close Modal</span>
            <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[11px] text-[var(--primary-text)] font-mono">
              Esc
            </kbd>
          </div>

          <div className="flex items-center justify-between">
            <span className="text-[13px] text-[var(--secondary-text)]">Navigate Search Results</span>
            <div className="flex items-center gap-1">
              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[11px] text-[var(--primary-text)] font-mono">
                ↑
              </kbd>
              <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[11px] text-[var(--primary-text)] font-mono">
                ↓
              </kbd>
            </div>
          </div>

          <div className="flex items-center justify-between">
            <span className="text-[13px] text-[var(--secondary-text)]">Open Selected Result</span>
            <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[11px] text-[var(--primary-text)] font-mono">
              ↵
            </kbd>
          </div>
        </div>

        <div className="p-4 bg-[var(--surface)] border-t border-[var(--border)] rounded-b-[14px]">
          <button
            type="button"
            onClick={onClose}
            className="w-full py-2 bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] rounded-[8px] text-[13px] font-semibold hover:bg-[var(--btn-primary-hover)] transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
