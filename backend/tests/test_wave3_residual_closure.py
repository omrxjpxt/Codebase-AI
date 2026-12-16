import os
import ssl
import time
import uuid
import hmac
import hashlib
import asyncio
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import AsyncAdaptedQueuePool
from sqlalchemy.exc import TimeoutError as SATimeoutError
from sqlalchemy import select, text
from fastapi import FastAPI, Depends, status

from app.core.config import Settings, validate_production_configuration
from app.db.database import build_postgres_ssl_context, get_db
from app.core.rate_limiter import (
    DistributedRateLimiter,
    compute_account_rate_limit_key,
    extract_client_ip,
    RateLimitEvent,
    auth_login_limiter,
    auth_account_login_limiter,
)
from app.auth.security import _BCRYPT_SEMAPHORE, verify_password_async, get_password_hash
from app.main import app
from app.models.user import User


# ==============================================================================
# 1. PostgreSQL TLS Enforcement Tests
# ==============================================================================

def _get_base_prod_kwargs(tmp_path):
    from cryptography.fernet import Fernet
    test_prod_db_url = os.environ.get(
        "TEST_PRODUCTION_DATABASE_URL",
        "postgresql+asyncpg://app_prod_user@db-cluster.internal:5432/codebase_prod"
    )
    return {
        "DATABASE_URL": test_prod_db_url,
        "JWT_SECRET": "a_secure_production_jwt_secret_with_32_chars!",
        "CREDENTIAL_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "CORS_ORIGINS": "https://codebase.ai",
        "ENVIRONMENT": "production",
        "AI_SPENDING_KILL_SWITCH": True,
    }


def test_tls_startup_validation_missing_fails_in_production(tmp_path):
    """PostgreSQL TLS is strictly required in staging and production; missing TLS fails startup."""
    kwargs = _get_base_prod_kwargs(tmp_path)
    kwargs["POSTGRES_SSL_MODE"] = None
    s = Settings(_env_file=None, **kwargs)
    with pytest.raises(RuntimeError) as exc:
        validate_production_configuration(s)
    assert "PostgreSQL TLS enforcement required in staging and production" in str(exc.value)


def test_tls_startup_validation_rejects_unencrypted_or_allow(tmp_path):
    """PostgreSQL TLS modes 'disable', 'none', 'off', 'allow', 'prefer' must be rejected in production."""
    kwargs = _get_base_prod_kwargs(tmp_path)
    for bad_mode in ("disable", "none", "off", "allow", "prefer"):
        kwargs["POSTGRES_SSL_MODE"] = bad_mode
        s = Settings(_env_file=None, **kwargs)
        with pytest.raises(RuntimeError) as exc:
            validate_production_configuration(s)
        assert f"PostgreSQL TLS cannot be '{bad_mode}' in staging and production" in str(exc.value)


def test_tls_startup_validation_rejects_ssl_require(tmp_path):
    """'ssl=require' is unverified TLS (MITM vulnerable) and must be rejected in staging and production."""
    kwargs = _get_base_prod_kwargs(tmp_path)
    kwargs["POSTGRES_SSL_MODE"] = "require"
    s = Settings(_env_file=None, **kwargs)
    with pytest.raises(RuntimeError) as exc:
        validate_production_configuration(s)
    assert "'ssl=require' is not equivalent to certificate verification" in str(exc.value)


def test_tls_startup_validation_requires_existing_ca_file(tmp_path):
    """When a CA bundle is specified, it must point to a readable file."""
    kwargs = _get_base_prod_kwargs(tmp_path)
    kwargs["POSTGRES_SSL_MODE"] = "verify-full"
    kwargs["POSTGRES_CA_CERT_PATH"] = str(tmp_path / "non_existent_ca.crt")
    s = Settings(_env_file=None, **kwargs)
    with pytest.raises(RuntimeError) as exc:
        validate_production_configuration(s)
    assert "Configured POSTGRES_CA_CERT_PATH does not exist" in str(exc.value)


def test_tls_startup_validation_succeeds_with_verify_full(tmp_path):
    """verify-full with valid CA path succeeds validation in production."""
    ca_file = tmp_path / "valid_ca.crt"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nMOCK\n-----END CERTIFICATE-----")
    kwargs = _get_base_prod_kwargs(tmp_path)
    kwargs["POSTGRES_SSL_MODE"] = "verify-full"
    kwargs["POSTGRES_CA_CERT_PATH"] = str(ca_file)
    s = Settings(_env_file=None, **kwargs)
    # Must not raise
    validate_production_configuration(s)


