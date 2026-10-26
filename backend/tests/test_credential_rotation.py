import os
import uuid
import pytest
from cryptography.fernet import Fernet
from unittest.mock import patch

from app.core.config import settings
from app.models.user import User
from app.core.credential_crypto import (
    encrypt_credential,
    decrypt_credential,
    validate_production_keys,
    get_credential_fernet_key,
    parse_or_derive_fernet_key,
    redact_secrets_from_text,
    mask_credential,
)
from app.services.credential_migration import rotate_credential_encryption_keys
from tests.conftest import TestSessionLocal


# ---------------------------------------------------------------------------
# 1. Production Mode Security Validation Tests
# ---------------------------------------------------------------------------

def test_production_mode_requires_credential_encryption_key():
    """In production, missing CREDENTIAL_ENCRYPTION_KEY raises RuntimeError."""
    with patch.object(settings, "ENVIRONMENT", "production"):
        with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", None):
            with pytest.raises(RuntimeError, match="PRODUCTION SECURITY VIOLATION: CREDENTIAL_ENCRYPTION_KEY must be configured"):
                validate_production_keys()


def test_production_mode_rejects_credential_key_equal_to_jwt_secret():
    """In production, CREDENTIAL_ENCRYPTION_KEY cannot be identical to JWT_SECRET."""
    secret = "super_shared_secret_string_12345678"
    with patch.object(settings, "ENVIRONMENT", "production"):
        with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", secret):
            with patch.object(settings, "JWT_SECRET", secret):
                with pytest.raises(RuntimeError, match="PRODUCTION SECURITY VIOLATION: CREDENTIAL_ENCRYPTION_KEY cannot be identical to JWT_SECRET"):
                    validate_production_keys()


def test_production_mode_encryption_key_retrieval_fails_safely_when_missing():
    """get_credential_fernet_key() fails safely in production without key, never falling back to JWT_SECRET."""
    with patch.object(settings, "ENVIRONMENT", "production"):
        with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", None):
            with pytest.raises(RuntimeError, match="CREDENTIAL_ENCRYPTION_KEY is missing or invalid in production"):
                get_credential_fernet_key()


def test_production_mode_accepts_valid_independent_key():
    """In production, independent dedicated key passes validation cleanly."""
    valid_key = Fernet.generate_key().decode()
    with patch.object(settings, "ENVIRONMENT", "production"):
        with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", valid_key):
            with patch.object(settings, "JWT_SECRET", "completely_different_jwt_secret_9999"):
                validate_production_keys()  # Should not raise
                fernet_k = get_credential_fernet_key()
                assert fernet_k == valid_key.encode("utf-8")


# ---------------------------------------------------------------------------
# 2. Key Rotation & Dual-Key Decryption Tests
# ---------------------------------------------------------------------------

def test_dual_key_decryption_fallback():
    """Decrypts with fallback OLD_CREDENTIAL_ENCRYPTION_KEY when primary key differs."""
    old_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()

    old_fernet_k = parse_or_derive_fernet_key(old_key)
    token = "ghp_old_key_token_1234567890abcdef"

    # Encrypt with old key
    ciphertext = encrypt_credential(token, key=old_fernet_k)

    # Decrypt with new primary key, but with old_key configured as OLD_CREDENTIAL_ENCRYPTION_KEY
    with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", new_key):
        with patch.object(settings, "OLD_CREDENTIAL_ENCRYPTION_KEY", old_key):
            decrypted = decrypt_credential(ciphertext)
            assert decrypted == token


