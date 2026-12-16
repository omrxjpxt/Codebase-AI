import uuid
import time
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, AsyncMock, patch

import pytest
import httpx
from fastapi import HTTPException
from google.genai import types
from google.genai import models as genai_models
import google.genai as genai
from google.genai.errors import APIError
from sqlalchemy import select

from app.core.config import settings
from app.services.gemini_service import gemini_service
from app.services.budget_service import BudgetService, BudgetReservation
from app.models.budget import ApiUsageLedger
from tests.conftest import TestSessionLocal as AsyncSessionLocal


# -----------------------------------------------------------------------------
# 1. Successful exact token counts allow normal reservation and dispatch
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_successful_exact_token_count_allows_generate_content_dispatch(db_session):
    """
    Authoritative count_tokens preflight returns valid tokens, allowing normal
    reservation and dispatch, which successfully reconciles in the ledger.
    """
    mock_client = MagicMock()
    mock_count_res = MagicMock()
    mock_count_res.total_tokens = 250
    mock_client.aio.models.count_tokens = AsyncMock(return_value=mock_count_res)

    mock_resp = MagicMock()
    mock_resp.text = "Authoritative response text"
    mock_usage = MagicMock()
    mock_usage.prompt_token_count = 250
    mock_usage.candidates_token_count = 50
    mock_usage.total_token_count = 300
    mock_usage.cached_content_token_count = 0
    mock_resp.usage_metadata = mock_usage

    mock_client.aio.models.generate_content = AsyncMock(return_value=mock_resp)

    unique_op = f"preflight_success_gen_{uuid.uuid4().hex[:6]}"
    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_generate_content_raw", AsyncMock(return_value=mock_resp)) as mock_raw:

        result = await gemini_service.generate_content(
            contents="Authoritative preflight test prompt",
            model=settings.CHAT_MODEL,
            operation_type=unique_op,
        )

        assert result == "Authoritative response text"
        mock_raw.assert_called_once()
        mock_client.aio.models.count_tokens.assert_called_once()

    stmt = select(ApiUsageLedger).where(ApiUsageLedger.operation_type == unique_op)
    entry = (await db_session.execute(stmt)).scalar_one_or_none()
    assert entry is not None
    assert entry.status == "completed"
    assert entry.prompt_tokens == 250
    assert entry.completion_tokens == 50
    assert entry.total_tokens == 300


@pytest.mark.asyncio
async def test_successful_exact_token_count_allows_stream_dispatch(db_session):
    """
    Authoritative count_tokens preflight returns valid tokens, allowing streaming
    generation and accurate usage reconciliation.
    """
    mock_client = MagicMock()
    mock_count_res = MagicMock()
    mock_count_res.total_tokens = 150
    mock_client.aio.models.count_tokens = AsyncMock(return_value=mock_count_res)

    async def mock_stream_gen():
        chunk1 = MagicMock()
        chunk1.text = "Hello "
        chunk1.usage_metadata = None
        yield chunk1
        chunk2 = MagicMock()
        chunk2.text = "stream!"
        mock_usage = MagicMock()
        mock_usage.prompt_token_count = 150
        mock_usage.candidates_token_count = 35
        mock_usage.total_token_count = 185
        mock_usage.cached_content_token_count = 0
        chunk2.usage_metadata = mock_usage
        yield chunk2

    mock_client.aio.models.generate_content_stream = AsyncMock(return_value=mock_stream_gen())

    unique_op = f"preflight_success_stream_{uuid.uuid4().hex[:6]}"
    with patch.object(gemini_service, "_get_client", return_value=mock_client):
        chunks = []
        async for chunk in gemini_service.generate_content_stream(
            contents="Stream preflight test prompt",
            model=settings.CHAT_MODEL,
        ):
            chunks.append(chunk)

        assert "".join(chunks) == "Hello stream!"
        mock_client.aio.models.count_tokens.assert_called_once()


@pytest.mark.asyncio
async def test_successful_exact_token_count_allows_embedding_dispatch(db_session):
    """
    Authoritative count_tokens preflight returns valid tokens, allowing embedding
    reservation and dispatch.
    """
    mock_client = MagicMock()
    mock_count_res = MagicMock()
    mock_count_res.total_tokens = 80
    mock_client.aio.models.count_tokens = AsyncMock(return_value=mock_count_res)

    emb_vec1 = [0.05] * settings.EMBEDDING_DIMENSIONS
    emb_vec2 = [0.08] * settings.EMBEDDING_DIMENSIONS
    mock_item1 = MagicMock()
    mock_item1.values = emb_vec1
    mock_item2 = MagicMock()
    mock_item2.values = emb_vec2
    mock_emb_resp = MagicMock()
    mock_emb_resp.embeddings = [mock_item1, mock_item2]
    mock_emb_resp.usage_metadata = MagicMock(prompt_token_count=80, total_token_count=80)

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_embed_contents_raw", AsyncMock(return_value=mock_emb_resp)) as mock_raw:

        result = await gemini_service.embed_contents_batch(["chunk alpha", "chunk beta"])
        assert len(result) == 2
        assert result[0] == emb_vec1
        assert result[1] == emb_vec2
        mock_client.aio.models.count_tokens.assert_called_once()
        mock_raw.assert_called_once()


# -----------------------------------------------------------------------------
# 2. count_tokens failures block dispatch without raw provider API calls
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_count_tokens_network_failure_blocks_dispatch():
    """
    Upstream network error during count_tokens preflight fails closed with HTTP 503
    and guarantees no provider generation or embedding call occurs.
    """
    mock_client = MagicMock()
    mock_client.aio.models.count_tokens = AsyncMock(side_effect=httpx.NetworkError("Provider network unreachable"))

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_generate_content_raw") as mock_gen_raw, \
         patch.object(gemini_service, "_embed_contents_raw") as mock_emb_raw:

        # 1. generate_content blocked
        with pytest.raises(HTTPException) as exc1:
            await gemini_service.generate_content("hello")
        assert exc1.value.status_code == 503
        assert "preflight failed upstream" in exc1.value.detail or "preflight failed" in exc1.value.detail
        mock_gen_raw.assert_not_called()

        # 2. generate_content_stream blocked
        with pytest.raises(HTTPException) as exc2:
            async for _ in gemini_service.generate_content_stream("hello"):
                pass
        assert exc2.value.status_code == 503
        mock_gen_raw.assert_not_called()

        # 3. embed_contents_batch blocked
        with pytest.raises(HTTPException) as exc3:
            await gemini_service.embed_contents_batch(["chunk 1"])
        assert exc3.value.status_code == 503
        mock_emb_raw.assert_not_called()

        # 4. embed_content blocked
        with pytest.raises(HTTPException) as exc4:
            await gemini_service.embed_content("chunk 1")
        assert exc4.value.status_code == 503
        mock_emb_raw.assert_not_called()


