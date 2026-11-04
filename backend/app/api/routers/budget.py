import logging
import uuid
from typing import Dict, Any, Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends
from app.core.budget_config import MODEL_PRICING
from app.core.config import settings
from app.services.budget_service import BudgetService
from app.api.dependencies import get_current_user, get_current_admin_user
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/budget", tags=["budget"])


@router.get("/summary", response_model=Dict[str, Any])
async def get_budget_summary_endpoint(
    current_user: User = Depends(get_current_user),
):
    """
    Returns an application-enforced budget consumption summary, including:
    - Daily & Monthly spending against hard spending limits
    - User daily spending against user quota
    - Emergency kill switch status
    - Alert tier (normal, warning_50, warning_80, critical_100)
    """
    return await BudgetService.get_budget_summary(user_id=current_user.id)


@router.get("/pricing", response_model=Dict[str, Any])
async def get_pricing_schedule(
    current_user: User = Depends(get_current_user),
):
    """
    Returns the centrally documented provider rates, model token pricing,
    and estimation assumptions used for preflight budget reservations.
    """
    return {
        "provider": "google_genai",
        "active_models": {
            "chat": getattr(settings, "CHAT_MODEL", "gemini-3.8-flash"),
            "embedding": getattr(settings, "EMBEDDING_MODEL", "gemini-embedding-2"),
        },
        "pricing": {
            model: {
                "input_cost_per_million_usd": p["input"],
                "output_cost_per_million_usd": p["output"],
                "pricing_version": p.get("pricing_version"),
                "currency": p.get("currency", "USD"),
            }
            for model, p in MODEL_PRICING.items()
        },
        "limits": {
            "daily_budget_usd": getattr(settings, "DAILY_AI_BUDGET_USD", 10.0),
            "monthly_budget_usd": getattr(settings, "MONTHLY_AI_BUDGET_USD", 50.0),
            "user_daily_budget_usd": getattr(settings, "USER_DAILY_AI_BUDGET_USD", 2.0),
            "max_request_cost_usd": getattr(settings, "MAX_REQUEST_ESTIMATED_COST_USD", 0.5),
            "max_free_reindex_chunks": getattr(settings, "MAX_FREE_REINDEX_CHUNKS", 150),
            "max_indexing_chunks_per_run": getattr(settings, "MAX_INDEXING_CHUNKS_PER_RUN", 5000),
        },
    }


class ReconcileReservationRequest(BaseModel):
    confirmed_actual_cost_usd: float = 0.0
    release_if_unbilled: bool = False
    note: Optional[str] = None


@router.post("/reconcile/{reservation_id}", response_model=Dict[str, Any])
async def reconcile_reservation_endpoint(
    reservation_id: uuid.UUID,
    payload: ReconcileReservationRequest,
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Administratively reconciles an uncertain or hung reservation with verified provider billing.
    Restricted to superusers (RBAC enforced).
    """
    return await BudgetService.reconcile_uncertain_reservation(
        reservation_id=reservation_id,
        admin_user_id=current_admin.id,
        confirmed_actual_cost_usd=payload.confirmed_actual_cost_usd,
        release_if_unbilled=payload.release_if_unbilled,
        note=payload.note,
    )

