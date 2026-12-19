"""Archive handling with isolated PostgreSQL. No external HTTP or AI."""
import io
import uuid
import zipfile
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, select
from sqlalchemy.exc import DataError

from app.core.config import settings
from app.models.repository import Repository
from app.models.file import File
from app.models.chunk import Chunk
from app.services import file_processor as fp, repository_service as service
from app.services.chunking import chunk_file
from app.services.github_service import _save_archive


def archive(items):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for path, data in items.items():
            z.writestr("snapshot/" + path, data)
    return buf.getvalue()


@pytest.mark.parametrize("data,reason", [
    (b"prefix\x00suffix", "NUL"), (b"x\xc0\x80", "Invalid UTF-8"),
    ("hello".encode("utf-16"), "Unsupported encoding"),
    ("hello".encode("utf-32"), "Unsupported encoding"),
    (b"\x01\x02\x03", "Binary"), ("\ud800", "Invalid Unicode"),
])
def test_no_lossy_conversion(data, reason):
    content, message = fp.source_text(data)
    assert content is None and reason in message


def test_source_identity_and_line_numbers():
    text = "\ufeff" + ("const s = '\\0'; // α🎈\r\n" * 300) + "\\u0000\n"
    assert fp.source_text(text.encode()) == (text, None)
    for i, part in enumerate(chunk_file(text)):
        offset = i * 1300
        assert part["content"] == text[offset:offset + 1500]
        assert part["start_line"] == text[:offset].count("\n") + 1
        assert part["end_line"] == text[:offset + 1500].count("\n") + 1