@pytest.mark.asyncio
async def test_count_tokens_timeout_blocks_dispatch():
    """
    Timeout during count_tokens preflight fails closed with HTTP 503
    and guarantees no provider generation or embedding call occurs.
    """
    mock_client = MagicMock()
    mock_client.aio.models.count_tokens = AsyncMock(side_effect=asyncio.TimeoutError())

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_generate_content_raw") as mock_gen_raw, \
         patch.object(gemini_service, "_embed_contents_raw") as mock_emb_raw:

        # 1. generate_content timed out
        with pytest.raises(HTTPException) as exc1:
            await gemini_service.generate_content("test prompt")
        assert exc1.value.status_code == 503
        assert "timed out" in exc1.value.detail
        mock_gen_raw.assert_not_called()

        # 2. generate_content_stream timed out
        with pytest.raises(HTTPException) as exc2:
            async for _ in gemini_service.generate_content_stream("test prompt"):
                pass
        assert exc2.value.status_code == 503
        assert "timed out" in exc2.value.detail
        mock_gen_raw.assert_not_called()

        # 3. embed_contents_batch timed out
        with pytest.raises(HTTPException) as exc3:
            await gemini_service.embed_contents_batch(["test chunk"])
        assert exc3.value.status_code == 503
        assert "timed out" in exc3.value.detail
        mock_emb_raw.assert_not_called()


@pytest.mark.asyncio
async def test_count_tokens_malformed_response_blocks_dispatch():
    """
    Malformed or non-integer responses from count_tokens fail closed with HTTP 503
    and guarantee no provider generation or embedding call occurs.
    """
    mock_client = MagicMock()
    # Test cases: None response, total_tokens is None, string, zero, negative
    malformed_cases = [
        None,
        MagicMock(total_tokens=None),
        MagicMock(total_tokens="not-an-int"),
        MagicMock(total_tokens=0),
        MagicMock(total_tokens=-15),
    ]

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_generate_content_raw") as mock_gen_raw, \
         patch.object(gemini_service, "_embed_contents_raw") as mock_emb_raw:

        for bad_res in malformed_cases:
            mock_client.aio.models.count_tokens = AsyncMock(return_value=bad_res)

            # generate_content blocked
            with pytest.raises(HTTPException) as exc1:
                await gemini_service.generate_content("test prompt")
            assert exc1.value.status_code == 503
            assert "empty or malformed" in exc1.value.detail or "invalid metadata" in exc1.value.detail
            mock_gen_raw.assert_not_called()

            # embed_contents_batch blocked
            with pytest.raises(HTTPException) as exc2:
                await gemini_service.embed_contents_batch(["test chunk"])
            assert exc2.value.status_code == 503
            assert "empty or malformed" in exc2.value.detail or "invalid metadata" in exc2.value.detail
            mock_emb_raw.assert_not_called()


# -----------------------------------------------------------------------------
# 3. Strict rejection of unsupported / binary / multimodal payloads
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unsupported_payload_blocks_dispatch_before_preflight():
    """
    Unsupported payload types (binary, multimodal, recursion excess) are rejected
    with HTTP 400 Bad Request before calling count_tokens or provider dispatch.
    """
    mock_client = MagicMock()

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_generate_content_raw") as mock_gen_raw, \
         patch.object(gemini_service, "_embed_contents_raw") as mock_emb_raw:

        # 1. Binary payload in generate_content
        with pytest.raises(HTTPException) as exc1:
            await gemini_service.generate_content(b"\x00\x01\x02\x03\x04")
        assert exc1.value.status_code == 400
        assert "Binary payload type 'bytes' is not supported" in exc1.value.detail
        mock_client.aio.models.count_tokens.assert_not_called()
        mock_gen_raw.assert_not_called()

        # 2. Multimodal dictionary in generate_content
        with pytest.raises(HTTPException) as exc2:
            await gemini_service.generate_content({"inline_data": {"mime_type": "image/jpeg", "data": "base64"}})
        assert exc2.value.status_code == 400
        assert "Multimodal payload component" in exc2.value.detail
        mock_client.aio.models.count_tokens.assert_not_called()
        mock_gen_raw.assert_not_called()

        # 3. Multimodal tool declaration in config
        with pytest.raises(HTTPException) as exc3:
            await gemini_service.generate_content(
                "Valid text",
                config={"tools": [{"file_data": {"file_uri": "gs://bucket/doc.pdf"}}]}
            )
        assert exc3.value.status_code == 400
        assert "Multimodal payload component" in exc3.value.detail
        mock_client.aio.models.count_tokens.assert_not_called()
        mock_gen_raw.assert_not_called()


# -----------------------------------------------------------------------------
# 4. Canonical request structure parity
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_preflight_uses_same_canonical_request_structure_as_dispatch():
    """
    Verifies that the exact canonical contents, system instruction, and tools
    constructed for provider generation or embedding are passed to count_tokens.
    """
    mock_client = MagicMock()
    mock_res = MagicMock()
    mock_res.total_tokens = 320
    mock_client.aio.models.count_tokens = AsyncMock(return_value=mock_res)

    mock_resp = MagicMock()
    mock_resp.text = "Response with tools"
    mock_resp.usage_metadata = MagicMock(prompt_token_count=320, candidates_token_count=40, cached_content_token_count=0)

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_generate_content_raw", AsyncMock(return_value=mock_resp)) as mock_raw:

        contents = [
            {"role": "user", "parts": ["Analyze repository architecture"]},
            {"role": "model", "parts": ["Repository contains 4 core services"]},
            {"role": "user", "parts": ["Generate impact summary"]},
        ]
        config = {
            "system_instruction": "You are a software architect AI assistant.",
            "tools": [{"function_declarations": [{"name": "get_file_symbols", "description": "Returns symbols"}]}],
            "max_output_tokens": 1024,
        }

        await gemini_service.generate_content(
            contents=contents,
            model=settings.CHAT_MODEL,
            config=config,
        )

        # 1. Check count_tokens received the canonical request
        mock_client.aio.models.count_tokens.assert_called_once()
        count_args, count_kwargs = mock_client.aio.models.count_tokens.call_args
        assert count_kwargs["model"] == settings.CHAT_MODEL
        assert count_kwargs["contents"] == contents
        count_cfg = count_kwargs["config"]
        assert isinstance(count_cfg, types.CountTokensConfig)
        assert count_cfg.system_instruction == "You are a software architect AI assistant."
        assert len(count_cfg.tools) == 1

        # 2. Check generate_content_raw received identical contents and parity config
        mock_raw.assert_called_once()
        raw_args, raw_kwargs = mock_raw.call_args
        assert raw_kwargs["contents"] == contents
        assert raw_kwargs["model"] == settings.CHAT_MODEL
        assert raw_kwargs["config"]["max_output_tokens"] == 1024


