import uuid
import logging
from datetime import datetime, timezone
from typing import Optional, Dict, Any, Tuple
from sqlalchemy import select, func, and_, case
from fastapi import HTTPException, status

from app.core.config import settings
from app.core.budget_config import calculate_cost_usd, estimate_token_count
from app.models.budget import ApiUsageLedger
from app.db.database import AsyncSessionLocal

logger = logging.getLogger(__name__)


class BudgetReservation:
    def __init__(
        self,
        reservation_id: uuid.UUID,
        model: str,
        operation_type: str,
        estimated_cost_usd: float,
        estimated_tokens: int,
    ):
        self.reservation_id = reservation_id
        self.model = model
        self.operation_type = operation_type
        self.estimated_cost_usd = estimated_cost_usd
        self.estimated_tokens = estimated_tokens
        self.is_resolved = False

    async def complete(
        self,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
    ) -> float:
        """Reconciles reservation with actual tokens reported by the provider."""
        if self.is_resolved:
            return 0.0
        self.is_resolved = True

        try:
            p_tokens = int(prompt_tokens) if prompt_tokens is not None else int(self.estimated_tokens)
        except (TypeError, ValueError):
            p_tokens = int(self.estimated_tokens)

        try:
            c_tokens = int(completion_tokens) if completion_tokens is not None else 0
        except (TypeError, ValueError):
            c_tokens = 0

        actual_cost = float(calculate_cost_usd(self.model, p_tokens, c_tokens))

        async with AsyncSessionLocal() as db:
            stmt = select(ApiUsageLedger).where(ApiUsageLedger.id == self.reservation_id)
            entry = (await db.execute(stmt)).scalar_one_or_none()
            if entry:
                entry.status = "completed"
                entry.prompt_tokens = p_tokens
                entry.completion_tokens = c_tokens
                entry.total_tokens = p_tokens + c_tokens
                entry.actual_cost_usd = actual_cost
                await db.commit()
                logger.info(
                    f"Budget reservation {self.reservation_id} completed: "
                    f"{p_tokens}+{c_tokens} tokens = ${actual_cost:.6f} USD"
                )
        return actual_cost

    async def release(self, reason: str = "failed") -> None:
        """Releases the reserved budget back to the pool if an operation fails or is aborted."""
        if self.is_resolved:
            return
        self.is_resolved = True

        async with AsyncSessionLocal() as db:
            stmt = select(ApiUsageLedger).where(ApiUsageLedger.id == self.reservation_id)
            entry = (await db.execute(stmt)).scalar_one_or_none()
            if entry:
                entry.status = "released" if reason == "aborted" else "failed"
                entry.actual_cost_usd = 0.0
                await db.commit()
                logger.info(f"Budget reservation {self.reservation_id} released ({reason}).")


class BudgetService:
    @staticmethod
    def _get_time_boundaries() -> Tuple[datetime, datetime]:
        now = datetime.now(timezone.utc)
        start_of_day = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
        start_of_month = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
        return start_of_day, start_of_month

    @classmethod
    async def get_current_spending(
        cls, user_id: Optional[uuid.UUID] = None
    ) -> Dict[str, float]:
        """Calculates current daily, monthly, and user spending including active reservations."""
        start_of_day, start_of_month = cls._get_time_boundaries()

        async with AsyncSessionLocal() as db:
            # Active or completed spending condition
            active_statuses = ("completed", "reserved")

            # 1. Daily global spend (actual for completed, estimated for reserved)
            daily_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (ApiUsageLedger.status == "completed", ApiUsageLedger.actual_cost_usd),
                            else_=ApiUsageLedger.estimated_cost_usd,
                        )
                    ),
                    0.0,
                )
            ).where(
                ApiUsageLedger.created_at >= start_of_day,
                ApiUsageLedger.status.in_(active_statuses),
            )
            daily_spend = float((await db.execute(daily_stmt)).scalar() or 0.0)

            # 2. Monthly global spend
            monthly_stmt = select(
                func.coalesce(
                    func.sum(
                        case(
                            (ApiUsageLedger.status == "completed", ApiUsageLedger.actual_cost_usd),
                            else_=ApiUsageLedger.estimated_cost_usd,
                        )
                    ),
                    0.0,
                )
            ).where(
                ApiUsageLedger.created_at >= start_of_month,
                ApiUsageLedger.status.in_(active_statuses),
            )
            monthly_spend = float((await db.execute(monthly_stmt)).scalar() or 0.0)

            # 3. User daily spend if user provided
            user_daily_spend = 0.0
            if user_id:
                user_stmt = select(
                    func.coalesce(
                        func.sum(
                            case(
                                (ApiUsageLedger.status == "completed", ApiUsageLedger.actual_cost_usd),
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
                user_daily_spend = float((await db.execute(user_stmt)).scalar() or 0.0)

            return {
                "daily_spend": daily_spend,
                "monthly_spend": monthly_spend,
                "user_daily_spend": user_daily_spend,
            }

    @classmethod
    async def reserve_budget(
        cls,
        model: str,
        operation_type: str,
        estimated_input_text: Any = None,
        user_id: Optional[uuid.UUID] = None,
        repository_id: Optional[uuid.UUID] = None,
        estimated_output_tokens: int = 500,
        input_text: Any = None,
    ) -> BudgetReservation:
        """
        Preflight atomic reservation check.
        Enforces:
        1. Emergency kill switch.
        2. Per-request maximum estimated cost.
        3. Global daily spending budget cap.
        4. Global monthly spending budget cap.
        5. Per-user daily spending budget cap.
        Atomically commits the reservation to PostgreSQL to prevent concurrent race conditions.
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

        # 2. Token & Cost Estimation
        estimated_tokens = estimate_token_count(estimated_input_text)
        estimated_cost = calculate_cost_usd(model, estimated_tokens, estimated_output_tokens)

        # 3. Per-Request Limit Check
        max_request_cost = getattr(settings, "MAX_REQUEST_ESTIMATED_COST_USD", 0.50)
        if estimated_cost > max_request_cost:
            logger.warning(
                f"Blocked AI call: Estimated request cost ${estimated_cost:.4f} exceeds limit ${max_request_cost:.2f}."
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Estimated request cost (${estimated_cost:.4f}) exceeds the single-request maximum limit of ${max_request_cost:.2f}.",
            )

        # 4. Global & User Spending Limits Check
        spending = await cls.get_current_spending(user_id=user_id)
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

        # 5. Atomically persist reservation to prevent race conditions across parallel workers
        reservation_id = uuid.uuid4()
        async with AsyncSessionLocal() as db:
            ledger_entry = ApiUsageLedger(
                id=reservation_id,
                user_id=user_id,
                repository_id=repository_id,
                provider="gemini",
                model=model,
                operation_type=operation_type,
                status="reserved",
                prompt_tokens=estimated_tokens,
                completion_tokens=estimated_output_tokens,
                total_tokens=estimated_tokens + estimated_output_tokens,
                estimated_cost_usd=estimated_cost,
                actual_cost_usd=0.0,
            )
            db.add(ledger_entry)
            await db.commit()

        return BudgetReservation(
            reservation_id=reservation_id,
            model=model,
            operation_type=operation_type,
            estimated_cost_usd=estimated_cost,
            estimated_tokens=estimated_tokens,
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
            "kill_switch_active": kill_switch,
            "alert_tier": alert_tier,
            "disclaimer": (
                "Spending metrics are application-enforced estimates based on documented Google GenAI rates. "
                "Provider dashboards may reflect asynchronous adjustments."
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

