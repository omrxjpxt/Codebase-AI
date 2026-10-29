import asyncio
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select, delete

from app.core.config import settings
from app.core.budget_config import MODEL_PRICING, estimate_token_count, estimate_operation_cost
from app.db.database import AsyncSessionLocal
from app.models.budget import ApiUsageLedger
from app.models.chunk import Chunk
from app.models.repository import Repository
from app.services.budget_service import BudgetService
from app.services.gemini_service import gemini_service
from app.services.change_set_service import (
    generate_fallback_static_explanation,
    generate_change_set_explanation,
)


# ---------------------------------------------------------------------------
# 1. Secret Scanning & Credential Hygiene Tests
# ---------------------------------------------------------------------------

def test_precommit_hook_detects_staged_secret_in_isolated_repo(tmp_path):
    """
    Verify that secret_scan.py detects high-entropy or token patterns in staged diffs
    and returns non-zero without printing the secret value.
    """
    repo_dir = tmp_path / "test_repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.local"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Test Runner"], cwd=repo_dir, check=True)

    # Copy secret_scan.py to the temp dir
    scan_script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "secret_scan.py"))

    # Create a file with a synthetic fake token (constructed dynamically so this test file is not flagged)
    prefix = "gh" + "p_"
    dummy_secret = prefix + ("9" * 36)
    leak_file = repo_dir / "service_test.py"
    leak_file.write_text(f'GITHUB_TOKEN = "{dummy_secret}"\n')

    subprocess.run(["git", "add", "service_test.py"], cwd=repo_dir, check=True)

    # Run the scanner on staged changes
    result = subprocess.run(
        [sys.executable, scan_script, "--staged"],
        cwd=repo_dir,
        capture_output=True,
        text=True
    )

    assert result.returncode != 0, f"Expected non-zero exit code when secret is staged, got {result.returncode}"
    assert "SECURITY VIOLATION" in result.stdout or "Potential secret" in result.stdout
    # Security requirement: Never print the detected secret value in error output
    assert dummy_secret not in result.stdout
    assert dummy_secret not in result.stderr


def test_scanner_fails_closed_when_scanning_invalid_git_ref(tmp_path):
    """
    Ensure the secret scanner fails closed (exit code 1) instead of silently passing
    if an error occurs.
    """
    scan_script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "secret_scan.py"))
    # Run in a non-git directory with --staged
    result = subprocess.run(
        [sys.executable, scan_script, "--staged"],
        cwd=tmp_path,
        capture_output=True,
        text=True
    )
    # Must fail closed with non-zero exit code
    assert result.returncode != 0


def test_gitleaksignore_historical_baseline_contains_no_broad_wildcards():
    """
    Verify .gitleaksignore contains only specific commit fingerprints, not broad path exclusions.
    """
    ignore_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".gitleaksignore"))
    assert os.path.exists(ignore_file), "Expected .gitleaksignore to exist"

    with open(ignore_file, "r") as f:
        lines = [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]

    for line in lines:
        # Every entry must be a specific commit-pinned fingerprint, never a path wildcard
        assert not line.startswith("*"), f"Broad wildcard not allowed in .gitleaksignore: {line}"
        assert "**" not in line, f"Path glob not allowed in .gitleaksignore: {line}"
        assert ":" in line, f"Expected fingerprint:rule format in .gitleaksignore: {line}"


def test_sensitive_files_are_ignored_and_not_tracked():
    """
    Verify that .env, backend/.env, backups, and private keys are ignored by git
    and not tracked in the current working tree.
    """
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

    # Test git check-ignore
    test_paths = [
        ".env",
        "backend/.env",
        "backend/.env.local",
        "scratch/test.dump",
        "keys/private.pem",
    ]
    for rel_path in test_paths:
        res = subprocess.run(
            ["git", "check-ignore", rel_path],
            cwd=project_root,
            capture_output=True,
            text=True
        )
        assert res.returncode == 0, f"Expected {rel_path} to be ignored by .gitignore"

    # Verify no tracked files match dangerous credential paths
    ls_res = subprocess.run(
        ["git", "ls-files", "*.env*", "**/*.env*"],
        cwd=project_root,
        capture_output=True,
        text=True
    )
    tracked_env_files = [
        f for f in ls_res.stdout.splitlines()
        if f and not f.endswith(".example")
    ]
    assert len(tracked_env_files) == 0, f"Dangerous .env files are tracked in git: {tracked_env_files}"