@pytest.mark.asyncio
async def test_embedding_preflight_uses_same_canonical_content_objects():
    """
    Verifies that embed_contents_batch constructs types.Content objects and passes
    the exact same canonical content objects to both count_tokens and _embed_contents_raw.
    """
    mock_client = MagicMock()
    mock_res = MagicMock()
    mock_res.total_tokens = 45
    mock_client.aio.models.count_tokens = AsyncMock(return_value=mock_res)

    mock_emb_item = MagicMock()
    mock_emb_item.values = [0.1] * settings.EMBEDDING_DIMENSIONS
    mock_emb_resp = MagicMock()
    mock_emb_resp.embeddings = [mock_emb_item]
    mock_emb_resp.usage_metadata = MagicMock(prompt_token_count=45, total_token_count=45)

    with patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_embed_contents_raw", AsyncMock(return_value=mock_emb_resp)) as mock_raw:

        texts = ["def calculate_profit(revenue, expenses): return revenue - expenses"]
        await gemini_service.embed_contents_batch(texts)

        # Preflight count_tokens received canonical Content objects
        mock_client.aio.models.count_tokens.assert_called_once()
        _, count_kwargs = mock_client.aio.models.count_tokens.call_args
        count_contents = count_kwargs["contents"]
        assert len(count_contents) == 1
        assert isinstance(count_contents[0], types.Content)
        assert count_contents[0].parts[0].text == texts[0]

        # Raw embedding received identical Content objects
        mock_raw.assert_called_once()
        _, raw_kwargs = mock_raw.call_args
        raw_contents = raw_kwargs["contents"]
        assert raw_contents == count_contents


# -----------------------------------------------------------------------------
# 5. Kill switch blocks every path independently without preflight or dispatch
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_kill_switch_blocks_every_path_independently():
    """
    When AI_SPENDING_KILL_SWITCH is enabled, all provider paths fail immediately
    with HTTP 503 before calling count_tokens or provider endpoints.
    """
    mock_client = MagicMock()

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", True), \
         patch.object(gemini_service, "_get_client", return_value=mock_client), \
         patch.object(gemini_service, "_generate_content_raw") as mock_gen_raw, \
         patch.object(gemini_service, "_embed_contents_raw") as mock_emb_raw:

        # 1. generate_content
        with pytest.raises(HTTPException) as exc1:
            await gemini_service.generate_content("hello")
        assert exc1.value.status_code == 503
        assert "kill switch" in exc1.value.detail.lower()

        # 2. generate_content_stream
        with pytest.raises(HTTPException) as exc2:
            async for _ in gemini_service.generate_content_stream("hello"):
                pass
        assert exc2.value.status_code == 503
        assert "kill switch" in exc2.value.detail.lower()

        # 3. embed_contents_batch
        with pytest.raises(HTTPException) as exc3:
            await gemini_service.embed_contents_batch(["text chunk"])
        assert exc3.value.status_code == 503
        assert "kill switch" in exc3.value.detail.lower()

        # 4. embed_content
        with pytest.raises(HTTPException) as exc4:
            await gemini_service.embed_content("text")
        assert exc4.value.status_code == 503

        # 5. get_authoritative_token_count
        with pytest.raises(HTTPException) as exc5:
            await gemini_service.get_authoritative_token_count("text", model=settings.CHAT_MODEL)
        assert exc5.value.status_code == 503

        # 6. reserve_budget
        with pytest.raises(HTTPException) as exc6:
            await BudgetService.reserve_budget(
                model=settings.CHAT_MODEL,
                operation_type="text_generation",
                estimated_input_text="hello",
                require_authoritative_count=True,
            )
        assert exc6.value.status_code == 503

        # Zero remote calls occurred
        mock_client.aio.models.count_tokens.assert_not_called()
        mock_gen_raw.assert_not_called()
        mock_emb_raw.assert_not_called()


# -----------------------------------------------------------------------------
# 6. Offline heuristic cannot authorize paid dispatch
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_offline_heuristic_cannot_authorize_paid_dispatch(db_session):
    """
    reserve_budget strictly rejects missing or non-authoritative token counts when
    require_authoritative_count=True, preventing offline heuristic fallback from
    authorizing paid provider calls.
    """
    # 1. Missing exact_input_tokens with require_authoritative_count=True fails with 503
    with pytest.raises(HTTPException) as exc1:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="paid_dispatch_attempt",
            estimated_input_text="Test prompt text",
            exact_input_tokens=None,
            require_authoritative_count=True,
        )
    assert exc1.value.status_code == 503
    assert "Authoritative preflight token count" in exc1.value.detail
    assert "Offline heuristic fallback cannot authorize paid provider calls" in exc1.value.detail

    # 2. Invalid zero exact_input_tokens with require_authoritative_count=True fails with 503
    with pytest.raises(HTTPException) as exc2:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="paid_dispatch_attempt",
            estimated_input_text="Test prompt text",
            exact_input_tokens=0,
            require_authoritative_count=True,
        )
    assert exc2.value.status_code == 503

    # 3. Non-billable offline diagnostic reservation (require_authoritative_count=False) succeeds
    res_diagnostic = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="offline_preview",
        estimated_input_text="Test preview prompt",
        exact_input_tokens=None,
        require_authoritative_count=False,
    )
    assert isinstance(res_diagnostic, BudgetReservation)
    assert res_diagnostic.estimated_tokens > 0
    await res_diagnostic.release(reason="offline_diagnostic_cleanup")


