"""
CodeBase AI — Wave 1 Security Verification & Adversarial Exploit Reproduction Suite
Authored by: Agent F (Independent Security Reviewer)

Verifies closure of:
- Task 1.1 / DB-06: ApiUsageLedger preservation on repository deletion (SET NULL)
- Task 1.2 / BACKEND-01 Prereq: Administrator RBAC and create_superuser.py offline CLI guard
- Task 1.3 / BACKEND-01: BFLA closure on POST /budget/reconcile, state locking (HTTP 409)
- Task 1.4 / BACKEND-08: Mandatory user attribution and $2.00 daily per-user spending cap enforcement
- Task 1.5 / AUTH-01: OAuth account takeover prevention, linking challenge token, and identity collision guard
- Section 8 / Financial Precision: Exact sub-nanodollar Decimal arithmetic ($0.000000075 / token)
"""

import uuid
import pytest
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock, AsyncMock
from sqlalchemy import select, update, delete

from app.models.user import User
from app.models.repository import Repository
from app.models.budget import ApiUsageLedger
from app.services.budget_service import BudgetService
from app.core.budget_config import resolve_pricing, Cost
from app.core.config import settings
from app.auth.security import create_access_token, get_password_hash


# ---------------------------------------------------------------------------
# 1. Task 1.1: Financial Ledger Preservation on Repository Deletion (DB-06)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_repository_deletion_preserves_api_usage_ledger(client, test_user_a, auth_headers_a, db_session):
    """
    Adversarial Check: Verify that deleting a project does NOT cascade-delete billing records.
    The foreign key constraint must set repository_id to NULL while retaining user attribution
    and historical spend.
    """
    repo_id = uuid.uuid4()
    repo = Repository(
        id=repo_id,
        user_id=test_user_a.id,
        name="financial_audit_repo",
        status="indexed"
    )
    db_session.add(repo)
    await db_session.commit()

    # Seed 3 billing ledger entries tied to this repository
    ledger_ids = [uuid.uuid4() for _ in range(3)]
    for lid in ledger_ids:
        entry = ApiUsageLedger(
            id=lid,
            user_id=test_user_a.id,
            repository_id=repo_id,
            provider="gemini",
            model="gemini-3.8-flash",
            operation_type="indexing",
            status="completed",
            prompt_tokens=1000,
            completion_tokens=200,
            total_tokens=1200,
            estimated_cost_usd=Cost("0.0015"),
            actual_cost_usd=Cost("0.0015"),
        )
        db_session.add(entry)
    await db_session.commit()

    # User deletes the repository via API
    resp = await client.delete(f"/repositories/{repo_id}", headers=auth_headers_a)
    assert resp.status_code in (200, 204)

    # Verify repository is deleted
    db_session.expire_all()
    repo_check = (await db_session.execute(select(Repository).where(Repository.id == repo_id))).scalar_one_or_none()
    assert repo_check is None

    # Verify ALL 3 ledger entries PERSIST in the database with repository_id = NULL
    for lid in ledger_ids:
        ledger_check = (await db_session.execute(select(ApiUsageLedger).where(ApiUsageLedger.id == lid))).scalar_one_or_none()
        assert ledger_check is not None, f"Ledger entry {lid} was unexpectedly deleted!"
        assert ledger_check.repository_id is None, "repository_id was not set to NULL!"
        assert ledger_check.user_id == test_user_a.id, "User attribution was lost!"
        assert ledger_check.actual_cost_usd == 0.0015

    # Cleanup ledger rows
    await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id.in_(ledger_ids)))
    await db_session.commit()


# ---------------------------------------------------------------------------
# 2. Task 1.2 & 1.3: Administrator RBAC & Budget Reconciliation Security (BACKEND-01)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_standard_user_reconciliation_attempt_rejected_with_403(client, test_user_a, auth_headers_a, db_session):
    """
    Adversarial Exploit Attempt: A standard authenticated user attempts to invoke
    POST /budget/reconcile/{reservation_id} to wipe out their billing charges.
    Must be rejected with HTTP 403 Forbidden.
    """
    res_id = uuid.uuid4()
    entry = ApiUsageLedger(
        id=res_id,
        user_id=test_user_a.id,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="chat",
        status="uncertain",
        estimated_cost_usd=Cost("0.50"),
        actual_cost_usd=Cost("0.50"),
    )
    db_session.add(entry)
    await db_session.commit()

    try:
        # Standard user attempts reconciliation with release_if_unbilled=True
        resp = await client.post(
            f"/budget/reconcile/{res_id}",
            json={"confirmed_actual_cost_usd": 0.0, "release_if_unbilled": True, "note": "Attacker self-clearing"},
            headers=auth_headers_a,
        )
        assert resp.status_code == 403, f"Expected 403 Forbidden, got {resp.status_code}"
        assert "administrative privileges" in resp.json()["detail"].lower()
    finally:
        await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == res_id))
        await db_session.commit()


