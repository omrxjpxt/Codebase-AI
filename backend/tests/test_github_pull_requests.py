import uuid
import pytest
import pytest_asyncio
from unittest.mock import patch, MagicMock
from httpx import AsyncClient, ASGITransport, Response
from fastapi import HTTPException
from sqlalchemy import select

from app.main import app
from app.models.repository import Repository
from app.models.file import File
from app.services.github_service import (
    parse_github_repo_owner_name,
    get_effective_github_token,
    evaluate_snapshot_consistency,
    fetch_github_pull_requests,
    fetch_github_pull_request_diff,
    MAX_DIFF_BYTES,
)
from tests.conftest import TestSessionLocal


# ---------------------------------------------------------------------------
# 1. Unit Tests: GitHub URL and Identifier Parsing
# ---------------------------------------------------------------------------

def test_parse_github_repo_owner_name_valid():
    cases = [
        ("https://github.com/samayapp/samay", ("samayapp", "samay")),
        ("http://github.com/samayapp/samay", ("samayapp", "samay")),
        ("https://www.github.com/samayapp/samay", ("samayapp", "samay")),
        ("https://github.com/samayapp/samay.git", ("samayapp", "samay")),
        ("https://github.com/samayapp/samay/", ("samayapp", "samay")),
        ("samayapp/samay", ("samayapp", "samay")),
        ("git@github.com:samayapp/samay.git", ("samayapp", "samay")),
        ("https://github.com/samayapp/samay/pull/212", ("samayapp", "samay")),
        ("octocat/Hello-World_test.1", ("octocat", "Hello-World_test.1")),
    ]
    for raw, expected in cases:
        owner, repo = parse_github_repo_owner_name(raw)
        assert (owner, repo) == expected, f"Failed parsing: {raw}"


def test_parse_github_repo_owner_name_invalid():
    invalid_cases = [
        "",
        "   ",
        "https://gitlab.com/owner/repo",
        "https://bitbucket.org/owner/repo",
        "http://attacker.com/evil/repo",
        "../traversal/repo",
        "owner/../traversal",
        "owner",
        "https://github.com/",
    ]
    for raw in invalid_cases:
        with pytest.raises(HTTPException) as exc_info:
            parse_github_repo_owner_name(raw)
        assert exc_info.value.status_code == 400


# ---------------------------------------------------------------------------
# 2. Unit Tests: Snapshot Consistency Evaluation
# ---------------------------------------------------------------------------

def test_snapshot_consistency_verified_match():
    base_sha = "c0326cb3db6f54ba9dbba7e1086e24619965a398"
    result = evaluate_snapshot_consistency(snapshot_sha=base_sha, pr_base_sha=base_sha, pr_number=42)
    assert result["status"] == "verified_match"
    assert result["is_consistent"] is True
    assert result["analysis_classification"] == "complete"
    assert result["warning"] is None
    assert "Verified Baseline" in result["explanation"]


def test_snapshot_consistency_commit_mismatch():
    snapshot_sha = "1111111111111111111111111111111111111111"
    base_sha = "2222222222222222222222222222222222222222"
    result = evaluate_snapshot_consistency(snapshot_sha=snapshot_sha, pr_base_sha=base_sha, pr_number=42)
    assert result["status"] == "commit_mismatch"
    assert result["is_consistent"] is False
    assert result["analysis_classification"] == "partial"
    assert result["warning"] is not None
    assert "11111111" in result["warning"]
    assert "22222222" in result["warning"]


def test_snapshot_consistency_unknown_baseline():
    base_sha = "3333333333333333333333333333333333333333"
    result = evaluate_snapshot_consistency(snapshot_sha=None, pr_base_sha=base_sha, pr_number=42)
    assert result["status"] == "unknown_baseline"
    assert result["is_consistent"] is False
    assert result["analysis_classification"] == "partial"
    assert "Unverified Baseline" in result["warning"]


# ---------------------------------------------------------------------------
# 3. Unit Tests: GitHub Token Priority Hierarchy
# ---------------------------------------------------------------------------

def test_get_effective_github_token_priority(monkeypatch):
    mock_user = MagicMock()
    mock_user.github_access_token = "user_oauth_token"

    # 1. Header token overrides user and environment
    token = get_effective_github_token(user=mock_user, header_token="header_token_123")
    assert token == "header_token_123"

    # 2. User token used when header is absent
    token = get_effective_github_token(user=mock_user, header_token=None)
    assert token == "user_oauth_token"

    # 3. Server fallback is disabled by default for user repository operations
    mock_user_empty = MagicMock()
    mock_user_empty.github_access_token = None
    monkeypatch.setenv("GITHUB_TOKEN", "server_env_token")
    token_default = get_effective_github_token(user=mock_user_empty, header_token=None, allow_server_fallback=False)
    assert token_default is None

    # Server fallback only enabled when explicitly authorized
    token_allowed = get_effective_github_token(user=mock_user_empty, header_token=None, allow_server_fallback=True)
    assert token_allowed == "server_env_token"