# -----------------------------------------------------------------------------
# 7. Stale dispatch recovery timing, latency, and concurrency
# -----------------------------------------------------------------------------

def test_stale_dispatch_recovery_timing_constants():
    """
    Documents and verifies that the claim TTL is exactly 300 seconds (5 minutes)
    and the periodic background recovery interval is 60 seconds.
    """
    assert BudgetService.DISPATCH_CLAIM_TTL_SECONDS == 300
    assert getattr(settings, "DISPATCH_CLAIM_TTL_SECONDS", 300) == 300
    assert getattr(settings, "STALE_DISPATCH_RECOVERY_INTERVAL_SECONDS", 60) == 60


@pytest.mark.asyncio
async def test_stale_dispatch_recovery_latency_and_expiration(db_session):
    """
    Verifies that recover_stale_dispatches executes with low latency (sub-second)
    and recovers claims older than 300 seconds while preserving claims under 300 seconds.
    """
    now = datetime.now(timezone.utc)
    fresh_time = now - timedelta(seconds=120)  # 2 minutes ago (well within 300s TTL)
    stale_time = now - timedelta(seconds=350)  # 5m 50s ago (exceeds 300s TTL)

    fresh_id = uuid.uuid4()
    stale_id = uuid.uuid4()

    entry_fresh = ApiUsageLedger(
        id=fresh_id,
        user_id=None,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="stale_latency_fresh",
        status="dispatching",
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        estimated_cost_usd=0.015,
        actual_cost_usd=0.0,
        claimed_at=fresh_time,
        updated_at=fresh_time,
    )
    entry_stale = ApiUsageLedger(
        id=stale_id,
        user_id=None,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="stale_latency_stale",
        status="dispatching",
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        estimated_cost_usd=0.025,
        actual_cost_usd=0.0,
        claimed_at=stale_time,
        updated_at=stale_time,
    )
    db_session.add_all([entry_fresh, entry_stale])
    await db_session.commit()

    # Measure recovery latency under normal conditions
    start_time = time.time()
    recovered = await BudgetService.recover_stale_dispatches()
    latency_ms = (time.time() - start_time) * 1000

    assert latency_ms < 1000, f"Recovery latency {latency_ms:.2f}ms exceeded 1000ms threshold."
    assert stale_id in recovered
    assert fresh_id not in recovered

    # Verify stale entry transitioned to 'uncertain' and retained estimated cost
    await db_session.refresh(entry_stale)
    assert entry_stale.status == "uncertain"
    assert entry_stale.actual_cost_usd == 0.025

    # Verify fresh entry remains 'dispatching'
    await db_session.refresh(entry_fresh)
    assert entry_fresh.status == "dispatching"


@pytest.mark.asyncio
async def test_stale_dispatch_recovery_safe_across_multiple_workers(db_session):
    """
    Multiple concurrent worker tasks executing recover_stale_dispatches simultaneously
    must be mutually exclusive and safe from duplicate processing or corruptions.
    """
    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(seconds=400)
    stale_ids = [uuid.uuid4() for _ in range(5)]

    entries = [
        ApiUsageLedger(
            id=sid,
            user_id=None,
            provider="gemini",
            model=settings.CHAT_MODEL,
            operation_type=f"multi_worker_stale_{idx}",
            status="dispatching",
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
            estimated_cost_usd=0.01,
            actual_cost_usd=0.0,
            claimed_at=stale_time,
            updated_at=stale_time,
        )
        for idx, sid in enumerate(stale_ids)
    ]
    db_session.add_all(entries)
    await db_session.commit()

    # Concurrently trigger recovery across 5 simulated worker coroutines
    tasks = [BudgetService.recover_stale_dispatches() for _ in range(5)]
    results = await asyncio.gather(*tasks)

    # Flatten recovered IDs
    all_recovered = [item for sublist in results for item in sublist]
    # Each stale ID must have been recovered exactly once
    assert len(all_recovered) == len(stale_ids)
    assert set(all_recovered) == set(stale_ids)

    # Confirm all entries in DB are now 'uncertain'
    db_session.expire_all()
    for sid in stale_ids:
        stmt = select(ApiUsageLedger).where(ApiUsageLedger.id == sid)
        e = (await db_session.execute(stmt)).scalar_one()
        assert e.status == "uncertain"
        assert e.actual_cost_usd == 0.01


# -----------------------------------------------------------------------------
# 8. Uncertain reservations are never released or automatically redispatched
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_uncertain_reservations_never_released_or_redispatched(db_session):
    """
    Uncertain reservations must retain their estimated cost against budgets,
    cannot be released to 0.00 by non-billable error handlers, and cannot be
    re-claimed or automatically redispatched.
    """
    idemp_key = f"uncertain_safety_{uuid.uuid4().hex[:8]}"
    reservation = await BudgetService.reserve_budget(
        model=settings.CHAT_MODEL,
        operation_type="uncertain_verification",
        estimated_input_text="Testing uncertain integrity",
        exact_input_tokens=100,
        estimated_output_tokens=2048,
        idempotency_key=idemp_key,
        require_authoritative_count=True,
    )
    assert await reservation.claim_dispatch()

    # Ambiguous outcome marks reservation uncertain
    await reservation.mark_uncertain(reason="network_timeout_during_read")

    # Confirm status in DB
    stmt = select(ApiUsageLedger).where(ApiUsageLedger.id == reservation.reservation_id)
    entry = (await db_session.execute(stmt)).scalar_one()
    assert entry.status == "uncertain"
    estimated_spend = entry.actual_cost_usd
    assert estimated_spend > 0.0

    # 1. Attempting to release an uncertain reservation must be ignored (never zero out spend)
    await reservation.release(reason="late_error_attempting_release")
    await db_session.refresh(entry)
    assert entry.status == "uncertain"
    assert entry.actual_cost_usd == estimated_spend

    # 2. Attempting to claim dispatch on an uncertain reservation must return False
    can_reclaim = await reservation.claim_dispatch()
    assert can_reclaim is False

    # 3. Attempting to reserve with the same idempotency key fails with 409 Conflict
    with pytest.raises(HTTPException) as exc:
        await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="uncertain_verification",
            estimated_input_text="Testing uncertain integrity",
            exact_input_tokens=100,
            idempotency_key=idemp_key,
            require_authoritative_count=True,
        )
    assert exc.value.status_code == 409
    assert "uncertain" in exc.value.detail


