# CodeBase AI — Security Remediation Program: Master Plan (Wave 0.1 Corrected)

**Target Repository:** `CodeBase AI` (`/Users/omgangwar/Documents/Projects/CodeBase AI`)  
**Baseline Release:** `v0.9.0-rc1` (Frozen Baseline)  
**Program Phase:** Wave 0.1 (Architecture & Governance Corrections)  
**Date:** November 4, 2026  
**Operating Mode:** STRICT READ-ONLY PLANNING & ARCHITECTURAL SPECIFICATION  
**Author:** Antigravity 2.0 Multi-Agent Orchestrator & Specialist Team (Agents A through F)

---

## 1. Executive Summary & Program Objectives

Following the 5-specialist security audit that surfaced 63 initial findings across authentication, backend services, database modeling, frontend architecture, and deployment infrastructure, **Wave 0.1** executes mandatory architectural corrections across six core pillars:
1. **PostgreSQL Multi-Tenant RLS Architecture**: Complete rejection of blanket `app.bypass_rls = 'on'` GUC switches; implementation of a strict least-privilege role model with transaction-local context, pool reset guards, and scoped `SECURITY DEFINER` procedures for maintenance operations.
2. **RLS Severity & Sequencing Resolution**: Independent verification of live cross-tenant access paths; reclassification of `DB-05` from an inflated Critical to **High (Defense-in-Depth Hardening)** based on evidence that application-level controls already enforce tenant isolation on normal repository and chat queries.
3. **End-to-End Financial Decimal Precision**: Complete rejection of floating-point arithmetic with rounding; adoption of `Numeric(18, 8)` in PostgreSQL and `decimal.Decimal` in Python across rate conversion, calculation, aggregation, and ledger reconciliation.
4. **Next.js Runtime Attack Surface & Exposure**: Re-evaluation of Next.js 15.3.3 vulnerability surface confirming that default runtime exposure (mounted `/_next/image` API, Server Actions, App Router prefetch routes) makes vulnerabilities reachable regardless of component usage. Target: `next@15.5.29` with `images: { unoptimized: true }` hardening.
5. **Host-Bound Cookie Session Migration**: Transition from `localStorage` JWT storage to `__Host-access_token` `HttpOnly`, `SameSite=Lax`, `Secure` cookies, paired with `X-Requested-With` / `X-CSRF-Token` headers, credentialed CORS validation, and M2M Bearer token isolation.
6. **Finding Accounting & Governance Reconciliation**: Precise mathematical reconciliation of the 63 initial findings into 52 unique actionable engineering items, separation of intrinsic vulnerability severity from remediation wave priority, and lockdown of the administrator bootstrap process against self-promotion.

---

## 2. Formal Findings Accounting & Reconciliation Matrix

To resolve all reporting inconsistencies, the exact mathematical transition from the 63 initial audit findings to the 52 unique actionable engineering items is defined below:

```
Initial Findings Recorded:                             63
  ├── Minus Confirmed False Positive (HIGH-14 / DB-08): -1  (Alembic migrations already specify nullable=True)
  └── Minus Cross-Domain Merged Duplicates:             -4
        ├── AUTH-07 merged with FRONT-05 (Cookie CSRF)
        ├── INFRA-15 & FRONT-02 merged with INFRA-01 (Transitive npm CVEs)
        └── DB-06 linked directly to BACKEND-08 (Ledger Cascade Subversion)
                                                        ───
Total Confirmed Distinct Security & Operational Items:  58

Categorization of the 58 Confirmed Items:
  ├── Core Security Vulnerabilities & Hardening Items:  52 (Actionable Engineering Work Items)
  └── Benign Development & Informational Artifacts:       6 (Down-Ranked Non-Exploitable Items)
        ├── INFRA-07 (.env.example copy guarded by non-production check)
        ├── AUTH-12 (Local test_oauth.py script not reachable via HTTP)
        ├── DB-09 (Alembic transactional DDL wrapper default)
        ├── DB-12 (Alembic autogenerate compare flags omission)
        ├── DB-13 (Alembic standard drop on downgrade)
        └── FRONT-09 (Duplicate global ⌘K keydown listener is a UI bug)
```

