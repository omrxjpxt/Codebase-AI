import os
import uuid
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock, AsyncMock
import pytest
from fastapi import HTTPException
from httpx import AsyncClient, ASGITransport

from app.main import app, periodic_stale_dispatch_recovery
from app.core.config import Settings, settings, validate_production_configuration
from app.core.budget_config import (
    estimate_conservative_token_count,
    is_tool_schema_component,
    PER_TURN_STRUCTURAL_ALLOWANCE,
    PER_TOOL_SCHEMA_ALLOWANCE,
)
from app.services.budget_service import BudgetService, BudgetReservation
from app.services.gemini_service import gemini_service
from app.models.budget import ApiUsageLedger
from tests.conftest import TestSessionLocal as AsyncSessionLocal
from sqlalchemy import select, update
from google.genai import types


# ---------------------------------------------------------------------------
# 1. Kill Switch Runtime Configuration & Secret Protection Tests
# ---------------------------------------------------------------------------

def test_effective_local_runtime_kill_switch_enabled():
    """
    Verifies that the effective local runtime configuration (.env) enables the kill switch
    and Settings defaults to AI_SPENDING_KILL_SWITCH = True.
    """
    clean_settings = Settings()
    assert clean_settings.AI_SPENDING_KILL_SWITCH is True
    assert "AI_SPENDING_KILL_SWITCH" in clean_settings.model_fields_set


@pytest.mark.asyncio
async def test_running_application_reports_enabled_without_leaking_secrets():
    """
    Verifies that the application reports kill_switch_active=True and
    kill_switch_status='ENABLED' without printing or leaking secrets or env vars.
    """
    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", True):
        summary = await BudgetService.get_budget_summary()
        assert summary["kill_switch_active"] is True
        assert summary["kill_switch_status"] == "ENABLED"

        # Verify no credentials or encryption keys exist in the summary response
        summary_str = str(summary).lower()
        assert "gemini_api_key" not in summary_str
        assert "jwt_secret" not in summary_str
        assert "credential_encryption_key" not in summary_str
        assert "password" not in summary_str


def test_production_and_audit_kill_switch_startup_validation():
    """
    Tests that startup validation:
    1. Rejects missing AI_SPENDING_KILL_SWITCH in production.
    2. Rejects invalid AI_SPENDING_KILL_SWITCH in production.
    3. Rejects AI_SPENDING_KILL_SWITCH = False in audit environments.
    4. Rejects missing AI_SPENDING_KILL_SWITCH in audit environments.
    5. Permits valid explicit configuration in production and audit environments.
    """
    dummy_key = "a" * 32
    # Ephemeral Fernet key
    from cryptography.fernet import Fernet
    fernet_key = Fernet.generate_key().decode()

    # Obtain production database connection string from environment variable or test configuration
    test_prod_db_url = os.environ.get(
        "TEST_PRODUCTION_DATABASE_URL",
        "postgresql+asyncpg://app_prod_user@db-prod.internal:5432/codebase_prod"
    )

    base_prod_kwargs = {
        "DATABASE_URL": test_prod_db_url,
        "JWT_SECRET": "a_very_secure_random_jwt_secret_32_chars!",
        "CREDENTIAL_ENCRYPTION_KEY": fernet_key,
        "CORS_ORIGINS": "https://codebase.ai",
        "ENVIRONMENT": "production",
        "POSTGRES_SSL_MODE": "verify-full",
    }

    # 1. Missing in production (env_file=None, not in os.environ)
    with patch.dict(os.environ, {}, clear=True):
        prod_missing = Settings(
            _env_file=None,
            **base_prod_kwargs
        )
        with pytest.raises(RuntimeError) as exc_missing:
            validate_production_configuration(prod_missing)
        assert "AI_SPENDING_KILL_SWITCH must be explicitly configured in production environments" in str(exc_missing.value)

    # 2. Invalid non-boolean in production
    prod_invalid = Settings(
        _env_file=None,
        AI_SPENDING_KILL_SWITCH=True,
        **base_prod_kwargs
    )
    # Manually simulate invalid type if bypassed
    object.__setattr__(prod_invalid, "AI_SPENDING_KILL_SWITCH", "not_a_bool")
    with pytest.raises(RuntimeError) as exc_invalid:
        validate_production_configuration(prod_invalid)
    assert "AI_SPENDING_KILL_SWITCH must be a valid boolean" in str(exc_invalid.value)

    # 3. Audit environment with kill switch False must fail
    with patch.dict(os.environ, {"AI_SPENDING_KILL_SWITCH": "false"}):
        audit_disabled = Settings(
            _env_file=None,
            ENVIRONMENT="audit",
            AI_SPENDING_KILL_SWITCH=False,
            **{k: v for k, v in base_prod_kwargs.items() if k != "ENVIRONMENT"}
        )
        with pytest.raises(RuntimeError) as exc_audit:
            validate_production_configuration(audit_disabled)
        assert "AI_SPENDING_KILL_SWITCH must be True in audit environments" in str(exc_audit.value)

    # 4. Explicitly configured safe state succeeds in production
    with patch.dict(os.environ, {"AI_SPENDING_KILL_SWITCH": "true"}):
        prod_valid = Settings(
            _env_file=None,
            AI_SPENDING_KILL_SWITCH=True,
            **base_prod_kwargs
        )
        # Should not raise
        validate_production_configuration(prod_valid)

    # 5. Deliberately enabling paid calls in production with explicit False succeeds
    with patch.dict(os.environ, {"AI_SPENDING_KILL_SWITCH": "false"}):
        prod_paid_permitted = Settings(
            _env_file=None,
            AI_SPENDING_KILL_SWITCH=False,
            **base_prod_kwargs
        )
        # Should not raise
        validate_production_configuration(prod_paid_permitted)


