import os
import shutil
import logging
import asyncio
from contextlib import asynccontextmanager

# Initialize .env before importing config ONLY in non-production environments
env_name = os.environ.get("ENVIRONMENT", "development").lower()
if env_name not in ("production", "prod"):
    env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    env_example_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env.example")
    if not os.path.exists(env_path) and os.path.exists(env_example_path):
        shutil.copy(env_example_path, env_path)
        print("Created .env from .env.example")

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import TimeoutError as SATimeoutError
from app.core.logging import setup_logging, RequestIDMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.core.config import settings, validate_production_configuration

setup_logging()
logger = logging.getLogger(__name__)

async def periodic_stale_dispatch_recovery(interval_seconds: int = 60) -> None:
    """
    Periodically checks for expired 'dispatching' claims and recovers them to 'uncertain'.
    Safe across multiple application instances and workers.
    """
    from app.services.budget_service import BudgetService
    logger.info("Started periodic stale-dispatch recovery worker (interval=%ss).", interval_seconds)
    try:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                recovered = await BudgetService.recover_stale_dispatches()
                if recovered:
                    logger.warning("Periodic recovery transitioned %d stale dispatch(es) to 'uncertain'.", len(recovered))
            except Exception as e:
                logger.error("Error during periodic stale-dispatch recovery: %s", e)
    except asyncio.CancelledError:
        logger.info("Periodic stale-dispatch recovery worker stopped.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Report actual kill switch state without exposing secrets or environment variables
    logger.info("AI Spending Kill Switch: %s", "ENABLED" if settings.AI_SPENDING_KILL_SWITCH else "DISABLED")

    # Validate general production & audit configuration (secrets, keys, cors, db, kill switch)
    validate_production_configuration()

    # Validate Credential Encryption Keys in production
    from app.core.credential_crypto import validate_production_keys
    validate_production_keys()

    # Validate Google GenAI SDK compatibility for token preflight transport across all environments
    from app.services.gemini_service import check_google_sdk_compatibility
    check_google_sdk_compatibility()

    # If kill switch is ENABLED, skip any remote provider validation pings
    if settings.AI_SPENDING_KILL_SWITCH:
        logger.info("AI_SPENDING_KILL_SWITCH is ENABLED. Remote provider ping skipped at startup.")
    elif not settings.GEMINI_API_KEY:
        logger.warning("=" * 60)
        logger.warning("GEMINI_API_KEY IS NOT CONFIGURED IN .env!")
        logger.warning("AI features (Chat, Retrieval, Summaries) will fail.")
        logger.warning("Please add GEMINI_API_KEY to backend/.env and restart.")
        logger.warning("=" * 60)
    else:
        try:
            from app.services.gemini_service import gemini_service
            # Light ping to verify the key is valid (list models)
            client = gemini_service._get_client()
            models = client.models.list_models()
            for _ in models:
                pass # Just consume one item to verify auth
            logger.info("GEMINI_API_KEY is valid. AI services are ready.")
        except Exception as e:
            logger.error("=" * 60)
            logger.error("FAILED TO VALIDATE GEMINI_API_KEY!")
            logger.error(f"Error: {e}")
            logger.error("AI features will fail. Please check your API key.")
            logger.error("=" * 60)

    # Automatic Stale-Dispatch Recovery on Startup & Background Worker
    from app.services.budget_service import BudgetService
    try:
        recovered = await BudgetService.recover_stale_dispatches()
        if recovered:
            logger.warning("Startup recovery transitioned %d stale dispatch(es) to 'uncertain'.", len(recovered))
    except Exception as e:
        logger.error("Startup stale-dispatch recovery encountered error: %s", e)

    recovery_interval = getattr(settings, "STALE_DISPATCH_RECOVERY_INTERVAL_SECONDS", 60)
    recovery_task = asyncio.create_task(periodic_stale_dispatch_recovery(interval_seconds=recovery_interval))

    try:
        yield
    finally:
        recovery_task.cancel()
        try:
            await recovery_task
        except asyncio.CancelledError:
            pass

app = FastAPI(
    title="CodeBase AI API",
    description="Backend API for CodeBase AI repository understanding platform.",
    version="1.0.0",
    lifespan=lifespan
)

@app.exception_handler(SATimeoutError)
async def db_pool_timeout_exception_handler(request: Request, exc: SATimeoutError):
    req_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id", "unknown")
    logger.error("Database connection pool capacity exceeded (TimeoutError). Request ID: %s", req_id)
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "5"},
        content={
            "detail": "Service Temporarily Unavailable: database connection pool capacity exceeded. Please retry shortly."
        }
    )

from app.api.routers import auth, repositories, chat, chat_sessions, search, budget

# Inner middlewares first, CORSMiddleware last (outermost) so error responses preserve CORS headers
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIDMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.CORS_ORIGINS.split(',') if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth.router)
app.include_router(repositories.router)
app.include_router(chat.router)
app.include_router(chat_sessions.router)
app.include_router(search.router)
app.include_router(budget.router)

@app.get("/")
async def root():
    return {"message": "Welcome to CodeBase AI API"}

@app.get("/health")
async def health_check():
    return {"status": "ok"}

@app.get("/ready")
async def readiness_check():
    """
    Readiness probe for container orchestrators (Kubernetes / Docker).
    Tests live database connectivity with a bounded 3-second timeout.
    Returns HTTP 200 when ready to receive traffic, or HTTP 503 when dependencies fail.
    """
    from app.db.database import AsyncSessionLocal
    from sqlalchemy import text
    try:
        async with AsyncSessionLocal() as session:
            await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=3.0)
        return {"status": "ready", "database": "connected"}
    except Exception as e:
        logger.error(f"Readiness check failed: {e}")
        return JSONResponse(
            status_code=503,
            content={
                "status": "not ready",
                "database": "unreachable",
                "error": "Database connection failed"
            }
        )