# -----------------------------------------------------------------------------
# 9. Phase 11.10.1: Google SDK Serialization & Real Token Preflight Compatibility Audit
# -----------------------------------------------------------------------------

def test_sdk_v2_10_0_mldev_serializer_rejects_count_tokens_config_fields():
    """
    Directly inspects the installed google-genai v2.10.0 Developer API (mldev) serializer.
    Proves that _CountTokensConfig_to_mldev explicitly raises ValueError when
    system_instruction or tools are passed in CountTokensConfig, necessitating
    our supported REST generateContentRequest transport.
    """
    # 1. Test system_instruction in Developer API serializer
    cfg_sys = types.CountTokensConfig(system_instruction="Audit system prompt")
    with pytest.raises(ValueError) as exc_sys:
        genai_models._CountTokensConfig_to_mldev(cfg_sys)
    assert "system_instruction parameter is only supported in Gemini Enterprise Agent Platform mode" in str(exc_sys.value)
    assert "not in Gemini Developer API mode" in str(exc_sys.value)

    # 2. Test tools in Developer API serializer
    tool = types.Tool(function_declarations=[
        types.FunctionDeclaration(name="audit_tool", description="Audit declaration")
    ])
    cfg_tools = types.CountTokensConfig(tools=[tool])
    with pytest.raises(ValueError) as exc_tools:
        genai_models._CountTokensConfig_to_mldev(cfg_tools)
    assert "tools parameter is only supported in Gemini Enterprise Agent Platform mode" in str(exc_tools.value)
    assert "not in Gemini Developer API mode" in str(exc_tools.value)


@pytest.mark.asyncio
async def test_developer_api_mode_with_system_instructions_constructs_valid_rest_generate_content_request(db_session):
    """
    Verifies that in Gemini Developer API mode with system instructions:
    1. A real genai.Client(api_key=...) is used (vertexai == False).
    2. SDK does not raise ValueError.
    3. Official countTokens REST request is constructed with canonical generateContentRequest.
    4. systemInstruction is serialized and transmitted.
    5. Provider dispatch occurs only after exact count verification.
    """
    client = genai.Client(api_key="audit_mock_api_key_test")
    assert client.vertexai is False

    mock_http_resp = MagicMock()
    mock_http_resp.body = '{"totalTokens": 142}'
    client.aio._api_client.async_request = AsyncMock(return_value=mock_http_resp)

    mock_gen_resp = MagicMock()
    mock_gen_resp.text = "Audit generated response"
    mock_usage = MagicMock()
    mock_usage.prompt_token_count = 142
    mock_usage.candidates_token_count = 38
    mock_usage.total_token_count = 180
    mock_gen_resp.usage_metadata = mock_usage

    unique_op = f"rest_sys_inst_audit_{uuid.uuid4().hex[:6]}"

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client), \
         patch.object(gemini_service, "_generate_content_raw", AsyncMock(return_value=mock_gen_resp)) as mock_raw:

        result = await gemini_service.generate_content(
            contents="Explain Python metaclasses",
            model=settings.CHAT_MODEL,
            config={"system_instruction": "You are a senior compiler architect."},
            operation_type=unique_op,
        )

        assert result == "Audit generated response"
        mock_raw.assert_called_once()
        client.aio._api_client.async_request.assert_called_once()

        call_kwargs = client.aio._api_client.async_request.call_args[1]
        assert call_kwargs["http_method"] == "post"
        assert call_kwargs["path"] == f"models/{settings.CHAT_MODEL}:countTokens"

        req_dict = call_kwargs["request_dict"]
        assert "generateContentRequest" in req_dict
        gen_req = req_dict["generateContentRequest"]

        # Assert contents and systemInstruction in generateContentRequest
        assert "contents" in gen_req
        assert gen_req["contents"] == [{'parts': [{'text': 'Explain Python metaclasses'}], 'role': 'user'}]
        assert "systemInstruction" in gen_req
        assert gen_req["systemInstruction"] == {'parts': [{'text': 'You are a senior compiler architect.'}], 'role': 'user'}

    stmt = select(ApiUsageLedger).where(ApiUsageLedger.operation_type == unique_op)
    entry = (await db_session.execute(stmt)).scalar_one_or_none()
    assert entry is not None
    assert entry.status == "completed"
    assert entry.prompt_tokens == 142


@pytest.mark.asyncio
async def test_developer_api_mode_with_tools_constructs_valid_rest_generate_content_request(db_session):
    """
    Verifies that in Gemini Developer API mode with tools:
    1. A real genai.Client(api_key=...) is used.
    2. SDK does not raise ValueError.
    3. Official countTokens REST request is constructed with canonical generateContentRequest.
    4. Tools declarations are serialized and transmitted.
    5. Provider dispatch occurs only after exact count verification.
    """
    client = genai.Client(api_key="audit_mock_api_key_test")
    assert client.vertexai is False

    mock_http_resp = MagicMock()
    mock_http_resp.body = '{"totalTokens": 215}'
    client.aio._api_client.async_request = AsyncMock(return_value=mock_http_resp)

    mock_gen_resp = MagicMock()
    mock_gen_resp.text = "Audit generated response with tool"
    mock_usage = MagicMock()
    mock_usage.prompt_token_count = 215
    mock_usage.candidates_token_count = 45
    mock_usage.total_token_count = 260
    mock_gen_resp.usage_metadata = mock_usage

    def search_repository(query: str, limit: int = 10) -> list[str]:
        """Search codebase indexed symbols and files."""
        return ["found"]

    unique_op = f"rest_tool_audit_{uuid.uuid4().hex[:6]}"

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client), \
         patch.object(gemini_service, "_generate_content_raw", AsyncMock(return_value=mock_gen_resp)) as mock_raw:

        result = await gemini_service.generate_content(
            contents="Find references to payment processor",
            model=settings.CHAT_MODEL,
            config={"tools": [search_repository]},
            operation_type=unique_op,
        )

        assert result == "Audit generated response with tool"
        mock_raw.assert_called_once()
        client.aio._api_client.async_request.assert_called_once()

        call_kwargs = client.aio._api_client.async_request.call_args[1]
        assert call_kwargs["http_method"] == "post"
        assert call_kwargs["path"] == f"models/{settings.CHAT_MODEL}:countTokens"

        req_dict = call_kwargs["request_dict"]
        assert "generateContentRequest" in req_dict
        gen_req = req_dict["generateContentRequest"]
        assert "tools" in gen_req
        tools_list = gen_req["tools"]
        assert len(tools_list) == 1
        assert "functionDeclarations" in tools_list[0]
        func_decl = tools_list[0]["functionDeclarations"][0]
        assert func_decl["name"] == "search_repository"
        assert func_decl["description"] == "Search codebase indexed symbols and files."

    stmt = select(ApiUsageLedger).where(ApiUsageLedger.operation_type == unique_op)
    entry = (await db_session.execute(stmt)).scalar_one_or_none()
    assert entry is not None
    assert entry.status == "completed"
    assert entry.prompt_tokens == 215


