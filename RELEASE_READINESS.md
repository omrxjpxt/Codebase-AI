# CodeBase AI — Release Readiness, Security & Operational Safety Audit

**Date of Audit:** December 16, 2026 (Reconciled RC Verification; initial Wave 4 baseline November 6, 2026)  
**Audit Scope:** Reconciled Release Candidate — Waves 1, 2, 3, 3.1, 4, PR #1 Review Remediation (`bcf2a1b`), and RC Verification, Py 3.11/Docker & Mailpit Hardening (`a77f711`–`ae2c162`)  
**Target Integration Branch:** `security/dependency-remediation` (RC code verified at `ae2c162`, incorporating `a77f711`..`a619ac5`, `683af44`, and `ae2c162` above pre-push `origin/security/dependency-remediation` `bcf2a1b`, plus `c5b5b51` and final release docs sync atop `c5b5b51`; originally branched from `security/remediation-wave-3` `d0d777c` with `origin/main` `f9aa22a` merged via `628cda0`)  
**Frozen Local Baseline (`main`):** `e37b415f8b4cb8e4396806265840be496a901317` (`v0.9.0-rc1`, untouched)  
**Remote `origin/main` (`origin/HEAD`):** `f9aa22ab176cff9d7792fdbd03580276dfc9d213` (`Update project title in README.md`, 1 commit ahead of local `main`, untouched on `origin` and merged into `security/dependency-remediation` via `628cda0`)  
**Alembic Migration Head:** `d4e5f6a7b8c9` (`d4e5f6a7b8c9_add_user_profile_tokens_and_ledger_fix.py`, revising `c3d4e5f6a7b8`)  
**Test Suite Status:** `410 passed, 0 skipped, 0 failed` on Python `3.11.9` `backend/venv` (`68.57s` `-q` / `70.62s` `-rs --tb=short` with `AI_SPENDING_KILL_SWITCH=true`, `GEMINI_API_KEY=""`; `409 passed, 1 skipped` on clean CI DB `codebase_ai_test` where `test_architecture_comparison.py:503` skips absent sample repos); `113 passed, 0 skipped` enforced across all 8 PostgreSQL RLS/security suites in `.github/workflows/ci-tests.yml` (Python `3.11`, `pgvector/pgvector:pg15`)  
**Frontend, Docker & Mailpit Status:** Next.js `15.5.29` production build clean (`17/17` routes including `/icon.svg`), TypeScript `0` errors, ESLint `0` errors / `0` warnings; Playwright E2E `10/10` pass (`a619ac5`) plus full Docker Compose (`ae2c162` `PYTHONUSERBASE=/home/appuser/.local`) build/startup/migrations/Playwright connectivity and live Mailpit verification & password-reset email delivery verified  
**Dependency Audit Status:** `npm audit` and `npm audit --omit=dev`: `0` vulnerabilities (including `semver` `6.3.2`/`7.8.6` in `683af44`); Python `3.11.9` `backend/venv` + CI/Docker `pip-audit -r backend/requirements.txt` and full site-packages `pip-audit`: `0` fixable advisories, `3` unpatched upstream advisories in `2` packages (`python-jose 3.5.0` `PYSEC-2026-4298` and `ecdsa 0.19.2` `PYSEC-2026-1325` x2, both mitigated and ignored in CI; `dnspython 2.9.2` and `filelock 4.6.1` clean)  
**Secret Scanning Status:** `bash .githooks/pre-commit`, `gitleaks dir --verbose --no-banner .`, and `python3 scripts/secret_scan.py --check-repo` clean (`0` leaks)  

---

## 1. Release Readiness Checklist & Classification

Every operational component is evaluated according to the four formal audit statuses:
- **`VERIFIED`**: Directly tested with evidence in the current workspace.
- **`PARTIALLY VERIFIED`**: Tested for local and mock execution paths; requires live staging infrastructure for full validation.
- **`BLOCKED`**: Requires missing external credentials or deployment platform resources.
- **`NOT TESTED`**: No adequate verification performed in this phase.

