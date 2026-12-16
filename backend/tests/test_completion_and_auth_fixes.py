import io
import os
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text

from app.auth.security import (
    create_access_token,
    get_password_hash,
    normalize_email,
    verify_password,
)
from app.core.config import Settings, settings, validate_production_configuration
from app.core.rate_limiter import DistributedRateLimiter
from app.main import app
from app.models.budget import ApiUsageLedger
from app.models.chat import ChatSession, Message
from app.models.chunk import Chunk
from app.models.file import File
from app.models.oauth import OAuthLinkChallenge
from app.models.policy import RepositoryPolicy
from app.models.repository import Repository
from app.models.user import User
from app.schemas.policy import STARTER_POLICY_TEMPLATES
from app.services.architecture_comparison_service import compare_repository_architectures
from app.services.change_set_service import analyze_change_set
from app.services.email_service import hash_one_time_token
from app.services.impact_analysis_service import analyze_change_impact
from app.services.retrieval_service import retrieve_relevant_chunks
from tests.conftest import TestSessionLocal


def _prod_kwargs():
    from cryptography.fernet import Fernet

    return {
        "DATABASE_URL": "postgresql+asyncpg://app_prod_user@db-prod.internal:5432/codebase_prod",
        "JWT_SECRET": "a_very_strong_production_jwt_secret_with_more_than_32_characters",
        "CREDENTIAL_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
        "CORS_ORIGINS": "https://app.codebase.ai",
        "POSTGRES_SSL_MODE": "verify-full",
        "AI_SPENDING_KILL_SWITCH": True,
    }


# ---------------------------------------------------------------------------
# 1. DEV_AUTO_VERIFY_USERS & Production Config Safety
# ---------------------------------------------------------------------------


def test_dev_auto_verify_disabled_by_default_and_forbidden_in_prod_staging_audit():
    default_cfg = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres@localhost:5432/codebase_ai",
        JWT_SECRET="dev_secret_only_for_testing_config_defaults",
    )
    assert default_cfg.DEV_AUTO_VERIFY_USERS is False

    base = _prod_kwargs()
    for env in ("production", "prod", "staging", "audit"):
        bad_cfg = Settings(
            _env_file=None,
            ENVIRONMENT=env,
            DEV_AUTO_VERIFY_USERS=True,
            SMTP_HOST=None,
            **base,
        )
        with pytest.raises(RuntimeError, match="DEV_AUTO_VERIFY_USERS cannot be True"):
            validate_production_configuration(bad_cfg)


# ---------------------------------------------------------------------------
# 2. Registration, Verification, Resend, Forgot/Reset Password & Profile
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_requires_verification_by_default_and_completes_verify_login_flow(client, db_session):
    email = f"VerifyFlow_{uuid.uuid4().hex[:8]}@Example.COM"
    normalized = normalize_email(email)
    captured_tokens = []

    async def fake_send_verify(to_email: str, raw_token: str, name=None):
        captured_tokens.append((to_email, raw_token, name))
        return True

    try:
        with patch("app.api.routers.auth.send_verification_email", side_effect=fake_send_verify):
            res = await client.post(
                "/auth/register",
                json={
                    "email": f"  {email}  ",
                    "name": "  Ada Lovelace  ",
                    "password": "StrongPassword123!",
                    "is_superuser": True,  # Must be ignored
                },
            )
        assert res.status_code == 201
        data = res.json()
        assert data["email"] == normalized
        assert data["name"] == "Ada Lovelace"
        assert data["is_verified"] is False
        assert data["is_superuser"] is False
        assert data["auth_provider"] == "local"
        assert data["has_github_token"] is False
        assert data["verification_required"] is True
        assert len(captured_tokens) == 1
        raw_token = captured_tokens[0][1]
        assert raw_token not in res.text

        # Duplicate case-insensitive registration blocked
        dup_res = await client.post(
            "/auth/register",
            json={"email": normalized.upper(), "password": "StrongPassword123!"},
        )
        assert dup_res.status_code == 400

        # Login blocked while unverified
        login_unverified = await client.post(
            "/auth/login",
            data={"username": normalized, "password": "StrongPassword123!"},
        )
        assert login_unverified.status_code == 403

        # Resend verification returns generic response even for nonexistent email
        resend_unknown = await client.post(
            "/auth/resend-verification",
            json={"email": f"nonexistent_{uuid.uuid4().hex[:8]}@example.com"},
        )
        assert resend_unknown.status_code == 200

        with patch("app.api.routers.auth.send_verification_email", side_effect=fake_send_verify):
            resend_known = await client.post(
                "/auth/resend-verification",
                json={"email": normalized},
            )
        assert resend_known.status_code == 200
        assert resend_known.json()["message"] == resend_unknown.json()["message"]
        assert len(captured_tokens) == 2
        latest_token = captured_tokens[1][1]

        # Old token rejected after resend rotation; new token verifies cleanly
        old_verify = await client.post("/auth/verify-email", json={"token": raw_token})
        assert old_verify.status_code == 400

        verify_res = await client.post("/auth/verify-email", json={"token": latest_token})
        assert verify_res.status_code == 200
        assert verify_res.json()["verified"] is True

        # Replay of verification token rejected
        replay_res = await client.post("/auth/verify-email", json={"token": latest_token})
        assert replay_res.status_code == 400

        # Login succeeds with case-insensitive email & remember_me=true
        login_res = await client.post(
            "/auth/login",
            data={"username": f"  {normalized.upper()} ", "password": "StrongPassword123!", "remember_me": "true"},
        )
        assert login_res.status_code == 200
        assert "access_token" in login_res.cookies
        assert "csrf_token" in login_res.cookies
        assert "Path=/" in login_res.headers.get("set-cookie", "")
    finally:
        await db_session.execute(delete(User).where(User.email == normalized))
        await db_session.commit()