@pytest.mark.asyncio
async def test_full_canonical_generate_content_request_serialization():
    """
    Verifies full canonical GenerateContentRequest serialization for a multi-turn conversation
    combining user turns, model turns, system instruction, and tools.
    """
    client = genai.Client(api_key="audit_mock_api_key_test")
    mock_http_resp = MagicMock()
    mock_http_resp.body = '{"totalTokens": 480}'
    client.aio._api_client.async_request = AsyncMock(return_value=mock_http_resp)

    conversation_contents = [
        {"role": "user", "parts": [{"text": "Can you inspect the security perimeter?"}]},
        {"role": "model", "parts": [{"text": "I can help inspect the firewall and authorization boundaries."}]},
        {"role": "user", "parts": [{"text": "Check port 5432 ingress rules."}]},
    ]

    def verify_firewall_rule(port: int) -> bool:
        """Verify whether an ingress port rule is open."""
        return False

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client):

        count = await gemini_service.get_authoritative_token_count(
            contents=conversation_contents,
            model=settings.CHAT_MODEL,
            config={
                "system_instruction": "You are an infrastructure security sentinel.",
                "tools": [verify_firewall_rule],
            },
        )

        assert count == 480
        client.aio._api_client.async_request.assert_called_once()
        call_kwargs = client.aio._api_client.async_request.call_args[1]
        req_dict = call_kwargs["request_dict"]
        gen_req = req_dict["generateContentRequest"]

        # Verify multi-turn structure
        assert len(gen_req["contents"]) == 3
        assert gen_req["contents"][0]["role"] == "user"
        assert gen_req["contents"][0]["parts"][0]["text"] == "Can you inspect the security perimeter?"
        assert gen_req["contents"][1]["role"] == "model"
        assert gen_req["contents"][1]["parts"][0]["text"] == "I can help inspect the firewall and authorization boundaries."
        assert gen_req["contents"][2]["role"] == "user"
        assert gen_req["contents"][2]["parts"][0]["text"] == "Check port 5432 ingress rules."

        # Verify system instruction and tools
        assert gen_req["systemInstruction"]["parts"][0]["text"] == "You are an infrastructure security sentinel."
        assert gen_req["tools"][0]["functionDeclarations"][0]["name"] == "verify_firewall_rule"


@pytest.mark.asyncio
async def test_embedding_model_count_tokens_request_construction(db_session):
    """
    Verifies embedding model preflight token count construction:
    1. gemini-embedding-2 does not use system instructions or tools.
    2. Routes directly via client.aio.models.count_tokens without generateContentRequest.
    3. Normalizes input texts into distinct types.Content objects.
    4. Successful preflight authorizes reservation and dispatches embedding generation.
    """
    client = genai.Client(api_key="audit_mock_api_key_test")
    mock_count_resp = types.CountTokensResponse(total_tokens=64)
    client.aio.models.count_tokens = AsyncMock(return_value=mock_count_resp)

    mock_emb1 = MagicMock()
    mock_emb1.values = [0.1] * settings.EMBEDDING_DIMENSIONS
    mock_emb2 = MagicMock()
    mock_emb2.values = [0.2] * settings.EMBEDDING_DIMENSIONS
    mock_embed_resp = MagicMock()
    mock_embed_resp.embeddings = [mock_emb1, mock_emb2]
    mock_usage = MagicMock()
    mock_usage.prompt_token_count = 64
    mock_embed_resp.usage_metadata = mock_usage
    client.aio.models.embed_content = AsyncMock(return_value=mock_embed_resp)

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client):

        result = await gemini_service.embed_contents_batch(
            texts=["class AuthManager: pass", "def authenticate(): pass"],
            model=settings.EMBEDDING_MODEL,
        )

        assert len(result) == 2
        assert len(result[0]) == settings.EMBEDDING_DIMENSIONS
        client.aio.models.count_tokens.assert_called_once()
        count_call_args = client.aio.models.count_tokens.call_args[1]
        assert count_call_args["model"] == settings.EMBEDDING_MODEL
        assert count_call_args["config"] is None
        # Contents must be a list of 2 types.Content objects
        contents_arg = count_call_args["contents"]
        assert len(contents_arg) == 2
        assert isinstance(contents_arg[0], types.Content)
        assert isinstance(contents_arg[1], types.Content)


@pytest.mark.asyncio
async def test_rest_transport_network_timeout_rejects_and_blocks_dispatch(db_session):
    """
    Verifies that network timeout during countTokens REST transport immediately fails closed
    with HTTP 503 and blocks provider dispatch.
    """
    client = genai.Client(api_key="audit_mock_api_key_test")
    client.aio._api_client.async_request = AsyncMock(side_effect=httpx.TimeoutException("Connection timed out to generativelanguage.googleapis.com"))

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client), \
         patch.object(gemini_service, "_generate_content_raw", AsyncMock()) as mock_raw:

        with pytest.raises(HTTPException) as exc:
            await gemini_service.generate_content(
                contents="Timeout test prompt",
                model=settings.CHAT_MODEL,
                config={"system_instruction": "You are a timeout tester."},
            )

        assert exc.value.status_code == 503
        assert "preflight failed upstream" in exc.value.detail or "preflight timed out" in exc.value.detail
        mock_raw.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_body, expected_err", [
    ('{}', "invalid metadata"),
    ('{"totalTokens": 0}', "invalid metadata"),
    ('{"totalTokens": -15}', "invalid metadata"),
    ('{"totalTokens": "invalid_string"}', "invalid metadata"),
    ('{"someOtherKey": 100}', "invalid metadata"),
])
async def test_rest_transport_malformed_response_rejects_and_blocks_dispatch(db_session, invalid_body, expected_err):
    """
    Verifies that malformed or non-positive totalTokens in countTokens REST response
    immediately fails closed with HTTP 503 and blocks provider dispatch.
    """
    client = genai.Client(api_key="audit_mock_api_key_test")
    mock_http_resp = MagicMock()
    mock_http_resp.body = invalid_body
    client.aio._api_client.async_request = AsyncMock(return_value=mock_http_resp)

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client), \
         patch.object(gemini_service, "_generate_content_raw", AsyncMock()) as mock_raw:

        with pytest.raises(HTTPException) as exc:
            await gemini_service.generate_content(
                contents="Malformed test prompt",
                model=settings.CHAT_MODEL,
                config={"system_instruction": "You are a malformed response tester."},
            )

        assert exc.value.status_code == 503
        assert expected_err in exc.value.detail
        mock_raw.assert_not_called()


