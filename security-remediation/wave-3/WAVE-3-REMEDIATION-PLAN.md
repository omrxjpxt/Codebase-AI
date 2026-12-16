# CodeBase AI — Security Remediation Wave 3 Remediation Plan
## Defense-in-Depth, Database Hardening, Distributed Rate Limiting, Audit Logging & CI/CD Security

**Branch:** `security/remediation-wave-3`  
**Base:** `7094aaa` (`security/remediation-wave-2`)  
**Status:** APPROVED FOR WAVE 3 IMPLEMENTATION  

---

## 1. Specialist Agent Ownership & Scope

| Agent | Domain | Key Responsibilities |
| :--- | :--- | :--- |
| **Agent A** | Authentication & Distributed Rate Limiting | Distributed atomic rate limiting across workers (PostgreSQL-backed sliding window); client IP extraction via trusted proxies; fail-closed authentication limits. |
| **Agent B** | Financial Integrity & Sensitive Data Purge | Existing data confidentiality review; scan for historical indexed secrets; safe purge procedures for `.env` and credential embeddings; audit event integration. |
| **Agent C** | Database Hardening & Schema Migrations | Application runtime role enforcement (`codebase_app_role`); connection pool limits and idle transaction timeouts; foreign-key index optimization; pgvector HNSW validation; Alembic migration owner. |
| **Agent D** | Frontend Security & Defense-in-Depth | CSP compatibility with Next.js build; strict framing policy; client error sanitization; correlation ID propagation in frontend API client. |
| **Agent E** | Infrastructure, Headers & CI/CD Security | HTTP security headers (`SecurityHeadersMiddleware` with full CSP/HSTS/Permissions-Policy); GitHub Actions security workflow pinned to SHAs; lockfile integrity checks; Docker hardening. |
| **Agent F** | Independent Adversarial Verification | Initial Gate verification of Wave 2 runtime role and RLS; distributed rate-limit concurrency testing; audit logging redaction testing; full adversarial verification suite. |

---

## 2. Phase 1: Initial Gate — Runtime Role & Wave 2 Security Verification

### Gap Analysis from Wave 2
1. **Application Connection Role:** Local development `.env` was configured to connect with the superuser/owner role (`omgangwar`), which automatically bypasses PostgreSQL Row Level Security.
   - **Fix:** Update `DATABASE_URL` to connect as `codebase_app_role` (`NOBYPASSRLS`). Configure dedicated administrative/migration URL for Alembic and test harness teardown.
2. **Table Privilege Grants:** `codebase_app_role` must have `DELETE` privileges on tenant tables (`repositories`, `files`, `chunks`, `chat_sessions`, `messages`, `users`, `oauth_link_challenges`) to permit legitimate user deletions governed by RLS, while strictly retaining `REVOKE DELETE ON api_usage_ledger`.
3. **SECURITY DEFINER Functions:** Function `codebase_ai_get_global_spending` must use schema-qualified table references (`public.api_usage_ledger`), fixed trusted `search_path`, and restricted execute grants.
4. **Session Cleanup & Connection Pool:** Guarantee tenant context reset (`set_tenant_context`) and safe connection pool recycling.

---

## 3. Phase 2: Distributed Rate Limiting

- Replace process-local `InMemoryRateLimiter` with a database-backed distributed sliding-window rate limiter in `app/core/rate_limiter.py`.
- Schema: Table `rate_limit_events` tracking `(key, timestamp, expires_at)`.
- Sliding-window algorithm:
  - Atomic cleanup of expired entries.
  - Count queries within active window.
  - Rejection with HTTP 429 when threshold exceeded, including `Retry-After` header.
- Multi-worker concurrency safety using transaction isolation and row/key locking.
- Fail-closed behavior on critical endpoints if database becomes unreachable.
- Trusted proxy validation: Only respect `X-Forwarded-For` from configured trusted proxies (e.g. `127.0.0.1`).

---

## 4. Phase 3: Database Hardening (Agent C)

- **Connection Pool & Timeouts:**
  - Statement timeout: 30 seconds (`statement_timeout = '30000'`).
  - Idle transaction timeout: 60 seconds (`idle_in_transaction_session_timeout = '60000'`).
  - Pool pre-ping and connection recycle (1800s).
- **Index Optimization:**
  - Foreign key indexes:
    - `chunks(file_id)`
    - `chat_sessions(repository_id)`
    - `messages(chat_session_id)`
    - `api_usage_ledger(repository_id)`
    - `api_usage_ledger(user_id)`
    - `oauth_link_challenges(session_id)`
    - `rate_limit_events(key, expires_at)`
- **pgvector HNSW Vector Search:**
  - Verify cosine distance vector indexes on embeddings.
  - Verify tenant isolation filter `repository_id = :repo_id` remains enforced under vector queries.

---

## 5. Phase 4: Structured Security Audit Logging

- Create `app/core/audit_logger.py` with structured JSON logging and database persistence.
- Table `security_audit_logs`:
  - Columns: `id`, `timestamp`, `event_type`, `actor_id`, `actor_ip`, `request_id`, `resource_type`, `resource_id`, `outcome`, `reason`, `metadata`.
  - Immutable trigger preventing modification or deletion.
- Audit event instrumentation across:
  - Authentication (login success/failure, logout).
  - OAuth account linking / challenge consumption.
  - Superuser promotion and RBAC denial.
  - Budget reconciliation and rate limit triggers.
  - CSRF validation failures and CORS rejections.
- Sensitive data filtering: Enforce redaction of passwords, tokens, API keys, and private code in all metadata payloads.

---

## 6. Phase 5: Frontend Defense-in-Depth & HTTP Security (Agents D & E)

- Hardened `SecurityHeadersMiddleware`:
  - `Content-Security-Policy`: Restrictive directives compatible with Next.js 15.
  - `Strict-Transport-Security`: `max-age=63072000; includeSubDomains; preload`.
  - `X-Content-Type-Options: nosniff`.
  - `X-Frame-Options: DENY`.
  - `Referrer-Policy: strict-origin-when-cross-origin`.
  - `Permissions-Policy: camera=(), microphone=(), geolocation=()`.
- Client-side correlation ID: Generate and attach `X-Request-ID` in `lib/api.ts` to correlate client requests with backend audit logs.

---

## 7. Phase 6: CI/CD & Supply Chain Hardening (Agent E)

- Workflow `.github/workflows/security-scan.yml`:
  - Pinned actions using full 40-character commit SHAs.
  - Automated Gitleaks scan on pull requests and pushes.
  - Python dependency vulnerability scanning.
  - NPM lockfile integrity check.
  - Least-privilege `permissions: contents: read`.

---

## 8. Phase 7: Historical Data Confidentiality Review (Agent B)

- Inspect database for any historical ingestion of `.env*`, `id_rsa*`, `*.pem`, `*.key`.
- Provide automated audit script `scripts/purge_sensitive_indexed_data.py`.
- Formulate safe purge and retention protocol.

---

## 9. Phase 8: Agent F Independent Adversarial Verification

- Verify Initial Gate: `codebase_app_role` runtime enforcement and least privilege.
- Multi-worker concurrent rate-limiting verification.
- Audit logging redaction and tamper resistance tests.
- Connection timeout and pool exhaustion handling tests.
- CSP, CSRF, and clickjacking defense verification.
- 100% test pass rate across all regression and adversarial test suites.
