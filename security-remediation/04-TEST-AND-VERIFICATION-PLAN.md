# CodeBase AI — Security Test & Verification Plan (Wave 0.1 Corrected)

**Document Reference:** `security-remediation/04-TEST-AND-VERIFICATION-PLAN.md`  
**Reviewing Team:** Agents A, B, C, D, E, and Agent F (Independent Reviewer)  
**Objective:** Define automated and manual verification procedures, unit tests, integration suites, and exploit reproduction tests to validate vulnerability closure across all waves.

---

## 1. Testing Strategy & Verification Hierarchy

Every security remediation patch must pass through a four-tiered verification gate before being merged:

```
[ Tier 1: Unit & Schema Tests ] ──► [ Tier 2: Integration & RBAC ] ──► [ Tier 3: Scanner Gates ] ──► [ Tier 4: Agent F Exploit Challenge ]
  - Pydantic bounds                 - Multi-tenant RLS queries          - npm audit (0 crit/high)        - Adversarial payload tests
  - Constant-time hashing           - Budget reservation quotas         - Gitleaks history scan          - BFLA privilege escalation
  - Decimal micro-cost precision    - Cookie / CSRF header tests        - Trivy container scan           - Account linking bypass
  - Stream counting wrapper         - Pool context reset tests          - Python pip-audit               - Tenant context forgery
```

---

## 2. Test Specifications for Critical & High Findings

### 2.1 Critical Findings Verification

#### Test Suite for BACKEND-01 (Budget Reconciliation BFLA & Ledger Tampering)
- **Target File:** `backend/tests/test_budget_security.py`
- **Test Cases:**
  1. `test_reconcile_unauthorized_user()`: Issue `POST /budget/reconcile/{id}` with no authentication header. Assert HTTP 401 Unauthorized.
  2. `test_reconcile_forbidden_for_standard_user()`: Authenticate as standard non-admin user (`is_superuser=False`). Send `POST /budget/reconcile/{id}` with `release_if_unbilled=True`. Assert HTTP 403 Forbidden.
  3. `test_reconcile_disallows_completed_state_transition()`: Authenticate as admin (`is_superuser=True`). Send reconcile request targeting a reservation with `status="completed"`. Assert HTTP 409 Conflict ("Cannot reconcile completed reservation").
  4. `test_reconcile_admin_success_on_uncertain_state()`: Admin reconciles reservation in `"uncertain"` state. Assert HTTP 200, status updated to `"reconciled"` or `"released"`, and audit note recorded.
  5. `test_admin_bootstrap_cli_one_time_guard()`:
     - Run `create_superuser.py` on an empty database: assert admin user created successfully with `is_superuser = True`.
     - Run `create_superuser.py` a second time: assert script aborts immediately with `RuntimeError("Active superuser already exists")` and non-zero exit code.

#### Test Suite for DB-05 (Least-Privilege PostgreSQL Row-Level Security & Multi-Tenancy)
- **Target File:** `backend/tests/test_rls_isolation.py`
- **Test Cases:**
  1. `test_tenant_cannot_read_foreign_repository()`: User A creates a repository with files and chunks. Query database within User B's session context (`SET LOCAL app.current_tenant_id = '<user_b_id>'`). Assert 0 rows returned from `repositories`, `files`, `chunks`.
  2. `test_tenant_cannot_delete_foreign_file()`: User B attempts `DELETE FROM files WHERE id = '<user_a_file_id>'`. Assert 0 rows affected.
  3. `test_missing_tenant_context_fails_closed()`: Open database session as `codebase_app` without setting `app.current_tenant_id`. Query `repositories`, `files`, and `chunks`. Assert 0 rows returned (fails closed, no data leakage).
  4. `test_unauthorized_guc_bypass_attempt_fails()`: As `codebase_app` (`NOBYPASSRLS`), execute `SET LOCAL app.bypass_rls = 'on'`. Query foreign tenant's repository. Assert 0 rows returned, proving custom GUC has no bypass effect.
  5. `test_connection_pool_context_leakage_prevented()`:
     - Check out connection 1 from pool; execute `SET LOCAL app.current_tenant_id = '<user_a_id>'`.
     - Return connection 1 to pool (triggering `RESET ALL;` listener).
     - Check out connection 1 as User B without setting tenant ID. Query repositories. Assert 0 rows returned (no lingering User A context).
  6. `test_security_definer_maintenance_functions()`:
     - As `codebase_app`, call `SELECT fn_recover_stale_dispatches(interval '15 minutes')`.
     - Assert stale reservations across tenants are cleanly recovered.
     - Attempt direct `UPDATE api_usage_ledger SET status = 'released'` on foreign records. Assert 0 rows updated, proving direct cross-tenant updates remain blocked.

