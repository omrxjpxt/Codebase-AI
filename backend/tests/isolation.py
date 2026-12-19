"""Fail closed before importing the app. Only the disposable test runner supplies these."""
import os
import re
from sqlalchemy.engine import make_url
from sqlalchemy import text


def isolated_urls(env):
    nonce = env.get("TEST_DATABASE_NONCE", "")
    if not re.fullmatch("[0-9a-f]{32}", nonce):
        raise RuntimeError("Use python run_isolated_tests.py to provision a private PostgreSQL cluster")
    urls = []
    for key, role in (("TEST_DATABASE_URL", "codebase_app_role"),
                      ("TEST_MIGRATION_DATABASE_URL", "test_owner")):
        url = make_url(env.get(key) or "postgresql://")
        if (url.drivername != "postgresql+asyncpg" or url.host != "127.0.0.1"
                or not url.port or url.port == 5432 or url.query or url.username != role
                or url.database != "codebase_ai_test_" + nonce or not url.password):
            raise RuntimeError("Refusing non-isolated test database")
        urls.append(url)
    if urls[0].port != urls[1].port:
        raise RuntimeError("Test database ports differ")
    return tuple(urls)


def configure():
    app, admin = isolated_urls(os.environ)
    os.environ.update(DATABASE_URL=app.render_as_string(hide_password=False),
                      MIGRATION_DATABASE_URL=admin.render_as_string(hide_password=False),
                      AI_SPENDING_KILL_SWITCH="true", CHAT_MODEL="gemini-3.1-flash-lite",
                      GEMINI_FREE_TIER_PIN="", GEMINI_API_KEY="", GOOGLE_API_KEY="",
                      GITHUB_TOKEN="", GITHUB_CLIENT_ID="", GITHUB_CLIENT_SECRET="",
                      SMTP_HOST="", SMTP_USER="", SMTP_PASSWORD="", ENVIRONMENT="development")
    return app, admin


async def verify_connection(connection, url):
    row = (await connection.execute(text("""
        SELECT current_database(), current_user, inet_server_port(),
               shobj_description(oid, 'pg_database')
        FROM pg_database WHERE datname = current_database()
    """))).one()
    if tuple(row) != (url.database, url.username, url.port, "disposable:" + url.database):
        raise RuntimeError("Refusing connection without disposable PostgreSQL identity")
    if url.username == "codebase_app_role":
        flags = (await connection.execute(text("""
            SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolcanlogin
            FROM pg_roles WHERE rolname = current_user
        """))).one()
        if tuple(flags) != (False, False, False, False, True):
            raise RuntimeError("Unsafe PostgreSQL application role")
