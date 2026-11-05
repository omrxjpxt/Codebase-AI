import os
import sys
import uuid
from typing import Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import NullPool
from app.core.config import settings

# Create async engine for SQLAlchemy
# Use NullPool during testing so asyncpg connections are closed after each session
# and not reused across pytest-asyncio's per-test event loops.
engine_kwargs = {"echo": False, "pool_pre_ping": True}
if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") or settings.ENVIRONMENT == "test":
    engine_kwargs["poolclass"] = NullPool

engine = create_async_engine(settings.DATABASE_URL, **engine_kwargs)

# Session local class
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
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
    if session.bind and session.bind.dialect.name == "postgresql":
        uid_str = str(user_id) if user_id else ""
        await session.execute(
            text("SELECT set_config('app.current_user_id', :uid, true)"),
            {"uid": uid_str}
        )
        await session.execute(
            text("SELECT set_config('app.is_superuser', :is_super, true)"),
            {"is_super": "on" if is_superuser else "off"}
        )

async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            if session.bind and session.bind.dialect.name == "postgresql":
                try:
                    await session.execute(
                        text("SELECT set_config('app.current_user_id', '', true), set_config('app.is_superuser', 'off', true)")
                    )
                except Exception:
                    pass