@pytest.mark.asyncio
async def test_dev_auto_verify_works_only_in_development(client, db_session, monkeypatch):
    email = f"devauto_{uuid.uuid4().hex[:8]}@example.com"
    try:
        monkeypatch.setattr(settings, "ENVIRONMENT", "development")
        monkeypatch.setattr(settings, "DEV_AUTO_VERIFY_USERS", True)

        res = await client.post(
            "/auth/register",
            json={"email": email, "name": "Dev User", "password": "StrongPassword123!"},
        )
        assert res.status_code == 201
        data = res.json()
        assert data["is_verified"] is True
        assert data["verification_required"] is False
        assert data["is_superuser"] is False

        login_res = await client.post(
            "/auth/login",
            data={"username": email, "password": "StrongPassword123!"},
        )
        assert login_res.status_code == 200

        # Non-development environment must NEVER auto-verify even if flag is set in memory
        email_staging = f"staging_{uuid.uuid4().hex[:8]}@example.com"
        monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
        res_stg = await client.post(
            "/auth/register",
            json={"email": email_staging, "password": "StrongPassword123!"},
        )
        assert res_stg.status_code == 201
        assert res_stg.json()["is_verified"] is False
        assert res_stg.json()["verification_required"] is True
    finally:
        await db_session.execute(delete(User).where(User.email.like("devauto_%") | User.email.like("staging_%")))
        await db_session.commit()


@pytest.mark.asyncio
async def test_password_reset_profile_change_password_and_github_token_endpoints(client, db_session):
    email = f"reset_{uuid.uuid4().hex[:8]}@example.com"
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email=email,
        name="Initial Name",
        password_hash=get_password_hash("InitialPass123!"),
        is_verified=True,
        auth_provider="local",
    )
    db_session.add(user)
    await db_session.commit()

    captured_reset = []

    async def fake_send_reset(to_email: str, raw_token: str, name=None):
        captured_reset.append(raw_token)
        return True

    try:
        # 1. Forgot password non-enumerating response
        unknown_res = await client.post("/auth/forgot-password", json={"email": "missing_user@example.com"})
        assert unknown_res.status_code == 200

        with patch("app.api.routers.auth.send_password_reset_email", side_effect=fake_send_reset):
            known_res = await client.post("/auth/forgot-password", json={"email": email})
        assert known_res.status_code == 200
        assert known_res.json()["message"] == unknown_res.json()["message"]
        assert len(captured_reset) == 1
        reset_token = captured_reset[0]

        # 2. Verify hashed token is stored in DB (never raw)
        db_session.expire_all()
        refreshed = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
        assert refreshed.reset_token_hash == hash_one_time_token(reset_token)
        assert refreshed.reset_token_hash != reset_token

        # 3. Reset password succeeds and is single-use
        reset_res = await client.post(
            "/auth/reset-password",
            json={"token": reset_token, "new_password": "ResetPassword456!"},
        )
        assert reset_res.status_code == 200

        replay_reset = await client.post(
            "/auth/reset-password",
            json={"token": reset_token, "new_password": "AnotherPassword789!"},
        )
        assert replay_reset.status_code == 400

        # 4. Login with new password
        login_res = await client.post("/auth/login", data={"username": email, "password": "ResetPassword456!"})
        assert login_res.status_code == 200
        token = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 5. PATCH /auth/me updates name
        patch_res = await client.patch("/auth/me", json={"name": "Updated Name"}, headers=headers)
        assert patch_res.status_code == 200
        assert patch_res.json()["name"] == "Updated Name"

        # 6. POST /auth/change-password validates current password
        bad_cp = await client.post(
            "/auth/change-password",
            json={"current_password": "WrongPassword!", "new_password": "NewPassword789!"},
            headers=headers,
        )
        assert bad_cp.status_code == 400

        good_cp = await client.post(
            "/auth/change-password",
            json={"current_password": "ResetPassword456!", "new_password": "NewPassword789!"},
            headers=headers,
        )
        assert good_cp.status_code == 200

        # 7. GET / POST / DELETE /auth/github-token
        get_tok_1 = await client.get("/auth/github-token", headers=headers)
        assert get_tok_1.status_code == 200
        assert get_tok_1.json()["configured"] is False

        fake_pat = "ghp_" + uuid.uuid4().hex[:16]
        post_tok = await client.post("/auth/github-token", json={"token": fake_pat}, headers=headers)
        assert post_tok.status_code == 200
        assert post_tok.json()["configured"] is True

        me_res = await client.get("/auth/me", headers=headers)
        assert me_res.status_code == 200
        assert me_res.json()["has_github_token"] is True
        assert "github_access_token" not in me_res.json()

        del_tok = await client.delete("/auth/github-token", headers=headers)
        assert del_tok.status_code == 200
        assert del_tok.json()["configured"] is False

        # 8. DELETE /auth/me clears both access_token and csrf_token cookies
        del_me = await client.delete("/auth/me", headers=headers)
        assert del_me.status_code == 204
        set_cookie_header = ", ".join(del_me.headers.get_list("set-cookie"))
        assert "access_token=" in set_cookie_header
        assert "csrf_token=" in set_cookie_header
    finally:
        await db_session.execute(delete(User).where(User.id == user_id))
        await db_session.commit()