### Decoupling Intrinsic Severity from Remediation Scheduling Priority
- **Severity Classification (Intrinsic Technical Risk)**: Based strictly on CVSS v3.1 impact, exploitability, and attack prerequisites:
  - **Critical**: Remote Code Execution, Unauthenticated Privilege Escalation, Complete Authorization Failure.
  - **High**: Severe BFLA, Pre-Account Takeover, Resource Exhaustion DoS, Quota Subversion, Secret Exposure.
  - **Medium**: User Enumeration, Timing Discrepancies, Missing Standard Claims, Password Lengths.
  - **Low / Informational**: UI collisions, development defaults, theoretical edge cases.
- **Remediation Priority (Scheduling Wave)**: Based on architectural dependencies, prerequisite gates, and release blockers:
  - **P0 (Immediate Blocker — Wave 1)**: Must land first; resolves financial subversion, critical auth takeover, and cascading data loss.
  - **P1 (Pre-Production Requirement — Wave 2)**: Must be deployed before untrusted traffic; client isolation, XSS, container ports.
  - **P2 (Multi-Tenancy & Performance — Wave 3)**: Structural isolation, indexing, statement timeouts, rate limits.
  - **P3 (Defense-in-Depth & Polish — Wave 4)**: Security headers, CI/CD scanning gates, lockfile pinning.

---

## 3. Redesigned PostgreSQL Multi-Tenant RLS Architecture

### 3.1 Rejection of Blanket GUC Bypass
The blanket check `current_setting('app.bypass_rls', true) = 'on'` is **permanently rejected**. PostgreSQL custom configuration parameters (GUCs) are settable by any active database session (`SET app.bypass_rls = 'on'`), meaning an application-level SQL injection or misconfigured role completely collapses all tenant isolation boundaries.

### 3.2 Least-Privilege Role Model
PostgreSQL database access is partitioned into three distinct operational roles:
1. **`codebase_app` (Application Runtime Role)**:
   - Configured with `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOBYPASSRLS`.
   - Granted standard `DML` (`SELECT`, `INSERT`, `UPDATE`, `DELETE`) on application tables.
   - Bound to Row-Level Security policies on all multi-tenant tables.
2. **`codebase_migrator` (Migration DDL Role)**:
   - Used exclusively by Alembic during container initialization or deployment pipelines.
   - Owns schema definitions, tables, and indexes. Does NOT run standard web traffic.
3. **`codebase_worker` / Scoped Execution**:
   - Executes background maintenance through explicit, narrow `SECURITY DEFINER` routines.

### 3.3 Transaction-Local Tenant Context & Pool Cleanliness
- **Authenticated User Session**:
  Upon database session checkout in FastAPI dependencies (`backend/app/db/database.py`), the authenticated `current_user.id` is bound strictly to the active transaction:
  ```python
  async with AsyncSessionLocal() as session:
      async with session.begin():
          await session.execute(
              text("SET LOCAL app.current_tenant_id = :tenant_id"),
              {"tenant_id": str(current_user.id)}
          )
          yield session
  ```
  `SET LOCAL` guarantees that the parameter is discarded automatically upon transaction `COMMIT` or `ROLLBACK`.
- **Connection Pool Reset Listener**:
  To prevent tenant context leakage across pooled connections in `asyncpg`, SQLAlchemy engine checkout listeners enforce complete session parameter reset:
  ```python
  @event.listens_for(engine.sync_engine, "reset")
  def reset_search_path(dbapi_connection, connection_record):
      cursor = dbapi_connection.cursor()
      cursor.execute("RESET ALL;")
      cursor.close()
  ```

### 3.4 Scoped `SECURITY DEFINER` Functions for Cross-Tenant Maintenance
Where background maintenance or platform accounting legitimately requires cross-tenant execution, access is granted strictly through narrowly audited `SECURITY DEFINER` functions owned by `codebase_migrator` with explicit search paths:
1. **Stale Dispatch Recovery (`fn_recover_stale_dispatches`)**:
   ```sql
   CREATE OR REPLACE FUNCTION public.fn_recover_stale_dispatches(p_cutoff timestamptz)
   RETURNS TABLE (id uuid, previous_status varchar)
   LANGUAGE plpgsql
   SECURITY DEFINER
   SET search_path = public, pg_temp
   AS $$
   BEGIN
       RETURN QUERY
       UPDATE api_usage_ledger
       SET status = 'uncertain', updated_at = NOW()
       WHERE status = 'dispatching' AND updated_at < p_cutoff
       RETURNING api_usage_ledger.id, 'dispatching'::varchar;
   END;
   $$;
   ```
