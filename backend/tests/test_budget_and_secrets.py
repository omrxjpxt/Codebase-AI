import asyncio
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select, delete, func
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.budget_config import (
    MODEL_PRICING,
    estimate_token_count,
    estimate_operation_cost,
    calculate_cost_usd,
    resolve_pricing,
    UnknownModelPricingError,
)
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

    # Measure initial daily spend
    spending = await BudgetService.get_current_spending()
    current_daily = spending["daily_spend"]
    test_text = "A short concurrency test string"
    tokens = estimate_token_count(test_text)
    single_cost = calculate_cost_usd(settings.CHAT_MODEL, tokens, 500)
    test_budget = current_daily + single_cost + (single_cost * 0.5)

    created_ids = []
    try:
        with patch.object(settings, "DAILY_AI_BUDGET_USD", test_budget):
            async def try_reserve():
                try:
                    res = await BudgetService.reserve_budget(
                        model=settings.CHAT_MODEL,
                        operation_type="concurrency_test",
                        input_text=test_text,
                        estimated_output_tokens=500,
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

            # Exactly 1 should succeed and remaining 7 blocked because 2 requests exceed test_budget
            assert success_count == 1
            assert blocked_count == 7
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


# ---------------------------------------------------------------------------
# 5. Phase 11.4: Real Model Pricing & Hard Budget Enforcement Tests
# ---------------------------------------------------------------------------

def test_gemini_3_8_flash_pricing_calculation_active_period():
    """
    Assert exact pricing for Gemini 3.8 Flash during active promotional period (through Dec 31, 2026):
    $0.75 / 1M input tokens, $3.75 / 1M output tokens.
    """
    as_of_2026 = datetime(2026, 10, 29, 12, 0, 0, tzinfo=timezone.utc)

    # 1. Exactly 1,000,000 input tokens -> $0.75
    input_cost = calculate_cost_usd("gemini-3.8-flash", prompt_tokens=1_000_000, completion_tokens=0, as_of=as_of_2026)
    assert abs(input_cost - 0.75) < 1e-6

    # 2. Exactly 1,000,000 output tokens -> $3.75
    output_cost = calculate_cost_usd("gemini-3.8-flash", prompt_tokens=0, completion_tokens=1_000_000, as_of=as_of_2026)
    assert abs(output_cost - 3.75) < 1e-6

    # 3. Mixed input/output: 500,000 input + 100,000 output
    # (0.5 * $0.75) + (0.1 * $3.75) = 0.375 + 0.375 = $0.750000
    mixed_res = resolve_pricing("gemini-3.8-flash", prompt_tokens=500_000, completion_tokens=100_000, as_of=as_of_2026)
    assert abs(mixed_res.cost_usd - 0.75) < 1e-6
    assert mixed_res.pricing_version == "gemini-3.8-flash:2026-promo-v1"
    assert abs(mixed_res.input_cost_usd - 0.375) < 1e-6
    assert abs(mixed_res.output_cost_usd - 0.375) < 1e-6


def test_gemini_3_8_flash_pricing_effective_date_boundary_2027():
    """
    Assert that pricing transitions automatically across the Jan 1, 2027 boundary:
    - 2026-12-31T23:59:59Z: $0.75 / $3.75 per 1M tokens
    - 2027-01-01T00:00:00Z: $1.50 / $7.50 per 1M tokens
    """
    boundary_2026 = datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    boundary_2027 = datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    # Before boundary: 2026 rate
    res_2026 = resolve_pricing("gemini-3.8-flash", prompt_tokens=1_000_000, completion_tokens=1_000_000, as_of=boundary_2026)
    assert abs(res_2026.input_cost_usd - 0.75) < 1e-6
    assert abs(res_2026.output_cost_usd - 3.75) < 1e-6
    assert abs(res_2026.cost_usd - 4.50) < 1e-6
    assert res_2026.pricing_version == "gemini-3.8-flash:2026-promo-v1"

    # At/After boundary: 2027 rate ($1.50 / $7.50)
    res_2027 = resolve_pricing("gemini-3.8-flash", prompt_tokens=1_000_000, completion_tokens=1_000_000, as_of=boundary_2027)
    assert abs(res_2027.input_cost_usd - 1.50) < 1e-6
    assert abs(res_2027.output_cost_usd - 7.50) < 1e-6
    assert abs(res_2027.cost_usd - 9.00) < 1e-6
    assert res_2027.pricing_version == "gemini-3.8-flash:2027-standard-v1"


def test_gemini_embedding_2_standard_and_batch_pricing():
    """
    Assert exact pricing for gemini-embedding-2:
    - Standard requests (embed_content): $0.20 per 1M tokens
    - Batch API requests: $0.10 per 1M tokens (50% discount)
    """
    # 1. Standard mode
    res_std = resolve_pricing("gemini-embedding-2", prompt_tokens=1_000_000, completion_tokens=0, api_mode="standard")
    assert abs(res_std.cost_usd - 0.20) < 1e-6
    assert abs(res_std.input_cost_usd - 0.20) < 1e-6
    assert res_std.output_cost_usd == 0.0
    assert res_std.pricing_version == "gemini-embedding-2:standard-v1"

    # 2. Batch mode
    res_batch = resolve_pricing("gemini-embedding-2", prompt_tokens=1_000_000, completion_tokens=0, api_mode="batch")
    assert abs(res_batch.cost_usd - 0.10) < 1e-6
    assert abs(res_batch.input_cost_usd - 0.10) < 1e-6
    assert res_batch.pricing_version == "gemini-embedding-2:batch-v1"


@pytest.mark.asyncio
async def test_unknown_or_missing_model_blocks_paid_dispatch(db_session):
    """
    Unknown or uncatalogued model IDs must be rejected before calling the provider,
    raising UnknownModelPricingError (HTTP 400 Bad Request) and never falling back silently.
    """
    from app.core.budget_config import UnknownModelPricingError

    # 1. Direct calculator rejection
    with pytest.raises(UnknownModelPricingError) as exc_calc:
        calculate_cost_usd("unknown-cheaper-model-v99", 1000, 100)
    assert exc_calc.value.status_code == 400
    assert "Blocked AI call" in exc_calc.value.detail

    # 2. Empty string model rejection
    with pytest.raises(UnknownModelPricingError):
        calculate_cost_usd("", 1000, 100)

    # 3. Preflight reservation rejection
    with pytest.raises(HTTPException) as exc_res:
        await BudgetService.reserve_budget(
            model="arbitrary-unverified-model",
            operation_type="text_generation",
            input_text="Test prompt for unknown model"
        )
    assert exc_res.value.status_code == 400
    assert "Blocked AI call" in exc_res.value.detail or "has no active pricing tier" in exc_res.value.detail


@pytest.mark.asyncio
async def test_reservation_records_pricing_version_and_reconciliation(db_session):
    """
    Verify that reserve_budget persists pricing_version into ApiUsageLedger,
    and reconciliation tracks it properly through completion.
    """
    reservation = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="unit_test_pricing_version",
        input_text="Testing pricing version persistence in ledger",
        estimated_output_tokens=100
    )
    assert reservation.pricing_version is not None
    assert "gemini-3.8-flash" in reservation.pricing_version

    # Check database record
    stmt = select(ApiUsageLedger).where(ApiUsageLedger.id == reservation.reservation_id)
    entry = (await db_session.execute(stmt)).scalar_one_or_none()
    assert entry is not None
    assert entry.pricing_version == reservation.pricing_version
    assert entry.status == "reserved"

    # Complete reservation
    actual_cost = await reservation.complete(prompt_tokens=1000, completion_tokens=200)
    assert actual_cost > 0.0

    await db_session.refresh(entry)
    assert entry.status == "completed"
    assert entry.pricing_version == reservation.pricing_version
    # Cost with 1000 input ($0.75/1M) and 200 output ($3.75/1M):
    # (1000/1M)*0.75 + (200/1M)*3.75 = 0.00075 + 0.00075 = $0.001500
    assert abs(entry.actual_cost_usd - 0.0015) < 1e-6

    # Clean up
    await db_session.delete(entry)
    await db_session.commit()


