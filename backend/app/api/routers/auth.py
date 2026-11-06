import asyncio
from typing import Optional
from pydantic import BaseModel
from datetime import timedelta, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from fastapi.responses import RedirectResponse
import httpx
import secrets
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.database import get_db
from app.models.user import User
from app.models.oauth import OAuthLinkChallenge
from app.schemas.user import UserCreate, UserResponse
from app.schemas.token import Token
from app.auth.security import verify_password, verify_password_async, get_password_hash, create_access_token
from app.core.config import settings
from app.api.dependencies import get_current_user
from app.core.credential_crypto import encrypt_credential
from app.core.rate_limiter import (
    oauth_confirm_limiter,
    auth_login_limiter,
    auth_account_login_limiter,
    auth_register_limiter,
    compute_account_rate_limit_key,
    extract_client_ip,
)
from app.core.audit_logger import log_security_event

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(request: Request, user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    client_ip = extract_client_ip(request)
    req_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
    await auth_register_limiter.check_async(client_ip, db=db)

    # Check if user exists
    stmt = select(User).where(User.email == user_in.email)
    result = await db.execute(stmt)
    if result.scalar_one_or_none():
        await log_security_event(
            event_type="auth.register.failure",
            outcome="failure",
            actor_id=user_in.email,
            actor_ip=client_ip,
            request_id=req_id,
            resource_type="user",
            reason="Email already registered",
            db=db,
        )
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed_password = get_password_hash(user_in.password)
    new_user = User(email=user_in.email, password_hash=hashed_password, is_verified=False)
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
        metadata={"email": new_user.email},
        db=db,
    )
    return new_user

@router.post("/login", response_model=Token)
async def login(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db)
):
    client_ip = extract_client_ip(request)
    req_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
    
    # 1. Enforce IP-level distributed rate limit (10 attempts / 10 min)
    await auth_login_limiter.check_async(client_ip, db=db)

    # 2. Enforce Account-level distributed rate limit via keyed HMAC of normalized username (5 attempts / 10 min)
    # Raw username or email is never stored in rate_limit_events or logs
    account_key = compute_account_rate_limit_key(form_data.username)
    await auth_account_login_limiter.check_async(account_key, db=db)

    stmt = select(User).where(User.email == form_data.username)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    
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
            detail="Account is not verified. Please check your email to verify your account."
        )

    await log_security_event(
        event_type="auth.login.success",
        outcome="success",
        actor_id=str(user.id),
        actor_ip=client_ip,
        request_id=req_id,
        resource_type="user",
        resource_id=str(user.id),
        metadata={"email": user.email, "is_superuser": user.is_superuser},
        db=db,
    )
    
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.email}, expires_delta=access_token_expires
    )
    csrf_token = secrets.token_urlsafe(32)
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/"
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf_token,
        httponly=False,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/"
    )
    return {"access_token": access_token, "token_type": "bearer"}

@router.get("/me", response_model=UserResponse)
async def read_users_me(current_user: User = Depends(get_current_user)):
    return current_user