# ---------------------------------------------------------------------------
# 2. Hard Spending Limits, Budgets & Reservation Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_request_over_spending_limit_rejected_before_provider_called():
    """
    A request exceeding MAX_REQUEST_ESTIMATED_COST_USD must be rejected with 429
    before calling the provider client.
    """
    mock_client = MagicMock()
    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(settings, "MAX_REQUEST_ESTIMATED_COST_USD", 0.0001):

        huge_prompt = "code analysis task " * 1000  # large enough to exceed $0.0001

        with pytest.raises(HTTPException) as exc_info:
            await gemini_service.generate_content(huge_prompt)

        assert exc_info.value.status_code == 429
        assert "exceeds the single-request maximum limit" in exc_info.value.detail
        # Provider client must NOT have been called
        mock_client.models.generate_content.assert_not_called()


@pytest.mark.asyncio
async def test_global_daily_budget_exhaustion_blocks_next_request(db_session):
    """
    When daily spend meets or exceeds DAILY_AI_BUDGET_USD, subsequent requests are blocked.
    """
    # Create an artificial ledger entry that exhausts the daily budget
    dummy_id = uuid.uuid4()
    exhaust_entry = ApiUsageLedger(
        id=dummy_id,
        user_id=None,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="chat",
        status="completed",
        prompt_tokens=100000,
        completion_tokens=20000,
        total_tokens=120000,
        estimated_cost_usd=15.00,
        actual_cost_usd=15.00,
    )
    db_session.add(exhaust_entry)
    await db_session.commit()

    mock_client = MagicMock()
    try:
        with patch.object(gemini_service, "_get_client", return_value=mock_client), \
             patch.object(settings, "DAILY_AI_BUDGET_USD", 10.00):

            with pytest.raises(HTTPException) as exc_info:
                await gemini_service.generate_content("test prompt")

            assert exc_info.value.status_code == 429
            assert "Daily AI budget exhausted" in exc_info.value.detail
            mock_client.models.generate_content.assert_not_called()
    finally:
        # Clean up the test ledger entry
        await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == dummy_id))
        await db_session.commit()


@pytest.mark.asyncio
async def test_concurrent_reservations_prevent_budget_overrun(db_session):
    """
    Concurrent requests near the budget cap cannot cause race conditions.
    Only requests that fit within remaining budget can succeed.
    """
    # Clean previous records for a clean slate
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.operation_type == "concurrency_test"))
    await db_session.commit()

    created_ids = []
    try:
        with patch.object(settings, "DAILY_AI_BUDGET_USD", 0.00002):
            async def try_reserve():
                try:
                    res = await BudgetService.reserve_budget(
                        model=settings.CHAT_MODEL,
                        operation_type="concurrency_test",
                        input_text="A short concurrency test string"
                    )
                    created_ids.append(res.reservation_id)
                    return True
                except HTTPException as e:
                    if e.status_code == 429:
                        return False
                    raise

            # Launch 8 simultaneous requests
            results = await asyncio.gather(*[try_reserve() for _ in range(8)])

            success_count = sum(1 for r in results if r is True)
            blocked_count = sum(1 for r in results if r is False)

            # At most 1 should have succeeded because budget is set tiny (0.00002)
            assert success_count <= 1
            assert blocked_count >= 7
    finally:
        if created_ids:
            await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id.in_(created_ids)))
            await db_session.commit()


@pytest.mark.asyncio
async def test_failed_provider_call_releases_reservation(db_session):
    """
    Under Phase 11.3 reconciliation, an ambiguous provider failure (like 503 internal error)
    does not release to zero cost; it is marked 'uncertain' and holds estimated cost.
    """
    from unittest.mock import AsyncMock
    mock_client = MagicMock()
    mock_client.aio.models.generate_content = AsyncMock(side_effect=RuntimeError("Provider 503 internal failure"))

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        with pytest.raises(HTTPException) as exc_info:
            await gemini_service.generate_content("test failure handling")
        assert exc_info.value.status_code == 500

    # Verify that the reservation was marked 'uncertain' and retained estimated cost
    async with AsyncSessionLocal() as session:
        stmt = (
            select(ApiUsageLedger)
            .where(ApiUsageLedger.operation_type == "text_generation")
            .order_by(ApiUsageLedger.created_at.desc())
            .limit(1)
        )
        ledger_entry = (await session.execute(stmt)).scalar_one_or_none()
        assert ledger_entry is not None
        assert ledger_entry.status == "uncertain"
        assert ledger_entry.actual_cost_usd == ledger_entry.estimated_cost_usd
        assert ledger_entry.actual_cost_usd > 0.0

        # Clean up
        await session.delete(ledger_entry)
        await session.commit()


