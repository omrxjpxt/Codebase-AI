import asyncio
import logging
import secrets
from datetime import timedelta, datetime, timezone
from typing import Optional
from urllib.parse import quote_plus, urlencode

import httpx
from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.auth.security import (
    create_access_token,
    get_password_hash,
    normalize_email,
    verify_password_async,
)
from app.core.audit_logger import log_security_event
from app.core.config import settings
from app.core.credential_crypto import encrypt_credential
from app.core.rate_limiter import (
    auth_account_action_limiter,
    auth_account_login_limiter,
    auth_forgot_password_limiter,
    auth_login_limiter,
    auth_register_limiter,
    auth_resend_verification_limiter,
    auth_reset_password_limiter,
    auth_verify_limiter,
    compute_account_rate_limit_key,
    extract_client_ip,
    oauth_confirm_limiter,
)
from app.db.database import get_db
from app.models.oauth import OAuthLinkChallenge
from app.models.user import User
from app.schemas.token import Token
from app.schemas.user import (
    ChangePasswordRequest,
    EmailActionRequest,
    ResetPasswordRequest,
    UserCreate,
    UserRegisterResponse,
    UserResponse,
    UserUpdateRequest,
    VerifyEmailRequest,
)
from app.services.email_service import (
    generate_one_time_token,
    hash_one_time_token,
    send_password_reset_email,
    send_verification_email,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

VERIFICATION_TOKEN_TTL_HOURS = 24
RESET_TOKEN_TTL_HOURS = 1
REMEMBER_ME_TOKEN_MINUTES = 10080  # 7 days max


def _request_context(request: Request) -> tuple[str, Optional[str]]:
    client_ip = extract_client_ip(request)
    req_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
    return client_ip, req_id


async def _find_user_by_email(db: AsyncSession, email: str) -> Optional[User]:
    normalized = normalize_email(email)
    stmt = select(User).where(User.email == normalized)
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None:
        stmt_ci = select(User).where(func.lower(User.email) == normalized)
        user = (await db.execute(stmt_ci)).scalars().first()
    return user


def _set_auth_cookies(response: Response, jwt_token: str, max_age_seconds: int) -> None:
    is_secure = settings.ENVIRONMENT != "development"
    csrf_token = secrets.token_urlsafe(32)
    response.set_cookie(
        key="access_token",
        value=jwt_token,
        httponly=True,
        secure=is_secure,
        samesite="lax",
        max_age=max_age_seconds,
        path="/",
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf_token,
        httponly=False,
        secure=is_secure,
        samesite="lax",
        max_age=max_age_seconds,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    is_secure = settings.ENVIRONMENT != "development"
    response.delete_cookie(
        key="access_token",
        httponly=True,
        secure=is_secure,
        samesite="lax",
        path="/",
    )
    response.delete_cookie(
        key="csrf_token",
        httponly=False,
        secure=is_secure,
        samesite="lax",
        path="/",
    )


def _oauth_login_error_redirect(error_code: str) -> RedirectResponse:
    frontend_base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    redirect = RedirectResponse(
        url=f"{frontend_base}/login?error={quote_plus(error_code)}",
        status_code=status.HTTP_302_FOUND,
    )
    redirect.delete_cookie("github_oauth_state", path="/")
    return redirect


@router.post("/register", response_model=UserRegisterResponse, status_code=status.HTTP_201_CREATED)
async def register(request: Request, user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    client_ip, req_id = _request_context(request)
    await auth_register_limiter.check_async(client_ip, db=db)

    normalized_email = normalize_email(str(user_in.email))
    existing_user = await _find_user_by_email(db, normalized_email)
    if existing_user:
        await log_security_event(
            event_type="auth.register.failure",
            outcome="failure",
            actor_id=compute_account_rate_limit_key(normalized_email)[:16],
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            reason="Email already registered",
            db=db,
        )
        raise HTTPException(status_code=400, detail="Email already registered")

    hashed_password = get_password_hash(user_in.password)
    auto_verify = (
        settings.ENVIRONMENT.lower() == "development"
        and settings.DEV_AUTO_VERIFY_USERS is True
    )

    raw_verification_token: Optional[str] = None
    verification_token_hash: Optional[str] = None
    verification_expires_at: Optional[datetime] = None

    if not auto_verify:
        raw_verification_token, verification_token_hash = generate_one_time_token()
        verification_expires_at = datetime.now(timezone.utc) + timedelta(hours=VERIFICATION_TOKEN_TTL_HOURS)

    new_user = User(
        email=normalized_email,
        name=user_in.name,
        password_hash=hashed_password,
        is_superuser=False,
        is_verified=auto_verify,
        auth_provider="local",
        verification_token_hash=verification_token_hash,
        verification_token_expires_at=verification_expires_at,
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    await log_security_event(
        event_type="auth.register.success",
        outcome="success",
        actor_id=str(new_user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(new_user.id),
        metadata={"email": new_user.email, "auto_verified": auto_verify},
        db=db,
    )

    if not auto_verify and raw_verification_token:
        await send_verification_email(new_user.email, raw_verification_token, name=new_user.name)

    user_payload = UserResponse.model_validate(new_user).model_dump()
    message = (
        "Registration successful. Your account is verified and ready to sign in."
        if new_user.is_verified
        else "Registration successful. Please check your email to verify your account before signing in."
    )
    return {
        **user_payload,
        "verification_required": not new_user.is_verified,
        "message": message,
    }


@router.post("/verify-email")
async def verify_email(
    request: Request,
    payload: VerifyEmailRequest,
    db: AsyncSession = Depends(get_db),
):
    client_ip, req_id = _request_context(request)
    await auth_verify_limiter.check_async(client_ip, db=db)

    token_hash = hash_one_time_token(payload.token)
    stmt = select(User).where(User.verification_token_hash == token_hash).with_for_update()
    user = (await db.execute(stmt)).scalar_one_or_none()

    now = datetime.now(timezone.utc)
    if not user or not user.verification_token_expires_at or user.verification_token_expires_at < now:
        if user and user.verification_token_expires_at and user.verification_token_expires_at < now:
            user.verification_token_hash = None
            user.verification_token_expires_at = None
            await db.commit()
        await log_security_event(
            event_type="auth.verify_email.failure",
            outcome="failure",
            actor_id=str(user.id) if user else None,
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            reason="Invalid or expired verification token",
            db=db,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    user.is_verified = True
    user.verification_token_hash = None
    user.verification_token_expires_at = None
    await db.commit()

    await log_security_event(
        event_type="auth.verify_email.success",
        outcome="success",
        actor_id=str(user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(user.id),
        db=db,
    )
    return {"message": "Email verified successfully. You can now sign in.", "verified": True}


@router.post("/resend-verification")
async def resend_verification(
    request: Request,
    payload: EmailActionRequest,
    db: AsyncSession = Depends(get_db),
):
    client_ip, req_id = _request_context(request)
    await auth_resend_verification_limiter.check_async(client_ip, db=db)

    normalized_email = normalize_email(str(payload.email))
    account_key = compute_account_rate_limit_key(normalized_email)
    await auth_account_action_limiter.check_async(account_key, db=db)

    user = await _find_user_by_email(db, normalized_email)
    if user and not user.is_verified:
        raw_token, token_hash = generate_one_time_token()
        user.verification_token_hash = token_hash
        user.verification_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=VERIFICATION_TOKEN_TTL_HOURS)
        await db.commit()
        await send_verification_email(user.email, raw_token, name=user.name)
        await log_security_event(
            event_type="auth.resend_verification",
            outcome="success",
            actor_id=str(user.id),
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            resource_id=str(user.id),
            db=db,
        )

    return {"message": "If an unverified account exists for that email, a verification link has been sent."}


@router.post("/forgot-password")
async def forgot_password(
    request: Request,
    payload: EmailActionRequest,
    db: AsyncSession = Depends(get_db),
):
    client_ip, req_id = _request_context(request)
    await auth_forgot_password_limiter.check_async(client_ip, db=db)

    normalized_email = normalize_email(str(payload.email))
    account_key = compute_account_rate_limit_key(normalized_email)
    await auth_account_action_limiter.check_async(account_key, db=db)

    user = await _find_user_by_email(db, normalized_email)
    if user:
        raw_token, token_hash = generate_one_time_token()
        user.reset_token_hash = token_hash
        user.reset_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=RESET_TOKEN_TTL_HOURS)
        await db.commit()
        await send_password_reset_email(user.email, raw_token, name=user.name)
        await log_security_event(
            event_type="auth.forgot_password",
            outcome="success",
            actor_id=str(user.id),
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            resource_id=str(user.id),
            db=db,
        )

    return {"message": "If an account exists for that email, a password reset link has been sent."}


@router.post("/reset-password")
async def reset_password(
    request: Request,
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    client_ip, req_id = _request_context(request)
    await auth_reset_password_limiter.check_async(client_ip, db=db)

    token_hash = hash_one_time_token(payload.token)
    stmt = select(User).where(User.reset_token_hash == token_hash).with_for_update()
    user = (await db.execute(stmt)).scalar_one_or_none()

    now = datetime.now(timezone.utc)
    if not user or not user.reset_token_expires_at or user.reset_token_expires_at < now:
        if user and user.reset_token_expires_at and user.reset_token_expires_at < now:
            user.reset_token_hash = None
            user.reset_token_expires_at = None
            await db.commit()
        await log_security_event(
            event_type="auth.reset_password.failure",
            outcome="failure",
            actor_id=str(user.id) if user else None,
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            reason="Invalid or expired password reset token",
            db=db,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user.password_hash = get_password_hash(payload.new_password)
    user.reset_token_hash = None
    user.reset_token_expires_at = None
    await db.commit()

    await log_security_event(
        event_type="auth.reset_password.success",
        outcome="success",
        actor_id=str(user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(user.id),
        db=db,
    )
    return {"message": "Password has been reset successfully. You can now sign in."}


@router.post("/login", response_model=Token)
async def login(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    remember_me: bool = Form(False),
    db: AsyncSession = Depends(get_db),
):
    client_ip, req_id = _request_context(request)
    normalized_username = normalize_email(form_data.username)

    # 1. Enforce IP-level distributed rate limit (10 attempts / 10 min)
    await auth_login_limiter.check_async(client_ip, db=db)

    # 2. Enforce Account-level distributed rate limit via keyed HMAC of normalized username (5 attempts / 10 min)
    account_key = compute_account_rate_limit_key(normalized_username)
    await auth_account_login_limiter.check_async(account_key, db=db)

    user = await _find_user_by_email(db, normalized_username)

    is_valid_pw = False
    if user:
        is_valid_pw = await verify_password_async(form_data.password, user.password_hash)
    else:
        # Dummy verification to balance execution time and mitigate user enumeration timing attacks
        dummy_hash = "$2b$12$e80MvQk2o0r9eK7v0k2o0e80MvQk2o0r9eK7v0k2o0e80MvQk2o0."
        await verify_password_async(form_data.password, dummy_hash)

    if not user or not is_valid_pw:
        await asyncio.sleep(0.1)  # Progressive delay
        await log_security_event(
            event_type="auth.login.failure",
            outcome="failure",
            actor_id=account_key[:16],
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            reason="Incorrect email or password",
            db=db,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_verified:
        await log_security_event(
            event_type="auth.login.failure",
            outcome="failure",
            actor_id=str(user.id),
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            resource_id=str(user.id),
            reason="Unverified user account",
            db=db,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is not verified. Please check your email to verify your account.",
        )

    await log_security_event(
        event_type="auth.login.success",
        outcome="success",
        actor_id=str(user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(user.id),
        metadata={"email": user.email, "is_superuser": user.is_superuser, "remember_me": remember_me},
        db=db,
    )

    expire_minutes = (
        min(max(settings.ACCESS_TOKEN_EXPIRE_MINUTES, REMEMBER_ME_TOKEN_MINUTES), REMEMBER_ME_TOKEN_MINUTES)
        if remember_me
        else settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    access_token_expires = timedelta(minutes=expire_minutes)
    access_token = create_access_token(
        data={"sub": normalize_email(user.email)}, expires_delta=access_token_expires
    )
    _set_auth_cookies(response, access_token, expire_minutes * 60)
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=UserResponse)
async def read_users_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_user_me(
    request: Request,
    payload: UserUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    client_ip, req_id = _request_context(request)
    if "name" in payload.model_fields_set:
        current_user.name = payload.name
    await db.commit()
    await db.refresh(current_user)

    await log_security_event(
        event_type="auth.profile.update",
        outcome="success",
        actor_id=str(current_user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(current_user.id),
        db=db,
    )
    return current_user


@router.post("/change-password")
async def change_password(
    request: Request,
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    client_ip, req_id = _request_context(request)
    if current_user.auth_provider != "local":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password change is only available for accounts configured with local password authentication.",
        )

    is_valid = await verify_password_async(payload.current_password, current_user.password_hash)
    if not is_valid:
        await log_security_event(
            event_type="auth.change_password.failure",
            outcome="failure",
            actor_id=str(current_user.id),
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            resource_id=str(current_user.id),
            reason="Incorrect current password",
            db=db,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    current_user.password_hash = get_password_hash(payload.new_password)
    await db.commit()

    await log_security_event(
        event_type="auth.change_password.success",
        outcome="success",
        actor_id=str(current_user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(current_user.id),
        db=db,
    )
    return {"message": "Password updated successfully."}


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user_me(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await db.delete(current_user)
    await db.commit()
    _clear_auth_cookies(response)


@router.post("/logout")
async def logout(request: Request, response: Response):
    client_ip, req_id = _request_context(request)
    await log_security_event(
        event_type="auth.logout",
        outcome="success",
        actor_ip=client_ip,
        request_id=req_id,
    )
    _clear_auth_cookies(response)
    return {"message": "Logged out successfully"}


@router.get("/github/login")
async def github_login():
    if not settings.GITHUB_CLIENT_ID:
        raise HTTPException(status_code=500, detail="GitHub Client ID not configured")

    state = secrets.token_urlsafe(32)
    params = urlencode({
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": settings.GITHUB_REDIRECT_URI,
        "scope": "user:email",
        "state": state,
    })
    github_auth_url = f"https://github.com/login/oauth/authorize?{params}"

    redirect = RedirectResponse(url=github_auth_url)
    redirect.set_cookie(
        key="github_oauth_state",
        value=state,
        httponly=True,
        max_age=600,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        path="/",
    )
    return redirect


@router.get("/github/callback")
async def github_callback(
    request: Request,
    db: AsyncSession = Depends(get_db),
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
):
    if error:
        return _oauth_login_error_redirect(error)

    oauth_state = request.cookies.get("github_oauth_state")
    if not oauth_state or not state:
        raise HTTPException(status_code=400, detail="Missing OAuth state")

    if not secrets.compare_digest(oauth_state, state):
        raise HTTPException(status_code=400, detail="Invalid state parameter")

    if not code or not code.strip():
        return _oauth_login_error_redirect("missing_code")

    if not settings.GITHUB_CLIENT_ID or not settings.GITHUB_CLIENT_SECRET:
        raise HTTPException(status_code=500, detail="GitHub OAuth not configured")

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            # Get access token
            token_res = await client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": settings.GITHUB_CLIENT_ID,
                    "client_secret": settings.GITHUB_CLIENT_SECRET,
                    "code": code,
                    "redirect_uri": settings.GITHUB_REDIRECT_URI,
                },
            )
            token_data = token_res.json()
            access_token = token_data.get("access_token")

            if not access_token:
                raise HTTPException(status_code=400, detail="Could not authenticate with GitHub")

            # Get user email
            email_res = await client.get(
                "https://api.github.com/user/emails",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
            )

            if email_res.status_code != 200:
                raise HTTPException(status_code=400, detail="Failed to fetch GitHub emails")

            emails = email_res.json()
            primary_email = None
            for email_obj in emails:
                if email_obj.get("primary") and email_obj.get("verified"):
                    primary_email = email_obj.get("email")
                    break

            if not primary_email:
                for email_obj in emails:
                    if email_obj.get("verified"):
                        primary_email = email_obj.get("email")
                        break

            if not primary_email:
                raise HTTPException(status_code=400, detail="No verified email found on GitHub account")

            primary_email = normalize_email(primary_email)

            # Get GitHub user profile for immutable account ID
            user_res = await client.get(
                "https://api.github.com/user",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
            )
            if user_res.status_code != 200:
                raise HTTPException(status_code=400, detail="Failed to fetch GitHub profile")

            github_user_data = user_res.json()
            raw_gh_id = github_user_data.get("id")
            if raw_gh_id is None:
                raise HTTPException(status_code=400, detail="Invalid GitHub account ID")
            github_user_id = str(raw_gh_id)
    except httpx.RequestError as exc:
        logger.error("Network error during GitHub OAuth callback: %s", type(exc).__name__)
        return _oauth_login_error_redirect("github_network_error")

    # 1. Check if user is already linked by immutable GitHub ID
    stmt_oauth = select(User).where(User.github_user_id == github_user_id)
    user = (await db.execute(stmt_oauth)).scalar_one_or_none()

    if user:
        user.github_access_token = encrypt_credential(access_token)
        await db.commit()
        await db.refresh(user)
    else:
        # 2. Check if a local account exists with the same email
        user_by_email = await _find_user_by_email(db, primary_email)

        if user_by_email:
            # Reject automatic account linking to prevent account takeover (AUTH-01).
            challenge_id = secrets.token_urlsafe(32)
            session_id = secrets.token_urlsafe(32)
            now = datetime.now(timezone.utc)
            challenge = OAuthLinkChallenge(
                id=challenge_id,
                email=normalize_email(user_by_email.email),
                github_user_id=github_user_id,
                encrypted_access_token=encrypt_credential(access_token),
                session_id=session_id,
                created_at=now,
                expires_at=now + timedelta(minutes=10),
                failed_attempts=0,
            )
            db.add(challenge)
            await db.commit()

            link_redirect = RedirectResponse(
                url=f"{settings.FRONTEND_URL.rstrip('/')}/auth/link-account",
                status_code=status.HTTP_302_FOUND,
            )
            link_redirect.set_cookie(
                key="oauth_link_session",
                value=session_id,
                httponly=True,
                secure=settings.ENVIRONMENT != "development",
                samesite="lax",
                max_age=600,
                path="/",
            )
            link_redirect.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            link_redirect.headers["Referrer-Policy"] = "no-referrer"
            link_redirect.delete_cookie("github_oauth_state", path="/")
            return link_redirect
        else:
            # 3. New user signup via GitHub OAuth
            hashed_password = get_password_hash(secrets.token_urlsafe(32))
            gh_display_name = (github_user_data.get("name") or github_user_data.get("login") or "").strip()
            user = User(
                email=primary_email,
                name=gh_display_name[:120] if gh_display_name else None,
                password_hash=hashed_password,
                auth_provider="github",
                github_user_id=github_user_id,
                github_access_token=encrypt_credential(access_token),
                is_verified=True,
                is_superuser=False,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    jwt_token = create_access_token(
        data={"sub": normalize_email(user.email)}, expires_delta=access_token_expires
    )

    frontend_redirect = RedirectResponse(
        url=f"{settings.FRONTEND_URL.rstrip('/')}/dashboard",
        status_code=status.HTTP_302_FOUND,
    )
    _set_auth_cookies(frontend_redirect, jwt_token, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    frontend_redirect.delete_cookie("github_oauth_state", path="/")

    return frontend_redirect


class ConfirmLinkRequest(BaseModel):
    password: str
    challenge_token: Optional[str] = None


@router.get("/challenge-status")
async def get_challenge_status(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    session_id = request.cookies.get("oauth_link_session")
    if not session_id:
        raise HTTPException(status_code=401, detail="No active account-link challenge session")
    stmt = select(OAuthLinkChallenge).where(
        OAuthLinkChallenge.session_id == session_id,
        OAuthLinkChallenge.consumed_at.is_(None),
    )
    challenge = (await db.execute(stmt)).scalar_one_or_none()
    if not challenge or challenge.expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Challenge session expired or not found")
    return {"status": "pending", "email": challenge.email}


@router.post("/confirm-link", response_model=Token)
async def confirm_account_link(
    request: Request,
    payload: ConfirmLinkRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """
    Explicitly confirms account linking between a GitHub identity and an existing local account.
    Requires proof of password ownership for the local account (neutralizing AUTH-01).
    Enforces server-side challenge verification, single-use atomic consumption (DL-02),
    and sliding-window rate limiting (DL-03).
    """
    client_ip, req_id = _request_context(request)
    await oauth_confirm_limiter.check_async(client_ip, db=db)

    session_id = request.cookies.get("oauth_link_session")
    challenge: Optional[OAuthLinkChallenge] = None
    email: Optional[str] = None
    github_user_id: Optional[str] = None
    encrypted_token: Optional[str] = None

    if session_id:
        stmt = select(OAuthLinkChallenge).where(OAuthLinkChallenge.session_id == session_id).with_for_update()
        challenge = (await db.execute(stmt)).scalar_one_or_none()

    if not challenge and payload.challenge_token:
        stmt = select(OAuthLinkChallenge).where(OAuthLinkChallenge.id == payload.challenge_token).with_for_update()
        challenge = (await db.execute(stmt)).scalar_one_or_none()

    if challenge:
        now = datetime.now(timezone.utc)
        if challenge.consumed_at is not None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Challenge token has already been consumed")
        if challenge.expires_at < now:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Expired challenge token")

        if challenge.failed_attempts >= 5:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed linking attempts. Challenge invalidated for security.",
            )

        email = challenge.email
        github_user_id = challenge.github_user_id
        encrypted_token = challenge.encrypted_access_token
    elif payload.challenge_token:
        from jose import JWTError, jwt
        try:
            data = jwt.decode(payload.challenge_token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
            if data.get("type") != "oauth_link_challenge":
                raise HTTPException(status_code=400, detail="Invalid challenge token type")
            email = data.get("sub")
            github_user_id = data.get("github_user_id")
            encrypted_token = data.get("access_token")
        except JWTError:
            raise HTTPException(status_code=401, detail="Expired or invalid challenge token")
    else:
        raise HTTPException(status_code=401, detail="No active challenge token or session")

    user = await _find_user_by_email(db, email) if email else None
    if not user:
        raise HTTPException(status_code=404, detail="User account not found")

    if not await verify_password_async(payload.password, user.password_hash):
        if challenge:
            challenge.failed_attempts += 1
            await db.commit()
        await log_security_event(
            event_type="auth.oauth.link_failure",
            outcome="failure",
            actor_id=str(user.id),
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="oauth_link_challenge",
            reason="Invalid password for account linking",
            db=db,
        )
        raise HTTPException(status_code=401, detail="Invalid password for account linking")

    # Reject identity collision: check if this github_user_id is already linked to another account
    collision_stmt = select(User).where(User.github_user_id == github_user_id, User.id != user.id)
    collision = (await db.execute(collision_stmt)).scalar_one_or_none()
    if collision:
        await log_security_event(
            event_type="auth.oauth.link_failure",
            outcome="failure",
            actor_id=str(user.id),
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            reason="Identity collision: GitHub account already linked",
            db=db,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This GitHub account is already linked to another user profile.",
        )

    # Legitimate verified linking
    user.github_user_id = github_user_id
    user.github_access_token = encrypted_token
    if challenge:
        challenge.consumed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(user)

    await log_security_event(
        event_type="auth.oauth.link_success",
        outcome="success",
        actor_id=str(user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(user.id),
        metadata={"email": user.email, "github_user_id": github_user_id},
        db=db,
    )

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    session_token = create_access_token(
        data={"sub": normalize_email(user.email)}, expires_delta=access_token_expires
    )
    _set_auth_cookies(response, session_token, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    response.delete_cookie("oauth_link_session", path="/")
    return {"access_token": session_token, "token_type": "bearer"}


class GithubTokenUpdateRequest(BaseModel):
    token: Optional[str] = None


@router.get("/github-token")
async def get_github_token_status(current_user: User = Depends(get_current_user)):
    """Returns whether the current user has a personal GitHub token configured (never returns the secret)."""
    configured = current_user.has_github_token
    return {"configured": configured, "has_token": configured}


@router.post("/github-token")
async def update_github_token(
    request: GithubTokenUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Sets or clears the user's personal GitHub access token for read-only PR analysis.
    The token is stored encrypted server-side and never returned in responses or logs.
    """
    current_user.github_access_token = (
        encrypt_credential(request.token.strip())
        if request.token and request.token.strip()
        else None
    )
    await db.commit()
    configured = current_user.has_github_token
    return {
        "message": "GitHub access token updated successfully",
        "has_token": configured,
        "configured": configured,
    }


@router.delete("/github-token")
async def delete_github_token(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Clears the user's stored personal GitHub access token."""
    client_ip, req_id = _request_context(request)
    current_user.github_access_token = None
    await db.commit()

    await log_security_event(
        event_type="auth.github_token.deleted",
        outcome="success",
        actor_id=str(current_user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(current_user.id),
        db=db,
    )
    return {
        "message": "GitHub access token cleared successfully",
        "configured": False,
        "has_token": False,
    }