#### Test Suite for DB-10 & BACKEND-08 (Financial Decimal Precision & Storage)
- **Target File:** `backend/tests/test_financial_precision.py`
- **Test Cases:**
  1. `test_gemini_micro_cost_decimal_precision()`:
     - Calculate cost of 1,234 input tokens for Gemini 1.5 Flash ($0.075 / 1,000,000 tokens).
     - Exact rate: `Decimal("0.000000075") * Decimal(1234) = Decimal("0.00009255")`.
     - Assert calculation uses `decimal.Decimal` and returns exact `Decimal("0.00009255")` without float binary rounding noise (`0.00009255000000000001`).
  2. `test_numeric_18_8_database_roundtrip()`:
     - Insert ledger row with `cost_usd = Decimal("0.00009255")`.
     - Fetch row back: assert retrieved value equals `Decimal("0.00009255")` exactly.
  3. `test_aggregate_ledger_balance_no_double_rounding()`:
     - Seed 10,000 ledger rows with sub-cent micro-costs.
     - Compute sum in Python (`sum(rows)`) vs PostgreSQL (`SELECT SUM(cost_usd)`).
     - Assert values match identically to 8 decimal places with zero drift.

#### Test Suite for INFRA-01 (Next.js Dependency Vulnerabilities & Endpoint Reachability)
- **Target Shell Verification:**
  - Execute: `npm audit --json`
  - Assert: 0 vulnerabilities with severity `critical` or `high`.
  - Execute: `npm run build`
  - Assert: Clean build exit code 0; zero App Router prefetch or SSR hydration errors.
  - Execute: `curl -I http://localhost:3000/_next/image?url=%2Ftest.png&w=128&q=75`
  - Assert: HTTP 400 Bad Request or HTTP 404 Not Found (image optimization endpoint disabled via `images: { unoptimized: true }` in `next.config.ts`).

---

### 2.2 High Severity Findings Verification

#### Test Suite for AUTH-01 (OAuth Account Linking Protection)
- **Target File:** `backend/tests/test_auth_security.py`
- **Test Cases:**
  1. `test_oauth_callback_refuses_auto_link_to_existing_local_user()`: Register local user with email `dev@company.com` and password. Simulate GitHub OAuth callback returning `primary_email = "dev@company.com"`. Assert the server does NOT issue a session JWT; assert response redirects to `/auth/link-account` with an intermediate challenge token.
  2. `test_oauth_link_with_correct_password()`: Submit challenge token and valid local password to `/auth/confirm-link`. Assert HTTP 200 and successful account linking.
  3. `test_oauth_link_with_invalid_password()`: Submit challenge token with wrong password. Assert HTTP 401 Unauthorized.

#### Test Suite for AUTH-07 & FRONT-05 (Host-Bound Cookie Auth & Anti-CSRF)
- **Target File:** `backend/tests/test_auth_cookies_csrf.py`
- **Test Cases:**
  1. `test_login_cookie_attributes()`: Send `POST /auth/login`. Assert `Set-Cookie` header is present with:
     - Name: `__Host-access_token` (when HTTPS) or `access_token` (local dev).
     - Directives: `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`.
  2. `test_cookie_mutating_request_without_csrf_header_rejected()`: Attach session cookie to `POST /repositories/upload` without custom headers. Assert HTTP 403 Forbidden ("CSRF header validation failed").
  3. `test_cookie_mutating_request_with_csrf_header_accepted()`: Attach session cookie and `X-Requested-With: XMLHttpRequest` header. Assert request proceeds to route logic.
  4. `test_m2m_bearer_token_exempt_from_csrf()`: Send request with `Authorization: Bearer <m2m_token>` (payload `{"type": "m2m"}`) without CSRF headers. Assert request is processed successfully.

#### Test Suite for AUTH-03 (Authentication Route Rate Limiting)
- **Target File:** `backend/tests/test_auth_security.py`
- **Test Cases:**
  1. `test_login_rate_limiting()`: Send 6 consecutive rapid requests to `POST /auth/login` from the same test client IP. Assert the 6th request receives HTTP 429 Too Many Requests with a valid `Retry-After` header.
  2. `test_rate_limit_resets_after_window()`: Wait for window expiration; assert 7th request is processed normally.

#### Test Suite for AUTH-08 (Credential Encryption Key Hardening)
- **Target File:** `backend/tests/test_credential_security.py`
- **Test Cases:**
  1. `test_production_rejects_non_32_byte_fernet_key()`: Set `ENVIRONMENT="production"` and configure `CREDENTIAL_ENCRYPTION_KEY="short_insecure_passphrase"`. Run `validate_production_keys()`. Assert `RuntimeError` is raised.
  2. `test_production_does_not_derive_from_jwt_secret()`: In production mode, assert `get_decryption_fernet_keys()` returns only keys from `CREDENTIAL_ENCRYPTION_KEY`, omitting `JWT_SECRET`.

