from typing import Optional
from pydantic import BaseModel
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from fastapi.responses import RedirectResponse
import httpx
import secrets
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.database import get_db
from app.models.user import User
from app.schemas.user import UserCreate, UserResponse
from app.schemas.token import Token
from app.auth.security import verify_password, get_password_hash, create_access_token
from app.core.config import settings
from app.api.dependencies import get_current_user
from app.core.credential_crypto import encrypt_credential

router = APIRouter(prefix="/auth", tags=["auth"])

@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    # Check if user exists
    stmt = select(User).where(User.email == user_in.email)
    result = await db.execute(stmt)
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed_password = get_password_hash(user_in.password)
    new_user = User(email=user_in.email, password_hash=hashed_password)
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    return new_user

@router.post("/login", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
    stmt = select(User).where(User.email == form_data.username)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.email}, expires_delta=access_token_expires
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
async def logout(response: Response):
    response.delete_cookie(
        key="access_token",
        httponly=True,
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
            # Issue signed intermediate linking challenge token requiring password verification.
            challenge_payload = {
                "sub": user_by_email.email,
                "github_user_id": github_user_id,
                "access_token": encrypt_credential(access_token),
                "type": "oauth_link_challenge",
            }
            challenge_token = create_access_token(
                data=challenge_payload,
                expires_delta=timedelta(minutes=10)
            )
            
            link_redirect = RedirectResponse(
                url=f"{settings.FRONTEND_URL}/auth/link-account?challenge={challenge_token}",
                status_code=status.HTTP_302_FOUND
            )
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
    challenge_token: str
    password: str


@router.post("/confirm-link", response_model=Token)
async def confirm_account_link(
    payload: ConfirmLinkRequest,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    """
    Explicitly confirms account linking between a GitHub identity and an existing local account.
    Requires proof of password ownership for the local account (neutralizing AUTH-01).
    """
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

    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User account not found")

    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid password for account linking")

    # Reject identity collision: check if this github_user_id is already linked to another account
    collision_stmt = select(User).where(User.github_user_id == github_user_id, User.id != user.id)
    collision = (await db.execute(collision_stmt)).scalar_one_or_none()
    if collision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This GitHub account is already linked to another user profile."
        )

    # Legitimate verified linking
    user.github_user_id = github_user_id
    user.github_access_token = encrypted_token
    await db.commit()
    await db.refresh(user)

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

