import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional
from jose import jwt
import bcrypt
from app.core.config import settings

_BCRYPT_SEMAPHORE = asyncio.Semaphore(10)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    """
    Asynchronously verify a password hash in a threadpool executor with bounded concurrency.
    Protects the event loop from blocking CPU-bound bcrypt operations and limits simultaneous
    bcrypt operations to avoid CPU exhaustion under denial-of-service attempts.
    """
    loop = asyncio.get_running_loop()
    async with _BCRYPT_SEMAPHORE:
        return await loop.run_in_executor(None, verify_password, plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    return encoded_jwt
