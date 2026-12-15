import time
import uuid
import logging
import hmac
import hashlib
from datetime import datetime, timezone, timedelta
from typing import Dict, Optional, List
from fastapi import HTTPException, status, Request
from sqlalchemy import select, delete, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.rate_limit import RateLimitEvent
from app.db.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

def extract_client_ip(request: Request) -> str:
    """
    Extracts the client IP address strictly validating trusted proxies.
    Only honors X-Forwarded-For if request.client.host is in TRUSTED_PROXIES.
    Otherwise returns request.client.host, preventing IP spoofing and rate-limit evasion.
    """
    trusted_raw = getattr(settings, "TRUSTED_PROXIES", "127.0.0.1,::1")
    trusted = {ip.strip() for ip in trusted_raw.split(",") if ip.strip()}

    peer_ip = request.client.host if request.client else "127.0.0.1"
    if peer_ip in trusted:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            # Client IP is the leftmost address in the chain
            client_ip = forwarded_for.split(",")[0].strip()
            if client_ip:
                return client_ip
    return peer_ip


def compute_account_rate_limit_key(identifier: str) -> str:
    """
    Computes a deterministic keyed HMAC-SHA256 of the normalized account identifier.
    Guarantees that raw emails or usernames are NEVER stored in rate_limit_events
    or exposed in logs, preventing account enumeration or information leakage.
    """
    normalized = identifier.strip().lower()
    secret = getattr(settings, "ACCOUNT_RATE_LIMIT_KEY", None) or settings.JWT_SECRET
    return hmac.new(secret.encode("utf-8"), normalized.encode("utf-8"), hashlib.sha256).hexdigest()


