# CodeBase AI — Finding Validation Register (Wave 0.1 Corrected)

**Document Reference:** `security-remediation/01-FINDING-VALIDATION-REGISTER.md`  
**Audit Source:** `security-audit/00-MASTER-SECURITY-REPORT.md` and Reports 01–05  
**Reviewing Team:** Agents A, B, C, D, E, and Agent F (Independent Reviewer)  
**Status:** Corrected, Mathematically Reconciled, and Formally Classified  

---

## 1. Formal Findings Reconciliation & Math

```
Initial Audit Findings Recorded:                       63
  ├── Confirmed False Positive (HIGH-14 / DB-08):       -1  (Alembic migrations already specify nullable=True)
  └── Merged Cross-Domain Duplicates:                   -4
        ├── AUTH-07 merged with FRONT-05 (Cookie CSRF)
        ├── INFRA-15 & FRONT-02 merged with INFRA-01 (Transitive npm CVEs)
        └── DB-06 linked directly to BACKEND-08 (Ledger Cascade Subversion)
                                                        ───
Total Confirmed Distinct Security & Operational Items:  58

Categorization of Confirmed Items:
  ├── Core Security Vulnerabilities & Hardening Tasks:  52 (Unique Actionable Engineering Items)
  └── Benign Development & Informational Artifacts:       6 (Down-Ranked Non-Exploitable Items)
        ├── INFRA-07 (.env.example copy guarded by non-production check)
        ├── AUTH-12 (Local test_oauth.py script not reachable via HTTP)
        ├── DB-09 (Alembic transactional DDL wrapper default)
        ├── DB-12 (Alembic autogenerate compare flags omission)
        ├── DB-13 (Alembic standard drop on downgrade)
        └── FRONT-09 (Duplicate global ⌘K keydown listener is a UI bug)
```

### Decoupling Severity from Priority
- **Severity (Intrinsic Technical Impact)**: Critical, High, Medium, Low, Informational.
- **Priority (Scheduling Wave)**: P0 (Immediate Blocker — Wave 1), P1 (Pre-Production — Wave 2), P2 (Multi-Tenancy & Performance — Wave 3), P3 (Hardening — Wave 4).

---

## 2. Authentication & Identity Register (Agent A & F)

### Finding AUTH-01: Pre-Account Takeover and Insecure Account Linking in GitHub OAuth Callback
- **Intrinsic Severity:** **High** (CVSS 8.1) | **Remediation Priority:** **P0 (Wave 1)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/api/routers/auth.py`: lines 23–36 (`register`), lines 165–179 (`github_callback`).
- **Vulnerable Execution Path:** An attacker registers `victim@company.com` via `POST /auth/register` with a known password. No email verification is performed. When the legitimate victim signs in with GitHub (`GET /auth/github/callback`), line 165 matches the existing email and lines 175–178 unconditionally update `user.github_access_token` and log the victim in. The attacker later logs in via `POST /auth/login` using their password and gains full access to the victim's account and imported repositories.
- **Attacker Prerequisites:** Knowledge of target's GitHub email.
- **Reproduction Evidence:** Register local account with victim's email; complete OAuth flow with same email; local password still authenticates into the updated account.
- **Actual Business/Security Impact:** Complete account takeover; theft of private repositories and GitHub API tokens.
- **Recommended Remediation:**
  1. Add `is_verified: bool = False` and `auth_provider: str = "local"` to `User`.
  2. In `github_callback`: If an account already exists with `auth_provider == "local"`:
     - Do NOT issue a session JWT or merge accounts.
     - Issue a short-lived, signed `account_linking_token` (valid 10 mins).
     - Redirect to `/auth/link-account?token=...`, requiring the user to authenticate with their existing local password before linking the GitHub identity.
- **Required Regression Tests:** `test_oauth_callback_refuses_auto_link_to_existing_local_user()`.
- **Dependencies on Other Findings:** None.
- **Migration & Rollback:** Existing active users marked `is_verified=True` in migration.

### Finding AUTH-02: Observable Timing Discrepancy & Response Difference Enabling User Enumeration
- **Intrinsic Severity:** **Medium** (CVSS 5.3) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/api/routers/auth.py`: lines 26–29 (`register`), lines 40–49 (`login`).
- **Vulnerable Execution Path:** `/auth/register` returns 400 in 2ms on existing email; non-existing email runs bcrypt (~200ms). `/auth/login` short-circuits in 2ms on missing user; valid user executes bcrypt.
- **Recommended Remediation:** Pre-compute `DUMMY_PASSWORD_HASH` at startup; run `verify_password` against dummy hash on missing user.
- **Required Regression Tests:** `test_login_constant_time_nonexistent_user()`.

