"""PostgreSQL acceptance tests for grounded repository chat."""
import json
from unittest.mock import AsyncMock

from fastapi import HTTPException
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.chat import Message
from app.models.chunk import Chunk
from app.models.file import File
from app.models.repository import Repository
from app.services import repository_service, retrieval_service


async def test_noop_reindex_finishes_without_provider(test_repo, test_user_a, db_session, monkeypatch):
    repo_id = test_repo["repo"].id
    repo = await db_session.get(Repository, repo_id)
    repo.status = "indexing"
    await db_session.commit()
    embed = AsyncMock(side_effect=AssertionError("up-to-date chunks cannot require embedding"))
    monkeypatch.setattr(repository_service.gemini_service, "embed_contents_batch", embed)
    await repository_service.generate_embeddings_for_repo(repo_id, user_id=test_user_a.id)
    await db_session.refresh(repo)
    assert repo.status == "indexed" and not repo.error_message
    embed.assert_not_awaited()


async def test_language_priority_and_paused_detail(test_repo, client, auth_headers_a, db_session, monkeypatch):
    repo_id = test_repo["repo"].id
    for i, language in enumerate(["Binary", "Binary", "Gitignore", "Text", "JSON", "Markdown"]):
        db_session.add(File(repository_id=repo_id, path=f"sample{i}", size=3, language=language))
    await db_session.commit()
    monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", True)
    detail = await client.get(f"/repositories/{repo_id}", headers=auth_headers_a)
    assert detail.status_code == 200
    assert detail.json()["kill_switch_active"] is True
    assert detail.json()["file_count"] == 7
    assert detail.json()["languages"][:3] == ["Python", "JSON", "Markdown"]
    response = await client.post(f"/repositories/{repo_id}/ask", headers=auth_headers_a,
                                 json={"question": "What runs?"})
    assert response.status_code == 503


@pytest.mark.parametrize("stale", [None, 0, 2])
async def test_contiguous_active_ranges_only(test_repo, db_session, monkeypatch, stale):
    repo = test_repo["repo"]
    file = await db_session.get(File, test_repo["file"].id)
    lines = ["import foo as f", "result = f.run()", "db.add(result)", "db.commit()"]
    file.content = "\n".join(lines)
    first = await db_session.get(Chunk, test_repo["chunk"].id)
    chunks = [first]
    for index, line in enumerate(lines):
        if index:
            chunk = Chunk(repository_id=repo.id, file_id=file.id)
            db_session.add(chunk)
            chunks.append(chunk)
        chunk = chunks[index]
        chunk.content = line
        chunk.embedding_model = "stale-model" if index == stale else settings.EMBEDDING_MODEL
        chunk.embedding = [1.0 if i == index else 0.0 for i in range(768)]
        chunk.metadata_ = {"path": file.path, "chunk_index": index, "start_line": index + 1, "end_line": index + 1}
    await db_session.commit()
    monkeypatch.setattr(retrieval_service, "generate_query_embedding", AsyncMock(return_value=chunks[1].embedding))
    sources = await retrieval_service.retrieve_relevant_chunks(db_session, repo.id, "run", top_k=1)
    assert len(sources) == 1
    source = sources[0]
    start, end = (2 if stale == 0 else 1), (2 if stale == 2 else 4)
    assert (source["start_line"], source["end_line"]) == (start, end)
    assert source["content"] == "\n".join(lines[start-1:end])
    assert source["chunk_id"] == str(chunks[start-1].id)
    assert "file_content" not in source


async def test_partial_stream_never_saved(test_repo, client, auth_headers_a, db_session, monkeypatch):
    session = await client.post(f"/repositories/{test_repo['repo'].id}/chat-sessions",
                                json={"title": "Failure safety"}, headers=auth_headers_a)
    assert session.status_code == 201
    session_id = session.json()["id"]
    async def partial(**kwargs):
        yield "partial"
        raise HTTPException(503, "Unavailable. Try again later.")
    monkeypatch.setattr(retrieval_service, "generate_query_embedding", AsyncMock(return_value=[0.05] * 768))
    monkeypatch.setattr(repository_service.gemini_service, "generate_content_stream", partial)
    res = await client.post(f"/repositories/chat-sessions/{session_id}/ask",
                            json={"question": "What runs?"}, headers=auth_headers_a)
    frames = [json.loads(line) for line in res.text.splitlines()]
    assert [f["type"] for f in frames] == ["sources", "chunk", "error"]
    assert frames[-1]["status"] == 503
    assert not (await db_session.execute(select(Message).where(Message.chat_session_id == session_id))).all()


@pytest.mark.parametrize("model,level,rate", [
    ("gemini-3.1-flash-lite", "LOW", 1.50),
    ("gemini-3.5-flash-lite", "MINIMAL", 2.50),
])
def test_flash_lite_chat_keeps_accounting_limits(monkeypatch, model, level, rate):
    from app.core.budget_config import get_model_pricing_tier
    from datetime import datetime, timezone
    tier = get_model_pricing_tier(model, as_of=datetime(2026, 12, 18, tzinfo=timezone.utc))
    assert tier.output_rate_per_1m == rate
    monkeypatch.setattr(settings, "MAX_REQUEST_OUTPUT_TOKENS", 768)
    config = retrieval_service.repository_chat_config(model)
    assert config == {"thinking_config": {"thinking_level": level}, "max_output_tokens": 768}
    assert retrieval_service.repository_chat_config("gemini-3.8-flash") == {
        "thinking_config": {"thinking_level": "LOW"}
    }