@pytest.mark.asyncio
async def test_change_password_blocks_oauth_only_and_batched_listings_work(
    client, test_user_a, auth_headers_a, test_repo, db_session
):
    # Test batched GET /repositories and GET /chat-sessions and /auth/me with @test.local user
    me = await client.get("/auth/me", headers=auth_headers_a)
    assert me.status_code == 200
    assert me.json()["email"] == test_user_a.email

    repos = await client.get("/repositories", headers=auth_headers_a)
    assert repos.status_code == 200
    assert any(r["id"] == str(test_repo["repo"].id) and r["file_count"] == 1 for r in repos.json())

    sess = ChatSession(
        user_id=test_user_a.id,
        repository_id=test_repo["repo"].id,
        title="Batched Listing Chat",
    )
    db_session.add(sess)
    await db_session.flush()
    db_session.add(Message(chat_session_id=sess.id, role="user", content="Latest message preview text"))
    await db_session.commit()

    try:
        chats = await client.get("/chat-sessions", headers=auth_headers_a)
        assert chats.status_code == 200
        matched = next(c for c in chats.json() if c["id"] == str(sess.id))
        assert matched["last_message_preview"] == "Latest message preview text"
    finally:
        await db_session.delete(sess)
        await db_session.commit()

    # GitHub-only user cannot call /auth/change-password
    gh_user = User(
        id=uuid.uuid4(),
        email=f"ghonly_{uuid.uuid4().hex[:8]}@example.com",
        password_hash=get_password_hash("RandomInit123!"),
        is_verified=True,
        auth_provider="github",
    )
    db_session.add(gh_user)
    await db_session.commit()
    try:
        gh_tok = create_access_token(data={"sub": gh_user.email})
        res = await client.post(
            "/auth/change-password",
            json={"current_password": "RandomInit123!", "new_password": "NewPassword123!"},
            headers={"Authorization": f"Bearer {gh_tok}"},
        )
        assert res.status_code == 400
    finally:
        await db_session.delete(gh_user)
        await db_session.commit()


@pytest.mark.asyncio
async def test_smtp_email_delivery_and_noop_fallback(monkeypatch):
    from app.services.email_service import send_verification_email, send_password_reset_email

    monkeypatch.setattr(settings, "SMTP_HOST", None)
    assert await send_verification_email("user@example.com", "tok_123", name="Ada") is False

    monkeypatch.setattr(settings, "SMTP_HOST", "localhost")
    monkeypatch.setattr(settings, "SMTP_PORT", 1025)
    monkeypatch.setattr(settings, "SMTP_USE_TLS", False)
    sent_messages = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=10):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, msg):
            sent_messages.append(msg)

    with patch("app.services.email_service.smtplib.SMTP", FakeSMTP):
        ok = await send_password_reset_email("user@example.com", "reset_tok_abc", name="Ada")
    assert ok is True
    assert len(sent_messages) == 1
    assert "reset_tok_abc" in sent_messages[0].get_body(preferencelist=("plain",)).get_content()