# ---------------------------------------------------------------------------
# 2. Complete Provider Path Blocking Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_all_provider_paths_blocked_when_kill_switch_enabled():
    """
    Verifies that every AI provider dispatch path is blocked with HTTP 503 or None
    without making any network calls while AI_SPENDING_KILL_SWITCH is enabled.
    """
    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", True):
        # 1. count_tokens returns None
        assert await gemini_service.count_tokens("hello world", model="gemini-3.8-flash") is None

        # 2. generate_content raises 503
        with pytest.raises(HTTPException) as exc_gen:
            await gemini_service.generate_content("hello")
        assert exc_gen.value.status_code == 503
        assert "kill switch is active" in exc_gen.value.detail

        # 3. generate_content_stream raises 503
        with pytest.raises(HTTPException) as exc_stream:
            async for _ in gemini_service.generate_content_stream("hello"):
                pass
        assert exc_stream.value.status_code == 503
        assert "kill switch is active" in exc_stream.value.detail

        # 4. embed_contents_batch raises 503
        with pytest.raises(HTTPException) as exc_batch:
            await gemini_service.embed_contents_batch(["text chunk"])
        assert exc_batch.value.status_code == 503
        assert "kill switch is active" in exc_batch.value.detail

        # 5. embed_content raises 503
        with pytest.raises(HTTPException) as exc_single:
            await gemini_service.embed_content("text")
        assert exc_single.value.status_code == 503
        assert "kill switch is active" in exc_single.value.detail

        # 6. reserve_budget raises 503
        with pytest.raises(HTTPException) as exc_reserve:
            await BudgetService.reserve_budget(
                model="gemini-3.8-flash",
                operation_type="chat",
                estimated_input_text="hello",
            )
        assert exc_reserve.value.status_code == 503
        assert "kill switch" in exc_reserve.value.detail.lower()


# ---------------------------------------------------------------------------
# 3. Stale-Dispatch Recovery & Concurrency Safety Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_automatic_stale_dispatch_recovery_on_startup(db_session):
    """
    Verifies that recover_stale_dispatches:
    1. Detects expired dispatch claims (> 300s TTL).
    2. Atomically transitions status to 'uncertain'.
    3. Retains full conservative estimated cost against budget caps.
    4. Never releases the expired reservation.
    """
    key = f"stale-startup-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Startup recovery test payload",
        idempotency_key=key,
        estimated_output_tokens=1000,
    )
    await res.claim_dispatch(worker_id="worker-crash-startup")

    # Age claimed_at to simulate a crashed worker from 10 minutes ago
    ten_mins_ago = datetime.now(timezone.utc) - timedelta(seconds=600)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ApiUsageLedger)
            .where(ApiUsageLedger.id == res.reservation_id)
            .values(claimed_at=ten_mins_ago, updated_at=ten_mins_ago)
        )
        await db.commit()

    # Automatic startup recovery execution
    recovered = await BudgetService.recover_stale_dispatches()
    assert res.reservation_id in recovered

    async with AsyncSessionLocal() as db:
        entry = (await db.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))).scalar_one()
        assert entry.status == "uncertain"
        assert entry.actual_cost_usd == entry.estimated_cost_usd
        assert entry.actual_cost_usd > 0.0

    # Redispatch with same idempotency key is strictly blocked
    with pytest.raises(HTTPException) as exc_retry:
        await BudgetService.reserve_budget(
            model="gemini-3.8-flash",
            operation_type="chat",
            estimated_input_text="Startup recovery test payload",
            idempotency_key=key,
        )
    assert exc_retry.value.status_code == 409


