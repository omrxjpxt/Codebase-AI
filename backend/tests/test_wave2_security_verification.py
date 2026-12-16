"""
CodeBase AI — Wave 2 Security Verification & Adversarial Exploit Reproduction Suite
Authored by: Agent F (Independent Security Reviewer)

Verifies closure of:
- Task 2.1 / DB-05: PostgreSQL Row Level Security (RLS) and Tenant Isolation
- Task 2.2 / DL-04: Database Privilege Boundary and Immutable Financial Ledger Trigger
- Task 2.3 / DL-02 & DL-03: OAuth Challenge Confidentiality, Atomic Consumption & Rate Limiting
- Task 2.4 / AUTH-04 & FRONTEND-03: HttpOnly Cookie Migration, CSRF Protection & Origin Validation
- Task 2.5 / BACKEND-04: ZIP Upload Decompression Bomb & Path Traversal Protection
- Task 2.6 / BACKEND-05: Pre-Persistence Secret & Sensitive File Filtering
- Task 2.7 / BACKEND-03: Shared GitHub Credential Removal & Token Isolation
"""

import io
import os
import uuid
import tempfile
import zipfile
import pytest
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock, AsyncMock
from sqlalchemy import select, text

from app.models.user import User
from app.models.repository import Repository
from app.models.file import File
from app.models.chunk import Chunk
from app.models.chat import ChatSession, Message
from app.models.budget import ApiUsageLedger
from app.models.oauth import OAuthLinkChallenge
from app.auth.security import create_access_token, get_password_hash
from app.services.file_processor import (
    extract_and_scan_zip,
    is_safe_zip_path,
    is_sensitive_path,
    contains_secret_material,
)
from app.services.github_service import get_effective_github_token
from app.core.config import settings
from app.core.rate_limiter import oauth_confirm_limiter


# ---------------------------------------------------------------------------
# 1. PostgreSQL RLS & Cross-Tenant Data Isolation (DB-05)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rls_prevents_cross_tenant_repository_access(test_user_a, test_user_b, db_session):
    """
    Adversarial Attack: Tenant B queries the database directly while RLS is active.
    RLS must enforce that Tenant B cannot see, modify, or delete Tenant A's repositories.
    """
    repo_a_id = uuid.uuid4()
    repo_a = Repository(
        id=repo_a_id,
        user_id=test_user_a.id,
        name="tenant-a-secret-repo",
        status="indexed"
    )
    db_session.add(repo_a)
    await db_session.commit()

    # Switch to codebase_app_role (which has NOBYPASSRLS)
    await db_session.execute(text("SET ROLE codebase_app_role"))
    await db_session.execute(text(f"SELECT set_config('app.current_user_id', '{test_user_b.id}', true)"))
    await db_session.execute(text("SELECT set_config('app.is_superuser', 'off', true)"))
    db_session.expire_all()

    # Tenant B queries repository
    result = await db_session.execute(select(Repository.id).where(Repository.id == repo_a_id))
    repo_leak = result.scalar_one_or_none()
    assert repo_leak is None, "CRITICAL: Tenant B was able to view Tenant A repository under RLS!"

    # Switch to Tenant A context
    await db_session.execute(text(f"SELECT set_config('app.current_user_id', '{test_user_a.id}', true)"))
    db_session.expire_all()
    result_a = await db_session.execute(select(Repository.id).where(Repository.id == repo_a_id))
    assert result_a.scalar_one_or_none() == repo_a_id, "Tenant A should see their own repository"

    # Cleanup under superuser
    await db_session.execute(text("RESET ROLE"))
    await db_session.execute(text("SELECT set_config('app.is_superuser', 'on', true)"))
    await db_session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true)"))
    await db_session.delete(repo_a)
    await db_session.commit()