# ---------------------------------------------------------------------------
# 3. Bcrypt 72-Byte Password Validation & Guarding
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_72_byte_password_validation_returns_422_and_login_never_crashes(client, test_user_a):
    # 73 ASCII bytes -> 422 on register
    res_reg = await client.post(
        "/auth/register",
        json={"email": f"longpw_{uuid.uuid4().hex[:6]}@example.com", "password": "A" * 73},
    )
    assert res_reg.status_code == 422

    # 25 x 3-byte UTF-8 chars (25 chars, 75 bytes > 72 bytes) -> 422 on register
    res_utf8 = await client.post(
        "/auth/register",
        json={"email": f"utf8pw_{uuid.uuid4().hex[:6]}@example.com", "password": "\u2603" * 25},
    )
    assert res_utf8.status_code == 422

    # 73-byte password on login returns clean 401 (not 500)
    res_login = await client.post(
        "/auth/login",
        data={"username": test_user_a.email, "password": "A" * 73},
    )
    assert res_login.status_code == 401

    assert verify_password("A" * 73, test_user_a.password_hash) is False


# ---------------------------------------------------------------------------
# 4. OAuth CSRF Cookie, Error Redirect & Confirm-Link Counter Fix
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_oauth_callback_sets_csrf_cookie_and_handles_network_errors(db_session):
    state = "oauth_csrf_state_123"
    gh_user_id = str(uuid.uuid4().int % 90000000 + 10000000)
    gh_email = f"oauth_{uuid.uuid4().hex[:8]}@test.local"

    mock_token_resp = MagicMock(status_code=200)
    mock_token_resp.json.return_value = {"access_token": "gho_" + uuid.uuid4().hex[:16]}

    mock_emails_resp = MagicMock(status_code=200)
    mock_emails_resp.json.return_value = [{"email": gh_email, "primary": True, "verified": True}]

    mock_profile_resp = MagicMock(status_code=200)
    mock_profile_resp.json.return_value = {"id": gh_user_id, "login": "octo-dev", "name": "Octo Dev"}

    mock_gh_client = MagicMock()
    mock_gh_client.__aenter__ = AsyncMock(return_value=mock_gh_client)
    mock_gh_client.__aexit__ = AsyncMock(return_value=None)
    mock_gh_client.post = AsyncMock(return_value=mock_token_resp)
    mock_gh_client.get = AsyncMock(side_effect=[mock_emails_resp, mock_profile_resp])

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            c.cookies.set("github_oauth_state", state)
            with patch("app.api.routers.auth.httpx.AsyncClient", return_value=mock_gh_client), \
                 patch.object(settings, "GITHUB_CLIENT_ID", "cid"), \
                 patch.object(settings, "GITHUB_CLIENT_SECRET", "csecret"):
                resp = await c.get(f"/auth/github/callback?code=abc&state={state}", follow_redirects=False)

            assert resp.status_code == 302
            assert "access_token" in resp.cookies
            assert "csrf_token" in resp.cookies
            csrf_val = resp.cookies.get("csrf_token")

            # OAuth user can mutate immediately with cookie + X-CSRF-Token
            mut_resp = await c.post(
                "/auth/github-token",
                json={"token": "ghp_" + uuid.uuid4().hex[:16]},
                headers={"Origin": "http://localhost:3000", "X-CSRF-Token": csrf_val},
            )
            assert mut_resp.status_code == 200
            assert mut_resp.json()["configured"] is True

            # Missing code redirects cleanly to /login?error=missing_code
            c.cookies.set("github_oauth_state", state)
            no_code_resp = await c.get(f"/auth/github/callback?state={state}", follow_redirects=False)
            assert no_code_resp.status_code == 302
            assert "/login?error=missing_code" in no_code_resp.headers["location"]

            # httpx.RequestError redirects cleanly to /login?error=github_network_error
            err_client = MagicMock()
            err_client.__aenter__ = AsyncMock(return_value=err_client)
            err_client.__aexit__ = AsyncMock(return_value=None)
            err_client.post = AsyncMock(side_effect=httpx.ConnectError("connection failed"))

            c.cookies.set("github_oauth_state", state)
            with patch("app.api.routers.auth.httpx.AsyncClient", return_value=err_client), \
                 patch.object(settings, "GITHUB_CLIENT_ID", "cid"), \
                 patch.object(settings, "GITHUB_CLIENT_SECRET", "csecret"):
                net_resp = await c.get(f"/auth/github/callback?code=abc&state={state}", follow_redirects=False)
            assert net_resp.status_code == 302
            assert "/login?error=github_network_error" in net_resp.headers["location"]
    finally:
        await db_session.execute(delete(User).where(User.email == gh_email))
        await db_session.commit()