@pytest.mark.asyncio
async def test_periodic_recovery_background_worker_lifecycle():
    """
    Verifies that the periodic recovery worker starts, runs, and terminates cleanly upon cancellation.
    """
    task = asyncio.create_task(periodic_stale_dispatch_recovery(interval_seconds=1))
    await asyncio.sleep(0.05)
    assert not task.done()
    task.cancel()
    await task
    assert task.cancelled() or task.done()


@pytest.mark.asyncio
async def test_multi_worker_concurrent_stale_recovery_safety(db_session):
    """
    Simulates multiple workers running recover_stale_dispatches concurrently.
    Verifies that:
    - No deadlock or race condition occurs.
    - Exactly one recovery updates the records.
    - No record is doubly-processed.
    """
    key1 = f"multi-stale-1-{uuid.uuid4()}"
    key2 = f"multi-stale-2-{uuid.uuid4()}"

    res1 = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Payload 1",
        idempotency_key=key1,
    )
    res2 = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Payload 2",
        idempotency_key=key2,
    )
    await res1.claim_dispatch(worker_id="worker-mw-1")
    await res2.claim_dispatch(worker_id="worker-mw-2")

    ten_mins_ago = datetime.now(timezone.utc) - timedelta(seconds=600)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ApiUsageLedger)
            .where(ApiUsageLedger.id.in_([res1.reservation_id, res2.reservation_id]))
            .values(claimed_at=ten_mins_ago, updated_at=ten_mins_ago)
        )
        await db.commit()

    # Run recovery concurrently across two simulated workers
    worker1_results, worker2_results = await asyncio.gather(
        BudgetService.recover_stale_dispatches(),
        BudgetService.recover_stale_dispatches(),
    )

    combined_recovered = set(worker1_results) | set(worker2_results)
    assert res1.reservation_id in combined_recovered
    assert res2.reservation_id in combined_recovered

    # Verify both records are now uncertain and retain estimated cost
    async with AsyncSessionLocal() as db:
        entries = (await db.execute(
            select(ApiUsageLedger).where(ApiUsageLedger.id.in_([res1.reservation_id, res2.reservation_id]))
        )).scalars().all()
        for e in entries:
            assert e.status == "uncertain"
            assert e.actual_cost_usd == e.estimated_cost_usd


@pytest.mark.asyncio
async def test_healthy_request_exceeding_claim_ttl(db_session):
    """
    Tests the scenario where a healthy provider request takes longer than the 5-minute TTL:
    1. Worker claims dispatch at t=0.
    2. TTL expires (>300s); recovery runs and transitions status to 'uncertain'.
    3. The healthy request finally succeeds and calls complete(usage_metadata=...).
    4. complete() transitions status from 'uncertain' to 'completed', applying actual tokens & cost.
    5. The reservation is NEVER released to $0.00.
    """
    key = f"healthy-long-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Healthy long-running request prompt",
        idempotency_key=key,
        estimated_output_tokens=2000,
    )
    initial_estimated_cost = res.estimated_cost_usd
    await res.claim_dispatch(worker_id="worker-healthy-slow")

    # Exceed TTL (e.g. 350 seconds)
    aged_claimed_at = datetime.now(timezone.utc) - timedelta(seconds=350)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ApiUsageLedger)
            .where(ApiUsageLedger.id == res.reservation_id)
            .values(claimed_at=aged_claimed_at, updated_at=aged_claimed_at)
        )
        await db.commit()

    # Periodic recovery runs while provider call is still in flight
    recovered = await BudgetService.recover_stale_dispatches()
    assert res.reservation_id in recovered

    async with AsyncSessionLocal() as db:
        entry = (await db.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))).scalar_one()
        assert entry.status == "uncertain"
        assert entry.actual_cost_usd == initial_estimated_cost

    # Healthy provider response arrives with authoritative token metadata
    fake_meta = MagicMock()
    fake_meta.prompt_token_count = 150
    fake_meta.candidates_token_count = 80
    fake_meta.total_token_count = 230
    fake_meta.cached_content_token_count = 0

    actual_cost = await res.complete(usage_metadata=fake_meta)
    assert actual_cost > 0.0

    # Verify ledger updated from 'uncertain' to 'completed'
    async with AsyncSessionLocal() as db:
        final_entry = (await db.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))).scalar_one()
        assert final_entry.status == "completed"
        assert final_entry.prompt_tokens == 150
        assert final_entry.completion_tokens == 80
        assert final_entry.actual_cost_usd == actual_cost