# ---------------------------------------------------------------------------
# 4. Unit Tests: GitHub API Error Handling & Rate Limiting
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_github_pull_requests_rate_limit_handling():
    mock_response = MagicMock()
    mock_response.status_code = 403
    mock_response.headers = {
        "x-ratelimit-remaining": "0",
        "x-ratelimit-reset": "1700000000"
    }

    with patch("httpx.AsyncClient.get", return_value=mock_response):
        with pytest.raises(HTTPException) as exc_info:
            await fetch_github_pull_requests("samayapp", "samay")
        assert exc_info.value.status_code == 429
        assert "rate limit exceeded" in exc_info.value.detail


@pytest.mark.asyncio
async def test_fetch_github_pull_requests_not_found():
    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_response.headers = {}

    with patch("httpx.AsyncClient.get", return_value=mock_response):
        with pytest.raises(HTTPException) as exc_info:
            await fetch_github_pull_requests("nonexistent-org", "nonexistent-repo")
        assert exc_info.value.status_code == 404
        assert "not found on GitHub" in exc_info.value.detail


@pytest.mark.asyncio
async def test_fetch_github_pull_request_diff_size_limit():
    mock_meta_res = MagicMock()
    mock_meta_res.status_code = 200
    mock_meta_res.json.return_value = {
        "number": 1,
        "title": "Large PR",
        "state": "open",
        "html_url": "https://github.com/samayapp/samay/pull/1",
        "base": {"ref": "main", "sha": "a" * 40},
        "head": {"ref": "feature", "sha": "b" * 40},
    }

    mock_diff_res = MagicMock()
    mock_diff_res.status_code = 200
    # Over 500 KB payload
    mock_diff_res.text = "x" * (MAX_DIFF_BYTES + 1024)

    with patch("httpx.AsyncClient.get", side_effect=[mock_meta_res, mock_diff_res]):
        with pytest.raises(HTTPException) as exc_info:
            await fetch_github_pull_request_diff("samayapp", "samay", 1)
        assert exc_info.value.status_code == 413
        assert "exceeds maximum allowed size" in exc_info.value.detail


# ---------------------------------------------------------------------------
# 5. Integration Tests: Repository GitHub Linking Endpoint
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repository_github_link_flow(test_user_a, test_user_b, auth_headers_a, auth_headers_b):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create a repo under user A
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(
                id=repo_id,
                user_id=test_user_a.id,
                name="user-a-repo",
                status="indexed",
                summary="User A repo"
            )
            session.add(repo)
            await session.commit()

        # 1. User B tries to link user A's repository -> 404 access denied
        res_b = await client.patch(
            f"/repositories/{repo_id}/github-link",
            headers=auth_headers_b,
            json={"github_url": "https://github.com/samayapp/samay"}
        )
        assert res_b.status_code == 404

        # 2. User A links repository with canonical URL and explicit commit SHA
        res_a = await client.patch(
            f"/repositories/{repo_id}/github-link",
            headers=auth_headers_a,
            json={
                "github_url": "samayapp/samay",
                "commit_sha": "c0326cb3db6f54ba9dbba7e1086e24619965a398"
            }
        )
        assert res_a.status_code == 200
        data = res_a.json()
        assert data["github_url"] == "https://github.com/samayapp/samay"
        assert data["commit_sha"] == "c0326cb3db6f54ba9dbba7e1086e24619965a398"

        # Verify DB persistence
        async with TestSessionLocal() as session:
            updated_repo = (await session.execute(
                select(Repository).where(Repository.id == repo_id)
            )).scalar_one()
            assert updated_repo.github_url == "https://github.com/samayapp/samay"
            assert updated_repo.commit_sha == "c0326cb3db6f54ba9dbba7e1086e24619965a398"


