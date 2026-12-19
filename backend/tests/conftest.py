import asyncio
import uuid
import pytest
import pytest_asyncio
from datetime import timedelta
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import NullPool

from tests.isolation import configure, verify_connection

# Never load app defaults until both disposable database URLs pass validation.
test_urls = configure()
from app.main import app
from app.db.database import get_db
from app.models.user import User
from app.models.repository import Repository
from app.models.file import File
from app.models.chunk import Chunk
from app.auth.security import get_password_hash, create_access_token
from app.core.config import settings

# Use NullPool for tests so asyncpg connections are not shared across event loops
# app_engine connects as codebase_app_role (the restricted application role for API endpoints)
app_engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
AppSessionLocal = async_sessionmaker(app_engine, expire_on_commit=False, class_=AsyncSession)

# admin_engine connects as the owner/migration role for administrative test harness and fixture seeding
admin_url = settings.MIGRATION_DATABASE_URL
admin_engine = create_async_engine(admin_url, poolclass=NullPool)
AdminSessionLocal = async_sessionmaker(admin_engine, expire_on_commit=False, class_=AsyncSession)
TestSessionLocal = AdminSessionLocal
if (app_engine.url, admin_engine.url) != test_urls:
    raise RuntimeError("Application settings do not match isolated test URLs")


@pytest_asyncio.fixture(scope="session", autouse=True)
async def require_test_database():
    for engine in (admin_engine, app_engine):
        async with engine.connect() as conn:
            await verify_connection(conn, engine.url)


async def override_get_db():
    async with AppSessionLocal() as session:
        yield session

app.dependency_overrides[get_db] = override_get_db

@pytest_asyncio.fixture
async def db_session():
    async with AdminSessionLocal() as session:
        if session.bind and session.bind.dialect.name == "postgresql":
            await session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true), set_config('app.is_superuser', 'on', true)"))
        yield session

@pytest_asyncio.fixture
async def admin_db_session():
    async with AdminSessionLocal() as session:
        yield session

@pytest_asyncio.fixture
async def test_user_a():
    unique_id = uuid.uuid4().hex[:8]
    user_id = uuid.uuid4()
    async with AdminSessionLocal() as session:
        user = User(
            id=user_id,
            email=f"test_a_{unique_id}@test.local",
            password_hash=get_password_hash("TestPassword123!"),
            is_verified=True
        )
        session.add(user)
        await session.commit()

    yield user

    # Teardown: delete test user (cascades to all user's test records)
    async with AdminSessionLocal() as session:
        if session.bind and session.bind.dialect.name == "postgresql":
            await session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true), set_config('app.is_superuser', 'on', true)"))
        stmt = select(User).where(User.id == user_id)
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing:
            await session.delete(existing)
            await session.commit()

@pytest_asyncio.fixture
async def test_user_b():
    unique_id = uuid.uuid4().hex[:8]
    user_id = uuid.uuid4()
    async with AdminSessionLocal() as session:
        user = User(
            id=user_id,
            email=f"test_b_{unique_id}@test.local",
            password_hash=get_password_hash("TestPassword123!"),
            is_verified=True
        )
        session.add(user)
        await session.commit()

    yield user

    # Teardown
    async with AdminSessionLocal() as session:
        if session.bind and session.bind.dialect.name == "postgresql":
            await session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true), set_config('app.is_superuser', 'on', true)"))
        stmt = select(User).where(User.id == user_id)
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing:
            await session.delete(existing)
            await session.commit()

@pytest_asyncio.fixture
def auth_headers_a(test_user_a):
    token = create_access_token(
        data={"sub": test_user_a.email},
        expires_delta=timedelta(minutes=60)
    )
    return {"Authorization": f"Bearer {token}"}

@pytest_asyncio.fixture
def auth_headers_b(test_user_b):
    token = create_access_token(
        data={"sub": test_user_b.email},
        expires_delta=timedelta(minutes=60)
    )
    return {"Authorization": f"Bearer {token}"}

