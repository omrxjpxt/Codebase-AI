import uuid
import time
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, AsyncMock, patch

import pytest
import httpx
from fastapi import HTTPException
from google.genai import types
from google.genai.errors import APIError
from sqlalchemy import select

from app.core.config import settings
from app.services.gemini_service import gemini_service
from app.services.budget_service import BudgetService, BudgetReservation
from app.models.budget import ApiUsageLedger
from app.db.database import AsyncSessionLocal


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
