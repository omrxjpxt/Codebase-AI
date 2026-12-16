# CodeBase AI — Security Remediation Wave 1 Acceptance Report
## Independent Gate Verification & Read-Only Security Audit

**Assessment Timestamp:** 2026-11-04T22:20:00+05:30  
**Target Branch:** `security/remediation-wave-1`  
**Baseline Release Candidate:** `v0.9.0-rc1` (Frozen, unmodified)  
**Lead Auditor / Reviewer:** Agent F (Independent Security Reviewer)  
**Formal Acceptance Decision:** **WAVE 1 ACCEPTED WITH DOCUMENTED LIMITATIONS**

---

## 1. Executive Summary & Acceptance Decision

An independent, rigorous, read-only security assessment was performed on the completed Wave 1 remediation artifacts. All primary Wave 1 objectives—critical financial ledger history preservation, administrator role-based access control, secure budget reconciliation state guards, mandatory user attribution, OAuth account takeover prevention, sub-nanodollar Decimal pricing precision, and Next.js supply-chain remediation—have been verified with empirical evidence.

The decision is **WAVE 1 ACCEPTED WITH DOCUMENTED LIMITATIONS**. The core architectural vulnerabilities identified in Wave 0 and Wave 0.1 have been resolved. The documented limitations (summarized in Section 7) do not present immediate Critical/P0 exploitability in isolation and are strictly assigned to Wave 2 and Wave 3 scope.

### Verification Scorecard
* **All Backend Regression Tests:** **318 / 318 PASSED** (34.98s execution time).
* **Dedicated Wave 1 Adversarial Suite:** **8 / 8 PASSED** (2.25s execution time).
* **Adversarial OAuth Challenge Suite:** **5 / 5 Scenarios PASSED** (Forged, Type Confusion, Expired, Cross-Account, Collision Guard).
* **Alembic Schema Drift Check:** **0 drift** (`No new upgrade operations detected.`).
* **Next.js Production Build & TypeScript:** **Exit code 0** (11 / 11 static pages generated, TypeScript strict check passed).
* **Gitleaks Secret Scan:** **0 leaks** across 61 historical commits and uncommitted working directory.
* **Critical NPM Advisories:** **0 Criticals** (Reduced from 2; Next.js SSRF & Cache Poisoning eradicated).
* **Runtime Spending Guard:** `AI_SPENDING_KILL_SWITCH=true` confirmed active; zero remote paid provider requests made.

---

## 2. Itemized Finding Status & Classification Register

| Finding ID | Title / Vulnerability Area | Severity | Status | Verification Summary |
| :--- | :--- | :--- | :--- | :--- |
| **DB-06** | Financial Ledger Deletion on Repo Drop | Critical / P0 | **RESOLVED** | FK altered to `ON DELETE SET NULL`. Audit columns added. Repository deletion preserves all ledger records and user attribution. |
| **BACKEND-01** | BFLA on Budget Reconciliation Endpoint | Critical / P0 | **RESOLVED** | Endpoint restricted via `Depends(get_current_admin_user)`. Lifecycle state-machine enforces HTTP 409 Conflict on finalized entries. |
| **BACKEND-01 (Prereq)** | Lack of Administrator RBAC | High / P1 | **RESOLVED** | Added `is_superuser` to `User` model. Strictly excluded from registration schemas. Secure offline CLI `create_superuser.py` implemented. |
| **BACKEND-08** | Anonymous AI Service Calling / Cap Bypass | High / P1 | **RESOLVED** | Propagated `user_id` and `repository_id` across all AI endpoints. $2.00/day per-user cap strictly enforced across tenants. |
| **AUTH-01** | OAuth Account Takeover via Auto-Linking | High / P1 | **RESOLVED** | Auto-linking blocked for unlinked accounts. Issues signed 10-minute HMAC challenge token. Proof of password required on confirmation. |
| **AUTH-12** | Insecure Debug Script `backend/test_oauth.py` | Medium / P2 | **RESOLVED** | File deleted. No traces in git status or runtime dependencies. |
| **INFRA-01** | Next.js SSRF (CVE-2025-29927) | Critical / P0 | **RESOLVED** | Upgraded Next.js to `15.5.29`. Lockfile verified. |
| **INFRA-15** | Next.js Cache Poisoning (CVE-2025-29928) | High / P1 | **RESOLVED** | Upgraded Next.js to `15.5.29`. Overrides enforced. |
| **DB-10 / Sec 8** | Sub-Nanodollar Financial Precision Loss | High / P1 | **RESOLVED** | Python `Cost(Decimal)` class created; PostgreSQL monetary columns migrated to `Numeric(24, 12)` end-to-end. |

