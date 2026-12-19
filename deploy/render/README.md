# Conditional free demo profile

This is an offline template. Applying the Blueprint starts a **public** deployment even with automatic deploys off. Obtain approval before pushing or connecting the repository, applying the template or sending any data to a provider.

One Render Hobby web service runs standalone Next.js on the assigned port. Next proxies /api to one FastAPI worker on loopback. A separate Neon Free database persists PostgreSQL and pgvector. The laptop is unnecessary at runtime. Disk is ephemeral. The default profile unsets AI credentials and keeps the emergency switch on. Only after separate approval, verify a dedicated no-billing Gemini project, the production database migration, role grants and quotas per the [activation procedure](../../README.md#free-tier-ai-operation). Use Render secrets for GEMINI_API_KEY and its production-specific GEMINI_FREE_TIER_PIN. Then set AI_SPENDING_KILL_SWITCH to false and restart. Never share the local provider project across separate databases.

## Gates before provisioning

1. Verify a no-card Hobby workspace with free hours, bandwidth and build minutes remaining, and an eligible Neon Free project. Use no payment method, paid tiers, paid add-ons, extra workers or preview services. Stop on any card or upgrade prompt. Review [Render limits](https://render.com/docs/free) and [Neon quotas](https://neon.com/pricing). Use only synthetic or explicitly authorized demo data.
2. Use a reviewed, clean checkout. Build from the root with `docker build -f deploy/render/Dockerfile -t codebase-demo .`. The Dockerfile-specific context filter is required. Test the image with 512 MB and 0.1 CPU before accepting it. Measure startup, authentication, ingestion, parser subprocesses and concurrent requests. The 8 MB upload setting alone does not bound expanded ZIP size or parser memory.
3. Use a fresh, empty, direct Neon PostgreSQL endpoint in a nearby region. Exclude any local duplicate migration files. With a separate migration owner, precreate the runtime login via SQL using `CREATE ROLE codebase_app_role LOGIN;` and set a unique password with psql's interactive password command. Never grant owner membership or neon_superuser to this role. See [Neon role defaults](https://neon.com/docs/manage/roles).
4. From a separate trusted migration environment in backend, run `alembic upgrade head` once. Set MIGRATION_DATABASE_URL to the owner's direct SQLAlchemy asyncpg URL with `?ssl=verify-full`. Supply the required application settings securely. The migrations install [vector](https://neon.com/docs/extensions/pgvector), grants, RLS policies and ledger triggers. Stop if any step fails. Do not copy local databases, uploads, chats, vectors, ledgers or secrets.
5. For runtime, use the direct DNS endpoint and the limited role. DATABASE_URL must use the postgresql+asyncpg scheme with no query parameters. The launcher enforces certificate and hostname verification. Never supply owner credentials to the web service. Verify the following as the runtime role. Expect vector installed, TLS true, login true, superuser and RLS bypass false, no admin membership and no ledger delete.

```sql
SELECT extversion FROM pg_extension WHERE extname = 'vector';
SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid();
SELECT current_user, rolcanlogin, rolsuper, rolbypassrls,
       pg_has_role(current_user, 'neon_superuser', 'member') AS admin_member,
       has_table_privilege(current_user, 'api_usage_ledger', 'DELETE') AS ledger_delete
FROM pg_roles WHERE rolname = current_user;
```

6. Supply fresh independent JWT and credential encryption secrets (32 random bytes each, use Fernet format for encryption), and dedicated GitHub OAuth credentials via Render's secret settings. Use the assigned HTTPS origin and callback /api/auth/github/callback. Keep developer auto-verification off. Common SMTP ports are blocked. Use OAuth for this demo and treat email workflows as unavailable until separately verified.
7. After separate approval, use the custom Blueprint path deploy/render/render.yaml. Inspect the initial plan before applying. Validate /api/health and /api/ready, secure cookies, CSRF, tenant isolation with two disposable accounts, OAuth, source navigation and the paused budget state. Never run the regression cleanup suite against this instance. No migration runs in the container.

IP limits conservatively share a proxy address. Forwarded client headers are untrusted. No keepalive jobs are needed. The existing ledger recovery worker can keep the database active while the web service is awake. Watch both quotas. At sustained 0.25 CU, 100 CU-hours allows 400 hours monthly. Stop testing at the free limits. This profile has no production availability or capacity guarantee.
