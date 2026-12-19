"""Synthetic quota pressure against the isolated PostgreSQL cluster. No provider calls."""
import asyncio
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException
from google.genai.errors import APIError
import pytest
from sqlalchemy import func, select, text

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.models.budget import ApiUsageLedger
from app.models.chunk import Chunk
from app.models.repository import Repository
from app.services import gemini_service as provider, repository_service
from app.services.provider_quota import (
    CHAT, EMBED, Event, LIMITS, QuotaExceeded, approved, boundaries, quota,
)


async def test_atomic_competition_and_persistence(monkeypatch):
    monkeypatch.setitem(LIMITS, CHAT, ((4, 100, 10), (3, 100, 9)))
    outcomes = await asyncio.gather(*(quota(CHAT, i, tokens=25) for i in range(12)),
                                    return_exceptions=True)
    assert outcomes.count(None) == 4
    assert sum(isinstance(o, QuotaExceeded) for o in outcomes) == 8
    for window in provider._windows.values():
        window.attempts.clear()
    async with AsyncSessionLocal() as db:
        assert await db.scalar(select(func.sum(Event.units))) == 4
        assert not await db.scalar(text(
            "SELECT has_table_privilege(current_user, 'provider_quota_events', 'DELETE') "
            "OR has_table_privilege(current_user, 'provider_quota_events', 'UPDATE')"))
    with pytest.raises(QuotaExceeded) as err:
        await quota(CHAT, "someone else")
    assert err.value.waitable and 0 < int(err.value.headers["Retry-After"]) <= 65
    await quota(EMBED, "someone else", units=15, tokens=1000)


async def test_account_and_shared_tokens():
    await quota(EMBED, "alice", units=15, tokens=21000)
    with pytest.raises(QuotaExceeded, match="your account"):
        await quota(EMBED, "alice", tokens=1500)
    await quota(EMBED, "bob", tokens=1500)
    with pytest.raises(QuotaExceeded, match="shared"):
        await quota(EMBED, "bob", tokens=1501)


async def test_daily_limit_keeps_chat_and_files(client, auth_headers_a, test_repo, monkeypatch):
    root = f"/repositories/{test_repo['repo'].id}"
    session = await client.post(root + "/chat-sessions", json={"title": "saved"}, headers=auth_headers_a)
    assert session.status_code == 201
    path = "/repositories/chat-sessions/" + session.json()["id"]
    for model in (CHAT, EMBED):
        monkeypatch.setitem(LIMITS, model, ((8, 200, 3), (8, 200, 3)))
        await quota(model, "other", units=3)
    for route in (path + "/ask", root + "/ask", root + "/reindex?confirm=true"):
        res = await client.post(route, headers=auth_headers_a, json={"question": "Where?"})
        assert res.status_code == 429
        assert "daily" in res.json()["detail"] and "UTC" in res.json()["detail"]
        assert int(res.headers["retry-after"]) > 0
    for route in (root, root + "/files", path):
        assert (await client.get(route, headers=auth_headers_a)).status_code == 200
    assert not settings.AI_SPENDING_KILL_SWITCH


async def test_background_exhaustion_resumable(test_repo, db_session, monkeypatch):
    repo = await db_session.get(Repository, test_repo["repo"].id)
    chunk = await db_session.get(Chunk, test_repo["chunk"].id)
    chunk.embedding = None
    await db_session.commit()
    monkeypatch.setitem(LIMITS, EMBED, ((20, 100, 2), (20, 100, 2)))
    await quota(EMBED, "other", units=2)
    client = MagicMock()
    client.aio.models.count_tokens = AsyncMock()
    monkeypatch.setattr(provider.gemini_service, "_client", client)
    await repository_service.generate_embeddings_for_repo(repo.id, user_id=repo.user_id)
    await db_session.refresh(repo)
    assert repo.status == "ingested" and "daily" in repo.error_message
    client.aio.models.count_tokens.assert_not_awaited()


async def test_retries_spend_quota_and_keep_budget(db_session, monkeypatch):
    monkeypatch.setitem(LIMITS, CHAT, ((3, 100, 3), (3, 100, 3)))
    client = MagicMock()
    client.aio.models.count_tokens = AsyncMock(return_value=SimpleNamespace(total_tokens=10))
    client.aio.models.generate_content = AsyncMock(side_effect=APIError(503, {"error": {}}))
    monkeypatch.setattr(provider.gemini_service, "_client", client)
    monkeypatch.setattr(provider, "_sleep", AsyncMock())
    with pytest.raises(QuotaExceeded):
        await provider.gemini_service.generate_content("question")
    assert client.aio.models.generate_content.await_count == 2
    assert await db_session.scalar(select(func.sum(Event.units))) == 3
    assert await db_session.scalar(select(func.sum(Event.tokens))) == 20
    assert sorted((await db_session.scalars(select(ApiUsageLedger.status))).all()) == [
        "released", "uncertain", "uncertain"]


async def test_provider_cooldown_across_users():
    provider_error = SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "180"}))
    await quota(CHAT, "one", rejection=provider_error)
    with pytest.raises(QuotaExceeded) as err:
        await quota(CHAT, "two")
    assert 175 <= err.value.seconds <= 180
    assert not err.value.waitable


def test_reset_uses_pacific_midnight_and_verification_is_bound():
    for month, hour in [(1, 8), (7, 7)]:
        start, reset = boundaries(datetime(2026, month, 5, 10, tzinfo=timezone.utc))
        assert start.astimezone(timezone.utc).hour == reset.astimezone(timezone.utc).hour == hour
    cfg = settings.model_copy(update={"ENVIRONMENT": "development", "GEMINI_API_KEY": "test",
                                     "GEMINI_FREE_TIER_PIN": sha256(b"development:test").hexdigest()})
    assert approved(cfg)
    cfg.ENVIRONMENT = "production"
    assert not approved(cfg)
    cfg.ENVIRONMENT = "development"
    cfg.GEMINI_API_KEY = "changed"
    assert not approved(cfg)
