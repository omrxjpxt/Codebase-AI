import uuid
import pytest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.models.repository import Repository
from app.models.file import File
from app.services.git_provenance_service import (
    compute_git_blob_sha,
    normalize_repo_stored_path,
    verify_stored_snapshot_provenance,
)
from app.services.github_service import evaluate_snapshot_consistency
from tests.conftest import TestSessionLocal


# ---------------------------------------------------------------------------
# 1. Unit Tests: Canonical Git Blob Hashing
# ---------------------------------------------------------------------------

def test_compute_git_blob_sha_empty():
    """Git canonical SHA for an empty blob: sha1('blob 0\0')"""
    empty_sha = compute_git_blob_sha("")
    assert empty_sha == "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


def test_compute_git_blob_sha_hello_world():
    """Git canonical SHA for 'hello world\n': matches git hash-object --stdin"""
    sha = compute_git_blob_sha("hello world\n")
    assert sha == "3b18e512dba79e4c8300dd08aeb37f8e728b8dad"


def test_compute_git_blob_sha_bytes_and_unicode():
    """Supports utf-8 string and raw bytes with identical results."""
    unicode_str = "const greeting = '你好，世界';\n"
    sha_str = compute_git_blob_sha(unicode_str)
    sha_bytes = compute_git_blob_sha(unicode_str.encode("utf-8"))
    assert sha_str == sha_bytes
    assert len(sha_str) == 40


def test_normalize_repo_stored_path():
    """Verifies archive wrapper segment stripping."""
    assert normalize_repo_stored_path("samay-main/pages/index.tsx") == "pages/index.tsx"
    assert normalize_repo_stored_path("pages/index.tsx") == "pages/index.tsx"
    assert normalize_repo_stored_path("samay-main/src/models/poll.ts") == "src/models/poll.ts"


# ---------------------------------------------------------------------------
# 2. Provenance Evaluation: Content Matching vs Mismatch vs Subset
# ---------------------------------------------------------------------------

class DummyFile:
    def __init__(self, path: str, content: str):
        self.path = path
        self.content = content


def test_verify_stored_snapshot_provenance_full_match():
    """When all files in Git tree match stored files with 0 unindexed blobs."""
    files = [
        DummyFile("src/index.ts", "console.log('hello');\n"),
        DummyFile("src/utils.ts", "export const add = (a, b) => a + b;\n"),
    ]
    git_blobs = {
        "src/index.ts": {"sha": compute_git_blob_sha("console.log('hello');\n")},
        "src/utils.ts": {"sha": compute_git_blob_sha("export const add = (a, b) => a + b;\n")},
    }

    report = verify_stored_snapshot_provenance(files, git_blobs)
    assert report["provenance_status"] == "full_snapshot_verified"
    assert report["is_fully_verified"] is True
    assert report["pr_analysis_classification"] == "complete"
    assert report["verified_files_count"] == 2
    assert report["mismatched_files_count"] == 0
    assert report["unstored_blobs_count"] == 0


def test_verify_stored_snapshot_provenance_subset():
    """When stored files match, but Git tree contains additional files (infra/assets)."""
    files = [
        DummyFile("samay-main/src/index.ts", "console.log('hello');\n"),
    ]
    git_blobs = {
        "src/index.ts": {"sha": compute_git_blob_sha("console.log('hello');\n")},
        "Dockerfile": {"sha": compute_git_blob_sha("FROM node:18\n")},
        "compose.yaml": {"sha": compute_git_blob_sha("services:\n")},
    }

    report = verify_stored_snapshot_provenance(files, git_blobs)
    assert report["provenance_status"] == "subset_verified"
    assert report["is_fully_verified"] is False
    assert report["verified_files_count"] == 1
    assert report["unstored_blobs_count"] == 2
    assert "Dockerfile" in report["unstored_blobs"]
    assert "compose.yaml" in report["unstored_blobs"]


def test_verify_stored_snapshot_provenance_content_mismatch():
    """When a stored file has differing content from Git tree blob."""
    files = [
        DummyFile("src/index.ts", "console.log('modified locally');\n"),
    ]
    git_blobs = {
        "src/index.ts": {"sha": compute_git_blob_sha("console.log('original');\n")},
    }

    report = verify_stored_snapshot_provenance(files, git_blobs)
    assert report["provenance_status"] == "content_mismatch"
    assert report["is_fully_verified"] is False
    assert report["pr_analysis_classification"] == "partial"
    assert report["mismatched_files_count"] == 1
    assert report["mismatched_files"][0]["path"] == "src/index.ts"