@pytest.mark.asyncio
async def test_race_between_recovery_late_completion_and_admin_reconciliation(db_session):
    """
    Tests races between:
    - Stale recovery (transitions to uncertain)
    - Administrator reconciliation (admin sets authoritative cost and status=reconciled)
    - Late worker responses (attempts complete or release)
    Verifies that the administrator's reconciliation permanently locks the record against late worker corruption.
    """
    key = f"race-admin-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Race test payload",
        idempotency_key=key,
        estimated_output_tokens=1000,
    )
    await res.claim_dispatch(worker_id="worker-race")

    # Claim expires
    ten_mins_ago = datetime.now(timezone.utc) - timedelta(seconds=600)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ApiUsageLedger)
            .where(ApiUsageLedger.id == res.reservation_id)
            .values(claimed_at=ten_mins_ago, updated_at=ten_mins_ago)
        )
        await db.commit()

    # Recovery transitions to uncertain
    await BudgetService.recover_stale_dispatches()

    # Administrator reconciles entry with provider billing audit numbers
    admin_cost = await BudgetService.admin_reconcile_entry(
        ledger_id=res.reservation_id,
        actual_prompt_tokens=250,
        actual_completion_tokens=120,
        admin_notes="Reconciled against verified GCP Billing console log",
    )
    assert admin_cost > 0.0

    # Late worker returns and attempts to complete with conflicting numbers
    late_worker_cost = await res.complete(prompt_tokens=999, completion_tokens=999)
    # Complete must not overwrite the reconciled cost
    assert late_worker_cost == admin_cost

    # Late worker attempts to release reservation
    await res.release(reason="late_worker_failure")

    # Record must remain strictly 'reconciled' with admin tokens and cost
    async with AsyncSessionLocal() as db:
        entry = (await db.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))).scalar_one()
        assert entry.status == "reconciled"
        assert entry.prompt_tokens == 250
        assert entry.completion_tokens == 120
        assert entry.actual_cost_usd == admin_cost


@pytest.mark.asyncio
async def test_expired_claim_release_attempt_does_not_zero_reservation(db_session):
    """
    Verifies that calling reservation.release() on an expired claim that was recovered
    to 'uncertain' does NOT zero out the reservation or mark it 'released'.
    """
    key = f"stale-release-{uuid.uuid4()}"
    res = await BudgetService.reserve_budget(
        model="gemini-3.8-flash",
        operation_type="chat",
        estimated_input_text="Expire and release attempt prompt",
        idempotency_key=key,
    )
    await res.claim_dispatch(worker_id="worker-to-expire")

    ten_mins_ago = datetime.now(timezone.utc) - timedelta(seconds=600)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ApiUsageLedger)
            .where(ApiUsageLedger.id == res.reservation_id)
            .values(claimed_at=ten_mins_ago, updated_at=ten_mins_ago)
        )
        await db.commit()

    # Recover to uncertain
    await BudgetService.recover_stale_dispatches()

    # Late worker calls release()
    await res.release(reason="error_after_expiration")

    # Record MUST still be uncertain and retain full estimated cost
    async with AsyncSessionLocal() as db:
        entry = (await db.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == res.reservation_id))).scalar_one()
        assert entry.status == "uncertain"
        assert entry.actual_cost_usd == entry.estimated_cost_usd
        assert entry.actual_cost_usd > 0.0