@pytest.mark.asyncio
async def test_emergency_kill_switch_blocks_paid_calls():
    """
    When AI_SPENDING_KILL_SWITCH is enabled, all calls to generate_content,
    embed_contents_batch, and streaming fail with 503 Service Unavailable.
    """
    mock_client = MagicMock()
    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(settings, "AI_SPENDING_KILL_SWITCH", True):

        # Test generate_content
        with pytest.raises(HTTPException) as exc_gen:
            await gemini_service.generate_content("hello")
        assert exc_gen.value.status_code == 503
        assert "emergency" in exc_gen.value.detail.lower()

        # Test embed_contents_batch
        with pytest.raises(HTTPException) as exc_emb:
            await gemini_service.embed_contents_batch(["code chunk 1", "code chunk 2"])
        assert exc_emb.value.status_code == 503
        assert "emergency" in exc_emb.value.detail.lower()

        # Ensure no provider calls occurred
        mock_client.models.generate_content.assert_not_called()


@pytest.mark.asyncio
async def test_duplicate_indexing_requests_rejected(client, test_repo, auth_headers_a, db_session):
    """
    Calling reindex on a repository currently in 'indexing' status returns HTTP 409 Conflict.
    """
    repo_id = test_repo["repo"].id
    stmt = select(Repository).where(Repository.id == repo_id)
    repo = (await db_session.execute(stmt)).scalar_one()
    repo.status = "indexing"
    await db_session.commit()

    resp = await client.post(f"/repositories/{repo_id}/reindex", headers=auth_headers_a)
    assert resp.status_code == 409
    assert "currently being indexed" in resp.json()["detail"]

    # Restore status
    repo.status = "indexed"
    await db_session.commit()


@pytest.mark.asyncio
async def test_full_repo_reindexing_requires_confirmation_when_over_limit(
    client, test_repo, auth_headers_a, db_session
):
    """
    Repositories with chunk count exceeding MAX_FREE_REINDEX_CHUNKS require
    explicit confirmation via ?confirm=true to prevent accidental spending.
    """
    repo = test_repo["repo"]
    file_obj = test_repo["file"]

    # Insert 160 dummy chunks (exceeding default 150 safe limit)
    extra_chunks = [
        Chunk(
            id=uuid.uuid4(),
            repository_id=repo.id,
            file_id=file_obj.id,
            content=f"dummy code chunk content {i}",
            embedding_model="dummy-model",
            metadata_={"chunk_index": i + 10}
        )
        for i in range(160)
    ]
    db_session.add_all(extra_chunks)
    await db_session.commit()

    try:
        # 1. Without confirmation: must be rejected with 400
        resp = await client.post(
            f"/repositories/{repo.id}/reindex",
            headers=auth_headers_a
        )
        assert resp.status_code == 400
        assert "exceeds safe limit" in resp.json()["detail"]
        assert "confirm=true" in resp.json()["detail"]

        # 2. With confirmation and background task mocked: must succeed
        with patch("app.api.routers.repositories.generate_embeddings_for_repo"):
            resp_confirmed = await client.post(
                f"/repositories/{repo.id}/reindex?confirm=true",
                headers=auth_headers_a
            )
            assert resp_confirmed.status_code == 200
            assert resp_confirmed.json()["status"] == "indexing"
    finally:
        # Clean up dummy chunks
        chunk_ids = [c.id for c in extra_chunks]
        await db_session.execute(delete(Chunk).where(Chunk.id.in_(chunk_ids)))
        repo.status = "indexed"
        await db_session.commit()


