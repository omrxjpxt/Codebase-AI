"""One shared PostgreSQL quota domain per Gemini project, across all workers."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import ceil
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select, text

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.models.provider_quota import ProviderQuotaEvent as Event

CHAT = "gemini-3.1-flash-lite"
EMBED = "gemini-embedding-2"
PACIFIC = ZoneInfo("America/Los_Angeles")
WINDOW = timedelta(seconds=65)
# (requests per minute, input tokens per minute, requests per Pacific day)
# Count preflights as extra requests. Charge each embedding item individually.
LIMITS = {
    CHAT: ((12, 200_000, 400), (6, 150_000, 100)),
    EMBED: ((80, 24_000, 750), (65, 22_000, 550)),
}
LOCK = 610273000


def approved(cfg):
    """Bind manual free-tier verification to this environment and key."""
    key = (cfg.GEMINI_API_KEY or "").strip()
    pin = sha256(f"{cfg.ENVIRONMENT}:{key}".encode()).hexdigest()
    return bool(key and cfg.GEMINI_FREE_TIER_PIN == pin and
                cfg.CHAT_MODEL == CHAT and cfg.EMBEDDING_MODEL == EMBED)


class QuotaExceeded(HTTPException):
    def __init__(self, model, now, until, scope, *, daily=False, provider=False):
        self.seconds = max(1, ceil((until - now).total_seconds()))
        self.waitable = not daily and not provider
        feature = "generation" if model == CHAT else "embedding"
        when = (until + timedelta(seconds=1)).astimezone(timezone.utc).strftime("%d %b %H:%M:%S UTC")
        condition = "rate limit exceeded" if provider else "quota reached"
        detail = (f"AI {feature} {condition} ({scope}). Try again after {when}. "
                  "Saved chats and source files are still available.")
        super().__init__(429, detail, headers={"Retry-After": str(self.seconds)})


def boundaries(now):
    start = now.astimezone(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


async def quota(model, user_id, *, units=1, tokens=0, check_only=False,
                headroom=0, rejection=None):
    """Charge before network I/O. Never refund a dispatched attempt on failure."""
    if settings.AI_SPENDING_KILL_SWITCH:
        raise HTTPException(503, "AI operations are paused by the spending kill switch.")
    if model not in LIMITS or units < 1 or tokens < 0:
        raise HTTPException(503, "AI limits have not been verified for this request.")
    actor = sha256(str(user_id or "system").encode()).hexdigest()
    try:
        async with AsyncSessionLocal() as db, db.begin():
            await db.execute(text("SET LOCAL lock_timeout = '3s'"))
            await db.execute(text("SELECT pg_advisory_xact_lock(:key)"),
                             {"key": LOCK + int(model == EMBED)})
            # Read the database clock AFTER lock acquisition. Each statement sees
            # previous commits under PostgreSQL's default READ COMMITTED isolation.
            now = (await db.scalar(select(func.clock_timestamp()))).astimezone(timezone.utc)
            start, reset = boundaries(now)
            if rejection is not None:
                headers = getattr(getattr(rejection, "response", None), "headers", {}) or {}
                raw = str(headers.get("retry-after", ""))
                delay = int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 6 else 0
                daily = "perday" in str(getattr(rejection, "details", "")).lower().replace(" ", "")
                until = max(now + timedelta(seconds=max(65, delay)), reset if daily else now)
                db.add(Event(model=model, actor=actor, at=now, units=0, tokens=0, blocked_until=until))
                return QuotaExceeded(model, now, until, "provider", provider=True)

            minute = now - WINDOW
            # Include the previous minute across midnight and outstanding cooldowns.
            stmt = select(Event.actor, Event.at, Event.units, Event.tokens, Event.blocked_until).where(
                Event.model == model, (Event.at >= min(start, minute)) | (Event.blocked_until > now)
            )
            rows = (await db.execute(stmt)).all()
            blocked = max((r.blocked_until for r in rows if r.blocked_until), default=now)
            if blocked > now:
                raise QuotaExceeded(model, now, blocked, "provider", provider=True)
            recent = [r for r in rows if r.at > minute and r.units]
            waits = []
            for scope, limits in zip(("shared", "your account"), LIMITS[model]):
                rpm, tpm, rpd = limits
                def applies(row):
                    return scope == "shared" or row.actor == actor

                if units + headroom > rpm or tokens > tpm:
                    raise HTTPException(413, "This AI request exceeds the free-tier limit. Reduce its size.")
                if sum(r.units for r in rows if r.at >= start and applies(r)) + units + headroom > rpd:
                    raise QuotaExceeded(model, now, reset, scope + ", daily", daily=True)
                active = [r for r in recent if applies(r)]
                if (sum(r.units for r in active) + units + headroom > rpm or
                        sum(r.tokens for r in active) + tokens > tpm):
                    waits.append((max(r.at for r in active) + WINDOW, scope))
            if waits:
                until, scope = max(waits)
                raise QuotaExceeded(model, now, until, scope + ", per minute")
            if not check_only:
                db.add(Event(model=model, actor=actor, at=now, units=units, tokens=tokens))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "AI quota could not be verified. Please try again later.") from exc
