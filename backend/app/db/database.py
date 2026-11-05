import os
import sys
import uuid
from typing import Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import NullPool
from app.core.config import settings

# Create async engine for SQLAlchemy
# Enforce connection pool hardening, statement timeout, and idle transaction timeout
connect_args = {
    "server_settings": {
        "statement_timeout": str(getattr(settings, "STATEMENT_TIMEOUT_MS", 30000)),
        "idle_in_transaction_session_timeout": str(getattr(settings, "IDLE_IN_TRANSACTION_TIMEOUT_MS", 60000)),
    }
}

engine_kwargs = {
    "echo": False,
    "pool_pre_ping": True,
    "connect_args": connect_args,
}

if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") or settings.ENVIRONMENT == "test":
    engine_kwargs["poolclass"] = NullPool
else:
    engine_kwargs["pool_size"] = getattr(settings, "DB_POOL_SIZE", 20)
    engine_kwargs["max_overflow"] = getattr(settings, "DB_MAX_OVERFLOW", 10)
    engine_kwargs["pool_timeout"] = getattr(settings, "DB_POOL_TIMEOUT", 30)
    engine_kwargs["pool_recycle"] = 1800

engine = create_async_engine(settings.DATABASE_URL, **engine_kwargs)

from sqlalchemy import event, text
from sqlalchemy.orm import Session

# Session local class
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

@event.listens_for(Session, "after_begin")
def receive_after_begin(session, transaction, connection):
    """
    Ensures transaction-local PostgreSQL RLS context is restored at the start of
    every transaction on this session (including after commit/rollback or refresh).
    """
    if session.info.get("tenant_context_set"):
        user_id = session.info.get("tenant_user_id")
        is_super = session.info.get("is_superuser", False)
        uid_str = str(user_id) if user_id else ""
        super_str = "on" if is_super else "off"
        connection.execute(
            text("SELECT set_config('app.current_user_id', :uid, true), set_config('app.is_superuser', :is_super, true)"),
            {"uid": uid_str, "is_super": super_str}
        )

async def set_tenant_context(
    session: AsyncSession,
    user_id: Optional[uuid.UUID | str],
    is_superuser: bool = False
) -> None:
    """
    Establishes transaction-local tenant context for PostgreSQL Row-Level Security (RLS).
    Derived from verified server-side identity.
    """
    session.info["tenant_context_set"] = True
    session.info["tenant_user_id"] = user_id
    session.info["is_superuser"] = is_superuser
    if session.bind and session.bind.dialect.name == "postgresql":
        uid_str = str(user_id) if user_id else ""
        await session.execute(
            text("SELECT set_config('app.current_user_id', :uid, true), set_config('app.is_superuser', :is_super, true)"),
            {"uid": uid_str, "is_super": "on" if is_superuser else "off"}
        )

async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            session.info.clear()
            if session.bind and session.bind.dialect.name == "postgresql":
                try:
                    await session.execute(
                        text("SELECT set_config('app.current_user_id', '', true), set_config('app.is_superuser', 'off', true)")
                    )
                except Exception:
                    pass