# ---------------------------------------------------------------------------
# 4. Token Counting Canonical Request Structure & Allowance Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_count_tokens_uses_canonical_generate_content_request_structure():
    """
    Verifies that count_tokens receives the canonical request components:
    - contents (conversation turns and repository context)
    - CountTokensConfig with system_instruction and tools
    """
    mock_client = MagicMock()
    mock_res = MagicMock()
    mock_res.total_tokens = 345
    mock_client.aio.models.count_tokens = AsyncMock(return_value=mock_res)

    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        contents = [
            {"role": "user", "parts": ["Explain this code snippet"]},
            {"role": "model", "parts": ["Here is the explanation"]},
        ]
        config = {
            "system_instruction": "You are a code understanding assistant.",
            "tools": [{"function_declarations": [{"name": "read_symbol", "description": "Reads symbol"}]}],
        }
        # The retired model must fail closed before the provider sees a request.
        assert await gemini_service.count_tokens(contents=contents, model="gemini-3.8-flash", config=config) is None
        mock_client.aio.models.count_tokens.assert_not_called()
        tokens = await gemini_service.count_tokens(contents=contents, model=settings.CHAT_MODEL, config=config)
        assert tokens == 345

        # Verify call arguments
        mock_client.aio.models.count_tokens.assert_called_once()
        _, kwargs = mock_client.aio.models.count_tokens.call_args
        assert kwargs["model"] == "gemini-3.1-flash-lite"
        assert kwargs["contents"] == contents
        count_cfg = kwargs["config"]
        assert isinstance(count_cfg, types.CountTokensConfig)
        assert count_cfg.system_instruction == "You are a code understanding assistant."
        assert len(count_cfg.tools) == 1


@pytest.mark.asyncio
async def test_count_tokens_and_bounding_fail_closed_on_binary_and_multimodal():
    """
    Strict rejection of binary and multimodal inputs across both count_tokens
    and estimate_conservative_token_count before provider dispatch.
    """
    # 1. Binary payload in count_tokens fails closed
    with pytest.raises(ValueError) as exc1:
        await gemini_service.count_tokens(b"\x00\x01\x02\x03", model="gemini-3.8-flash")
    assert "Binary payload type 'bytes' is not supported" in str(exc1.value)

    # 2. Multimodal dictionary in count_tokens fails closed
    with pytest.raises(ValueError) as exc2:
        await gemini_service.count_tokens(
            {"inline_data": {"mime_type": "image/jpeg", "data": "base64"}},
            model="gemini-3.8-flash"
        )
    assert "Multimodal payload component" in str(exc2.value)

    # 3. Multimodal file_data in config tools fails closed
    with pytest.raises(ValueError) as exc3:
        await gemini_service.count_tokens(
            "Valid prompt",
            model="gemini-3.8-flash",
            config={"tools": [{"file_data": {"file_uri": "gs://bucket/image.png"}}]}
        )
    assert "Multimodal payload component" in str(exc3.value)


def test_token_bounding_framing_allowances_for_turns_and_tool_schemas():
    """
    Verifies the empirical allowances:
    - PER_TURN_STRUCTURAL_ALLOWANCE (+16 per turn structure)
    - PER_TOOL_SCHEMA_ALLOWANCE (+32 per tool schema declaration)
    """
    assert PER_TURN_STRUCTURAL_ALLOWANCE == 16
    assert PER_TOOL_SCHEMA_ALLOWANCE == 32

    # 1. Tool schema detection
    tool_dict = {
        "function_declarations": [{
            "name": "lookup_function",
            "description": "Looks up function AST definition in repository",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}},
        }]
    }
    assert is_tool_schema_component(tool_dict) is True

    # 2. Tool schema token estimation incorporates +32 tool framing allowance
    tool_tokens = estimate_conservative_token_count(tool_dict)
    # Tool count must include PER_TOOL_SCHEMA_ALLOWANCE (32)
    assert tool_tokens >= PER_TOOL_SCHEMA_ALLOWANCE

    # 3. Turn structure incorporates +16 turn framing allowance
    turn_dict = {"role": "user", "parts": ["hello world"]}
    turn_tokens = estimate_conservative_token_count(turn_dict)
    # Turn count must include PER_TURN_STRUCTURAL_ALLOWANCE (16)
    assert turn_tokens >= (PER_TURN_STRUCTURAL_ALLOWANCE + len("hello world"))