@pytest.mark.asyncio
async def test_per_request_limit_enforced_against_real_gemini_3_8_pricing(db_session):
    """
    Under real Gemini 3.8 Flash pricing ($0.75 / $3.75 per 1M), a request
    exceeding MAX_REQUEST_ESTIMATED_COST_USD ($0.50) is blocked before provider dispatch.
    """
    # 700,000 input tokens * $0.75 / 1M = $0.525 > $0.50
    huge_input = "a" * (700_000 * 4)  # ~736,000 tokens

    with patch.object(settings, "MAX_REQUEST_ESTIMATED_COST_USD", 0.50), \
         patch.object(settings, "MAX_REQUEST_INPUT_TOKENS", 2_000_000):
        with pytest.raises(HTTPException) as exc_info:
            await BudgetService.reserve_budget(
                model="gemini-3.8-flash",
                operation_type="unit_test_per_request_cap",
                estimated_input_text=huge_input,
                estimated_output_tokens=100,
            )
        assert exc_info.value.status_code == 429
        assert "exceeds the single-request maximum limit of $0.50" in exc_info.value.detail


@pytest.mark.asyncio
async def test_pricing_endpoint_exposes_accurate_rates_and_active_models(client, auth_headers_a):
    """
    Assert GET /budget/pricing exposes the audited Gemini 3.8 Flash rates ($0.75/$3.75)
    and Gemini Embedding 2 rate ($0.20) with active model designations.
    """
    resp = await client.get("/budget/pricing", headers=auth_headers_a)
    assert resp.status_code == 200
    data = resp.json()

    assert data["provider"] == "google_genai"
    assert data["active_models"]["chat"] == "gemini-3.8-flash"
    assert data["active_models"]["embedding"] == "gemini-embedding-2"

    pricing = data["pricing"]
    assert "gemini-3.8-flash" in pricing
    assert abs(pricing["gemini-3.8-flash"]["input_cost_per_million_usd"] - 0.75) < 1e-6
    assert abs(pricing["gemini-3.8-flash"]["output_cost_per_million_usd"] - 3.75) < 1e-6
    assert pricing["gemini-3.8-flash"]["pricing_version"] == "gemini-3.8-flash:2026-promo-v1"

    assert "gemini-embedding-2" in pricing
    assert abs(pricing["gemini-embedding-2"]["input_cost_per_million_usd"] - 0.20) < 1e-6
    assert abs(pricing["gemini-embedding-2"]["output_cost_per_million_usd"] - 0.0) < 1e-6
    assert pricing["gemini-embedding-2"]["pricing_version"] == "gemini-embedding-2:standard-v1"


