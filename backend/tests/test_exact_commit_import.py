import os
import uuid
import zipfile
import tempfile
import pytest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.models.repository import Repository
from app.models.file import File
from app.models.chunk import Chunk
from app.models.user import User
from app.services.file_processor import (
    extract_and_scan_zip,
    detect_language,
    is_ignored_path,
    normalize_file_path,
)
from app.services.git_provenance_service import (
    compute_git_blob_sha,
    verify_stored_snapshot_provenance,
    is_binary_or_unsupported_blob,
)
from app.services.repository_service import (
    process_and_store_repository,
    get_repository_readiness,
    generate_embeddings_for_repo,
)
from app.services.github_service import evaluate_snapshot_consistency
from tests.conftest import TestSessionLocal


# ---------------------------------------------------------------------------
# 1. Path Normalization & File Ingestion Unit Tests
# ---------------------------------------------------------------------------

def test_normalize_file_path_wrapper_removal():
    """Verifies that GitHub archive wrapper prefix is safely stripped while canonical path is preserved."""
    wrapper = "owner-repo-a36d01fb"
    assert normalize_file_path(f"{wrapper}/Dockerfile", wrapper_dir=wrapper) == "Dockerfile"
    assert normalize_file_path(f"{wrapper}/.dockerignore", wrapper_dir=wrapper) == ".dockerignore"
    assert normalize_file_path(f"{wrapper}/.github/workflows/linter.yml", wrapper_dir=wrapper) == ".github/workflows/linter.yml"
    assert normalize_file_path(f"{wrapper}/src/styles/global.scss", wrapper_dir=wrapper) == "src/styles/global.scss"
    assert normalize_file_path("src/components/Navbar.tsx", wrapper_dir=wrapper) == "src/components/Navbar.tsx"


def test_detect_language_and_dotfiles():
    """Verifies support for infrastructure, dotfiles, workflows, styles, and binary detection."""
    assert detect_language("Dockerfile") == "Dockerfile"
    assert detect_language("compose.yaml") == "YAML"
    assert detect_language("compose.yml") == "YAML"
    assert detect_language(".dockerignore") == "Dockerignore"
    assert detect_language(".gitignore") == "Gitignore"
    assert detect_language(".env.example") == "Configuration"
    assert detect_language(".eslintrc.js") == "JavaScript"
    assert detect_language(".eslintrc.json") == "JSON"
    assert detect_language("linter.yml") == "YAML"
    assert detect_language("global.scss") == "SCSS"
    assert detect_language("banner.png") == "Binary"
    assert detect_language("icon.ico") == "Binary"
    assert detect_language("archive.zip") == "Binary"


def test_is_ignored_path_policy():
    """Verifies that system caches and node_modules are ignored, while dotfiles and workflows are preserved."""
    # Preserved
    assert not is_ignored_path("Dockerfile")
    assert not is_ignored_path("compose.yaml")
    assert not is_ignored_path(".dockerignore")
    assert not is_ignored_path(".gitignore")
    assert not is_ignored_path(".env.example")
    assert not is_ignored_path(".github/workflows/linter.yml")
    assert not is_ignored_path(".vscode/settings.json")
    assert not is_ignored_path("src/styles/global.scss")

    # Ignored
    assert is_ignored_path("node_modules/pkg/index.js")
    assert is_ignored_path(".git/HEAD")
    assert is_ignored_path(".next/cache/data.json")
    assert is_ignored_path("__pycache__/main.cpython-310.pyc")
    assert is_ignored_path(".DS_Store")
    assert is_ignored_path("public/.DS_Store")


# ---------------------------------------------------------------------------
# 2. Archive Extraction & Binary Handling
# ---------------------------------------------------------------------------

