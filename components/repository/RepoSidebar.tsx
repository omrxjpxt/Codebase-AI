"use client";

import Link from "next/link";
import { useState } from "react";
import { MessageSquare, FolderOpen, GitBranch, Edit2, Plus, X, ArrowLeft } from "lucide-react";
import { Repository, ChatSession } from "@/lib/api";
import { cn } from "@/lib/utils";

interface RepoSidebarProps {
  repo: Repository;
  chatSessions: ChatSession[];
  activeSessionId: string | null;
  activeTab: string;
  onSelectTab: (tab: string) => void;
  onSelectSession: (id: string) => void;
  onNewSession: () => void;
  newSessionDisabled?: boolean;
  onRenameSession: (id: string, newTitle: string) => void;
  onDeleteSession: (id: string) => void;
}

const navItems = [
  { icon: MessageSquare, label: "AI Chat", key: "chat" },
  { icon: FolderOpen, label: "Explorer", key: "files" },
  { icon: GitBranch, label: "Overview", key: "overview" },
];

export default function RepoSidebar({
  repo,
  chatSessions,
  activeSessionId,
  activeTab,
  onSelectTab,
  onSelectSession,
  onNewSession,
  newSessionDisabled,
  onRenameSession,
  onDeleteSession,
}: RepoSidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");

  const subtitle = repo.commit_sha
    ? `commit ${repo.commit_sha.slice(0, 7)}`
    : repo.github_url
    ? "github snapshot"
    : "uploaded snapshot";

  return (
    <aside className="w-[210px] flex-shrink-0 h-full bg-[var(--sidebar-bg)] border-r border-[var(--sidebar-border)] flex flex-col overflow-hidden">
      {/* Repo name / snapshot */}
      <div className="px-4 py-4 border-b border-[var(--sidebar-border)] flex-shrink-0">
        <Link
          href="/dashboard"
          className="inline-flex items-center gap-1.5 text-[11px] text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors mb-2.5"
        >
          <ArrowLeft size={11} />
          Dashboard
        </Link>
        <div className="flex items-center gap-2 mb-0.5">
          <div className="w-5 h-5 rounded-[4px] bg-[var(--sidebar-logo-bg)] border border-[var(--sidebar-border)] flex items-center justify-center flex-shrink-0">
            <svg width="9" height="9" viewBox="0 0 14 14" fill="none" aria-hidden="true">
              <rect x="1" y="1" width="5" height="5" rx="1" fill="var(--sidebar-logo-fill)" />
              <rect x="8" y="1" width="5" height="5" rx="1" fill="var(--sidebar-logo-fill)" />
              <rect x="1" y="8" width="5" height="5" rx="1" fill="var(--sidebar-logo-fill)" />
              <rect x="8" y="8" width="5" height="5" rx="1" fill="var(--sidebar-logo-fill)" />
            </svg>
          </div>
          <span className="text-[13px] font-medium text-[var(--primary-text)] truncate leading-tight" title={repo.name}>
            {repo.name}
          </span>
        </div>
        <p className="text-[11px] text-[var(--muted-text)] pl-7 truncate font-mono">{subtitle}</p>
      </div>

      {/* Nav */}
      <nav className="px-2 py-3 space-y-0.5 flex-shrink-0" aria-label="Workspace Tabs">
        {navItems.map(({ icon: Icon, label, key }) => {
          const isActive = key === activeTab;
          return (
            <button
              type="button"
              key={key}
              onClick={() => onSelectTab(key)}
              className={cn(
                "w-full flex items-center gap-2.5 px-2.5 py-2 rounded-[8px] text-[13px] transition-all text-left",
                isActive
                  ? "bg-[var(--sidebar-active)] text-[var(--sidebar-icon-active)] font-medium"
                  : "text-[var(--sidebar-icon)] hover:text-[var(--sidebar-icon-hover)] hover:bg-[var(--sidebar-hover)]"
              )}
            >
              <Icon
                size={15}
                className={isActive ? "text-[var(--sidebar-icon-active)]" : "text-[var(--sidebar-icon)]"}
              />
              {label}
            </button>
          );
        })}
      </nav>

      {/* Recent Chats (scroll-contained) */}
      <div className="flex-1 min-h-0 flex flex-col px-3 pb-3 pt-2 border-t border-[var(--sidebar-border)]">
        <div className="flex items-center justify-between px-1 mb-2 flex-shrink-0">
          <p className="text-[10px] uppercase tracking-widest text-[var(--muted-text)] font-medium">
            Recent Chats
          </p>
          <button
            type="button"
            onClick={onNewSession}
            disabled={newSessionDisabled}
            aria-label="New chat session"
            title={newSessionDisabled ? "New chat unavailable" : "New Chat"}
            className="disabled:opacity-40 disabled:cursor-not-allowed p-1 rounded text-[var(--muted-text)] hover:text-[var(--primary-text)] hover:bg-[var(--sidebar-hover)] transition-colors"
          >
            <Plus size={14} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto space-y-1 pr-0.5">
          {chatSessions.length === 0 ? (
            <p className="text-[12px] text-[var(--muted-text)] italic px-1">No recent chats.</p>
          ) : (
            chatSessions.map((session) => (
              <div
                key={session.id}
                className={cn(
                  "group flex items-center justify-between px-2.5 py-1.5 rounded-[6px] text-[12px] cursor-pointer transition-colors",
                  activeSessionId === session.id
                    ? "bg-[var(--sidebar-active)] text-[var(--sidebar-icon-active)] border border-[var(--sidebar-border)]"
                    : "text-[var(--sidebar-icon)] hover:bg-[var(--sidebar-hover)] hover:text-[var(--sidebar-icon-hover)] border border-transparent"
                )}
                onClick={() => {
                  onSelectTab("chat");
                  onSelectSession(session.id);
                }}
              >
                {editingId === session.id ? (
                  <input
                    type="text"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    onBlur={() => {
                      if (editTitle.trim() && editTitle.trim() !== session.title) {
                        onRenameSession(session.id, editTitle.trim());
                      }
                      setEditingId(null);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        if (editTitle.trim() && editTitle.trim() !== session.title) {
                          onRenameSession(session.id, editTitle.trim());
                        }
                        setEditingId(null);
                      }
                      if (e.key === "Escape") setEditingId(null);
                    }}
                    aria-label="Rename chat session"
                    className="bg-transparent border-none outline-none w-full text-[var(--primary-text)]"
                    autoFocus
                    onClick={(e) => e.stopPropagation()}
                  />
                ) : (
                  <span className="truncate flex-1">{session.title}</span>
                )}

                {!editingId && (
                  <div className="flex items-center gap-1 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 transition-opacity flex-shrink-0 ml-1">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setEditTitle(session.title);
                        setEditingId(session.id);
                      }}
                      aria-label="Rename chat"
                      title="Rename chat"
                      className="p-0.5 text-[var(--muted-text)] hover:text-[var(--primary-text)]"
                    >
                      <Edit2 size={12} />
                    </button>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteSession(session.id);
                      }}
                      aria-label="Delete chat"
                      title="Delete chat"
                      className="p-0.5 text-[var(--muted-text)] hover:text-red-500"
                    >
                      <X size={12} />
                    </button>
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      </div>
    </aside>
  );
}
