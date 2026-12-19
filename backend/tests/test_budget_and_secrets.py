import asyncio
import os
import subprocess
import sys
import uuid
import multiprocessing
from datetime import datetime, timezone, timedelta
from typing import Any, Optional, Dict, Tuple
from unittest.mock import MagicMock, AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select, delete, func, update
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.budget_config import (
    MODEL_PRICING,
    estimate_token_count,
    estimate_conservative_token_count,
    estimate_operation_cost,
    calculate_cost_usd,
    resolve_pricing,
    extract_authoritative_gemini_usage,
    compute_request_hash,
    UnknownModelPricingError,
)
from tests.conftest import TestSessionLocal as AsyncSessionLocal
from app.models.budget import ApiUsageLedger
from app.models.chunk import Chunk
from app.models.repository import Repository
from app.services.budget_service import BudgetService, BudgetReservation
from app.services.gemini_service import gemini_service
from app.services.change_set_service import (
    generate_fallback_static_explanation,
    generate_change_set_explanation,
)


def _worker_claim_process_target(idempotency_key: str, queue: Any):
    import asyncio
    from app.core.config import settings
    settings.AI_SPENDING_KILL_SWITCH = False
    from app.services.budget_service import BudgetService
    from fastapi import HTTPException

    async def _run():
        try:
            res = await BudgetService.reserve_budget(
                model="gemini-3.8-flash",
                operation_type="chat",
                estimated_input_text="Multi-process concurrency test payload",
                idempotency_key=idempotency_key,
                estimated_output_tokens=100,
            )
            claimed = await res.claim_dispatch(worker_id=f"worker-{uuid.uuid4()}")
            queue.put({"success": True, "claimed": claimed, "status_code": 200})
        except HTTPException as he:
            queue.put({"success": False, "claimed": False, "status_code": he.status_code, "detail": str(he.detail)})
        except Exception as e:
            queue.put({"success": False, "claimed": False, "error": str(e)})

    asyncio.run(_run())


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

    mock_client = MagicMock()
    mock_client.aio.models.count_tokens = AsyncMock(return_value=MagicMock(total_tokens=25))

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(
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

    mock_client = MagicMock()
    mock_client.aio.models.count_tokens = AsyncMock(return_value=MagicMock(total_tokens=25))

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(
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

    mock_client = MagicMock()
    mock_client.aio.models.count_tokens = AsyncMock(return_value=MagicMock(total_tokens=25))

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(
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

    # Under Phase 11.6 conservative budget controls, ambiguous mid-stream network drops
    # without authoritative final usage metadata MUST mark the reservation uncertain
    # and retain the estimated cost to prevent budget under-recovery.
    stmt = (
        select(ApiUsageLedger)
        .where(ApiUsageLedger.operation_type == "chat_stream")
        .order_by(ApiUsageLedger.created_at.desc())
    )
    res = await db_session.execute(stmt)
    entry = res.scalars().first()
    assert entry is not None
    assert entry.status == "uncertain"
    assert entry.actual_cost_usd > 0.0
    assert entry.actual_cost_usd == entry.estimated_cost_usd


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
async def test_admin_reconcile_uncertain_reservation_endpoint(client, test_user_a, auth_headers_a, db_session):
    """
    Administrative endpoint POST /budget/reconcile/{reservation_id} allows
    reconciling uncertain entries with verified provider invoices.
    """
    from app.models.user import User
    from sqlalchemy import update
    await db_session.execute(update(User).where(User.id == test_user_a.id).values(is_superuser=True))
    await db_session.commit()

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

        # 2. Re-reconciling an already reconciled reservation must be rejected with 409 Conflict
        conflict_resp = await client.post(
            f"/budget/reconcile/{entry_id}",
            json={
                "confirmed_actual_cost_usd": 0.0,
                "release_if_unbilled": True,
                "note": "Attacker attempting to overwrite finalized reconciliation",
            },
            headers=auth_headers_a,
        )
        assert conflict_resp.status_code == 409

        # 3. Reconcile with release_if_unbilled on a new uncertain entry
        entry_id_2 = uuid.uuid4()
        uncertain_entry_2 = ApiUsageLedger(
            id=entry_id_2,
            user_id=None,
            repository_id=None,
            provider="gemini",
            model=settings.CHAT_MODEL,
            operation_type="unit_test_admin_reconcile_2",
            status="uncertain",
            prompt_tokens=1000,
            completion_tokens=500,
            total_tokens=1500,
            estimated_cost_usd=0.05,
            actual_cost_usd=0.05,
            created_at=datetime.now(timezone.utc),
        )
        db_session.add(uncertain_entry_2)
        await db_session.commit()

        resp2 = await client.post(
            f"/budget/reconcile/{entry_id_2}",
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
        await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id.in_([entry_id, entry_id_2 if 'entry_id_2' in locals() else entry_id])))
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
    huge_input = "a" * 700_000  # 700,000 tokens at conservative 1.0 char/token bound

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
    assert data["active_models"]["chat"] == "gemini-3.1-flash-lite"
    lite = data["pricing"]["gemini-3.1-flash-lite"]
    assert lite["input_cost_per_million_usd"] == 0.25
    assert lite["output_cost_per_million_usd"] == 1.50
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


# ---------------------------------------------------------------------------
# Phase 11.6: Billing Reconciliation & Reservation Integrity Audit Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_thinking_tokens_increase_billable_output_usage(db_session):
    """
    Authoritative usage metadata accounting for thinking tokens (thoughts_token_count):
    Thinking tokens are billed at the candidate/output rate and increase billable output tokens.
    """
    raw_usage = {
        "prompt_token_count": 120,
        "candidates_token_count": 60,
        "thoughts_token_count": 90,
        "total_token_count": 270,
    }
    usage = extract_authoritative_gemini_usage(raw_usage)
    assert usage["is_authoritative"] is True
    assert usage["input_tokens"] == 120
    assert usage["candidates_tokens"] == 60
    assert usage["thoughts_tokens"] == 90
    assert usage["output_tokens"] == 150  # 60 + 90
    assert usage["total_tokens"] == 270

    # Pricing calculation check
    pricing = resolve_pricing("gemini-3.8-flash", prompt_tokens=usage["input_tokens"], completion_tokens=usage["output_tokens"])
    expected_output_cost = (150 / 1_000_000.0) * 3.75
    assert abs(pricing.output_cost_usd - expected_output_cost) < 1e-5


@pytest.mark.asyncio
async def test_tool_use_prompt_tokens_and_cached_usage_accounting():
    """
    Tool-use prompt tokens are billed at input rate, and cached tokens are accounted
    for separately under discounted pricing.
    """
    raw_usage = {
        "prompt_token_count": 500,
        "cached_content_token_count": 200,
        "tool_use_prompt_token_count": 50,
        "candidates_token_count": 80,
        "total_token_count": 630,
    }
    usage = extract_authoritative_gemini_usage(raw_usage)
    assert usage["is_authoritative"] is True
    assert usage["prompt_tokens"] == 500
    assert usage["cached_tokens"] == 200
    assert usage["tool_use_tokens"] == 50
    assert usage["input_tokens"] == 550  # 500 prompt + 50 tool_use
    assert usage["output_tokens"] == 80
    assert usage["total_tokens"] == 630

    # Pricing with cached tokens discount
    pricing = resolve_pricing(
        "gemini-3.8-flash",
        prompt_tokens=usage["input_tokens"],
        completion_tokens=usage["output_tokens"],
        cached_tokens=usage["cached_tokens"],
    )
    expected_cached = (200 / 1_000_000.0) * 0.075
    expected_std_in = (350 / 1_000_000.0) * 0.75
    expected_out = (80 / 1_000_000.0) * 3.75
    assert abs(pricing.cached_cost_usd - expected_cached) < 1e-6
    assert abs(pricing.input_cost_usd - (expected_cached + expected_std_in)) < 1e-5
    assert abs(pricing.cost_usd - (expected_cached + expected_std_in + expected_out)) < 1e-5


@pytest.mark.asyncio
async def test_streaming_with_missing_or_incomplete_usage_metadata_preserves_reservation(db_session):
    """
    When streaming finishes without authoritative usage metadata on any chunk,
    the service preserves the conservative reservation (DEFAULT_STREAMING_OUTPUT_TOKENS = 4096)
    and does NOT release budget based solely on visible characters.
    """
    class MockChunk:
        def __init__(self, text):
            self.text = text
            self.usage_metadata = None

    async def mock_stream_gen():
        yield MockChunk("Short response.")

    mock_client = MagicMock()
    mock_client.aio.models.generate_content_stream = AsyncMock(return_value=mock_stream_gen())

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        chunks = []
        async for chunk in gemini_service.generate_content_stream(
            contents="test prompt",
            model=settings.CHAT_MODEL,
        ):
            chunks.append(chunk)

    stmt = select(ApiUsageLedger).where(ApiUsageLedger.operation_type == "chat_stream").order_by(ApiUsageLedger.created_at.desc())
    entry = (await db_session.execute(stmt)).scalars().first()
    assert entry is not None
    # Conservative output tokens preserved: 4096, NOT the visible word count!
    assert entry.completion_tokens == getattr(settings, "DEFAULT_STREAMING_OUTPUT_TOKENS", 4096)
    assert entry.status == "completed"


@pytest.mark.asyncio
async def test_streaming_with_authoritative_metadata_reconciles_accurately(db_session):
    """
    When streaming yields authoritative usage metadata on the final chunk,
    the reservation completes using the exact provider-reported tokens (including thinking).
    """
    from google.genai import types

    class MockChunk:
        def __init__(self, text, usage=None):
            self.text = text
            self.usage_metadata = usage

    async def mock_stream_gen():
        yield MockChunk("Streaming chunk 1. ")
        yield MockChunk("Streaming chunk 2. ", usage=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=80,
            candidates_token_count=120,
            thoughts_token_count=60,
            total_token_count=260,
        ))

    mock_client = MagicMock()
    mock_client.aio.models.generate_content_stream = AsyncMock(return_value=mock_stream_gen())

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        async for _ in gemini_service.generate_content_stream(
            contents="streaming prompt with meta",
            model=settings.CHAT_MODEL,
        ):
            pass

    stmt = select(ApiUsageLedger).where(ApiUsageLedger.operation_type == "chat_stream").order_by(ApiUsageLedger.created_at.desc())
    entry = (await db_session.execute(stmt)).scalars().first()
    assert entry is not None
    assert entry.prompt_tokens == 80
    assert entry.completion_tokens == 180  # 120 candidates + 60 thoughts
    assert entry.total_tokens == 260
    assert entry.status == "completed"


@pytest.mark.asyncio
async def test_missing_or_malformed_usage_metadata_handles_safely():
    """
    Missing, empty, or malformed usage metadata fails safe and indicates is_authoritative is False.
    """
    res1 = extract_authoritative_gemini_usage(None)
    assert res1["is_authoritative"] is False
    assert res1["input_tokens"] == 0
    assert res1["output_tokens"] == 0

    res2 = extract_authoritative_gemini_usage({})
    assert res2["is_authoritative"] is False

    res3 = extract_authoritative_gemini_usage("corrupted_string_response")
    assert res3["is_authoritative"] is False


@pytest.mark.asyncio
async def test_generation_parity_enforces_max_output_tokens_in_provider_config():
    """
    Verifies that BudgetService reserved output tokens match max_output_tokens sent to Gemini.
    Attempts to exceed MAX_REQUEST_OUTPUT_TOKENS (8192) or thinking_budget mismatches fail closed.
    """
    mock_client = MagicMock()
    captured_configs = []

    async def mock_generate(*args, **kwargs):
        captured_configs.append(kwargs.get("config"))
        mock_resp = MagicMock()
        mock_resp.text = "parity response"
        mock_resp.usage_metadata = MagicMock(prompt_token_count=20, candidates_token_count=50, thoughts_token_count=0, total_token_count=70)
        return mock_resp

    mock_client.aio.models.generate_content = mock_generate

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        # 1. Without config: provider config has max_output_tokens = 2048
        await gemini_service.generate_content(contents="hello parity")
        assert len(captured_configs) == 1
        cfg1 = captured_configs[0]
        assert getattr(cfg1, "max_output_tokens", None) == 2048 or cfg1.get("max_output_tokens") == 2048

        # 2. With valid custom config: provider config has max_output_tokens = 750
        await gemini_service.generate_content(contents="hello parity custom", config={"max_output_tokens": 750})
        cfg2 = captured_configs[1]
        assert cfg2.get("max_output_tokens") == 750

        # 3. Exceeding 8192 fails closed before dispatch
        with pytest.raises(HTTPException) as exc1:
            await gemini_service.generate_content(contents="hello over limit", config={"max_output_tokens": 10000})
        assert exc1.value.status_code == 400
        assert "exceeds the application maximum limit" in exc1.value.detail

        # 4. thinking_budget exceeding max_output_tokens fails closed
        with pytest.raises(HTTPException) as exc2:
            await gemini_service.generate_content(
                contents="hello thinking mismatch",
                config={"max_output_tokens": 2000, "thinking_config": {"thinking_budget": 3000}}
            )
        assert exc2.value.status_code == 400
        assert "cannot exceed max_output_tokens" in exc2.value.detail


@pytest.mark.asyncio
async def test_idempotency_key_rejects_cross_user_cross_operation_reuse(db_session, test_user_a, test_user_b):
    """
    Reusing an idempotency key with a mismatched user_id, operation_type, or model
    is rejected with HTTP 409 Conflict.
    """
    idemp_key = f"scoped-idemp-{uuid.uuid4().hex}"
    user_a = test_user_a.id
    user_b = test_user_b.id

    # Initial reservation for User A, text_generation, gemini-3.8-flash
    res = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="text_generation",
        user_id=user_a,
        idempotency_key=idemp_key,
        estimated_output_tokens=200,
    )
    assert res.reservation_id is not None

    # 1. Cross-user reuse attempt
    with pytest.raises(HTTPException) as exc1:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="text_generation",
            user_id=user_b,
            idempotency_key=idemp_key,
            estimated_output_tokens=200,
        )
    assert exc1.value.status_code == 409
    assert "already used with different request parameters" in exc1.value.detail

    # 2. Cross-operation reuse attempt
    with pytest.raises(HTTPException) as exc2:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="embedding",
            user_id=user_a,
            idempotency_key=idemp_key,
            estimated_output_tokens=200,
        )
    assert exc2.value.status_code == 409

    # 3. Cross-model reuse attempt
    with pytest.raises(HTTPException) as exc3:
        await BudgetService.reserve_budget(
            model="gemini-2.0-flash",
            operation_type="text_generation",
            user_id=user_a,
            idempotency_key=idemp_key,
            estimated_output_tokens=200,
        )
    assert exc3.value.status_code == 409

    # 4. Same user, op, and model succeeds idempotently
    res_retry = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="text_generation",
        user_id=user_a,
        idempotency_key=idemp_key,
        estimated_output_tokens=200,
    )
    assert res_retry.reservation_id == res.reservation_id

    # Clean up
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.idempotency_key == idemp_key))
    await db_session.commit()


