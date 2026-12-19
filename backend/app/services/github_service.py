import os
import asyncio
import re
import uuid
import logging
from typing import Optional, Tuple, List, Dict, Any
from datetime import datetime, timezone
import httpx
from fastapi import HTTPException, status

from app.core.config import settings
from app.services.file_processor import ArchiveLimit

logger = logging.getLogger(__name__)

# Security: Only allow trusted GitHub API host
GITHUB_API_BASE = "https://api.github.com"
MAX_DIFF_BYTES = 500 * 1024  # 500 KB limit for diff payloads

# Regex to safely parse owner and repo names:
# Supports https://github.com/owner/repo, git@github.com:owner/repo, owner/repo, etc.
GITHUB_URL_RE = re.compile(
    r'^(?:https?://(?:www\.)?github\.com/|git@github\.com:)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/.*)?$'
)
SAFE_IDENTIFIER_RE = re.compile(r'^[A-Za-z0-9_.-]+$')


def parse_github_repo_owner_name(url_or_repo: str) -> Tuple[str, str]:
    """
    Safely parses and validates a GitHub repository identifier or URL into (owner, repo).
    Rejects SSRF attempts, arbitrary non-GitHub URLs, and directory traversal.
    """
    if not url_or_repo or not url_or_repo.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GitHub repository identifier cannot be empty."
        )

    clean = url_or_repo.strip()

    # If it is a full URL, ensure the host is github.com
    if clean.startswith("http://") or clean.startswith("https://"):
        try:
            url_obj = httpx.URL(clean)
            if url_obj.host not in ("github.com", "www.github.com"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Only official GitHub repositories (github.com) are supported."
                )
        except Exception as e:
            if isinstance(e, HTTPException):
                raise e
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Malformed repository URL."
            )

    match = GITHUB_URL_RE.match(clean)
    if not match:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid GitHub repository format. Expected 'owner/repo' or 'https://github.com/owner/repo'."
        )

    owner, repo = match.group(1), match.group(2)

    # Validate identifier characters and reject traversal
    if not SAFE_IDENTIFIER_RE.match(owner) or not SAFE_IDENTIFIER_RE.match(repo):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid characters in GitHub repository owner or name."
        )

    if owner in (".", "..") or repo in (".", ".."):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Directory traversal characters are not permitted."
        )

    return owner, repo


def get_effective_github_token(
    user: Optional[Any] = None,
    header_token: Optional[str] = None,
    allow_server_fallback: bool = False
) -> Optional[str]:
    """
    Resolves the effective GitHub token with strict security boundaries:
    1. Scoped request header token (X-GitHub-Token) passed for the active request.
    2. User's own stored credential, decrypted on-the-fly from encrypted storage.
    3. Shared server-level token (settings.GITHUB_TOKEN) ONLY when explicitly allowed
       (e.g. system tasks on public repositories), NEVER for private user repositories.
    """
    if header_token and header_token.strip():
        return header_token.strip()

    if user and getattr(user, "github_access_token", None):
        try:
            from app.core.credential_crypto import decrypt_credential
            decrypted = decrypt_credential(user.github_access_token)
            if decrypted and decrypted.strip():
                return decrypted.strip()
        except Exception as e:
            logger.error("Failed to decrypt user GitHub access token.")
            return None

    # Server-wide token fallback is only permitted if explicitly authorized
    if allow_server_fallback:
        server_token = os.environ.get("GITHUB_TOKEN") or getattr(settings, "GITHUB_TOKEN", None)
        if server_token and server_token.strip():
            return server_token.strip()

    return None


def _build_github_headers(token: Optional[str] = None, accept: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "User-Agent": "CodeBase-AI",
        "X-GitHub-Api-Version": "2022-11-28"
    }
    if accept:
        headers["Accept"] = accept
    else:
        headers["Accept"] = "application/vnd.github.v3+json"

    if token:
        headers["Authorization"] = f"Bearer {token}"

    return headers


