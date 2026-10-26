import os
import uuid
import pytest
import pytest_asyncio
from unittest.mock import patch, MagicMock
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from cryptography.fernet import Fernet

from app.main import app
from app.models.user import User
from app.models.repository import Repository
from app.core.credential_crypto import (
    CIPHERTEXT_PREFIX,
    encrypt_credential,
    decrypt_credential,
    is_credential_encrypted,
    mask_credential,
    redact_secrets_from_text,
    derive_fernet_key_from_secret,
    get_credential_fernet_key,
)
from app.services.credential_migration import migrate_plaintext_user_tokens
from app.services.github_service import get_effective_github_token
from tests.conftest import TestSessionLocal


# ---------------------------------------------------------------------------
# 1. Unit Tests: Credential Encryption & Decryption Roundtrip
# ---------------------------------------------------------------------------

def test_encrypt_decrypt_credential_roundtrip():
    secret_token = "ghp_secure_github_personal_access_token_12345"
    
    # 1. Encrypt token
    encrypted = encrypt_credential(secret_token)
    assert encrypted is not None
    assert encrypted.startswith(CIPHERTEXT_PREFIX)
    assert secret_token not in encrypted

    # 2. Decrypt token
    decrypted = decrypt_credential(encrypted)
    assert decrypted == secret_token

    # 3. Idempotency: encrypting an already-encrypted token returns it unchanged
    double_encrypted = encrypt_credential(encrypted)
    assert double_encrypted == encrypted

    # 4. Decrypting plaintext legacy token returns plaintext safely (pre-migration compatibility)
    legacy = "ghp_legacy_plaintext_token"
    assert decrypt_credential(legacy) == legacy

    # 5. Empty and None handling
    assert encrypt_credential(None) is None
    assert encrypt_credential("") is None
    assert decrypt_credential(None) is None
    assert decrypt_credential("") is None


def test_decrypt_fails_with_wrong_key():
    secret_token = "ghp_super_secret_token_abc"
    key_a = Fernet.generate_key()
    key_b = Fernet.generate_key()

    # Encrypt with Key A
    encrypted = encrypt_credential(secret_token, key=key_a)
    assert encrypted.startswith(CIPHERTEXT_PREFIX)

    # Decrypting with Key B must raise RuntimeError
    with pytest.raises(RuntimeError) as exc_info:
        decrypt_credential(encrypted, key=key_b)
    assert "key mismatch or corrupted ciphertext" in str(exc_info.value)


def test_missing_encryption_key_fails_safely(monkeypatch):
    monkeypatch.setattr("app.core.credential_crypto.settings.CREDENTIAL_ENCRYPTION_KEY", None)
    monkeypatch.setattr("app.core.credential_crypto.settings.JWT_SECRET", None)

    # When no key can be resolved, encrypt_credential must fail safely rather than store plaintext
    with pytest.raises(RuntimeError) as exc_info:
        encrypt_credential("ghp_secret_token_123")
    assert "missing" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# 2. Unit Tests: Token Redaction and Masking
# ---------------------------------------------------------------------------

def test_mask_credential():
    assert mask_credential(None) is None
    assert mask_credential("") is None
    assert mask_credential("short") == "[REDACTED]"
    assert mask_credential("ghp_1234567890abcdef") == "ghp_...cdef"
    assert mask_credential("enc:v1:some_ciphertext") == "enc:v1:[PROTECTED]"


def test_redact_secrets_from_text():
    dummy_pat = f"{'ghp_'}{'abcdef1234567890' * 2}"
    dummy_bearer = f"{'Bearer '}eyJhbGciOiJIUzI1NiJ9.token.signature"
    dummy_cipher = f"{'enc:v1:'}gAAAAAB{'abcdef1234567890' * 2}=="
    sample_log = (
        f"User authenticated with {dummy_pat} and "
        f"Authorization: {dummy_bearer} and "
        f"stored {dummy_cipher}"
    )
    redacted = redact_secrets_from_text(sample_log)
    assert dummy_pat not in redacted
    assert dummy_cipher not in redacted
    assert "[REDACTED_CREDENTIAL]" in redacted



# ---------------------------------------------------------------------------
# 3. Unit Tests: Token Authorization & Shared Token Fallback Isolation
# ---------------------------------------------------------------------------

