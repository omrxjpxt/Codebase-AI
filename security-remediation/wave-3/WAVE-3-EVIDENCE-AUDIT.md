# CodeBase AI — Wave 3 Completion Evidence Audit
## Read-Only Defensive Audit & Verification of Wave 3 Security Implementation

**Date:** 2026-11-05  
**Auditor:** Independent Security Verification Specialist (Agent F)  
**Branch:** `security/remediation-wave-3`  
**Current HEAD:** `0bc5ee3` (`feat(security): complete Wave 3 defense-in-depth hardening and rate limiting`)  
**Frozen Baseline:** `v0.9.0-rc1` (preserved and untouched at `e37b415`)  
**AI Spending Kill Switch:** `AI_SPENDING_KILL_SWITCH=true`  
**Mode:** Strict Read-Only Audit (Zero application source code modifications)  

---

## Executive Summary Matrix

| # | Requirement | Implementation Location | Verification Command / Test | Actual Result | Status | Remaining Security Risk |
| :- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | PostgreSQL TLS enforcement, certificate validation & connection pool | `database.py:12-31`, `config.py:10-15` | `pg_stat_ssl` query & `test_database_timeouts_configured` | Pool settings & timeouts verified; `pg_stat_ssl.ssl` is `False` | **Partially Verified** | Database connection lacks `sslmode=require` / certificate validation; unencrypted TCP transport if DB URL lacks SSL parameters. |
| **2** | Connection pool exhaustion behavior | `database.py:28-30`, `config.py:12-14` | Concurrent session saturation script (`5 workers / 3 connections`) | Blocked for `pool_timeout=1s`, raised `sqlalchemy.exc.TimeoutError` | **Partially Verified** | Pool exhaustion in production causes incoming requests to hang for 30s and return HTTP 500 rather than a graceful HTTP 503 / `Retry-After`. |
| **3** | Backup restoration on isolated database (RLS & indexes) | `security-remediation/05-ROLLBACK-AND-RECOVERY-PLAN.md` | `pg_dump` & `pg_restore` into `codebase_ai_backup_test` | All 7 tenant tables retained RLS & FORCE RLS; 30 indexes, triggers, & functions restored | **Verified** | No automated recurring backup/restore verification pipeline in CI/CD. |
| **4** | Alembic rollback / recovery behavior | `c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py:184-214` | `alembic downgrade -1` & `alembic upgrade head` | Both completed with exit code 0; tables, triggers, and indexes dropped and recreated cleanly | **Verified (with limitation)** | `downgrade()` does not revert RLS policy syntax back to Wave 2; `codebase_ai_current_user_uuid()` remains defined. |
| **5** | Distributed rate limiting across OS processes & restarts | `rate_limiter.py:27-142`, `rate_limit_events` table | Multi-OS-process execution script & application restart simulation | Requests 1–3 allowed; request 4 (separate OS process) blocked (HTTP 429); request 5 (restarted process) blocked (HTTP 429) | **Verified** | PostgreSQL advisory locks use `hashtext(:key)` (32-bit hash collision possibility). |
| **6** | Account-level and IP-level rate limiting | `auth.py:35, 81, 423`, `chat.py:171` | Static router inspection & key analysis | `/chat/ask` keys on `user.id`; `/auth/*` keys exclusively on `client_ip` | **Partially Verified** | Dual/composite rate limiting (both account-level AND IP-level on `/auth/login`) is **not implemented**; vulnerable to distributed credential stuffing from botnets. |
| **7** | Audit log access permissions, attribution, retention & redaction | `audit_logger.py:12-120`, `c3d4e5f6a7b8`, `audit.py` | `test_audit_sensitive_data_redaction`, `test_audit_log_append_only_trigger` | Permissions, attribution, and redaction verified; log retention/archiving is absent | **Partially Verified** | Table `security_audit_logs` grows indefinitely; trigger blocks `DELETE`, requiring superuser maintenance to prune. |
| **8** | CI/CD behavior for untrusted PRs & unauthorized deployments | `.github/workflows/security-scan.yml`, `secret-scanning.yml` | Workflow permission and trigger inspection | Pinned actions, `contents: read`, safe `pull_request` trigger, zero deployment workflows | **Verified** | Absence of automated CD pipeline means deployment security depends on manual operator discipline. |
| **9** | Branch protection and required security checks | `.githooks/pre-commit`, `.github/workflows/` | `git config core.hooksPath` & pre-commit test | Local pre-commit hooks active; CI status checks defined; remote GitHub branch protection cannot be verified locally | **Partially Verified** | GitHub branch protection rules are not codified as repo configuration; direct pushes possible if not enforced on remote. |
| **10** | SECURITY DEFINER function permissions & unauthorized invocation | `b2c3d4e5f6a7`, `c3d4e5f6a7b8` | `test_initial_gate_security_definer_function_privileges` & unprivileged role execution | PUBLIC revoked; `test_unauth_invoker` blocked with `InsufficientPrivilegeError` | **Verified** | None. Pinned trusted `search_path`, schema-qualified references, strict role ACL. |
| **11** | Tenant isolation in vector retrieval under runtime role | `c3d4e5f6a7b8`, `retrieval_service.py:23-65` | `codebase_app_role` cross-tenant vector cosine distance test | User A query returned 1 chunk; User B query on User A repo returned 0 chunks (RLS blocked) | **Verified** | None. Row Level Security filters vector embeddings at the PostgreSQL engine level. |