### Finding AUTH-03: Missing Rate Limiting on Auth Routes Permitting Credential Stuffing & Bcrypt DoS
- **Intrinsic Severity:** **High** (CVSS 8.6) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/api/routers/auth.py`: lines 23, 38, 77.
- **Vulnerable Execution Path:** Unthrottled login and registration endpoints allow attackers to send 50 requests/sec, consuming 100% CPU on bcrypt calculations.
- **Recommended Remediation:** Implement `slowapi` rate limiting with Redis backend (in-memory fallback for test environments): 5 attempts/min on login.
- **Required Regression Tests:** `test_login_rate_limiting()`.

### Finding AUTH-04: Ineffective Session Invalidation on Logout & Lack of JWT Revocation Mechanism
- **Intrinsic Severity:** **Medium** (CVSS 5.8) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/api/routers/auth.py`: lines 66–75; `backend/app/api/dependencies.py`: lines 14–42.
- **Vulnerable Execution Path:** `/auth/logout` only calls `delete_cookie("access_token")`. Stolen tokens or Bearer tokens remain valid for 24 hours.
- **Recommended Remediation:** Embed `jti` in JWT; implement Redis revocation blocklist; reduce token lifetime to 30 minutes.
- **Required Regression Tests:** `test_logout_token_revocation()`.
- **Dependencies:** Paired with `FRONT-03` (`HttpOnly` cookie migration).

### Finding AUTH-05: Mutable Subject Identifier (`email`) & Missing JWT Standard Security Claims
- **Intrinsic Severity:** **Medium** (CVSS 4.2) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/auth/security.py`: lines 14–22; `backend/app/api/dependencies.py`: lines 28–36.
- **Vulnerable Execution Path:** `sub` claim holds mutable email rather than persistent UUID; missing `iat`, `nbf`, `jti`, `token_type`.
- **Recommended Remediation:** Change `sub` to `str(user.id)`; add `iat`, `nbf`, `jti`, `type="access"`.
- **Required Regression Tests:** `test_jwt_claims_validation()`.
- **Dependencies:** Directly supports `BACKEND-08` user spending attribution.

### Finding AUTH-06: Missing Password Length & Complexity Constraints with Bcrypt Truncation Risk
- **Intrinsic Severity:** **Medium** (CVSS 6.5) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/schemas/user.py`: lines 8–9; `backend/app/auth/security.py`: lines 10–12.
- **Vulnerable Execution Path:** Empty passwords permitted; passwords > 72 bytes trigger `ValueError` in Python bcrypt >= 4.0.
- **Recommended Remediation:** Add Pydantic `Field(..., min_length=12, max_length=72)` with byte-length validator.
- **Required Regression Tests:** `test_registration_password_length_bounds()`.

### Finding AUTH-07: Dual-Channel Cookie Authentication Lacking CSRF Protection for State Changes
- **Intrinsic Severity:** **Medium** (CVSS 6.8) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed** (Consolidated with `FRONT-05`)
- **Exact File & Line Numbers:** `backend/app/api/dependencies.py`: lines 21–25; `backend/app/api/routers/auth.py`: lines 61–65.
- **Vulnerable Execution Path:** State-mutating routes accept ambient cookies without CSRF validation.
- **Recommended Remediation:** Enforce Double Submit Cookie / Custom Header `X-Requested-With: XMLHttpRequest` and `X-CSRF-Token` on all non-safe HTTP methods.
- **Required Regression Tests:** `test_csrf_cookie_authentication_rejected_without_header()`.

