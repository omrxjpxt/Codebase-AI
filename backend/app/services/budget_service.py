import uuid
import logging
import asyncio
from decimal import Decimal
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, Tuple, List
from sqlalchemy import select, update, func, and_, or_, case, text
from fastapi import HTTPException, status

from app.core.config import settings
from app.core.budget_config import (
    calculate_cost_usd,
    estimate_token_count,
    estimate_conservative_token_count,
    resolve_pricing,
    extract_authoritative_gemini_usage,
    compute_request_hash,
    UnknownModelPricingError,
)
from app.models.budget import ApiUsageLedger
from app.db.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

# Deterministic 64-bit integer advisory lock key for PostgreSQL
GLOBAL_BUDGET_ADVISORY_LOCK_ID = 82491028471928374
STALE_RECOVERY_ADVISORY_LOCK_ID = 882910291


def is_confirmed_non_billable_error(exc: Exception) -> bool:
    """
    Distinguishes confirmed non-billable provider errors from ambiguous outcomes
    where a request might have completed remotely or incurred provider cost.

    Confirmed non-billable (safe to release to $0.00):
    - Client-side validation errors / missing keys (ValueError, TypeError before dispatch)
    - Local HTTPExceptions (kill switch 503, local budget cap 429, payload limits)
    - Upstream APIError with codes 400, 401, 403, 429 (rejected at gateway before generation)

    Ambiguous / Uncertain (MUST retain estimated cost to prevent budget overrun):
    - Network timeouts (httpx.TimeoutException, asyncio.TimeoutError)
    - Transport drops / broken pipes (httpx.NetworkError)
    - Server-side 500, 502, 503, 504 errors where partial completion or billing may have occurred
    - Any unhandled exception during or after request dispatch
    """
    import httpx
    import asyncio
    if isinstance(exc, (ValueError, TypeError)):
        return True
    if isinstance(exc, HTTPException):
        return True
    # Provider-level gateway rejections before token generation
    if hasattr(exc, "code") and isinstance(getattr(exc, "code"), int):
        code = getattr(exc, "code")
        if code in {400, 401, 403, 429}:
            return True
        return False
    # Timeouts and network errors after dispatch have unknown remote completion state
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, asyncio.TimeoutError)):
        return False
    return False