2. **Platform Global Budget Spend Summation (`fn_get_global_spend`)**:
   ```sql
   CREATE OR REPLACE FUNCTION public.fn_get_global_spend(p_start_day timestamptz, p_start_month timestamptz)
   RETURNS TABLE (daily_spend numeric, monthly_spend numeric)
   LANGUAGE plpgsql
   SECURITY DEFINER
   SET search_path = public, pg_temp
   AS $$
   BEGIN
       RETURN QUERY
       SELECT 
           COALESCE(SUM(CASE WHEN created_at >= p_start_day THEN actual_cost_usd ELSE 0 END), 0)::numeric,
           COALESCE(SUM(CASE WHEN created_at >= p_start_month THEN actual_cost_usd ELSE 0 END), 0)::numeric
       FROM api_usage_ledger
       WHERE status IN ('completed', 'reserved', 'uncertain', 'reconciled', 'dispatching');
   END;
   $$;
   ```
3. **Background Ingestion Tasks (`generate_embeddings_for_repo`, `generate_repository_summary`)**:
   - Background tasks do not require cross-tenant bypass!
   - `process_and_store_repository` passes `user_id` as an explicit argument to background worker tasks.
   - The worker executes `SET LOCAL app.current_tenant_id = :user_id`, operating legitimately within that tenant's RLS boundary.

### 3.5 PostgreSQL RLS Policy Definition
```sql
ALTER TABLE repositories ENABLE ROW LEVEL SECURITY;
ALTER TABLE files ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE repository_policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE api_usage_ledger ENABLE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation_policy ON repositories
    FOR ALL TO codebase_app
    USING (user_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
```

---

## 4. Resolution of the RLS Severity & Sequencing Contradiction

### 4.1 Live Codebase Verification & Access Path Analysis
A systematic code audit of all data access paths across `repositories.py`, `chat.py`, `chat_sessions.py`, `search.py`, and `retrieval_service.py` was conducted to determine whether foreign-tenant data access is currently exploitable:
- **Repository Access (`repositories.py:168`)**: Every query resolves via `get_repository_model_or_404(id, current_user.id, db)` enforcing `where(Repository.id == id, Repository.user_id == user_id)`.
- **File & Chunk Access (`repositories.py:217, 231, 253`)**: Files and chunks are scoped strictly through repository ownership verification.
- **Chat History (`chat.py:154, 170, 175`)**: Chat sessions and associated messages enforce `ChatSession.user_id == current_user.id` and `Repository.user_id == current_user.id`.
- **Global Search (`search.py:28, 35, 74`)**: Search queries explicitly execute `where(Repository.user_id == current_user.id)` and filter files/chunks by `user_repo_ids`.
- **Semantic Vector Retrieval (`retrieval_service.py:21-57`)**: Chunks are retrieved by `repository_id`, which is validated against `current_user.id` prior to invoking the retrieval service.

### 4.2 Severity Reclassification
Because application-level authorization controls already enforce tenant isolation across all primary repository, file, search, and chat queries, **cross-tenant data leakage is NOT directly exploitable in normal operations**.

The true multi-tenant vulnerabilities in the codebase were:
1. `BACKEND-01` (`POST /budget/reconcile/{reservation_id}`): Broken Function Level Authorization allowing ledger tampering across tenants (Scheduled in **Wave 1 / P0**).
2. `BACKEND-03`: Side-channel embedding hash oracle (Scheduled in **Wave 2 / P1**).

Therefore, **`DB-05` is reclassified from Critical to High (Defense-in-Depth Architectural Hardening)**. Scheduling full database-level RLS in **Wave 3 (P2)** is architecturally sound and eliminates the sequencing contradiction without deferring any active vulnerability.

---

## 5. End-to-End Financial Decimal Precision Architecture

To completely eliminate monetary rounding drift, IEEE 754 binary floating-point representation is rejected across the entire billing and ledger subsystem.

### 5.1 Database Precision & Scale
- Columns `api_usage_ledger.estimated_cost_usd` and `api_usage_ledger.actual_cost_usd` are declared as:
  **`Numeric(18, 8)`**
- *Justification:* Google Gemini pricing is defined per million tokens:
  - Input: $0.075 / 1,000,000 tokens = `$0.000000075` per token (requires 8 decimal places).
  - Output: $0.300 / 1,000,000 tokens = `$0.000000300` per token.
  Scale of 8 guarantees exact representation down to fractional micro-dollars without rounding loss.

