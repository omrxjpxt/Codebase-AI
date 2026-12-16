import uuid
import secrets
from datetime import timedelta
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text, select

from app.main import app
from app.core.config import settings
from app.db.database import AsyncSessionLocal, set_tenant_context
from app.auth.security import create_access_token, get_password_hash
from app.models.user import User
from app.models.repository import Repository
from tests.conftest import AppSessionLocal, AdminSessionLocal


# ==============================================================================
# SECTION 1: CSRF & Cookie Authentication Hardening Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_csrf_missing_origin_rejected(test_user_a):
    """Cookie-authenticated state-changing request with missing Origin header must be rejected with 403."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set("access_token", token)
        client.cookies.set("csrf_token", "valid_csrf_token_12345")
        
        # POST with missing Origin
        resp = await client.post(
            "/auth/github-token",
            json={"token": "ghp_test_token"},
            headers={"x-csrf-token": "valid_csrf_token_12345"}
        )
        assert resp.status_code == 403
        assert "missing Origin header" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_csrf_hostile_origin_rejected(test_user_a):
    """Cookie-authenticated state-changing request with untrusted Origin must be rejected with 403."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set("access_token", token)
        client.cookies.set("csrf_token", "valid_csrf_token_12345")
        
        # POST with attacker-controlled Origin
        resp = await client.post(
            "/auth/github-token",
            json={"token": "ghp_test_token"},
            headers={
                "Origin": "https://hostile-malicious-attacker.com",
                "x-csrf-token": "valid_csrf_token_12345",
            }
        )
        assert resp.status_code == 403
        assert "untrusted request origin" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_csrf_missing_cookie_rejected(test_user_a):
    """Cookie-authenticated state-changing request missing csrf_token cookie must be rejected with 403."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set("access_token", token)
        # No csrf_token cookie set
        
        resp = await client.post(
            "/auth/github-token",
            json={"token": "ghp_test_token"},
            headers={
                "Origin": "http://localhost:3000",
                "x-csrf-token": "some_header_token",
            }
        )
        assert resp.status_code == 403
        assert "missing CSRF cookie" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_csrf_missing_header_rejected(test_user_a):
    """Cookie-authenticated state-changing request missing x-csrf-token header must be rejected with 403."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set("access_token", token)
        client.cookies.set("csrf_token", "valid_csrf_token_12345")
        # No x-csrf-token header passed
        
        resp = await client.post(
            "/auth/github-token",
            json={"token": "ghp_test_token"},
            headers={"Origin": "http://localhost:3000"}
        )
        assert resp.status_code == 403
        assert "missing or invalid anti-CSRF token" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_csrf_mismatched_token_rejected(test_user_a):
    """Cookie-authenticated state-changing request with mismatched CSRF token must be rejected with 403."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set("access_token", token)
        client.cookies.set("csrf_token", "legitimate_cookie_token")
        
        resp = await client.post(
            "/auth/github-token",
            json={"token": "ghp_test_token"},
            headers={
                "Origin": "http://localhost:3000",
                "x-csrf-token": "attacker_forged_header_token",
            }
        )
        assert resp.status_code == 403
        assert "missing or invalid anti-CSRF token" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_csrf_valid_request_allowed(test_user_a):
    """Cookie-authenticated state-changing request with trusted Origin and matching CSRF tokens must succeed."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    csrf = secrets.token_urlsafe(32)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set("access_token", token)
        client.cookies.set("csrf_token", csrf)
        
        resp = await client.post(
            "/auth/github-token",
            json={"token": "ghp_valid_secret_test_token"},
            headers={
                "Origin": "http://localhost:3000",
                "x-csrf-token": csrf,
            }
        )
        assert resp.status_code == 200
        assert resp.json()["has_token"] is True