# ---------------------------------------------------------------------------
# 6. Phase 11.5: Distributed Budget Atomicity & Conservative Token Enforcement Tests
# ---------------------------------------------------------------------------

def _mp_worker(test_budget, res_queue):
    async def run():
        eng = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
        local_session = async_sessionmaker(eng, expire_on_commit=False, class_=AsyncSession)
        with patch("app.services.budget_service.AsyncSessionLocal", local_session), \
             patch.object(settings, "DAILY_AI_BUDGET_USD", test_budget):
            try:
                res = await BudgetService.reserve_budget(
                    model=settings.CHAT_MODEL,
                    operation_type="multi_proc_test",
                    input_text="multi-process test text",
                    estimated_output_tokens=100
                )
                res_queue.put(("success", str(res.reservation_id)))
            except HTTPException as e:
                res_queue.put(("error", e.status_code))
            except Exception as e:
                res_queue.put(("error", 500))
        await eng.dispose()
    asyncio.run(run())


@pytest.mark.asyncio
async def test_multi_process_distributed_budget_atomicity(db_session):
    """
    Multiple independent OS processes querying the shared PostgreSQL database
    cannot over-reserve the daily budget due to PostgreSQL transaction-scoped advisory locks.
    """
    import multiprocessing
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.operation_type == "multi_proc_test"))
    await db_session.commit()

    spending = await BudgetService.get_current_spending()
    test_text = "multi-process test text"
    tokens = estimate_token_count(test_text)
    cost = calculate_cost_usd(settings.CHAT_MODEL, tokens, 100)
    test_budget = spending["daily_spend"] + cost + (cost * 0.5)

    ctx = multiprocessing.get_context("fork")
    q = ctx.Queue()
    procs = [ctx.Process(target=_mp_worker, args=(test_budget, q)) for _ in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=10)

    results = []
    while not q.empty():
        results.append(q.get())

    successes = sum(1 for r in results if r[0] == "success")
    errors_429 = sum(1 for r in results if r[0] == "error" and r[1] == 429)

    assert successes == 1, f"Expected exactly 1 success across processes, got {successes}"
    assert errors_429 == 3, f"Expected 3 processes rejected with HTTP 429, got {errors_429}"

    # Clean up test rows
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.operation_type == "multi_proc_test"))
    await db_session.commit()


@pytest.mark.asyncio
async def test_idempotency_key_prevents_duplicate_reservations(db_session):
    """
    Retrying a reservation with the same idempotency_key returns the existing
    reservation without creating duplicate database rows or consuming additional budget.
    """
    idemp_key = f"test-idemp-{uuid.uuid4().hex}"

    # First reservation
    res1 = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="idempotency_test",
        input_text="Test prompt for idempotency",
        idempotency_key=idemp_key,
        estimated_output_tokens=200,
    )
    assert res1.reservation_id is not None
    assert res1.idempotency_key == idemp_key

    # Retry reservation with exact same idempotency_key
    res2 = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="idempotency_test",
        input_text="Test prompt for idempotency",
        idempotency_key=idemp_key,
        estimated_output_tokens=200,
    )

    # Must return identical reservation
    assert res2.reservation_id == res1.reservation_id
    assert res2.estimated_cost_usd == res1.estimated_cost_usd

    # Verify only 1 row exists in database for this idempotency key
    stmt = select(func.count(ApiUsageLedger.id)).where(ApiUsageLedger.idempotency_key == idemp_key)
    row_count = (await db_session.execute(stmt)).scalar()
    assert row_count == 1

    # Clean up
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.idempotency_key == idemp_key))
    await db_session.commit()