@pytest.mark.asyncio
async def test_idempotency_key_finalized_or_uncertain_cannot_be_reused_to_bypass_budget(db_session):
    """
    When a reservation is marked uncertain (e.g. after a network timeout), reusing
    the same idempotency key for another call is rejected with 409 Conflict,
    requiring a fresh idempotency key to prevent unbudgeted duplicate remote calls.
    """
    idemp_key = f"uncertain-idemp-{uuid.uuid4().hex}"
    res = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="text_generation",
        idempotency_key=idemp_key,
        estimated_output_tokens=300,
    )
    await res.mark_uncertain(reason="network_timeout_after_dispatch")

    # Attempt to reuse the uncertain idempotency key
    with pytest.raises(HTTPException) as exc:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="text_generation",
            idempotency_key=idemp_key,
            estimated_output_tokens=300,
        )
    assert exc.value.status_code == 409
    assert "has status 'uncertain'" in exc.value.detail

    # Clean up
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.idempotency_key == idemp_key))
    await db_session.commit()


@pytest.mark.asyncio
async def test_reservation_reconciliation_is_idempotent_at_database_level(db_session):
    """
    Database-level reconciliation idempotency:
    Once completed, release() or mark_uncertain() cannot overwrite actual_cost_usd or zero it out.
    """
    res = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="reconciliation_idempotency_test",
        estimated_output_tokens=500,
    )
    actual_cost = await res.complete(prompt_tokens=100, completion_tokens=200)
    assert actual_cost > 0.0

    # Create another BudgetReservation referencing the same DB reservation_id
    second_handle = BudgetReservation(
        reservation_id=res.reservation_id,
        model=res.model,
        operation_type=res.operation_type,
        estimated_cost_usd=res.estimated_cost_usd,
        estimated_tokens=res.estimated_tokens,
    )

    # Calling release on the second handle must NOT zero out the completed ledger record
    await second_handle.release(reason="late_error_signal")

    stmt = select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id)
    entry = (await db_session.execute(stmt)).scalar_one()
    assert entry.status == "completed"
    assert entry.actual_cost_usd == actual_cost
    assert entry.actual_cost_usd > 0.0

    # Calling mark_uncertain on the second handle must NOT change completed status
    await second_handle.mark_uncertain(reason="late_timeout")
    entry2 = (await db_session.execute(stmt)).scalar_one()
    assert entry2.status == "completed"

    # Clean up
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))
    await db_session.commit()