@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user_me(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await db.delete(current_user)
    await db.commit()

@router.post("/logout")
async def logout(request: Request, response: Response):
    client_ip = extract_client_ip(request)
    req_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
    await log_security_event(
        event_type="auth.logout",
        outcome="success",
        actor_ip=client_ip,
        request_id=req_id,
    )
    response.delete_cookie(
        key="access_token",
        httponly=True,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        path="/"
    )
    response.delete_cookie(
        key="csrf_token",
        httponly=False,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        path="/"
    )
    return {"message": "Logged out successfully"}

@router.get("/github/login")
async def github_login(response: Response):
    if not settings.GITHUB_CLIENT_ID:
        raise HTTPException(status_code=500, detail="GitHub Client ID not configured")
        
    state = secrets.token_urlsafe(32)
    
    github_auth_url = (
        f"https://github.com/login/oauth/authorize"
        f"?client_id={settings.GITHUB_CLIENT_ID}"
        f"&redirect_uri={settings.GITHUB_REDIRECT_URI}"
        f"&scope=user:email"
        f"&state={state}"
    )
    
    redirect = RedirectResponse(url=github_auth_url)
    redirect.set_cookie(
        key="github_oauth_state",
        value=state,
        httponly=True,
        max_age=600,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        path="/"
    )
    return redirect

@router.get("/github/callback")
async def github_callback(request: Request, db: AsyncSession = Depends(get_db), code: str = None, state: str = None, error: str = None):
    if error:
        raise HTTPException(status_code=400, detail=f"GitHub OAuth error: {error}")
        
    oauth_state = request.cookies.get("github_oauth_state")
    if not oauth_state or not state:
        raise HTTPException(status_code=400, detail="Missing OAuth state")
        
    if not secrets.compare_digest(oauth_state, state):
        raise HTTPException(status_code=400, detail="Invalid state parameter")
        
    if not settings.GITHUB_CLIENT_ID or not settings.GITHUB_CLIENT_SECRET:
        raise HTTPException(status_code=500, detail="GitHub OAuth not configured")
        
    async with httpx.AsyncClient() as client:
        # Get access token
        token_res = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "code": code,
                "redirect_uri": settings.GITHUB_REDIRECT_URI,
            }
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
            }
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

        # Get GitHub user profile for immutable account ID
        user_res = await client.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github.v3+json",
            }
        )
        if user_res.status_code != 200:
            raise HTTPException(status_code=400, detail="Failed to fetch GitHub profile")
        
        github_user_data = user_res.json()
        github_user_id = str(github_user_data.get("id"))
        if not github_user_id:
            raise HTTPException(status_code=400, detail="Invalid GitHub account ID")
            
    # 1. Check if user is already linked by immutable GitHub ID
    stmt_oauth = select(User).where(User.github_user_id == github_user_id)
    result_oauth = await db.execute(stmt_oauth)
    user = result_oauth.scalar_one_or_none()
    
    if user:
        # Legitimate established OAuth user
        user.github_access_token = encrypt_credential(access_token)
        await db.commit()
        await db.refresh(user)
    else:
        # 2. Check if a local account exists with the same email
        stmt_email = select(User).where(User.email == primary_email)
        result_email = await db.execute(stmt_email)
        user_by_email = result_email.scalar_one_or_none()
        
        if user_by_email:
            # Existing local account found with matching email!
            # Reject automatic account linking to prevent account takeover (AUTH-01).
            # Server-side challenge storage with opaque session cookie (DL-02).
            challenge_id = secrets.token_urlsafe(32)
            session_id = secrets.token_urlsafe(32)
            now = datetime.now(timezone.utc)
            challenge = OAuthLinkChallenge(
                id=challenge_id,
                email=user_by_email.email,
                github_user_id=github_user_id,
                encrypted_access_token=encrypt_credential(access_token),
                session_id=session_id,
                created_at=now,
                expires_at=now + timedelta(minutes=10),
                failed_attempts=0
            )
            db.add(challenge)
            await db.commit()

            link_redirect = RedirectResponse(
                url=f"{settings.FRONTEND_URL}/auth/link-account",
                status_code=status.HTTP_302_FOUND
            )
            link_redirect.set_cookie(
                key="oauth_link_session",
                value=session_id,
                httponly=True,
                secure=settings.ENVIRONMENT != "development",
                samesite="lax",
                max_age=600,
                path="/"
            )
            link_redirect.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            link_redirect.headers["Referrer-Policy"] = "no-referrer"
            link_redirect.delete_cookie("github_oauth_state", path="/")
            return link_redirect
        else:
            # 3. New user signup via GitHub OAuth
            hashed_password = get_password_hash(secrets.token_urlsafe(32))
            user = User(
                email=primary_email,
                password_hash=hashed_password,
                auth_provider="github",
                github_user_id=github_user_id,
                github_access_token=encrypt_credential(access_token),
                is_verified=True,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
        
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    jwt_token = create_access_token(
        data={"sub": user.email}, expires_delta=access_token_expires
    )
    
    frontend_redirect = RedirectResponse(url=f"{settings.FRONTEND_URL}/dashboard")
    frontend_redirect.set_cookie(
        key="access_token",
        value=jwt_token,
        httponly=True,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    )
    frontend_redirect.delete_cookie("github_oauth_state", path="/")
    
    return frontend_redirect


class ConfirmLinkRequest(BaseModel):
    password: str
    challenge_token: Optional[str] = None


@router.get("/challenge-status")
async def get_challenge_status(
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    session_id = request.cookies.get("oauth_link_session")
    if not session_id:
        raise HTTPException(status_code=401, detail="No active account-link challenge session")
    stmt = select(OAuthLinkChallenge).where(
        OAuthLinkChallenge.session_id == session_id,
        OAuthLinkChallenge.consumed_at.is_(None)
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
    db: AsyncSession = Depends(get_db)
):
    """
    Explicitly confirms account linking between a GitHub identity and an existing local account.
    Requires proof of password ownership for the local account (neutralizing AUTH-01).
    Enforces server-side challenge verification, single-use atomic consumption (DL-02),
    and sliding-window rate limiting (DL-03).
    """
    # DL-03: Distributed Rate limiting per IP
    client_ip = extract_client_ip(request)
    req_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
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
        # Check by database challenge id first
        stmt = select(OAuthLinkChallenge).where(OAuthLinkChallenge.id == payload.challenge_token).with_for_update()
        challenge = (await db.execute(stmt)).scalar_one_or_none()

    if challenge:
        now = datetime.now(timezone.utc)
        if challenge.consumed_at is not None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Challenge token has already been consumed")
        if challenge.expires_at < now:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Expired challenge token")
        
        # Enforce maximum attempt limit on challenge
        challenge.failed_attempts += 1
        if challenge.failed_attempts > 5:
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed linking attempts. Challenge invalidated for security."
            )
        await db.commit()

        email = challenge.email
        github_user_id = challenge.github_user_id
        encrypted_token = challenge.encrypted_access_token
    elif payload.challenge_token:
        # Fallback to HMAC challenge token decoding for backwards compatibility
        from jose import jwt, JWTError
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

    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User account not found")

    if not verify_password(payload.password, user.password_hash):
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
            detail="This GitHub account is already linked to another user profile."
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
        data={"sub": user.email}, expires_delta=access_token_expires
    )
    response.set_cookie(
        key="access_token",
        value=session_token,
        httponly=True,
        secure=settings.ENVIRONMENT != "development",
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    )
    response.delete_cookie("oauth_link_session", path="/")
    return {"access_token": session_token, "token_type": "bearer"}


class GithubTokenUpdateRequest(BaseModel):
    token: Optional[str] = None


@router.post("/github-token")
async def update_github_token(
    request: GithubTokenUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Sets or clears the user's personal GitHub access token for read-only PR analysis.
    The token is stored encrypted server-side and never returned in responses or logs.
    """
    current_user.github_access_token = encrypt_credential(request.token.strip()) if request.token and request.token.strip() else None
    await db.commit()
    return {
        "message": "GitHub access token updated successfully",
        "has_token": bool(current_user.github_access_token)
    }