### 5.2 Python Arithmetic & Rounding Rules
- All currency rates in `backend/app/core/budget_config.py` are declared as `decimal.Decimal`:
  ```python
  from decimal import Decimal, ROUND_HALF_UP

  PRICING_VERSION = "2026-03-gemini-preview"
  PRICING_TABLE = {
      "gemini-2.0-flash": {
          "input_per_million": Decimal("0.075"),
          "output_per_million": Decimal("0.300"),
      },
      "text-embedding-004": {
          "input_per_million": Decimal("0.020"),
          "output_per_million": Decimal("0.000"),
      }
  }
  ```
- **Cost Calculation Formula**:
  ```python
  prompt_cost = (Decimal(actual_prompt_tokens) * pricing["input_per_million"]) / Decimal("1000000")
  completion_cost = (Decimal(actual_completion_tokens) * pricing["output_per_million"]) / Decimal("1000000")
  total_cost_usd = (prompt_cost + completion_cost).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
  ```
- Mixed arithmetic between `Decimal` and `float` is strictly prohibited.

### 5.3 Daily, Monthly & User Quota Aggregation
- Budget thresholds are declared as `Decimal`:
  ```python
  DAILY_AI_BUDGET_USD = Decimal("10.00")
  MONTHLY_AI_BUDGET_USD = Decimal("50.00")
  USER_DAILY_SPEND_LIMIT_USD = Decimal("2.00")
  ```
- SQL aggregations return `Decimal` natively via SQLAlchemy and asyncpg:
  `select(func.coalesce(func.sum(ApiUsageLedger.actual_cost_usd), Decimal("0.00000000")))`

### 5.4 JSON Serialization & Pydantic Validation
- In Pydantic request and response schemas (`backend/app/schemas/`):
  ```python
  from decimal import Decimal
  from pydantic import BaseModel, Field

  class ReconcileReservationRequest(BaseModel):
      confirmed_actual_cost_usd: Decimal = Field(default=Decimal("0.0"), ge=Decimal("0.0"))
      release_if_unbilled: bool = False
      note: str = Field(..., min_length=5, max_length=500)
  ```
- JSON API serialization formats `Decimal` values as high-precision strings or exact formatted floats: `float(val)` in response models to maintain frontend UI compatibility while preserving database precision.

### 5.5 Migration of Existing Floating-Point Values
Alembic migration `alter_api_usage_ledger_to_numeric` executes non-destructive in-place casting:
```sql
ALTER TABLE api_usage_ledger 
    ALTER COLUMN estimated_cost_usd TYPE Numeric(18, 8) USING estimated_cost_usd::numeric(18, 8),
    ALTER COLUMN actual_cost_usd TYPE Numeric(18, 8) USING actual_cost_usd::numeric(18, 8);
```
Historical values are preserved with zero data loss.

---

## 6. Next.js Runtime Attack Surface & Upgrade Target

### 6.1 Reachability of Vulnerable Next.js Endpoints
An in-depth review of Next.js 15.3.3 server mechanics confirms that **vulnerabilities remain reachable even if specific React components are omitted**:
1. **Image Optimization API (`/_next/image`)**:
   - In Next.js App Router, the image optimization server route (`/_next/image`) is **mounted by default**.
   - Because `next.config.ts` does not specify `images: { unoptimized: true }`, external attackers can send crafted requests directly to `http://<host>:3000/_next/image?url=...&w=...&q=...`.
   - SVG and AVIF image parsing vulnerabilities (`GHSA-2464-fhr4-w9xw`, `GHSA-2xp9-vwfh-vxw4`) remain directly reachable over the public network.
2. **Server Actions (`/_next/action`)**:
   - Server Actions are enabled by default in Next.js 15 App Router. Endpoints handling action dispatches are exposed, making SSRF vulnerabilities (`GHSA-89xv-2m56-2m9x`) reachable.
3. **Middleware & Segment-Prefetch Routes**:
   - App Router client navigation issues segment-prefetch requests with `RSC: 1` headers, exposing the server to middleware auth bypass vulnerabilities (`GHSA-267c-6grr-h53f`).

