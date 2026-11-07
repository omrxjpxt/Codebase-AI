# CodeBase AI — Release Readiness, Security & Operational Safety Audit

**Date of Audit:** November 6, 2026  
**Audit Scope:** Final Frozen Release Candidate — Post Waves 1, 2, 3, 3.1, 4 & Final Dependency Remediation  
**Target Integration Branch:** `security/dependency-remediation` (HEAD `6453818`, derived from `security/remediation-wave-3`)  
**Frozen Baseline:** `main` at `e37b415` (`v0.9.0-rc1`)  
**Alembic Migration Head:** `c3d4e5f6a7b8` (`c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py`)  
**Test Suite Status:** 397 total tests passing (377 backend unit/integration tests + 20 Wave 4 adversarial penetration tests; 100% pass rate)  
**Frontend Status:** Next.js 15.3.3 production build clean (11/11 routes), TypeScript 0 errors, ESLint 0 errors  
**Dependency Audit Status:** npm audit: 0 advisories; pip-audit: 0 patched advisories (3 documented unpatched upstream with active architectural mitigations)  
**Secret Scanning Status:** Gitleaks commit & directory scan clean (0 leaks); `secret_scan.py` clean (0 leaks)  

---

## 1. Release Readiness Checklist & Classification

Every operational component is evaluated according to the four formal audit statuses:
- **`VERIFIED`**: Directly tested with evidence in the current workspace.
- **`PARTIALLY VERIFIED`**: Tested for local and mock execution paths; requires live staging infrastructure for full validation.
- **`BLOCKED`**: Requires missing external credentials or deployment platform resources.
- **`NOT TESTED`**: No adequate verification performed in this phase.