def test_metadata_equality_cannot_establish_completeness_when_unindexed_files_modified():
    """
    Even if repo.commit_sha == pr.base_sha, if the PR touches files that are not in DB,
    consistency MUST classify as partial_baseline and analysis_classification as partial.
    """
    consistency = evaluate_snapshot_consistency(
        snapshot_sha="a36d01fb96a58dcb024d86f73674e7ea92e038bc",
        pr_base_sha="a36d01fb96a58dcb024d86f73674e7ea92e038bc",
        pr_number=219,
        unindexed_changed_files=[".dockerignore", "Dockerfile", "compose.yaml"]
    )
    assert consistency["status"] == "partial_baseline"
    assert consistency["is_consistent"] is False
    assert consistency["analysis_classification"] == "partial"
    assert "Partial Baseline" in consistency["warning"]


def test_metadata_equality_with_content_mismatch_marks_partial():
    """If provenance verifies content mismatch, consistency marks as partial."""
    consistency = evaluate_snapshot_consistency(
        snapshot_sha="a36d01fb96a58dcb024d86f73674e7ea92e038bc",
        pr_base_sha="a36d01fb96a58dcb024d86f73674e7ea92e038bc",
        pr_number=219,
        provenance_info={"provenance_status": "content_mismatch", "mismatched_files_count": 2}
    )
    assert consistency["status"] == "content_mismatch"
    assert consistency["is_consistent"] is False
    assert consistency["analysis_classification"] == "partial"


# ---------------------------------------------------------------------------
# 3. API Integration Tests: Provenance Endpoint & Non-Destructive Commit Import
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_repository_provenance_endpoint(test_user_a, auth_headers_a):
    """GET /repositories/{id}/provenance returns authoritative tree comparison."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        file_id = uuid.uuid4()
        content = "export const answer = 42;\n"
        blob_sha = compute_git_blob_sha(content)

        async with TestSessionLocal() as session:
            repo = Repository(
                id=repo_id,
                user_id=test_user_a.id,
                name="prov-test-repo",
                github_url="https://github.com/samayapp/samay",
                commit_sha="a36d01fb96a58dcb024d86f73674e7ea92e038bc",
                status="indexed"
            )
            session.add(repo)
            file_obj = File(
                id=file_id,
                repository_id=repo_id,
                path="src/answer.ts",
                language="typescript",
                size=len(content),
                content=content
            )
            session.add(file_obj)
            await session.commit()

        mock_git_blobs = {
            "src/answer.ts": {"sha": blob_sha, "size": len(content)},
            "README.md": {"sha": "1111222233334444555566667777888899990000", "size": 50}
        }
        mock_meta = {"status_code": 200, "total_blobs": 2}

        with patch("app.services.git_provenance_service.fetch_github_git_tree", return_value=(mock_git_blobs, mock_meta)):
            res = await client.get(f"/repositories/{repo_id}/provenance", headers=auth_headers_a)
            assert res.status_code == 200
            data = res.json()
            assert data["provenance_status"] == "subset_verified"
            assert data["verified_files_count"] == 1
            assert "src/answer.ts" in data["verified_files"]
            assert "README.md" in data["unstored_blobs"]


@pytest.mark.asyncio
async def test_import_repository_at_commit_non_destructive(test_user_a, auth_headers_a, tmp_path):
    """POST /repositories/import-commit creates new repository without altering existing data."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create a mock zip file
        import zipfile
        fake_zip = tmp_path / "fake_repo.zip"
        with zipfile.ZipFile(fake_zip, "w") as z:
            z.writestr("test-repo-commit/src/app.py", "print('hello from commit')\n")

        with patch("app.services.github_service.download_github_repo_at_commit", return_value=str(fake_zip)):
            payload = {
                "github_url": "https://github.com/samayapp/samay",
                "commit_sha": "a36d01fb96a58dcb024d86f73674e7ea92e038bc",
                "name": "samay-at-a36d01fb"
            }
            res = await client.post("/repositories/import-commit", headers=auth_headers_a, json=payload)
            assert res.status_code == 201
            data = res.json()
            assert data["name"] == "samay-at-a36d01fb"
            assert data["commit_sha"] == "a36d01fb96a58dcb024d86f73674e7ea92e038bc"
            assert data["github_url"] == "https://github.com/samayapp/samay"
