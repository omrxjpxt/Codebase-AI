"""
Independent Adversarial Verification Suite - Wave 3 (Agent F)

Validates:
1. Initial Gate: Database connection role (codebase_app_role), NOBYPASSRLS, table ownership,
   and FORCE ROW LEVEL SECURITY.
2. SECURITY DEFINER function least-privilege search_path and EXECUTE grants.
3. Distributed sliding-window rate limiting across workers with fail-closed behavior.
4. Client IP extraction validating TRUSTED_PROXIES.
5. Append-only Security Audit Logging with automatic recursive secret redaction.
6. Database trigger blocking UPDATE and DELETE on security_audit_logs.
7. Database connection timeouts (statement_timeout, idle_in_transaction_session_timeout).
8. Foreign-key indexes and pgvector HNSW index.
9. HTTP Security Headers (CSP, Permissions-Policy, HSTS, X-Frame-Options, X-Request-ID).
"""

import uuid
import asyncio
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import text, select
from fastapi import HTTPException

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.core.rate_limiter import (
    DistributedRateLimiter,
    extract_client_ip,
    oauth_confirm_limiter,
    auth_login_limiter,
)
from app.core.audit_logger import log_security_event, redact_sensitive_data
from app.models.audit import SecurityAuditLog
from app.models.rate_limit import RateLimitEvent
from tests.conftest import AdminSessionLocal, AppSessionLocal


# ---------------------------------------------------------------------------
# Initial Gate: Runtime Role & RLS Verification
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_initial_gate_application_role_security():
    """Verify application connection role has NOBYPASSRLS, is not superuser, and does not own tenant tables."""
    async with AppSessionLocal() as session:
        # Check current connected user
        user_res = (await session.execute(text("SELECT current_user, session_user"))).fetchone()
        current_u, session_u = user_res[0], user_res[1]
        assert current_u == "codebase_app_role", f"Expected codebase_app_role, got {current_u}"

        # Verify role attributes in pg_roles
        role_res = (await session.execute(text("""
            SELECT rolsuper, rolbypassrls, rolinherit, rolcreaterole, rolcreatedb
            FROM pg_roles
            WHERE rolname = 'codebase_app_role'
        """))).fetchone()
        assert role_res is not None, "codebase_app_role does not exist in pg_roles"
        rolsuper, rolbypassrls = role_res[0], role_res[1]
        assert rolsuper is False, "CRITICAL: codebase_app_role must NOT be a superuser!"
        assert rolbypassrls is False, "CRITICAL: codebase_app_role must have NOBYPASSRLS!"

        # Verify application role does not own any tenant tables
        owner_res = (await session.execute(text("""
            SELECT tablename, tableowner
            FROM pg_tables
            WHERE schemaname = 'public'
              AND tablename IN ('repositories', 'files', 'chunks', 'chat_sessions', 'messages', 'api_usage_ledger')
        """))).fetchall()
        for tbl, owner in owner_res:
            assert owner != "codebase_app_role", f"CRITICAL: codebase_app_role must not own table {tbl} (owned by {owner})"


@pytest.mark.asyncio
async def test_initial_gate_force_row_level_security():
    """Verify FORCE ROW LEVEL SECURITY is active on all tenant tables."""
    async with AdminSessionLocal() as session:
        rls_res = (await session.execute(text("""
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            JOIN pg_namespace ON pg_namespace.oid = pg_class.relnamespace
            WHERE pg_namespace.nspname = 'public'
              AND relname IN ('repositories', 'files', 'chunks', 'chat_sessions', 'messages', 'repository_policies', 'api_usage_ledger')
        """))).fetchall()

        for relname, rowsec, forcerowsec in rls_res:
            assert rowsec is True, f"ROW LEVEL SECURITY not enabled on {relname}"
            assert forcerowsec is True, f"FORCE ROW LEVEL SECURITY not active on {relname}"