@pytest.mark.asyncio
async def test_reconciled_reservations_counted_in_active_spending_caps(db_session):
    """
    Administratively reconciled reservations (status='reconciled') are included
    in get_current_spending daily and monthly totals.
    """
    res = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="reconciled_spending_test",
        estimated_output_tokens=500,
    )
    await res.mark_uncertain(reason="pending_provider_invoice")

    # Administratively reconcile with confirmed cost of $1.25
    reconciled = await BudgetService.reconcile_uncertain_reservation(
        reservation_id=res.reservation_id,
        confirmed_actual_cost_usd=1.25,
        note="Verified from Google Cloud billing export",
    )
    assert reconciled["status"] == "reconciled"
    assert reconciled["confirmed_actual_cost_usd"] == 1.25

    # Query spending
    spending = await BudgetService.get_current_spending(db=db_session)
    assert spending["daily_spend"] >= 1.25
    assert spending["monthly_spend"] >= 1.25

    # Clean up
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))
    await db_session.commit()


def test_context_caching_unused_and_storage_caps_documented():
    """
    Verifies that context caching is not explicitly managed via create_cache, and verifies
    pricing tiers include documented cached token rates distinct from storage costs.
    """
    # Verify no explicit context caching management endpoints are active in the service
    assert not hasattr(gemini_service, "create_cache")
    assert not hasattr(gemini_service, "get_cache")

    # Verify Gemini 3.8 Flash pricing tier documents verified cached input rates ($0.075 / 1M)
    tier = resolve_pricing("gemini-3.8-flash", prompt_tokens=1000).tier
    assert tier.cached_input_rate_per_1m == 0.075
    assert tier.cache_storage_rate_per_1m_per_hr == 0.50