| Component / Operational Area | Audit Status | Evidence & Notes |
| :--- | :---: | :--- |
| **PostgreSQL Row-Level Security (RLS)** | `VERIFIED` | `FORCE ROW LEVEL SECURITY` active across all tenant tables (`repositories`, `files`, `chunks`, `chat_sessions`, `messages`, `policies`, `change_sets`, `architecture_comparisons`). Connection pool tenant context is bound per-checkout via `SELECT set_config('app.current_user_id', :uid, true)` and wiped on release. Zero cross-tenant data leakage proven under concurrency and adversarial penetration testing (`test_wave4_penetration_suite.py`, `test_csrf_and_rls_remediation.py`). |
| **Database Role Separation & Non-Superuser Execution** | `VERIFIED` | Application executes runtime queries under unprivileged role `codebase_app_role` (`NOBYPASSRLS`, `NOSUPERUSER`). Table ownership and DDL privileges are reserved strictly for the migration/admin role (`postgres`). |
| **PostgreSQL TLS Enforcement & Hostname Verification** | `VERIFIED` | Staging and production configurations strictly enforce TLS certificate verification and hostname matching (`sslmode=verify-full`). Rejects untrusted certificates, hostname mismatches, and downgrade attempts without logging certificate material or credentials. Explicit development exception allows local testing. |
| **Connection Pool Resilience & 503 Retry-After** | `VERIFIED` | SQLAlchemy `AsyncAdaptedQueuePool` exhaustion returns HTTP 503 Service Unavailable with a standards-compliant `Retry-After: 5` header, preventing application crashes under severe database connection saturation. |
| **Distributed Rate Limiting (Account & IP)** | `VERIFIED` | Token-bucket rate limiter backed by PostgreSQL (`rate_limit_buckets`). Proven across independent operating system processes and application restarts. Authentication endpoints enforce dual-key limits (IP + SHA-256 hashed account identifier) preventing credential stuffing while protecting user privacy. |
| **Tamper-Evident Append-Only Audit Logging** | `VERIFIED` | Security-critical events (auth, credentials, budget caps, policy updates) emit structured records to `audit_logs` with actor attribution, client IP, and status. Table is protected by PostgreSQL trigger `trg_audit_logs_append_only` preventing modification or deletion by the application role. |
| **Financial Ledger Immutability & Advisory Locks** | `VERIFIED` | `api_usage_ledger` protected by trigger `trg_api_usage_ledger_immutable`. Distributed transaction-scoped advisory locking (`pg_advisory_xact_lock`) eliminates multi-worker race conditions. Atomic state transitions (`reserved` $\rightarrow$ `dispatching` $\rightarrow$ `completed` / `uncertain`). |
| **Authoritative Token Preflight & Budget Enforcement** | `VERIFIED` | Authoritative preflight token counting via Google GenAI REST `count_tokens` required prior to billable provider dispatch (`generate_content`, `stream_generate_content`, `embed_content`, batch embeddings). Bounded by daily ($10), monthly ($50), and per-user ($2) hard spending caps. Missing preflight fails closed with HTTP 503. |
| **AI Spending Kill-Switch** | `VERIFIED` | `AI_SPENDING_KILL_SWITCH=true` continuously active in runtime configuration. Halts all provider dispatches with HTTP 503 before opening remote network connections. |
| **Crash-Safe Dispatch Recovery** | `VERIFIED` | `BudgetService.recover_stale_dispatches()` runs at startup and periodically every 60s with 300s TTL. Recovers stale dispatches to `uncertain` with advisory try-locking without releasing reservations to $0.00. Late completions reconcile authoritatively. |
| **Zero-Trust Credential Encryption & Rotation** | `VERIFIED` | User GitHub PATs encrypted using Fernet (AES-128-CBC + HMAC-SHA256) with PBKDF2 (100,000 rounds). Dual-key fallback supports zero-downtime key rotation via `CREDENTIAL_ENCRYPTION_KEY` and `OLD_CREDENTIAL_ENCRYPTION_KEY`. |
| **Log Sanitization & Secret Scrubbing** | `VERIFIED` | JSON logging formatters automatically redact GitHub PATs (`ghp_*`, `gho_*`, `github_pat_*`), Fernet ciphertext (`enc:v1:*`), Bearer tokens, DB credentials, and Google API keys. |
| **Archive Security & Zip-Slip Protection** | `VERIFIED` | Ingestion rejects Zip-Slip path traversal, symlinks, device files, archives $>200$ MB, and extracted data $>500$ MB. |
| **Database Migrations (Alembic Head)** | `VERIFIED` | Head `c3d4e5f6a7b8` applied. `alembic check` reports zero unmigrated schema drift. |
| **Frontend Production Build & Security Headers** | `VERIFIED` | Next.js 15.3.3 builds cleanly (`npm run build`, 11/11 routes). Zero secrets leaked in client bundle. Strict CSP, HSTS, X-Content-Type-Options, X-Frame-Options headers active in `next.config.ts`. TypeScript 0 errors, ESLint 0 errors. |
| **Adversarial Penetration Testing (Wave 4)** | `VERIFIED` | 20 comprehensive penetration test scenarios across 7 threat domains passing 100% in `backend/tests/test_wave4_penetration_suite.py`. |
| **Supply Chain & Dependency Security** | `VERIFIED` | npm audit reports 0 advisories. pip-audit reports 0 patched vulnerabilities (3 unpatched upstream packages documented with active mitigations). |
| **Secret Scanning & Git Hygiene** | `VERIFIED` | Gitleaks commit history and directory scan clean (0 leaks). Repository scanner `scripts/secret_scan.py` clean (0 leaks). Tracked `.pyc` files eliminated from git. |
| **Database Backup & Disaster Restore** | `PARTIALLY VERIFIED` | Documented and locally verified with `pg_dump` and `pg_restore` on isolated test database with RLS and index verification. Automated cloud backup orchestration pending cloud platform deployment. |
| **Live Multi-Node Cluster Orchestration** | `NOT TESTED` | Kubernetes ingress and multi-region read replica tests require live staging cluster. |
| **Automated CI/CD Release Actions** | `BLOCKED` | Automated GitHub Actions deployment workflows and release tags are intentionally disabled pending production authorization. |

---

## 2. Required Production Environment Variables