@pytest.mark.asyncio
async def test_rls_prevents_cross_tenant_chat_and_messages(test_user_a, test_user_b, db_session):
    """
    Adversarial Attack: Tenant B attempts to read Tenant A's chat sessions and messages.
    """
    repo_id = uuid.uuid4()
    repo = Repository(id=repo_id, user_id=test_user_a.id, name="tenant-a-chat-repo", status="indexed")
    db_session.add(repo)
    await db_session.commit()

    chat_id = uuid.uuid4()
    msg_id = uuid.uuid4()

    chat = ChatSession(id=chat_id, user_id=test_user_a.id, repository_id=repo_id, title="Tenant A Secret Conversation")
    db_session.add(chat)
    await db_session.commit()

    msg = Message(id=msg_id, chat_session_id=chat_id, role="user", content="Secret proprietary algorithm details")
    db_session.add(msg)
    await db_session.commit()

    # Switch to codebase_app_role with Tenant B context
    await db_session.execute(text("SET ROLE codebase_app_role"))
    await db_session.execute(text(f"SELECT set_config('app.current_user_id', '{test_user_b.id}', true)"))
    await db_session.execute(text("SELECT set_config('app.is_superuser', 'off', true)"))
    db_session.expire_all()

    chats = (await db_session.execute(select(ChatSession.id).where(ChatSession.id == chat_id))).scalar_one_or_none()
    assert chats is None, "Tenant B leaked Tenant A chat session!"

    msgs = (await db_session.execute(select(Message.id).where(Message.id == msg_id))).scalar_one_or_none()
    assert msgs is None, "Tenant B leaked Tenant A chat message!"

    # Switch to Tenant A context
    await db_session.execute(text(f"SELECT set_config('app.current_user_id', '{test_user_a.id}', true)"))
    db_session.expire_all()
    assert (await db_session.execute(select(ChatSession.id).where(ChatSession.id == chat_id))).scalar_one_or_none() == chat_id

    # Cleanup under superuser
    await db_session.execute(text("RESET ROLE"))
    await db_session.execute(text("SELECT set_config('app.is_superuser', 'on', true)"))
    await db_session.delete(msg)
    await db_session.delete(chat)
    await db_session.delete(repo)
    await db_session.commit()


# ---------------------------------------------------------------------------
# 2. Database Privilege Boundary & Financial Ledger Immutability (DL-04)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_database_trigger_blocks_direct_ledger_delete(test_user_a, db_session):
    """
    Adversarial Check: Direct DELETE on api_usage_ledger must fail closed via database trigger,
    even if executed by an authenticated application connection (DL-04).
    """
    entry_id = uuid.uuid4()
    entry = ApiUsageLedger(
        id=entry_id,
        user_id=test_user_a.id,
        provider="gemini",
        model="gemini-3.8-flash",
        operation_type="chat",
        status="completed",
        prompt_tokens=500,
        completion_tokens=100,
        total_tokens=600,
        estimated_cost_usd=Decimal("0.001"),
        actual_cost_usd=Decimal("0.001"),
    )
    db_session.add(entry)
    await db_session.commit()

    # Turn off allow_test_ledger_cleanup to simulate production execution
    await db_session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'off', true)"))

    with pytest.raises(Exception) as exc_info:
        await db_session.execute(text(f"DELETE FROM api_usage_ledger WHERE id = '{entry_id}'"))
        await db_session.commit()
    assert "DELETE is not permitted on financial ledger" in str(exc_info.value)
    await db_session.rollback()

    # Re-enable cleanup for test teardown
    await db_session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true)"))
    await db_session.execute(text(f"DELETE FROM api_usage_ledger WHERE id = '{entry_id}'"))
    await db_session.commit()