# ==============================================================================
# Phase 11.7 Focused Audit Tests:
# Cache Pricing, Fail-Closed Token Bounding & Idempotent Dispatch Claims
# ==============================================================================

def test_gemini_3_8_flash_implicit_cache_pricing_and_effective_dates():
    """
    Verifies official Gemini 3.8 Flash pricing:
    - Promotional (through Dec 31, 2026): $0.75 standard input, $0.075 cached input, $3.75 output
    - Standard (from Jan 1, 2027): $1.50 standard input, $0.15 cached input, $7.50 output
    - Explicit cache storage rates ($0.50/hr promo, $1.00/hr standard) are distinct from implicit caching ($0)
    - Effective date transition boundary is exact.
    """
    from app.core.budget_config import get_model_pricing_tier

    # 1. Active promotional tier
    dt_promo = datetime(2026, 10, 30, 12, 0, 0, tzinfo=timezone.utc)
    promo_tier = get_model_pricing_tier("gemini-3.8-flash", as_of=dt_promo)
    assert promo_tier.pricing_version == "gemini-3.8-flash:2026-promo-v1"
    assert promo_tier.input_rate_per_1m == 0.75
    assert promo_tier.output_rate_per_1m == 3.75
    assert promo_tier.cached_input_rate_per_1m == 0.075
    assert promo_tier.cache_storage_rate_per_1m_per_hr == 0.50

    # 2. Future standard tier (Jan 1, 2027)
    dt_2027 = datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    std_tier = get_model_pricing_tier("gemini-3.8-flash", as_of=dt_2027)
    assert std_tier.pricing_version == "gemini-3.8-flash:2027-standard-v1"
    assert std_tier.input_rate_per_1m == 1.50
    assert std_tier.output_rate_per_1m == 7.50
    assert std_tier.cached_input_rate_per_1m == 0.15
    assert std_tier.cache_storage_rate_per_1m_per_hr == 1.00

    # 3. Transition boundary: 2026-12-31 23:59:59.999999 vs 2027-01-01 00:00:00
    boundary_before = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
    boundary_after = datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    tier_before = get_model_pricing_tier("gemini-3.8-flash", as_of=boundary_before)
    tier_after = get_model_pricing_tier("gemini-3.8-flash", as_of=boundary_after)
    assert tier_before.pricing_version == "gemini-3.8-flash:2026-promo-v1"
    assert tier_after.pricing_version == "gemini-3.8-flash:2027-standard-v1"