---

## Detailed Requirement Evaluations

### 1. PostgreSQL TLS Enforcement, Certificate Validation & Connection Pool Settings
- **Implementation Location:**
  - Connection Pool: [`backend/app/db/database.py`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/db/database.py#L19-L33)
  - Timeouts: [`backend/app/db/database.py`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/db/database.py#L12-L17)
  - Configuration Defaults: [`backend/app/core/config.py`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/core/config.py#L10-L15)
- **Executed Command / Test:**
  - Automated test: `venv/bin/pytest tests/test_wave3_security_verification.py::test_database_timeouts_configured` (PASSED)
  - Database query:
    ```sql
    SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid();
    SHOW statement_timeout;
    SHOW idle_in_transaction_session_timeout;
    ```
- **Actual Result:**
  - `statement_timeout`: `30s` (30,000ms)
  - `idle_in_transaction_session_timeout`: `1min` (60,000ms)
  - Connection Pool: `AsyncAdaptedQueuePool` (`pool_size=20`, `max_overflow=10`, `pool_timeout=30`, `pool_recycle=1800`, `pool_pre_ping=True`)
  - `pg_stat_ssl.ssl`: `False` (Unencrypted TCP connection on localhost)
  - Code inspection of `database.py` and `config.py` confirms that neither `sslmode=require`, `sslmode=verify-full`, nor an explicit `ssl.SSLContext` is injected into `connect_args`.
- **Status:** **Partially Verified** (Connection pooling and statement timeouts verified; TLS enforcement and certificate validation **NOT IMPLEMENTED**).
- **Remaining Security Risk:** In cloud environments, if `DATABASE_URL` is configured without explicit query parameters (e.g. `?ssl=require`), database traffic travels over unencrypted TCP, exposing tenant repositories, authentication tokens, and user credentials to network interception.

---

### 2. Connection Pool Exhaustion Behavior
- **Implementation Location:**
  - Production Pool: [`backend/app/db/database.py`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/db/database.py#L28-L30)
  - Test Pool Override: [`backend/app/db/database.py`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/db/database.py#L25-L26) (`poolclass = NullPool`)
- **Executed Command / Test:**
  - Concurrency saturation test with `pool_size=2`, `max_overflow=1`, and `pool_timeout=1.0s`, launching 5 concurrent asynchronous queries holding connections for 1.5s via `SELECT pg_sleep(1.5)`.
- **Actual Result:**
  - Workers 1–3 successfully acquired connections and executed.
  - Workers 4 and 5 blocked for exactly 1.0s and raised:
    `sqlalchemy.exc.TimeoutError: QueuePool limit of size 2 overflow 1 reached, connection timed out, timeout 1.00`
  - In existing test suites, connection pool exhaustion is **NOT TESTED** because tests execute with `NullPool`.
- **Status:** **Partially Verified** (Pool exhaustion behavior verified empirically via script; not covered in automated test harness).
- **Remaining Security Risk:** FastAPI lacks a global exception handler for `sqlalchemy.exc.TimeoutError`. Under pool exhaustion, client requests will hang for `DB_POOL_TIMEOUT` (30 seconds) and terminate with an unhandled HTTP 500 error rather than a standardized HTTP 503 Service Unavailable with a `Retry-After` header.

---

### 3. Backup Restoration Using an Isolated Test Database
- **Implementation Location:**
  - Procedures: [`security-remediation/05-ROLLBACK-AND-RECOVERY-PLAN.md`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-remediation/05-ROLLBACK-AND-RECOVERY-PLAN.md#L14-L25)
- **Executed Command / Test:**
  ```bash
  createdb codebase_ai_backup_test
  pg_dump -d codebase_ai --format=custom -f /tmp/codebase_ai_wave3_backup.dump
  pg_restore -d codebase_ai_backup_test /tmp/codebase_ai_wave3_backup.dump
  ```
- **Actual Result:**
  - `pg_dump` and `pg_restore` completed cleanly with exit code 0.
  - Inspection of `codebase_ai_backup_test` verified:
    - **RLS Status:** All 7 tenant tables (`api_usage_ledger`, `chat_sessions`, `chunks`, `files`, `messages`, `repositories`, `repository_policies`) have `relrowsecurity = True` and `relforcerowsecurity = True`.
    - **Triggers:** Restored `trg_protect_api_usage_ledger` and `trg_protect_security_audit_logs`.
    - **Indexes:** All 30 indexes restored, including foreign key indexes and `idx_chunks_embedding_hnsw` on `chunks USING hnsw (embedding vector_cosine_ops)`.
    - **Functions:** Restored `codebase_ai_current_user_uuid` and `codebase_ai_get_global_spending` (`prosecdef = True`).
- **Status:** **Verified**.
- **Remaining Security Risk:** Backup restoration was verified empirically for this audit; however, no automated recurring backup verification drill is codified in CI/CD.

---

### 4. Alembic Rollback / Recovery Behavior
- **Implementation Location:**
  - Migration downgrade function: [`backend/alembic/versions/c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/alembic/versions/c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py#L184-L214)
- **Executed Command / Test:**
  ```bash
  createdb codebase_ai_migration_test -T codebase_ai
  alembic downgrade -1
  alembic upgrade head
  dropdb codebase_ai_migration_test
  ```
- **Actual Result:**
  - `alembic downgrade -1`: Downgraded cleanly from `c3d4e5f6a7b8` to `b2c3d4e5f6a7`. Tables `security_audit_logs` and `rate_limit_events`, indexes, triggers, and permissions were dropped.
  - `alembic upgrade head`: Re-upgraded cleanly back to `c3d4e5f6a7b8`.
  - Schema drift check: `alembic check` reports zero drift ("No new upgrade operations detected").
- **Status:** **Verified (with documented limitation)**.
- **Remaining Security Risk:** The `downgrade()` function drops Wave 3 artifacts, but does not revert the RLS policies back to the legacy Wave 2 syntax, nor does it drop `codebase_ai_current_user_uuid()`. While this leaves the database in a functional state, an exact 1:1 schema reversal to Wave 2 is not achieved on downgrade.

---

### 5. Distributed Rate Limiting Across OS Processes & Application Restarts
- **Implementation Location:**
  - Class: [`backend/app/core/rate_limiter.py`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/core/rate_limiter.py#L27-L142) (`DistributedRateLimiter`)
  - Storage: PostgreSQL table `rate_limit_events (key, created_at, expires_at)`
  - Concurrency Lock: `SELECT pg_advisory_xact_lock(hashtext(:key))`
- **Executed Command / Test:**
  - Script executing 4 distinct OS subprocesses against a shared test key (`max_requests=3, window_seconds=10`):
    - Subprocess 1: Request 1 -> `ALLOWED`
    - Subprocess 1: Request 2 -> `ALLOWED`
    - Subprocess 2 (independent OS process): Request 3 -> `ALLOWED`
    - Subprocess 3 (independent OS process): Request 4 -> `BLOCKED_429: Retry-After=8`
    - Subprocess 4 (restarted process): Request 5 -> `BLOCKED_429: Retry-After=7`
  - Concurrency test: `tests/test_wave3_security_verification.py::test_distributed_rate_limiter_concurrency` (10 simultaneous tasks: exactly 5 allowed, 5 blocked).
- **Status:** **Verified**.
- **Remaining Security Risk:** Key locking relies on PostgreSQL 32-bit `hashtext(:key)`. Hash collisions between different keys are theoretically possible ($1 \text{ in } 2^{32}$), which would cause temporary mutual serialization between colliding keys, though not incorrect request counts.

---

### 6. Account-Level as well as IP-Level Rate Limiting
- **Implementation Location:**
  - Registration: [`backend/app/api/routers/auth.py:35`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/api/routers/auth.py#L35) (`auth_register_limiter.check_async(client_ip)`)
  - Login: [`backend/app/api/routers/auth.py:81`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/api/routers/auth.py#L81) (`auth_login_limiter.check_async(client_ip)`)
  - OAuth Confirm Link: [`backend/app/api/routers/auth.py:423`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/api/routers/auth.py#L423) (`oauth_confirm_limiter.check_async(client_ip)`)
  - Chat Ask: [`backend/app/api/routers/chat.py:171`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/api/routers/chat.py#L171) (`api_chat_limiter.check_async(str(current_user.id))`)
- **Executed Command / Test:**
  - Source code inspection of endpoint parameter invocations.
- **Actual Result:**
  - Account-level rate limiting exists exclusively on `/repositories/chat-sessions/{session_id}/ask` (keyed by `current_user.id`).
  - IP-level rate limiting exists exclusively on `/auth/login`, `/auth/register`, and `/auth/confirm-link` (keyed by `client_ip`).
  - Dual/composite rate limiting (e.g. limiting `/auth/login` by BOTH IP AND account/email `form_data.username`) is **NOT IMPLEMENTED**.
- **Status:** **Partially Verified / Gap Identified**.
- **Remaining Security Risk:** An attacker mounting a distributed credential-stuffing or password-spraying attack against a single target account (e.g. an admin account) using rotating proxy IPs will bypass the IP rate limiter, as each proxy IP receives its own quota of 5 attempts.

---

### 7. Audit Log Access Permissions, Actor Attribution, Retention & Credential Redaction
- **Implementation Location:**
  - Redaction & Logger: [`backend/app/core/audit_logger.py:12-120`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/core/audit_logger.py#L12-L120)
  - Model & Schema: [`backend/app/models/audit.py:10-25`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/models/audit.py#L10-L25)
  - Immutability Trigger: [`backend/alembic/versions/c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py:158-177`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/alembic/versions/c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py#L158-L177)
- **Executed Command / Test:**
  - `tests/test_wave3_security_verification.py::test_audit_sensitive_data_redaction` (PASSED)
  - `tests/test_wave3_security_verification.py::test_audit_log_append_only_trigger` (PASSED)
  - Database permission query:
    ```sql
    SELECT grantee, privilege_type FROM information_schema.role_table_grants WHERE table_name = 'security_audit_logs';
    ```
- **Actual Result:**
  - **Permissions:** `codebase_app_role` has `SELECT` and `INSERT`. `UPDATE` and `DELETE` are revoked from both `codebase_app_role` and `PUBLIC`. Trigger `trg_protect_security_audit_logs` raises an exception on any `UPDATE` or `DELETE`. No client API endpoint exposes the audit logs.
  - **Attribution:** Records `actor_id`, `actor_ip`, `request_id`, `resource_type`, `resource_id`.
  - **Redaction:** Automatically scrubs keys matching `password`, `token`, `secret`, `authorization`, `cookie`, `session_id`, `api_key`, and removes raw PEM private keys and JWT strings.
  - **Retention:** **NOT IMPLEMENTED**. No log retention policy, TTL, or partitioned purge mechanism exists.
- **Status:** **Partially Verified** (Permissions, attribution, and redaction verified; retention is not implemented).
- **Remaining Security Risk:** Table `security_audit_logs` will grow unbounded. Because the database trigger unconditionally blocks `DELETE`, routine pruning requires superuser credentials to disable the trigger or use partition drops.

---

### 8. CI/CD Behavior for Untrusted Pull Requests & Prevention of Unauthorized Deployment
- **Implementation Location:**
  - Workflows: [`.github/workflows/security-scan.yml`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/.github/workflows/security-scan.yml), [`.github/workflows/secret-scanning.yml`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/.github/workflows/secret-scanning.yml)
- **Executed Command / Test:**
  - Static review of workflow triggers, action SHAs, and permissions:
    ```bash
    git grep -i -E "deploy|workflow_run|pull_request_target" .github/
    ```
- **Actual Result:**
  - Workflow triggers use safe `pull_request: branches: [main]` (NOT `pull_request_target`).
  - Permissions are strictly read-only: `permissions: contents: read`.
  - Actions are pinned to immutable 40-character commit SHAs (`actions/checkout@11bd71...`, `actions/setup-python@423755...`, `actions/setup-node@1d0ff4...`).
  - **Zero deployment workflows exist:** There are no deployment actions, CD pipelines, or deployment credentials in `.github/workflows/`.
- **Status:** **Verified**.
- **Remaining Security Risk:** Deployments currently rely on manual processes outside GitHub Actions. When CD automation is introduced, explicit environment protection rules and required approval gates must be configured.

---

### 9. Branch Protection and Required Security Checks
- **Implementation Location:**
  - Local Hooks: [`.githooks/pre-commit`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/.githooks/pre-commit)
  - Hook Installer: [`scripts/install_hooks.sh`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/scripts/install_hooks.sh)
  - GitHub Actions Checks: [`.github/workflows/security-scan.yml`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/.github/workflows/security-scan.yml) (`secret-scan`, `python-dependency-audit`, `npm-dependency-audit`)
- **Executed Command / Test:**
  - Verified `git config core.hooksPath` returns `.githooks`.
  - Staged secret detection tested in `tests/test_budget_and_secrets.py::test_precommit_hook_detects_staged_secret_in_isolated_repo` (PASSED).
- **Actual Result:**
  - Local pre-commit hook runs Gitleaks and `scripts/secret_scan.py` before any commit is permitted, failing closed if scanners are missing.
  - Remote CI runs Gitleaks, `pip-audit`, and `npm audit` on PRs to `main`.
  - GitHub branch protection rules (e.g. required pull request reviews, blocking force-pushes, requiring status check passes) cannot be verified locally via git repository files.
- **Status:** **Partially Verified** (Local hooks and CI jobs verified; remote GitHub branch protection settings cannot be confirmed from the local repository).
- **Remaining Security Risk:** If branch protection rules are not configured in the GitHub repository UI/API, contributors with write access could push commits directly to `main` without passing CI checks.

---

### 10. SECURITY DEFINER Function Permissions and Unauthorized Invocation Attempts
- **Implementation Location:**
  - Function Definition: [`backend/alembic/versions/b2c3d4e5f6a7_wave2_rls_and_immutable_ledger.py:53-73`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/alembic/versions/b2c3d4e5f6a7_wave2_rls_and_immutable_ledger.py#L53-L73)
  - Role Grants: [`backend/alembic/versions/b2c3d4e5f6a7_wave2_rls_and_immutable_ledger.py:75-80`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/alembic/versions/b2c3d4e5f6a7_wave2_rls_and_immutable_ledger.py#L75-L80)
- **Executed Command / Test:**
  - Automated test: `tests/test_wave3_security_verification.py::test_initial_gate_security_definer_function_privileges` (PASSED)
  - Empirical invocation test: Created unprivileged role `test_unauth_invoker` and attempted invocation:
    ```sql
    SET ROLE test_unauth_invoker;
    SELECT codebase_ai_get_global_spending(NOW() - INTERVAL '1 day', NOW());
    ```
- **Actual Result:**
  - `has_function_privilege('public', 'codebase_ai_get_global_spending(...)', 'EXECUTE')` is `False`.
  - `has_function_privilege('codebase_app_role', 'codebase_ai_get_global_spending(...)', 'EXECUTE')` is `True`.
  - Unprivileged invocation was blocked by PostgreSQL:
    `asyncpg.exceptions.InsufficientPrivilegeError: permission denied for function codebase_ai_get_global_spending`
  - Function enforces fixed trusted `search_path=public, pg_temp` and schema-qualified references (`public.api_usage_ledger`).
- **Status:** **Verified**.
- **Remaining Security Risk:** None. Function is secured with least privilege, hardened search path, and restricted grants.

---

### 11. Tenant Isolation in Vector Retrieval Under the Actual Runtime Database Role
- **Implementation Location:**
  - RLS Policies: [`backend/alembic/versions/c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py:104-126`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/alembic/versions/c3d4e5f6a7b8_wave3_hardening_audit_and_rate_limits.py#L104-L126)
  - Vector Retrieval: [`backend/app/services/retrieval_service.py:23-65`](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/backend/app/services/retrieval_service.py#L23-L65)
  - Runtime Role: `codebase_app_role` (`NOBYPASSRLS`)
- **Executed Command / Test:**
  - Adversarial test executed over `app_engine` (`codebase_app_role`):
    - User A owned `Repo A` with code chunks embedded using `gemini-embedding-2` (`[0.05] * 768`).
    - User A retrieved chunks from `Repo A` -> returned 1 chunk (`TOP_SECRET_CODE = 42`).
    - User B connected via `codebase_app_role` with context set to `User B` and executed `retrieve_relevant_chunks(session, repo_a.id, ...)` -> returned 0 chunks.
    - User B executed direct cosine distance SQL `SELECT ... FROM chunks WHERE repository_id = repo_a.id ORDER BY embedding <=> query_vec` -> returned 0 rows.
- **Actual Result:**
  - PostgreSQL Row Level Security completely filtered out User A's chunks and files from User B's vector retrieval query at the database engine level.
- **Status:** **Verified**.
- **Remaining Security Risk:** None. The combination of `NOBYPASSRLS` on `codebase_app_role`, `FORCE ROW LEVEL SECURITY` on `chunks` and `files`, and `codebase_ai_current_user_uuid()` guarantees vector isolation.

---

## Synthesis of Gaps & Remediation Recommendations

1. **PostgreSQL TLS Enforcement (High Priority):**
   - Inject `connect_args={"ssl": "require"}` (or an explicit `ssl.create_default_context()`) into `backend/app/db/database.py` for staging and production environments, and validate `DATABASE_URL` contains `ssl=require` or `sslmode=verify-full` in `validate_production_config`.
2. **Account-Level Rate Limiting on Login (Medium Priority):**
   - In `backend/app/api/routers/auth.py:login_access_token`, add a secondary rate check keyed by the normalized username/email (`f"account:{form_data.username.lower()}"`) to mitigate distributed credential-stuffing attacks.
3. **Connection Pool Timeout Exception Handling (Medium Priority):**
   - Add a FastAPI exception handler for `sqlalchemy.exc.TimeoutError` in `backend/app/main.py` that catches pool timeouts and returns HTTP 503 Service Unavailable with `Retry-After: 5`.
4. **Audit Log Retention & Partitioning (Low Priority):**
   - Implement table partitioning by month on `security_audit_logs` or an automated maintenance function to detach/drop partitions older than 90 days.
