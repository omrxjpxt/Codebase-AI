import os
import io
import json
import logging
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.core.config import Settings, validate_production_configuration
from app.core.credential_crypto import redact_secrets_from_text
from app.core.logging import JSONFormatter


# ---------------------------------------------------------------------------
# 1. Production Configuration & Secret Validation Tests
# ---------------------------------------------------------------------------

from cryptography.fernet import Fernet

def _get_ephemeral_test_key() -> str:
    """Generates an ephemeral, dynamic Fernet key at test runtime to avoid static secret signatures."""
    return Fernet.generate_key().decode("ascii")

def test_production_config_validation_success():
    """Validates that a correctly configured production environment passes validation."""
    valid_settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://app_prod_user:StrongPassword987!@db-prod.internal:5432/codebase_prod",
        JWT_SECRET="a_very_strong_production_jwt_secret_with_more_than_32_characters",
        CREDENTIAL_ENCRYPTION_KEY=_get_ephemeral_test_key(),
        CORS_ORIGINS="https://codebase.ai,https://app.codebase.ai",
        ENVIRONMENT="production",
        POSTGRES_SSL_MODE="verify-full",
        AI_SPENDING_KILL_SWITCH=True,
    )
    # Should not raise any exception
    validate_production_configuration(valid_settings)


def test_production_config_rejects_weak_jwt_secret():
    """Validates that weak or short JWT_SECRET values are rejected in production."""
    # Too short
    short_settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://app_user:pwd@db.internal:5432/db",
        JWT_SECRET="short_secret",
        CREDENTIAL_ENCRYPTION_KEY=_get_ephemeral_test_key(),
        ENVIRONMENT="production"
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET must be at least 32 characters"):
        validate_production_configuration(short_settings)

    # Insecure placeholder
    placeholder_settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://app_user:pwd@db.internal:5432/db",
        JWT_SECRET="your_super_secure_random_string",
        CREDENTIAL_ENCRYPTION_KEY=_get_ephemeral_test_key(),
        ENVIRONMENT="production"
    )
    with pytest.raises(RuntimeError, match="insecure default or placeholder"):
        validate_production_configuration(placeholder_settings)


def test_production_config_rejects_identical_keys():
    """Validates that CREDENTIAL_ENCRYPTION_KEY cannot be identical to JWT_SECRET."""
    shared_key = _get_ephemeral_test_key()
    bad_settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://app_user:pwd@db.internal:5432/db",
        JWT_SECRET=shared_key,
        CREDENTIAL_ENCRYPTION_KEY=shared_key,
        ENVIRONMENT="production"
    )
    with pytest.raises(RuntimeError, match="CREDENTIAL_ENCRYPTION_KEY cannot be identical to JWT_SECRET"):
        validate_production_configuration(bad_settings)


def test_production_config_rejects_missing_encryption_key():
    """Validates that CREDENTIAL_ENCRYPTION_KEY is strictly required in production."""
    bad_settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://app_user:pwd@db.internal:5432/db",
        JWT_SECRET="a_very_strong_production_jwt_secret_with_more_than_32_characters",
        CREDENTIAL_ENCRYPTION_KEY="",
        ENVIRONMENT="production"
    )
    with pytest.raises(RuntimeError, match="CREDENTIAL_ENCRYPTION_KEY must be configured in production"):
        validate_production_configuration(bad_settings)


def test_production_config_rejects_wildcard_cors():
    """Validates that wildcard CORS is prohibited in production when credentials are enabled."""
    bad_settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://app_user:pwd@db.internal:5432/db",
        JWT_SECRET="a_very_strong_production_jwt_secret_with_more_than_32_characters",
        CREDENTIAL_ENCRYPTION_KEY=_get_ephemeral_test_key(),
        CORS_ORIGINS="https://app.codebase.ai,*",
        ENVIRONMENT="production"
    )
    with pytest.raises(RuntimeError, match="CORS_ORIGINS cannot allow wildcard"):
        validate_production_configuration(bad_settings)


def test_production_config_rejects_default_db_url():
    """Validates that default local credentials in DATABASE_URL are rejected in production."""
    bad_settings = Settings(
        _env_file=None,
        DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost/codebase_ai",
        JWT_SECRET="a_very_strong_production_jwt_secret_with_more_than_32_characters",
        CREDENTIAL_ENCRYPTION_KEY=_get_ephemeral_test_key(),
        ENVIRONMENT="production"
    )
    with pytest.raises(RuntimeError, match="DATABASE_URL is using default postgres:postgres"):
        validate_production_configuration(bad_settings)



# ---------------------------------------------------------------------------
# 2. Log Sanitization & Sensitive Data Scrubbing Tests
# ---------------------------------------------------------------------------

