import os
import pytest
from tests.isolation import isolated_urls, verify_connection
from tests.conftest import admin_engine, app_engine


@pytest.mark.parametrize("key", ["TEST_DATABASE_URL", "TEST_MIGRATION_DATABASE_URL"])
@pytest.mark.parametrize("change", ["development", "host_override", "no_nonce", "wrong_port"])
def test_rejects_unsafe_database(key, change):
    env = os.environ.copy()
    if change == "development":
        env[key] = env[key].rsplit("/", 1)[0] + "/codebase_ai"
    elif change == "host_override":
        env[key] += "?host=localhost"
    elif change == "wrong_port":
        env[key] = env[key].replace(f":{admin_engine.url.port}/", ":5432/")
    else:
        env.pop("TEST_DATABASE_NONCE")
    with pytest.raises(RuntimeError):
        isolated_urls(env)


async def test_both_connections_require_database_marker():
    for engine in (app_engine, admin_engine):
        async with engine.connect() as conn:
            await verify_connection(conn, engine.url)
            with pytest.raises(RuntimeError):
                await verify_connection(conn, engine.url.set(database="codebase_ai"))