@pytest.mark.asyncio
async def test_confirm_link_sets_csrf_cookie_and_only_increments_on_bad_password(client, test_user_a, db_session):
    challenge_id = uuid.uuid4().hex
    session_id = f"sess_{uuid.uuid4().hex}"
    challenge = OAuthLinkChallenge(
        id=challenge_id,
        session_id=session_id,
        email=test_user_a.email,
        github_user_id=str(uuid.uuid4().int % 90000000 + 10000000),
        encrypted_access_token="enc_tok",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        failed_attempts=0,
    )
    db_session.add(challenge)
    await db_session.commit()

    client.cookies.set("oauth_link_session", session_id)
    bad = await client.post("/auth/confirm-link", json={"password": "WrongPassword!"})
    assert bad.status_code == 401

    db_session.expire_all()
    c_after_bad = (await db_session.execute(select(OAuthLinkChallenge).where(OAuthLinkChallenge.id == challenge_id))).scalar_one()
    assert c_after_bad.failed_attempts == 1

    good = await client.post("/auth/confirm-link", json={"password": "TestPassword123!"})
    assert good.status_code == 200
    assert "access_token" in good.cookies
    assert "csrf_token" in good.cookies

    db_session.expire_all()
    c_after_good = (await db_session.execute(select(OAuthLinkChallenge).where(OAuthLinkChallenge.id == challenge_id))).scalar_one()
    assert c_after_good.failed_attempts == 1
    assert c_after_good.consumed_at is not None


# ---------------------------------------------------------------------------
# 5. Middleware CSP, CORS Error Headers, & Rate Limiter Pruning
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_docs_csp_and_cors_headers_on_error_responses(client):
    docs_resp = await client.get("/docs")
    assert docs_resp.status_code == 200
    docs_csp = docs_resp.headers.get("Content-Security-Policy", "")
    assert "https://cdn.jsdelivr.net" in docs_csp

    err_resp = await client.get(
        f"/repositories/{uuid.uuid4()}",
        headers={"Origin": "http://localhost:3000"},
    )
    assert err_resp.status_code == 401
    assert err_resp.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_rate_limiter_prunes_expired_and_bounds_history():
    limiter = DistributedRateLimiter(max_requests=5, window_seconds=60, scope="prune", max_history_keys=3)
    now = time.time()
    limiter.history["prune:expired"] = [now - 120]
    limiter.history["prune:k1"] = [now]
    limiter.history["prune:k2"] = [now]
    limiter.history["prune:k3"] = [now]
    limiter.history["prune:k4"] = [now]
    limiter._prune_history(now)
    assert "prune:expired" not in limiter.history
    assert len(limiter.history) == 3


# ---------------------------------------------------------------------------
# 6. Kill-Switch 'ingested' Status, Upload Sanitization, Orphan Chat & Import
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_kill_switch_ingestion_stays_ingested_and_chat_avoids_orphan_messages(
    client, test_user_a, auth_headers_a, db_session, monkeypatch
):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("myproj/src/app.py", "def hello():\n    return 'world'\n")
    buf.seek(0)

    monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", True)

    # 1. Missing or invalid filename rejected cleanly (400/422, not 500)
    bad_ext = await client.post(
        "/repositories/upload",
        headers=auth_headers_a,
        files={"file": ("../evil.txt", b"hello", "text/plain")},
    )
    assert bad_ext.status_code == 400

    # 2. Path prefix in filename sanitized & uploaded repo gets 'ingested' status under kill switch
    upload_res = await client.post(
        "/repositories/upload",
        headers=auth_headers_a,
        files={"file": ("nested/dir/demo-app.zip", buf.getvalue(), "application/zip")},
    )
    assert upload_res.status_code == 201
    repo_data = upload_res.json()
    repo_id = uuid.UUID(repo_data["id"])
    assert repo_data["name"] == "demo-app"
    assert repo_data["status"] == "ingested"
    assert repo_data["file_count"] == 1
    assert repo_data["chunk_count"] >= 1
    assert repo_data["indexed_chunk_count"] == 0
    assert repo_data["is_indexed"] is False

    try:
        # 3. File explorer, search, and AST impact analysis all work on 'ingested' repo
        files_res = await client.get(f"/repositories/{repo_id}/files", headers=auth_headers_a)
        assert files_res.status_code == 200
        assert len(files_res.json()) == 1

        impact_res = await client.post(
            f"/repositories/{repo_id}/impact-analysis",
            headers=auth_headers_a,
            json={"file_path": "src/app.py", "include_ai_explanation": True},
        )
        assert impact_res.status_code == 200
        assert impact_res.json()["ai_explanation"] is None
        assert any("kill switch" in lim.lower() for lim in impact_res.json()["limitations"])

        # 4. /generate-summary returns crisp 503 when kill switch is active,
        # and returns full counts when kill switch is inactive & API key configured
        sum_res = await client.post(f"/repositories/{repo_id}/generate-summary", headers=auth_headers_a)
        assert sum_res.status_code == 503

        monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", False)
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
        with patch("app.services.repository_service.generate_repository_summary", new_callable=AsyncMock):
            sum_ok = await client.post(f"/repositories/{repo_id}/generate-summary", headers=auth_headers_a)
        assert sum_ok.status_code == 200
        sum_json = sum_ok.json()
        assert sum_json["file_count"] == 1
        assert sum_json["chunk_count"] >= 1
        assert sum_json["indexed_chunk_count"] == 0
        assert sum_json["is_indexed"] is False
        monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", True)

        # 5. /ask returns crisp 503 (not 400 'failed')
        ask_res = await client.post(
            f"/repositories/{repo_id}/ask",
            headers=auth_headers_a,
            json={"question": "Explain hello"},
        )
        assert ask_res.status_code == 503
        assert "kill switch" in ask_res.json()["detail"].lower()

        # 6. Chat session /ask returns 503 and leaves ZERO orphan user messages
        sess_res = await client.post(
            f"/repositories/{repo_id}/chat-sessions",
            headers=auth_headers_a,
            json={"title": "Test Session"},
        )
        assert sess_res.status_code == 201
        sess_id = uuid.UUID(sess_res.json()["id"])

        chat_ask = await client.post(
            f"/repositories/chat-sessions/{sess_id}/ask",
            headers=auth_headers_a,
            json={"question": "Should not create orphan message"},
        )
        assert chat_ask.status_code == 503

        msgs = (
            await db_session.execute(select(Message).where(Message.chat_session_id == sess_id))
        ).scalars().all()
        assert len(msgs) == 0
    finally:
        repo_obj = (await db_session.execute(select(Repository).where(Repository.id == repo_id))).scalar_one_or_none()
        if repo_obj:
            await db_session.delete(repo_obj)
            await db_session.commit()


