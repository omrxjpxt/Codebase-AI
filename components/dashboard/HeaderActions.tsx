"use client";

import { useState, useRef, useEffect } from "react";
import { Bell, HelpCircle, Book, Keyboard, LifeBuoy, AlertTriangle, CheckCircle2, Info } from "lucide-react";
import Link from "next/link";
import KeyboardShortcutsModal from "./KeyboardShortcutsModal";
import { Repository } from "@/lib/api";

interface HeaderActionsProps {
  repositories?: Repository[];
}

export default function HeaderActions({ repositories = [] }: HeaderActionsProps) {
  const [showNotifications, setShowNotifications] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [showShortcuts, setShowShortcuts] = useState(false);

  const notifRef = useRef<HTMLDivElement>(null);
  const helpRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (notifRef.current && !notifRef.current.contains(event.target as Node)) {
        setShowNotifications(false);
      }
      if (helpRef.current && !helpRef.current.contains(event.target as Node)) {
        setShowHelp(false);
      }
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setShowNotifications(false);
        setShowHelp(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  const notifications = repositories
    .filter((r) => ["failed", "partially_indexed", "ingested", "indexing"].includes(r.status))
    .slice(0, 5)
    .map((r) => ({
      id: r.id,
      name: r.name,
      status: r.status,
      message:
        r.status === "failed"
          ? r.error_message || "Indexing failed."
          : r.status === "partially_indexed"
          ? `${r.indexed_chunk_count || 0}/${r.chunk_count || 0} chunks embedded.`
          : r.status === "ingested"
          ? "Static analysis ready; embeddings paused."
          : "Indexing in progress...",
    }));

  return (
    <div className="flex items-center gap-2 ml-auto relative">
      {/* Notifications */}
      <div className="relative" ref={notifRef}>
        <button
          type="button"
          onClick={() => {
            setShowNotifications(!showNotifications);
            setShowHelp(false);
          }}
          aria-expanded={showNotifications}
          className={`relative w-8 h-8 rounded-[8px] flex items-center justify-center transition-all ${
            showNotifications
              ? "text-[var(--primary-text)] bg-[var(--surface-hover)] border border-[var(--border)]"
              : "text-[var(--muted-text)] hover:text-[var(--secondary-text)] hover:bg-[var(--surface)] border border-transparent"
          }`}
          aria-label="Notifications"
        >
          <Bell size={16} />
          {notifications.length > 0 && (
            <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full bg-amber-500" />
          )}
        </button>

        {showNotifications && (
          <div className="absolute right-0 top-full mt-2 w-80 bg-[var(--modal-bg)] border border-[var(--border)] rounded-[10px] shadow-2xl z-50 overflow-hidden">
            <div className="p-3 border-b border-[var(--border)] flex items-center justify-between">
              <h3 className="text-[13px] font-semibold text-[var(--primary-text)]">Notifications</h3>
              {notifications.length > 0 && (
                <span className="text-[11px] text-[var(--muted-text)]">{notifications.length}</span>
              )}
            </div>
            {notifications.length === 0 ? (
              <div className="p-8 flex flex-col items-center justify-center text-center">
                <CheckCircle2 size={22} className="text-emerald-500 mb-2" />
                <p className="text-[13px] text-[var(--secondary-text)] font-medium">All caught up</p>
                <p className="text-[12px] text-[var(--muted-text)] mt-1">
                  Repository indexing alerts and status updates will appear here.
                </p>
              </div>
            ) : (
              <div className="max-h-72 overflow-y-auto divide-y divide-[var(--border)]">
                {notifications.map((n) => (
                  <Link
                    key={n.id}
                    href={`/repository/${n.id}`}
                    onClick={() => setShowNotifications(false)}
                    className="flex items-start gap-2.5 p-3 hover:bg-[var(--surface-hover)] transition-colors"
                  >
                    {n.status === "failed" ? (
                      <AlertTriangle size={15} className="text-red-500 mt-0.5 flex-shrink-0" />
                    ) : (
                      <Info size={15} className="text-amber-500 mt-0.5 flex-shrink-0" />
                    )}
                    <div className="min-w-0">
                      <p className="text-[12px] font-medium text-[var(--primary-text)] truncate">{n.name}</p>
                      <p className="text-[11px] text-[var(--secondary-text)] line-clamp-2 mt-0.5">{n.message}</p>
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Help */}
      <div className="relative" ref={helpRef}>
        <button
          type="button"
          onClick={() => {
            setShowHelp(!showHelp);
            setShowNotifications(false);
          }}
          aria-expanded={showHelp}
          className={`w-8 h-8 rounded-[8px] flex items-center justify-center transition-all ${
            showHelp
              ? "text-[var(--primary-text)] bg-[var(--surface-hover)] border border-[var(--border)]"
              : "text-[var(--muted-text)] hover:text-[var(--secondary-text)] hover:bg-[var(--surface)] border border-transparent"
          }`}
          aria-label="Help & Resources"
        >
          <HelpCircle size={16} />
        </button>

        {showHelp && (
          <div className="absolute right-0 top-full mt-2 w-56 bg-[var(--modal-bg)] border border-[var(--border)] rounded-[10px] shadow-2xl z-50 p-1">
            <Link
              href="/docs"
              onClick={() => setShowHelp(false)}
              className="flex items-center gap-2.5 px-3 py-2 text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] rounded-[6px] transition-colors"
            >
              <Book size={14} />
              Documentation
            </Link>
            <button
              type="button"
              onClick={() => {
                setShowHelp(false);
                setShowShortcuts(true);
              }}
              className="flex items-center gap-2.5 px-3 py-2 text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] rounded-[6px] transition-colors w-full text-left"
            >
              <Keyboard size={14} />
              Keyboard Shortcuts
            </button>
            <div className="h-px bg-[var(--border)] my-1 mx-2" />
            <a
              href="mailto:support@codebase-ai.dev"
              onClick={() => setShowHelp(false)}
              className="flex items-center gap-2.5 px-3 py-2 text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] rounded-[6px] transition-colors"
            >
              <LifeBuoy size={14} />
              Support
            </a>
          </div>
        )}
      </div>

      <KeyboardShortcutsModal isOpen={showShortcuts} onClose={() => setShowShortcuts(false)} />
    </div>
  );
}