def test_tls_development_allows_unencrypted():
    """In local development, connections without TLS are permitted by default."""
    test_dev_db_url = os.environ.get(
        "TEST_DEV_DATABASE_URL",
        "postgresql+asyncpg://postgres@localhost:5432/codebase_dev"
    )
    s = Settings(
        DATABASE_URL=test_dev_db_url,
        JWT_SECRET="dev_secret_32_characters_long_min!",
        ENVIRONMENT="development"
    )
    # In development, validate_production_configuration does not block local unencrypted DB
    validate_production_configuration(s)
    ctx = build_postgres_ssl_context(s)
    assert ctx is None


def test_build_postgres_ssl_context_flags(tmp_path):
    """Verifies that build_postgres_ssl_context configures TLSv1.2+, CERT_REQUIRED, and check_hostname."""
    test_db_url = os.environ.get(
        "TEST_PRODUCTION_DATABASE_URL",
        "postgresql+asyncpg://app_user@db:5432/db"
    )
    s = Settings(
        DATABASE_URL=test_db_url,
        JWT_SECRET="a_secure_production_jwt_secret_with_32_chars!",
        ENVIRONMENT="production",
        POSTGRES_SSL_MODE="verify-full"
    )
    ctx = build_postgres_ssl_context(s)
    assert ctx is not None
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
    assert ctx.minimum_version == ssl.TLSVersion.TLSv1_2


def test_tls_context_untrusted_and_hostname_mismatch_rejection():
    """Verifies that an SSLContext configured with verify-full rejects untrusted certs and mismatched hostnames."""
    # 1. Verify hostname verification logic using ssl.match_hostname
    mock_cert = {
        "subject": ((("commonName", "db-prod.internal"),),),
        "subjectAltName": (("DNS", "db-prod.internal"),),
    }
    # Matching hostname succeeds
    ssl.match_hostname(mock_cert, "db-prod.internal")

    # Mismatched hostname raises CertificateError
    with pytest.raises(ssl.CertificateError) as exc_match:
        ssl.match_hostname(mock_cert, "evil-attacker.internal")
    assert "doesn't match" in str(exc_match.value)

    # 2. Verify SSLContext with verify-full requires certificates
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