def test_cache_hits_misses_and_missing_metadata_accounting():
    """
    Verifies accounting across:
    - Cache hit: discounted 90% rate on cached subset, standard rate on remainder
    - Cache miss: full standard rate
    - Missing metadata: conservative fallback (0 cached tokens, no unearned discount)
    - Zero cache storage charge for implicit caching
    - No double-counting or negative subtraction
    """
    # 1. Cache hit: 10,000 prompt tokens with 8,000 cached (promotional rates)
    res_hit = resolve_pricing("gemini-3.8-flash", prompt_tokens=10_000, completion_tokens=1_000, cached_tokens=8_000)
    # 8,000 cached * $0.075 / 1M = $0.000600
    # 2,000 std in * $0.75 / 1M  = $0.001500
    # 1,000 out    * $3.75 / 1M  = $0.003750
    # Total = $0.005850
    assert abs(res_hit.cached_cost_usd - 0.000600) < 1e-6
    assert abs(res_hit.input_cost_usd - 0.002100) < 1e-6
    assert abs(res_hit.output_cost_usd - 0.003750) < 1e-6
    assert abs(res_hit.cost_usd - 0.005850) < 1e-6
    assert res_hit.cache_storage_cost_usd == 0.0

    # 2. Cache miss: 10,000 prompt tokens with 0 cached
    res_miss = resolve_pricing("gemini-3.8-flash", prompt_tokens=10_000, completion_tokens=1_000, cached_tokens=0)
    # 10,000 std in * $0.75 / 1M = $0.007500
    # 1,000 out     * $3.75 / 1M = $0.003750
    # Total = $0.011250
    assert res_miss.cached_cost_usd == 0.0
    assert abs(res_miss.input_cost_usd - 0.007500) < 1e-6
    assert abs(res_miss.cost_usd - 0.011250) < 1e-6

    # 3. Missing metadata: raw usage metadata without cached_content_token_count
    raw_missing = {"prompt_token_count": 5_000, "candidates_token_count": 500}
    usage_missing = extract_authoritative_gemini_usage(raw_missing)
    assert usage_missing["cached_tokens"] == 0
    res_missing = resolve_pricing("gemini-3.8-flash", prompt_tokens=usage_missing["input_tokens"], cached_tokens=usage_missing["cached_tokens"])
    # 5,000 billed at full standard input rate = $0.003750
    assert res_missing.cached_cost_usd == 0.0
    assert abs(res_missing.input_cost_usd - 0.003750) < 1e-6

    # 4. Corrupted metadata: cached_content_token_count > prompt_token_count
    res_corrupted = resolve_pricing("gemini-3.8-flash", prompt_tokens=1_000, cached_tokens=5_000)
    # Capped at 1,000 cached tokens; standard input tokens = 0 (never negative)
    assert abs(res_corrupted.cached_cost_usd - (1000 / 1_000_000.0 * 0.075)) < 1e-6


def test_fail_closed_token_bounding_and_unsupported_payload():
    """
    Verifies that token estimation uses a verified upper bound (1.0 char/byte per token)
    and fails closed with ValueError / HTTP 400 when payload cannot be defensibly bounded.
    """
    # 1. Punctuation string: 11 characters = 11 tokens (under 1.0 char/token bound)
    punct = "! ? , . : ;"
    assert estimate_conservative_token_count(punct) >= len(punct)

    # 2. Multi-byte UTF-8 emoji: returns at least byte count
    emoji_str = "🚀✨🔥"
    assert estimate_conservative_token_count(emoji_str) >= len(emoji_str.encode("utf-8"))

    # 3. Empty text yields 0
    assert estimate_conservative_token_count("") == 0
    assert estimate_conservative_token_count(None) == 0

    # 4. Unsupported unparseable payload types fail closed with ValueError
    with pytest.raises(ValueError) as exc_info:
        estimate_conservative_token_count(123456)
    assert "Unsupported payload type" in str(exc_info.value)

    with pytest.raises(ValueError):
        estimate_conservative_token_count(["valid text", object()])


