"use client";

import { useEffect, useState, useRef } from "react";
import AppSidebar from "@/components/layout/AppSidebar";
import {
  ChatSessionWithRepo,
  getAllChatSessions,
  deleteChatSession,
  updateChatSession,
} from "@/lib/api";
import { MessageSquare, Folder, Trash2, ArrowRight, Loader2, Search, Edit2, Check, X } from "lucide-react";
import { toast } from "sonner";
import Link from "next/link";
import ConfirmDialog from "@/components/ui/confirm-dialog";

export default function ChatsPage() {
  const [sessions, setSessions] = useState<ChatSessionWithRepo[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [sessionToDelete, setSessionToDelete] = useState<string | null>(null);
  const isSavingRenameRef = useRef(false);

  const loadData = async () => {
    try {
      const data = await getAllChatSessions();
      setSessions(data);
    } catch {
      toast.error("Failed to load chat sessions.");
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleConfirmDelete = async () => {
    if (!sessionToDelete) return;
    try {
      await deleteChatSession(sessionToDelete);
      toast.success("Chat deleted.");
      setSessions((prev) => prev.filter((s) => s.id !== sessionToDelete));
      setSessionToDelete(null);
    } catch (e: any) {
      toast.error(e.message || "Failed to delete chat.");
    }
  };

  const commitRename = async (id: string, newTitle: string) => {
    if (isSavingRenameRef.current) return;
    const trimmed = newTitle.trim();
    if (!trimmed) {
      setEditingId(null);
      return;
    }
    const current = sessions.find((s) => s.id === id);
    if (current && current.title === trimmed) {
      setEditingId(null);
      return;
    }
    isSavingRenameRef.current = true;
    try {
      const updated = await updateChatSession(id, trimmed);
      setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, title: updated.title } : s)));
      setEditingId(null);
      toast.success("Chat renamed.");
    } catch (e: any) {
      toast.error(e.message || "Failed to rename chat.");
      setEditingId(null);
    } finally {
      isSavingRenameRef.current = false;
    }
  };

  const filteredSessions = sessions.filter(
    (s) =>
      s.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      s.repository_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      (s.last_message_preview &&
        s.last_message_preview.toLowerCase().includes(searchQuery.toLowerCase()))
  );

  return (
    <div className="flex h-screen bg-[var(--background)] overflow-hidden">
      <AppSidebar />
      <div className="flex-1 flex flex-col ml-14 overflow-hidden">
        <header className="flex flex-wrap items-center justify-between gap-3 px-4 sm:px-8 min-h-16 py-2 border-b border-[var(--border)] bg-[var(--background)] flex-shrink-0">
          <h1 className="text-[16px] font-semibold text-[var(--primary-text)] flex items-center gap-2">
            <MessageSquare size={18} className="text-[var(--secondary-text)]" />
            All Chats
          </h1>
          <div className="relative w-full sm:w-64">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-text)]" />
            <input
              type="text"
              placeholder="Search chats..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full bg-[var(--surface)] border border-[var(--border)] rounded-lg py-1.5 pl-9 pr-3 text-[13px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
            />
          </div>
        </header>

        <main className="flex-1 overflow-y-auto px-4 sm:px-8 py-8">
          <div className="max-w-4xl mx-auto space-y-4">
            {isLoading ? (
              <div className="flex justify-center py-10">
                <Loader2 className="animate-spin text-[var(--muted-text)]" size={24} />
              </div>
            ) : filteredSessions.length === 0 ? (
              <div className="text-center py-20 text-[var(--secondary-text)] text-[14px]">
                {searchQuery ? "No chats match your search." : "No chat sessions found."}
              </div>
            ) : (
              filteredSessions.map((session) => {
                const isEditing = editingId === session.id;
                return (
                  <div
                    key={session.id}
                    className="bg-[var(--surface)] border border-[var(--border)] rounded-xl p-5 hover:border-[var(--border-hover)] transition-colors group"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 mb-2">
                          <Folder size={14} className="text-blue-500 dark:text-blue-400" />
                          <span className="text-[12px] font-medium text-[var(--secondary-text)]">
                            {session.repository_name}
                          </span>
                          <span className="text-[var(--placeholder-text)] text-[12px]">•</span>
                          <span className="text-[12px] text-[var(--muted-text)]">
                            {new Date(session.created_at).toLocaleDateString()}
                          </span>
                        </div>

                        {isEditing ? (
                          <div className="flex items-center gap-2 mb-2">
                            <input
                              type="text"
                              value={editTitle}
                              onChange={(e) => setEditTitle(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") {
                                  e.preventDefault();
                                  commitRename(session.id, editTitle);
                                }
                                if (e.key === "Escape") {
                                  e.preventDefault();
                                  setEditingId(null);
                                }
                              }}
                              aria-label="Rename chat title"
                              className="bg-[var(--background)] border border-[var(--border-hover)] rounded-md px-2.5 py-1 outline-none text-[var(--primary-text)] text-[14px] font-medium flex-1"
                              autoFocus
                            />
                            <button
                              type="button"
                              onClick={() => commitRename(session.id, editTitle)}
                              aria-label="Save chat name"
                              className="p-1.5 rounded-md bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/25 transition-colors"
                            >
                              <Check size={14} />
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingId(null)}
                              aria-label="Cancel rename"
                              className="p-1.5 rounded-md bg-[var(--surface-hover)] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                            >
                              <X size={14} />
                            </button>
                          </div>
                        ) : (
                          <Link
                            href={`/repository/${session.repository_id}?chat=${session.id}`}
                            className="block group/link"
                          >
                            <h3 className="text-[15px] font-medium text-[var(--primary-text)] group-hover/link:underline truncate mb-2">
                              {session.title}
                            </h3>
                            <p className="text-[13px] text-[var(--secondary-text)] line-clamp-2 leading-relaxed">
                              {session.last_message_preview || <span className="italic">Empty chat</span>}
                            </p>
                          </Link>
                        )}
                      </div>

                      <div className="flex items-center gap-1 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 focus-within:opacity-100 transition-opacity flex-shrink-0">
                        {!isEditing && (
                          <button
                            type="button"
                            onClick={() => {
                              setEditTitle(session.title);
                              setEditingId(session.id);
                            }}
                            aria-label="Rename chat"
                            className="w-8 h-8 flex items-center justify-center rounded-lg text-[var(--muted-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-colors"
                            title="Rename Chat"
                          >
                            <Edit2 size={14} />
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setSessionToDelete(session.id)}
                          aria-label="Delete chat"
                          className="w-8 h-8 flex items-center justify-center rounded-lg text-[var(--muted-text)] hover:text-red-500 hover:bg-red-500/10 transition-colors"
                          title="Delete Chat"
                        >
                          <Trash2 size={14} />
                        </button>
                        <Link
                          href={`/repository/${session.repository_id}?chat=${session.id}`}
                          aria-label="Open chat"
                          className="w-8 h-8 flex items-center justify-center rounded-lg text-[var(--muted-text)] hover:text-[var(--primary-text)] transition-colors"
                        >
                          <ArrowRight size={16} />
                        </Link>
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </main>
      </div>

      <ConfirmDialog
        isOpen={sessionToDelete !== null}
        onClose={() => setSessionToDelete(null)}
        onConfirm={handleConfirmDelete}
        title="Delete chat session?"
        description="Are you sure you want to delete this chat session? This action cannot be undone."
        confirmText="Delete Chat"
        icon="trash"
        isDestructive={true}
      />
    </div>
  );
}