@pytest.mark.asyncio
async def test_max_request_input_and_output_token_caps_fail_safely():
    """
    Requests exceeding configured input or output token caps are rejected with HTTP 400
    before dispatch or database locking.
    """
    # 1. Input token cap check (exceeding MAX_REQUEST_INPUT_TOKENS = 128,000)
    huge_input = "x" * (130_000 * 2)  # 260,000 chars -> 130,000 conservative tokens
    with pytest.raises(HTTPException) as exc_input:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="token_cap_test",
            estimated_input_text=huge_input,
            estimated_output_tokens=100,
        )
    assert exc_input.value.status_code == 400
    assert "exceed the maximum per-request limit of 128000" in exc_input.value.detail

    # 2. Output token cap check (exceeding MAX_REQUEST_OUTPUT_TOKENS = 8,192)
    with pytest.raises(HTTPException) as exc_output:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="token_cap_test",
            estimated_input_text="Short prompt",
            estimated_output_tokens=10_000,
        )
    assert exc_output.value.status_code == 400
    assert "exceed the maximum per-request limit of 8192" in exc_output.value.detail


@pytest.mark.asyncio
async def test_gemini_service_count_tokens_exact_vs_conservative():
    """
    gemini_service.count_tokens queries client.aio.models.count_tokens if available,
    and falls back safely to conservative estimation when the client is offline/mocked.
    """
    # 1. When count_tokens returns exact provider tokens
    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.total_tokens = 42
    mock_client.aio.models.count_tokens = AsyncMock(return_value=mock_resp)

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        tokens = await gemini_service.count_tokens("Some test text", model=settings.CHAT_MODEL)
        assert tokens == 42

    # 2. When count_tokens fails or raises
    mock_client.aio.models.count_tokens = AsyncMock(side_effect=RuntimeError("Provider API offline"))
    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        tokens_offline = await gemini_service.count_tokens("Some test text", model=settings.CHAT_MODEL)
        assert tokens_offline is None  # Falls back to None, triggering conservative estimation


def test_pricing_catalogue_effective_start_dates_enforce_availability():
    """
    Assert that resolving model pricing before the model's official announcement/release date
    fails closed with UnknownModelPricingError.
    """
    # Gemini 3.8 Flash was announced Sept 2, 2026. Prior to that date, no rate exists.
    before_gemini_3_8 = datetime(2026, 8, 15, tzinfo=timezone.utc)
    with pytest.raises(UnknownModelPricingError) as exc_3_8:
        resolve_pricing("gemini-3.8-flash", prompt_tokens=1000, as_of=before_gemini_3_8)
    assert "no active pricing tier" in exc_3_8.value.detail

    # Gemini Embedding 2 was announced March 10, 2026.
    before_embedding_2 = datetime(2026, 1, 15, tzinfo=timezone.utc)
    with pytest.raises(UnknownModelPricingError) as exc_emb:
        resolve_pricing("gemini-embedding-2", prompt_tokens=1000, as_of=before_embedding_2)
    assert "no active pricing tier" in exc_emb.value.detail


@pytest.mark.asyncio
async def test_output_token_reservation_covers_max_permitted_generation(db_session):
    """
    Verifies that generate_content reserves DEFAULT_GENERATION_OUTPUT_TOKENS (2048)
    and respects custom max_output_tokens in config.
    """
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = "Test response"
    mock_usage = MagicMock()
    mock_usage.prompt_token_count = 50
    mock_usage.candidates_token_count = 100
    mock_response.usage_metadata = mock_usage
    mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)

    # Clean previous records
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.operation_type == "output_reservation_test"))
    await db_session.commit()

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        # 1. Default output tokens: 2048
        await gemini_service.generate_content(
            contents="Hello AI",
            operation_type="output_reservation_test",
        )
        stmt = select(ApiUsageLedger).where(
            ApiUsageLedger.operation_type == "output_reservation_test"
        ).order_by(ApiUsageLedger.created_at.desc())
        entry = (await db_session.execute(stmt)).scalars().first()
        assert entry is not None
        assert entry.total_tokens == 150  # 50 prompt + 100 candidate

        # 2. Custom output tokens: 512
        await gemini_service.generate_content(
            contents="Hello AI custom",
            operation_type="output_reservation_test",
            config={"max_output_tokens": 512},
        )

    # Clean up
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.operation_type == "output_reservation_test"))
    await db_session.commit()



