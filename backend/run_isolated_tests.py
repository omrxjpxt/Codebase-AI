"""Run from backend/ with PostgreSQL + vector installed. Accepts pytest arguments."""
import os
from cryptography.fernet import Fernet
from sqlalchemy import URL
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile


def main():
    os.chdir(Path(__file__).resolve().parent)
    nonce = secrets.token_hex(16)
    db = "codebase_ai_test_" + nonce
    owner, app = secrets.token_hex(24), secrets.token_hex(24)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    def test_url(role, password):
        url = URL.create("postgresql+asyncpg", username=role, password=password,
                         host="127.0.0.1", port=int(port), database=db)
        return url.render_as_string(hide_password=False)

    env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "POSTGRES_"))}
    env.update(PGHOST="127.0.0.1", PGPORT=port, PGUSER="test_owner",
               PGPASSWORD=owner, PGDATABASE=db, PYTHONDONTWRITEBYTECODE="1",
               CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode(), OLD_CREDENTIAL_ENCRYPTION_KEY="",
               JWT_SECRET=secrets.token_hex(32), TEST_DATABASE_NONCE=nonce,
               TEST_DATABASE_URL=test_url("codebase_app_role", app),
               TEST_MIGRATION_DATABASE_URL=test_url("test_owner", owner))
    for key in list(os.environ):
        if key.startswith(("PG", "POSTGRES_")):
            os.environ.pop(key)
    os.environ.update(env)
    from tests.isolation import configure
    configure()
    env.update(os.environ)
    with tempfile.TemporaryDirectory(prefix="codebase-test-") as tmp:
        root = Path(tmp)
        data = root / "cluster"
        pw = root / "pw"
        pw.write_text(owner + "\n")
        def run(*args, **kwargs):
            subprocess.run(args, env=env, check=True, **kwargs)

        run("initdb", "-D", data, "--username=test_owner", "--auth=scram-sha-256",
            "--pwfile", pw, "--encoding=UTF8", "--locale=C", stdout=subprocess.DEVNULL)
        run("pg_ctl", "-D", data, "-l", root / "postgres.log", "-w", "start",
            "-o", f"-h 127.0.0.1 -p {port} -k '{tmp}'")
        try:
            run("createdb", db)
            run("psql", "-X", "-v", "ON_ERROR_STOP=1", input=(
                f"COMMENT ON DATABASE {db} IS 'disposable:{db}';\n").encode())
            # Some checkouts contain exact Finder copies of revisions. Never apply twice.
            versions = root / "versions"
            versions.mkdir()
            for path in Path("alembic/versions").glob("*.py"):
                if path.stem.endswith(" 2") and path.read_bytes() == path.with_name(path.stem[:-2] + ".py").read_bytes():
                    continue
                shutil.copy(path, versions)
            from alembic.config import Config
            from alembic import command
            cfg = Config("alembic.ini")
            cfg.set_main_option("version_locations", str(versions))
            command.upgrade(cfg, "head")
            command.check(cfg)
            run("psql", "-X", "-v", "ON_ERROR_STOP=1", input=(
                f"ALTER ROLE codebase_app_role PASSWORD '{app}';\n"
                "SELECT current_database(),current_setting('server_version'),extversion FROM pg_extension WHERE extname='vector';").encode())
            env.pop("PGPASSWORD")
            return subprocess.call([sys.executable, "-B", "-m", "pytest", *sys.argv[1:]], env=env)
        finally:
            run("pg_ctl", "-D", data, "-w", "-m", "fast", "stop")


if __name__ == "__main__":
    sys.exit(main())
