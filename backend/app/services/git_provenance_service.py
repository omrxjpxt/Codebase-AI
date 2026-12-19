import os
import hashlib
import logging
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"


def compute_git_blob_sha(content: str | bytes) -> str:
    """
    Computes canonical Git blob SHA-1 hash for given text or binary content.
    Convention: sha1("blob " + str(len(content_bytes)) + "\0" + content_bytes)
    """
    if isinstance(content, str):
        content_bytes = content.encode("utf-8")
    elif isinstance(content, bytes):
        content_bytes = content
    else:
        raise TypeError(f"Expected str or bytes, got {type(content).__name__}")

    header = f"blob {len(content_bytes)}\0".encode("ascii")
    return hashlib.sha1(header + content_bytes).hexdigest()


async def fetch_github_git_tree(
    owner: str,
    repo: str,
    commit_sha: str,
    token: Optional[str] = None,
    timeout: float = 30.0
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """
    Retrieves the recursive Git tree for a specific commit SHA using the GitHub REST API.
    Follows redirects (301/302). Strictly read-only.
    Returns:
        (blobs_by_path, metadata)
        blobs_by_path: { "pages/_app.tsx": {"sha": "...", "size": 283, ...} }
    """
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/{commit_sha}?recursive=1"
    headers = {
        "User-Agent": "CodeBase-AI",
        "Accept": "application/vnd.github.v3+json",
    }
    if token and token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"

    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
        response = await client.get(url, headers=headers)
        if response.status_code != 200:
            logger.warning(
                f"Failed to fetch git tree for {owner}/{repo}@{commit_sha}: HTTP {response.status_code}"
            )
            return {}, {"status_code": response.status_code, "error": response.text}

        data = response.json()
        tree_items = data.get("tree", [])
        blobs_by_path: Dict[str, Dict[str, Any]] = {}
        for item in tree_items:
            if item.get("type") == "blob":
                blobs_by_path[item["path"]] = {
                    "sha": item.get("sha"),
                    "size": item.get("size"),
                    "mode": item.get("mode"),
                }

        meta = {
            "status_code": 200,
            "truncated": data.get("truncated", False),
            "total_tree_items": len(tree_items),
            "total_blobs": len(blobs_by_path),
        }
        return blobs_by_path, meta


def normalize_repo_stored_path(path: str) -> str:
    """
    Normalizes a stored file path, stripping common archive wrapper prefixes
    (e.g., 'samay-main/pages/index.tsx' -> 'pages/index.tsx').
    """
    clean = path.replace("\\", "/").strip("/")
    parts = clean.split("/")
    if len(parts) > 1 and parts[0].endswith("-main"):
        clean = "/".join(parts[1:])
    return clean


BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp",
    ".pdf", ".zip", ".tar", ".gz", ".bin", ".exe", ".wasm"
}

def is_binary_or_unsupported_blob(path: str) -> bool:
    """Identifies if a Git blob path is an unsupported binary asset or OS junk."""
    clean = path.replace("\\", "/").strip("/")
    fname = clean.split("/")[-1]
    if fname in {".DS_Store", "Thumbs.db"}:
        return True
    ext = os.path.splitext(fname)[1].lower()
    return ext in BINARY_EXTENSIONS