@pytest.mark.asyncio
async def test_github_import_strips_dot_git_and_forwards_token(client, auth_headers_a, db_session, tmp_path, monkeypatch):
    fake_zip = tmp_path / "repo.zip"
    with zipfile.ZipFile(fake_zip, "w") as zf:
        zf.writestr("owner-demo-1234567/index.py", "print('ok')\n")

    monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", True)
    captured = {}

    async def fake_download(url: str, token=None):
        captured["url"] = url
        captured["token"] = token
        return str(fake_zip)

    expected_header_pat = "ghp_" + uuid.uuid4().hex[:16]
    with patch("app.services.github_service.download_github_repo", side_effect=fake_download), \
         patch("app.api.routers.repositories.get_repository_commit_sha", return_value="abc1234567890"):
        res = await client.post(
            "/repositories/github-import",
            headers={**auth_headers_a, "X-GitHub-Token": expected_header_pat},
            json={"github_url": "https://github.com/octocat/Hello-World.git"},
        )

    assert res.status_code == 201
    data = res.json()
    try:
        assert data["name"] == "Hello-World"
        assert data["github_url"] == "https://github.com/octocat/Hello-World"
        assert data["commit_sha"] == "abc1234567890"
        assert data["status"] == "ingested"
        assert captured["token"] == expected_header_pat
    finally:
        repo_obj = (await db_session.execute(select(Repository).where(Repository.id == uuid.UUID(data["id"])))).scalar_one_or_none()
        if repo_obj:
            await db_session.delete(repo_obj)
            await db_session.commit()