def evaluate_snapshot_consistency(
    snapshot_sha: Optional[str],
    pr_base_sha: str,
    pr_number: Optional[int] = None,
    unindexed_changed_files: Optional[List[str]] = None,
    provenance_info: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Compares the indexed repository snapshot's recorded commit SHA with the PR's base commit SHA,
    and validates whether changed files exist in the stored baseline.
    Enforces snapshot consistency requirement:
    - verified_match: snapshot SHA matches PR base SHA exactly, and all modified files exist in baseline.
    - partial_baseline: SHA matches, but PR modifies files not present/indexed in the baseline snapshot.
    - content_mismatch: stored file contents differ from authoritative Git tree blobs at commit SHA.
    - commit_mismatch: snapshot SHA exists but differs from PR base SHA.
    - unknown_baseline: repository snapshot has no recorded commit SHA.
    """
    pr_label = f"PR #{pr_number}" if pr_number else "the pull request"

    if snapshot_sha and snapshot_sha.strip():
        clean_snapshot = snapshot_sha.strip().lower()
        clean_base = pr_base_sha.strip().lower()

        if clean_snapshot == clean_base or clean_snapshot.startswith(clean_base) or clean_base.startswith(clean_snapshot):
            # 1. Check if provenance verification identified content mismatches
            if provenance_info and provenance_info.get("provenance_status") == "content_mismatch":
                mismatch_count = provenance_info.get("mismatched_files_count", 0)
                return {
                    "status": "content_mismatch",
                    "is_consistent": False,
                    "snapshot_sha": snapshot_sha,
                    "pr_base_sha": pr_base_sha,
                    "warning": (
                        f"Content Mismatch: Stored repository snapshot differs from Git tree blobs at commit {pr_base_sha[:8]} "
                        f"({mismatch_count} files mismatched). Blast radius analysis is classified as PARTIAL."
                    ),
                    "analysis_classification": "partial",
                    "explanation": f"Warning: Stored file contents differ from authoritative Git blobs at commit {pr_base_sha[:8]}."
                }

            # 2. Check if the PR modifies files that are missing/unindexed in the stored snapshot
            if unindexed_changed_files:
                sample_unindexed = ", ".join(unindexed_changed_files[:3])
                if len(unindexed_changed_files) > 3:
                    sample_unindexed += f" (+{len(unindexed_changed_files) - 3} more)"
                return {
                    "status": "partial_baseline",
                    "is_consistent": False,
                    "snapshot_sha": snapshot_sha,
                    "pr_base_sha": pr_base_sha,
                    "warning": (
                        f"Partial Baseline: Stored repository snapshot matches {pr_label} base commit SHA ({pr_base_sha[:8]}), "
                        f"but the change set modifies {len(unindexed_changed_files)} file(s) ({sample_unindexed}) "
                        f"that are not present in the indexed source snapshot. Blast radius analysis is classified as PARTIAL."
                    ),
                    "analysis_classification": "partial",
                    "explanation": (
                        f"Notice: The indexed codebase matches commit {pr_base_sha[:8]}, but {pr_label} modifies files "
                        f"({sample_unindexed}) not included in the indexed file set. Downstream impact analysis is classified as PARTIAL."
                    )
                }

            return {
                "status": "verified_match",
                "is_consistent": True,
                "snapshot_sha": snapshot_sha,
                "pr_base_sha": pr_base_sha,
                "warning": None,
                "analysis_classification": "complete",
                "explanation": f"Verified Baseline: Stored repository snapshot matches {pr_label} base commit ({pr_base_sha[:8]}). Blast radius calculation is fully grounded against the baseline source."
            }
        else:
            return {
                "status": "commit_mismatch",
                "is_consistent": False,
                "snapshot_sha": snapshot_sha,
                "pr_base_sha": pr_base_sha,
                "warning": f"Snapshot Mismatch: Stored repository snapshot is at commit {snapshot_sha[:8]}, but {pr_label} branches from {pr_base_sha[:8]}. Downstream impact analysis is classified as PARTIAL because baseline source may differ.",
                "analysis_classification": "partial",
                "explanation": f"Warning: The indexed codebase is at commit {snapshot_sha[:8]}, whereas {pr_label} base is {pr_base_sha[:8]}. Changes or symbols introduced between these revisions may affect dependency resolution accuracy."
            }
    else:
        return {
            "status": "unknown_baseline",
            "is_consistent": False,
            "snapshot_sha": None,
            "pr_base_sha": pr_base_sha,
            "warning": f"Unverified Baseline: Stored repository snapshot has no recorded commit SHA. Downstream impact analysis is classified as PARTIAL because baseline alignment with {pr_label} base ({pr_base_sha[:8]}) cannot be mathematically verified.",
            "analysis_classification": "partial",
            "explanation": f"Notice: This repository was indexed without Git commit metadata. Analysis is performed against the current snapshot and marked PARTIAL."
        }


async def fetch_github_pull_requests(
    owner: str,
    repo: str,
    state: str = "open",
    page: int = 1,
    per_page: int = 20,
    token: Optional[str] = None,
    snapshot_sha: Optional[str] = None
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Fetches pull requests from GitHub REST API for the specified repository.
    Read-only operation. Respects rate limits and handles authentication errors.
    """
    if state not in ("open", "closed", "all"):
        state = "open"

    page = max(1, page)
    per_page = max(1, min(per_page, 50))  # bounded to 50 items

    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls"
    headers = _build_github_headers(token=token)
    params = {
        "state": state,
        "page": page,
        "per_page": per_page,
        "sort": "updated",
        "direction": "desc"
    }

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
            response = await client.get(url, headers=headers, params=params)

            # Rate limit tracking
            rate_limit_remaining = None
            rate_limit_reset = None
            if "x-ratelimit-remaining" in response.headers:
                try:
                    rate_limit_remaining = int(response.headers["x-ratelimit-remaining"])
                except ValueError:
                    pass
            if "x-ratelimit-reset" in response.headers:
                try:
                    rate_limit_reset = int(response.headers["x-ratelimit-reset"])
                except ValueError:
                    pass

            meta = {
                "rate_limit_remaining": rate_limit_remaining,
                "rate_limit_reset": rate_limit_reset,
                "page": page,
                "per_page": per_page
            }

            if response.status_code == 401:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired GitHub authentication credentials."
                )

            if response.status_code in (403, 429):
                if rate_limit_remaining == 0:
                    reset_time_str = ""
                    if rate_limit_reset:
                        reset_dt = datetime.fromtimestamp(rate_limit_reset, tz=timezone.utc)
                        reset_time_str = f" Resets at {reset_dt.strftime('%H:%M:%S UTC')}."
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"GitHub API rate limit exceeded.{reset_time_str} Provide an authenticated GitHub token to increase limits."
                    )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access to this GitHub repository is forbidden. Ensure your GitHub account has read access."
                )

            if response.status_code == 404:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Repository '{owner}/{repo}' not found on GitHub, or is private. If private, please configure a GitHub access token with repo scope."
                )

            if response.status_code != 200:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"GitHub API returned HTTP {response.status_code}"
                )

            raw_prs = response.json()
            if not isinstance(raw_prs, list):
                raw_prs = []

            results = []
            for pr in raw_prs:
                base_info = pr.get("base", {})
                head_info = pr.get("head", {})
                user_info = pr.get("user") or {}

                base_sha = base_info.get("sha", "")
                consistency = evaluate_snapshot_consistency(
                    snapshot_sha=snapshot_sha,
                    pr_base_sha=base_sha,
                    pr_number=pr.get("number")
                )

                item = {
                    "number": pr.get("number"),
                    "title": pr.get("title", ""),
                    "state": pr.get("state", "open"),
                    "html_url": pr.get("html_url", ""),
                    "created_at": pr.get("created_at", ""),
                    "updated_at": pr.get("updated_at", ""),
                    "draft": bool(pr.get("draft", False)),
                    "author": {
                        "login": user_info.get("login", "unknown"),
                        "avatar_url": user_info.get("avatar_url"),
                        "html_url": user_info.get("html_url")
                    } if user_info else None,
                    "base": {
                        "ref": base_info.get("ref", ""),
                        "sha": base_sha,
                        "label": base_info.get("label")
                    },
                    "head": {
                        "ref": head_info.get("ref", ""),
                        "sha": head_info.get("sha", ""),
                        "label": head_info.get("label")
                    },
                    "snapshot_consistency": consistency
                }
                results.append(item)

            return results, meta

    except httpx.RequestError as e:
        logger.error(f"Network error querying GitHub PRs for {owner}/{repo}: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Network error while contacting GitHub API. Please check internet connectivity."
        )