---

## 3. Section-by-Section Independent Audit Findings

### 3.1 Account Verification (`is_verified`)
* **Database Default & Migration:**
  In Alembic migration `a1b2c3d4e5f6`, column `is_verified` was added with `server_default=sa.text('true')`. In SQLAlchemy model `app.models.user.User`, `is_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)`.
* **Registration & Client Control:**
  In `app.schemas.user.UserCreate`, `is_verified` is excluded. Clients submitting `is_verified` payloads are rejected or ignored by Pydantic. Clients **cannot** manipulate verification status.
* **Authentication Gating & Documented Limitation:**
  Because the codebase does not currently have an email delivery/verification workflow (e.g. SMTP or activation links), all newly registered local accounts default to `is_verified=True`. Furthermore, neither `/auth/login` nor `get_current_user` currently checks `is_verified`. The check `if not getattr(user, "is_verified", True):` is enforced exclusively in `create_superuser.py`.
  * **Classification:** **RESOLVED FOR WAVE 1 WITH DOCUMENTED LIMITATION DL-01**. (Full email activation flow to be addressed if required in subsequent roadmap).

### 3.2 OAuth Account Linking & 10-Minute HMAC Challenge
* **Session & Identity Binding:**
  The 10-minute challenge token is a signed HS256 JWT containing:
  - `"sub"`: Bound to the victim/target account's primary email.
  - `"github_user_id"`: Bound to the verified numeric GitHub account ID returned by the GitHub API.
  - `"access_token"`: Stored encrypted via `encrypt_credential`.
  - `"type"`: `"oauth_link_challenge"`.
* **Expiration Enforcement:**
  `expires_delta=timedelta(minutes=10)`. Verified that expired challenge tokens raise HTTP 401 Unauthorized via `jwt.ExpiredSignatureError`.
* **Replay & Single-Use:**
  The endpoint requires both a valid unexpired challenge token AND the target user's local password. While the JWT itself does not implement a stateful database JTI blacklist, replaying the token without the password fails with HTTP 401. Replaying the token with the correct password after linking is a no-op that re-asserts the link and issues a standard login JWT.
* **URL Parameter Exposure (Documented Limitation DL-02):**
  The challenge token is redirected to the frontend via `url=f"{settings.FRONTEND_URL}/auth/link-account?challenge={challenge_token}"`. Placing JWTs in query strings carries risk of logging in web servers and proxy histories. This risk is mitigated by requiring password confirmation to execute the link, but should be migrated to HttpOnly cookies or session state in Wave 2.
* **Brute-Force Protection (Documented Limitation DL-03):**
  `/auth/confirm-link` does not currently apply rate limiting. An attacker possessing a challenge token has a 10-minute window to attempt password brute forcing. This is tracked under `AUTH-05` (Authentication Rate Limiting), scheduled for Wave 2.
* **Adversarial Test Execution Evidence:**
  ```
  === ADVERSARIAL OAUTH CHALLENGE VERIFICATION ===
  [TEST 1] Forged Signature Attack: HTTP 401 (Expired or invalid challenge token) -> PASSED
  [TEST 2] Type Confusion Attack: HTTP 400 (Invalid challenge token type) -> PASSED
  [TEST 3] Expired Challenge Token: HTTP 401 (Expired or invalid challenge token) -> PASSED
  [TEST 4] Cross-Account Invalid Password: HTTP 401 (Invalid password for account linking) -> PASSED
  [TEST 5a] Valid Confirmation: HTTP 200 (User A linked to GH 77777) -> PASSED
  [TEST 5b] Identity Collision Guard: HTTP 409 (This GitHub account is already linked to another user profile.) -> PASSED
  === ALL ADVERSARIAL OAUTH TESTS PASSED ===
  ```

