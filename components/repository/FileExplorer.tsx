"use client";

import { useState, useEffect, useCallback } from "react";
import {
  Folder,
  FolderOpen,
  File as FileIcon,
  FileText,
  FileCode,
  Search,
  ChevronRight,
  ChevronDown,
  GitFork,
  AlertTriangle,
} from "lucide-react";
import { fetchApi } from "@/lib/api";

interface FileNode {
  id: string;
  name: string;
  path: string;
  type: "file" | "directory";
  children?: FileNode[];
  language?: string;
  size?: number;
  skipReason?: string;
}

function sortTree(nodes: FileNode[]): FileNode[] {
  return nodes
    .sort((a, b) => {
      if (a.type === b.type) return a.name.localeCompare(b.name);
      return a.type === "directory" ? -1 : 1;
    })
    .map((node) => {
      if (node.children) node.children = sortTree(node.children);
      return node;
    });
}

function buildTree(files: any[]): FileNode[] {
  const root: FileNode = { id: "root", name: "root", path: "/", type: "directory", children: [] };

  files.forEach((file) => {
    const parts = file.path.split("/");
    let currentNode = root;

    for (let i = 0; i < parts.length; i++) {
      const part = parts[i];
      if (i === parts.length - 1) {
        currentNode.children!.push({
          id: file.id,
          name: part,
          path: file.path,
          type: "file",
          language: file.language,
          size: file.size,
          skipReason: file.skip_reason,
        });
      } else {
        let nextNode = currentNode.children!.find((c) => c.name === part && c.type === "directory");
        if (!nextNode) {
          nextNode = {
            id: `${currentNode.path}${part}/`,
            name: part,
            path: `${currentNode.path}${part}/`,
            type: "directory",
            children: [],
          };
          currentNode.children!.push(nextNode);
        }
        currentNode = nextNode;
      }
    }
  });

  return sortTree(root.children!);
}

export default function FileExplorer({
  repositoryId,
  onFileClick,
  onAnalyzeImpact,
}: {
  repositoryId: string;
  onFileClick: (fileId: string, filePath?: string) => void;
  onAnalyzeImpact?: (fileId: string, filePath: string) => void;
}) {
  const [tree, setTree] = useState<FileNode[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(new Set(["/"]));

  const loadFiles = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const files = await fetchApi(`/repositories/${repositoryId}/files`);
      setTree(buildTree(Array.isArray(files) ? files : []));
    } catch (e: any) {
      setError(e?.message || "Failed to load repository files.");
    } finally {
      setIsLoading(false);
    }
  }, [repositoryId]);

  useEffect(() => {
    loadFiles();
  }, [loadFiles]);

  const toggleFolder = (path: string) => {
    setExpandedFolders((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  };

  const getFileIcon = (filename: string, language?: string) => {
    if (
      language === "typescript" ||
      language === "javascript" ||
      filename.endsWith(".tsx") ||
      filename.endsWith(".ts")
    ) {
      return <FileCode size={14} className="text-blue-600 dark:text-blue-400" />;
    }
    if (filename.endsWith(".md") || filename.endsWith(".txt")) {
      return <FileText size={14} className="text-[var(--secondary-text)]" />;
    }
    if (filename.endsWith(".json")) {
      return <FileCode size={14} className="text-amber-600 dark:text-yellow-400" />;
    }
    return <FileIcon size={14} className="text-[var(--secondary-text)]" />;
  };

  const query = searchQuery.trim().toLowerCase();
  const matches = (node: FileNode): boolean =>
    !query || node.path.toLowerCase().includes(query) || !!node.children?.some(matches);

  const renderTree = (nodes: FileNode[], level = 0) => {
    return nodes
      .filter(matches)
      .map((node) => {
        if (node.type === "directory") {
          const isExpanded = expandedFolders.has(node.path) || Boolean(searchQuery);
          return (
            <div key={node.path} className="w-full">
              <div
                className="flex items-center gap-1.5 py-1.5 px-2 hover:bg-[var(--surface)] cursor-pointer rounded-md text-[13px] text-[var(--secondary-text)] transition-colors"
                style={{ paddingLeft: `${level * 12 + 8}px` }}
                onClick={() => toggleFolder(node.path)}
              >
                {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                {isExpanded ? (
                  <FolderOpen size={14} className="text-blue-500 dark:text-blue-400" />
                ) : (
                  <Folder size={14} className="text-blue-500 dark:text-blue-400" />
                )}
                <span className="truncate">{node.name}</span>
              </div>
              {isExpanded && node.children && <div>{renderTree(node.children, level + 1)}</div>}
            </div>
          );
        }

        return (
          <div
            key={node.path}
            className="flex items-center justify-between py-1.5 px-2 hover:bg-[var(--surface)] cursor-pointer rounded-md text-[13px] text-[var(--primary-text)] transition-colors group"
            style={{ paddingLeft: `${level * 12 + 24}px` }}
            onClick={() => onFileClick(node.id, node.path)}
          >
            <div className="flex items-center gap-2 truncate">
              {getFileIcon(node.name, node.language)}
              <span className="truncate group-hover:text-blue-600 dark:group-hover:text-blue-400 transition-colors">
                {node.name}
              </span>
            </div>
            <div className="flex items-center gap-2">
              {node.skipReason && (
                <span className="text-[11px] text-[var(--secondary-text)]" title={node.skipReason}>
                  Metadata only
                </span>
              )}
              {onAnalyzeImpact && !node.skipReason && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onAnalyzeImpact(node.id, node.path);
                  }}
                  className="p-1 rounded hover:bg-indigo-500/20 text-[var(--muted-text)] hover:text-indigo-600 dark:hover:text-indigo-400 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 transition-all"
                  title="Analyze Change Impact"
                  aria-label={`Analyze change impact for ${node.name}`}
                >
                  <GitFork size={13} />
                </button>
              )}
              {node.size !== undefined && (
                <span className="text-[11px] text-[var(--muted-text)] opacity-0 group-hover:opacity-100 transition-opacity">
                  {(node.size / 1024).toFixed(1)} KB
                </span>
              )}
            </div>
          </div>
        );
      });
  };

  if (isLoading) {
    return <div className="p-8 text-[var(--secondary-text)] text-[13px] text-center">Loading files...</div>;
  }

  if (error) {
    return (
      <div className="p-8 text-center max-w-md mx-auto">
        <AlertTriangle size={24} className="text-red-500 mx-auto mb-2" />
        <p className="text-[13px] text-[var(--secondary-text)] mb-3">{error}</p>
        <button
          type="button"
          onClick={loadFiles}
          className="px-3 py-1.5 rounded-md bg-[var(--surface)] border border-[var(--border)] text-[12px] text-[var(--primary-text)] hover:bg-[var(--surface-hover)] transition-colors"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full bg-[var(--background)] border border-[var(--border)] rounded-xl overflow-hidden max-w-3xl mx-auto w-full">
      <div className="p-3 border-b border-[var(--border)] bg-[var(--surface)]">
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--muted-text)]" />
          <input
            type="text"
            placeholder="Search files..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-[var(--background)] border border-[var(--border)] rounded-md py-1.5 pl-8 pr-3 text-[13px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
          />
        </div>
      </div>
      <div className="flex-1 overflow-y-auto p-2">
        {tree.length === 0 ? (
          <p className="text-center text-[var(--muted-text)] text-[13px] mt-10">No files found.</p>
        ) : (
          renderTree(tree)
        )}
      </div>
    </div>
  );
}