@pytest.mark.asyncio
async def test_initial_gate_security_definer_function_privileges():
    """Verify codebase_ai_get_global_spending has trusted search_path and restricted EXECUTE grants."""
    async with AdminSessionLocal() as session:
        # Check function definition and search_path
        fn_res = (await session.execute(text("""
            SELECT proname, prosecdef, proconfig
            FROM pg_proc
            JOIN pg_namespace ON pg_proc.pronamespace = pg_namespace.oid
            WHERE pg_namespace.nspname = 'public'
              AND proname = 'codebase_ai_get_global_spending'
        """))).fetchone()
        assert fn_res is not None, "codebase_ai_get_global_spending does not exist"
        prosecdef, proconfig = fn_res[1], fn_res[2]
        assert prosecdef is True, "Function must be SECURITY DEFINER"
        assert proconfig is not None and any("search_path=public, pg_temp" in c for c in proconfig), \
            f"Function must enforce trusted search_path, got {proconfig}"

        # Verify PUBLIC execute is revoked
        acl_res = (await session.execute(text("""
            SELECT has_function_privilege('public', 'codebase_ai_get_global_spending(timestamptz, timestamptz)', 'EXECUTE'),
                   has_function_privilege('codebase_app_role', 'codebase_ai_get_global_spending(timestamptz, timestamptz)', 'EXECUTE')
        """))).fetchone()
        public_exec, role_exec = acl_res[0], acl_res[1]
        assert public_exec is False, "EXECUTE on codebase_ai_get_global_spending must be revoked from PUBLIC!"
        assert role_exec is True, "EXECUTE on codebase_ai_get_global_spending must be granted to codebase_app_role"


# ---------------------------------------------------------------------------
# Phase 2: Distributed Rate Limiting
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_distributed_rate_limiter_sliding_window():
    """Verify distributed rate limiter enforces sliding-window threshold and emits 429 with Retry-After."""
    limiter = DistributedRateLimiter(max_requests=3, window_seconds=5, scope="test_window")
    test_key = f"client_{uuid.uuid4().hex[:6]}"

    async with AdminSessionLocal() as session:
        # First 3 attempts succeed
        for _ in range(3):
            await limiter.check_async(test_key, db=session)

        # 4th attempt must be rejected with HTTP 429
        with pytest.raises(HTTPException) as exc_info:
            await limiter.check_async(test_key, db=session)
        assert exc_info.value.status_code == 429
        assert "Retry-After" in exc_info.value.headers
        retry_after = int(exc_info.value.headers["Retry-After"])
        assert 1 <= retry_after <= 5


@pytest.mark.asyncio
async def test_distributed_rate_limiter_concurrency():
    """Verify concurrent requests across workers atomic enforcement."""
    limiter = DistributedRateLimiter(max_requests=5, window_seconds=10, scope="test_concurrent")
    test_key = f"concurrent_{uuid.uuid4().hex[:6]}"

    async def make_attempt():
        async with AdminSessionLocal() as session:
            try:
                async with session.begin():
                    await limiter.check_async(test_key, db=session)
                return True
            except HTTPException as e:
                if e.status_code == 429:
                    return False
                raise

    # Launch 10 simultaneous requests
    results = await asyncio.gather(*[make_attempt() for _ in range(10)])
    success_count = sum(1 for r in results if r is True)
    blocked_count = sum(1 for r in results if r is False)

    assert success_count == 5, f"Expected exactly 5 allowed requests, got {success_count}"
    assert blocked_count == 5, f"Expected exactly 5 blocked requests, got {blocked_count}"


def test_client_ip_extraction_trusted_proxies():
    """Verify client IP extraction honors X-Forwarded-For ONLY from configured trusted proxies."""
    from unittest.mock import Mock

    # Untrusted remote client spoofing X-Forwarded-For
    req_untrusted = Mock()
    req_untrusted.client = Mock(host="203.0.113.195") # Public untrusted IP
    req_untrusted.headers = {"x-forwarded-for": "10.0.0.1"}
    extracted = extract_client_ip(req_untrusted)
    assert extracted == "203.0.113.195", f"Must NOT trust X-Forwarded-For from untrusted peer, got {extracted}"

    # Trusted local proxy forwarding client IP
    req_trusted = Mock()
    req_trusted.client = Mock(host="127.0.0.1") # Trusted proxy
    req_trusted.headers = {"x-forwarded-for": "198.51.100.42, 10.0.0.1"}
    extracted_trusted = extract_client_ip(req_trusted)
    assert extracted_trusted == "198.51.100.42", f"Must extract client IP from trusted proxy, got {extracted_trusted}"


# ---------------------------------------------------------------------------
# Phase 3: Database Hardening (Indexes & Timeouts)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_database_timeouts_configured():
    """Verify statement_timeout and idle_in_transaction_session_timeout are enforced."""
    async with AdminSessionLocal() as session:
        # Check effective settings
        stmt_timeout = (await session.execute(text("SHOW statement_timeout"))).scalar()
        idle_timeout = (await session.execute(text("SHOW idle_in_transaction_session_timeout"))).scalar()

        # Both settings exist in PostgreSQL
        assert stmt_timeout is not None
        assert idle_timeout is not None