# ---------------------------------------------------------------------------
# 7. Per-User Budget Attribution Across Services
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_analysis_and_retrieval_services_pass_user_and_repo_ids_for_budget_attribution(
    test_user_a, test_repo, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")

    repo = test_repo["repo"]
    calls = []

    async def fake_generate_content(**kwargs):
        calls.append(kwargs)
        return "{}"

    with patch("app.services.impact_analysis_service.gemini_service.generate_content", side_effect=fake_generate_content):
        await analyze_change_impact(
            db=db_session,
            repo_id=repo.id,
            user_id=test_user_a.id,
            target_file_path="src/main.py",
            include_ai_explanation=True,
        )

    with patch("app.services.change_set_service.gemini_service.generate_content", side_effect=fake_generate_content):
        await analyze_change_set(
            db=db_session,
            repo_id=repo.id,
            user_id=test_user_a.id,
            changed_files_input=[{"path": "src/main.py", "change_type": "modified"}],
            include_ai_explanation=True,
        )

    with patch("app.services.architecture_comparison_service.gemini_service.generate_content", side_effect=fake_generate_content):
        await compare_repository_architectures(
            db=db_session,
            baseline_repo=repo,
            candidate_repo=repo,
            include_ai_explanation=True,
            user_id=test_user_a.id,
        )

    assert len(calls) >= 3
    for c in calls:
        assert c["user_id"] == test_user_a.id
        assert c["repository_id"] == repo.id

    with patch("app.services.retrieval_service.gemini_service.embed_content", return_value=[0.05] * 768) as mock_emb:
        await retrieve_relevant_chunks(db_session, repo.id, "main", top_k=2, user_id=test_user_a.id)
        mock_emb.assert_called_once()
        assert mock_emb.call_args.kwargs["user_id"] == test_user_a.id
        assert mock_emb.call_args.kwargs["repository_id"] == repo.id


# ---------------------------------------------------------------------------
# 8. Policy Partial PUT Validation, Templates & Ledger NULL Immutability
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_policy_partial_put_validation_and_starter_template_fields(client, test_user_a, auth_headers_a, db_session):
    for tpl in STARTER_POLICY_TEMPLATES:
        assert tpl["is_enabled"] is True
        assert isinstance(tpl["category"], str) and tpl["category"]

    repo_id = uuid.uuid4()
    repo = Repository(id=repo_id, user_id=test_user_a.id, name="policy-put-val", status="indexed")
    db_session.add(repo)
    await db_session.commit()

    try:
        create_res = await client.post(
            f"/repositories/{repo_id}/policies",
            headers=auth_headers_a,
            json={
                "name": "Ops Gate",
                "rule_type": "operational_risk_threshold",
                "severity": "high",
                "parameters": {"threshold": 50},
            },
        )
        assert create_res.status_code == 201
        pol_id = create_res.json()["id"]

        # Partial PUT omitting rule_type MUST still reject out-of-bounds threshold, bad max_allowed, bad categories
        for bad_params in (
            {"threshold": 150},
            {"threshold": -5},
            {"threshold": True},
            {"max_allowed": -1},
            {"categories": [123]},
        ):
            bad_put = await client.put(
                f"/repositories/{repo_id}/policies/{pol_id}",
                headers=auth_headers_a,
                json={"parameters": bad_params},
            )
            assert bad_put.status_code == 422
    finally:
        await db_session.execute(delete(Repository).where(Repository.id == repo_id))
        await db_session.commit()


@pytest.mark.asyncio
async def test_ledger_trigger_blocks_setting_user_id_to_null(test_user_a, db_session):
    entry_id = uuid.uuid4()
    entry = ApiUsageLedger(
        id=entry_id,
        user_id=test_user_a.id,
        provider="gemini",
        model="gemini-3.8-flash",
        operation_type="chat",
        status="completed",
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        estimated_cost_usd=Decimal("0.001"),
        actual_cost_usd=Decimal("0.001"),
    )
    db_session.add(entry)
    await db_session.commit()

    with pytest.raises(Exception) as exc_info:
        await db_session.execute(
            text("UPDATE api_usage_ledger SET user_id = NULL WHERE id = :lid"),
            {"lid": entry_id},
        )
        await db_session.commit()
    assert "immutable" in str(exc_info.value).lower()
    await db_session.rollback()

    await db_session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true)"))
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == entry_id))
    await db_session.commit()


@pytest.mark.asyncio
async def test_delete_me_succeeds_even_with_finalized_ledger_records(db_session):
    email = f"del_ledger_{uuid.uuid4().hex[:8]}@example.com"
    uid = uuid.uuid4()
    lid = uuid.uuid4()
    u = User(
        id=uid,
        email=email,
        password_hash=get_password_hash("TestPassword123!"),
        is_verified=True,
    )
    db_session.add(u)
    await db_session.commit()

    entry = ApiUsageLedger(
        id=lid,
        user_id=uid,
        provider="gemini",
        model="gemini-3.8-flash",
        operation_type="chat",
        status="completed",
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        estimated_cost_usd=Decimal("0.001"),
        actual_cost_usd=Decimal("0.001"),
    )
    db_session.add(entry)
    await db_session.commit()

    tok = create_access_token(data={"sub": email})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        res = await c.delete("/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert res.status_code == 204

    db_session.expire_all()
    preserved = (await db_session.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == lid))).scalar_one()
    assert preserved.user_id is None

    await db_session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true)"))
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == lid))
    await db_session.commit()


