"use client";

import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { Search, Command, X, Folder, MessageSquare, Loader2, FileCode, AlignLeft } from "lucide-react";
import { useRouter } from "next/navigation";
import { globalSearch, SearchResults } from "@/lib/api";

interface FlatSearchItem {
  key: string;
  href: string;
}

export default function SearchModal() {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [results, setResults] = useState<SearchResults | null>(null);
  const [selectedIndex, setSelectedIndex] = useState(-1);

  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const itemRefs = useRef<Record<number, HTMLButtonElement | null>>({});

  const performSearch = useCallback(async (q: string) => {
    if (q.trim().length < 2) {
      setResults(null);
      setIsLoading(false);
      setSelectedIndex(-1);
      return;
    }

    setIsLoading(true);
    try {
      const data = await globalSearch(q);
      setResults(data);
      setSelectedIndex(0);
    } catch {
      setResults(null);
      setSelectedIndex(-1);
    } finally {
      setIsLoading(false);
    }
  }, []);

  // Build ordered flat items list for arrow/enter keyboard navigation
  const flatItems = useMemo<FlatSearchItem[]>(() => {
    if (!results) return [];
    const items: FlatSearchItem[] = [];
    for (const repo of results.repositories) {
      items.push({ key: `repo-${repo.id}`, href: `/repository/${repo.id}` });
    }
    for (const file of results.files) {
      items.push({
        key: `file-${file.id}`,
        href: `/repository/${file.repository_id}?tab=files&fileId=${encodeURIComponent(file.id)}&file=${encodeURIComponent(file.path)}`,
      });
    }
    for (const chunk of results.chunks) {
      items.push({
        key: `chunk-${chunk.id}`,
        href: `/repository/${chunk.repository_id}?file=${encodeURIComponent(chunk.path)}`,
      });
    }
    for (const chat of results.chats) {
      items.push({
        key: `chat-${chat.id}`,
        href: `/repository/${chat.repository_id}?chat=${chat.id}`,
      });
    }
    return items;
  }, [results]);

  const navigateToItem = useCallback(
    (href: string) => {
      setIsOpen(false);
      router.push(href);
    },
    [router]
  );

  // Handle keyboard shortcut (Cmd+K / Ctrl+K) and Escape / arrow navigation
  useEffect(() => {
    const previousOverflow = document.body.style.overflow;

    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setIsOpen((prev) => !prev);
        return;
      }

      if (!isOpen) return;

      if (e.key === "Escape") {
        e.preventDefault();
        setIsOpen(false);
        return;
      }

      if (flatItems.length > 0) {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          setSelectedIndex((prev) => {
            const next = prev < flatItems.length - 1 ? prev + 1 : 0;
            itemRefs.current[next]?.scrollIntoView({ block: "nearest" });
            return next;
          });
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          setSelectedIndex((prev) => {
            const next = prev > 0 ? prev - 1 : flatItems.length - 1;
            itemRefs.current[next]?.scrollIntoView({ block: "nearest" });
            return next;
          });
        } else if (e.key === "Enter" && selectedIndex >= 0 && flatItems[selectedIndex]) {
          e.preventDefault();
          navigateToItem(flatItems[selectedIndex].href);
        }
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    if (isOpen) {
      document.body.style.overflow = "hidden";
    }

    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [isOpen, flatItems, selectedIndex, navigateToItem]);

  // Focus input on open
  useEffect(() => {
    if (!isOpen) return;
    const timer = setTimeout(() => inputRef.current?.focus(), 50);
    if (query.trim().length >= 2) {
      performSearch(query);
    }
    return () => clearTimeout(timer);
  }, [isOpen, query, performSearch]);

  useEffect(() => {
    return () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
    };
  }, []);

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value;
    setQuery(val);

    if (timeoutRef.current) clearTimeout(timeoutRef.current);

    if (val.trim().length >= 2) {
      setIsLoading(true);
      timeoutRef.current = setTimeout(() => performSearch(val), 250);
    } else {
      setResults(null);
      setIsLoading(false);
      setSelectedIndex(-1);
    }
  };

  const hasResults = flatItems.length > 0;
  let runningIdx = 0;

  return (
    <>
      {/* Trigger Button */}
      <div className="flex-1 max-w-lg">
        <button
          type="button"
          onClick={() => setIsOpen(true)}
          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-[8px] bg-[var(--surface)] border border-[var(--border)] hover:border-[var(--border-hover)] transition-colors text-left group"
        >
          <Search size={14} className="text-[var(--muted-text)]" />
          <span className="text-[13px] text-[var(--muted-text)] flex-1 truncate">
            Search repositories, files, functions, or chats...
          </span>
          <div className="flex items-center gap-1 flex-shrink-0">
            <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[10px] text-[var(--muted-text)] font-mono">
              ⌘
            </kbd>
            <kbd className="px-1.5 py-0.5 rounded-[4px] bg-[var(--surface-hover)] border border-[var(--border)] text-[10px] text-[var(--muted-text)] font-mono">
              K
            </kbd>
          </div>
        </button>
      </div>

      {/* Modal Overlay */}
      {isOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center pt-[10vh] bg-[var(--modal-overlay)] backdrop-blur-sm p-4"
          onClick={() => setIsOpen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Search Workspace"
        >
          {/* Modal Content */}
          <div
            className="bg-[var(--modal-bg)] border border-[var(--border)] rounded-[14px] w-full max-w-[600px] overflow-hidden shadow-2xl flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Search Input */}
            <div className="flex items-center gap-3 px-4 py-4 border-b border-[var(--border)]">
              <Search size={18} className="text-[var(--muted-text)]" />
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={handleInputChange}
                placeholder="Search repositories, files, code, or chats..."
                className="flex-1 bg-transparent border-none text-[15px] text-[var(--primary-text)] placeholder:text-[var(--muted-text)] focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setIsOpen(false)}
                aria-label="Close Search"
                className="p-1 rounded-[6px] text-[var(--muted-text)] hover:text-[var(--primary-text)] hover:bg-[var(--border)] transition-colors"
              >
                <X size={16} />
              </button>
            </div>

            {/* Results Area */}
            <div className="max-h-[60vh] overflow-y-auto p-2">
              {isLoading ? (
                <div className="flex flex-col items-center justify-center py-12 text-[var(--muted-text)]">
                  <Loader2 size={24} className="animate-spin mb-3" />
                  <p className="text-[13px]">Searching...</p>
                </div>
              ) : query.trim().length < 2 ? (
                <div className="flex flex-col items-center justify-center py-12 text-[var(--muted-text)]">
                  <Command size={32} className="mb-3 opacity-20" />
                  <p className="text-[13px]">Type at least 2 characters to search</p>
                </div>
              ) : !hasResults ? (
                <div className="flex flex-col items-center justify-center py-12 text-[var(--muted-text)]">
                  <Command size={32} className="mb-3 opacity-20" />
                  <p className="text-[13px]">No results found for &quot;{query}&quot;</p>
                </div>
              ) : (
                <div className="space-y-4 p-2">
                  {/* Repositories */}
                  {results && results.repositories.length > 0 && (
                    <div>
                      <div className="px-2 mb-2 text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest">
                        Repositories
                      </div>
                      <div className="flex flex-col gap-1">
                        {results.repositories.map((repo) => {
                          const idx = runningIdx++;
                          const href = `/repository/${repo.id}`;
                          return (
                            <button
                              type="button"
                              key={repo.id}
                              ref={(el) => {
                                itemRefs.current[idx] = el;
                              }}
                              onMouseEnter={() => setSelectedIndex(idx)}
                              onClick={() => navigateToItem(href)}
                              className={`flex items-center gap-3 w-full px-3 py-2.5 rounded-[8px] transition-colors text-left group ${
                                selectedIndex === idx
                                  ? "bg-[var(--surface-hover)] text-[var(--primary-text)]"
                                  : "hover:bg-[var(--surface-hover)]"
                              }`}
                            >
                              <Folder size={16} className="text-[var(--secondary-text)] group-hover:text-[var(--primary-text)]" />
                              <span className="text-[13px] text-[var(--primary-text)] font-medium flex-1 truncate">
                                {repo.name}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Files */}
                  {results && results.files.length > 0 && (
                    <div>
                      <div className="px-2 mb-2 text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest">
                        Files
                      </div>
                      <div className="flex flex-col gap-1">
                        {results.files.map((file) => {
                          const idx = runningIdx++;
                          const href = `/repository/${file.repository_id}?tab=files&fileId=${encodeURIComponent(file.id)}&file=${encodeURIComponent(file.path)}`;
                          return (
                            <button
                              type="button"
                              key={file.id}
                              ref={(el) => {
                                itemRefs.current[idx] = el;
                              }}
                              onMouseEnter={() => setSelectedIndex(idx)}
                              onClick={() => navigateToItem(href)}
                              className={`flex items-center gap-3 w-full px-3 py-2.5 rounded-[8px] transition-colors text-left group ${
                                selectedIndex === idx
                                  ? "bg-[var(--surface-hover)]"
                                  : "hover:bg-[var(--surface-hover)]"
                              }`}
                            >
                              <FileCode size={16} className="text-[var(--secondary-text)] group-hover:text-[var(--primary-text)] flex-shrink-0" />
                              <div className="flex-1 min-w-0">
                                <p className="text-[13px] text-[var(--primary-text)] font-medium truncate">
                                  {file.path.split("/").pop()}
                                </p>
                                <p className="text-[11px] text-[var(--muted-text)] truncate">
                                  {file.repository_name} • {file.path}
                                </p>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Chunks */}
                  {results && results.chunks.length > 0 && (
                    <div>
                      <div className="px-2 mb-2 text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest">
                        Code Snippets
                      </div>
                      <div className="flex flex-col gap-1">
                        {results.chunks.map((chunk) => {
                          const idx = runningIdx++;
                          const href = `/repository/${chunk.repository_id}?file=${encodeURIComponent(chunk.path)}`;
                          return (
                            <button
                              type="button"
                              key={chunk.id}
                              ref={(el) => {
                                itemRefs.current[idx] = el;
                              }}
                              onMouseEnter={() => setSelectedIndex(idx)}
                              onClick={() => navigateToItem(href)}
                              className={`flex items-center gap-3 w-full px-3 py-2.5 rounded-[8px] transition-colors text-left group ${
                                selectedIndex === idx
                                  ? "bg-[var(--surface-hover)]"
                                  : "hover:bg-[var(--surface-hover)]"
                              }`}
                            >
                              <AlignLeft size={16} className="text-[var(--secondary-text)] group-hover:text-[var(--primary-text)] flex-shrink-0" />
                              <div className="flex-1 min-w-0">
                                <p className="text-[12px] text-[var(--secondary-text)] group-hover:text-[var(--primary-text)] truncate font-mono bg-[var(--background)] px-1 rounded inline-block max-w-full">
                                  {chunk.content_preview}
                                </p>
                                <p className="text-[11px] text-[var(--muted-text)] truncate mt-1">
                                  {chunk.path} • {chunk.repository_name}
                                </p>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Chats */}
                  {results && results.chats.length > 0 && (
                    <div>
                      <div className="px-2 mb-2 text-[11px] font-semibold text-[var(--muted-text)] uppercase tracking-widest">
                        Chats
                      </div>
                      <div className="flex flex-col gap-1">
                        {results.chats.map((chat) => {
                          const idx = runningIdx++;
                          const href = `/repository/${chat.repository_id}?chat=${chat.id}`;
                          return (
                            <button
                              type="button"
                              key={chat.id}
                              ref={(el) => {
                                itemRefs.current[idx] = el;
                              }}
                              onMouseEnter={() => setSelectedIndex(idx)}
                              onClick={() => navigateToItem(href)}
                              className={`flex items-center gap-3 w-full px-3 py-2.5 rounded-[8px] transition-colors text-left group ${
                                selectedIndex === idx
                                  ? "bg-[var(--surface-hover)]"
                                  : "hover:bg-[var(--surface-hover)]"
                              }`}
                            >
                              <MessageSquare size={16} className="text-[var(--secondary-text)] group-hover:text-[var(--primary-text)] flex-shrink-0" />
                              <div className="flex-1 min-w-0">
                                <p className="text-[13px] text-[var(--primary-text)] font-medium truncate">
                                  {chat.title}
                                </p>
                                <p className="text-[11px] text-[var(--muted-text)] truncate">
                                  {chat.repository_name}
                                </p>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Footer */}
            <div className="px-4 py-3 border-t border-[var(--border)] flex items-center justify-between text-[11px] text-[var(--muted-text)] bg-[var(--background)]">
              <div className="flex items-center gap-2">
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
          </div>
        </div>
      )}
    </>
  );
}
