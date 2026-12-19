# CodeBase AI

**Explore a repository, trace the impact of a change and check AI answers against the source.** CodeBase AI is a self-hosted developer tool built with Next.js, FastAPI and PostgreSQL. Import a snapshot from GitHub or a ZIP, then follow dependencies and inspect the files behind a pull request. Semantic indexing and streaming chat are optional.

[Quickstart](#local-installation) · [Indexing limits](#repository-size-and-ai-indexing-limits) · [AI setup](#free-tier-ai-operation) · [Verification](#testing-and-verification)

## What you can do

| Task | How it works |
|---|---|
| Learn an unfamiliar project | Browse the file tree, inspect source with line numbers and search repository names, paths, code and chat titles. Literal search works without Gemini. |
| Evaluate a proposed change | Inspect imports, exported symbols and dependents for a file or change set. Review risk factors, unresolved dependencies and suggested tests. |
| Review a GitHub pull request | Link a repository, select a PR and compare its changed files against the stored snapshot. Check provenance and coverage warnings before relying on the analysis. |
| Compare architectures | Compare snapshots for file, symbol and dependency changes, cycles and drift indicators. Evaluate repository policies using starter templates or custom rules. |
| Ask about implementation | Stream an answer, open numbered citations at the referenced source range and return to saved conversations. Incomplete indexes show partial coverage. |

## How it works

```mermaid
flowchart LR
    UI["Next.js 15 · React 19 · TypeScript"] -->|HTTP and streamed JSON| API["FastAPI · Python 3.11"]
    API -->|read snapshots and PRs| GH[GitHub]
    API --> Parse["Archive checks and source analysis"]
    Parse --> DB[("PostgreSQL + pgvector")]
    API -->|SQLAlchemy and asyncpg| DB
    API --> Gate["Token counts, quotas and budget"]
    Gate -->|optional| AI[Gemini]
    Gate --> DB
```

1. **Import.** GitHub URL, commit-pinned and ZIP imports share an [archive reader](backend/app/services/file_processor.py). It checks paths and resource limits, filters sensitive files and reads supported source as strict UTF-8. Recognized binary assets and unsupported text, including embedded NULs, can retain metadata and a skip reason. Valid source stays unchanged. Files and chunks commit together before background indexing starts.
2. **Chunk and analyze.** [Chunking](backend/app/services/chunking.py) uses 1,500-character slices with 200 characters of overlap and one-based line ranges. A function can span slices. [AST analysis](backend/app/services/impact_analysis_service.py) runs separately for change impact, using Python’s `ast` and the TypeScript compiler API for JavaScript and TypeScript. A regex fallback has lower precision.
3. **Index.** The [indexing worker](backend/app/services/repository_service.py) reuses compatible vectors for matching content where permitted, embeds remaining chunks in batches of 15 and stores 768-dimensional vectors with the embedding model in PostgreSQL.
4. **Retrieve and answer.** [Retrieval](backend/app/services/retrieval_service.py) embeds the question, ranks matching repository and model vectors by cosine distance, deduplicates matches and joins adjacent context. The [chat endpoint](backend/app/api/routers/chat.py) streams sources and text as newline-delimited JSON. It saves the question and completed answer together. Inspect citations before relying on a claim.

### Repository Size and AI Indexing Limits

**Static ingestion and AI indexing have separate limits.** A new import above **500 total chunks** can still use the explorer, literal search, dependency and change analysis, PR review and policies. It cannot start semantic indexing or use repository chat until it fits the configured ceiling and has usable embeddings. The ceiling applies to the entire snapshot, including chunks that already have vectors.

| Repository | Chunks | AI indexing under default limit |
|---|---:|---|
| AtlasIngest | 186 | Supported |
| WeatherGPT | 1,322 | Exceeds limit |
| ARTEX | 7,179 | Exceeds limit |

These are observed snapshot sizes. File selection and revision affect the count. The default protects free-tier installations against excessive embedding requests and resource use. A smaller ZIP containing the relevant modules is often the simplest option.

**Changing the limit.** [`backend/app/core/config.py`](backend/app/core/config.py) defines `Settings.MAX_INDEXING_CHUNKS_PER_RUN: int = 500`. The import scheduler, worker and [manual re-index endpoint](backend/app/api/routers/repositories.py) enforce the setting.

1. Check remaining embedding capacity, memory and processing time. For example, to admit a 1,322-chunk snapshot, set `MAX_INDEXING_CHUNKS_PER_RUN=1322` in `backend/.env` for a native backend or in the root `.env.compose` used below. An exported variable takes precedence.
2. Restart all native API workers. For Compose, run `docker compose --env-file .env.compose up -d --force-recreate backend`. No rebuild, migration or frontend change is required. Verify `limits.max_indexing_chunks_per_run` in the authenticated `GET /budget/pricing` response.
3. Open the existing snapshot and choose **Re-index**. Confirm requests above `MAX_FREE_REINDEX_CHUNKS` (default 150). Confirmation does not override the hard limit. Changing the setting alone does not schedule work. Re-import is unnecessary.

**Raising this ceiling does not increase Gemini quota.** Application-wide and per-user request, input-token and budget limits still apply. Indexing can span quota windows **with manual resumption**. Completed batches persist. A batch may wait once for a short local rate window. After a daily limit or provider cooldown, wait until access resumes and select **Re-index** again. The worker selects missing or stale vectors. There is no automatic next-day job or way to split an over-limit snapshot into eligible runs. [Resume tests](backend/tests/test_indexing_retrieval.py) and [quota tests](backend/tests/test_provider_quota.py) exercise these paths with isolated data.

Archive safeguards are independent. Defaults allow a 200 MiB archive (`MAX_UPLOAD_SIZE_MB`), 250 MiB expanded and 5,000 files. The reader skips content over 25 MiB per file or 10 path components and rejects compression ratios over 100:1 for members larger than 1 MiB.

## Local installation

Use a fresh checkout, Node.js 20 or 22 with npm, Python 3.11 and PostgreSQL 15+ with pgvector. Docker Compose can supply PostgreSQL and FastAPI. Next.js runs on the host in both setups.

```bash
git clone https://github.com/omrxjpxt/Codebase-AI.git
cd Codebase-AI
npm ci
cp .env.example .env.local
```

The frontend reads `NEXT_PUBLIC_API_URL=http://localhost:8000`. Only public settings belong in Next.js variables. Keep secrets in private backend configuration files with restricted permissions. Use a fresh random signing secret and a separate Fernet key. Generate them in a private terminal, for example with `openssl rand -hex 32` and `openssl rand -base64 32 | tr '+/' '-_'`.

### Docker Compose quickstart

Use a **fresh** local database volume. The [Compose file](docker-compose.yml) binds PostgreSQL and FastAPI to loopback. Replace the values in the private file before starting services.

```bash
cp backend/.env.example .env.compose
chmod 600 .env.compose
```

- Add `POSTGRES_PASSWORD` with a fresh random hex password for the local database owner. Keep the defaults `POSTGRES_USER=postgres` and `POSTGRES_DB=codebase_ai`.
- Edit both asyncpg URLs to use host `db`, port 5432 and database `codebase_ai`. Insert the owner password in `MIGRATION_DATABASE_URL`. Use a **different** random password for `codebase_app_role` in `DATABASE_URL`. Set it interactively below.
- Uncomment and set `JWT_SECRET`. Set `CREDENTIAL_ENCRYPTION_KEY`. Keep `ENVIRONMENT=development`, `POSTGRES_SSL_MODE=disable` for the bundled local database and `AI_SPENDING_KILL_SWITCH=true`. For local signup without SMTP, set `DEV_AUTO_VERIFY_USERS=true` only on your private development machine.

```bash
docker compose --env-file .env.compose up -d --wait db
docker compose --env-file .env.compose build backend
docker compose --env-file .env.compose run --rm backend alembic upgrade head
docker compose --env-file .env.compose exec db psql -U postgres -d codebase_ai
```

At the psql prompt, run `\password codebase_app_role`, enter the matching runtime password twice, then `\q`. Remove the owner URL from `.env.compose` before starting the API. Supply it only for future migrations.

```bash
docker compose --env-file .env.compose up -d backend
npm run dev -- --hostname 127.0.0.1
```

### Native backend

Create an empty `codebase_ai` database on a local PostgreSQL server with the vector extension available. The migration account must be able to install the extension, create the runtime role and apply schema grants. Install frontend dependencies first so the TypeScript parser can resolve `typescript`.

```bash
cd backend
python3.11 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```

Edit `backend/.env` as above, using `localhost` instead of `db` and your existing migration account. Run `alembic upgrade head` and `alembic check`. As the database owner in psql, set `\password codebase_app_role` to match the runtime URL. Remove the migration URL from the runtime environment.

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
# In a second terminal at the repository root
npm run dev -- --hostname 127.0.0.1
```

Check [API readiness](http://localhost:8000/ready), open [localhost:3000](http://localhost:3000) and sign up. Try a small source ZIP first. See [backend settings](backend/.env.example) for SMTP, CORS, GitHub OAuth and credential rotation. The alternative `NEXT_PUBLIC_API_URL=/api` build uses a same-origin Next.js proxy to FastAPI on loopback.

## Security and data boundaries

- Passwords use bcrypt. The browser uses an HTTP-only JWT cookie and CSRF protection. GitHub OAuth is optional. Stored GitHub credentials use Fernet encryption with an optional previous key for rotation.
- API ownership checks and PostgreSQL row-level security scope repository data. Use `codebase_app_role` without superuser or RLS bypass privileges. Keep the migration owner separate. PostgreSQL also stores rate limits, audit events, budget reservations and provider quota events.
- Configure SMTP for verification and password recovery outside local development. Use HTTPS, explicit `CORS_ORIGINS`, `FRONTEND_URL`, independent secrets and `POSTGRES_SSL_MODE=verify-full` with a trusted CA for production. Keep automatic account verification off.
- **Data sent to Gemini** can include source text, paths, user questions and change context. Review the repository and applicable data requirements before enabling AI. File filters cannot detect every secret. Keep AI paused for code that must remain local.

## Free-tier AI operation

New installations start with AI paused. Static tools and saved conversations remain available.

1. In [Google AI Studio](https://aistudio.google.com/rate-limit), verify a dedicated free-tier project with billing disabled and check both models’ remaining capacity. Use one shared database for all workers using that project. Independent installations need separate projects.
2. Set `GEMINI_API_KEY` only on the backend. Keep `CHAT_MODEL=gemini-3.1-flash-lite` (LOW thinking) and `EMBEDDING_MODEL=gemini-embedding-2`. After verification, set `GEMINI_FREE_TIER_PIN` privately to the lowercase SHA-256 hex digest of the UTF-8 environment name, a colon and the trimmed key, without a trailing newline. The pin records manual approval for this environment and key. It cannot detect later billing changes.
3. Set `AI_SPENDING_KILL_SWITCH=false` in the verified runtime, restart workers or recreate the Compose backend, then check authenticated `/budget/summary` and `/budget/pricing`. Use **Re-index** for existing static imports. New eligible imports can start indexing automatically.
4. **Emergency stop** — set `AI_SPENDING_KILL_SWITCH=true` and restart all workers. Recheck approval after changes to the project, credentials or quotas. Keep unverified environments paused.

[Application limits](backend/app/services/provider_quota.py) persist across restarts. PostgreSQL advisory locks serialize reservations per model. These are local ceilings, independent of [Gemini’s actual provider limits](https://ai.google.dev/gemini-api/docs/rate-limits).

| Model use | Scope | Units / 65 s | Input tokens / 65 s | Units / Pacific day |
|---|---|---:|---:|---:|
| Generation | Shared | 12 | 200,000 | 400 |
| Generation | Per user | 6 | 150,000 | 100 |
| Embedding | Shared | 80 | 24,000 | 750 |
| Embedding | Per user | 65 | 22,000 | 550 |

Token-count preflights consume one unit each. Each generation attempt and each embedded item consumes a unit. Retries and background operations count too. Daily windows reset at midnight Pacific. Exhaustion returns HTTP 429 or a streamed error with retry guidance. A provider cooldown is an earliest retry time. Other clients can consume provider quota outside this database.

The usage ledger separately reserves estimated costs and tracks uncertain outcomes. Native budget defaults in USD are `DAILY_AI_BUDGET_USD=10`, `MONTHLY_AI_BUDGET_USD=50`, `USER_DAILY_AI_BUDGET_USD=2` and `MAX_REQUEST_ESTIMATED_COST_USD=0.50`. The estimates cannot establish whether the provider billed a request.

## Testing and verification

Run from a Git checkout with history. The isolated launcher needs a non-root user, matching PostgreSQL server tools (`initdb`, `pg_ctl`, `createdb` and `psql`) on PATH and pgvector installed. It provisions a private SCRAM-authenticated cluster, runs migrations and schema checks, verifies database identity and role flags, then discards only its temporary cluster. Do not point tests at an application database.

```bash
cd backend
source venv/bin/activate
python run_isolated_tests.py -q -rs --tb=short
cd ..
npx tsc --noEmit
npm run lint
CI=1 NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_API_URL=/api npm run build
npm audit
# Install pip-audit and Gitleaks separately
pip-audit -r backend/requirements.txt
python3 scripts/secret_scan.py --check-repo
gitleaks git --redact --no-banner
git diff --check
```

| v1.0 release check | Observed result |
|---|---|
| Backend on PostgreSQL 15.17 and pgvector 0.7.0 | 460 passed, 1 skipped, 0 failed. The optional comparison needs two pre-existing snapshots. All 133 tests in the CI security and isolation selection passed within this total. No Alembic drift. |
| Frontend | TypeScript and ESLint passed. Production build generated 17 static pages. |
| Dependency review | npm reported zero vulnerabilities. The unfiltered Python audit identified two distinct advisories in `python-jose` and `ecdsa`. See [security CI](.github/workflows/security-scan.yml) for the existing exceptions. The default JWT path uses a symmetric HS256 secret. |
| Live validation | One AtlasIngest service run with Flash-Lite LOW measured 2.765 s to first text and 4.303 s to completion including retrieval. This excludes browser, authentication and persistence overhead. |
| Static import | ARTEX imported through the browser with 686 file records and 7,179 chunks. One source containing NUL bytes retained metadata only. No embedding requests were needed. |

## Limitations and maintenance

Static analysis can miss dynamic imports, runtime wiring and unsupported languages. Snapshot coverage affects comparisons. Retrieval can miss evidence and generated citations can be imprecise. Provider latency and availability vary. Background indexing can require manual recovery after interruption.

CodeBase AI v1.0 is a self-hosted release under feature freeze. Maintenance is limited to critical fixes and security patches. See [Contributing](CONTRIBUTING.md) and the [Security Policy](SECURITY.md). Earlier audit reports describe historical builds.

## License

All rights reserved by the author. This repository does not include an open-source license.