# ---------------------------------------------------------------------------
# 9. Global Search Join Fix, Tenant RLS Isolation & Superuser Verification Guard
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_global_search_returns_all_resource_types_and_enforces_tenant_isolation(
    client, test_user_a, auth_headers_a, test_user_b, auth_headers_b, db_session
):
    repo_a_id = uuid.uuid4()
    repo_b_id = uuid.uuid4()
    file_a_id = uuid.uuid4()
    file_b_id = uuid.uuid4()

    repo_a = Repository(id=repo_a_id, user_id=test_user_a.id, name="alpha-search-repo", status="ingested")
    repo_b = Repository(id=repo_b_id, user_id=test_user_b.id, name="beta-search-repo", status="ingested")
    db_session.add_all([repo_a, repo_b])
    await db_session.flush()

    file_a = File(
        id=file_a_id,
        repository_id=repo_a_id,
        path="src/alpha_search_file.py",
        language="Python",
        size=42,
        content="def alpha_search_fn():\n    return 'alpha_secret'\n",
    )
    file_b = File(
        id=file_b_id,
        repository_id=repo_b_id,
        path="src/beta_search_file.py",
        language="Python",
        size=40,
        content="def beta_search_fn():\n    return 'beta_secret'\n",
    )
    db_session.add_all([file_a, file_b])
    await db_session.flush()

    chunk_a = Chunk(
        id=uuid.uuid4(),
        repository_id=repo_a_id,
        file_id=file_a_id,
        content="def alpha_search_fn():\n    return 'alpha_secret'\n",
        metadata_={"chunk_index": 0, "path": "src/alpha_search_file.py"},
    )
    chunk_b = Chunk(
        id=uuid.uuid4(),
        repository_id=repo_b_id,
        file_id=file_b_id,
        content="def beta_search_fn():\n    return 'beta_secret'\n",
        metadata_={"chunk_index": 0, "path": "src/beta_search_file.py"},
    )
    chat_a = ChatSession(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        repository_id=repo_a_id,
        title="Alpha Search Chat",
    )
    chat_b = ChatSession(
        id=uuid.uuid4(),
        user_id=test_user_b.id,
        repository_id=repo_b_id,
        title="Beta Search Chat",
    )
    db_session.add_all([chunk_a, chunk_b, chat_a, chat_b])
    await db_session.commit()

    try:
        # 1. User A gets matching repo, file, chunk, and chat with HTTP 200 + CORS headers
        res_a = await client.get(
            "/search?q=alpha",
            headers={**auth_headers_a, "Origin": "http://localhost:3000"},
        )
        assert res_a.status_code == 200
        assert res_a.headers.get("access-control-allow-origin") == "http://localhost:3000"
        data_a = res_a.json()
        assert [r["name"] for r in data_a["repositories"]] == ["alpha-search-repo"]
        assert len(data_a["files"]) == 1
        assert data_a["files"][0]["path"] == "src/alpha_search_file.py"
        assert data_a["files"][0]["repository_name"] == "alpha-search-repo"
        assert len(data_a["chunks"]) == 1
        assert "alpha_search_fn" in data_a["chunks"][0]["content_preview"]
        assert data_a["chunks"][0]["path"] == "src/alpha_search_file.py"
        assert data_a["chunks"][0]["repository_name"] == "alpha-search-repo"
        assert len(data_a["chats"]) == 1
        assert data_a["chats"][0]["title"] == "Alpha Search Chat"
        assert data_a["chats"][0]["repository_name"] == "alpha-search-repo"

        # 2. User B (who owns repos so all 4 queries execute under RLS) sees ZERO of User A's data
        res_b_cross = await client.get("/search?q=alpha", headers=auth_headers_b)
        assert res_b_cross.status_code == 200
        data_b_cross = res_b_cross.json()
        assert data_b_cross == {"repositories": [], "files": [], "chunks": [], "chats": []}

        # 3. User B sees ONLY User B's own resources
        res_b_own = await client.get("/search?q=beta", headers=auth_headers_b)
        assert res_b_own.status_code == 200
        data_b_own = res_b_own.json()
        assert [r["name"] for r in data_b_own["repositories"]] == ["beta-search-repo"]
        assert [f["path"] for f in data_b_own["files"]] == ["src/beta_search_file.py"]
        assert len(data_b_own["chunks"]) == 1
        assert "beta_search_fn" in data_b_own["chunks"][0]["content_preview"]
        assert [c["title"] for c in data_b_own["chats"]] == ["Beta Search Chat"]

        # 4. Short query, LIKE wildcards, and NUL byte handled safely without 500
        short_res = await client.get("/search?q=a", headers=auth_headers_a)
        assert short_res.status_code == 200
        assert short_res.json() == {"repositories": [], "files": [], "chunks": [], "chats": []}

        wildcard_res = await client.get("/search?q=%25%25", headers=auth_headers_a)
        assert wildcard_res.status_code == 200
        assert wildcard_res.json() == {"repositories": [], "files": [], "chunks": [], "chats": []}

        nul_res = await client.get(
            "/search?q=foo%00bar",
            headers={**auth_headers_a, "Origin": "http://localhost:3000"},
        )
        assert nul_res.status_code == 400
        assert nul_res.headers.get("access-control-allow-origin") == "http://localhost:3000"
    finally:
        await db_session.execute(delete(Repository).where(Repository.id.in_([repo_a_id, repo_b_id])))
        await db_session.commit()


@pytest.mark.asyncio
async def test_create_superuser_rejects_unverified_account_even_with_confirm_approval(db_session):
    from scripts.create_superuser import promote_superuser

    uid = uuid.uuid4()
    email = f"unverified_cli_{uid.hex[:8]}@test.local"
    db_session.add(
        User(
            id=uid,
            email=email,
            password_hash=get_password_hash("StrongPassword123!"),
            is_verified=False,
            is_superuser=False,
        )
    )
    await db_session.commit()

    try:
        promoted = await promote_superuser(email, confirm_approval=True)
        assert promoted is False

        db_session.expire_all()
        refreshed = (await db_session.execute(select(User).where(User.id == uid))).scalar_one()
        assert refreshed.is_superuser is False
    finally:
        await db_session.execute(delete(User).where(User.id == uid))
        await db_session.commit()