def test_token_resolution_shared_token_never_unlocks_private_repos(monkeypatch):
    mock_user_without_token = MagicMock()
    mock_user_without_token.github_access_token = None

    monkeypatch.setenv("GITHUB_TOKEN", "server_shared_pat_token_999")

    # By default (allow_server_fallback=False), shared token is NEVER returned
    effective = get_effective_github_token(
        user=mock_user_without_token,
        header_token=None,
        allow_server_fallback=False
    )
    assert effective is None, "Shared server token must not silently be used for user repository operations!"

    # Explicit server fallback can only be used when explicitly granted
    effective_server = get_effective_github_token(
        user=mock_user_without_token,
        header_token=None,
        allow_server_fallback=True
    )
    assert effective_server == "server_shared_pat_token_999"


def test_token_resolution_decrypts_user_token():
    raw_token = "ghp_user_private_pat_555"
    encrypted_token = encrypt_credential(raw_token)

    mock_user = MagicMock()
    mock_user.github_access_token = encrypted_token

    # get_effective_github_token decrypts stored token on-the-fly
    decrypted = get_effective_github_token(user=mock_user, header_token=None)
    assert decrypted == raw_token


def test_request_scoped_header_token_overrides_stored_user_token():
    mock_user = MagicMock()
    mock_user.github_access_token = encrypt_credential("ghp_stored_token")

    effective = get_effective_github_token(user=mock_user, header_token="ghp_request_header_token")
    assert effective == "ghp_request_header_token"


# ---------------------------------------------------------------------------
# 4. Integration Tests: Safe Database Migration of Plaintext Tokens
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_migrate_plaintext_user_tokens_restartable(test_user_a, test_user_b):
    async with TestSessionLocal() as session:
        # Seed test_user_a with plaintext token
        user_a = (await session.execute(select(User).where(User.id == test_user_a.id))).scalar_one()
        user_a.github_access_token = "ghp_legacy_plaintext_user_a_token"

        # Seed test_user_b with already-encrypted token
        user_b = (await session.execute(select(User).where(User.id == test_user_b.id))).scalar_one()
        user_b.github_access_token = encrypt_credential("ghp_already_encrypted_b_token")

        await session.commit()

    # Run migration procedure
    async with TestSessionLocal() as session:
        summary = await migrate_plaintext_user_tokens(session)
        assert summary["migrated_count"] >= 1
        assert summary["already_encrypted_count"] >= 1

    # Verify user_a token in database is now encrypted with enc:v1:
    async with TestSessionLocal() as session:
        user_a_after = (await session.execute(select(User).where(User.id == test_user_a.id))).scalar_one()
        assert user_a_after.github_access_token.startswith(CIPHERTEXT_PREFIX)
        assert "ghp_legacy_plaintext" not in user_a_after.github_access_token
        # Decrypts cleanly to original value
        assert decrypt_credential(user_a_after.github_access_token) == "ghp_legacy_plaintext_user_a_token"

        user_b_after = (await session.execute(select(User).where(User.id == test_user_b.id))).scalar_one()
        assert user_b_after.github_access_token.startswith(CIPHERTEXT_PREFIX)
        assert decrypt_credential(user_b_after.github_access_token) == "ghp_already_encrypted_b_token"

    # Restartability / Idempotency: running a second time should migrate 0 tokens
    async with TestSessionLocal() as session:
        summary_2 = await migrate_plaintext_user_tokens(session)
        assert summary_2["migrated_count"] == 0


# ---------------------------------------------------------------------------
# 5. Integration Tests: POST /auth/github-token Encrypts at Rest & Masks Secrets
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_auth_github_token_endpoint_encryption_at_rest(test_user_a, auth_headers_a):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        plaintext_token = "ghp_brand_new_secret_token_12345"

        # POST /auth/github-token
        res = await client.post(
            "/auth/github-token",
            headers=auth_headers_a,
            json={"token": plaintext_token}
        )
        assert res.status_code == 200
        data = res.json()
        assert data["has_token"] is True
        # Plaintext token must NEVER appear in the response payload
        assert plaintext_token not in str(data)

        # Inspect raw database row directly
        async with TestSessionLocal() as session:
            user_in_db = (await session.execute(select(User).where(User.id == test_user_a.id))).scalar_one()
            assert user_in_db.github_access_token is not None
            assert user_in_db.github_access_token.startswith(CIPHERTEXT_PREFIX)
            # Plaintext token must NOT be stored in database
            assert plaintext_token != user_in_db.github_access_token
            # Must decrypt cleanly
            assert decrypt_credential(user_in_db.github_access_token) == plaintext_token