### Finding AUTH-08: Hardcoded PBKDF2 Salt & Insecure Cryptographic Key Reuse in Credential Encryption
- **Intrinsic Severity:** **High** (CVSS 5.9) | **Remediation Priority:** **P3 (Wave 4)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/core/credential_crypto.py`: line 15, lines 30–45, lines 146–154.
- **Vulnerable Execution Path:** Static salt in open repo; `get_decryption_fernet_keys` appends key derived from `JWT_SECRET` in production.
- **Recommended Remediation:** Mandate 32-byte urlsafe base64 key in production; remove `JWT_SECRET` fallback in production.
- **Required Regression Tests:** `test_production_key_validation_rejects_non_fernet_key()`.

### Finding AUTH-09: GitHub OAuth Callback Overwrites Scoped Personal Access Tokens with Email-Only Token
- **Intrinsic Severity:** **Medium** (CVSS 6.3) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/api/routers/auth.py`: lines 88, 176, 203–218.
- **Vulnerable Execution Path:** User configures repo PAT; subsequent OAuth sign-in overwrites `user.github_access_token`.
- **Recommended Remediation:** Separate `github_oauth_token` from `github_access_token` in `User` model.
- **Required Regression Tests:** `test_oauth_does_not_overwrite_pat()`.

### Finding AUTH-10 & AUTH-11: Token Redaction & Batch Rotation Locks
- `AUTH-10`: Update `CREDENTIAL_PATTERNS` regex to match `ghu_`, `ghs_`, `ghr_` (Low / P3).
- `AUTH-11`: Process token migration in batches of 100 with `.with_for_update()` row locks (Low / P3).

### Finding AUTH-12: Test Script with Mock OAuth Workflow Committed to Backend Root Directory
- **Intrinsic Severity:** **Informational** | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed** (Down-Ranked Hygiene Defect)
- **Exact File & Line Numbers:** `backend/test_oauth.py`: lines 1–25.
- **Action:** Delete `backend/test_oauth.py` to restore clean pytest collection.

---

## 3. Backend & Business Logic Register (Agent B & F)

### Finding BACKEND-01: Broken Function Level Authorization on Budget Ledger Reconciliation
- **Intrinsic Severity:** **Critical** (CVSS 8.8) | **Remediation Priority:** **P0 (Wave 1)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/api/routers/budget.py`: lines 71–86; `backend/app/services/budget_service.py`: lines 814–851.
- **Vulnerable Execution Path:** Unprivileged authenticated user sends `POST /budget/reconcile/{reservation_id}` with `release_if_unbilled=True, confirmed_actual_cost_usd=0.0`. Resets reservation to `released` and cost to 0.0, resetting user and platform spend to zero and evading financial kill switches.
- **Attacker Prerequisites:** Any authenticated user.
- **Reproduction Evidence:** Issue `POST /budget/reconcile/<id>` with standard user token; status updates to `released`, spend resets to $0.00.
- **Actual Business/Security Impact:** Complete subversion of financial quotas and kill switches; unlimited unpaid AI API usage.
- **Recommended Remediation:**
  1. Add `Depends(get_current_admin_user)` to `POST /budget/reconcile/{reservation_id}`.
  2. In `reconcile_uncertain_reservation`, strictly disallow transitions from any state other than `"uncertain"` (HTTP 409 Conflict).
  3. Require non-empty audit `note` and capture `reconciled_by_user_id`.
  4. Implement CLI-only administrator bootstrap utility `backend/scripts/create_superuser.py` guarded against repeat bootstrap.
- **Required Regression Tests:** `test_reconcile_forbidden_for_standard_user()`, `test_reconcile_disallows_completed_state_transition()`.
- **Dependencies:** Requires Agent C to add `is_superuser` column to `User`.

### Finding BACKEND-02: Confused Deputy Privilege Escalation via Server GitHub Token Fallback
- **Intrinsic Severity:** **High** (CVSS 7.7) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/api/routers/repositories.py`: lines 502, 554, 599, 707, 757, 999; `backend/app/services/github_service.py`: lines 81–112.
- **Vulnerable Execution Path:** Server falls back to `settings.GITHUB_ACCESS_TOKEN` when user token is omitted. Normal user imports private organization repos accessible only to the server.
- **Recommended Remediation:** Default `allow_server_fallback=False` on all user-facing routes; require user token for private repositories.
- **Required Regression Tests:** `test_import_private_repo_without_user_token_rejected()`.