#### Test Suite for BACKEND-02 (Confused Deputy Server Token Isolation)
- **Target File:** `backend/tests/test_github_security.py`
- **Test Cases:**
  1. `test_import_private_repo_without_user_token_rejected()`: Call `POST /repositories/import-commit` targeting a private organization repo while omitting user token. Assert HTTP 401 Unauthorized ("GitHub access token required to access private repository").
  2. `test_server_token_not_used_on_user_request()`: Assert server `GITHUB_ACCESS_TOKEN` is never attached to outgoing GitHub requests when `allow_server_fallback=False`.

#### Test Suite for BACKEND-04 (Bounded ZIP Extraction & Decompression Bomb)
- **Target File:** `backend/tests/test_archive_security.py`
- **Test Cases:**
  1. `test_zip_bomb_aborts_on_stream_limit()`: Create synthetic zip archive containing 100MB of compressed zeros with a forged header claiming 10KB. Decompress via `extract_and_scan_zip`. Assert `ValueError` is raised when extracted bytes exceed threshold (50MB).
  2. `test_temp_directory_cleaned_on_abort()`: Assert temporary upload directory is completely removed from disk after decompression abort.

#### Test Suite for BACKEND-06 (Plaintext `.env` File Ingestion Filtering)
- **Target File:** `backend/tests/test_file_processor.py`
- **Test Cases:**
  1. `test_env_files_filtered_out()`: Ingest ZIP archive containing `.env`, `.env.local`, `.env.production`, and `.env.example`. Assert `.env*` files are excluded from `files` and `chunks` tables, while `.env.example` is successfully ingested.

#### Test Suite for BACKEND-08 & DB-06 (User Spending Limit & Cascade Preservation)
- **Target File:** `backend/tests/test_spending_safety.py`
- **Test Cases:**
  1. `test_per_user_spending_cap_enforced()`: Seed ledger reservations for User A totaling $2.00. Attempt next chat completion via `POST /chat/stream`. Assert HTTP 429 ("User daily AI budget exceeded").
  2. `test_independent_tenant_budgets()`: Incur $2.00 spend on User A. Verify User B can still execute AI requests successfully.
  3. `test_delete_repository_preserves_ledger()`: Incur spend on Repository R. Delete Repository R via `DELETE /repositories/{id}`. Query `api_usage_ledger`. Assert all rows persist with `repository_id = NULL`.

#### Test Suite for FRONT-01 & FRONT-02 (XSS Neutralization)
- **Target File:** `frontend/tests/xss_neutralization.test.tsx`
- **Test Cases:**
  1. `test_repo_summary_renders_inert_html()`: Mount repository overview page with `repo.summary = "<img src=x onerror=window.__xss=1>"`. Assert `window.__xss` is undefined and script is not executed.
  2. `test_chat_pdf_export_escapes_html()`: Trigger PDF export on chat message containing `<svg onload=window.__xss=1>`. Assert `window.__xss` is undefined and PDF renders without executing inline script.

#### Test Suite for FRONT-03 (Token Storage Isolation in Cookies)
- **Target File:** `frontend/tests/auth_cookies.test.tsx`
- **Test Cases:**
  1. `test_login_leaves_localstorage_empty()`: Complete email/password login. Assert `localStorage.getItem("token") === null`.
  2. `test_api_client_attaches_cookie_credentials()`: Assert all outgoing API requests send `credentials: "include"`.

#### Test Suite for INFRA-02 (Virtualenv Git Hygiene & Pre-Commit Hook)
- **Target Shell Verification:**
  - `git ls-files backend/venv/ | wc -l` -> Assert output is `0`.
  - Stage changes and run `.githooks/pre-commit` -> Assert hook invokes system `python3` cleanly.

#### Test Suite for INFRA-04 & INFRA-05 (Docker Security & Compose Port Isolation)
- **Target Shell Verification:**
  - Inspect `docker-compose.yml`: Assert ports block contains `"127.0.0.1:5432:5432"`.
  - Inspect `backend/Dockerfile`: Assert CMD uses `${FORWARDED_ALLOW_IPS:-127.0.0.1}`.

---

## 3. Global Regression Test Command Suite

To verify that remediation waves have introduced zero functional or security regressions, the following test commands must execute with exit code 0:

```bash
# 1. Existing Test Baseline (Must Maintain 310/310 Passing)
cd backend && pytest -v

# 2. Automated Static Vulnerability Scans
npm audit --audit-level=high
gitleaks detect --redact -v

# 3. New Dedicated Security Test Suites
pytest backend/tests/test_auth_security.py
pytest backend/tests/test_auth_cookies_csrf.py
pytest backend/tests/test_budget_security.py
pytest backend/tests/test_financial_precision.py
pytest backend/tests/test_rls_isolation.py
pytest backend/tests/test_archive_security.py

# 4. Frontend Typecheck and Production Build
npm run lint
npm run build
```

---

*Test and verification plan approved. Proceed to Rollback and Recovery Plan.*