@pytest.mark.asyncio
async def test_csrf_safe_get_method_allowed_without_csrf(test_user_a):
    """Cookie-authenticated safe GET requests do not require Origin or CSRF headers."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set("access_token", token)
        # GET request with no Origin and no CSRF tokens
        resp = await client.get("/repositories")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_csrf_bearer_token_not_subject_to_csrf(test_user_a):
    """Standard Bearer token authentication does not require Origin or CSRF headers."""
    token = create_access_token(data={"sub": test_user_a.email}, expires_delta=timedelta(minutes=30))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Standard Bearer auth header, state-changing POST, no Origin or CSRF headers
        resp = await client.post(
            "/auth/github-token",
            json={"token": "ghp_bearer_auth_test_token"},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200
        assert resp.json()["has_token"] is True


# ==============================================================================
# SECTION 2: Real PostgreSQL RLS & Role Security Tests
# ==============================================================================

@pytest.mark.asyncio
async def test_rls_role_attributes():
    """Verify codebase_app_role exists with NOSUPERUSER and NOBYPASSRLS in PostgreSQL."""
    async with AdminSessionLocal() as session:
        if session.bind.dialect.name != "postgresql":
            pytest.skip("Test requires real PostgreSQL")
            
        row = (await session.execute(text("""
            SELECT rolname, rolsuper, rolbypassrls, rolcanlogin
            FROM pg_roles
            WHERE rolname = 'codebase_app_role'
        """))).fetchone()
        
        assert row is not None, "codebase_app_role must exist in PostgreSQL"
        assert row.rolsuper is False, "codebase_app_role must be NOSUPERUSER"
        assert row.rolbypassrls is False, "codebase_app_role must be NOBYPASSRLS"
        assert row.rolcanlogin is True, "codebase_app_role must be a login role"


@pytest.mark.asyncio
async def test_rls_table_ownership():
    """Verify codebase_app_role does not own any application tables (preventing RLS bypass)."""
    async with AdminSessionLocal() as session:
        if session.bind.dialect.name != "postgresql":
            pytest.skip("Test requires real PostgreSQL")
            
        tables = (await session.execute(text("""
            SELECT tablename, tableowner
            FROM pg_tables
            WHERE schemaname = 'public' AND tableowner = 'codebase_app_role'
        """))).fetchall()
        
        assert len(tables) == 0, f"codebase_app_role must not own tables: {tables}"


@pytest.mark.asyncio
async def test_rls_security_definer_function_safety():
    """Verify SECURITY DEFINER functions have fixed search_path and safe ownership."""
    async with AdminSessionLocal() as session:
        if session.bind.dialect.name != "postgresql":
            pytest.skip("Test requires real PostgreSQL")
            
        row = (await session.execute(text("""
            SELECT proname, prosecdef, proconfig, rolname as owner
            FROM pg_proc p
            JOIN pg_roles r ON p.proowner = r.oid
            WHERE proname = 'codebase_ai_get_global_spending'
        """))).fetchone()
        
        assert row is not None
        assert row.prosecdef is True, "Must be SECURITY DEFINER"
        assert row.proconfig == ['search_path=public, pg_temp'], "Must enforce fixed trusted search_path"
        assert row.owner != 'codebase_app_role', "Must not be owned by unprivileged app role"


@pytest.mark.asyncio
async def test_rls_concurrent_two_tenants_isolation(test_user_a, test_user_b):
    """
    Test two tenants concurrently against PostgreSQL RLS:
    Prove zero cross-tenant reads, updates, or deletes between Tenant A and Tenant B.
    """
    repo_a_id = uuid.uuid4()
    repo_b_id = uuid.uuid4()

    # Seed Tenant A and Tenant B repositories using AdminSessionLocal
    async with AdminSessionLocal() as admin_session:
        repo_a = Repository(id=repo_a_id, user_id=test_user_a.id, name="repo_tenant_a", status="ready")
        repo_b = Repository(id=repo_b_id, user_id=test_user_b.id, name="repo_tenant_b", status="ready")
        admin_session.add_all([repo_a, repo_b])
        await admin_session.commit()

    try:
        # Tenant A session: set RLS to Tenant A
        async with AppSessionLocal() as session_a:
            await set_tenant_context(session_a, test_user_a.id, is_superuser=False)
            
            # Tenant A can read repo A
            stmt_a = select(Repository).where(Repository.id == repo_a_id)
            found_a = (await session_a.execute(stmt_a)).scalar_one_or_none()
            assert found_a is not None
            assert found_a.name == "repo_tenant_a"

            # Tenant A CANNOT read repo B (RLS filter drops it)
            stmt_b = select(Repository).where(Repository.id == repo_b_id)
            found_b = (await session_a.execute(stmt_b)).scalar_one_or_none()
            assert found_b is None, "Tenant A must NOT see Tenant B repository"

            # Tenant A CANNOT update repo B
            upd = await session_a.execute(
                text("UPDATE repositories SET name = 'tampered_by_a' WHERE id = :bid"),
                {"bid": repo_b_id}
            )
            assert upd.rowcount == 0, "Tenant A must NOT be able to update Tenant B repository"

            # Tenant A CANNOT delete repo B
            dele = await session_a.execute(
                text("DELETE FROM repositories WHERE id = :bid"),
                {"bid": repo_b_id}
            )
            assert dele.rowcount == 0, "Tenant A must NOT be able to delete Tenant B repository"

        # Tenant B session: set RLS to Tenant B
        async with AppSessionLocal() as session_b:
            await set_tenant_context(session_b, test_user_b.id, is_superuser=False)
            
            # Tenant B can read repo B
            stmt_b = select(Repository).where(Repository.id == repo_b_id)
            found_b = (await session_b.execute(stmt_b)).scalar_one_or_none()
            assert found_b is not None
            assert found_b.name == "repo_tenant_b"

            # Tenant B CANNOT read repo A
            stmt_a = select(Repository).where(Repository.id == repo_a_id)
            found_a = (await session_b.execute(stmt_a)).scalar_one_or_none()
            assert found_a is None, "Tenant B must NOT see Tenant A repository"

            # Tenant B CANNOT update repo A
            upd = await session_b.execute(
                text("UPDATE repositories SET name = 'tampered_by_b' WHERE id = :aid"),
                {"aid": repo_a_id}
            )
            assert upd.rowcount == 0, "Tenant B must NOT be able to update Tenant A repository"

            # Tenant B CANNOT delete repo A
            dele = await session_b.execute(
                text("DELETE FROM repositories WHERE id = :aid"),
                {"aid": repo_a_id}
            )
            assert dele.rowcount == 0, "Tenant B must NOT be able to delete Tenant A repository"

    finally:
        async with AdminSessionLocal() as admin_session:
            await admin_session.execute(text("DELETE FROM repositories WHERE id IN (:aid, :bid)"), {"aid": repo_a_id, "bid": repo_b_id})
            await admin_session.commit()


@pytest.mark.asyncio
async def test_rls_unauthenticated_login_lookup(test_user_a):
    """
    Test unauthenticated user lookup and login behavior under RLS.
    The users table is not subject to RLS, allowing unauthenticated credential verification,
    while tenant data tables strictly require authenticated RLS context.
    """
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Unauthenticated login succeeds because users table allows lookup
        resp = await client.post(
            "/auth/login",
            data={"username": test_user_a.email, "password": "TestPassword123!"}
        )
        assert resp.status_code == 200
        token_data = resp.json()
        assert "access_token" in token_data

    # 2. Fresh unauthenticated client without cookies is rejected with 401 on tenant endpoints
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon_client:
        repo_resp = await anon_client.get("/repositories")
        assert repo_resp.status_code == 401


@pytest.mark.asyncio
async def test_rls_transaction_local_reset_on_commit_and_rollback():
    """
    Verify transaction-local context (app.current_user_id) is reliably reset
    on commit and rollback, preventing context leakage between transactions on the same connection.
    """
    tenant_id = str(uuid.uuid4())
    async with AppSessionLocal() as session:
        if session.bind.dialect.name != "postgresql":
            pytest.skip("Test requires real PostgreSQL")
            
        # Transaction 1: Set context and commit
        await session.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": tenant_id})
        val1 = (await session.execute(text("SELECT current_setting('app.current_user_id', true)"))).scalar()
        assert val1 == tenant_id
        await session.commit()

        # In a new transaction after commit, transaction-local setting must revert to empty
        val2 = (await session.execute(text("SELECT current_setting('app.current_user_id', true)"))).scalar()
        assert val2 == "" or val2 is None, f"Context leaked after commit: {val2}"

        # Transaction 2: Set context and rollback
        await session.execute(text("SELECT set_config('app.current_user_id', :uid, true)"), {"uid": tenant_id})
        val3 = (await session.execute(text("SELECT current_setting('app.current_user_id', true)"))).scalar()
        assert val3 == tenant_id
        await session.rollback()

        # In a new transaction after rollback, transaction-local setting must revert to empty
        val4 = (await session.execute(text("SELECT current_setting('app.current_user_id', true)"))).scalar()
        assert val4 == "" or val4 is None, f"Context leaked after rollback: {val4}"