async def fetch_github_pull_request_diff(
    owner: str,
    repo: str,
    pr_number: int,
    token: Optional[str] = None
) -> Tuple[str, Dict[str, Any]]:
    """
    Fetches authoritative PR metadata and raw unified diff for a single pull request.
    Strictly read-only via GitHub REST API.
    """
    if pr_number <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Pull request number must be a positive integer."
        )

    pr_url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}"

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as client:
            # 1. Fetch metadata (JSON)
            json_headers = _build_github_headers(token=token, accept="application/vnd.github.v3+json")
            meta_res = await client.get(pr_url, headers=json_headers)

            if meta_res.status_code == 404:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Pull request #{pr_number} not found in {owner}/{repo}."
                )
            if meta_res.status_code == 401:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or expired GitHub authentication credentials."
                )
            if meta_res.status_code in (403, 429):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS if meta_res.status_code == 429 else status.HTTP_403_FORBIDDEN,
                    detail="GitHub API rate limit or permission error while accessing pull request."
                )
            if meta_res.status_code != 200:
                raise HTTPException(
                    status_code=meta_res.status_code,
                    detail=f"Failed to fetch pull request metadata: HTTP {meta_res.status_code}"
                )

            pr_data = meta_res.json()
            base_info = pr_data.get("base", {})
            head_info = pr_data.get("head", {})
            user_info = pr_data.get("user") or {}

            pr_metadata = {
                "number": pr_data.get("number"),
                "title": pr_data.get("title", ""),
                "state": pr_data.get("state", "open"),
                "html_url": pr_data.get("html_url", ""),
                "author": user_info.get("login"),
                "base_ref": base_info.get("ref", ""),
                "base_sha": base_info.get("sha", ""),
                "head_ref": head_info.get("ref", ""),
                "head_sha": head_info.get("sha", ""),
            }

            # 2. Fetch unified diff (Accept: application/vnd.github.v3.diff)
            diff_headers = _build_github_headers(token=token, accept="application/vnd.github.v3.diff")
            diff_res = await client.get(pr_url, headers=diff_headers)

            if diff_res.status_code != 200:
                raise HTTPException(
                    status_code=diff_res.status_code,
                    detail=f"Failed to retrieve pull request diff: HTTP {diff_res.status_code}"
                )

            diff_text = diff_res.text

            if len(diff_text.encode("utf-8")) > MAX_DIFF_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Pull request diff exceeds maximum allowed size ({MAX_DIFF_BYTES // 1024} KB)."
                )

            return diff_text, pr_metadata

    except httpx.RequestError as e:
        logger.error(f"Network error fetching diff for {owner}/{repo} PR #{pr_number}: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Network error while contacting GitHub API for pull request diff."
        )


async def get_repository_commit_sha(
    owner: str,
    repo: str,
    ref: str = "HEAD",
    token: Optional[str] = None
) -> Optional[str]:
    """
    Attempts to retrieve the authoritative commit SHA for a ref or HEAD.
    Returns None if inaccessible or network fails.
    """
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/commits/{ref}"
    headers = _build_github_headers(token=token)

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as client:
            res = await client.get(url, headers=headers)
            if res.status_code == 200:
                data = res.json()
                return data.get("sha")
    except Exception as e:
        logger.warning("Commit lookup failed (%s)", type(e).__name__)

    return None


async def _save_archive(response, path):
    limit = settings.MAX_UPLOAD_SIZE_MB * 1024**2
    with open(path, "wb") as target:
        async for chunk in response.aiter_bytes(chunk_size=8192):
            if target.tell() + len(chunk) > limit:
                raise ArchiveLimit(f"Archive exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB upload limit.")
            target.write(chunk)


async def download_github_repo(url: str, token: Optional[str] = None) -> str:
    """
    Downloads a GitHub repository as a ZIP archive (using optional user/header token for private repos).
    URL format expected: https://github.com/{owner}/{repo}
    Returns the path to the downloaded ZIP file.
    """
    try:
        owner, repo = parse_github_repo_owner_name(url)
    except Exception as e:
        raise ValueError("Invalid GitHub URL. Must be in format: https://github.com/owner/repo") from e
    api_url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/zipball"

    os.makedirs(settings.UPLOAD_DIRECTORY, exist_ok=True)
    temp_path = os.path.join(settings.UPLOAD_DIRECTORY, f"{uuid.uuid4()}_{repo}.zip")

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=60.0) as client:
            headers = _build_github_headers(token=token)
            async with client.stream("GET", api_url, headers=headers) as response:
                if response.status_code == 404:
                    raise ValueError(f"Repository not found or is private: {url}")
                if response.status_code != 200:
                    raise ValueError(f"Failed to download repository: HTTP {response.status_code}")

                await _save_archive(response, temp_path)

        return temp_path
    except httpx.RequestError as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        logger.error("GitHub archive download failed (%s)", type(e).__name__)
        raise ValueError("Network error while downloading the repository")
    except (Exception, asyncio.CancelledError) as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise e