### 6.2 Target Version & Dual-Layer Hardening
1. **Target Version**: Bump `next` and `eslint-config-next` to **`15.5.29`** (the official, backported secure release for Next.js 15).
2. **Defense-in-Depth Configuration Hardening (`next.config.ts`)**:
   Because CodeBase AI does not require dynamic image resizing, disable the Image Optimization API entirely to eliminate the attack surface permanently:
   ```ts
   const nextConfig: NextConfig = {
     reactStrictMode: true,
     poweredByHeader: false,
     images: {
       unoptimized: true, // Completely unmounts /_next/image endpoint
     },
   };
   ```
3. **Transitive Dependency Overrides**:
   Enforce patched transitive packages in `package.json`:
   ```json
   "overrides": {
     "dompurify": "^3.4.17",
     "postcss": "^8.5.23",
     "sharp": "^0.35.5",
     "brace-expansion": "^5.0.12",
     "browserslist": "^4.28.7",
     "js-yaml": "^4.3.2"
   }
   ```

---

## 7. Controlled Browser-Session Cookie Migration Architecture

### 7.1 Host-Bound Session Cookies
JWT storage is migrated entirely out of browser `localStorage` into host-bound HTTP cookies:
- **Cookie Name**: `__Host-access_token` in production (over HTTPS); `access_token` in development (over HTTP localhost).
- **Attributes**: `HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=1800` (30 minutes lifetime).
- *Host-Only Binding:* Omitting the `Domain` attribute ensures the cookie cannot be read, set, or overwritten by subdomains or parent domains.

### 7.2 Explicit CSRF Mitigation
Because ambient cookies are attached by browsers on cross-site requests, state-changing endpoints are protected by the **Custom Header & Double Submit Cookie Pattern**:
1. Upon login, the backend issues an unencrypted, client-readable cookie `csrf_token` (cryptographically random 32-byte token).
2. The frontend fetch client (`lib/api.ts`) reads `csrf_token` and attaches:
   `X-CSRF-Token: <token>`
   `X-Requested-With: XMLHttpRequest`
   to all non-GET requests (`POST`, `PUT`, `DELETE`, `PATCH`).
3. Backend middleware verifies that cookie-authenticated mutating requests contain a valid `X-CSRF-Token` matching the cookie. Requests missing the header are rejected with HTTP 403 Forbidden.

### 7.3 Strict Credentialed CORS & Origin Validation
In `backend/app/main.py`:
- Wildcard CORS (`allow_origins=["*"]`) with `allow_credentials=True` is strictly rejected.
- Origins are parsed from an explicit allowlist: `settings.CORS_ORIGINS = "http://localhost:3000"`.
- On all mutating routes, backend middleware enforces that `request.headers.get("origin")` matches the trusted origin list.

### 7.4 Legacy Token Expiration & Migration Window
- During deployment of Wave 2, backend `dependencies.py` maintains dual authentication for 24 hours:
  1. Primary: `request.cookies.get("__Host-access_token")` or `request.cookies.get("access_token")`.
  2. Fallback: `Authorization: Bearer <jwt>`.
- After 24 hours, Bearer tokens from web user agents are rejected, forcing cookie session renewal.
- On first load, `lib/api.ts` runs `localStorage.removeItem("token")` to clear historical storage.

### 7.5 Machine-to-Machine (M2M) API Authentication
- External CI/CD tools or scripts pass tokens via `Authorization: Bearer <m2m_token>`.
- M2M tokens include claim `type="m2m"` and are exempt from CSRF header requirements because ambient browser cookies are not attached.

### 7.6 Route Guards vs Backend Authorization
Next.js `middleware.ts` is strictly an edge UX guard (preventing flash of unauthenticated layout). Every backend FastAPI route independently validates cryptographic signatures, expiration, user revocation status, and RBAC permissions. Backend authorization is the sole security boundary.

---

## 8. Administrator Bootstrap Security Protocol

To ensure `BACKEND-01` (admin-only budget reconciliation) can be implemented without creating self-promotion vulnerabilities or lockout traps:
1. **Model Addition (`backend/app/models/user.py`)**:
   `is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)`
2. **Prevention of Self-Promotion**:
   - `is_superuser` is strictly omitted from `UserCreate`, `UserUpdate`, and `UserResponse` Pydantic schemas.
   - No HTTP endpoint exists allowing users to modify their own `is_superuser` flag.