@pytest.mark.asyncio
async def test_static_analysis_remains_functional_when_ai_is_disabled():
    """
    When Gemini is disabled or fails, generate_change_set_explanation
    generates deterministic AST blast radius and risk scoring without AI.
    """
    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", True):
        explanation = await generate_change_set_explanation(
            change_set_id="cs-test-123",
            changed_files=[
                {
                    "path": "src/api.py",
                    "changed_symbols": ["handle_request"],
                    "is_public_api_modified": True,
                    "operational_risks": []
                }
            ],
            merged_dependents=[
                {"path": "src/client.py", "reason": "imports handle_request"}
            ],
            risk_info={"risk_level": "LOW", "score": 15, "code_impact_score": 10, "operational_risk_score": 5},
            suggested_tests=[]
        )

        assert explanation is not None
        assert explanation["validation_status"] == "fallback_kill_switch_active"
        assert "Proposed changes affect 1 file(s)" in explanation["summary"]
        assert "handle_request" in explanation["summary"]


def test_api_usage_ledger_never_stores_credentials_or_prompts():
    """
    Verify the schema of ApiUsageLedger to ensure no sensitive columns exist
    (no prompt text, no authorization headers, no credentials).
    """
    column_names = {c.name for c in ApiUsageLedger.__table__.columns}

    # Forbidden sensitive columns
    forbidden = {"prompt", "prompt_text", "api_key", "token", "auth", "headers", "secret", "password"}
    overlap = forbidden.intersection(column_names)
    assert not overlap, f"Forbidden columns found in ApiUsageLedger: {overlap}"

    # Required safe columns
    assert "provider" in column_names
    assert "model" in column_names
    assert "operation_type" in column_names
    assert "prompt_tokens" in column_names
    assert "completion_tokens" in column_names
    assert "total_tokens" in column_names
    assert "estimated_cost_usd" in column_names
    assert "actual_cost_usd" in column_names
    assert "status" in column_names


@pytest.mark.asyncio
async def test_budget_summary_and_pricing_endpoints(client, auth_headers_a):
    """
    Verify GET /budget/summary and GET /budget/pricing endpoints.
    """
    summary_resp = await client.get("/budget/summary", headers=auth_headers_a)
    assert summary_resp.status_code == 200
    data = summary_resp.json()
    assert "daily" in data
    assert "monthly" in data
    assert "kill_switch_active" in data
    assert "alert_tier" in data

    pricing_resp = await client.get("/budget/pricing", headers=auth_headers_a)
    assert pricing_resp.status_code == 200
    pricing_data = pricing_resp.json()
    assert pricing_data["provider"] == "google_genai"
    assert "pricing" in pricing_data
    assert "limits" in pricing_data


# ---------------------------------------------------------------------------
# 4. Phase 11.3: Cost Reconciliation & Ambiguous Provider Outcome Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_failure_before_dispatch_releases_reservation_at_zero_cost(db_session):
    """
    Client-side validation error or pre-dispatch exception must release
    the reservation at zero cost.
    """
    pre_spend = (await BudgetService.get_current_spending())["daily_spend"]

    with patch.object(
        gemini_service,
        "_generate_content_raw",
        side_effect=ValueError("Invalid input structure before dispatch")
    ):
        with pytest.raises(HTTPException) as exc_info:
            await gemini_service.generate_content(
                contents="test query",
                model=settings.CHAT_MODEL,
                operation_type="unit_test_pre_dispatch",
            )
        assert exc_info.value.status_code == 500

    # Verify latest ledger entry was released with zero cost
    stmt = (
        select(ApiUsageLedger)
        .where(ApiUsageLedger.operation_type == "unit_test_pre_dispatch")
        .order_by(ApiUsageLedger.created_at.desc())
    )
    res = await db_session.execute(stmt)
    entry = res.scalars().first()
    assert entry is not None
    assert entry.status == "released"
    assert entry.actual_cost_usd == 0.0

    post_spend = (await BudgetService.get_current_spending())["daily_spend"]
    assert abs(post_spend - pre_spend) < 1e-6