def test_extract_and_scan_zip_with_infra_and_binary():
    """Verifies extraction preserves text files with UTF-8 and marks binaries cleanly without crashing."""
    with tempfile.TemporaryDirectory() as temp_dir:
        zip_path = os.path.join(temp_dir, "test_repo.zip")
        with zipfile.ZipFile(zip_path, "w") as z:
            # GitHub archive wrapper prefix
            z.writestr("test-repo-sha/Dockerfile", "FROM node:18\nCMD ['npm', 'start']\n")
            z.writestr("test-repo-sha/.dockerignore", "node_modules\n.git\n")
            z.writestr("test-repo-sha/.env.example", "PORT=3000\nSECRET=example\n")
            z.writestr("test-repo-sha/.github/workflows/ci.yml", "name: CI\non: [push]\n")
            z.writestr("test-repo-sha/src/styles/app.scss", "$primary: #ff0000;\nbody { color: $primary; }\n")
            z.writestr("test-repo-sha/src/index.ts", "export const app = 1;\n")
            # Binary asset
            z.writestr("test-repo-sha/public/banner.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00")
            # Junk file to be ignored
            z.writestr("test-repo-sha/.DS_Store", b"\x00\x00\x00\x01Bud1")

        extracted = extract_and_scan_zip(zip_path)
        extracted_map = {f["path"]: f for f in extracted}

        assert "Dockerfile" in extracted_map
        assert extracted_map["Dockerfile"]["content"] == "FROM node:18\nCMD ['npm', 'start']\n"
        assert extracted_map["Dockerfile"]["language"] == "Dockerfile"

        assert ".dockerignore" in extracted_map
        assert ".env.example" in extracted_map
        assert ".github/workflows/ci.yml" in extracted_map
        assert "src/styles/app.scss" in extracted_map
        assert "src/index.ts" in extracted_map

        assert "public/banner.png" in extracted_map
        assert extracted_map["public/banner.png"]["is_binary"] is True
        assert extracted_map["public/banner.png"]["content"] is None

        # .DS_Store must be filtered out
        assert ".DS_Store" not in extracted_map


# ---------------------------------------------------------------------------
# 3. Canonical Git Blob Verification
# ---------------------------------------------------------------------------

class DummyFile:
    def __init__(self, path: str, content: str | None, language: str = "TypeScript"):
        self.path = path
        self.content = content
        self.language = language


def test_git_provenance_verification_three_concepts():
    """
    Tests distinction between:
    1. Commit identity verified
    2. Stored content matching commit
    3. Dependency analyzer readiness and PR baseline completeness
    """
    docker_content = "FROM alpine\n"
    app_content = "export const x = 42;\n"
    
    docker_sha = compute_git_blob_sha(docker_content)
    app_sha = compute_git_blob_sha(app_content)

    git_blobs = {
        "Dockerfile": {"sha": docker_sha, "size": len(docker_content)},
        "src/app.ts": {"sha": app_sha, "size": len(app_content)},
        "public/banner.png": {"sha": "20671235b6f88298efd2fa49a425f6aff99314e4", "size": 144809},
        ".DS_Store": {"sha": "6f2557ba8253f53aa2358bbe6ffac22080f70a73", "size": 10244},
    }

    stored_files = [
        DummyFile("Dockerfile", docker_content, "Dockerfile"),
        DummyFile("src/app.ts", app_content, "TypeScript"),
        DummyFile("public/banner.png", None, "Binary"),
    ]

    report = verify_stored_snapshot_provenance(
        stored_files=stored_files,
        git_blobs=git_blobs,
        changed_file_paths=["Dockerfile", "src/app.ts"]
    )

    assert report["commit_identity_verified"] is True
    assert report["stored_content_matches_commit"] is True
    assert report["has_supported_source_content"] is True
    assert report["is_fully_verified"] is True
    assert report["provenance_status"] == "full_source_verified"
    assert report["pr_analysis_classification"] == "complete"
    assert report["mismatched_files_count"] == 0
    assert report["missing_in_git_count"] == 0
    assert report["unstored_source_blobs_count"] == 0
    assert report["binary_unsupported_blobs_count"] == 2  # .DS_Store and banner.png


def test_git_provenance_mismatched_content():
    """Detects content tampering or revision drift."""
    git_blobs = {
        "src/app.ts": {"sha": compute_git_blob_sha("original\n"), "size": 9}
    }
    stored_files = [
        DummyFile("src/app.ts", "modified\n", "TypeScript")
    ]
    report = verify_stored_snapshot_provenance(stored_files, git_blobs)
    assert report["stored_content_matches_commit"] is False
    assert report["is_fully_verified"] is False
    assert report["provenance_status"] == "content_mismatch"
    assert report["mismatched_files_count"] == 1


def test_git_provenance_partial_pr_baseline():
    """Detects when a PR modifies files that are missing from the baseline."""
    git_blobs = {
        "src/app.ts": {"sha": compute_git_blob_sha("app\n"), "size": 4},
        "compose.yaml": {"sha": compute_git_blob_sha("services:\n"), "size": 10},
    }
    # Only app.ts is stored, compose.yaml was omitted
    stored_files = [
        DummyFile("src/app.ts", "app\n", "TypeScript")
    ]
    report = verify_stored_snapshot_provenance(
        stored_files=stored_files,
        git_blobs=git_blobs,
        changed_file_paths=["compose.yaml"]  # PR modifies unstored file
    )
    assert report["is_fully_verified"] is False
    assert report["pr_analysis_classification"] == "partial"
    assert "compose.yaml" in report["unindexed_changed_files"]


