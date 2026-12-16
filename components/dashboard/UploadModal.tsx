"use client";

import { useState, useEffect, useRef } from "react";
import { UploadCloud, X, Loader2, Github, GitCommit, KeyRound } from "lucide-react";
import { fetchApi, importGithubRepository, importRepositoryAtCommit } from "@/lib/api";

interface UploadModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
}

export default function UploadModal({ isOpen, onClose, onSuccess }: UploadModalProps) {
  const [tab, setTab] = useState<"zip" | "github" | "commit">("zip");

  // ZIP State
  const [file, setFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // GitHub & Commit-Pinned State
  const [githubUrl, setGithubUrl] = useState("");
  const [commitSha, setCommitSha] = useState("");
  const [customName, setCustomName] = useState("");
  const [githubToken, setGithubToken] = useState("");
  const [showTokenField, setShowTokenField] = useState(false);

  // Shared State
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !isUploading) {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, isUploading, onClose]);

  if (!isOpen) return null;

  const validateAndSetFile = (selected: File) => {
    if (!selected.name.toLowerCase().endsWith(".zip")) {
      setError("Only .zip archives are supported.");
      return;
    }
    if (selected.size > 200 * 1024 * 1024) {
      setError("File exceeds the 200 MB upload limit.");
      return;
    }
    setFile(selected);
    setError("");
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      validateAndSetFile(e.target.files[0]);
    }
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    if (!isUploading) setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (isUploading) return;
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) {
      validateAndSetFile(dropped);
    }
  };

  const handleUploadZip = async () => {
    if (!file) {
      setError("Please select a ZIP file to upload.");
      return;
    }

    setIsUploading(true);
    setError("");

    try {
      const formData = new FormData();
      formData.append("file", file);

      await fetchApi("/repositories/upload", {
        method: "POST",
        body: formData,
      });

      setFile(null);
      onSuccess();
    } catch (err: any) {
      setError(err.message || "Failed to upload repository.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleImportGithub = async () => {
    if (!githubUrl.trim()) {
      setError("Please enter a GitHub URL.");
      return;
    }
    if (!githubUrl.includes("github.com/")) {
      setError("Please enter a valid GitHub URL (e.g., https://github.com/owner/repo).");
      return;
    }

    setIsUploading(true);
    setError("");

    try {
      await importGithubRepository(githubUrl.trim(), githubToken.trim() || undefined);
      setGithubUrl("");
      setGithubToken("");
      onSuccess();
    } catch (err: any) {
      setError(err.message || "Failed to import GitHub repository.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleImportCommit = async () => {
    if (!githubUrl.trim()) {
      setError("Please enter a GitHub repository URL or owner/repo.");
      return;
    }
    const sha = commitSha.trim();
    if (!/^[0-9a-fA-F]{7,40}$/.test(sha)) {
      setError("Commit SHA must be 7 to 40 hexadecimal characters.");
      return;
    }

    setIsUploading(true);
    setError("");

    try {
      await importRepositoryAtCommit(
        {
          github_url: githubUrl.trim(),
          commit_sha: sha,
          ...(customName.trim() ? { name: customName.trim() } : {}),
        },
        githubToken.trim() || undefined
      );
      setGithubUrl("");
      setCommitSha("");
      setCustomName("");
      setGithubToken("");
      onSuccess();
    } catch (err: any) {
      setError(err.message || "Failed to import repository at commit.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleSubmit = () => {
    if (tab === "zip") handleUploadZip();
    else if (tab === "github") handleImportGithub();
    else handleImportCommit();
  };

  const isSubmitDisabled =
    isUploading ||
    (tab === "zip"
      ? !file
      : tab === "github"
      ? !githubUrl.trim()
      : !githubUrl.trim() || !commitSha.trim());

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--modal-overlay)] backdrop-blur-sm p-4"
      onClick={() => !isUploading && onClose()}
      role="dialog"
      aria-modal="true"
      aria-labelledby="upload-modal-title"
    >
      <div
        className="bg-[var(--modal-bg)] border border-[var(--border)] rounded-[14px] w-full max-w-[500px] overflow-hidden shadow-2xl flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-6 border-b border-[var(--border)]">
          <div className="flex items-center justify-between mb-4">
            <h2 id="upload-modal-title" className="text-[18px] font-semibold text-[var(--primary-text)]">
              Add Repository
            </h2>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Add Repository modal"
              className="text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors p-1 hover:bg-[var(--surface-hover)] rounded-md"
              disabled={isUploading}
            >
              <X size={18} />
            </button>
          </div>

          <div className="flex p-1 bg-[var(--background)] border border-[var(--border)] rounded-lg">
            <button
              type="button"
              onClick={() => {
                setTab("zip");
                setError("");
              }}
              className={`flex-1 py-1.5 text-[12px] font-medium rounded-md transition-colors ${
                tab === "zip"
                  ? "bg-[var(--surface-hover)] text-[var(--primary-text)] shadow-sm"
                  : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
              }`}
              disabled={isUploading}
            >
              Upload ZIP
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("github");
                setError("");
              }}
              className={`flex-1 py-1.5 text-[12px] font-medium rounded-md transition-colors ${
                tab === "github"
                  ? "bg-[var(--surface-hover)] text-[var(--primary-text)] shadow-sm"
                  : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
              }`}
              disabled={isUploading}
            >
              GitHub URL
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("commit");
                setError("");
              }}
              className={`flex-1 py-1.5 text-[12px] font-medium rounded-md transition-colors ${
                tab === "commit"
                  ? "bg-[var(--surface-hover)] text-[var(--primary-text)] shadow-sm"
                  : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
              }`}
              disabled={isUploading}
            >
              Commit-Pinned
            </button>
          </div>
        </div>

        <div className="p-6">
          {error && (
            <div className="mb-4 p-3 rounded-[8px] bg-red-500/10 border border-red-500/20 text-red-600 dark:text-red-400 text-[13px]">
              {error}
            </div>
          )}

          {tab === "zip" && (
            <div>
              <div
                onDragOver={handleDragOver}
                onDragEnter={handleDragOver}
                onDragLeave={handleDragLeave}
                onDrop={handleDrop}
                onClick={() => !isUploading && fileInputRef.current?.click()}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if ((e.key === "Enter" || e.key === " ") && !isUploading) {
                    e.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
                className={`border-2 border-dashed rounded-[10px] p-8 flex flex-col items-center justify-center text-center cursor-pointer transition-colors ${
                  isDragging
                    ? "border-[var(--primary-text)] bg-[var(--surface-hover)]"
                    : "border-[var(--border-hover)] bg-[var(--surface)] hover:border-[var(--secondary-text)] hover:bg-[var(--surface-hover)]"
                }`}
              >
                <UploadCloud size={32} className="text-[var(--secondary-text)] mb-3" />
                <p className="text-[14px] font-medium text-[var(--primary-text)] mb-1">
                  {isDragging ? "Drop ZIP archive here" : "Click to upload or drag and drop"}
                </p>
                <p className="text-[12px] text-[var(--muted-text)] mb-4">
                  ZIP archive containing your codebase (max 200 MB)
                </p>
                <span className="px-4 py-2 bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[13px] font-semibold rounded-[8px] hover:bg-[var(--btn-primary-hover)] transition-colors">
                  Select ZIP File
                </span>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".zip"
                  className="hidden"
                  onChange={handleFileChange}
                  disabled={isUploading}
                />
              </div>

              {file && (
                <div className="mt-4 p-3 rounded-[8px] bg-[var(--background)] border border-[var(--border)] flex items-center justify-between gap-3">
                  <span className="text-[13px] text-[var(--primary-text)] truncate">{file.name}</span>
                  <span className="text-[12px] text-[var(--secondary-text)] flex-shrink-0">
                    {(file.size / 1024 / 1024).toFixed(2)} MB
                  </span>
                </div>
              )}
            </div>
          )}

          {(tab === "github" || tab === "commit") && (
            <div className="space-y-4">
              <div>
                <label
                  htmlFor="upload-github-url"
                  className="block text-[13px] font-medium text-[var(--secondary-text)] mb-1.5"
                >
                  {tab === "commit" ? "GitHub Repository URL or owner/repo" : "GitHub Repository URL"}
                </label>
                <div className="relative">
                  <div className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-text)]">
                    <Github size={16} />
                  </div>
                  <input
                    id="upload-github-url"
                    type="text"
                    placeholder={tab === "commit" ? "https://github.com/owner/repo or owner/repo" : "https://github.com/facebook/react"}
                    value={githubUrl}
                    onChange={(e) => setGithubUrl(e.target.value)}
                    disabled={isUploading}
                    className="w-full pl-9 pr-4 py-2 bg-[var(--background)] border border-[var(--border)] rounded-[8px] text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                </div>
              </div>

              {tab === "commit" && (
                <>
                  <div>
                    <label
                      htmlFor="upload-commit-sha"
                      className="block text-[13px] font-medium text-[var(--secondary-text)] mb-1.5"
                    >
                      Commit SHA (Pinned Baseline)
                    </label>
                    <div className="relative">
                      <div className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--muted-text)]">
                        <GitCommit size={16} />
                      </div>
                      <input
                        id="upload-commit-sha"
                        type="text"
                        placeholder="e.g. a1b2c3d or full 40-char SHA"
                        value={commitSha}
                        onChange={(e) => setCommitSha(e.target.value)}
                        disabled={isUploading}
                        className="w-full pl-9 pr-4 py-2 bg-[var(--background)] border border-[var(--border)] rounded-[8px] text-[13px] font-mono text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="upload-custom-name"
                      className="block text-[13px] font-medium text-[var(--secondary-text)] mb-1.5"
                    >
                      Display Name (Optional)
                    </label>
                    <input
                      id="upload-custom-name"
                      type="text"
                      placeholder="Defaults to repo@shortsha"
                      value={customName}
                      onChange={(e) => setCustomName(e.target.value)}
                      disabled={isUploading}
                      className="w-full px-3 py-2 bg-[var(--background)] border border-[var(--border)] rounded-[8px] text-[14px] text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                    />
                  </div>
                </>
              )}

              <div>
                <button
                  type="button"
                  onClick={() => setShowTokenField((prev) => !prev)}
                  className="inline-flex items-center gap-1.5 text-[12px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
                >
                  <KeyRound size={13} />
                  {showTokenField ? "Hide session GitHub PAT" : "Optional: Provide session GitHub PAT for private repos"}
                </button>
                {showTokenField && (
                  <input
                    type="password"
                    value={githubToken}
                    onChange={(e) => setGithubToken(e.target.value)}
                    disabled={isUploading}
                    placeholder="ghp_... (sent via X-GitHub-Token header; save permanently in Settings)"
                    className="mt-2 w-full px-3 py-2 bg-[var(--background)] border border-[var(--border)] rounded-[8px] text-[12px] font-mono text-[var(--primary-text)] placeholder:text-[var(--placeholder-text)] focus:outline-none focus:border-[var(--input-focus-border)] transition-colors"
                  />
                )}
              </div>

              <p className="text-[12px] text-[var(--muted-text)]">
                {tab === "commit"
                  ? "Imports the exact repository tree at the specified commit SHA for authoritative PR baseline & drift analysis."
                  : "Uses your saved GitHub PAT (Settings) or session token if provided for private repositories."}
              </p>
            </div>
          )}

          <div className="mt-6 flex justify-end gap-3">
            <button
              type="button"
              onClick={onClose}
              disabled={isUploading}
              className="px-4 py-2 text-[13px] font-medium text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleSubmit}
              disabled={isSubmitDisabled}
              className="flex items-center justify-center gap-2 px-4 py-2 bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] text-[13px] font-semibold rounded-[8px] hover:bg-[var(--btn-primary-hover)] transition-colors disabled:opacity-50 disabled:cursor-not-allowed min-w-[100px]"
            >
              {isUploading ? (
                <>
                  <Loader2 size={14} className="animate-spin" />
                  {tab === "zip" ? "Uploading..." : "Importing..."}
                </>
              ) : tab === "zip" ? (
                "Upload"
              ) : tab === "commit" ? (
                "Import Commit"
              ) : (
                "Import"
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