3. **One-Time Bootstrap Protocol (`backend/scripts/create_superuser.py`)**:
   - Bootstrap is executed strictly via local CLI shell inside the container:
     `python backend/scripts/create_superuser.py --email admin@codebase.ai --password <strong_password>`
   - *Repeat Bootstrap Guard:* The script checks `select(count()).where(User.is_superuser == True)`. If a superuser already exists, the script aborts with `RuntimeError: An administrator account already exists. Self-promotion and repeat bootstrap are forbidden.`
   - In automated deployments, `INITIAL_ADMIN_EMAIL` can be promoted on startup **only if the superuser count is exactly 0**.

---

## 9. Phased Remediation Waves (Wave 1 through Wave 4)

```mermaid
flowchart TD
    subgraph Wave 1: Immediate Critical Blockers (P0)
        W1_1[Task 1.1: Alter ApiUsageLedger FK to SET NULL<br/>DB-06 - Agent C]
        W1_2[Task 1.2: Add is_superuser & Bootstrap Protocol<br/>BACKEND-01 Prereq - Agent C & A]
        W1_3[Task 1.3: Reconcile BFLA Guard & Admin Check<br/>BACKEND-01 - Agent B]
        W1_4[Task 1.4: Universal user_id Propagation in AI Calls<br/>BACKEND-08 - Agent B]
        W1_5[Task 1.5: Block OAuth Auto-Linking for Local Users<br/>AUTH-01 - Agent A]
        W1_6[Task 1.6: Next.js 15.5.29 Bump & Overrides<br/>INFRA-01 - Agent E]
    end

    subgraph Wave 2: Client Isolation & Pre-Production Hardening (P1)
        W2_1[Task 2.1: Remove dangerouslySetInnerHTML & Sanitize PDF<br/>FRONT-01, FRONT-02 - Agent D]
        W2_2[Task 2.2: Set HttpOnly Host-Bound Cookies<br/>FRONT-03 Prereq - Agent A]
        W2_3[Task 2.3: Migrate localStorage JWT to Cookies<br/>FRONT-03 - Agent D]
        W2_4[Task 2.4: Next.js middleware.ts Server Route Guard<br/>FRONT-04 - Agent D]
        W2_5[Task 2.5: Anti-CSRF Header Enforcement<br/>AUTH-07, FRONT-05 - Agent A & D]
        W2_6[Task 2.6: Disable Server GitHub Token Fallback<br/>BACKEND-02 - Agent B]
        W2_7[Task 2.7: Bounded ZIP Stream Copy & .env Filter<br/>BACKEND-04, BACKEND-06 - Agent B]
        W2_8[Task 2.8: Create .dockerignore & Purge venv from Git<br/>INFRA-02 - Agent E]
        W2_9[Task 2.9: Docker Loopback Binding 127.0.0.1:5432<br/>INFRA-05, INFRA-06 - Agent E]
    end

    subgraph Wave 3: Multi-Tenancy & Performance Optimization (P2)
        W3_1[Task 3.1: Alembic autocommit & FK Indexes<br/>DB-03, DB-09 - Agent C]
        W3_2[Task 3.2: pgvector HNSW Index on Chunks<br/>DB-04 - Agent C]
        W3_3[Task 3.3: PostgreSQL RLS with Least-Privilege Roles<br/>DB-05 - Agent C]
        W3_4[Task 3.4: Asyncpg TLS & 15s Statement Timeouts<br/>DB-01, DB-02 - Agent C]
        W3_5[Task 3.5: End-to-End Numeric(18,8) Decimal Financials<br/>DB-10 - Agent C & B]
        W3_6[Task 3.6: Slowapi Auth Rate Limiting<br/>AUTH-03 - Agent A]
    end

    subgraph Wave 4: Defense-in-Depth & Release Sign-off (P3)
        W4_1[Task 4.1: HTTP Security Headers CSP & HSTS<br/>INFRA-08 - Agent E]
        W4_2[Task 4.2: 32-Byte Fernet Key & Random Salt<br/>AUTH-08 - Agent A]
        W4_3[Task 4.3: CI/CD Security Audit & Trivy Gates<br/>INFRA-14 - Agent E]
        W4_4[Task 4.4: End-to-End Adversarial Penetration Sign-off<br/>Agent F]
    end

    W1_1 --> W1_4
    W1_2 --> W1_3
    W1_4 --> W2_1
    W2_2 --> W2_3
    W2_3 --> W2_4
    W2_3 --> W2_5
    W2_8 --> W3_1
    W3_1 --> W3_2
    W3_1 --> W3_3
    W3_3 --> W4_4
```

---

*Wave 0.1 Master Remediation Plan completed. Ready for review.*