@pytest.mark.parametrize("method", ["upload", "github-import", "import-commit"])
async def test_mixed_sources_all_import_routes(method, client, auth_headers_a, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", True)
    data = archive({"ok.py": "print('✓')\r\n", "web/graph.tsx": b"const x = '\0\0';",
                    "bad.js": b"\xff", "img.png": b"\x89PNG", ".env": "ignore"})
    path = tmp_path / "repo.zip"
    path.write_bytes(data)
    for fn in ("download_github_repo", "download_github_repo_at_commit"):
        monkeypatch.setattr("app.services.github_service." + fn, AsyncMock(return_value=str(path)))
    monkeypatch.setattr("app.api.routers.repositories.get_repository_commit_sha", AsyncMock(return_value="a"*40))
    params = ({"files": {"file": ("repo.zip", data)}} if method == "upload" else
              {"json": {"github_url": "https://github.com/sample/project", "commit_sha": "a"*40}})
    result = await client.post("/repositories/" + method, headers=auth_headers_a, **params)
    assert result.status_code == 201
    assert result.json()["chunk_count"] == 1
    root = "/repositories/" + result.json()["id"]
    files = (await client.get(root + "/files", headers=auth_headers_a)).json()
    by_path = {f["path"]: f for f in files}
    assert len(files) == 4
    for name, reason in [("web/graph.tsx", "NUL"), ("bad.js", "UTF-8"), ("img.png", "Binary")]:
        f = by_path[name]
        assert reason in f["skip_reason"]
        res = await client.get(root + "/files/" + f["id"] + "/content", headers=auth_headers_a)
        assert res.json()["content"] is None and reason in res.json()["skip_reason"]
    chunks = (await client.get(root + "/chunks", headers=auth_headers_a)).json()
    assert [c["content"] for c in chunks] == ["print('✓')\r\n"]


async def test_rollback_after_flush_and_preserve_prior_snapshot(db_session, test_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", True)
    prior = test_repo["repo"]
    path = tmp_path / "repo.zip"
    path.write_bytes(archive({"new.py": "pass\n" * 35000, "later.ts": "x"}))

    def reject_second_file(session, *args):
        if any(isinstance(f, File) and f.path == "later.ts" for f in session.new):
            raise DataError("INSERT INTO files", {"code": "PRIVATE_SENTINEL"}, ValueError("secret"))

    event.listen(db_session.sync_session, "before_flush", reject_second_file)
    for existing in (None, prior.id):
        with pytest.raises(HTTPException) as err:
            await service.process_and_store_repository(db_session, prior.user_id, "incomplete", str(path), repo_id=existing)
        assert err.value.detail == service.IMPORT_FAILED
        assert not await db_session.scalar(select(func.count()).select_from(Repository).where(Repository.name == "incomplete"))
        assert not await db_session.scalar(select(func.count()).select_from(File).where(File.path == "new.py"))
        assert await db_session.get(File, test_repo["file"].id)
        assert (await db_session.get(Chunk, test_repo["chunk"].id)).embedding is not None
    event.remove(db_session.sync_session, "before_flush", reject_second_file)
    repo = await service.process_and_store_repository(db_session, prior.user_id, "recovered", str(path))
    assert repo.status == "ingested"


async def test_hidden_sql_errors_and_legacy_records(client, auth_headers_a, test_repo, db_session, monkeypatch):
    marker = "PRIVATE_SENTINEL"
    raw = f"sqlalchemy.exc.DataError: INSERT INTO files {uuid.uuid4()} {marker}"
    repo = await db_session.get(Repository, test_repo["repo"].id)
    repo.error_message, repo.status = raw, "failed"
    await db_session.commit()
    for endpoint in ["/repositories", f"/repositories/{repo.id}"]:
        response = await client.get(endpoint, headers=auth_headers_a)
        assert response.status_code == 200 and marker not in response.text
    res = await client.post(f"/repositories/{repo.id}/ask", json={"question": "read"}, headers=auth_headers_a)
    assert res.status_code == 400 and marker not in res.text
    monkeypatch.setattr("app.api.routers.repositories.process_and_store_repository",
                        AsyncMock(side_effect=DataError(raw, {"value": marker}, Exception(raw))))
    res = await client.post("/repositories/upload", files={"file": ("repo.zip", b"zip")}, headers=auth_headers_a)
    assert res.status_code == 500 and res.json() == {"detail": service.IMPORT_FAILED}
    res = await client.post("/repositories/github-import", json={"github_url": [marker]}, headers=auth_headers_a)
    assert res.status_code == 422 and marker not in res.text


async def test_limits_fail_explicitly_and_never_index_oversize(client, auth_headers_a, monkeypatch):
    data = archive({"a.py": "x", "b.py": "y"})
    monkeypatch.setattr(fp, "MAX_TOTAL_FILES", 1)
    async def upload():
        return await client.post("/repositories/upload", headers=auth_headers_a, files={"file": ("small.zip", data)})
    assert (await upload()).status_code == 413
    monkeypatch.setattr(fp, "MAX_TOTAL_FILES", 2)
    monkeypatch.setattr(fp, "MAX_TOTAL_UNCOMPRESSED_BYTES", 1)
    assert (await upload()).status_code == 413
    monkeypatch.setattr(fp, "MAX_TOTAL_UNCOMPRESSED_BYTES", 2)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(settings, "MAX_INDEXING_CHUNKS_PER_RUN", 1)
    monkeypatch.setattr(service, "schedule_background_task", lambda _: pytest.fail("AI scheduled"))
    res = await upload()
    assert res.status_code == 201
    data = res.json()
    assert data["status"] == "ingested" and data["chunk_count"] == 2 and data["indexing_limit"] == 1
    response = await client.post(f"/repositories/{data['id']}/reindex?confirm=true", headers=auth_headers_a)
    assert response.status_code == 400 and "hard indexing limit" in response.json()["detail"]


async def test_streaming_download_limit(tmp_path, monkeypatch):
    class Response:
        async def aiter_bytes(self, chunk_size):
            for _ in range(129):
                yield b"a" * chunk_size
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
    path = tmp_path / "repo.zip"
    with pytest.raises(fp.ArchiveLimit):
        await _save_archive(Response(), path)
    assert path.stat().st_size == 1024**2


def test_member_limit_and_root_dotfiles(tmp_path, monkeypatch):
    monkeypatch.setattr(fp, "MAX_FILE_SIZE_BYTES", 4)
    path = tmp_path / "input.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(".env", "key")
        z.writestr(".gitignore", "a")
        z.writestr("large.py", "x" * 5)
        z.writestr("small.py", "abcd")
    rows = {row["path"]: row for row in fp.iter_archive_files(path)}
    assert ".env" not in rows and rows[".gitignore"]["content"] == "a"
    assert rows["large.py"]["content"] is None and "file limit" in rows["large.py"]["skip_reason"]
    assert rows["small.py"]["content"] == "abcd"


async def test_reindex_rejects_unsupported_legacy_text_before_dispatch(test_repo, db_session, monkeypatch):
    chunk = await db_session.get(Chunk, test_repo["chunk"].id)
    chunk.content = "unsupported" + chr(1)
    chunk.embedding = None
    await db_session.commit()
    provider = AsyncMock()
    monkeypatch.setattr(service.gemini_service, "embed_contents_batch", provider)
    await service.generate_embeddings_for_repo(test_repo["repo"].id, user_id=test_repo["repo"].user_id)
    provider.assert_not_awaited()
    repo = await db_session.get(Repository, test_repo["repo"].id)
    assert repo.status == "failed" and repo.error_message == service.INDEX_FAILED
