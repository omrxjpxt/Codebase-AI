"use client";

import { useEffect, useState, ReactNode } from "react";
import { Command } from "cmdk";
import { usePathname, useRouter } from "next/navigation";
import { Search, Folder, Settings, ArrowRight, FolderOpen, MessageSquare, X } from "lucide-react";
import { fetchApi, isPublicAuthRoute } from "@/lib/api";

export default function GlobalSearch({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [repos, setRepos] = useState<any[]>([]);
  const router = useRouter();
  const pathname = usePathname() || "/";

  // GlobalSearch yields on public/auth routes and on /dashboard (where SearchModal handles Cmd+K)
  const isDisabledOnRoute =
    isPublicAuthRoute(pathname) || pathname === "/dashboard";

  // Toggle the menu when Cmd+K / Ctrl+K is pressed
  useEffect(() => {
    if (isDisabledOnRoute) {
      setOpen(false);
      return;
    }

    const down = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((prev) => !prev);
      }
    };

    document.addEventListener("keydown", down);
    return () => document.removeEventListener("keydown", down);
  }, [isDisabledOnRoute]);

  // Fetch repos when opened on an eligible authenticated route
  useEffect(() => {
    if (open && !isDisabledOnRoute && repos.length === 0) {
      fetchApi("/repositories", { silent: true })
        .then((data) => {
          if (Array.isArray(data)) setRepos(data);
        })
        .catch(() => {});
    }
  }, [open, isDisabledOnRoute, repos.length]);

  return (
    <>
      {children}
      {!isDisabledOnRoute && (
        <Command.Dialog
          open={open}
          onOpenChange={setOpen}
          label="Global Command Menu"
          overlayClassName="fixed inset-0 z-50 bg-[var(--modal-overlay)] backdrop-blur-sm"
          contentClassName="fixed left-1/2 top-[15vh] z-50 w-[calc(100%-2rem)] max-w-[600px] max-h-[75vh] -translate-x-1/2 bg-[var(--modal-bg)] border border-[var(--border)] rounded-[14px] shadow-2xl overflow-hidden flex flex-col outline-none cmdk-content"
          className="flex flex-col w-full min-h-0 bg-[var(--modal-bg)] text-[var(--primary-text)]"
        >
          <div className="flex items-center px-4 border-b border-[var(--border)]">
            <Search size={16} className="text-[var(--secondary-text)] mr-3 flex-shrink-0" />
            <Command.Input
              placeholder="Jump to repository, files, chats, or settings..."
              className="flex-1 bg-transparent py-4 outline-none text-[var(--primary-text)] placeholder:text-[var(--muted-text)] text-[15px]"
            />
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Close Search"
              className="p-1 rounded-[6px] text-[var(--muted-text)] hover:text-[var(--primary-text)] hover:bg-[var(--border)] transition-colors"
            >
              <X size={16} />
            </button>
          </div>
          <Command.List className="flex-1 min-h-0 max-h-[320px] overflow-y-auto p-2 cmdk-list">
            <Command.Empty className="py-6 text-center text-[13px] text-[var(--secondary-text)]">
              No results found.
            </Command.Empty>

            {repos.length > 0 && (
              <Command.Group
                heading="Repositories"
                className="text-[11px] text-[var(--muted-text)] font-medium px-2 py-1.5 uppercase tracking-wider"
              >
                {repos.map((repo) => (
                  <Command.Item
                    key={repo.id}
                    value={`${repo.name} ${repo.id}`}
                    onSelect={() => {
                      setOpen(false);
                      router.push(`/repository/${repo.id}`);
                    }}
                    className="flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer text-[14px] text-[var(--primary-text)] aria-selected:bg-[var(--surface-hover)] aria-selected:text-[var(--primary-text)] transition-colors"
                  >
                    <Folder size={16} className="text-blue-500 dark:text-blue-400" />
                    <span className="flex-1 truncate">{repo.name}</span>
                    <ArrowRight size={14} className="text-[var(--muted-text)]" />
                  </Command.Item>
                ))}
              </Command.Group>
            )}

            <Command.Separator className="h-px bg-[var(--border)] my-1" />

            <Command.Group
              heading="Quick Links"
              className="text-[11px] text-[var(--muted-text)] font-medium px-2 py-1.5 uppercase tracking-wider"
            >
              <Command.Item
                value="Dashboard"
                onSelect={() => {
                  setOpen(false);
                  router.push("/dashboard");
                }}
                className="flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer text-[14px] text-[var(--primary-text)] aria-selected:bg-[var(--surface-hover)] aria-selected:text-[var(--primary-text)] transition-colors"
              >
                <Folder size={16} className="text-[var(--secondary-text)]" />
                <span>Dashboard</span>
              </Command.Item>
              <Command.Item
                value="File Explorer"
                onSelect={() => {
                  setOpen(false);
                  router.push("/dashboard/files");
                }}
                className="flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer text-[14px] text-[var(--primary-text)] aria-selected:bg-[var(--surface-hover)] aria-selected:text-[var(--primary-text)] transition-colors"
              >
                <FolderOpen size={16} className="text-[var(--secondary-text)]" />
                <span>File Explorer</span>
              </Command.Item>
              <Command.Item
                value="All Chats"
                onSelect={() => {
                  setOpen(false);
                  router.push("/dashboard/chats");
                }}
                className="flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer text-[14px] text-[var(--primary-text)] aria-selected:bg-[var(--surface-hover)] aria-selected:text-[var(--primary-text)] transition-colors"
              >
                <MessageSquare size={16} className="text-[var(--secondary-text)]" />
                <span>All Chats</span>
              </Command.Item>
              <Command.Item
                value="Settings"
                onSelect={() => {
                  setOpen(false);
                  router.push("/settings");
                }}
                className="flex items-center gap-3 px-3 py-2.5 rounded-lg cursor-pointer text-[14px] text-[var(--primary-text)] aria-selected:bg-[var(--surface-hover)] aria-selected:text-[var(--primary-text)] transition-colors"
              >
                <Settings size={16} className="text-[var(--secondary-text)]" />
                <span>Settings</span>
              </Command.Item>
            </Command.Group>
          </Command.List>
          <div className="px-4 py-2.5 border-t border-[var(--border)] flex items-center justify-between text-[11px] text-[var(--muted-text)] bg-[var(--background)]">
            <div className="flex items-center gap-3">
              <span>
                <kbd className="px-1 py-0.5 rounded bg-[var(--surface-hover)] border border-[var(--border)]">↑</kbd>{" "}
                <kbd className="px-1 py-0.5 rounded bg-[var(--surface-hover)] border border-[var(--border)]">↓</kbd> to navigate
              </span>
              <span>
                <kbd className="px-1 py-0.5 rounded bg-[var(--surface-hover)] border border-[var(--border)]">↵</kbd> to select
              </span>
            </div>
            <div>esc to close</div>
          </div>
        </Command.Dialog>
      )}

      <style jsx global>{`
        [cmdk-dialog],
        [cmdk-dialog]:focus-visible {
          outline: none;
        }
        [cmdk-input]:focus-visible {
          outline: none;
        }
        [cmdk-list] {
          outline: none;
        }
        [cmdk-group-heading] {
          padding: 8px 12px 4px;
          color: var(--muted-text);
          font-size: 11px;
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }
        [cmdk-item][aria-selected="true"] {
          background: var(--surface-hover);
          color: var(--primary-text);
        }
      `}</style>
    </>
  );
}