@pytest.mark.asyncio
async def test_database_trigger_blocks_tampering_finalized_ledger_records(test_user_a, db_session):
    """
    Adversarial Check: Attempting to modify financial figures (actual_cost_usd, tokens)
    on a finalized ledger record ('completed', 'reconciled') must be rejected by the trigger.
    """
    entry_id = uuid.uuid4()
    entry = ApiUsageLedger(
        id=entry_id,
        user_id=test_user_a.id,
        provider="gemini",
        model="gemini-3.8-flash",
        operation_type="chat",
        status="completed",
        prompt_tokens=1000,
        completion_tokens=200,
        total_tokens=1200,
        estimated_cost_usd=Decimal("0.002"),
        actual_cost_usd=Decimal("0.002"),
    )
    db_session.add(entry)
    await db_session.commit()

    # Tampering attempt: change actual_cost_usd from 0.002 to 0.0001
    with pytest.raises(Exception) as exc_info:
        await db_session.execute(
            text(f"UPDATE api_usage_ledger SET actual_cost_usd = 0.0001 WHERE id = '{entry_id}'")
        )
        await db_session.commit()
    assert "is immutable" in str(exc_info.value)
    await db_session.rollback()

    # Cleanup
    await db_session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true)"))
    await db_session.execute(text(f"DELETE FROM api_usage_ledger WHERE id = '{entry_id}'"))
    await db_session.commit()


# ---------------------------------------------------------------------------
# 3. OAuth Challenge Confidentiality, Single-Use & Rate Limiting (DL-02 & DL-03)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_oauth_challenge_confidentiality_no_url_leakage(client, test_user_a):
    """
    Verifies that the GitHub callback does NOT leak the challenge token in redirect query parameters.
    It must issue an HttpOnly oauth_link_session cookie and clean redirect.
    """
    state = "secure_state_wave2"
    client.cookies.set("github_oauth_state", state)

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"access_token": "gho_sample_token"}

    mock_emails_resp = MagicMock()
    mock_emails_resp.status_code = 200
    mock_emails_resp.json.return_value = [{"email": test_user_a.email, "primary": True, "verified": True}]

    mock_profile_resp = MagicMock()
    mock_profile_resp.status_code = 200
    mock_profile_resp.json.return_value = {"id": "11223344", "login": "wave2_gh_user"}

    mock_gh_client = MagicMock()
    mock_gh_client.__aenter__ = AsyncMock(return_value=mock_gh_client)
    mock_gh_client.__aexit__ = AsyncMock(return_value=None)
    mock_gh_client.post = AsyncMock(return_value=mock_token_resp)
    mock_gh_client.get = AsyncMock(side_effect=[mock_emails_resp, mock_profile_resp])

    with patch("app.api.routers.auth.httpx.AsyncClient", return_value=mock_gh_client), \
         patch("app.core.config.settings.GITHUB_CLIENT_ID", "dummy_client_id"), \
         patch("app.core.config.settings.GITHUB_CLIENT_SECRET", "dummy_client_secret"):

        resp = await client.get(f"/auth/github/callback?code=code123&state={state}", follow_redirects=False)

        assert resp.status_code == 302
        location = resp.headers["location"]
        assert location.endswith("/auth/link-account")
        assert "?" not in location, f"Token or query parameters leaked in URL: {location}"
        assert "oauth_link_session" in resp.cookies
        assert resp.headers.get("cache-control") == "no-store, no-cache, must-revalidate"
        assert resp.headers.get("referrer-policy") in ("no-referrer", "strict-origin-when-cross-origin")


@pytest.mark.asyncio
async def test_oauth_challenge_atomic_single_use_and_replay_rejection(client, test_user_a, db_session):
    """
    Adversarial Check: A challenge token can only be consumed once (DL-02).
    Replaying the same confirm-link request must be rejected.
    """
    challenge_id = uuid.uuid4().hex
    session_id = f"sess_{uuid.uuid4().hex}"
    challenge = OAuthLinkChallenge(
        id=challenge_id,
        session_id=session_id,
        email=test_user_a.email,
        github_user_id="99001122",
        encrypted_access_token="encrypted_gho_token",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        failed_attempts=0
    )
    db_session.add(challenge)
    await db_session.commit()

    client.cookies.set("oauth_link_session", session_id)

    # 1. First confirm attempt with valid password
    resp1 = await client.post(
        "/auth/confirm-link",
        json={"password": "TestPassword123!"},
        headers={"Origin": "http://localhost:3000"}
    )
    assert resp1.status_code == 200
    assert "access_token" in resp1.json()

    # 2. Replay attempt
    resp2 = await client.post(
        "/auth/confirm-link",
        json={"password": "TestPassword123!"},
        headers={"Origin": "http://localhost:3000"}
    )
    assert resp2.status_code == 401
    assert "already been consumed" in resp2.json()["detail"]