def verify_stored_snapshot_provenance(
    stored_files: List[Any],
    git_blobs: Dict[str, Dict[str, Any]],
    changed_file_paths: Optional[List[str]] = None,
    wrapper_prefix: Optional[str] = None
) -> Dict[str, Any]:
    """
    Compares stored source files against GitHub Git tree blobs for a recorded commit SHA.
    Distinguishes:
    1. Commit identity verification
    2. Stored content matching commit
    3. Dependency analyzer readiness and PR baseline completeness
    """
    verified_files: List[str] = []
    mismatched_files: List[Dict[str, Any]] = []
    missing_in_git: List[str] = []

    matched_git_paths: Set[str] = set()

    for f in stored_files:
        raw_path = getattr(f, "path", "")
        content = getattr(f, "content", None)
        language = getattr(f, "language", "")

        # Normalize path
        norm_path = raw_path.replace("\\", "/").strip("/")
        if wrapper_prefix and norm_path.startswith(f"{wrapper_prefix.strip('/')}/"):
            norm_path = norm_path[len(f"{wrapper_prefix.strip('/')}/"):]
        else:
            norm_path = normalize_repo_stored_path(norm_path)

        if norm_path not in git_blobs:
            missing_in_git.append(raw_path)
            continue

        # An omitted source must not be reported as content-verified.
        if getattr(f, "skip_reason", None) and language != "Binary":
            continue
        matched_git_paths.add(norm_path)
        git_blob = git_blobs[norm_path]
        expected_sha = git_blob.get("sha")

        # Binary files stored without text content are tracked by metadata
        if content is None or language == "Binary" or is_binary_or_unsupported_blob(norm_path):
            verified_files.append(norm_path)
            continue

        computed_sha = compute_git_blob_sha(content)
        if computed_sha.lower() == (expected_sha or "").lower():
            verified_files.append(norm_path)
        else:
            mismatched_files.append({
                "path": norm_path,
                "raw_path": raw_path,
                "stored_sha": computed_sha,
                "git_sha": expected_sha,
            })

    unstored_blobs = [p for p in git_blobs if p not in matched_git_paths]
    binary_and_unsupported_blobs = [p for p in git_blobs if is_binary_or_unsupported_blob(p)]
    unstored_source_blobs = [p for p in unstored_blobs if not is_binary_or_unsupported_blob(p)]

    # Categorize entries excluded from AST dependency analysis
    excluded_from_dependency_analysis: List[Dict[str, str]] = []
    for f in stored_files:
        p = getattr(f, "path", "")
        clean_p = normalize_repo_stored_path(p)
        ext = os.path.splitext(clean_p)[1].lower()
        lang = getattr(f, "language", "")
        if getattr(f, "skip_reason", None) and lang != "Binary":
            excluded_from_dependency_analysis.append({"path": clean_p, "reason": f.skip_reason})
        elif lang == "Binary" or is_binary_or_unsupported_blob(clean_p):
            excluded_from_dependency_analysis.append({
                "path": clean_p,
                "reason": "Binary asset (excluded from AST and text embedding)"
            })
        elif ext not in {".ts", ".tsx", ".js", ".jsx", ".py"}:
            excluded_from_dependency_analysis.append({
                "path": clean_p,
                "reason": f"Non-AST source-adjacent configuration / stylesheet ({lang})"
            })

    for p in binary_and_unsupported_blobs:
        if not any(e["path"] == p for e in excluded_from_dependency_analysis):
            excluded_from_dependency_analysis.append({
                "path": p,
                "reason": "Binary / OS metadata entry in Git tree"
            })

    # Evaluate PR changed files against stored baseline
    unindexed_changed_files: List[str] = []
    if changed_file_paths:
        for p in changed_file_paths:
            clean_p = p.replace("\\", "/").strip("/")
            clean_p = normalize_repo_stored_path(clean_p)
            if clean_p not in verified_files:
                unindexed_changed_files.append(clean_p)

    # Classify overall provenance
    total_stored = len(stored_files)
    total_git_blobs = len(git_blobs)

    stored_content_matches_commit = (len(mismatched_files) == 0 and len(missing_in_git) == 0)
    has_supported_source_content = (len(unstored_source_blobs) == 0)

    if total_git_blobs == 0:
        provenance_status = "unknown_baseline"
        is_fully_verified = False
        summary = "No Git tree data available to verify source provenance."
    elif mismatched_files or missing_in_git:
        provenance_status = "content_mismatch"
        is_fully_verified = False
        summary = (
            f"Source baseline mismatch: {len(mismatched_files)} files have differing content "
            f"and {len(missing_in_git)} stored files are missing in Git tree."
        )
    elif len(unstored_source_blobs) == 0 and len(unstored_blobs) == 0:
        provenance_status = "full_snapshot_verified"
        is_fully_verified = True
        summary = f"Complete source verification: All {total_git_blobs} Git tree blobs verified in stored snapshot."
    elif len(unstored_source_blobs) == 0:
        provenance_status = "full_source_verified"
        is_fully_verified = True
        summary = (
            f"Complete source verification: All {total_git_blobs - len(binary_and_unsupported_blobs)} tracked code and "
            f"configuration files verified bit-for-bit against Git blobs. {len(binary_and_unsupported_blobs)} binary assets excluded."
        )
    elif len(verified_files) > 0 and len(verified_files) == total_stored:
        provenance_status = "subset_verified"
        is_fully_verified = False
        summary = (
            f"Subset verification: All {len(verified_files)} stored code files match Git blobs, "
            f"but {len(unstored_source_blobs)} Git source/config files are not indexed."
        )
    else:
        provenance_status = "partial_verified"
        is_fully_verified = False
        summary = f"Partial verification: {len(verified_files)}/{total_stored} stored files verified."

    # Determine PR analysis classification
    if is_fully_verified and not unindexed_changed_files:
        pr_analysis_classification = "complete"
    elif unindexed_changed_files:
        pr_analysis_classification = "partial"
    elif provenance_status == "subset_verified":
        pr_analysis_classification = "partial"
    else:
        pr_analysis_classification = "partial"

    return {
        "provenance_status": provenance_status,
        "is_fully_verified": is_fully_verified,
        "pr_analysis_classification": pr_analysis_classification,
        "summary": summary,
        "commit_identity_verified": total_git_blobs > 0,
        "stored_content_matches_commit": stored_content_matches_commit,
        "has_supported_source_content": has_supported_source_content,
        "total_stored_files": total_stored,
        "total_git_blobs": total_git_blobs,
        "verified_files_count": len(verified_files),
        "mismatched_files_count": len(mismatched_files),
        "missing_in_git_count": len(missing_in_git),
        "unstored_blobs_count": len(unstored_blobs),
        "unstored_source_blobs_count": len(unstored_source_blobs),
        "binary_unsupported_blobs_count": len(binary_and_unsupported_blobs),
        "unindexed_changed_files": unindexed_changed_files,
        "verified_files": verified_files,
        "mismatched_files": mismatched_files,
        "missing_in_git": missing_in_git,
        "unstored_blobs": unstored_blobs,
        "unstored_source_blobs": unstored_source_blobs,
        "binary_and_unsupported_blobs": binary_and_unsupported_blobs,
        "excluded_from_dependency_analysis": excluded_from_dependency_analysis,
    }