| Component / Operational Area | Audit Status | Evidence & Notes |
| :--- | :---: | :--- |
| **PostgreSQL Row-Level Security (RLS)** | `VERIFIED` | `FORCE ROW LEVEL SECURITY` active across all 7 tenant tables (`repositories`, `files`, `chunks`, `chat_sessions`, `messages`, `repository_policies`, `api_usage_ledger`). Connection pool tenant context is bound per-checkout via `SELECT set_config('app.current_user_id', :uid, true), set_config('app.is_superuser', :is_super, true)` and wiped on release. Zero cross-tenant data leakage proven under concurrency and adversarial penetration testing (`test_wave4_penetration_suite.py`, `test_csrf_and_rls_remediation.py`, `test_completion_and_auth_fixes.py`, plus CI zero-skip gate in `.github/workflows/ci-tests.yml`). |
| **Database Role Separation & Non-Superuser Execution** | `VERIFIED` | Application executes runtime queries under unprivileged role `codebase_app_role` (`NOBYPASSRLS`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`). Table ownership and DDL privileges are reserved strictly for the migration/owner role (`postgres` / `omgangwar` locally; `codebase_owner` in CI `.github/workflows/ci-tests.yml`). |
| **PostgreSQL TLS Enforcement & Hostname Verification** | `VERIFIED` | Staging and production configurations strictly enforce `POSTGRES_SSL_MODE=verify-full` with CA validation (`POSTGRES_CA_CERT_PATH`). Rejects untrusted certificates, hostname mismatches, and downgrade attempts without logging certificate material or credentials. Explicit development exception allows local testing. |
| **Connection Pool Resilience & 503 Retry-After** | `VERIFIED` | SQLAlchemy `AsyncAdaptedQueuePool` exhaustion returns HTTP 503 Service Unavailable with a standards-compliant `Retry-After: 5` header, preventing application crashes under severe database connection saturation. |
| **Distributed Rate Limiting (Account & IP)** | `VERIFIED` | Sliding-window rate limiter backed by PostgreSQL (`rate_limit_events`). Proven across independent operating system processes and application restarts. Authentication endpoints enforce dual-key limits (IP + keyed `HMAC-SHA256` account identifier via `compute_account_rate_limit_key`) preventing credential stuffing while protecting user privacy. |
| **Tamper-Evident Append-Only Audit Logging** | `VERIFIED` | Security-critical events (auth, credentials, budget caps, policy updates) emit structured records to `security_audit_logs` with actor attribution, client IP, and status. Table is protected by PostgreSQL trigger `trg_protect_security_audit_logs` preventing modification or deletion by the application role. |
| **Financial Ledger Immutability & Advisory Locks** | `VERIFIED` | `api_usage_ledger` protected by trigger `trg_protect_api_usage_ledger` (hardened in migration `d4e5f6a7b8c9` with NULL-safe `IS DISTINCT FROM`). Distributed transaction-scoped advisory locking (`pg_advisory_xact_lock`) eliminates multi-worker race conditions. Atomic state transitions (`reserved` $\rightarrow$ `dispatching` $\rightarrow$ `completed` / `uncertain`). |
| **Authoritative Token Preflight & Budget Enforcement** | `VERIFIED` | Authoritative preflight token counting via Google GenAI REST `count_tokens` required prior to billable provider dispatch (`generate_content`, `stream_generate_content`, `embed_content`, batch embeddings). Bounded by daily ($10), monthly ($50), and per-user ($2) hard spending caps. Missing preflight fails closed with HTTP 503. |
| **AI Spending Kill-Switch** | `VERIFIED` | `AI_SPENDING_KILL_SWITCH=true` continuously active in runtime configuration. Halts all provider dispatches with HTTP 503 before opening remote network connections. |
| **Crash-Safe Dispatch Recovery** | `VERIFIED` | `BudgetService.recover_stale_dispatches()` runs at startup and periodically every 60s with 300s TTL. Recovers stale dispatches to `uncertain` with advisory try-locking without releasing reservations to $0.00. Late completions reconcile authoritatively. |
| **Zero-Trust Credential Encryption & Rotation** | `VERIFIED` | User GitHub PATs encrypted using Fernet (AES-128-CBC + HMAC-SHA256) with PBKDF2 (100,000 rounds). Dual-key fallback supports zero-downtime key rotation via `CREDENTIAL_ENCRYPTION_KEY` and `OLD_CREDENTIAL_ENCRYPTION_KEY`. |
| **Log Sanitization & Secret Scrubbing** | `VERIFIED` | JSON logging formatters automatically redact GitHub PATs (`ghp_*`, `gho_*`, `github_pat_*`), Fernet ciphertext (`enc:v1:*`), Bearer tokens, DB credentials, and Google API keys. |
| **Archive Security & Zip-Slip Protection** | `VERIFIED` | Ingestion rejects Zip-Slip path traversal, symlinks, device files, archives $>200$ MB (`MAX_UPLOAD_SIZE_MB`), individual files $>25$ MB, $>5,000$ files, and extracted data $>250$ MB. |
| **Database Migrations (Alembic Head)** | `VERIFIED` | Head `d4e5f6a7b8c9` applied. `alembic check` reports zero unmigrated schema drift. |
| **Frontend Production Build & Security Headers** | `VERIFIED` | Next.js `15.5.29` builds cleanly (`npm run build`, `17/17` routes including `/icon.svg`). Zero secrets leaked in client bundle. `next.config.ts` disables `poweredByHeader` and image optimization (`images: { unoptimized: true }`); strict CSP, HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and `Permissions-Policy` headers are enforced in `backend/app/middleware/security_headers.py`. TypeScript `0` errors, ESLint `0` warnings/errors. |
| **Adversarial Penetration & PostgreSQL RLS Suites** | `VERIFIED` | `20` Wave 4 penetration scenarios in `backend/tests/test_wave4_penetration_suite.py` and `113` tests across all 8 PostgreSQL RLS/security suites enforced at `0` skips in `.github/workflows/ci-tests.yml`. |
| **Supply Chain & Dependency Security** | `VERIFIED` | `npm audit` and `npm audit --omit=dev` report `0` vulnerabilities (`cross-spawn` `7.1.2` & `dompurify` `3.5.1` in `6402a81`; `semver` `6.3.2`/`7.8.6` in `683af44`). Python `3.11.9` `backend/venv` + CI/Docker `pip-audit -r backend/requirements.txt` and full site-packages `pip-audit` report `0` fixable advisories (`dnspython 2.9.2` and `filelock 4.6.1` clean; `3` unpatched upstream advisories in `2` packages `python-jose 3.5.0`/`ecdsa 0.19.2` mitigated via `HS256` pinning and ignored in CI). |
| **Secret Scanning & Git Hygiene** | `VERIFIED` | Gitleaks directory scan and `scripts/secret_scan.py --check-repo` clean (`0` leaks). Pre-commit hook `.githooks/pre-commit` passes; tracked `.pyc` and `backend/venv` artifacts eliminated from git. |
| **Database Backup & Disaster Restore** | `PARTIALLY VERIFIED` | Documented and locally verified with `pg_dump` and `pg_restore` on isolated test database with RLS and index verification. Automated cloud backup orchestration pending cloud platform deployment. |
| **Live Multi-Node Cluster Orchestration** | `NOT TESTED` | Kubernetes ingress and multi-region read replica tests require live staging cluster. |
| **Automated CI Verification & CD Release Actions** | `PARTIALLY VERIFIED` | Automated CI test and security workflows (`.github/workflows/ci-tests.yml`, `.github/workflows/security-scan.yml`) enforce Python `3.11` Postgres RLS isolation, `alembic check`, `tsc`/`lint`/`build`, `gitleaks`, `pip-audit`, and `npm audit`; automated CD deployment and release-tag workflows remain intentionally disabled pending production authorization. |

---

## 2. Required Production Environment Variables

| Variable | Required | Description & Security Constraint | Example / Format |
| :--- | :---: | :--- | :--- |
| `ENVIRONMENT` | Yes | Must be set to `production` or `staging`. Enforces strict TLS and budget validation. | `production` |
| `DATABASE_URL` | Yes | Async PostgreSQL connection string. Must use unprivileged role (`codebase_app_role`). | `postgresql+asyncpg://<db_host>:5432/codebase_ai` (with `codebase_app_role` credentials) |
| `MIGRATION_DATABASE_URL` | Yes (Migrations) | Administrative/owner PostgreSQL connection string for `alembic upgrade head` & DDL. | `postgresql+asyncpg://<db_host>:5432/codebase_ai` (owner role) |
| `POSTGRES_SSL_MODE` | Yes (Prod/Staging) | PostgreSQL TLS verification mode. `verify-full` is mandatory in staging and production (`validate_production_configuration()`). | `verify-full` |
| `POSTGRES_CA_CERT_PATH` | Recommended / If Custom CA | Path to trusted CA certificate bundle for PostgreSQL server verification (validated to exist when set). | `/etc/ssl/certs/db-ca.crt` |
| `JWT_SECRET` | Yes | High-entropy secret for signing session JWTs ($\ge 32$ characters). | 32+ character random string |
| `JWT_ALGORITHM` | Yes | Algorithm for token signing. Defaults to `HS256`. | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Yes | Lifetime of session access tokens (`1440` default in `config.py`; `60` recommended in `.env.example`). | `60` |
| `CREDENTIAL_ENCRYPTION_KEY` | Yes | Primary Fernet key for encrypting GitHub tokens. **MUST NOT equal `JWT_SECRET`.** | 44-char base64 string (`Fernet.generate_key()`) |
| `OLD_CREDENTIAL_ENCRYPTION_KEY` | Optional | Secondary key during zero-downtime key rotation windows. | 44-char base64 string |
| `CORS_ORIGINS` | Yes | Comma-delimited list of authorized frontend origins. **Wildcard `*` is strictly prohibited in production.** | `https://codebase.ai,https://app.codebase.ai` |
| `FRONTEND_URL` | Yes | Base URL of frontend application for OAuth redirects. | `https://app.codebase.ai` |
| `GITHUB_CLIENT_ID` | Optional | OAuth App Client ID for GitHub login. | `Iv1.xxxxxxxxxxxx` |
| `GITHUB_CLIENT_SECRET` | Optional | OAuth App Client Secret for GitHub login. | Server-side secret |
| `GITHUB_REDIRECT_URI` | Optional | OAuth callback URL matching GitHub Developer Settings. | `https://api.codebase.ai/auth/github/callback` |
| `GEMINI_API_KEY` | Yes | Google Gemini API key for embeddings and Q&A inference. | Server-side secret |
| `AI_SPENDING_KILL_SWITCH` | Required | Master circuit breaker. Defaults to `true` (fail-safe). | `true` |
| `DEV_AUTO_VERIFY_USERS` | Yes (Prod: `false`) | Dev-only signup auto-verification flag; must be `false` in `production`, `staging`, and `audit`. | `false` |
| `SMTP_HOST` | Optional | SMTP server hostname for email verification and password reset emails. | `smtp.example.com` |
| `SMTP_PORT` | Optional | SMTP server port (defaults to `1025`; TLS configurable via `SMTP_USE_TLS`). | `587` |
| `SMTP_FROM` | Optional | Sender address for verification and reset emails. | `no-reply@codebase-ai.local` |
| `DAILY_AI_BUDGET_USD` | Yes (Prod) | Project-wide daily spending budget cap in USD. | `10.00` |
| `MONTHLY_AI_BUDGET_USD` | Yes (Prod) | Project-wide monthly spending budget cap in USD. | `50.00` |
| `USER_DAILY_AI_BUDGET_USD` | Yes (Prod) | Per-user daily spending quota in USD. | `2.00` |
| `MAX_REQUEST_ESTIMATED_COST_USD` | Yes (Prod) | Maximum allowed estimated cost for a single API request in USD. | `0.50` |
| `MAX_UPLOAD_SIZE_MB` | Yes | Maximum archive upload size in megabytes. Defaults to `200`. | `200` |
| `DELETE_UPLOADED_ZIP_AFTER_INDEXING` | Yes | Automatically deletes temporary upload archives after extraction. | `true` |
| `NEXT_PUBLIC_API_URL` | Yes (Frontend) | Public URL of backend API for frontend client requests. | `https://api.codebase.ai` |

---

## 3. Database Setup, Migration & Rollback Procedures

### 3.1 Initializing a Fresh Production Database

```bash
# 1. Ensure PostgreSQL instance has pgvector extension installed
# In Docker/Kubernetes, use the ankane/pgvector:latest or pgvector/pgvector:pg15 image

# 2. Run all migrations up to head (executed as database admin/owner role)
cd backend
./venv/bin/alembic upgrade head

# 3. Verify current revision
cd backend
./venv/bin/alembic current
# Output must show: d4e5f6a7b8c9 (head)

# 4. Verify no pending schema drift
./venv/bin/alembic check
# Output must show: No new upgrade operations detected.
```

### 3.2 Database Backup Procedure

```bash
# Logical backup using pg_dump with custom format (compressed)
pg_dump -h <db_host> -U postgres -d codebase_ai \
  --format=custom \
  --no-owner \
  --no-privileges \
  --file="codebase_ai_backup_$(date +%Y%m%d_%H%M%S).dump"
```

### 3.3 Database Restoration Procedure

```bash
# Restore to target database with clean table drops
pg_restore -h <target_host> -U postgres -d codebase_ai \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  "codebase_ai_backup_<timestamp>.dump"

# Run alembic upgrade head to guarantee any post-backup migrations are synchronized
alembic upgrade head
```

### 3.4 Alembic Down-Migration Limitations & Safe Rollback

> [!WARNING]
> Certain database hardening migrations introduced in Waves 2 and 3—specifically `FORCE ROW LEVEL SECURITY`, custom table ownership, and immutable database triggers on `api_usage_ledger` and `security_audit_logs`—cannot be automatically downgraded by an unprivileged application role.
>
> In the event of a rollback:
> 1. Administrative / superuser credentials (`postgres`) are strictly required.
> 2. Table-level RLS policies and triggers must be disabled explicitly before running `alembic downgrade`.
> 3. Standard disaster recovery should prioritize point-in-time recovery (PITR) or full backup restoration (`pg_restore`) over downward schema rollbacks.

---

## 4. Encryption Key Rotation Procedure

To rotate `CREDENTIAL_ENCRYPTION_KEY` with zero downtime:

1. **Generate New Key**:
   ```bash
   NEW_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
   ```
2. **Deploy Phase A (Dual-Key Window)**:
   - Set `OLD_CREDENTIAL_ENCRYPTION_KEY` to the current primary key.
   - Set `CREDENTIAL_ENCRYPTION_KEY` to `$NEW_KEY`.
   - Deploy backend. New credentials will be encrypted with `$NEW_KEY`; existing credentials will decrypt seamlessly via fallback to `OLD_CREDENTIAL_ENCRYPTION_KEY`.
3. **Re-Encrypt Existing Credentials**:
   ```bash
   cd backend
   python -m app.services.credential_migration
   ```
   *The migration utility decrypts any credential matching the old key and re-encrypts it under the new primary key with atomic batch commits.*
4. **Deploy Phase B (Retire Old Key)**:
   - Remove `OLD_CREDENTIAL_ENCRYPTION_KEY` from environment configuration.
   - Redeploy backend.

---

## 5. Resource Limits & Operational Safeguards

| Resource / Vector | Configured Limit | Mechanism & Protection |
| :--- | :--- | :--- |
| **Archive File Size** | 200 MB | Rejected at HTTP boundary with `413 Request Entity Too Large`. Chunked streaming prevents disk saturation. |
| **Uncompressed Extraction** | 250 MB total | Zip-bomb safeguard (`MAX_TOTAL_UNCOMPRESSED_BYTES`): extraction truncates if total uncompressed bytes exceed 250 MB (25 MB per file; `MAX_DECOMPRESSION_RATIO = 100`). |
| **Archive File Count** | 5,000 files | Prevents inode exhaustion (`MAX_TOTAL_FILES = 5000`; `MAX_NESTING_DEPTH = 10`). |
| **Zip-Slip Traversal** | Canonical path check | Absolute paths, `../`, and symlinks are rejected via `is_safe_zip_path` and `is_zip_symlink`. |
| **Unified Diff Payload** | 500 KB | Reject pull request or manual diffs larger than 500 KB to avoid AST engine timeouts. |
| **Change-Set Changed Files** | 50 files | Limits downstream dependency expansion to bounded blast radius. |
| **Gemini Batch Embeddings** | 15 chunks / batch | Paced with 4-second delays to honor API quotas; bounded to `MAX_INDEXING_CHUNKS_PER_RUN = 500`; automatic vector deduplication across identical content. |
| **Gemini API Backoff** | Exponential (15s–75s) | Up to 10 retry attempts with Tenacity on transient provider errors (embedding batches). |
| **Concurrent Indexing Guard** | Single active indexer | Reindexing an actively processing repository returns `409 Conflict`. |
| **Readiness Check Timeout** | 3.0 seconds | Prevents container orchestrator thread starvation during database network partitions. |
| **Connection Pool Timeout** | 30 seconds (`DB_POOL_TIMEOUT`) | Fast failover returning HTTP 503 with `Retry-After: 5` on `AsyncAdaptedQueuePool` `TimeoutError`. |

---

## 6. Verification Audit Summary (Reconciled Release Candidate `ae2c162`)

- **Total Backend Test Suite:** **410 passed, 0 skipped, 0 failed** on Python `3.11.9` `backend/venv` (`68.57s` `-q` / `70.62s` `-rs --tb=short` with `AI_SPENDING_KILL_SWITCH=true`, `GEMINI_API_KEY=""`, including `683af44` `CostCalculationResult` Python 3.11 `default_factory` fix; `409 passed, 1 skipped` on clean CI DB `codebase_ai_test` where `test_architecture_comparison.py:503` skips absent sample repos).
  - Historical Wave 4 baseline (`6453818`): 377 unit/integration + 20 Wave 4 adversarial = 397 passing tests.
  - CI PostgreSQL RLS & Security Isolation gate (`.github/workflows/ci-tests.yml`, Python `3.11`, `pgvector/pgvector:pg15`, unprivileged `codebase_app_role`): **113 passed, 0 skipped, 0 failed, 0 errors** across all 8 security/RLS test modules enforced via JUnit XML.
- **Alembic Migration Verification:** Migration head `d4e5f6a7b8c9` (`d4e5f6a7b8c9_add_user_profile_tokens_and_ledger_fix.py`), zero schema drift (`alembic check`).
- **Frontend Compilation:** TypeScript validation clean (`npx tsc --noEmit`, 0 errors).
- **Frontend Code Quality:** ESLint zero errors and zero warnings (`npm run lint`).
- **Production Build:** Next.js `15.5.29` production build succeeded across all `17/17` routes including `/icon.svg` (`npm run build`).
- **Docker Compose, Playwright E2E & Mailpit Verification (`a619ac5` & `ae2c162`):**
  - `10/10` Playwright E2E pass across Desktop `1440x900` + Mobile `390x844`, Light & Dark modes (`/icon.svg` `200`, Workspace Search `GET /search` `200` + `SourceViewerModal` jump, `GlobalSearch` `Cmd+K`, clean DB teardown).
  - `backend/Dockerfile` (`PYTHONUSERBASE=/home/appuser/.local` in `ae2c162`): full Docker Compose build (`Python 3.11.18`, `Node v20.19.2`, `uid=10001(appuser)`), pgvector startup, 17 Alembic migrations (`bed1659d7368 -> d4e5f6a7b8c9`), `codebase_app_role` RLS, production TLS fail-closed check, Next.js + Playwright Chrome connectivity against containerized backend, and live Mailpit verification + password-reset email delivery verified with clean teardown.
- **Supply Chain Security:**
  - `npm audit` and `npm audit --omit=dev`: **0 vulnerabilities** (`cross-spawn` `7.1.2` and `dompurify` `3.5.1` in `6402a81`; safe `semver` `6.3.2`/`7.8.6` bump in `683af44`).
  - Python `3.11.9` `backend/venv` + CI/Docker (`backend/Dockerfile` `python:3.11-slim`, `.github/workflows/security-scan.yml` Python `3.11`): both `pip-audit -r backend/requirements.txt` and full site-packages `pip-audit` return **0 fixable advisories** (`dnspython 2.9.2` and `filelock 4.6.1` clean; `email-validator>=2.2.0` included; `google-genai==2.10.0` preserved) and **3 unpatched upstream advisories in 2 packages** (`python-jose 3.5.0` `PYSEC-2026-4298` and `ecdsa 0.19.2` `PYSEC-2026-1325` x2, mitigated via `HS256` pinning and ignored in CI via `--ignore-vuln PYSEC-2026-4298 --ignore-vuln PYSEC-2026-1325`).
- **Secret Hygiene & Static Scans:**
  - `bash .githooks/pre-commit`: **passed**.
  - Gitleaks directory scan (`gitleaks dir --verbose --no-banner .`): **0 leaks found**.
  - Custom repository scanner (`python3 scripts/secret_scan.py --check-repo`): **0 leaks found**.
  - Tracked `.pyc` bytecode and `backend/venv` files: **Cleaned from Git index**.
- **Financial Safety:** `AI_SPENDING_KILL_SWITCH=true` continuously active in runtime configuration. No paid Gemini dispatches permitted.
- **Git State & Lineage:** Local `main` preserved untouched at `e37b415f8b4cb8e4396806265840be496a901317`. Remote `origin/main` (`origin/HEAD`) is untouched at `f9aa22ab176cff9d7792fdbd03580276dfc9d213` (`Update project title in README.md`, 1 commit ahead of local `main`) and already merged into `security/dependency-remediation` via `628cda05f5ac07ad5a01daef9d4dac5846968590`. Pre-push `origin/security/dependency-remediation` sits at `bcf2a1b715622d8c324ad0d8796d7bc6fdf95da0`, followed on `security/dependency-remediation` by `a77f711`, `4a7ea51`, `569180d`, `361b7a5`, `808ccab`, `688f139`, `6402a81`, `a619ac5`, `683af44`, `ae2c162`, initial doc reconciliation `c5b5b51`, and this final release documentation sync commit atop `c5b5b51`.