### Finding BACKEND-03: Cross-Tenant Source Code Probing via Global Embedding Reuse Query
- **Intrinsic Severity:** **Medium** (CVSS 4.3) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/services/repository_service.py`: lines 224–243.
- **Vulnerable Execution Path:** Global chunk hash check reuses embeddings across tenants with $0.00 spend, allowing side-channel code existence probing.
- **Recommended Remediation:** Scope chunk hash lookup strictly to repositories owned by `current_user.id`.
- **Required Regression Tests:** `test_embedding_reuse_scoped_to_tenant()`.

### Finding BACKEND-04: ZIP Decompression Bomb via Untrusted Header Metadata & Unbounded Stream Copy
- **Intrinsic Severity:** **High** (CVSS 7.5) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/services/file_processor.py`: lines 224–239.
- **Vulnerable Execution Path:** Size check trusts untrusted header metadata; `shutil.copyfileobj` decompresses stream without counting written bytes.
- **Recommended Remediation:** Implement `copyfileobj_bounded` tracking cumulative bytes across extraction; raise `ValueError` and purge temp directory if 50MB exceeded.
- **Required Regression Tests:** `test_zip_bomb_aborts_on_stream_limit()`.

### Finding BACKEND-05: Denial of Service via Monolithic In-Memory Repository Accumulation
- **Intrinsic Severity:** **Medium** (CVSS 6.5) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/services/file_processor.py`: lines 271–287; `backend/app/services/repository_service.py`: lines 354–388.
- **Vulnerable Execution Path:** 10,000 files in repository loaded into Python list of dictionaries in memory, causing OOM container crash.
- **Recommended Remediation:** Stream file metadata and process/insert in batches of 50 files.
- **Required Regression Tests:** `test_batch_repository_processing_memory_bounded()`.

### Finding BACKEND-06: Ingestion, Database Storage, and Vector Embedding of Sensitive Plaintext `.env` Files
- **Intrinsic Severity:** **High** (CVSS 7.5) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/services/file_processor.py`: lines 59–60, 71, 162–173.
- **Vulnerable Execution Path:** `.env` explicitly allowed in `SPECIAL_FILENAMES`. Ingested repositories store `.env` in database and embed secrets in vector search.
- **Recommended Remediation:** Remove `".env"` from allowed files; reject `^\.env(\.[a-zA-Z0-9_-]+)?$` (permitting only `.example`, `.template`, `.sample`); scrub historical `.env` records via migration.
- **Required Regression Tests:** `test_env_files_filtered_out()`.