### 3.3 Administrator Authorization
* **Self-Promotion & Registration Security:**
  - `UserCreate` schema strictly contains `email` and `password`. Field `is_superuser` cannot be passed by clients.
  - There are zero profile update endpoints (`PATCH /auth/me` does not exist).
* **Immediate Revocation on Demotion:**
  The JWT session token contains only `{"sub": user.email}` and does **not** embed role claims. On every administrative request, `get_current_admin_user` queries the database dynamically via `get_current_user`. When an administrator is demoted in PostgreSQL (`is_superuser = False`), the very next request immediately receives HTTP 403 Forbidden without waiting for token expiration.
* **Offline Bootstrap Concurrency & Security:**
  `backend/scripts/create_superuser.py` enforces:
  1. Offline execution only (no public endpoint exists).
  2. Account existence requirement (refuses to create new accounts).
  3. `SELECT pg_advisory_xact_lock(718291039)` and row-level `with_for_update()` to prevent concurrent elevation races.
  4. Redacted logging (logs only account email and UUID, no credentials).

### 3.4 Financial Ledger Integrity
* **Ledger History Preservation:**
  PostgreSQL `information_schema` confirms `api_usage_ledger.repository_id` constraint rule is `SET NULL`. Deleting a repository sets `repository_id = NULL` on related ledger rows and preserves token counts, timestamps, and actual costs.
* **Runtime Database Permissions (Documented Limitation DL-04):**
  Application runtime code contains zero `DELETE FROM api_usage_ledger` queries. However, database role separation (`REVOKE DELETE ON api_usage_ledger FROM app_user;`) has not yet been executed in PostgreSQL, as database role separation is designated for Wave 2/3 (`DB-07`/`DB-08`).
* **Lifecycle State-Machine Guards:**
  `reconcile_uncertain_reservation` strictly enforces HTTP 409 Conflict if an administrator attempts to overwrite an entry with status `completed`, `reconciled`, or `released`. Audit fields (`reconciled_by`, `reconciled_at`, `reconciliation_reason`, `previous_status`) are immutably captured.
* **Financial Precision & Decimal Storage:**
  - Database columns `api_usage_ledger.actual_cost_usd` and `estimated_cost_usd` are confirmed as PostgreSQL `numeric(24, 12)`.
  - Python calculation engine uses `Cost(Decimal)` with `ROUND_HALF_UP` quantization, preventing floating-point noise and truncation on micro-token queries ($0.000000075 / token).
* **Attribution & Cap Enforcement:**
  All AI service callers (`/ask`, `/reindex`, `/stream`, `generate_embeddings_for_repo`, `generate_repository_summary`, `retrieve_relevant_chunks`) pass `user_id`. The distributed budget reservation acquires `pg_advisory_xact_lock` and enforces the $2.00/day user spending cap.

### 3.5 Next.js & Dependency Security
* **Next.js Version Verification:**
  - `npm ls next eslint-config-next`:
    ```
    codebase-ai@0.1.0
    ├── eslint-config-next@15.5.29
    ├─┬ geist@1.7.2
    │ └── next@15.5.29 deduped
    └── next@15.5.29
    ```
  - Lockfile `package-lock.json` confirms `packages["node_modules/next"].version: "15.5.29"`.
* **Security Overrides Verification:**
  - `dompurify`: `3.4.17`
  - `brace-expansion`: `5.0.12`
  - `browserslist`: `4.29.5`
  - `postcss`: `8.5.32`
* **NPM Audit Summary (`npm audit --json`):**
  - **Critical Vulnerabilities:** **0**
  - **Next.js Vulnerabilities:** **0** (SSRF CVE-2025-29927 and Cache Poisoning CVE-2025-29928 resolved).
  - **Remaining High Advisories:** 2:
    1. `sharp` (<=0.35.5-rc.1): High. Inherited via libvips/libheif. **Neutralized at runtime** by `images: { unoptimized: true }` in `next.config.ts`, which disables server-side image optimization and prevents `sharp` execution.
    2. `js-yaml` (4.1.0): High. Denial of service in YAML merge keys under `devDependencies` (ESLint tooling only; not bundled in production runtime).
  - **Remaining Moderate Advisories:** 15 (all confined to devDependencies: `eslint`, `minimatch`, `postcss-selector-parser`).