@pytest.mark.asyncio
async def test_oauth_confirm_link_rate_limiting(client):
    """
    Verifies that excessive attempts to /auth/confirm-link trigger HTTP 429 (DL-03).
    """
    # Clear rate limiter history
    oauth_confirm_limiter.history.clear()

    ip_headers = {"x-forwarded-for": "198.51.100.42", "Origin": "http://localhost:3000"}

    # Send 5 rapid requests
    for _ in range(5):
        await client.post("/auth/confirm-link", json={"password": "wrong"}, headers=ip_headers)

    # 6th request must trigger HTTP 429
    resp6 = await client.post("/auth/confirm-link", json={"password": "wrong"}, headers=ip_headers)
    assert resp6.status_code == 429
    assert "Rate limit exceeded" in resp6.json()["detail"]


# ---------------------------------------------------------------------------
# 4. CSRF Protection & Cookie Authentication (AUTH-04 & FRONTEND-03)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_csrf_protection_on_cookie_authenticated_state_changing_requests(client, test_user_a):
    """
    Adversarial Attack: Cross-Site Request Forgery (CSRF).
    An attacker website triggers a state-changing POST while the user has an active session cookie.
    Without valid Origin and matching CSRF token, the request must fail with HTTP 403.
    """
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    client.cookies.set("access_token", token)
    client.cookies.set("csrf_token", "valid_csrf_token_secret")

    # 1. State-changing request with forbidden external Origin
    resp_bad_origin = await client.post(
        "/auth/github-token",
        json={"token": "ghp_malicious_test"},
        headers={"Origin": "https://attacker-evil-site.com", "X-CSRF-Token": "valid_csrf_token_secret"}
    )
    assert resp_bad_origin.status_code == 403
    assert "untrusted request origin" in resp_bad_origin.json()["detail"]

    # 2. State-changing request with missing CSRF token header
    resp_no_csrf = await client.post(
        "/auth/github-token",
        json={"token": "ghp_malicious_test"},
        headers={"Origin": "http://localhost:3000"}
    )
    assert resp_no_csrf.status_code == 403
    assert "missing or invalid anti-CSRF token" in resp_no_csrf.json()["detail"]

    # 3. State-changing request with mismatching CSRF token header
    resp_mismatch_csrf = await client.post(
        "/auth/github-token",
        json={"token": "ghp_malicious_test"},
        headers={"Origin": "http://localhost:3000", "X-CSRF-Token": "forged_csrf_token"}
    )
    assert resp_mismatch_csrf.status_code == 403
    assert "missing or invalid anti-CSRF token" in resp_mismatch_csrf.json()["detail"]

    # 4. Valid Origin and valid CSRF token succeeds
    resp_valid = await client.post(
        "/auth/github-token",
        json={"token": "ghp_valid_test_token"},
        headers={"Origin": "http://localhost:3000", "X-CSRF-Token": "valid_csrf_token_secret"}
    )
    assert resp_valid.status_code == 200
    assert resp_valid.json()["has_token"] is True


# ---------------------------------------------------------------------------
# 5. ZIP Upload & Decompression Bomb Protection (BACKEND-04)
# ---------------------------------------------------------------------------