class DistributedRateLimiter:
    """
    Atomic sliding-window rate limiter backed by PostgreSQL.
    Shared across application workers, processes, and containers.
    Resilient across process restarts.
    """
    def __init__(
        self,
        max_requests: int = 5,
        window_seconds: int = 600,
        scope: str = "default",
        fail_closed: bool = True,
        max_history_keys: int = 10000,
    ):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.scope = scope
        self.fail_closed = fail_closed
        self.max_history_keys = max_history_keys
        self.history: Dict[str, list[float]] = {}  # In-memory sync fallback / test cache

    def _prune_history(self, now_ts: float) -> None:
        """Evicts expired in-memory rate-limit buckets and bounds total key count."""
        cutoff_ts = now_ts - self.window_seconds
        expired_keys = [
            k for k, ts_list in self.history.items()
            if not any(t > cutoff_ts for t in ts_list)
        ]
        for k in expired_keys:
            self.history.pop(k, None)

        while len(self.history) > self.max_history_keys:
            oldest_key = next(iter(self.history))
            self.history.pop(oldest_key, None)

    async def check_async(self, key: str, db: Optional[AsyncSession] = None) -> None:
        """
        Asynchronously checks and records rate limit event in persistent PostgreSQL store.
        Uses transaction-isolated atomic sliding-window queries.
        """
        scoped_key = f"{self.scope}:{key}"
        now = datetime.now(timezone.utc)
        now_ts = time.time()
        cutoff = now - timedelta(seconds=self.window_seconds)

        # Sync in-memory tracking for tests (bounded with TTL pruning)
        timestamps = [t for t in self.history.get(scoped_key, []) if now_ts - t < self.window_seconds]
        if not timestamps:
            self.history.pop(scoped_key, None)
        if len(timestamps) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now_ts - timestamps[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Too many attempts. Try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)}
            )

        try:
            if db is not None:
                await self._execute_db_check(db, scoped_key, now, cutoff)
                await db.commit()
            else:
                async with AsyncSessionLocal() as session:
                    async with session.begin():
                        await self._execute_db_check(session, scoped_key, now, cutoff)

            timestamps.append(now_ts)
            self.history[scoped_key] = timestamps
            if len(self.history) > 512:
                self._prune_history(now_ts)
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Distributed rate limiter database error for {scoped_key}: {e}", exc_info=True)
            if self.fail_closed:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication service temporarily unavailable due to rate limiter security policy."
                )

    async def _execute_db_check(
        self,
        session: AsyncSession,
        scoped_key: str,
        now: datetime,
        cutoff: datetime
    ) -> None:
        # Atomic lock on key hash to serialize concurrent workers on the same rate limit key.
        # Note on 32-bit advisory locks: PostgreSQL hashtext(:key) maps strings to signed 32-bit integers.
        # In the rare event of a hash collision between two distinct keys, requests temporarily serialize
        # behind the same lock (a contention factor). However, rate limiting correctness and event isolation
        # are fully preserved because the subsequent queries filter strictly by RateLimitEvent.key == scoped_key.
        # Thus, a collision never causes an unauthorized bypass or cross-tenant rate limit leakage.
        if session.bind and session.bind.dialect.name == "postgresql":
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": scoped_key}
            )

        # 1. Clean expired events for this key
        await session.execute(
            delete(RateLimitEvent).where(
                RateLimitEvent.key == scoped_key,
                RateLimitEvent.expires_at < now
            )
        )

        # 2. Count active events within window
        count_stmt = select(func.count()).select_from(RateLimitEvent).where(
            RateLimitEvent.key == scoped_key,
            RateLimitEvent.created_at >= cutoff
        )
        active_count = (await session.execute(count_stmt)).scalar() or 0

        if active_count >= self.max_requests:
            # Find earliest expiration to calculate exact Retry-After
            min_stmt = select(func.min(RateLimitEvent.expires_at)).where(
                RateLimitEvent.key == scoped_key,
                RateLimitEvent.created_at >= cutoff
            )
            earliest_expiry = (await session.execute(min_stmt)).scalar()
            retry_after = max(1, int((earliest_expiry - now).total_seconds())) if earliest_expiry else self.window_seconds

            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Too many attempts. Try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)}
            )

        # 3. Insert new rate limit event
        event = RateLimitEvent(
            id=uuid.uuid4(),
            key=scoped_key,
            created_at=now,
            expires_at=now + timedelta(seconds=self.window_seconds)
        )
        session.add(event)
        await session.flush()

    def check(self, key: str) -> None:
        """
        Synchronous rate limiter check (maintains backwards compatibility for sync callers).
        """
        scoped_key = f"{self.scope}:{key}"
        now = time.time()
        timestamps = [t for t in self.history.get(scoped_key, []) if now - t < self.window_seconds]
        if not timestamps:
            self.history.pop(scoped_key, None)
        if len(timestamps) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - timestamps[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Too many attempts. Try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)}
            )
        timestamps.append(now)
        self.history[scoped_key] = timestamps
        if len(self.history) > 512:
            self._prune_history(now)


# Distributed rate limiter singletons for production endpoints
oauth_confirm_limiter = DistributedRateLimiter(max_requests=5, window_seconds=600, scope="oauth_confirm")
auth_login_limiter = DistributedRateLimiter(max_requests=10, window_seconds=600, scope="auth_login")
auth_account_login_limiter = DistributedRateLimiter(max_requests=5, window_seconds=600, scope="auth_account_login")
auth_register_limiter = DistributedRateLimiter(max_requests=5, window_seconds=3600, scope="auth_register")
auth_verify_limiter = DistributedRateLimiter(max_requests=10, window_seconds=900, scope="auth_verify")
auth_resend_verification_limiter = DistributedRateLimiter(max_requests=5, window_seconds=3600, scope="auth_resend_verification")
auth_forgot_password_limiter = DistributedRateLimiter(max_requests=5, window_seconds=3600, scope="auth_forgot_password")
auth_reset_password_limiter = DistributedRateLimiter(max_requests=10, window_seconds=900, scope="auth_reset_password")
auth_account_action_limiter = DistributedRateLimiter(max_requests=5, window_seconds=900, scope="auth_account_action")
api_chat_limiter = DistributedRateLimiter(max_requests=60, window_seconds=60, scope="api_chat")