---

## 4. Regression & Verification Evidence Register

| Verification Step | Command Executed | Result / Output | Status |
| :--- | :--- | :--- | :--- |
| **Alembic Drift Check** | `venv/bin/alembic check` | `No new upgrade operations detected.` | **CLEAN** |
| **Alembic Head State** | `venv/bin/alembic current` | `a1b2c3d4e5f6 (head)` | **CLEAN** |
| **Full Regression Suite** | `venv/bin/pytest tests/` | `318 passed in 34.98s` | **CLEAN** |
| **Wave 1 Adversarial Suite** | `venv/bin/pytest tests/test_wave1_security_verification.py -v` | `8 passed in 2.25s` | **CLEAN** |
| **Secret & Budget Suite** | `venv/bin/pytest tests/test_budget_and_secrets.py -k "secret or scanner or gitleaks"` | `59 passed in 5.21s` | **CLEAN** |
| **TypeScript Typecheck** | `npx tsc --noEmit` | Exit code 0 (no type errors) | **CLEAN** |
| **Next.js Lint** | `npm run lint` | Exit code 0 (0 errors) | **CLEAN** |
| **Production Build** | `npm run build` | Exit code 0 (11/11 static pages generated) | **CLEAN** |
| **Git History Leak Scan** | `gitleaks git --redact -v` | `61 commits scanned. no leaks found` | **CLEAN** |
| **Working Directory Scan** | `gitleaks dir --redact -v .` | `scanned ~2.22 MB in 340ms. no leaks found` | **CLEAN** |

---

## 5. Documented Limitations Register (Wave 2 & Wave 3 Handoff)

| ID | Title | Risk Assessment | Mitigating Factors in Wave 1 | Scheduled Wave |
| :--- | :--- | :--- | :--- | :--- |
| **DL-01** | Default `is_verified=True` | Low | Only checked by offline CLI `create_superuser.py`; no public user promotion endpoint exists. | Wave 2 / Backlog |
| **DL-02** | Challenge Token in Query String | Low / Moderate | Requires target account password to confirm account link. Attacker cannot link without password. | Wave 2 (AUTH-02) |
| **DL-03** | Lack of Rate Limiting on `/confirm-link` | Moderate | Challenge token expires in 10 minutes. Password entropy required. | Wave 2 (AUTH-05) |
| **DL-04** | PostgreSQL Table-Level Permissions | Low | Application code contains zero DELETE queries on `ApiUsageLedger`; `ON DELETE SET NULL` prevents cascade delete. | Wave 2 (DB-07 / DB-08) |
| **DL-05** | Dev-Dependency ESLint Vulnerabilities | Low | Non-production dev tooling (`js-yaml`, `minimatch`); not included in Next.js production build artifacts. | Wave 2 (INFRA-02) |

---

## 6. Boundary & Constraint Adherence

* [x] **Release Candidate Baseline Preserved:** `v0.9.0-rc1` remains frozen and untouched.
* [x] **Branch Isolation:** All changes reside exclusively on branch `security/remediation-wave-1`.
* [x] **Git History Untouched:** No git commits, pushes, tags, or history rewrites were performed.
* [x] **Spending Safety:** `AI_SPENDING_KILL_SWITCH=true` remained active; no live/paid Gemini API calls were made.
* [x] **No Public Exposure:** No development server or deployment was exposed publicly.
* [x] **Read-Only Gate:** Zero application source code modifications were made during this acceptance gate.

---

## 7. Final Gate Determination

### Formal Decision: **WAVE 1 ACCEPTED WITH DOCUMENTED LIMITATIONS**

The Wave 1 implementation is robust, complete, and verified by comprehensive automated test suites and adversarial checks. All 8 targeted findings have been eradicated, and no regressions exist in the codebase.

**Authorization Status for Wave 2:**  
Wave 1 acceptance gate is **PASSED**. Wave 2 (PostgreSQL Multi-Tenant RLS Isolation, Frontend XSS Hardening, and Session Storage Migration) is now ready to be authorized upon explicit user direction.
