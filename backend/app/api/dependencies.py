import secrets
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.db.database import get_db, set_tenant_context
from app.core.config import settings
from app.auth.security import normalize_email
from app.schemas.token import TokenData
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)

async def get_current_user(request: Request, token: str = Depends(oauth2_scheme), db: AsyncSession = Depends(get_db)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    is_cookie_auth = False
    if not token:
        token = request.cookies.get("access_token")
        if token:
            is_cookie_auth = True
        
    if not token:
        raise credentials_exception

    # Explicit CSRF protection on state-changing cookie-authenticated requests
    if is_cookie_auth and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        # 1. Require Origin header and validate against explicit allowlist
        origin = request.headers.get("origin")
        if not origin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed: missing Origin header"
            )
        allowed_origins = [o.strip() for o in settings.CORS_ORIGINS.split(',') if o.strip()]
        server_origin = str(request.base_url).rstrip('/')
        if origin not in allowed_origins and origin != server_origin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed: untrusted request origin"
            )

        # 2. Require CSRF cookie
        csrf_cookie = request.cookies.get("csrf_token")
        if not csrf_cookie:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed: missing CSRF cookie"
            )

        # 3. Require matching x-csrf-token header
        csrf_header = request.headers.get("x-csrf-token")
        if not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed: missing or invalid anti-CSRF token"
            )

    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
        token_data = TokenData(email=normalize_email(email))
    except JWTError:
        raise credentials_exception

    stmt = select(User).where(User.email == token_data.email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if user is None:
        stmt_ci = select(User).where(func.lower(User.email) == token_data.email)
        user = (await db.execute(stmt_ci)).scalars().first()
    
    if user is None:
        raise credentials_exception

    # Establish transaction-local tenant context for Row Level Security (RLS)
    await set_tenant_context(db, user.id, is_superuser=getattr(user, "is_superuser", False))
    return user


async def get_current_admin_user(current_user: User = Depends(get_current_user)) -> User:
    """
    Dependency that enforces server-side administrator authorization (RBAC).
    Rejects ordinary authenticated users with HTTP 403 Forbidden.
    """
    if not getattr(current_user, "is_superuser", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The user does not have administrative privileges",
        )
    return current_user