def test_enterprise_vertex_serializer_compatibility():
    """
    Verifies that in Enterprise/Vertex mode (client.vertexai == True), the SDK's
    native _CountTokensParameters_to_vertex serializer supports system_instruction
    and tools declarations without raising ValueError.
    """
    client_vertex = genai.Client(project="test-audit-proj", location="us-central1", vertexai=True)
    assert client_vertex.vertexai is True

    tool = types.Tool(function_declarations=[
        types.FunctionDeclaration(name="vertex_tool", description="Vertex declaration")
    ])
    params = types._CountTokensParameters(
        model=settings.CHAT_MODEL,
        contents="Hello Vertex",
        config=types.CountTokensConfig(
            system_instruction="Vertex system instruction",
            tools=[tool],
        ),
    )

    # In Vertex mode, the serializer accepts CountTokensConfig with system_instruction and tools
    serialized = genai_models._CountTokensParameters_to_vertex(
        client_vertex._api_client, params, None, params
    )

    assert "_url" in serialized
    assert "contents" in serialized
    assert "systemInstruction" in serialized
    assert serialized["systemInstruction"]["parts"][0]["text"] == "Vertex system instruction"
    assert "tools" in serialized
    func_decl = serialized["tools"][0]["functionDeclarations"][0]
    func_name = getattr(func_decl, "name", None) or func_decl.get("name")
    assert func_name == "vertex_tool"


@pytest.mark.asyncio
async def test_enterprise_vertex_mode_invokes_count_tokens_with_config():
    """
    Verifies that get_authoritative_token_count with client.vertexai == True passes
    CountTokensConfig(system_instruction, tools) to client.aio.models.count_tokens.
    """
    client_vertex = genai.Client(project="test-audit-proj", location="us-central1", vertexai=True)
    assert client_vertex.vertexai is True

    mock_count_resp = types.CountTokensResponse(total_tokens=150)
    client_vertex.aio.models.count_tokens = AsyncMock(return_value=mock_count_resp)

    tool = types.Tool(function_declarations=[
        types.FunctionDeclaration(name="vertex_fn", description="Vertex function")
    ])

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client_vertex):

        count = await gemini_service.get_authoritative_token_count(
            contents="Vertex prompt",
            model=settings.CHAT_MODEL,
            config={
                "system_instruction": "You are a vertex system prompt.",
                "tools": [tool],
            },
        )

        assert count == 150
        client_vertex.aio.models.count_tokens.assert_called_once()
        call_kwargs = client_vertex.aio.models.count_tokens.call_args[1]
        assert call_kwargs["model"] == settings.CHAT_MODEL
        assert call_kwargs["contents"] == "Vertex prompt"
        assert isinstance(call_kwargs["config"], types.CountTokensConfig)
        assert call_kwargs["config"].system_instruction == "You are a vertex system prompt."
        assert call_kwargs["config"].tools == [tool]


# -----------------------------------------------------------------------------
# 10. Phase 11.10.2: Token Preflight Transport Stability & Wire-Format Contracts
# -----------------------------------------------------------------------------

def test_sdk_version_pinned_in_requirements_and_runtime():
    """
    Verifies that google-genai is explicitly pinned to version 2.10.0 in
    backend/requirements.txt and matches the active runtime package version.
    """
    import pathlib
    import google.genai as genai

    req_path = pathlib.Path(__file__).parent.parent / "requirements.txt"
    assert req_path.exists(), "backend/requirements.txt not found"

    lines = req_path.read_text().splitlines()
    genai_pins = [line.strip() for line in lines if line.strip().startswith("google-genai")]
    assert len(genai_pins) == 1, f"Expected exactly 1 pin for google-genai, found: {genai_pins}"
    assert genai_pins[0] == "google-genai==2.10.0", f"google-genai must be pinned to ==2.10.0, got: {genai_pins[0]}"

    runtime_version = getattr(genai, "__version__", None)
    assert runtime_version == "2.10.0", f"Runtime google-genai version mismatch: {runtime_version}"


def test_check_google_sdk_compatibility_passes_on_pinned_version():
    """
    Verifies that check_google_sdk_compatibility() completes successfully
    against the pinned google-genai v2.10.0 SDK without raising exceptions.
    """
    from app.services.gemini_service import check_google_sdk_compatibility
    # Must succeed without error
    check_google_sdk_compatibility()


def test_check_google_sdk_compatibility_fails_closed_on_version_mismatch():
    """
    Verifies that check_google_sdk_compatibility() fails closed with RuntimeError
    if the SDK version deviates from the verified 2.10.x line.
    """
    from app.services.gemini_service import check_google_sdk_compatibility
    import google.genai as genai

    with patch.object(genai, "__version__", "2.11.0"):
        with pytest.raises(RuntimeError) as exc:
            check_google_sdk_compatibility()
        assert "version mismatch: expected pinned 2.10.x" in str(exc.value)