# ---------------------------------------------------------------------------
# 6. Integration Tests: Read-Only PR Discovery Endpoint
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repository_github_pulls_endpoint(test_user_a, test_user_b, auth_headers_a, auth_headers_b):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(
                id=repo_id,
                user_id=test_user_a.id,
                name="test-pr-repo",
                github_url="https://github.com/samayapp/samay",
                commit_sha="c0326cb3db6f54ba9dbba7e1086e24619965a398",
                status="indexed"
            )
            session.add(repo)
            await session.commit()

        # Mock GitHub API response for PRs
        mock_gh_prs = [
            {
                "number": 212,
                "title": "Adding bottom nav buttons for mobile",
                "state": "open",
                "html_url": "https://github.com/samayapp/samay/pull/212",
                "created_at": "2026-03-01T12:00:00Z",
                "updated_at": "2026-03-02T12:00:00Z",
                "draft": False,
                "author": {"login": "contributor1", "avatar_url": "https://avatar.url"},
                "base": {"ref": "main", "sha": "c0326cb3db6f54ba9dbba7e1086e24619965a398", "label": "main"},
                "head": {"ref": "feature-nav", "sha": "f893e4ad55555555555555555555555555555555", "label": "nav"},
                "snapshot_consistency": {
                    "status": "verified_match",
                    "is_consistent": True,
                    "snapshot_sha": "c0326cb3db6f54ba9dbba7e1086e24619965a398",
                    "pr_base_sha": "c0326cb3db6f54ba9dbba7e1086e24619965a398",
                    "warning": None,
                    "analysis_classification": "complete"
                }
            },
            {
                "number": 215,
                "title": "Improving voter page",
                "state": "open",
                "html_url": "https://github.com/samayapp/samay/pull/215",
                "created_at": "2026-03-03T12:00:00Z",
                "updated_at": "2026-03-04T12:00:00Z",
                "draft": False,
                "author": {"login": "contributor2"},
                "base": {"ref": "main", "sha": "diff_sha_99999999999999999999999999999999", "label": "main"},
                "head": {"ref": "voter", "sha": "head_sha_88888888888888888888888888888888", "label": "voter"},
                "snapshot_consistency": {
                    "status": "commit_mismatch",
                    "is_consistent": False,
                    "snapshot_sha": "c0326cb3db6f54ba9dbba7e1086e24619965a398",
                    "pr_base_sha": "diff_sha_99999999999999999999999999999999",
                    "warning": "Snapshot Mismatch",
                    "analysis_classification": "partial"
                }
            }
        ]
        meta = {"rate_limit_remaining": 59, "rate_limit_reset": 1700000000, "page": 1, "per_page": 20}

        # 1. User B cannot list User A's repository PRs
        res_b = await client.get(f"/repositories/{repo_id}/github/pulls", headers=auth_headers_b)
        assert res_b.status_code == 404

        # 2. User A successfully lists PRs with snapshot consistency
        with patch("app.api.routers.repositories.fetch_github_pull_requests", return_value=(mock_gh_prs, meta)):
            res_a = await client.get(f"/repositories/{repo_id}/github/pulls", headers=auth_headers_a)
            assert res_a.status_code == 200
            data = res_a.json()
            assert data["github_repo"] == "samayapp/samay"
            assert data["total_count"] == 2
            assert data["rate_limit_remaining"] == 59

            # PR 212 matches repo.commit_sha -> verified_match
            pr212 = data["pull_requests"][0]
            assert pr212["number"] == 212
            assert pr212["snapshot_consistency"]["status"] == "verified_match"
            assert pr212["snapshot_consistency"]["is_consistent"] is True

            # PR 215 differs from repo.commit_sha -> commit_mismatch
            pr215 = data["pull_requests"][1]
            assert pr215["number"] == 215
            assert pr215["snapshot_consistency"]["status"] == "commit_mismatch"
            assert pr215["snapshot_consistency"]["is_consistent"] is False