async def download_github_repo_at_commit(
    owner: str,
    repo: str,
    commit_sha: str,
    token: Optional[str] = None
) -> str:
    """
    Downloads a repository snapshot at an exact commit SHA as a ZIP archive.
    URL: https://api.github.com/repos/{owner}/{repo}/zipball/{commit_sha}
    Returns path to downloaded temporary ZIP file.
    """
    if not commit_sha or len(commit_sha) < 7:
        raise ValueError("Valid commit SHA must be provided to download repository at commit.")

    api_url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/zipball/{commit_sha}"
    headers = _build_github_headers(token=token)

    os.makedirs(settings.UPLOAD_DIRECTORY, exist_ok=True)
    temp_path = os.path.join(settings.UPLOAD_DIRECTORY, f"{uuid.uuid4()}_{repo}_{commit_sha[:8]}.zip")

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=60.0) as client:
            async with client.stream("GET", api_url, headers=headers) as response:
                if response.status_code == 404:
                    raise ValueError(f"Repository {owner}/{repo} or commit {commit_sha} not found or is private.")
                if response.status_code != 200:
                    raise ValueError(f"Failed to download repository at commit: HTTP {response.status_code}")

                await _save_archive(response, temp_path)

        return temp_path
    except httpx.RequestError as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        logger.error("GitHub archive download failed (%s)", type(e).__name__)
        raise ValueError("Network error while downloading the repository at commit.")
    except (Exception, asyncio.CancelledError) as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise e