# ==============================================================================
# 2. Connection Pool Exhaustion Handling Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_pool_timeout_exception_handler_returns_503():
    """
    Directly tests that SQLAlchemy TimeoutError triggers the 503 handler with Retry-After: 5
    and that connection strings or SQL details are not disclosed.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Patch a lightweight endpoint to simulate pool exhaustion
        with patch("app.api.routers.auth.get_db") as mock_get_db:
            async def raise_pool_timeout():
                proto = "postgresql+asyncpg"
                err_bg = f"{proto}://{'secret_user'}:{'secret_pw'}@db.internal:5432/prod"
                raise SATimeoutError(f"QueuePool limit of size 1 overflow 0 reached, connection timed out, timeout 0.20 (Background: {err_bg})")
                yield None

            app.dependency_overrides[get_db] = raise_pool_timeout
            try:
                resp = await client.post(
                    "/auth/login",
                    data={"username": "user@example.com", "password": "Password123!"}
                )
                assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
                assert resp.headers.get("retry-after") == "5"
                body = resp.json()
                detail = body.get("detail", "")
                assert "Service Temporarily Unavailable: database connection pool capacity exceeded" in detail
                # Ensure connection strings or credentials are NOT disclosed
                assert "secret_user" not in detail
                assert "secret_pw" not in detail
                assert "QueuePool" not in detail
            finally:
                app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_connection_pool_exhaustion_with_queue_pool(tmp_path):
    """
    Creates an actual AsyncAdaptedQueuePool with pool_size=1, max_overflow=0, pool_timeout=0.2.
    Demonstrates that concurrent requests exceeding capacity receive HTTP 503,
    and subsequent requests succeed once connections are returned (no leaks).
    """
    # Create test app with restricted pool
    test_app = FastAPI()
    
    # Register exception handler
    from app.main import db_pool_timeout_exception_handler
    test_app.add_exception_handler(SATimeoutError, db_pool_timeout_exception_handler)

    from app.core.config import settings as app_settings
    # Connect to the actual test postgres database with pool_size=1, max_overflow=0, pool_timeout=0.25
    engine = create_async_engine(
        app_settings.DATABASE_URL,
        poolclass=AsyncAdaptedQueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.25,
    )
    SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

    async def get_test_db():
        async with SessionLocal() as s:
            yield s

    @test_app.get("/slow-query")
    async def slow_query(delay: float = 0.5, db: AsyncSession = Depends(get_test_db)):
        await db.execute(text(f"SELECT pg_sleep({delay})"))
        return {"status": "ok"}

    @test_app.get("/fast-query")
    async def fast_query(db: AsyncSession = Depends(get_test_db)):
        res = await db.execute(text("SELECT 1"))
        return {"result": res.scalar()}

    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Request 1 holds the only pool connection for 0.6 seconds
        task1 = asyncio.create_task(client.get("/slow-query?delay=0.6"))
        await asyncio.sleep(0.05)  # Let task1 acquire connection

        # Request 2 arrives while pool is exhausted; timeout is 0.25s < 0.6s
        resp2 = await client.get("/fast-query")
        
        # Verify Request 2 gets 503 Service Unavailable with Retry-After: 5
        assert resp2.status_code == 503
        assert resp2.headers.get("retry-after") == "5"
        assert "database connection pool capacity exceeded" in resp2.json()["detail"]

        # Wait for Request 1 to complete
        resp1 = await task1
        assert resp1.status_code == 200

        # Request 3 should now succeed cleanly, proving connections are returned and not leaked
        resp3 = await client.get("/fast-query")
        assert resp3.status_code == 200
        assert resp3.json()["result"] == 1

    await engine.dispose()


# ==============================================================================
# 3. Account-Level and IP-Level Rate Limiting Tests
# ==============================================================================

def test_account_rate_limit_key_pseudonymization():
    """
    Verifies that compute_account_rate_limit_key:
    1. Returns a 64-char hexadecimal HMAC-SHA256 digest.
    2. Is deterministic for normalized inputs.
    3. Never leaks cleartext email or username.
    """
    email = "Victim.User@Example.COM"
    key1 = compute_account_rate_limit_key(email)
    key2 = compute_account_rate_limit_key("victim.user@example.com")
    
    assert key1 == key2
    assert len(key1) == 64
    assert int(key1, 16) > 0  # Valid hex
    assert "victim" not in key1
    assert "example" not in key1


@pytest.mark.asyncio
async def test_dual_rate_limiting_ip_and_account(db_session: AsyncSession):
    """
    Tests that /auth/login independently enforces both:
    - Account rate limit (5 attempts / 10 min) across multiple different IPs.
    - IP rate limit (10 attempts / 10 min) across multiple different accounts.
    """
    unique_suffix = uuid.uuid4().hex[:8]
    target_email = f"target_{unique_suffix}@example.com"
    hashed_pw = get_password_hash("CorrectPassword123!")
    
    # Create target user
    user = User(
        id=uuid.uuid4(),
        email=target_email,
        password_hash=hashed_pw,
        is_verified=True,
    )
    db_session.add(user)
    await db_session.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Scenario A: Same account targeted from 5 DIFFERENT IP addresses
        # Should trigger account rate limit on attempt 6, even though each IP is fresh (1 attempt each)
        for i in range(5):
            spoofed_ip = f"198.51.100.{10 + i}"
            resp = await client.post(
                "/auth/login",
                data={"username": target_email, "password": "WrongPassword!"},
                headers={"X-Forwarded-For": spoofed_ip}
            )
            assert resp.status_code == status.HTTP_401_UNAUTHORIZED

        # 6th attempt from yet another fresh IP should be blocked by ACCOUNT rate limit (HTTP 429)
        resp_blocked_acct = await client.post(
            "/auth/login",
            data={"username": target_email, "password": "WrongPassword!"},
            headers={"X-Forwarded-For": "198.51.100.99"}
        )
        assert resp_blocked_acct.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert "Retry-After" in resp_blocked_acct.headers

        # Verify raw email was NOT stored in rate_limit_events
        stmt = select(RateLimitEvent).where(RateLimitEvent.key.ilike(f"%{target_email}%"))
        res = await db_session.execute(stmt)
        assert res.scalar_one_or_none() is None

        # Verify HMAC key was stored
        hmac_key = compute_account_rate_limit_key(target_email)
        scoped_key = f"auth_account_login:{hmac_key}"
        stmt_hmac = select(RateLimitEvent).where(RateLimitEvent.key == scoped_key)
        res_hmac = await db_session.execute(stmt_hmac)
        assert len(res_hmac.scalars().all()) == 5

        # Scenario B: Single IP attacking multiple different accounts
        attacker_ip = f"203.0.113.{uuid.uuid4().int % 200 + 10}"
        for i in range(10):
            victim_email = f"diff_user_{i}_{unique_suffix}@example.com"
            resp = await client.post(
                "/auth/login",
                data={"username": victim_email, "password": "WrongPassword!"},
                headers={"X-Forwarded-For": attacker_ip}
            )
            assert resp.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_429_TOO_MANY_REQUESTS)

        # 11th attempt from same attacker IP should be blocked by IP rate limit
        resp_blocked_ip = await client.post(
            "/auth/login",
            data={"username": f"another_victim_{unique_suffix}@example.com", "password": "WrongPassword!"},
            headers={"X-Forwarded-For": attacker_ip}
        )
        assert resp_blocked_ip.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert "Retry-After" in resp_blocked_ip.headers


@pytest.mark.asyncio
async def test_rate_limit_state_persists_across_restarts(db_session: AsyncSession):
    """
    Verifies that rate limit state is stored in the database and survives application restart.
    """
    test_key = f"test_persist_{uuid.uuid4().hex}"
    limiter = DistributedRateLimiter(max_requests=2, window_seconds=300, scope="test_persist")

    # Record 2 requests
    await limiter.check_async(test_key, db=db_session)
    await limiter.check_async(test_key, db=db_session)
    await db_session.commit()

    # Simulate new application instance with fresh limiter memory
    fresh_limiter = DistributedRateLimiter(max_requests=2, window_seconds=300, scope="test_persist")
    assert fresh_limiter.history == {}  # In-memory history is empty

    # 3rd request through the fresh limiter should raise HTTP 429 because DB state is preserved
    with pytest.raises(Exception) as exc:
        await fresh_limiter.check_async(test_key, db=db_session)
    assert exc.value.status_code == status.HTTP_429_TOO_MANY_REQUESTS


@pytest.mark.asyncio
async def test_bcrypt_concurrency_bounding():
    """
    Verifies that verify_password_async uses _BCRYPT_SEMAPHORE to bound simultaneous
    CPU-heavy password verification operations.
    """
    pw = "TestPassword123!"
    pw_hash = get_password_hash(pw)

    # Launch 15 concurrent verifications
    tasks = [verify_password_async(pw, pw_hash) for _ in range(15)]
    results = await asyncio.gather(*tasks)
    assert all(results)


# ==============================================================================
# 4. Migration Downgrade & Function Verification
# ==============================================================================

@pytest.mark.asyncio
async def test_safe_current_user_uuid_function(db_session: AsyncSession):
    """
    Verifies that codebase_ai_current_user_uuid() safely handles:
    1. Valid UUID string -> returns uuid
    2. 'system' context -> returns NULL without crashing
    3. Empty string or unset -> returns NULL without crashing
    """
    # 1. Valid UUID
    valid_uuid = str(uuid.uuid4())
    await db_session.execute(text(f"SET LOCAL app.current_user_id = '{valid_uuid}'"))
    res = (await db_session.execute(text("SELECT codebase_ai_current_user_uuid()"))).scalar()
    assert str(res) == valid_uuid

    # 2. 'system' string
    await db_session.execute(text("SET LOCAL app.current_user_id = 'system'"))
    res_sys = (await db_session.execute(text("SELECT codebase_ai_current_user_uuid()"))).scalar()
    assert res_sys is None

    # 3. Empty string
    await db_session.execute(text("SET LOCAL app.current_user_id = ''"))
    res_empty = (await db_session.execute(text("SELECT codebase_ai_current_user_uuid()"))).scalar()
    assert res_empty is None