| Variable | Required | Description & Security Constraint | Example / Format |
| :--- | :---: | :--- | :--- |
| `ENVIRONMENT` | Yes | Must be set to `production` or `staging`. Enforces strict TLS and budget validation. | `production` |
| `DATABASE_URL` | Yes | Async PostgreSQL connection string. Must use unprivileged role (`codebase_app_role`). | `postgresql+asyncpg://<db_host>:5432/codebase_db (with codebase_app_role credentials)` |
| `DATABASE_SSL_CERT_PATH` | Yes (Prod) | Path to trusted CA certificate bundle for server verification. | `/etc/ssl/certs/db-ca.crt` |
| `JWT_SECRET` | Yes | High-entropy secret for signing session JWTs ($\ge 32$ characters). | 32+ character random string |
| `JWT_ALGORITHM` | Yes | Algorithm for token signing. Defaults to `HS256`. | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Yes | Lifetime of session access tokens. Recommended: 60 minutes. | `60` |
| `CREDENTIAL_ENCRYPTION_KEY` | Yes | Primary Fernet key for encrypting GitHub tokens. **MUST NOT equal `JWT_SECRET`.** | 44-char base64 string (`Fernet.generate_key()`) |
| `OLD_CREDENTIAL_ENCRYPTION_KEY` | Optional | Secondary key during zero-downtime key rotation windows. | 44-char base64 string |
| `CORS_ORIGINS` | Yes | Comma-delimited list of authorized frontend origins. **Wildcard `*` is strictly prohibited in production.** | `https://codebase.ai,https://app.codebase.ai` |
| `FRONTEND_URL` | Yes | Base URL of frontend application for OAuth redirects. | `https://app.codebase.ai` |
| `GITHUB_CLIENT_ID` | Optional | OAuth App Client ID for GitHub login. | `Iv1.xxxxxxxxxxxx` |
| `GITHUB_CLIENT_SECRET` | Optional | OAuth App Client Secret for GitHub login. | Server-side secret |
| `GITHUB_REDIRECT_URI` | Optional | OAuth callback URL matching GitHub Developer Settings. | `https://api.codebase.ai/auth/github/callback` |
| `GEMINI_API_KEY` | Yes | Google Gemini API key for embeddings and Q&A inference. | Server-side secret |
| `AI_SPENDING_KILL_SWITCH` | Required | Master circuit breaker. Defaults to `true` (fail-safe). | `true` |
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
# Output must show: c3d4e5f6a7b8 (head)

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
> Certain database hardening migrations introduced in Waves 2 and 3—specifically `FORCE ROW LEVEL SECURITY`, custom table ownership reassignment to `codebase_app_role`, and immutable database triggers on `api_usage_ledger` and `audit_logs`—cannot be automatically downgraded by an unprivileged application role.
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
| **Uncompressed Extraction** | 500 MB total | Zip-bomb safeguard: extraction truncates if total uncompressed bytes exceed 500 MB. |
| **Archive File Count** | 10,000 files | Prevents inode exhaustion. |
| **Zip-Slip Traversal** | Canonical path check | Absolute paths, `../`, and symlinks are rejected via `is_safe_zip_path` and `is_zip_symlink`. |
| **Unified Diff Payload** | 500 KB | Reject pull request or manual diffs larger than 500 KB to avoid AST engine timeouts. |
| **Change-Set Changed Files** | 50 files | Limits downstream dependency expansion to bounded blast radius. |
| **Gemini Batch Embeddings** | 15 chunks / batch | Paced with 4-second delays to honor API quotas; automatic vector deduplication across identical content. |
| **Gemini API Backoff** | Exponential (15s–75s) | Up to 10 retry attempts with Tenacity on 429 and 5xx transient provider errors. |
| **Concurrent Indexing Guard** | Single active indexer | Reindexing an actively processing repository returns `409 Conflict`. |
| **Readiness Check Timeout** | 3.0 seconds | Prevents container orchestrator thread starvation during database network partitions. |
| **Connection Pool Timeout** | 5.0 seconds | Fast failover returning HTTP 503 with `Retry-After: 5` on pool saturation. |

---

## 6. Verification Audit Summary (Final Release Candidate)

- **Total Test Suites Passing:** **397 / 397 tests (100%)**
  - Backend unit and integration suite: **377 passing** in 91.12s across 25 test modules.
  - Wave 4 independent adversarial penetration suite: **20 passing** in 1.13s across 7 threat domains.
- **Alembic Migration Verification:** Migration head `c3d4e5f6a7b8`, zero schema drift (`alembic check`).
- **Frontend Compilation:** TypeScript validation clean (`tsc --noEmit`, 0 errors).
- **Frontend Code Quality:** ESLint zero errors (`npm run lint`).
- **Production Build:** Next.js 15.3.3 production build succeeded for all 11 static and dynamic routes (`npm run build`, compiled in 2.6s).
- **Supply Chain Security:**
  - npm audit: **0 advisories** (clean).
  - pip-audit: **0 patched vulnerabilities** (3 unpatched upstream packages documented: `python-jose`/`ecdsa` GHSA-c3gm-wh55-m8c3 and `dnspython` CVE-2026-0994; mitigated via HS256 algorithm pinning and parameterized ORM sessions).
- **Secret Hygiene & Static Scans:**
  - Gitleaks git history scan: **0 leaks found**.
  - Gitleaks directory scan: **0 leaks found**.
  - Custom repository scanner (`scripts/secret_scan.py`): **0 leaks found**.
  - Tracked `.pyc` bytecode files: **Cleaned from Git index**.
- **Financial Safety:** `AI_SPENDING_KILL_SWITCH=true` continuously active in runtime environment. No paid Gemini dispatches permitted.
- **Git State:** `main` preserved untouched at `e37b415`. Integration branch `security/dependency-remediation` cleanly tracks all remediation waves.