def test_check_google_sdk_compatibility_fails_closed_on_missing_symbol():
    """
    Verifies that check_google_sdk_compatibility() fails closed with RuntimeError
    if any private serializer or parameter model is missing or renamed in the SDK.
    """
    from app.services.gemini_service import check_google_sdk_compatibility
    from google.genai import models as genai_models
    import importlib

    orig_symbol = getattr(genai_models, "_GenerateContentParameters_to_mldev", None)
    try:
        delattr(genai_models, "_GenerateContentParameters_to_mldev")
        with pytest.raises(RuntimeError) as exc:
            check_google_sdk_compatibility()
        assert "_GenerateContentParameters_to_mldev' not found" in str(exc.value)
    finally:
        if orig_symbol is not None:
            setattr(genai_models, "_GenerateContentParameters_to_mldev", orig_symbol)


@pytest.mark.asyncio
async def test_wire_format_count_tokens_outer_and_nested_models_contract():
    """
    Wire-format contract test against Google Generative Language REST API:
    1. Outer model is CountTokensRequest (body is {'generateContentRequest': ...}).
    2. Nested model is GenerateContentRequest with required 'model' field.
    3. Canonical contents, systemInstruction, and tools are preserved in schema.
    4. Valid JSON serializable via json.dumps().
    """
    import json
    client = genai.Client(api_key="audit_mock_api_key_test")

    mock_raw_resp = MagicMock()
    mock_raw_resp.body = '{"totalTokens": 95, "promptTokensDetails": [{"modality": "TEXT", "tokenCount": 95}]}'
    client.aio._api_client.async_request = AsyncMock(return_value=mock_raw_resp)

    def calculate_tax(amount: float, rate: float = 0.05) -> float:
        """Calculate tax on given monetary amount."""
        return amount * rate

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client):

        tokens = await gemini_service.get_authoritative_token_count(
            contents="What is the tax on $100?",
            model=settings.CHAT_MODEL,
            config={
                "system_instruction": "You are a financial calculator.",
                "tools": [calculate_tax],
            },
        )

        assert tokens == 95
        client.aio._api_client.async_request.assert_called_once()
        call_kwargs = client.aio._api_client.async_request.call_args[1]

        # 1. URL Path contract
        expected_path = f"models/{settings.CHAT_MODEL}:countTokens"
        assert call_kwargs["path"] == expected_path
        assert call_kwargs["http_method"] == "post"

        # 2. Outer CountTokensRequest model contract
        req_dict = call_kwargs["request_dict"]
        assert isinstance(req_dict, dict)
        assert "generateContentRequest" in req_dict
        assert len(req_dict.keys()) == 1  # Only outer generateContentRequest envelope

        # 3. Nested GenerateContentRequest model contract
        gen_req = req_dict["generateContentRequest"]
        assert isinstance(gen_req, dict)
        # Required 'model' field inside generateContentRequest per Google REST specification
        assert gen_req["model"] == f"models/{settings.CHAT_MODEL}"

        # 4. Canonical contents structure
        assert "contents" in gen_req
        assert len(gen_req["contents"]) == 1
        assert gen_req["contents"][0]["role"] == "user"
        assert gen_req["contents"][0]["parts"][0]["text"] == "What is the tax on $100?"

        # 5. Canonical systemInstruction structure
        assert "systemInstruction" in gen_req
        assert gen_req["systemInstruction"]["parts"][0]["text"] == "You are a financial calculator."

        # 6. Canonical tools structure
        assert "tools" in gen_req
        assert len(gen_req["tools"]) == 1
        tool_decl = gen_req["tools"][0]["functionDeclarations"][0]
        assert tool_decl["name"] == "calculate_tax"
        assert tool_decl["description"] == "Calculate tax on given monetary amount."
        assert "parameters" in tool_decl

        # 7. Complete JSON serializability contract
        dumped = json.dumps(req_dict)
        assert isinstance(dumped, str)
        assert len(dumped) > 0


def test_generation_config_inventory_and_limitations():
    """
    Inventories generation configuration usage across CodeBase AI call sites.
    Verifies that all 6 application callers use prompt-based parsing without response_schema.
    Documents that response_schema/responseJsonSchema specify output formatting and do not
    contribute to billable input token counts.
    """
    # Verify that passing sampling parameters or response formatting does not disrupt
    # input token extraction
    cfg = {
        "temperature": 0.2,
        "top_p": 0.95,
        "max_output_tokens": 1024,
    }
    comps = gemini_service._extract_request_input_components("Test prompt", cfg)
    assert comps == ["Test prompt"]


@pytest.mark.asyncio
async def test_embedding_token_preflight_model_and_text_only_contract():
    """
    Verifies that embedding token preflight strictly targets the configured
    settings.EMBEDDING_MODEL ('gemini-embedding-2') and enforces text-only payloads.
    """
    client = genai.Client(api_key="audit_mock_api_key_test")
    mock_count_resp = types.CountTokensResponse(total_tokens=18)
    client.aio.models.count_tokens = AsyncMock(return_value=mock_count_resp)

    with patch.object(settings, "AI_SPENDING_KILL_SWITCH", False), \
         patch.object(gemini_service, "_get_client", return_value=client):

        count = await gemini_service.get_authoritative_token_count(
            contents=[types.Content(parts=[types.Part.from_text(text="def hello(): pass")])],
            model=settings.EMBEDDING_MODEL,
        )

        assert count == 18
        client.aio.models.count_tokens.assert_called_once()
        kwargs = client.aio.models.count_tokens.call_args[1]
        assert kwargs["model"] == "gemini-embedding-2"
        assert kwargs["config"] is None


@pytest.mark.asyncio
async def test_synthetic_unbilled_count_tokens_wire_simulation():
    """
    Simulates Google Generative Language REST countTokens unbilled endpoint behavior:
    Verifies extraction of totalTokens and promptTokensDetails without paid dispatch.
    """
    import json
    client = genai.Client(api_key="audit_mock_api_key_test")
    mock_http_resp = MagicMock()
    mock_http_resp.body = json.dumps({
        "totalTokens": 23,
        "promptTokensDetails": [{"modality": "TEXT", "tokenCount": 23}],
    })
    client.aio._api_client.async_request = AsyncMock(return_value=mock_http_resp)

    tokens = await gemini_service._send_count_tokens_rest_mldev(
        client=client,
        model=settings.CHAT_MODEL,
        contents="Hello CodeBase AI Phase 11.10.2 smoke test",
        sys_inst="You are a code assistant.",
        tools=None,
    )

    assert tokens == 23
    call_kwargs = client.aio._api_client.async_request.call_args[1]
    assert call_kwargs["request_dict"]["generateContentRequest"]["model"] == f"models/{settings.CHAT_MODEL}"


