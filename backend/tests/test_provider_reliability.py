"""Fault injection for failure semantics only. Uses real isolated PostgreSQL accounting."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import uuid

import pytest
from fastapi import HTTPException
from google.genai.errors import APIError
from sqlalchemy import select

from app.core.config import settings
from app.models.budget import ApiUsageLedger
from app.services import gemini_service as provider


def unavailable(code=503):
    return APIError(code, {"error": {"message": "private diagnostic"}})


@pytest.fixture
def fake_stream(monkeypatch):
    client = MagicMock()
    stream = AsyncMock()
    client.aio.models.generate_content_stream = stream
    monkeypatch.setattr(provider.gemini_service, "_client", client)
    monkeypatch.setattr(provider.gemini_service, "get_authoritative_token_count", AsyncMock(return_value=25))
    return stream


async def records(db):
    return (await db.execute(select(ApiUsageLedger).order_by(ApiUsageLedger.created_at))).scalars().all()


async def run_stream(**kwargs):
    return [text async for text in provider.gemini_service.generate_content_stream("question", **kwargs)]


async def test_overload_bounded_and_accounted(db_session, fake_stream, monkeypatch):
    fake_stream.side_effect = unavailable()
    sleeps = []
    async def delay(seconds):
        sleeps.append(seconds)
    monkeypatch.setattr(provider, "_sleep", delay)
    with pytest.raises(HTTPException) as error:
        await run_stream()
    assert error.value.status_code == 503
    assert "private diagnostic" not in error.value.detail
    assert fake_stream.await_count == 3 and len(sleeps) == 2
    assert 1 <= sleeps[0] <= 1.5 and 2 <= sleeps[1] <= 2.5
    rows = await records(db_session)
    assert len(rows) == 3
    assert all(r.status == "uncertain" and r.actual_cost_usd == r.estimated_cost_usd > 0 for r in rows)


@pytest.mark.parametrize("mode", ["429", "quota", "partial", "deadline", "keyed", "paused", "long_retry_after"])
async def test_cannot_replay(db_session, fake_stream, monkeypatch, mode):
    args = {}
    async def partial():
        yield SimpleNamespace(text="partial")
        raise unavailable()
    async def slow(**kwargs):
        await asyncio.sleep(2)
    async def delay(seconds):
        if mode == "paused":
            monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", True)
    monkeypatch.setattr(provider, "_sleep", delay)
    fake_stream.side_effect = unavailable()
    if mode == "429":
        fake_stream.side_effect = unavailable(429)
    elif mode == "quota":
        monkeypatch.setattr(settings, "CHAT_RETRY_LIMITS", (1, 1000, 5))
    elif mode == "partial":
        fake_stream.side_effect = None
        fake_stream.return_value = partial()
    elif mode == "deadline":
        monkeypatch.setattr(provider, "_PROVIDER_SECONDS", 0.12)
        fake_stream.side_effect = slow
    elif mode == "keyed":
        args["idempotency_key"] = uuid.uuid4().hex
    elif mode == "long_retry_after":
        exc = unavailable()
        exc.response = SimpleNamespace(headers={"retry-after": "60"})
        fake_stream.side_effect = exc
    with pytest.raises(HTTPException) as error:
        await run_stream(**args)
    assert error.value.status_code == {"429": 429, "deadline": 504}.get(mode, 503)
    assert fake_stream.await_count == 1
    rows = await records(db_session)
    assert len(rows) == 1
    if mode == "429":
        assert rows[0].actual_cost_usd == 0
    else:
        assert rows[0].status == "uncertain"


async def test_disconnect_closes_stream_and_retains_cost(db_session, fake_stream):
    closed = asyncio.Event()
    async def interrupted():
        try:
            yield SimpleNamespace(text="partial")
            await asyncio.sleep(2)
        finally:
            closed.set()
    fake_stream.return_value = interrupted()
    stream = provider.gemini_service.generate_content_stream("question")
    assert await anext(stream) == "partial"
    await stream.aclose()
    assert closed.is_set()
    rows = await records(db_session)
    assert len(rows) == 1 and rows[0].status == "uncertain"


async def test_cancel_during_provider_wait(db_session, fake_stream):
    waiting = asyncio.Event()
    async def pending(**kwargs):
        waiting.set()
        await asyncio.sleep(3)
    fake_stream.side_effect = pending
    task = asyncio.create_task(run_stream())
    await asyncio.wait_for(waiting.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    rows = await records(db_session)
    assert len(rows) == 1 and rows[0].status == "uncertain"


async def test_response_parse_error_is_ambiguous(db_session, fake_stream):
    fake_stream.side_effect = ValueError("Provider returned malformed data")
    with pytest.raises(HTTPException) as error:
        await run_stream()
    assert error.value.status_code == 500 and fake_stream.await_count == 1
    rows = await records(db_session)
    assert len(rows) == 1 and rows[0].status == "uncertain"