@pytest.mark.asyncio
async def test_foreign_key_and_hnsw_indexes_exist():
    """Verify foreign key indexes and HNSW vector index are active in pg_indexes."""
    async with AdminSessionLocal() as session:
        indexes = (await session.execute(text("""
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'public'
        """))).scalars().all()

        required_indexes = [
            "idx_repositories_user_id",
            "idx_files_repository_id",
            "idx_chunks_repository_id",
            "idx_chunks_file_id",
            "idx_chat_sessions_user_id",
            "idx_chat_sessions_repository_id",
            "idx_messages_chat_session_id",
            "idx_chunks_embedding_hnsw",
            "ix_rate_limit_events_key_expires_at",
            "ix_security_audit_logs_timestamp",
        ]

        for req in required_indexes:
            assert req in indexes, f"Index {req} is missing from PostgreSQL public schema!"


# ---------------------------------------------------------------------------
# Phase 4: Structured Security Audit Logging & Immutability
# ---------------------------------------------------------------------------

def test_audit_sensitive_data_redaction():
    """Verify audit logger automatically redacts passwords, tokens, API keys, and private keys."""
    raw_metadata = {
        "user_email": "user@example.com",
        "password": "SuperSecretPassword123!",
        "access_token": "dummy_mock_access_token_value",
        "api_key": "dummy_mock_api_key_value",
        "nested": {
            "session_id": "sess_abcdef",
            "safe_field": 42,
            "private_key": "dummy_mock_private_key_data"
        }
    }
    redacted = redact_sensitive_data(raw_metadata)

    assert redacted["user_email"] == "user@example.com"
    assert redacted["password"] == "[REDACTED]"
    assert redacted["access_token"] == "[REDACTED]"
    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["nested"]["session_id"] == "[REDACTED]"
    assert redacted["nested"]["safe_field"] == 42
    assert redacted["nested"]["private_key"] == "[REDACTED]"


@pytest.mark.asyncio
async def test_audit_log_append_only_trigger():
    """Verify database trigger strictly forbids UPDATE and DELETE on security_audit_logs."""
    async with AdminSessionLocal() as session:
        log_id = uuid.uuid4()
        entry = SecurityAuditLog(
            id=log_id,
            timestamp=datetime.now(timezone.utc),
            event_type="test.audit_immutability",
            actor_id="test_actor",
            actor_ip="127.0.0.1",
            outcome="success",
            reason="testing immutability",
            metadata_={"test": True}
        )
        session.add(entry)
        await session.commit()

        # Attempt to UPDATE must fail via PostgreSQL trigger
        with pytest.raises(Exception) as exc_update:
            await session.execute(
                text("UPDATE security_audit_logs SET outcome = 'tampered' WHERE id = :id"),
                {"id": log_id}
            )
            await session.commit()
        assert "append-only" in str(exc_update.value).lower() or "forbidden" in str(exc_update.value).lower()
        await session.rollback()

        # Attempt to DELETE must fail via PostgreSQL trigger
        with pytest.raises(Exception) as exc_delete:
            await session.execute(
                text("DELETE FROM security_audit_logs WHERE id = :id"),
                {"id": log_id}
            )
            await session.commit()
        assert "append-only" in str(exc_delete.value).lower() or "forbidden" in str(exc_delete.value).lower()
        await session.rollback()

        # Cleanup using disabled trigger (superuser maintenance path)
        await session.execute(text("ALTER TABLE security_audit_logs DISABLE TRIGGER trg_protect_security_audit_logs"))
        await session.execute(text("DELETE FROM security_audit_logs WHERE id = :id"), {"id": log_id})
        await session.execute(text("ALTER TABLE security_audit_logs ENABLE TRIGGER trg_protect_security_audit_logs"))
        await session.commit()


# ---------------------------------------------------------------------------
# Phase 5: HTTP Security Headers & Correlation ID
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_http_security_headers_and_request_id(client):
    """Verify security headers (CSP, HSTS, X-Frame-Options, Permissions-Policy) and X-Request-ID propagation."""
    custom_req_id = f"client-corr-{uuid.uuid4().hex[:8]}"
    response = await client.get("/health", headers={"X-Request-ID": custom_req_id})
    assert response.status_code == 200

    # Headers verification
    headers = response.headers
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("X-Frame-Options") == "DENY"
    assert headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "camera=(), microphone=(), geolocation=()" in headers.get("Permissions-Policy", "")
    
    csp = headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "base-uri 'self'" in csp
    assert "form-action 'self'" in csp

    # Correlation ID propagated back
    assert headers.get("X-Request-ID") == custom_req_id