@pytest_asyncio.fixture
async def test_repo(test_user_a):
    repo_id = uuid.uuid4()
    file_id = uuid.uuid4()
    chunk_id = uuid.uuid4()

    async with AdminSessionLocal() as session:
        repo = Repository(
            id=repo_id,
            user_id=test_user_a.id,
            name="test-fixture-repo",
            status="indexed",
            summary="Test repository summary description"
        )
        session.add(repo)
        await session.commit()

        file_obj = File(
            id=file_id,
            repository_id=repo.id,
            path="src/main.py",
            language="Python",
            size=45,
            content="def main():\n    return 'codebase-ai test'\n"
        )
        session.add(file_obj)
        await session.commit()

        chunk_obj = Chunk(
            id=chunk_id,
            repository_id=repo.id,
            file_id=file_obj.id,
            content="def main():\n    return 'codebase-ai test'\n",
            embedding=[0.05] * 768,
            embedding_model=settings.EMBEDDING_MODEL,
            metadata_={
                "chunk_index": 0,
                "path": "src/main.py",
                "start_line": 1,
                "end_line": 2
            }
        )
        session.add(chunk_obj)
        await session.commit()

    yield {
        "repo": repo,
        "file": file_obj,
        "chunk": chunk_obj
    }

@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture(autouse=True)
def default_test_settings(monkeypatch):
    """
    Ensures unit/mock tests execute simulated operations unless explicitly testing
    circuit-breaker / kill-switch behavior. Tests never inherit runtime AI credentials.
    """
    monkeypatch.delenv("DEV_AUTO_VERIFY_USERS", raising=False)
    monkeypatch.setattr(settings, "AI_SPENDING_KILL_SWITCH", False)
    monkeypatch.setattr(settings, "DEV_AUTO_VERIFY_USERS", False)
    from app.services.gemini_service import gemini_service
    gemini_service._client = None
    # pytest creates a new event loop per test. Do not carry loop-bound locks
    # or simulated provider pressure into the next case.
    from app.auth import security
    from app.services import gemini_service as provider
    monkeypatch.setattr(security, "_BCRYPT_SEMAPHORE", asyncio.Semaphore(10))
    monkeypatch.setattr(provider, "_windows", {k: provider.RetryWindow() for k in provider._windows})


@pytest_asyncio.fixture(autouse=True)
async def clean_test_ledger():
    """
    Ensures tests do not accumulate financial ledger entries or rate limit events that trip
    global/user spending caps or rate limits in subsequent tests. Runs after each test completes using the administrative connection.
    """
    yield
    from app.core.rate_limiter import (
        oauth_confirm_limiter,
        auth_login_limiter,
        auth_account_login_limiter,
        auth_register_limiter,
        auth_verify_limiter,
        auth_resend_verification_limiter,
        auth_forgot_password_limiter,
        auth_reset_password_limiter,
        auth_account_action_limiter,
        api_chat_limiter,
    )
    for limiter in (
        oauth_confirm_limiter,
        auth_login_limiter,
        auth_account_login_limiter,
        auth_register_limiter,
        auth_verify_limiter,
        auth_resend_verification_limiter,
        auth_forgot_password_limiter,
        auth_reset_password_limiter,
        auth_account_action_limiter,
        api_chat_limiter,
    ):
        limiter.history.clear()

    async with AdminSessionLocal() as session:
        if session.bind and session.bind.dialect.name == "postgresql":
            async with session.begin():
                await verify_connection(session, admin_engine.url)
                await session.execute(text("SELECT set_config('app.allow_test_ledger_cleanup', 'on', true), set_config('app.is_superuser', 'on', true)"))
                await session.execute(text("DELETE FROM api_usage_ledger"))
                await session.execute(text("DELETE FROM rate_limit_events"))
                await session.execute(text("DELETE FROM provider_quota_events"))