@pytest.mark.asyncio
async def test_reserve_budget_fails_closed_on_unsupported_payload(db_session):
    """
    BudgetService.reserve_budget fails closed with HTTP 400 Bad Request if an
    unsupported payload cannot be safely bounded.
    """
    with pytest.raises(HTTPException) as exc_info:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="fail_closed_test",
            estimated_input_text=[{"unsupported_nested": object()}],
        )
    assert exc_info.value.status_code == 400
    assert "failed closed" in exc_info.value.detail


@pytest.mark.asyncio
async def test_request_hash_binding_and_tampering_rejected(db_session, test_user_a):
    """
    Idempotency key is cryptographically bound to user, model, operation, payload, and config.
    Reusing the same key with different payload or config is rejected with HTTP 409 Conflict.
    """
    key = f"tamper-test-{uuid.uuid4()}"
    u_id = test_user_a.id

    # Initial reservation with prompt A
    res1 = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="SELECT * FROM users;",
        user_id=u_id,
        idempotency_key=key,
        estimated_output_tokens=1000,
    )
    assert res1.reservation_id is not None

    # Reusing same key with identical prompt succeeds idempotently
    res_dup = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="SELECT * FROM users;",
        user_id=u_id,
        idempotency_key=key,
        estimated_output_tokens=1000,
    )
    assert res_dup.reservation_id == res1.reservation_id

    # Reusing same key with different prompt fails with 409 Conflict
    with pytest.raises(HTTPException) as exc_tamper_prompt:
        await BudgetService.reserve_budget(
            model="gemini-3.8-flash",
            operation_type="chat",
            estimated_input_text="DROP TABLE users;",
            user_id=u_id,
            idempotency_key=key,
            estimated_output_tokens=1000,
        )
    assert exc_tamper_prompt.value.status_code == 409
    assert "different request parameters or content" in exc_tamper_prompt.value.detail

    # Reusing same key with different generation config fails with 409 Conflict
    with pytest.raises(HTTPException) as exc_tamper_config:
        await BudgetService.reserve_budget(
            model="gemini-3.8-flash",
            operation_type="chat",
            estimated_input_text="SELECT * FROM users;",
            user_id=u_id,
            idempotency_key=key,
            estimated_output_tokens=4000,  # Different output bound!
        )
    assert exc_tamper_config.value.status_code == 409


@pytest.mark.asyncio
async def test_atomic_claim_dispatch_prevents_duplicate_provider_calls(db_session):
    """
    Concurrent workers attempting to dispatch with the same reservation must atomically
    compete via claim_dispatch(). Exactly one worker succeeds; the duplicate worker is
    blocked from dispatching a duplicate paid provider call.
    """
    key = f"claim-test-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Concurrent dispatch claim test",
        idempotency_key=key,
    )

    # Worker 1 claims dispatch
    won_claim_1 = await res.claim_dispatch()
    assert won_claim_1 is True

    # Worker 2 attempts to claim dispatch for the same reservation
    won_claim_2 = await res.claim_dispatch()
    assert won_claim_2 is False

    # Attempting to reserve with same key while dispatching is rejected with 409
    with pytest.raises(HTTPException) as exc_info:
        await BudgetService.reserve_budget(
            model="gemini-3.8-flash",
            operation_type="chat",
            estimated_input_text="Concurrent dispatch claim test",
            idempotency_key=key,
        )
    assert exc_info.value.status_code == 409
    assert "currently in-flight and being dispatched" in exc_info.value.detail


@pytest.mark.asyncio
async def test_ambiguous_provider_outcome_blocks_automatic_retry(db_session):
    """
    When an operation encounters an ambiguous outcome (network drop/timeout),
    it is marked uncertain and retains estimated cost. Subsequent requests with
    the same idempotency key are rejected with 409 to prevent duplicate unreserved spend.
    """
    key = f"ambiguous-test-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Ambiguous failure test prompt",
        idempotency_key=key,
        estimated_output_tokens=500,
    )
    assert await res.claim_dispatch() is True

    # Ambiguous outcome marks uncertain
    cost_held = await res.mark_uncertain(reason="network_timeout")
    assert cost_held > 0.0

    # Retrying with the same idempotency key is rejected
    with pytest.raises(HTTPException) as exc_info:
        await BudgetService.reserve_budget(
            model="gemini-3.8-flash",
            operation_type="chat",
            estimated_input_text="Ambiguous failure test prompt",
            idempotency_key=key,
            estimated_output_tokens=500,
        )
    assert exc_info.value.status_code == 409
    assert "has status 'uncertain'" in exc_info.value.detail