# ---------------------------------------------------------------------------
# 7. Integration Tests: PR Impact Analysis with Consistency Binding
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repository_github_pull_analyze_flow(test_user_a, auth_headers_a):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        file_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(
                id=repo_id,
                user_id=test_user_a.id,
                name="samay-test-repo",
                github_url="https://github.com/samayapp/samay",
                commit_sha="c0326cb3db6f54ba9dbba7e1086e24619965a398",
                status="indexed"
            )
            session.add(repo)
            file_obj = File(
                id=file_id,
                repository_id=repo_id,
                path="src/components/Layout.tsx",
                language="typescript",
                size=120,
                content="export const Layout = () => { return <div>Layout</div>; };"
            )
            session.add(file_obj)
            await session.commit()

        mock_meta = {
            "number": 212,
            "title": "Adding bottom nav buttons for mobile",
            "state": "open",
            "html_url": "https://github.com/samayapp/samay/pull/212",
            "author": "contributor1",
            "base_ref": "main",
            "base_sha": "c0326cb3db6f54ba9dbba7e1086e24619965a398",
            "head_ref": "feature-nav",
            "head_sha": "f893e4ad55555555555555555555555555555555",
        }

        sample_diff = """diff --git a/src/components/Layout.tsx b/src/components/Layout.tsx
index 1111111..2222222 100644
--- a/src/components/Layout.tsx
+++ b/src/components/Layout.tsx
@@ -1,3 +1,4 @@
 export const Layout = () => {
+  // Added bottom nav
   return <div>Layout</div>;
 };
"""

        with patch("app.api.routers.repositories.fetch_github_pull_request_diff", return_value=(sample_diff, mock_meta)):
            res = await client.post(
                f"/repositories/{repo_id}/github/pulls/212/analyze",
                headers=auth_headers_a,
                json={"include_ai_explanation": False}
            )
            assert res.status_code == 200
            data = res.json()

            # Verify response schema binding
            assert "change_set_id" in data
            assert data["change_set_id"].startswith("cs_")
            assert data["analysis_completeness"] == "complete"

            pr_meta = data["pr_metadata"]
            assert pr_meta is not None
            assert pr_meta["pr_number"] == 212
            assert pr_meta["base_sha"] == "c0326cb3db6f54ba9dbba7e1086e24619965a398"
            assert pr_meta["head_sha"] == "f893e4ad55555555555555555555555555555555"
            assert pr_meta["is_consistent"] is True
            assert pr_meta["snapshot_consistency_status"] == "verified_match"

            # Changed files properly parsed
            changed_paths = [f["path"] for f in data["changed_files"]]
            assert "src/components/Layout.tsx" in changed_paths


# ---------------------------------------------------------------------------
# 8. Integration Tests: Snapshot Mismatch Marks Analysis Partial
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repository_github_pull_mismatch_marks_partial(test_user_a, auth_headers_a):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(
                id=repo_id,
                user_id=test_user_a.id,
                name="samay-mismatch-repo",
                github_url="https://github.com/samayapp/samay",
                commit_sha="old_snapshot_sha_111111111111111111111111",
                status="indexed"
            )
            session.add(repo)
            file_obj = File(
                id=uuid.uuid4(),
                repository_id=repo_id,
                path="src/components/Layout.tsx",
                language="typescript",
                size=50,
                content="export const Layout = () => null;"
            )
            session.add(file_obj)
            await session.commit()

        # PR branches from a different base SHA
        mock_meta = {
            "number": 218,
            "title": "feat: add docker for self-hosting",
            "state": "open",
            "html_url": "https://github.com/samayapp/samay/pull/218",
            "author": "contributor",
            "base_ref": "main",
            "base_sha": "c92b3e8e99999999999999999999999999999999",
            "head_ref": "docker",
            "head_sha": "4437d30f88888888888888888888888888888888",
        }
        sample_diff = "diff --git a/Dockerfile b/Dockerfile\nnew file mode 100644\n@@ -0,0 +1,5 @@\n+FROM node:18\n"

        with patch("app.api.routers.repositories.fetch_github_pull_request_diff", return_value=(sample_diff, mock_meta)):
            res = await client.post(
                f"/repositories/{repo_id}/github/pulls/218/analyze",
                headers=auth_headers_a,
                json={"include_ai_explanation": False}
            )
            assert res.status_code == 200
            data = res.json()

            # Mismatch classified as partial
            assert data["analysis_completeness"] == "partial"
            pr_meta = data["pr_metadata"]
            assert pr_meta["is_consistent"] is False
            assert pr_meta["snapshot_consistency_status"] == "commit_mismatch"
            assert "Snapshot Mismatch" in pr_meta["consistency_warning"]

            # Prominent warning injected into limitations list
            assert any("Snapshot Mismatch" in lim for lim in data["limitations"])



# ---------------------------------------------------------------------------
# 9. User GitHub Token Endpoint (Server-Side Storage Only)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_user_github_token_endpoint(test_user_a, auth_headers_a):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Set token
        dummy_tok = f"{'ghp_'}{'secret_token_123456789'}"
        res_set = await client.post(
            "/auth/github-token",
            headers=auth_headers_a,
            json={"token": dummy_tok}
        )
        assert res_set.status_code == 200
        data_set = res_set.json()
        assert data_set["has_token"] is True
        # Ensure secret token is NEVER exposed in the JSON response
        assert dummy_tok not in str(data_set)


        # Clear token
        res_clear = await client.post(
            "/auth/github-token",
            headers=auth_headers_a,
            json={"token": None}
        )
        assert res_clear.status_code == 200
        assert res_clear.json()["has_token"] is False