class BudgetReservation:
    def __init__(
        self,
        reservation_id: uuid.UUID,
        model: str,
        operation_type: str,
        estimated_cost_usd: float,
        estimated_tokens: int,
        estimated_output_tokens: int = 2048,
        pricing_version: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        user_id: Optional[uuid.UUID] = None,
    ):
        self.reservation_id = reservation_id
        self.model = model
        self.operation_type = operation_type
        self.estimated_cost_usd = estimated_cost_usd
        self.estimated_tokens = estimated_tokens
        self.estimated_output_tokens = estimated_output_tokens
        self.pricing_version = pricing_version
        self.idempotency_key = idempotency_key
        self.user_id = user_id
        self.is_resolved = False

    async def claim_dispatch(self, worker_id: Optional[str] = None) -> bool:
        """
        Atomically claims the exclusive right to dispatch a remote provider API call.
        Transitions status from 'reserved' to 'dispatching', recording claimed_at and worker_id.
        Returns True if this worker claimed dispatch, False if already claimed or resolved.
        Prevents concurrent duplicate requests from executing duplicate paid provider calls.
        """
        if self.is_resolved:
            return False

        effective_worker_id = worker_id or str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as db:
            from app.db.database import set_tenant_context
            effective_uid = self.user_id if self.user_id is not None else "system"
            await set_tenant_context(db, effective_uid)
            stmt = (
                update(ApiUsageLedger)
                .where(and_(ApiUsageLedger.id == self.reservation_id, ApiUsageLedger.status == "reserved"))
                .values(
                    status="dispatching",
                    claimed_at=now,
                    worker_id=effective_worker_id,
                    updated_at=now,
                )
            )
            res = await db.execute(stmt)
            await db.commit()
            return (res.rowcount or 0) > 0

    async def complete(
        self,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
        usage_metadata: Optional[Any] = None,
    ) -> float:
        """
        Reconciles reservation with authoritative provider usage metadata or tokens.
        If usage metadata is provided, extracts all billable input, tool-use, candidate,
        and thinking tokens.
        If reliable usage metadata is NOT provided, preserves the conservative reservation
        (estimated input tokens and estimated output tokens) to prevent budget under-recovery.
        Database-level idempotency ensures multiple invocations cannot corrupt finalized records.
        """
        if self.is_resolved:
            return 0.0
        self.is_resolved = True

        p_tokens = None
        c_tokens = None
        cached_tokens = 0

        if usage_metadata is not None:
            usage = extract_authoritative_gemini_usage(usage_metadata)
            if usage["is_authoritative"]:
                p_tokens = usage["input_tokens"]
                c_tokens = usage["output_tokens"]
                cached_tokens = usage.get("cached_tokens", 0)

        if p_tokens is None:
            try:
                p_tokens = int(prompt_tokens) if prompt_tokens is not None else int(self.estimated_tokens)
            except (TypeError, ValueError):
                p_tokens = int(self.estimated_tokens)

        if c_tokens is None:
            try:
                c_tokens = int(completion_tokens) if completion_tokens is not None else int(self.estimated_output_tokens)
            except (TypeError, ValueError):
                c_tokens = int(self.estimated_output_tokens)

        p_tokens = max(0, p_tokens)
        c_tokens = max(0, c_tokens)

        pricing_res = resolve_pricing(self.model, p_tokens, c_tokens, cached_tokens=cached_tokens)
        actual_cost = pricing_res.cost_usd
        now = datetime.now(timezone.utc)

        async with AsyncSessionLocal() as db:
            from app.db.database import set_tenant_context
            effective_uid = self.user_id if self.user_id is not None else "system"
            await set_tenant_context(db, effective_uid)
            # Atomic state transition: only transition if currently in active non-final state
            # and strictly NEVER overwrite an already 'reconciled', 'released', or 'completed' entry.
            stmt = (
                update(ApiUsageLedger)
                .where(
                    ApiUsageLedger.id == self.reservation_id,
                    ApiUsageLedger.status.in_(["reserved", "dispatching", "uncertain"]),
                    ApiUsageLedger.status.notin_(["completed", "reconciled", "released"]),
                )
                .values(
                    status="completed",
                    prompt_tokens=p_tokens,
                    completion_tokens=c_tokens,
                    total_tokens=p_tokens + c_tokens,
                    actual_cost_usd=actual_cost,
                    pricing_version=pricing_res.pricing_version,
                    updated_at=now,
                )
            )
            res = await db.execute(stmt)
            if (res.rowcount or 0) > 0:
                await db.commit()
                logger.info(
                    f"Budget reservation {self.reservation_id} completed: "
                    f"{p_tokens}+{c_tokens} tokens = ${actual_cost:.6f} USD ({pricing_res.pricing_version})"
                )
                return actual_cost
            else:
                sel = select(ApiUsageLedger).where(ApiUsageLedger.id == self.reservation_id)
                entry = (await db.execute(sel)).scalar_one_or_none()
                await db.commit()
                if entry:
                    logger.info(
                        f"Budget reservation {self.reservation_id} finalized as '{entry.status}'; "
                        f"late worker update did not overwrite record."
                    )
                    return entry.actual_cost_usd
                return actual_cost

    async def mark_uncertain(self, reason: str = "ambiguous_failure") -> float:
        """
        Marks reservation as uncertain when a remote call times out, encounters
        an ambiguous network/server error, or an in-flight dispatch expires.
        Retains estimated_cost_usd to prevent budget overrun.
        Database-level atomic condition prevents overwriting finalized records.
        """
        if self.is_resolved:
            return 0.0
        self.is_resolved = True
        now = datetime.now(timezone.utc)

        async with AsyncSessionLocal() as db:
            from app.db.database import set_tenant_context
            effective_uid = self.user_id if self.user_id is not None else "system"
            await set_tenant_context(db, effective_uid)
            stmt = (
                update(ApiUsageLedger)
                .where(
                    ApiUsageLedger.id == self.reservation_id,
                    ApiUsageLedger.status.in_(["reserved", "dispatching"]),
                )
                .values(
                    status="uncertain",
                    actual_cost_usd=self.estimated_cost_usd,
                    pricing_version=self.pricing_version,
                    updated_at=now,
                )
            )
            res = await db.execute(stmt)
            if (res.rowcount or 0) > 0:
                await db.commit()
                logger.warning(
                    f"Budget reservation {self.reservation_id} marked UNCERTAIN ({reason}): "
                    f"Retaining estimated cost ${self.estimated_cost_usd:.6f} USD against budget."
                )
            else:
                sel = select(ApiUsageLedger).where(ApiUsageLedger.id == self.reservation_id)
                entry = (await db.execute(sel)).scalar_one_or_none()
                await db.commit()
                if entry:
                    return entry.actual_cost_usd
            return self.estimated_cost_usd

    async def release(self, reason: str = "confirmed_non_billable") -> None:
        """
        Releases the reserved budget back to the pool ONLY for confirmed non-billable
        errors (e.g. failure before dispatch, HTTP 400/401/403/429 rejections).
        Zeroes out actual_cost_usd and marks status as 'released'.
        Atomic condition prevents releasing completed, reconciled, or uncertain records.
        """
        if self.is_resolved:
            return
        self.is_resolved = True
        now = datetime.now(timezone.utc)

        async with AsyncSessionLocal() as db:
            from app.db.database import set_tenant_context
            effective_uid = self.user_id if self.user_id is not None else "system"
            await set_tenant_context(db, effective_uid)
            stmt = (
                update(ApiUsageLedger)
                .where(
                    ApiUsageLedger.id == self.reservation_id,
                    ApiUsageLedger.status.in_(["reserved", "dispatching"]),
                )
                .values(
                    status="released",
                    actual_cost_usd=0.0,
                    updated_at=now,
                )
            )
            res = await db.execute(stmt)
            await db.commit()
            if (res.rowcount or 0) > 0:
                logger.info(f"Budget reservation {self.reservation_id} released ({reason}): cost set to 0.0.")
            else:
                logger.warning(
                    f"Could not release reservation {self.reservation_id}: "
                    "record is already completed, reconciled, released, or uncertain."
                )