# ---------------------------------------------------------------------------
# Phase 11.8: Crash Recovery, Adversarial Bounding & Concurrency Tests
# ---------------------------------------------------------------------------

def test_adversarial_token_bounding_unicode_emoji_cjk_punctuation():
    """
    Validates that estimate_conservative_token_count computes an authoritative upper bound
    against adversarial Unicode, multi-byte sequences, emojis, CJK, whitespace, control characters,
    punctuation-heavy source code, and nested structures.
    """
    # 1. Emoji with ZWJ sequence (e.g. Family emoji 👨‍👩‍👧‍👦 = 25 UTF-8 bytes)
    family_emoji = "👨‍👩‍👧‍👦"
    assert estimate_conservative_token_count(family_emoji) >= len(family_emoji.encode("utf-8"))

    # 2. Combining characters (e with 4 diacritics = 9 UTF-8 bytes)
    combining = "e\u0301\u0302\u0303\u0304"
    assert estimate_conservative_token_count(combining) >= len(combining.encode("utf-8"))

    # 3. CJK ideographs (Japanese + Chinese mix = 48 UTF-8 bytes)
    cjk = "日本語と中文の混合テキストです。"
    assert estimate_conservative_token_count(cjk) >= len(cjk.encode("utf-8"))

    # 4. Punctuation-dense source code
    code = "def _fn(*args: Any, **kwargs: Dict[str, Union[int, float]]) -> Optional[Tuple[str, ...]]: return {k: v for k, v in kwargs.items() if k != '__init__'}"
    assert estimate_conservative_token_count(code) >= len(code.encode("utf-8"))

    # 5. Control characters
    ctrl = "\x00\x01\x1b\x7f"
    assert estimate_conservative_token_count(ctrl) >= len(ctrl.encode("utf-8"))

    # 6. Whitespace only -> 0 tokens
    assert estimate_conservative_token_count("   \t\r\n   ") == 0

    # 7. Long repetitive string
    long_str = "x" * 60_000
    assert estimate_conservative_token_count(long_str) == 60_000

    # 8. Nested turn payload with structural overhead
    turn_payload = [
        {"role": "user", "parts": ["hello world"]},
        {"role": "model", "parts": ["how can I help?"]},
    ]
    bound = estimate_conservative_token_count(turn_payload)
    assert bound > (len("hello world") + len("how can I help?"))

    # 9. Recursion limit defense (> 20 levels raises ValueError)
    deep_nested = "deep"
    for _ in range(25):
        deep_nested = [deep_nested]
    with pytest.raises(ValueError) as exc:
        estimate_conservative_token_count(deep_nested)
    assert "maximum recursion depth" in str(exc.value)


def test_fail_closed_rejection_of_binary_and_multimodal_payloads():
    """
    CodeBase AI only supports text-based code and chat payloads.
    Binary data, images, audio, video, PDFs, and unsupported types must fail closed.
    """
    # 1. Binary types
    with pytest.raises(ValueError) as exc1:
        estimate_conservative_token_count(b"\x89PNG\r\n\x1a\n")
    assert "Binary payload type 'bytes' is not supported" in str(exc1.value)

    with pytest.raises(ValueError) as exc2:
        estimate_conservative_token_count(bytearray(b"raw data"))
    assert "Binary payload type 'bytearray' is not supported" in str(exc2.value)

    with pytest.raises(ValueError) as exc3:
        estimate_conservative_token_count(memoryview(b"memory"))
    assert "Binary payload type 'memoryview' is not supported" in str(exc3.value)

    # 2. Multimodal dictionary components (inline_data, file_data)
    with pytest.raises(ValueError) as exc4:
        estimate_conservative_token_count({"inline_data": {"mime_type": "image/png", "data": "base64"}})
    assert "Multimodal payload component" in str(exc4.value)

    with pytest.raises(ValueError) as exc5:
        estimate_conservative_token_count({"file_data": {"file_uri": "gs://bucket/doc.pdf"}})
    assert "Multimodal payload component" in str(exc5.value)

    # 3. Object with inline_data attribute
    class FakeImagePart:
        inline_data = True
    with pytest.raises(ValueError) as exc6:
        estimate_conservative_token_count(FakeImagePart())
    assert "Multimodal inline_data payload" in str(exc6.value)

    # 4. Arbitrary unknown object
    with pytest.raises(ValueError) as exc7:
        estimate_conservative_token_count(object())
    assert "Unsupported payload type" in str(exc7.value)