# ---------------------------------------------------------------------------
# 4. Repeated Imports & Safe Retries
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repeated_import_retry_idempotency(test_user_a):
    """Verifies that re-importing an existing repository replaces files/chunks safely without duplicates."""
    with tempfile.TemporaryDirectory() as temp_dir:
        zip_path = os.path.join(temp_dir, "repo.zip")
        with zipfile.ZipFile(zip_path, "w") as z:
            z.writestr("repo-v1/index.ts", "export const v = 1;\n")
            z.writestr("repo-v1/README.md", "# V1\n")

        async with TestSessionLocal() as db:
            # 1. Initial import
            repo = await process_and_store_repository(db, test_user_a.id, "retry-test-repo", zip_path)
            repo_id = repo.id
            
            files = (await db.execute(File.__table__.select().where(File.repository_id == repo_id))).fetchall()
            chunks = (await db.execute(Chunk.__table__.select().where(Chunk.repository_id == repo_id))).fetchall()
            assert len(files) == 2
            assert len(chunks) == 2

            # 2. Re-import into same repo_id with updated archive
            with zipfile.ZipFile(zip_path, "w") as z:
                z.writestr("repo-v2/index.ts", "export const v = 2;\n")
                z.writestr("repo-v2/utils.ts", "export const u = 2;\n")
                z.writestr("repo-v2/README.md", "# V2\n")

            repo2 = await process_and_store_repository(db, test_user_a.id, "retry-test-repo", zip_path, repo_id=repo_id)
            assert repo2.id == repo_id

            files_after = (await db.execute(File.__table__.select().where(File.repository_id == repo_id))).fetchall()
            chunks_after = (await db.execute(Chunk.__table__.select().where(Chunk.repository_id == repo_id))).fetchall()
            # Must NOT accumulate duplicate records from previous run
            assert len(files_after) == 3
            assert len(chunks_after) == 3


# ---------------------------------------------------------------------------
# 5. Cross-User Repository Isolation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_exact_commit_import_cross_user_isolation(test_user_a, test_user_b, auth_headers_a, auth_headers_b):
    """Verifies that an imported exact-commit repository is strictly isolated by repository ownership."""
    async with TestSessionLocal() as db:
        repo_a = Repository(user_id=test_user_a.id, name="repo-a-exact", status="indexed", commit_sha="a36d01fb")
        db.add(repo_a)
        await db.commit()
        await db.refresh(repo_a)
        repo_a_id = repo_a.id

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # User B attempting to view User A's repository files or provenance
        res_files = await client.get(
            f"/repositories/{repo_a_id}/files",
            headers=auth_headers_b
        )
        assert res_files.status_code == 404

        res_prov = await client.get(
            f"/repositories/{repo_a_id}/provenance",
            headers=auth_headers_b
        )
        assert res_prov.status_code == 404

        # User A accessing their own repository succeeds
        res_files_a = await client.get(
            f"/repositories/{repo_a_id}/files",
            headers=auth_headers_a
        )
        assert res_files_a.status_code == 200


# ---------------------------------------------------------------------------
# 6. Indexing Readiness vs Provenance Completeness
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_indexing_readiness_vs_provenance_completeness(test_user_a):
    """
    Verifies that indexing readiness (is_indexed=True when all chunks embedded) is distinct
    from Git-tree provenance completeness (which requires Git tree verification).
    """
    async with TestSessionLocal() as db:
        repo = Repository(user_id=test_user_a.id, name="readiness-test", status="completed")
        db.add(repo)
        await db.commit()
        await db.refresh(repo)

        f = File(repository_id=repo.id, path="index.ts", language="TypeScript", size=10, content="const a = 1;")
        db.add(f)
        await db.flush()

        chunk = Chunk(
            repository_id=repo.id,
            file_id=f.id,
            content="const a = 1;",
            metadata_={"chunk_index": 0, "path": "index.ts"},
            embedding=[0.1] * 768,
            embedding_model="gemini-embedding-2"
        )
        db.add(chunk)
        await db.commit()

        # Check indexing readiness
        readiness = await get_repository_readiness(db, repo)
        assert readiness["is_indexed"] is True
        assert readiness["missing_chunks"] == 0
        assert readiness["status"] == "indexed"

        # Check Git-tree provenance when unlinked to GitHub
        consistency = evaluate_snapshot_consistency(
            snapshot_sha=repo.commit_sha,
            pr_base_sha="a36d01fb",
            pr_number=219
        )
        assert consistency["status"] == "unknown_baseline"
        assert consistency["is_consistent"] is False
        assert consistency["analysis_classification"] == "partial"