@pytest.mark.asyncio
async def test_confirmed_non_billable_provider_error_releases_reservation(db_session):
    """
    Confirmed provider rejections (400, 401, 403, 429) do not generate billed
    completion tokens and must release reservations at zero cost.
    """
    import httpx
    from google.genai.errors import APIError

    pre_spend = (await BudgetService.get_current_spending())["daily_spend"]

    with patch.object(
        gemini_service,
        "_generate_content_raw",
        side_effect=APIError(400, "INVALID_ARGUMENT: Bad token sequence")
    ):
        with pytest.raises(HTTPException) as exc_info:
            await gemini_service.generate_content(
                contents="test invalid query",
                model=settings.CHAT_MODEL,
                operation_type="unit_test_400_rejection",
            )
        assert exc_info.value.status_code == 502
        assert "400" in exc_info.value.detail

    stmt = (
        select(ApiUsageLedger)
        .where(ApiUsageLedger.operation_type == "unit_test_400_rejection")
        .order_by(ApiUsageLedger.created_at.desc())
    )
    res = await db_session.execute(stmt)
    entry = res.scalars().first()
    assert entry is not None
    assert entry.status == "released"
    assert entry.actual_cost_usd == 0.0

    post_spend = (await BudgetService.get_current_spending())["daily_spend"]
    assert abs(post_spend - pre_spend) < 1e-6


@pytest.mark.asyncio
async def test_timeout_with_unknown_provider_outcome_retains_estimated_cost(db_session):
    """
    When an HTTP timeout occurs post-dispatch, the provider may have completed
    execution and recorded billable tokens remotely. The reservation MUST NOT
    be released to zero; it must be marked 'uncertain' and hold estimated cost.
    """
    import httpx

    with patch.object(
        gemini_service,
        "_generate_content_raw",
        side_effect=httpx.ReadTimeout("Remote connection timed out after 30s")
    ):
        with pytest.raises(HTTPException) as exc_info:
            await gemini_service.generate_content(
                contents="large query triggering timeout",
                model=settings.CHAT_MODEL,
                operation_type="unit_test_timeout_uncertain",
            )
        assert exc_info.value.status_code == 504

    stmt = (
        select(ApiUsageLedger)
        .where(ApiUsageLedger.operation_type == "unit_test_timeout_uncertain")
        .order_by(ApiUsageLedger.created_at.desc())
    )
    res = await db_session.execute(stmt)
    entry = res.scalars().first()
    assert entry is not None
    assert entry.status == "uncertain"
    # Cost must be retained as the estimated cost rather than 0.0
    assert entry.actual_cost_usd == entry.estimated_cost_usd
    assert entry.actual_cost_usd > 0.0

    # Ensure get_current_spending reflects the uncertain spend
    spending = await BudgetService.get_current_spending()
    assert spending["uncertain_count"] >= 1
    assert spending["uncertain_spend"] >= entry.actual_cost_usd


@pytest.mark.asyncio
async def test_uncertain_reservation_blocks_subsequent_request_when_budget_cap_reached(db_session):
    """
    Uncertain reservations must count against the daily budget cap, preventing
    a loophole where timed-out requests bypass financial controls.
    """
    # Create an artificial uncertain reservation reaching the daily budget ($10.00)
    fake_id = uuid.uuid4()
    huge_uncertain_entry = ApiUsageLedger(
        id=fake_id,
        user_id=None,
        repository_id=None,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="unit_test_simulated_uncertain_overage",
        status="uncertain",
        prompt_tokens=50000,
        completion_tokens=20000,
        total_tokens=70000,
        estimated_cost_usd=10.00,
        actual_cost_usd=10.00,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(huge_uncertain_entry)
    await db_session.commit()

    try:
        # A new request costing ~$0.0004 should fail because $10.00 + cost > $10.00
        with pytest.raises(HTTPException) as exc_info:
            await BudgetService.reserve_budget(
                model=settings.CHAT_MODEL,
                operation_type="test_blocked_by_uncertain",
                estimated_input_text="A" * 5000,
                estimated_output_tokens=1000,
            )
        assert exc_info.value.status_code == 429
        assert "Daily AI budget exhausted" in exc_info.value.detail
    finally:
        await db_session.delete(huge_uncertain_entry)
        await db_session.commit()


@pytest.mark.asyncio
async def test_partial_streaming_failure_records_actual_tokens_generated(db_session):
    """
    When streaming fails mid-generation after yielding chunks, the service
    records actual tokens generated up to that point rather than releasing to $0.
    """
    import httpx

    class MockChunk:
        def __init__(self, text):
            self.text = text

    async def mock_stream_generator():
        yield MockChunk("Chunk 1: Initializing response. ")
        yield MockChunk("Chunk 2: Detailed architecture insight. ")
        raise httpx.RemoteProtocolError("Connection broken by peer mid-stream")

    async def mock_generate_stream(*args, **kwargs):
        return mock_stream_generator()

    mock_client = MagicMock()
    mock_client.aio.models.generate_content_stream = mock_generate_stream

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        chunks_received = []
        with pytest.raises(HTTPException) as exc_info:
            async for chunk in gemini_service.generate_content_stream(
                contents="streaming prompt",
                model=settings.CHAT_MODEL,
            ):
                chunks_received.append(chunk)

        assert len(chunks_received) == 2
        assert exc_info.value.status_code in {500, 502, 504}

    # Verify ledger has recorded completed status with actual tokens for yielded text
    stmt = (
        select(ApiUsageLedger)
        .where(ApiUsageLedger.operation_type == "chat_stream")
        .order_by(ApiUsageLedger.created_at.desc())
    )
    res = await db_session.execute(stmt)
    entry = res.scalars().first()
    assert entry is not None
    assert entry.status == "completed"
    assert entry.completion_tokens > 0
    assert entry.actual_cost_usd > 0.0


def test_kill_switch_active_stops_retries_immediately():
    """
    When the kill switch is active, is_retryable_gemini_error returns False
    and _generate_content_raw raises 503 immediately without making provider calls.
    """
    from google.genai.errors import APIError
    from app.services.gemini_service import is_retryable_gemini_error

    # Normal state: 503 is retryable
    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False):
        assert is_retryable_gemini_error(APIError(503, "Service unavailable")) is True

    # Kill switch state: retry is forbidden
    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", True):
        assert is_retryable_gemini_error(APIError(503, "Service unavailable")) is False

        # Attempting raw generate call raises 503
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(
                gemini_service._generate_content_raw(
                    contents="test",
                    model=settings.CHAT_MODEL
                )
            )
        assert exc_info.value.status_code == 503
        assert "emergency kill switch" in exc_info.value.detail