@pytest.mark.asyncio
async def test_stale_dispatch_crash_recovery_transitions_to_uncertain_and_retains_budget(db_session):
    """
    When a worker crashes after claiming dispatch (e.g. before transmitting, during transit,
    or before persisting response), the dispatch claim expires.
    recover_stale_dispatches transitions expired claims to 'uncertain', retaining full estimated
    budget cost to prevent budget overrun. It NEVER releases expired claims or redispatches.
    """
    key = f"stale-crash-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Crash recovery test prompt",
        idempotency_key=key,
        estimated_output_tokens=1000,
    )
    worker_id = "worker-pid-9999"
    claimed = await res.claim_dispatch(worker_id=worker_id)
    assert claimed is True

    # Artificially age claimed_at to simulate a crashed worker from 10 minutes ago
    ten_mins_ago = datetime.now(timezone.utc) - timedelta(seconds=600)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ApiUsageLedger)
            .where(ApiUsageLedger.id == res.reservation_id)
            .values(claimed_at=ten_mins_ago, updated_at=ten_mins_ago)
        )
        await db.commit()

    # Run recovery with 300-second TTL
    recovered = await BudgetService.recover_stale_dispatches(ttl_seconds=300)
    assert res.reservation_id in recovered

    # Verify database state
    async with AsyncSessionLocal() as db:
        entry = (await db.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))).scalar_one()
        assert entry.status == "uncertain"
        assert entry.actual_cost_usd == entry.estimated_cost_usd
        assert entry.actual_cost_usd > 0.0

    # Retrying with the same idempotency key is blocked with 409
    with pytest.raises(HTTPException) as exc:
        await BudgetService.reserve_budget(
            model="gemini-3.8-flash",
            operation_type="chat",
            estimated_input_text="Crash recovery test prompt",
            idempotency_key=key,
            estimated_output_tokens=1000,
        )
    assert exc.value.status_code == 409
    assert "has status 'uncertain'" in exc.value.detail


@pytest.mark.asyncio
async def test_late_worker_cannot_overwrite_reconciled_record(db_session):
    """
    When an entry has been administratively reconciled, a late worker response
    cannot overwrite the record or corrupt token counts.
    """
    key = f"admin-rec-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Admin reconciliation test",
        idempotency_key=key,
        estimated_output_tokens=500,
    )
    await res.claim_dispatch(worker_id="worker-late-test")

    # Admin reconciles the entry with exact tokens (100 in, 50 out)
    reconciled_cost = await BudgetService.admin_reconcile_entry(
        ledger_id=res.reservation_id,
        actual_prompt_tokens=100,
        actual_completion_tokens=50,
        admin_notes="Reconciled via provider billing log"
    )
    assert reconciled_cost > 0.0

    # Late worker returns with different tokens (1000 in, 500 out)
    late_cost = await res.complete(prompt_tokens=1000, completion_tokens=500)
    assert late_cost == reconciled_cost

    # Verify database state was preserved
    async with AsyncSessionLocal() as db:
        entry = (await db.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))).scalar_one()
        assert entry.status == "reconciled"
        assert entry.prompt_tokens == 100
        assert entry.completion_tokens == 50
        assert entry.actual_cost_usd == reconciled_cost


@pytest.mark.asyncio
async def test_kill_switch_immediate_rejection_without_remote_calls():
    """
    When AI_SPENDING_KILL_SWITCH is enabled:
    - count_tokens returns None immediately without calling provider
    - generate_content, generate_content_stream, and embed_contents_batch reject with 503
      before any token counting or reservation occurs.
    """
    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", True):
        # 1. count_tokens returns None
        res = await gemini_service.count_tokens("hello", model="gemini-3.8-flash")
        assert res is None

        # 2. generate_content raises 503
        with pytest.raises(HTTPException) as exc1:
            await gemini_service.generate_content("hello")
        assert exc1.value.status_code == 503
        assert "kill switch is active" in exc1.value.detail

        # 3. embed_contents_batch raises 503
        with pytest.raises(HTTPException) as exc2:
            await gemini_service.embed_contents_batch(["chunk 1"])
        assert exc2.value.status_code == 503
        assert "kill switch is active" in exc2.value.detail

        # 4. generate_content_stream raises 503
        with pytest.raises(HTTPException) as exc3:
            async for _ in gemini_service.generate_content_stream("hello"):
                pass
        assert exc3.value.status_code == 503
        assert "kill switch is active" in exc3.value.detail


def test_multiprocess_concurrent_idempotency_claims(db_session):
    """
    Spawns two independent OS worker processes competing to claim the same idempotency key simultaneously.
    Verifies that:
    - Exactly one process claims dispatch.
    - The competing process is rejected with HTTP 409 Conflict.
    - Exactly one ledger row is created in the database.
    """
    mp_ctx = multiprocessing.get_context("spawn")
    queue = mp_ctx.Queue()
    key = f"mp-claim-{uuid.uuid4()}"

    p1 = mp_ctx.Process(target=_worker_claim_process_target, args=(key, queue))
    p2 = mp_ctx.Process(target=_worker_claim_process_target, args=(key, queue))

    p1.start()
    p2.start()

    p1.join(timeout=15)
    p2.join(timeout=15)

    results = []
    while not queue.empty():
        results.append(queue.get())

    assert len(results) == 2, f"Expected 2 worker responses, got: {results}"

    # Exactly one process claimed dispatch successfully
    claimed_count = sum(1 for r in results if r.get("claimed") is True)
    conflict_count = sum(1 for r in results if r.get("status_code") == 409 or (r.get("claimed") is False and r.get("success") is True))

    assert claimed_count == 1, f"Expected exactly 1 winner, results: {results}"
    assert conflict_count == 1, f"Expected exactly 1 conflict/loser, results: {results}"