### Finding BACKEND-07: Unbounded Streaming Download in GitHub Repository Ingestion
- **Intrinsic Severity:** **Medium** (CVSS 6.5) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/services/github_service.py`: lines 504–507, 548–551.
- **Vulnerable Execution Path:** Streaming download of GitHub ZIP archive lacks cumulative byte counter; huge repository streams unbounded to disk.
- **Recommended Remediation:** Enforce `MAX_UPLOAD_SIZE_MB` (50MB) on streaming downloads; abort and delete temp file on breach.
- **Required Regression Tests:** `test_github_stream_download_size_limit()`.

### Finding BACKEND-08: Complete Bypass of Per-User AI Spending Limit ($2.00) & Missing Ledger Attribution
- **Intrinsic Severity:** **High** (CVSS 7.5) | **Remediation Priority:** **P0 (Wave 1)**
- **Status:** **Confirmed** (Linked with `DB-06`)
- **Exact File & Line Numbers:** `backend/app/api/routers/chat.py`: line 247; `repositories.py`: line 423; all `services/*.py` calling `gemini_service`.
- **Vulnerable Execution Path:** All AI callers omit `user_id`. `BudgetService.reserve_budget` receives `user_id=None`. All ledger entries have `user_id=NULL`. `user_daily_spend` always computes to $0.00, bypassing the $2.00 per-user daily cap for 100% of platform traffic.
- **Attacker Prerequisites:** Any registered user.
- **Reproduction Evidence:** Incur $20 in AI chat; `user_daily_spend` remains $0.00; cap is never enforced.
- **Actual Impact:** Unlimited financial charges; single user can drain platform global budget.
- **Recommended Remediation:** Pass `user_id` and `repository_id` across all AI endpoints and background tasks; mandate non-null `user_id` in `reserve_budget`.
- **Required Regression Tests:** `test_per_user_spending_cap_enforced()`.
- **Dependencies:** **CRITICAL:** `DB-06` (`ApiUsageLedger.repository_id` cascade delete) must be changed to `SET NULL` before/concurrently with this fix, or deleting a repo wipes the ledger!

### Finding BACKEND-09 through BACKEND-14: Logic, Parsing, and Query Hardening
- `BACKEND-09`: Prompt injection -> Pass system instructions via GenAI SDK `system_instruction` config; wrap code in `<code_context>` XML tags (Medium / P2).
- `BACKEND-10`: Missing chat idempotency key -> Derive deterministic key `f"chat_{session.id}_{user_msg.id}"` (Low / P2).
- `BACKEND-11`: AST parser subprocess crash -> Batch TS/JS files into chunks of 25 files; free AST nodes per file in `ts_ast_parser.js` (Medium / P2).
- `BACKEND-12`: Unbounded question payload -> Add `Field(..., min_length=2, max_length=10000)` to `AskRequest.question` (Low / P2).
- `BACKEND-13`: Unbounded search string -> Add `Query(..., min_length=2, max_length=200)` and escape SQL wildcards (Low / P2).
- `BACKEND-14`: Unpaginated bulk data retrieval -> Add pagination headers to `/repositories/{id}/chunks` and `/files` (Low / P2).

---

## 4. Database & Multi-Tenant Security Register (Agent C & F)

### Finding DB-01: Missing Mandatory TLS/SSL Enforcement in Asyncpg Engine Configuration
- **Intrinsic Severity:** **High** (CVSS 7.4) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/db/database.py`: lines 10–14; `backend/alembic/env.py`: lines 21, 75–79.
- **Vulnerable Execution Path:** Asyncpg connects without SSL context or `sslmode=require`. Database traffic travels unencrypted in cloud networks.
- **Recommended Remediation:** Inject `ssl.create_default_context()` in `connect_args` for non-local environments; validate in startup config.
- **Required Regression Tests:** `test_database_ssl_enforcement()`.

### Finding DB-02: Unbounded Query Execution & Missing Statement Timeouts Enabling Connection Starvation
- **Intrinsic Severity:** **High** (CVSS 7.5) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/db/database.py`: lines 10–23.
- **Vulnerable Execution Path:** Engine omits `statement_timeout`, `command_timeout`, `pool_recycle`. Slow queries lock connections indefinitely.
- **Recommended Remediation:** Add `statement_timeout: 15000` (15s max), `command_timeout: 30`, `pool_recycle: 1800`.
- **Required Regression Tests:** `test_statement_timeout_aborts_slow_queries()`.

### Finding DB-03: Missing Foreign Key Indexes Inducing Sequential Table Scans & Cascade Lockout DoS
- **Intrinsic Severity:** **High** (CVSS 7.5) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** Foreign keys in `chunks`, `files`, `chat_sessions`, `messages`, `api_usage_ledger`.
- **Vulnerable Execution Path:** Deleting a repository locks tables while running sequential scans over millions of chunks to enforce CASCADE.
- **Recommended Remediation:** Add B-Tree indexes on all foreign key columns via non-blocking `CREATE INDEX CONCURRENTLY`.
- **Required Regression Tests:** Verify index presence via `pg_indexes`.
- **Dependencies:** Requires `DB-09` Alembic autocommit configuration.

### Finding DB-04: Missing pgvector Index on Code Embeddings Causing Full-Table Exhaustive Vector Scans
- **Intrinsic Severity:** **High** (CVSS 7.5) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/alembic/versions/e537dc4a9e93`: lines 24–28; `backend/app/models/chunk.py`: line 20.
- **Vulnerable Execution Path:** `chunks.embedding` has no index. Every semantic search executes full sequential scan computing 768-dim dot products.
- **Recommended Remediation:** Create HNSW index: `CREATE INDEX CONCURRENTLY ix_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=64)`.
- **Required Regression Tests:** `EXPLAIN ANALYZE` verifies `Index Scan using ix_chunks_embedding_hnsw`.
- **Dependencies:** Requires Alembic autocommit block.

### Finding DB-05: Absence of PostgreSQL Row-Level Security Permitting Potential Cross-Tenant Compromise
- **Intrinsic Severity:** **High** (CVSS 7.5 — Reclassified from Critical) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed** (Defense-in-Depth Architectural Hardening)
- **Exact File & Line Numbers:** All database models and migrations (`relrowsecurity = false`).
- **Access Path Analysis & Reclassification Justification:**
  - Live code verification across `repositories.py`, `chat.py`, and `search.py` proved that application-level filters (`Repository.user_id == current_user.id`, `ChatSession.user_id == current_user.id`) already enforce tenant isolation on normal repository and chat queries.
  - Direct foreign-tenant data access is NOT exploitable in normal operations.
  - Therefore, `DB-05` is reclassified from an inflated Critical to **High (Defense-in-Depth Hardening)**. Scheduling full database-level RLS in **Wave 3 (P2)** is architecturally sound and eliminates the sequencing contradiction without deferring any active vulnerability.
- **Recommended Remediation:** Enable RLS on all multi-tenant tables. Apply policy using least-privilege `codebase_app` role and transaction-local `SET LOCAL app.current_tenant_id = :uid`. Provide scoped `SECURITY DEFINER` functions for cross-tenant maintenance (`fn_recover_stale_dispatches`, `fn_get_global_spend`).
- **Required Regression Tests:** Direct query in tenant session masks other tenants' rows.
- **Dependencies:** Background tasks receive `user_id` parameter.

### Finding DB-06: Financial Audit Ledger Destruction via `ON DELETE CASCADE` on `ApiUsageLedger.repository_id`
- **Intrinsic Severity:** **High** (CVSS 7.7) | **Remediation Priority:** **P0 (Wave 1)**
- **Status:** **Confirmed** (Linked with `BACKEND-08`)
- **Exact File & Line Numbers:** `backend/app/models/budget.py`: lines 17–19; `backend/alembic/versions/8b4e2f91a5c2`: line 27.
- **Vulnerable Execution Path:** `repository_id` in `api_usage_ledger` has `ondelete="CASCADE"`. Deleting a repository permanently deletes the financial audit ledger!
- **Recommended Remediation:** Change constraint to `ondelete="SET NULL"`.
- **Required Regression Tests:** Delete repository; assert ledger entries persist with `repository_id = NULL`.
- **Dependencies:** Must be deployed before or concurrently with `BACKEND-08`.

### Finding DB-07: Plaintext Storage of GitHub OAuth Access Tokens and Customer Source Code at Rest
- **Intrinsic Severity:** **Medium** (CVSS 6.5) | **Remediation Priority:** **P2 (Wave 3)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `backend/app/models/user.py`: line 15; `models/file.py`: line 16; `models/chunk.py`: line 16.
- **Recommended Remediation:** Enforce `EncryptedString` TypeDecorator for tokens; implement volume-level encryption at rest (KMS) for database storage.

### Finding DB-08: Breaking Schema Migration on Existing Data: Non-Nullable Columns Without Server Defaults
- **Intrinsic Severity:** **N/A** | **Remediation Priority:** **Closed**
- **Status:** **FALSE POSITIVE** (In Master Report) / Historical debt in old migration
- **Detailed Explanation:** Master Report cited line 761 claiming `c91a3e84bf01`, `d1e2f3a4b5c6`, and `e2f3a4b5c6d7` add `nullable=False` without server defaults. Direct file inspection proves all three specify `nullable=True`. Closed.

### Finding DB-09 through DB-13: Alembic & Precision Hardening
- `DB-09`: Transactional DDL wrapper -> Add `autocommit_block()` support for `CREATE INDEX CONCURRENTLY` in `env.py` (Low / P2).
- `DB-10`: Monetary drift -> End-to-end `Numeric(18, 8)` database columns and Python `Decimal` rates/math (Medium / P2).
- `DB-11`: Missing unique constraints -> Add `UniqueConstraint("repository_id", "path")` on `File`, etc. (Medium / P2).
- `DB-12`: Alembic compare flags -> Enable `compare_type=True` in `env.py` (Informational / P3).
- `DB-13`: Destructive downgrade -> Add production environment guard in downgrade functions (Informational / P3).

---

## 5. Frontend & Client-Side Security Register (Agent D & F)

### Finding FRONT-01: Stored Cross-Site Scripting via Unsanitized Repository Summary in `dangerouslySetInnerHTML`
- **Intrinsic Severity:** **High** (CVSS 8.0) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `app/repository/[id]/page.tsx`: lines 565–569.
- **Vulnerable Execution Path:** `repo.summary` rendered directly via `dangerouslySetInnerHTML` with only `.replace(/\n/g, '<br/>')`. Malicious HTML/JS in repo README executes in visitor's session.
- **Attacker Prerequisites:** Repository import containing crafted payload.
- **Reproduction Evidence:** Summary `<img src=x onerror=alert(1)>` executes in browser.
- **Actual Impact:** Weaponizes `FRONT-03` to exfiltrate JWT from `localStorage`, yielding total account takeover.
- **Recommended Remediation:** Remove `dangerouslySetInnerHTML`. Render with safe React text nodes with `whitespace-pre-wrap` or `react-markdown` with strict tag neutralization.
- **Required Regression Tests:** `test_repo_summary_renders_inert_html()`.

### Finding FRONT-02: Client-Side DOM XSS and Vulnerable DOMPurify Dependency in Chat PDF Export (`html2pdf.js`)
- **Intrinsic Severity:** **High** (CVSS 7.6) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed** (Merged into `INFRA-01` via dependency override)
- **Exact File & Line Numbers:** `components/repository/ChatMessage.tsx`: lines 143–181.
- **Vulnerable Execution Path:** Chat export assigns unescaped `message.content` to `container.innerHTML` before passing to `html2pdf.js`. Script handlers execute upon DOM evaluation.
- **Recommended Remediation:** Construct PDF DOM using safe DOM elements (`textContent`); enforce `dompurify ^3.4.17` override in `package.json`.
- **Required Regression Tests:** `test_chat_pdf_export_escapes_html()`.

### Finding FRONT-03: Insecure Storage of JWT Access Token in `localStorage` Lacking `HttpOnly` Isolation
- **Intrinsic Severity:** **High** (CVSS 7.4) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `lib/api.ts`: line 98; `app/login/page.tsx`: line 73.
- **Vulnerable Execution Path:** Token saved to `localStorage.setItem("token", ...)`. Any script executing in origin can steal it with `localStorage.getItem("token")`.
- **Recommended Remediation:** Migrate token storage to `__Host-access_token` `HttpOnly`, `Secure`, `SameSite=Lax` cookies; remove `localStorage` references; update `lib/api.ts` to rely on ambient cookies.
- **Required Regression Tests:** `test_login_leaves_localstorage_empty()`.
- **Dependencies:** Requires Agent A to set cookie on `POST /auth/login`.

### Finding FRONT-04: Missing Server-Side Route Guards (No Next.js `middleware.ts`) Permitting FOUC & Layout Leakage
- **Intrinsic Severity:** **Medium** (CVSS 5.3) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** Missing `middleware.ts`; client hooks in `dashboard/page.tsx`, `settings/page.tsx`.
- **Vulnerable Execution Path:** Server renders layout shell and returns 200 OK. Client hook redirects only after hydration. Unauthenticated visitors see dashboard layout.
- **Recommended Remediation:** Add Next.js `middleware.ts` verifying `access_token` cookie and issuing HTTP 307 redirect before rendering. Note: Edge middleware is UX-only; backend authorization remains sole authority.
- **Required Regression Tests:** `test_unauthenticated_dashboard_redirect()`.
- **Dependencies:** Requires cookie authentication (`FRONT-03`).

### Finding FRONT-05: Missing Anti-CSRF Mitigations for State-Changing Client API Calls Sent with `credentials: "include"`
- **Status:** **Duplicate** (Merged into `AUTH-07`). Remediated via `X-Requested-With` and `X-CSRF-Token` headers in `lib/api.ts`.

### Finding FRONT-06 through FRONT-09: Client Token & UI Hardening
- `FRONT-06`: PAT placeholder misleading -> Update placeholder text and integrate server vault (Medium / P2).
- `FRONT-07`: SSE streaming 401 unhandled -> Wrap in `fetchStreamApi` with automatic redirect (Medium / P2).
- `FRONT-08`: Syntax highlighter DoS -> Add line count threshold (>2,000 lines) with plain text fallback (Low / P2).
- `FRONT-09`: Duplicate keydown listener -> Consolidate into `GlobalSearch` (Informational / P2).

---

## 6. Infrastructure, Dependencies & Deployment Register (Agent E & F)

### Finding INFRA-01: Critical Remote Code Execution and Proxy Bypass Vulnerabilities in `next@15.3.3`
- **Intrinsic Severity:** **High** (CVSS 7.5 — Realigned from Critical) | **Remediation Priority:** **P0 (Wave 1)**
- **Status:** **Confirmed** (P0 Dependency Priority)
- **Exact File & Line Numbers:** `package.json`: line 24 (`"next": "15.3.3"`).
- **Vulnerability Reachability Analysis:**
  - Even though `next/image` is not used in React components, Next.js App Router server mounts `/_next/image` **by default**.
  - `next.config.ts` omits `images: { unoptimized: true }`, meaning `/_next/image` is reachable by external HTTP callers.
  - Server Actions endpoints and App Router segment-prefetch routes (`RSC: 1`) are active by default.
- **Recommended Remediation:**
  1. Bump `next` and `eslint-config-next` to **`15.5.29`**.
  2. Add `images: { unoptimized: true }` in `next.config.ts` to unmount `/_next/image` completely.
  3. Add package `overrides` for `dompurify`, `postcss`, `sharp`, `brace-expansion`.
- **Required Regression Tests:** `npm audit --audit-level=high` (0 high/critical vulnerabilities), `npm run build`.

### Finding INFRA-02: 7,656 Tracked Virtualenv Files & 3,286 Binaries in Git Executed by Hook
- **Intrinsic Severity:** **High** (CVSS 7.8) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** Git index: 7,656 files under `backend/venv/`; `.githooks/pre-commit`: lines 37–44.
- **Vulnerable Execution Path:** Pre-commit hook executes `$PROJECT_ROOT/backend/venv/bin/python`. An altered binary committed in a branch executes arbitrary code on developer workstations.
- **Recommended Remediation:**
  1. Create `.dockerignore` containing `backend/venv/`, `node_modules/`, `.next/`.
  2. Run `git rm -r --cached backend/venv/`.
  3. Sanitize `.githooks/pre-commit` to invoke system `python3` only.
- **Required Regression Tests:** `git ls-files backend/venv` returns 0.

### Finding INFRA-03: `.gitleaks.toml` Explicitly Allowlisting `.env` Files
- **Intrinsic Severity:** **High** (CVSS 7.5) | **Remediation Priority:** **P1 (Wave 2)**
- **Status:** **Confirmed**
- **Exact File & Line Numbers:** `.gitleaks.toml`: lines 12–15.
- **Vulnerable Execution Path:** Gitleaks allowlists `^\.env$`, `^backend/\.env$`, `^\.env\.local$`. Staged secrets in `.env` are silently ignored.
- **Recommended Remediation:** Remove all `.env` entries from allowlist.
- **Required Regression Tests:** Staging dummy `.env` with secret triggers commit abort.

### Finding INFRA-04 through INFRA-15: Container & Deployment Hardening
- `INFRA-04`: Wildcard forwarded IPs -> Replace with `${FORWARDED_ALLOW_IPS:-127.0.0.1}` in `backend/Dockerfile` (High / P1).
- `INFRA-05`: Exposed DB port 5432 & weak passwords -> Bind `127.0.0.1:5432:5432` in `docker-compose.yml`; require explicit env vars without fallbacks (High / P1).
- `INFRA-06`: Production validation bypassed -> Patch `config.py` line 146 to check `postgres:postgres@` across all hosts (High / P1).
- `INFRA-07`: Copying `.env.example` in `main.py` -> Remove filesystem side-effect on import (Low / P2).
- `INFRA-08`: Missing Security Headers -> Add FastAPI `SecurityHeadersMiddleware` and `next.config.ts` headers (CSP, HSTS) (Medium / P3).
- `INFRA-09`: Loose Python requirements -> Pin lockfile with SHA-256 hashes (Medium / P3).
- `INFRA-10`: Mutable base images -> Pin base images via `@sha256:` (Low / P3).
- `INFRA-11`: Container permissions -> Remove `curl`, use Python `urllib` probe; set `/app` read-only (Low / P3).
- `INFRA-12`: Missing resource limits -> Add CPU and memory limits in `docker-compose.yml` (Low / P3).
- `INFRA-13`: Healthcheck mismatch -> Standardize probe syntax (Informational / P3).
- `INFRA-14`: CI/CD scanning -> Add GitHub Actions workflow running `npm audit`, `pip-audit`, Trivy (Medium / P3).
- `INFRA-15`: Transitive CVEs -> Merged into `INFRA-01` via package overrides (High / P0).

---

*Validation register updated and fully reconciled.*