@pytest.mark.asyncio
async def test_rotate_credential_encryption_keys_success():
    """rotate_credential_encryption_keys re-encrypts database tokens safely from old key to new key."""
    old_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()

    old_fernet_k = parse_or_derive_fernet_key(old_key)
    new_fernet_k = parse_or_derive_fernet_key(new_key)

    token_secret = "ghp_rotate_secret_token_abcdef123456"
    old_ciphertext = encrypt_credential(token_secret, key=old_fernet_k)

    async with TestSessionLocal() as session:
        user = User(
            id=uuid.uuid4(),
            email=f"rotate_{uuid.uuid4().hex[:8]}@test.local",
            password_hash="fake_hash",
            github_access_token=old_ciphertext
        )
        session.add(user)
        await session.commit()
        user_id = user.id

    # Execute rotation
    async with TestSessionLocal() as session:
        result = await rotate_credential_encryption_keys(
            session, old_key=old_key, new_key=new_key, user_id=user_id
        )
        assert result["status"] == "success"
        assert result["rotated_count"] == 1

    # Verify user token in DB is now encrypted with new_key
    async with TestSessionLocal() as session:
        u = await session.get(User, user_id)
        assert u.github_access_token.startswith("enc:v1:")
        assert u.github_access_token != old_ciphertext

        # Decrypt with new key succeeds
        decrypted = decrypt_credential(u.github_access_token, key=new_fernet_k)
        assert decrypted == token_secret

        # Decrypt with old key now fails
        with pytest.raises(RuntimeError):
            decrypt_credential(u.github_access_token, key=old_fernet_k)


@pytest.mark.asyncio
async def test_rotate_credential_encryption_keys_rollback_on_failure():
    """If rotation encounters an un-decryptable token, it rolls back cleanly leaving DB unchanged."""
    old_key = Fernet.generate_key().decode()
    wrong_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()

    old_fernet_k = parse_or_derive_fernet_key(old_key)
    token_secret = "ghp_rollback_test_token"
    old_ciphertext = encrypt_credential(token_secret, key=old_fernet_k)

    async with TestSessionLocal() as session:
        user = User(
            id=uuid.uuid4(),
            email=f"rollback_{uuid.uuid4().hex[:8]}@test.local",
            password_hash="fake_hash",
            github_access_token=old_ciphertext
        )
        session.add(user)
        await session.commit()
        user_id = user.id

    # Try rotating using wrong_key as old_key -> should fail and roll back!
    async with TestSessionLocal() as session:
        with pytest.raises(RuntimeError, match="Key rotation aborted"):
            await rotate_credential_encryption_keys(
                session, old_key=wrong_key, new_key=new_key, user_id=user_id, strict=True
            )

    # Verify user token in DB is completely unchanged and still decryptable with original old_key
    async with TestSessionLocal() as session:
        u = await session.get(User, user_id)
        assert u.github_access_token == old_ciphertext
        decrypted = decrypt_credential(u.github_access_token, key=old_fernet_k)
        assert decrypted == token_secret


# ---------------------------------------------------------------------------
# 3. Column Capacity & Redaction Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_encrypted_token_column_capacity_and_no_truncation():
    """PostgreSQL VARCHAR accommodates long tokens (e.g. 500-char PAT) without truncation."""
    long_pat = "github_pat_" + "x" * 450  # 461 character token
    encrypted = encrypt_credential(long_pat)
    assert len(encrypted) > 600

    async with TestSessionLocal() as session:
        user = User(
            id=uuid.uuid4(),
            email=f"capacity_{uuid.uuid4().hex[:8]}@test.local",
            password_hash="fake_hash",
            github_access_token=encrypted
        )
        session.add(user)
        await session.commit()
        user_id = user.id

    async with TestSessionLocal() as session:
        u = await session.get(User, user_id)
        assert len(u.github_access_token) == len(encrypted)
        decrypted = decrypt_credential(u.github_access_token)
        assert decrypted == long_pat


def test_redact_secrets_from_text_scrubs_tokens_and_ciphertexts():
    """redact_secrets_from_text replaces GitHub PATs, OAuth tokens, and ciphertexts."""
    dummy_pat = f"{'ghp_'}{'1' * 36}"
    dummy_cipher = f"{'enc:v1:'}gAAAAAB{'a' * 32}=="
    msg = f"Request failed for {dummy_pat} with ciphertext {dummy_cipher}"
    scrubbed = redact_secrets_from_text(msg)
    assert "ghp_" not in scrubbed
    assert "enc:v1:" not in scrubbed
    assert "[REDACTED_CREDENTIAL]" in scrubbed


def test_mask_credential():
    """mask_credential masks secrets safely."""
    dummy_token = f"{'ghp_'}{'1234567890' * 2}abcdef"
    assert mask_credential(dummy_token).startswith("ghp_...")
    assert mask_credential(f"{'enc:v1:'}gAAAAAB...") == "enc:v1:[PROTECTED]"
    assert mask_credential("short") == "[REDACTED]"
    assert mask_credential(None) is None