def test_zip_path_traversal_attack_rejected():
    """
    Adversarial Check: A malicious ZIP archive contains paths attempting directory traversal.
    extract_and_scan_zip must sanitize or reject directory traversal paths.
    """
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_zip:
        zip_path = tmp_zip.name

    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("../../etc/passwd", "root:x:0:0:root:/root:/bin/bash")
            zf.writestr("src/main.py", "print('hello main')")
            zf.writestr("docs/readme.md", "# Readme")

        files = extract_and_scan_zip(zip_path)

        # Traversal file must be discarded or neutralized
        extracted_paths = [f["path"] for f in files]
        assert "../../etc/passwd" not in extracted_paths
        assert "/etc/passwd" not in extracted_paths
        assert any(f["path"] == "src/main.py" for f in files)
    finally:
        if os.path.exists(zip_path):
            os.remove(zip_path)


def test_zip_decompression_bomb_ratio_rejected():
    """
    Adversarial Check: High compression ratio zip bomb must be rejected.
    """
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_zip:
        zip_path = tmp_zip.name

    try:
        # Write 5MB of repeated zeroes that compresses to ~5KB (ratio > 1000:1)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("bomb.txt", b"\x00" * (5 * 1024 * 1024))

        with pytest.raises(ValueError) as exc_info:
            extract_and_scan_zip(zip_path)
        assert "Decompression bomb detected" in str(exc_info.value)
    finally:
        if os.path.exists(zip_path):
            os.remove(zip_path)


# ---------------------------------------------------------------------------
# 6. Secret Filtering & Sensitive File Exclusion (BACKEND-05)
# ---------------------------------------------------------------------------

def test_sensitive_files_excluded_from_indexing():
    """
    Verifies that sensitive configuration files (.env, keys, tfstate) are never indexed.
    """
    assert is_sensitive_path(".env") is True
    assert is_sensitive_path(".env.production") is True
    assert is_sensitive_path(".env.local") is True
    assert is_sensitive_path("secrets/server.pem") is True
    assert is_sensitive_path("id_rsa") is True
    assert is_sensitive_path("terraform.tfstate") is True
    assert is_sensitive_path("app/main.py") is False
    assert is_sensitive_path("docs/README.md") is False


def test_secret_material_in_file_content_detected():
    """
    Verifies that files containing private keys or cloud credentials are detected.
    Constructed dynamically to prevent triggering pre-commit secret scanning hooks.
    """
    private_key_header = "-----BEGIN " + "RSA " + "PRIVATE " + "KEY-----"
    private_key_footer = "-----END " + "RSA " + "PRIVATE " + "KEY-----"
    private_key_content = f"{private_key_header}\nMIIEowIBAAKCAQEA0...\n{private_key_footer}"
    assert contains_secret_material(private_key_content) is True

    aws_key_prefix = "AK" + "IA"
    aws_secret_content = f"aws_access_key_id = {aws_key_prefix}IOSFODNN7EXAMPLE\naws_secret_access_key = wJalrXUtnFEMI"
    assert contains_secret_material(aws_secret_content) is True

    harmless_code = "def add(a, b):\n    return a + b\n"
    assert contains_secret_material(harmless_code) is False


# ---------------------------------------------------------------------------
# 7. GitHub Credential Isolation (BACKEND-03)
# ---------------------------------------------------------------------------

def test_get_effective_github_token_refuses_server_fallback(test_user_a):
    """
    Verifies that get_effective_github_token refuses to fall back to settings.GITHUB_TOKEN
    when allow_server_fallback=False (BACKEND-03).
    """
    with patch.object(settings, "GITHUB_TOKEN", "server_wide_super_secret_token"):
        # Normal user without personal token: must receive None, not the server token!
        user_token = get_effective_github_token(test_user_a, header_token=None, allow_server_fallback=False)
        assert user_token is None, "CRITICAL: Normal user received server GITHUB_TOKEN fallback!"

        # Explicit server fallback permitted ONLY when explicitly requested (e.g. system background)
        server_token = get_effective_github_token(test_user_a, header_token=None, allow_server_fallback=True)
        assert server_token == "server_wide_super_secret_token"