@pytest.mark.asyncio
async def test_admin_reconcile_uncertain_reservation_endpoint(client, auth_headers_a, db_session):
    """
    Administrative endpoint POST /budget/reconcile/{reservation_id} allows
    reconciling uncertain entries with verified provider invoices.
    """
    entry_id = uuid.uuid4()
    uncertain_entry = ApiUsageLedger(
        id=entry_id,
        user_id=None,
        repository_id=None,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="unit_test_admin_reconcile",
        status="uncertain",
        prompt_tokens=1000,
        completion_tokens=500,
        total_tokens=1500,
        estimated_cost_usd=0.05,
        actual_cost_usd=0.05,
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(uncertain_entry)
    await db_session.commit()

    try:
        # 1. Reconcile with verified actual cost
        resp = await client.post(
            f"/budget/reconcile/{entry_id}",
            json={
                "confirmed_actual_cost_usd": 0.035,
                "release_if_unbilled": False,
                "note": "Reconciled against Google Cloud invoice #12345",
            },
            headers=auth_headers_a,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "reconciled"
        assert abs(data["confirmed_actual_cost_usd"] - 0.035) < 1e-6

        # 2. Reconcile with release_if_unbilled
        resp2 = await client.post(
            f"/budget/reconcile/{entry_id}",
            json={
                "confirmed_actual_cost_usd": 0.0,
                "release_if_unbilled": True,
                "note": "Provider confirmed request dropped before execution",
            },
            headers=auth_headers_a,
        )
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["status"] == "released"
        assert data2["confirmed_actual_cost_usd"] == 0.0
    finally:
        await db_session.delete(uncertain_entry)
        await db_session.commit()


def test_secret_scan_cli_modes_execute_cleanly():
    """
    Verify scripts/secret_scan.py --check-repo and --range modes run properly.
    """
    scan_script = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "secret_scan.py")
    )

    # 1. Check repo structure
    repo_res = subprocess.run(
        [sys.executable, scan_script, "--check-repo"],
        cwd=os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")),
        capture_output=True,
        text=True,
    )
    assert repo_res.returncode == 0, f"--check-repo failed: {repo_res.stderr}\n{repo_res.stdout}"

    # 2. Check git range
    range_res = subprocess.run(
        [sys.executable, scan_script, "--range", "HEAD~1...HEAD"],
        cwd=os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")),
        capture_output=True,
        text=True,
    )
    assert range_res.returncode == 0, f"--range failed: {range_res.stderr}\n{range_res.stdout}"