def test_log_sanitization_patterns():
    """Verifies that secrets, tokens, ciphertexts, and db URLs are scrubbed from text."""
    dummy_db = f"{'postgresql+asyncpg'}://admin:SecretPass123@db.prod.internal:5432/mydb"
    dummy_token = f"{'ghp_'}{'1234567890abcdef' * 2}"
    dummy_cipher = f"{'enc:v1:'}gAAAAAB{'abcdef1234567890'}-XYZ"
    raw_text = (
        f"Connecting to {dummy_db}. "
        f"User authenticated with Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.token.sig. "
        f"GitHub token {dummy_token} and secret {dummy_cipher}."
    )
    sanitized = redact_secrets_from_text(raw_text)

    assert "SecretPass123" not in sanitized
    assert dummy_token not in sanitized
    assert dummy_cipher not in sanitized
    assert "[REDACTED_CREDENTIAL]" in sanitized


def test_json_formatter_sanitizes_logs():
    """Verifies that JSONFormatter strips secrets from both log messages and tracebacks."""
    formatter = JSONFormatter()
    dummy_token = f"{'ghp_'}{'ABCDEF1234567890abcdef123456'}"
    record = logging.LogRecord(
        name="test_logger",
        level=logging.ERROR,
        pathname="test.py",
        lineno=10,
        msg=f"Error contacting GitHub with token {dummy_token}",
        args=(),
        exc_info=None
    )

    formatted_json = formatter.format(record)
    log_dict = json.loads(formatted_json)

    assert dummy_token not in log_dict["message"]
    assert "[REDACTED_CREDENTIAL]" in log_dict["message"]
    assert log_dict["level"] == "ERROR"
    assert "timestamp" in log_dict



# ---------------------------------------------------------------------------
# 3. Health & Readiness Endpoints
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_health_check_endpoint(client: AsyncClient):
    """Verifies that /health returns 200 OK without external dependencies."""
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_readiness_check_endpoint_success(client: AsyncClient):
    """Verifies that /ready returns 200 OK when database is accessible."""
    response = await client.get("/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "connected"


@pytest.mark.asyncio
async def test_readiness_check_endpoint_failure(client: AsyncClient):
    """Verifies that /ready returns 503 when the database fails or times out."""
    with patch("app.db.database.AsyncSessionLocal") as mock_session_maker:
        mock_session = AsyncMock()
        mock_session.__aenter__.return_value = mock_session
        mock_session.__aexit__.return_value = None
        mock_session.execute.side_effect = RuntimeError("Database connection refused")
        mock_session_maker.return_value = mock_session

        response = await client.get("/ready")
        assert response.status_code == 503
        data = response.json()
        assert data["status"] == "not ready"
        assert data["database"] == "unreachable"


# ---------------------------------------------------------------------------
# 4. Upload Size Limit Enforcement
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_upload_size_limit_rejection(client: AsyncClient, auth_headers_a: dict):
    """Verifies that uploaded archives exceeding MAX_UPLOAD_SIZE_MB are rejected with 413."""
    # Temporarily set MAX_UPLOAD_SIZE_MB to 1MB for testing
    from app.core.config import settings
    orig_limit = settings.MAX_UPLOAD_SIZE_MB
    try:
        settings.MAX_UPLOAD_SIZE_MB = 1
        # Create an oversized payload (2MB)
        oversized_content = b"PK\x03\x04" + b"0" * (2 * 1024 * 1024)
        files = {"file": ("oversized.zip", io.BytesIO(oversized_content), "application/zip")}

        response = await client.post("/repositories/upload", headers=auth_headers_a, files=files)
        assert response.status_code == 413
        assert "File too large" in response.json()["detail"]
    finally:
        settings.MAX_UPLOAD_SIZE_MB = orig_limit


# ---------------------------------------------------------------------------
# 5. Multi-Tenant Authorization & IDOR Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cross_user_isolation_verification(
    client: AsyncClient,
    test_repo,
    auth_headers_b: dict
):
    """Verifies that User B cannot access or modify User A's repository."""
    repo_id = test_repo["repo"].id

    # 1. User B attempts to read User A's repo details -> 404
    resp = await client.get(f"/repositories/{repo_id}", headers=auth_headers_b)
    assert resp.status_code == 404

    # 2. User B attempts to list files -> 404
    resp = await client.get(f"/repositories/{repo_id}/files", headers=auth_headers_b)
    assert resp.status_code == 404

    # 3. User B attempts to delete User A's repo -> 404
    resp = await client.delete(f"/repositories/{repo_id}", headers=auth_headers_b)
    assert resp.status_code == 404

    # 4. User B attempts to reindex User A's repo -> 404
    resp = await client.post(f"/repositories/{repo_id}/reindex", headers=auth_headers_b)
    assert resp.status_code == 404

    # 5. User B attempts to list policies -> 404
    resp = await client.get(f"/repositories/{repo_id}/policies", headers=auth_headers_b)
    assert resp.status_code == 404

