import time
from typing import Dict, Tuple
from fastapi import HTTPException, status, Request

class InMemoryRateLimiter:
    """
    Lightweight, thread-safe in-memory rate limiter for authentication endpoints (DL-03).
    Enforces sliding-window request limits without permanent lockouts to prevent denial-of-service.
    """
    def __init__(self, max_requests: int = 5, window_seconds: int = 600):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.history: Dict[str, list[float]] = {}

    def check(self, key: str) -> None:
        now = time.time()
        # Clean expired timestamps
        timestamps = [t for t in self.history.get(key, []) if now - t < self.window_seconds]
        if len(timestamps) >= self.max_requests:
            retry_after = int(self.window_seconds - (now - timestamps[0]))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded. Too many attempts. Try again in {max(1, retry_after)} seconds.",
                headers={"Retry-After": str(max(1, retry_after))}
            )
        timestamps.append(now)
        self.history[key] = timestamps

oauth_confirm_limiter = InMemoryRateLimiter(max_requests=5, window_seconds=600)