@pytest.mark.asyncio
async def test_admin_cannot_overwrite_completed_or_reconciled_reservation(client, test_user_a, auth_headers_a, db_session):
    """
    Adversarial Exploit Attempt: An attacker tries to re-reconcile or tamper with
    an already finalized ('completed' or 'reconciled') billing record.
    Must be rejected with HTTP 409 Conflict.
    """
    # Promote test_user_a to superuser
    await db_session.execute(update(User).where(User.id == test_user_a.id).values(is_superuser=True))
    await db_session.commit()

    completed_id = uuid.uuid4()
    completed_entry = ApiUsageLedger(
        id=completed_id,
        user_id=test_user_a.id,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="chat",
        status="completed",
        estimated_cost_usd=Cost("0.10"),
        actual_cost_usd=Cost("0.08"),
    )
    db_session.add(completed_entry)
    await db_session.commit()

    try:
        resp = await client.post(
            f"/budget/reconcile/{completed_id}",
            json={"confirmed_actual_cost_usd": 0.0, "release_if_unbilled": True},
            headers=auth_headers_a,
        )
        assert resp.status_code == 409, f"Expected 409 Conflict on completed record, got {resp.status_code}"
        assert "finalized records cannot be modified" in resp.json()["detail"].lower()
    finally:
        await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == completed_id))
        await db_session.commit()


@pytest.mark.asyncio
async def test_offline_cli_bootstrap_requires_existing_verified_account(db_session):
    """
    Adversarial Check: create_superuser.py cannot create new accounts or promote
    unverified users.
    """
    from scripts.create_superuser import promote_superuser

    # 1. Non-existent email fails
    success_nonexistent = await promote_superuser("nonexistent_user@codebase.ai")
    assert success_nonexistent is False

    # 2. Unverified user fails
    unverified_id = uuid.uuid4()
    unverified_email = f"unverified_{unverified_id.hex[:6]}@test.local"
    unverified_user = User(
        id=unverified_id,
        email=unverified_email,
        password_hash=get_password_hash("Secret123!"),
        is_verified=False,
        is_superuser=False,
    )
    db_session.add(unverified_user)
    await db_session.commit()

    try:
        success_unverified = await promote_superuser(unverified_email)
        assert success_unverified is False

        # Verify status did not change
        refreshed = (await db_session.execute(select(User).where(User.id == unverified_id))).scalar_one()
        assert refreshed.is_superuser is False

        # 3. Verified user succeeds with operator approval (DL-01)
        refreshed.is_verified = True
        await db_session.commit()

        success_verified = await promote_superuser(unverified_email, confirm_approval=True)
        assert success_verified is True
        await db_session.refresh(refreshed)
        assert refreshed.is_superuser is True
    finally:
        await db_session.execute(delete(User).where(User.id == unverified_id))
        await db_session.commit()