class BudgetService:
    _lock: Optional[asyncio.Lock] = None
    _recovery_lock: Optional[asyncio.Lock] = None
    DISPATCH_CLAIM_TTL_SECONDS: int = 300

    @classmethod
    async def recover_stale_dispatches(cls, ttl_seconds: Optional[int] = None) -> List[uuid.UUID]:
        """
        Detects expired 'dispatching' claims where the worker may have crashed or hung.
        Atomically transitions them to 'uncertain' and retains the full conservative estimated cost.
        Never releases an expired claim because the worker might have already transmitted a billable request.
        Never automatically redispatches the request.
        Concurrency-safe across multiple application instances and worker tasks.
        """
        effective_ttl = ttl_seconds if ttl_seconds is not None else cls.DISPATCH_CLAIM_TTL_SECONDS
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=effective_ttl)
        now = datetime.now(timezone.utc)

        if cls._recovery_lock is None:
            cls._recovery_lock = asyncio.Lock()

        # If recovery is already executing within this process, avoid duplicate redundant work
        if cls._recovery_lock.locked():
            return []

        async with cls._recovery_lock:
            async with AsyncSessionLocal() as db:
                from app.db.database import set_tenant_context
                await set_tenant_context(db, "system")
                # Multi-instance mutual exclusion via PostgreSQL advisory try-lock
                try:
                    if db.bind and db.bind.dialect.name == "postgresql":
                        got_lock = (await db.execute(
                            text("SELECT pg_try_advisory_xact_lock(:lock_id)"),
                            {"lock_id": STALE_RECOVERY_ADVISORY_LOCK_ID}
                        )).scalar()
                        if not got_lock:
                            logger.debug("Another instance is running stale dispatch recovery; skipping this cycle.")
                            return []
                except Exception as lock_err:
                    logger.debug(f"Advisory lock check skipped: {lock_err}")

                stmt = (
                    update(ApiUsageLedger)
                    .where(
                        ApiUsageLedger.status == "dispatching",
                        or_(
                            and_(ApiUsageLedger.claimed_at.isnot(None), ApiUsageLedger.claimed_at < cutoff),
                            and_(ApiUsageLedger.claimed_at.is_(None), ApiUsageLedger.updated_at < cutoff),
                        ),
                    )
                    .values(
                        status="uncertain",
                        actual_cost_usd=ApiUsageLedger.estimated_cost_usd,
                        updated_at=now,
                    )
                    .returning(ApiUsageLedger.id)
                )
                res = await db.execute(stmt)
                recovered = [row[0] for row in res.fetchall()]
                await db.commit()
                if recovered:
                    logger.warning(
                        f"Recovered {len(recovered)} stale dispatch claims (older than {effective_ttl}s). "
                        f"Transitioned to UNCERTAIN and retained conservative estimated cost."
                    )
                return recovered

    @classmethod
    async def admin_reconcile_entry(
        cls,
        ledger_id: uuid.UUID,
        actual_prompt_tokens: int,
        actual_completion_tokens: int,
        admin_notes: Optional[str] = None,
    ) -> float:
        """
        Provides a safe administrative reconciliation path for uncertain or stale records.
        Transitions status to 'reconciled', calculates authoritative cost from exact tokens,
        and permanently locks the record against being overwritten by late worker updates.
        """
        async with AsyncSessionLocal() as db:
            from app.db.database import set_tenant_context
            await set_tenant_context(db, None, is_superuser=True)
            sel = select(ApiUsageLedger).where(ApiUsageLedger.id == ledger_id)
            entry = (await db.execute(sel)).scalar_one_or_none()
            if not entry:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Ledger entry {ledger_id} not found."
                )
            if entry.status == "released":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Ledger entry {ledger_id} is marked 'released' and cannot be reconciled."
                )

            pricing_res = resolve_pricing(entry.model, actual_prompt_tokens, actual_completion_tokens)
            actual_cost = pricing_res.cost_usd
            now = datetime.now(timezone.utc)

            upd = (
                update(ApiUsageLedger)
                .where(ApiUsageLedger.id == ledger_id, ApiUsageLedger.status.notin_(["released"]))
                .values(
                    status="reconciled",
                    prompt_tokens=actual_prompt_tokens,
                    completion_tokens=actual_completion_tokens,
                    total_tokens=actual_prompt_tokens + actual_completion_tokens,
                    actual_cost_usd=actual_cost,
                    pricing_version=pricing_res.pricing_version,
                    updated_at=now,
                )
            )
            await db.execute(upd)
            await db.commit()
            logger.info(
                f"Admin reconciled ledger {ledger_id}: status=reconciled, "
                f"{actual_prompt_tokens}+{actual_completion_tokens} tokens = ${actual_cost:.6f} USD"
            )
            return actual_cost

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        return cls._lock

    @staticmethod
    def _get_time_boundaries() -> Tuple[datetime, datetime]:
        now = datetime.now(timezone.utc)
        start_of_day = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        start_of_month = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
        return start_of_day, start_of_month

    @classmethod
    async def get_current_spending(
        cls, db: Optional[Any] = None, user_id: Optional[uuid.UUID] = None
    ) -> Dict[str, float]:
        """Calculates current daily, monthly, and user spending including active reservations and reconciled costs."""
        start_of_day, start_of_month = cls._get_time_boundaries()
        active_statuses = ("completed", "reserved", "uncertain", "reconciled", "dispatching")

        async def _query_spend(session: Any) -> Dict[str, float]:
            daily_spend = 0.0
            monthly_spend = 0.0

            # Use controlled least-privilege SECURITY DEFINER function on PostgreSQL
            # ensuring cross-tenant spend aggregation bypasses user RLS safely
            if session.bind and session.bind.dialect.name == "postgresql":
                try:
                    global_res = await session.execute(
                        text("SELECT daily_spend, monthly_spend FROM codebase_ai_get_global_spending(:s_day, :s_month)"),
                        {"s_day": start_of_day, "s_month": start_of_month}
                    )
                    row = global_res.fetchone()
                    if row:
                        daily_spend = float(row[0] or 0.0)
                        monthly_spend = float(row[1] or 0.0)
                except Exception as fn_err:
                    logger.debug("Falling back to query spend: %s", fn_err)
                    row = None
            else:
                row = None

            if row is None:
                # 1. Daily global spend (actual for completed, uncertain, or reconciled; estimated for reserved)
                daily_stmt = select(
                    func.coalesce(
                        func.sum(
                            case(
                                (ApiUsageLedger.status == "completed", ApiUsageLedger.actual_cost_usd),
                                (ApiUsageLedger.status == "uncertain", ApiUsageLedger.actual_cost_usd),
                                (ApiUsageLedger.status == "reconciled", ApiUsageLedger.actual_cost_usd),
                                else_=ApiUsageLedger.estimated_cost_usd,
                            )
                        ),
                        0.0,
                    )
                ).where(
                    ApiUsageLedger.created_at >= start_of_day,
                    ApiUsageLedger.status.in_(active_statuses),
                )
                daily_spend = float((await session.execute(daily_stmt)).scalar() or 0.0)

                # 2. Monthly global spend
                monthly_stmt = select(
                    func.coalesce(
                        func.sum(
                            case(
                                (ApiUsageLedger.status == "completed", ApiUsageLedger.actual_cost_usd),
                                (ApiUsageLedger.status == "uncertain", ApiUsageLedger.actual_cost_usd),
                                (ApiUsageLedger.status == "reconciled", ApiUsageLedger.actual_cost_usd),
                                else_=ApiUsageLedger.estimated_cost_usd,
                            )
                        ),
                        0.0,
                    )
                ).where(
                    ApiUsageLedger.created_at >= start_of_month,
                    ApiUsageLedger.status.in_(active_statuses),
                )
                monthly_spend = float((await session.execute(monthly_stmt)).scalar() or 0.0)

            # 3. User daily spend if user provided
            user_daily_spend = 0.0
            if user_id:
                user_stmt = select(
                    func.coalesce(
                        func.sum(
                            case(
                                (ApiUsageLedger.status == "completed", ApiUsageLedger.actual_cost_usd),
                                (ApiUsageLedger.status == "uncertain", ApiUsageLedger.actual_cost_usd),
                                (ApiUsageLedger.status == "reconciled", ApiUsageLedger.actual_cost_usd),
                                else_=ApiUsageLedger.estimated_cost_usd,
                            )
                        ),
                        0.0,
                    )
                ).where(
                    ApiUsageLedger.user_id == user_id,
                    ApiUsageLedger.created_at >= start_of_day,
                    ApiUsageLedger.status.in_(active_statuses),
                )
                user_daily_spend = float((await session.execute(user_stmt)).scalar() or 0.0)

            # 4. Uncertain reservations query (held estimated spend)
            uncertain_stmt = select(
                func.coalesce(func.sum(ApiUsageLedger.actual_cost_usd), 0.0),
                func.count(ApiUsageLedger.id),
            ).where(
                ApiUsageLedger.created_at >= start_of_day,
                ApiUsageLedger.status == "uncertain",
            )
            uncertain_res = (await session.execute(uncertain_stmt)).one_or_none()
            uncertain_spend = float(uncertain_res[0]) if uncertain_res else 0.0
            uncertain_count = int(uncertain_res[1]) if uncertain_res else 0

            return {
                "daily_spend": daily_spend,
                "monthly_spend": monthly_spend,
                "user_daily_spend": user_daily_spend,
                "uncertain_spend": uncertain_spend,
                "uncertain_count": uncertain_count,
            }

        if db is not None:
            from app.db.database import set_tenant_context
            effective_uid = user_id if user_id is not None else "system"
            await set_tenant_context(db, effective_uid)
            return await _query_spend(db)
        async with AsyncSessionLocal() as session:
            from app.db.database import set_tenant_context
            effective_uid = user_id if user_id is not None else "system"
            await set_tenant_context(session, effective_uid)
            return await _query_spend(session)

    @classmethod
    async def reserve_budget(
        cls,
        model: str,
        operation_type: str,
        estimated_input_text: Any = None,
        exact_input_tokens: Optional[int] = None,
        user_id: Optional[uuid.UUID] = None,
        repository_id: Optional[uuid.UUID] = None,
        estimated_output_tokens: int = 2048,
        idempotency_key: Optional[str] = None,
        input_text: Any = None,
        request_hash: Optional[str] = None,
        require_authoritative_count: bool = False,
    ) -> BudgetReservation:
        """
        Preflight distributed atomic reservation check.
        Enforces:
        1. Emergency kill switch.
        2. Exact authoritative token preflight enforcement (rejects heuristic authorization for paid dispatch).
        3. Maximum input and output token caps.
        4. Per-request maximum estimated cost cap.
        5. PostgreSQL transaction-scoped advisory locking (pg_advisory_xact_lock)
           ensuring atomicity across multiple worker processes, Uvicorn instances, and nodes.
        6. Idempotent reservation deduplication bound to user, model, operation, and request_hash.
        7. Global daily, global monthly, and per-user daily hard spending caps.
        8. Fail-closed rejection of unknown models or unsupported payloads.
        """
        if estimated_input_text is None and input_text is not None:
            estimated_input_text = input_text
        if estimated_input_text is None:
            estimated_input_text = ""

        # 1. Emergency Kill Switch check
        if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
            logger.warning("AI provider call blocked: Global AI Spending Kill Switch is ACTIVE.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service operations are temporarily paused by the global emergency kill switch.",
            )

        # 2. Token Estimation & Input/Output Caps (Fail-Closed)
        if require_authoritative_count:
            if exact_input_tokens is None or not isinstance(exact_input_tokens, int) or exact_input_tokens <= 0:
                logger.error("Authoritative preflight token count missing or invalid for billable dispatch.")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authoritative preflight token count from AI provider is required for billable dispatch. Offline heuristic fallback cannot authorize paid provider calls."
                )
            input_tokens = exact_input_tokens
        else:
            try:
                if exact_input_tokens is not None and isinstance(exact_input_tokens, int) and exact_input_tokens > 0:
                    input_tokens = exact_input_tokens
                else:
                    input_tokens = estimate_conservative_token_count(estimated_input_text)
            except ValueError as ve:
                logger.error(f"Fail-closed token bounding rejected payload: {ve}")
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unable to establish a verified token upper bound for payload; request failed closed: {ve}",
                )

        max_input_tokens = getattr(settings, "MAX_REQUEST_INPUT_TOKENS", 128_000)
        max_output_tokens = getattr(settings, "MAX_REQUEST_OUTPUT_TOKENS", 8_192)

        if input_tokens > max_input_tokens:
            logger.warning(f"Blocked AI call: Input tokens ({input_tokens}) exceed maximum limit ({max_input_tokens}).")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Estimated input tokens ({input_tokens}) exceed the maximum per-request limit of {max_input_tokens}.",
            )

        if estimated_output_tokens > max_output_tokens:
            logger.warning(f"Blocked AI call: Output tokens ({estimated_output_tokens}) exceed maximum limit ({max_output_tokens}).")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Requested output tokens ({estimated_output_tokens}) exceed the maximum per-request limit of {max_output_tokens}.",
            )

        # Compute canonical request hash if not passed
        if request_hash is None:
            request_hash = compute_request_hash(
                user_id=user_id,
                model=model,
                operation_type=operation_type,
                contents=estimated_input_text,
                config={"max_output_tokens": estimated_output_tokens},
            )

        # 3. Model Pricing Resolution & Single-Request Cost Check
        pricing_res = resolve_pricing(model, input_tokens, estimated_output_tokens)
        estimated_cost = pricing_res.cost_usd
        pricing_version = pricing_res.pricing_version

        max_request_cost = getattr(settings, "MAX_REQUEST_ESTIMATED_COST_USD", 0.50)
        if estimated_cost > max_request_cost:
            logger.warning(
                f"Blocked AI call: Estimated request cost ${estimated_cost:.4f} exceeds limit ${max_request_cost:.2f}."
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Estimated request cost (${estimated_cost:.4f}) exceeds the single-request maximum limit of ${max_request_cost:.2f}.",
            )

        # 4 & 5. Distributed Database-Backed Atomic Check and Reservation
        async with AsyncSessionLocal() as db:
            from app.db.database import set_tenant_context
            effective_uid = user_id if user_id is not None else "system"

            # Acquire PostgreSQL transaction-scoped advisory lock
            try:
                if db.bind and db.bind.dialect.name == "postgresql":
                    await db.execute(text("SET LOCAL lock_timeout = '5s'"))
                    await db.execute(
                        text("SELECT pg_advisory_xact_lock(:lock_id)"),
                        {"lock_id": GLOBAL_BUDGET_ADVISORY_LOCK_ID}
                    )
            except Exception as lock_err:
                logger.error(f"Failed to acquire PostgreSQL budget advisory lock: {lock_err}")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Budget reservation lock timed out or failed. Request rejected to prevent budget overrun."
                )

            # Idempotency check: if already reserved/completed for this idempotency_key, validate and return
            if idempotency_key:
                await set_tenant_context(db, "system")
                stmt = select(ApiUsageLedger).where(ApiUsageLedger.idempotency_key == idempotency_key)
                existing = (await db.execute(stmt)).scalar_one_or_none()
                if existing:
                    existing_user = str(existing.user_id) if existing.user_id else None
                    incoming_user = str(user_id) if user_id else None
                    if (
                        existing_user != incoming_user
                        or existing.model != model
                        or existing.operation_type != operation_type
                        or (existing.request_hash and request_hash and existing.request_hash != request_hash)
                    ):
                        logger.error(
                            f"Idempotency conflict: key '{idempotency_key}' reused with mismatched parameters: "
                            f"existing (user={existing_user}, model={existing.model}, op={existing.operation_type}, hash={existing.request_hash}) vs "
                            f"incoming (user={incoming_user}, model={model}, op={operation_type}, hash={request_hash})"
                        )
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Idempotency key '{idempotency_key}' already used with different request parameters or content.",
                        )

                    # Reusing an uncertain/released/reconciled/completed/failed/cancelled reservation cannot make unbudgeted calls
                    if existing.status in ("completed", "reconciled", "uncertain", "released", "failed", "cancelled"):
                        logger.warning(
                            f"Idempotency key '{idempotency_key}' is already finalized as '{existing.status}'. "
                            "A new idempotency key is required for retries."
                        )
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Idempotency key '{idempotency_key}' has status '{existing.status}'. Please use a new idempotency key for retries.",
                        )

                    if existing.status == "dispatching":
                        logger.warning(
                            f"Idempotency key '{idempotency_key}' is currently in-flight and being dispatched by another worker."
                        )
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"Idempotency key '{idempotency_key}' is currently in-flight and being dispatched by another worker.",
                        )

                    logger.info(
                        f"Idempotent reservation match found for key '{idempotency_key}': "
                        f"returning existing reservation {existing.id} (status={existing.status})"
                    )
                    res = BudgetReservation(
                        reservation_id=existing.id,
                        model=existing.model,
                        operation_type=existing.operation_type,
                        estimated_cost_usd=existing.estimated_cost_usd,
                        estimated_tokens=existing.prompt_tokens,
                        estimated_output_tokens=existing.completion_tokens,
                        pricing_version=existing.pricing_version,
                        idempotency_key=existing.idempotency_key,
                        user_id=user_id,
                    )
                    if existing.status == "completed":
                        res.is_resolved = True
                    return res

            # Authoritative spend check under lock
            await set_tenant_context(db, effective_uid)
            spending = await cls.get_current_spending(db=db, user_id=user_id)
            daily_limit = getattr(settings, "DAILY_AI_BUDGET_USD", 10.00)
            monthly_limit = getattr(settings, "MONTHLY_AI_BUDGET_USD", 50.00)
            user_daily_limit = getattr(settings, "USER_DAILY_AI_BUDGET_USD", 2.00)

            if spending["daily_spend"] + estimated_cost > daily_limit:
                logger.error(
                    f"Daily AI budget cap reached: ${spending['daily_spend']:.2f} + ${estimated_cost:.4f} > ${daily_limit:.2f}"
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Daily AI budget exhausted (${spending['daily_spend']:.2f} / ${daily_limit:.2f}). Hard spending limit enforced.",
                )

            if spending["monthly_spend"] + estimated_cost > monthly_limit:
                logger.error(
                    f"Monthly AI budget cap reached: ${spending['monthly_spend']:.2f} + ${estimated_cost:.4f} > ${monthly_limit:.2f}"
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Monthly AI budget exhausted (${spending['monthly_spend']:.2f} / ${monthly_limit:.2f}). Hard spending limit enforced.",
                )

            if user_id and (spending["user_daily_spend"] + estimated_cost > user_daily_limit):
                logger.warning(
                    f"User daily budget cap reached for user {user_id}: ${spending['user_daily_spend']:.2f} + ${estimated_cost:.4f} > ${user_daily_limit:.2f}"
                )
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Your daily AI budget has been reached (${spending['user_daily_spend']:.2f} / ${user_daily_limit:.2f}).",
                )

            # Persist reservation row into PostgreSQL
            reservation_id = uuid.uuid4()
            ledger_entry = ApiUsageLedger(
                id=reservation_id,
                user_id=user_id,
                repository_id=repository_id,
                provider="gemini",
                model=model,
                operation_type=operation_type,
                status="reserved",
                prompt_tokens=input_tokens,
                completion_tokens=estimated_output_tokens,
                total_tokens=input_tokens + estimated_output_tokens,
                estimated_cost_usd=estimated_cost,
                actual_cost_usd=0.0,
                pricing_version=pricing_version,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )
            db.add(ledger_entry)
            await db.commit()

        return BudgetReservation(
            reservation_id=reservation_id,
            model=model,
            operation_type=operation_type,
            estimated_cost_usd=estimated_cost,
            estimated_tokens=input_tokens,
            estimated_output_tokens=estimated_output_tokens,
            pricing_version=pricing_version,
            idempotency_key=idempotency_key,
            user_id=user_id,
        )

    @classmethod
    async def get_budget_summary(cls, user_id: Optional[uuid.UUID] = None) -> Dict[str, Any]:
        """Provides a safe budget status and consumption report for administrators and users."""
        spending = await cls.get_current_spending(user_id=user_id)
        daily_limit = getattr(settings, "DAILY_AI_BUDGET_USD", 10.00)
        monthly_limit = getattr(settings, "MONTHLY_AI_BUDGET_USD", 50.00)
        user_daily_limit = getattr(settings, "USER_DAILY_AI_BUDGET_USD", 2.00)
        kill_switch = getattr(settings, "AI_SPENDING_KILL_SWITCH", False)

        daily_pct = (spending["daily_spend"] / daily_limit * 100) if daily_limit > 0 else 0
        monthly_pct = (spending["monthly_spend"] / monthly_limit * 100) if monthly_limit > 0 else 0
        max_pct = max(daily_pct, monthly_pct)

        if max_pct >= 100:
            alert_tier = "critical_100"
        elif max_pct >= 80:
            alert_tier = "warning_80"
        elif max_pct >= 50:
            alert_tier = "warning_50"
        else:
            alert_tier = "normal"

        summary: Dict[str, Any] = {
            "daily": {
                "spent_usd": round(spending["daily_spend"], 4),
                "budget_usd": daily_limit,
                "remaining_usd": max(0.0, round(daily_limit - spending["daily_spend"], 4)),
                "usage_percent": round(daily_pct, 1),
            },
            "monthly": {
                "spent_usd": round(spending["monthly_spend"], 4),
                "budget_usd": monthly_limit,
                "remaining_usd": max(0.0, round(monthly_limit - spending["monthly_spend"], 4)),
                "usage_percent": round(monthly_pct, 1),
            },
            "uncertain_reservations": {
                "count": spending.get("uncertain_count", 0),
                "retained_cost_usd": round(spending.get("uncertain_spend", 0.0), 4),
                "policy": (
                    "Uncertain outcomes retain estimated cost against caps until administratively reconciled "
                    "against provider billing data."
                ),
            },
            "kill_switch_active": kill_switch,
            "kill_switch_status": "ENABLED" if kill_switch else "DISABLED",
            "alert_tier": alert_tier,
            "disclaimer": (
                "Spending metrics are application-enforced estimates based on documented Google GenAI rates. "
                "Provider dashboards may reflect asynchronous adjustments or billing delays."
            ),
        }

        if user_id:
            user_daily_pct = (spending["user_daily_spend"] / user_daily_limit * 100) if user_daily_limit > 0 else 0
            summary["user_daily"] = {
                "spent_usd": round(spending["user_daily_spend"], 4),
                "budget_usd": user_daily_limit,
                "remaining_usd": max(0.0, round(user_daily_limit - spending["user_daily_spend"], 4)),
                "usage_percent": round(user_daily_pct, 1),
            }

        return summary

    @classmethod
    async def reconcile_uncertain_reservation(
        cls,
        reservation_id: uuid.UUID,
        admin_user_id: Optional[uuid.UUID] = None,
        confirmed_actual_cost_usd: float = 0.0,
        release_if_unbilled: bool = False,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Administratively reconciles an uncertain or hung reservation with verified provider billing.
        Updates ledger entry status to 'reconciled' (or 'released' if release_if_unbilled)
        and sets actual_cost_usd to confirmed_actual_cost_usd using exact Decimal arithmetic.
        Enforces:
        - Completed or already reconciled ledger entries cannot be reset or overwritten (HTTP 409).
        - Records admin actor, timestamp, previous status, and note for audit immutability.
        """
        async with AsyncSessionLocal() as db:
            from app.db.database import set_tenant_context
            await set_tenant_context(db, None, is_superuser=True)
            entry = await db.get(ApiUsageLedger, reservation_id)
            if not entry:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Ledger reservation {reservation_id} not found."
                )

            # Never allow completed or reconciled ledger entries to be arbitrarily reset or overwritten
            if entry.status in ("completed", "reconciled"):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot reconcile reservation {reservation_id} in finalized state '{entry.status}'. Finalized records cannot be modified or reset.",
                )

            if entry.status == "released":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot reconcile reservation {reservation_id} with status 'released'.",
                )

            old_status = entry.status
            new_status = "released" if (release_if_unbilled and confirmed_actual_cost_usd == 0.0) else "reconciled"
            final_cost = Decimal("0.0") if new_status == "released" else max(Decimal("0.0"), Decimal(str(confirmed_actual_cost_usd)))
            now = datetime.now(timezone.utc)

            entry.previous_status = old_status
            entry.status = new_status
            entry.actual_cost_usd = final_cost
            entry.reconciled_by = admin_user_id
            entry.reconciled_at = now
            entry.reconciliation_reason = note
            entry.updated_at = now
            await db.commit()

            logger.info(
                f"AUDIT: Ledger reservation {reservation_id} reconciled by admin {admin_user_id}: "
                f"{old_status} -> {new_status}, cost=${float(final_cost):.6f}, note={note}"
            )
            return {
                "reservation_id": str(reservation_id),
                "previous_status": old_status,
                "status": new_status,
                "confirmed_actual_cost_usd": float(final_cost),
                "reconciled_by": str(admin_user_id) if admin_user_id else None,
                "reconciled_at": now.isoformat(),
                "note": note,
            }