# ---------------------------------------------------------------------------
# 3. Task 1.4: Mandatory User Attribution & $2.00 Daily Cap Enforcement (BACKEND-08)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_user_daily_cap_strictly_enforced_across_tenants(client, test_user_a, auth_headers_a, test_user_b, auth_headers_b, db_session):
    """
    Adversarial Check: User A is seeded with $2.00 of spend (hitting their daily cap).
    Subsequent AI requests for User A must receive HTTP 429 Too Many Requests.
    User B must be completely unaffected and able to proceed.
    """
    # Seed $2.00 worth of completed spend for User A today
    entry_a = ApiUsageLedger(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        provider="gemini",
        model=settings.CHAT_MODEL,
        operation_type="chat",
        status="completed",
        prompt_tokens=100000,
        completion_tokens=50000,
        total_tokens=150000,
        estimated_cost_usd=Cost("2.00"),
        actual_cost_usd=Cost("2.00"),
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(entry_a)
    await db_session.commit()

    try:
        # Check spending summary for User A
        summary_a = await BudgetService.get_budget_summary(user_id=test_user_a.id)
        assert summary_a["user_daily"]["spent_usd"] >= 2.00
        assert summary_a["user_daily"]["remaining_usd"] == 0.0

        # User A attempting to reserve budget fails with 429
        with pytest.raises(Exception) as exc_info:
            await BudgetService.reserve_budget(
                model=settings.CHAT_MODEL,
                operation_type="chat",
                estimated_input_text="Should be blocked by user cap",
                user_id=test_user_a.id,
                estimated_output_tokens=100,
            )
        assert exc_info.value.status_code == 429
        assert "daily ai budget has been reached" in str(exc_info.value.detail).lower()

        # User B (0 spend) must NOT be blocked
        reservation_b = await BudgetService.reserve_budget(
            model=settings.CHAT_MODEL,
            operation_type="chat",
            estimated_input_text="User B should succeed",
            user_id=test_user_b.id,
            estimated_output_tokens=100,
        )
        assert reservation_b.reservation_id is not None
        await reservation_b.release(reason="test_cleanup")
    finally:
        await db_session.execute(delete(ApiUsageLedger).where(ApiUsageLedger.id == entry_a.id))
        await db_session.commit()


# ---------------------------------------------------------------------------
# 4. Task 1.5: OAuth Account Takeover Prevention (AUTH-01)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_oauth_callback_refuses_auto_link_to_existing_local_user(client, test_user_a, db_session):
    """
    Adversarial Exploit Attempt: An attacker initiates GitHub OAuth returning
    the same email as an existing local password user (test_user_a.email).
    The system MUST refuse to log in or issue a session JWT, redirecting instead
    to /auth/link-account with a challenge token.
    """
    state = "secure_oauth_state_12345"
    client.cookies.set("github_oauth_state", state)

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"access_token": "gho_fake_token_abc"}

    mock_emails_resp = MagicMock()
    mock_emails_resp.status_code = 200
    mock_emails_resp.json.return_value = [{"email": test_user_a.email, "primary": True, "verified": True}]

    mock_profile_resp = MagicMock()
    mock_profile_resp.status_code = 200
    attacker_github_id = "99887766"
    mock_profile_resp.json.return_value = {"id": attacker_github_id, "login": "attacker_gh"}

    mock_gh_client = MagicMock()
    mock_gh_client.__aenter__ = AsyncMock(return_value=mock_gh_client)
    mock_gh_client.__aexit__ = AsyncMock(return_value=None)
    mock_gh_client.post = AsyncMock(return_value=mock_token_resp)
    mock_gh_client.get = AsyncMock(side_effect=[mock_emails_resp, mock_profile_resp])

    with patch("app.api.routers.auth.httpx.AsyncClient", return_value=mock_gh_client), \
         patch("app.core.config.settings.GITHUB_CLIENT_ID", "test_client_id"), \
         patch("app.core.config.settings.GITHUB_CLIENT_SECRET", "test_client_secret"):

        resp = await client.get(
            f"/auth/github/callback?code=valid_code&state={state}",
            follow_redirects=False
        )

        # Assert redirected to link-account challenge, NOT /dashboard (DL-02 opaque cookie)
        assert resp.status_code == 302
        location = resp.headers["location"]
        assert location.endswith("/auth/link-account"), f"Auto-linking occurred or exposed token! Redirected to {location}"
        assert "?challenge=" not in location, "Challenge token must not be exposed in URL query string (DL-02)"
        assert "/dashboard" not in location
        assert "oauth_link_session" in resp.cookies, "HttpOnly oauth_link_session cookie must be set (DL-02)"

        # Assert no session cookie was set for the user
        assert "access_token" not in resp.cookies or resp.cookies.get("access_token") == ""


@pytest.mark.asyncio
async def test_oauth_confirm_link_requires_valid_password(client, test_user_a, db_session):
    """
    Adversarial Check: Linking can only complete when the user proves ownership
    by supplying their local password. Incorrect password fails with 401.
    """
    from app.auth.security import create_access_token

    challenge_token = create_access_token(
        data={
            "sub": test_user_a.email,
            "github_user_id": "88776655",
            "access_token": "encrypted_test_gh_token",
            "type": "oauth_link_challenge",
        },
        expires_delta=timedelta(minutes=10)
    )

    # 1. Attacker attempts confirmation with wrong password -> 401 Unauthorized
    bad_resp = await client.post(
        "/auth/confirm-link",
        json={"challenge_token": challenge_token, "password": "WrongPassword!"}
    )
    assert bad_resp.status_code == 401
    assert "invalid password" in bad_resp.json()["detail"].lower()

    # Verify user was NOT linked
    db_session.expire_all()
    user_state = (await db_session.execute(select(User).where(User.id == test_user_a.id))).scalar_one()
    assert user_state.github_user_id is None

    # 2. Legitimate user supplies correct password -> 200 OK and successful link
    good_resp = await client.post(
        "/auth/confirm-link",
        json={"challenge_token": challenge_token, "password": "TestPassword123!"}
    )
    assert good_resp.status_code == 200
    assert "access_token" in good_resp.json()

    # Verify user is now linked
    db_session.expire_all()
    user_state = (await db_session.execute(select(User).where(User.id == test_user_a.id))).scalar_one()
    assert user_state.github_user_id == "88776655"


# ---------------------------------------------------------------------------
# 5. Section 8: Financial Precision & Exact Sub-Nanodollar Storage
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_financial_precision_sub_nanodollar_preservation():
    """
    Verifies that Gemini 1.5 Flash input token pricing ($0.075 / 1M = $0.000000075 / token)
    is preserved with exact 9+ decimal places without truncation or float rounding noise.
    """
    res = resolve_pricing("gemini-3.8-flash", prompt_tokens=1, completion_tokens=0, cached_tokens=1)
    
    # 1 token at $0.075 / 1,000,000 = $0.000000075
    expected_cost = Cost("0.000000075000")
    assert res.cost_usd == expected_cost
    assert isinstance(res.cost_usd, Decimal)

    # 10,000 tiny queries of 1 token each should sum to exactly $0.000750000000
    accumulated = sum([res.cost_usd for _ in range(10000)])
    assert accumulated == Cost("0.000750000000")
