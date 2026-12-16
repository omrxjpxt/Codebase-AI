# CodeBase AI — Remediation Dependency Graph & Sequencing Architecture (Wave 0.1 Corrected)

**Document Reference:** `security-remediation/02-DEPENDENCY-GRAPH.md`  
**Reviewing Team:** Agents A, B, C, D, E, and Agent F (Independent Reviewer)  
**Objective:** Map all cross-domain technical dependencies, prerequisite gates, and sequencing rules to prevent regressions, privilege leaks, and operational deadlocks.

---

## 1. High-Level Multi-Wave Dependency Architecture

```mermaid
flowchart TD
    subgraph Wave 1: Immediate Critical Blockers (P0)
        W1_C1["Task 1.1: Agent C<br/>Alter ApiUsageLedger FK to SET NULL<br/>DB-06"]
        W1_A1["Task 1.2: Agent A & C<br/>Add is_superuser & User RBAC + CLI Bootstrap<br/>Prereq for BACKEND-01"]
        W1_B1["Task 1.3: Agent B<br/>Fix Budget Reconcile BFLA + Admin Guard<br/>BACKEND-01"]
        W1_B2["Task 1.4: Agent B<br/>Propagate user_id across all AI Callers<br/>BACKEND-08"]
        W1_A2["Task 1.5: Agent A<br/>Block OAuth Account Linking for Local Users<br/>AUTH-01"]
        W1_E1["Task 1.6: Agent E & D<br/>Bump next@15.5.29 & Disable Unoptimized Images<br/>INFRA-01, INFRA-15"]
    end

    subgraph Wave 2: Client Isolation & Pre-Production Hardening (P1)
        W2_D1["Task 2.1: Agent D<br/>Remove dangerouslySetInnerHTML & Sanitize PDF<br/>FRONT-01, FRONT-02"]
        W2_A1["Task 2.2: Agent A<br/>Set Host-Bound HttpOnly Cookies on Login<br/>Prereq for FRONT-03"]
        W2_D2["Task 2.3: Agent D<br/>Migrate localStorage JWT to HttpOnly Cookies<br/>FRONT-03"]
        W2_D3["Task 2.4: Agent D<br/>Next.js middleware.ts Server Route Guard<br/>FRONT-04"]
        W2_AD["Task 2.5: Agent A & D<br/>Enforce Anti-CSRF X-Requested-With Header<br/>AUTH-07, FRONT-05"]
        W2_B1["Task 2.6: Agent B<br/>Disable Server GitHub Token Fallback<br/>BACKEND-02"]
        W2_B2["Task 2.7: Agent B<br/>Bounded Stream Copy for ZIPs & .env Filter<br/>BACKEND-04, BACKEND-06"]
        W2_E1["Task 2.8: Agent E<br/>Create .dockerignore & Purge venv from Git<br/>INFRA-02, INFRA-03"]
        W2_E2["Task 2.9: Agent E<br/>Docker Loopback Binding & Parameterize Forwarded IPs<br/>INFRA-04, INFRA-05, INFRA-06"]
    end

    subgraph Wave 3: Multi-Tenancy, Precision & Database Hardening (P2)
        W3_C1["Task 3.1: Agent C<br/>Add Foreign Key Indexes & autocommit env.py<br/>DB-03, DB-09"]
        W3_C2["Task 3.2: Agent C<br/>Add pgvector HNSW Index on Chunks<br/>DB-04"]
        W3_C3["Task 3.3: Agent C<br/>Implement Least-Privilege RLS & Pool Reset<br/>DB-05 (Defense-in-Depth)"]
        W3_C4["Task 3.4: Agent C & B<br/>Migrate Numeric(18,8) & Decimal End-to-End<br/>DB-10, BACKEND-01, BACKEND-08"]
        W3_C5["Task 3.5: Agent C<br/>Configure asyncpg TLS & 15s Statement Timeouts<br/>DB-01, DB-02"]
        W3_A1["Task 3.6: Agent A<br/>Implement Slowapi Rate Limiting on Auth Routes<br/>AUTH-03"]
        W3_B1["Task 3.7: Agent B<br/>AST Subprocess Batching & Search Wildcard Escapes<br/>BACKEND-11, BACKEND-13"]
    end

    subgraph Wave 4: Defense-in-Depth & Release Sign-off (P3)
        W4_E1["Task 4.1: Agent E<br/>HTTP Security Headers CSP/HSTS & Lockfile<br/>INFRA-08, INFRA-09"]
        W4_A1["Task 4.2: Agent A<br/>32-Byte Fernet Keys & Random Salt<br/>AUTH-08"]
        W4_E2["Task 4.3: Agent E<br/>CI/CD Security Audit & Vulnerability Gates<br/>INFRA-14"]
        W4_F1["Task 4.4: Agent F<br/>End-to-End Penetration Verification & RC Tag Promotion<br/>Final Sign-off"]
    end

    %% Critical Prerequisite Linkages
    W1_C1 --> W1_B2
    W1_A1 --> W1_B1
    W1_B2 --> W2_D1
    W2_A1 --> W2_D2
    W2_D2 --> W2_D3
    W2_D2 --> W2_AD
    W2_E1 --> W3_C1
    W3_C1 --> W3_C2
    W3_C1 --> W3_C3
    W3_C4 --> W4_F1
    W3_C3 --> W4_F1
    W2_AD --> W4_F1
```

---

## 2. The 9 Prerequisite Gates

The following prerequisite gates must be strictly respected during implementation:

### Gate 1: The Cascade Delete Safety Gate
- **Prerequisite:** `DB-06` (Agent C: Alter `ApiUsageLedger.repository_id` constraint from `ON DELETE CASCADE` to `ON DELETE SET NULL`).
- **Dependent Task:** `BACKEND-08` (Agent B: Propagate `repository_id` and `user_id` across all AI reservation calls).
- **Hazard if Violated:** Currently, `repository_id` is null on all ledger entries. If Agent B begins writing `repository_id` while the table still has `CASCADE`, deleting any project permanently deletes all corresponding billing audit records.
- **Enforcement Rule:** Agent C's migration altering the foreign key must be merged and applied before or concurrently with Agent B's changes.

### Gate 2: The Administrative Authorization & RBAC Gate
- **Prerequisite:** Schema & model addition of `is_superuser: bool = False` to `User` (Agent C & A) and the creation of the one-time administrative CLI bootstrap script `backend/scripts/create_superuser.py`.
- **Dependent Task:** `BACKEND-01` (Agent B: Restrict `POST /budget/reconcile/{reservation_id}` to administrators via `get_current_admin_user`).
- **Hazard if Violated:** The `User` model currently lacks role differentiation. Adding an admin check before the column and dependency exist causes an unhandled `AttributeError` or locks out all operators.
- **Enforcement Rule:** Agent A and Agent C must provide `is_superuser`, `get_current_admin_user`, and the one-time CLI bootstrap utility (guarded against repeat execution with `SELECT count(*) WHERE is_superuser = true`) before Agent B restricts the reconciliation endpoint.

### Gate 3: The Background Task Least-Privilege & Tenant Context Gate
- **Prerequisite:** Application role `codebase_app` configured with `NOBYPASSRLS`. Background worker functions refactored: direct user-facing tasks receive `user_id` and execute `SET LOCAL app.current_tenant_id = :user_id`. System-wide maintenance jobs (`recover_stale_dispatches`, `get_global_spend`) invoke dedicated PostgreSQL `SECURITY DEFINER` procedures (`fn_recover_stale_dispatches`, `fn_get_global_spend`) with fixed `search_path = public, pg_temp` (Agent C & B).
- **Dependent Task:** Database Row-Level Security policy activation (`DB-05`).
- **Hazard if Violated:** Using custom GUC `current_setting('app.bypass_rls', true) = 'on'` allows any SQL injection or compromised session to disable RLS at will. Conversely, enabling RLS without tenant context propagation or `SECURITY DEFINER` maintenance procedures freezes background worker tasks.
- **Enforcement Rule:** Worker parameter propagation and `SECURITY DEFINER` functions must be in place before `ENABLE ROW LEVEL SECURITY` is applied. Connection pool listeners must execute `RESET ALL;` on return to prevent connection context leakage.

### Gate 4: The Cookie Authentication & Client Transition Gate
- **Prerequisite:** Backend `POST /auth/login` sets `__Host-access_token` (HTTPS) / `access_token` (dev) cookie with `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/` (Agent A).
- **Dependent Task:** Frontend `lib/api.ts` and `app/login/page.tsx` remove `localStorage.setItem("token")` (Agent D).
- **Hazard if Violated:** If the frontend removes `localStorage` storage before the backend sets the cookie on login, the client cannot authenticate. If the frontend relies on cookies before CORS `allow_credentials=True` is verified, all cross-origin requests fail.
- **Enforcement Rule:** Agent A must deploy cookie support first (the backend already supports dual header/cookie resolution); Agent D deploys client changes second.

### Gate 5: The Anti-CSRF Coordinated Protocol Gate
- **Prerequisite:** Frontend `lib/api.ts` injects `X-Requested-With: XMLHttpRequest` and/or `X-CSRF-Token` on all non-GET requests (Agent D).
- **Dependent Task:** Backend `dependencies.py` enforces anti-CSRF check on cookie-authenticated mutating requests (Agent A). Machine-to-Machine tokens (`type="m2m"`) are explicitly exempt.
- **Hazard if Violated:** If the backend rejects cookie requests lacking custom headers before the frontend adds them, legitimate client mutations fail with HTTP 403 Forbidden.
- **Enforcement Rule:** Deploy frontend header injection first, then activate backend validation.

### Gate 6: The Docker Build Context & Virtualenv Purge Gate
- **Prerequisite:** Create `.dockerignore` containing `backend/venv/`, `node_modules/`, and `.next/` (Agent E).
- **Dependent Task:** Purge virtualenv from Git via `git rm -r --cached backend/venv/` (Agent E).
- **Hazard if Violated:** Untracking `backend/venv` leaves files on disk. Without `.dockerignore`, `docker build` transfers 7,656 untracked files (tens of megabytes) into the build daemon, degrading build times and container performance.
- **Enforcement Rule:** Commit `.dockerignore` before running git cache purge.

### Gate 7: Alembic Autocommit & Concurrent Indexing Gate
- **Prerequisite:** Update `backend/alembic/env.py` to support `with op.get_context().autocommit_block():` (Agent C).
- **Dependent Task:** Create foreign key indexes (`DB-03`) and pgvector HNSW index (`DB-04`) via `CREATE INDEX CONCURRENTLY` (Agent C).
- **Hazard if Violated:** PostgreSQL forbids `CREATE INDEX CONCURRENTLY` inside standard transaction blocks. Running concurrent index migrations without autocommit crashes Alembic with an unrecoverable DDL error.
- **Enforcement Rule:** Patch `env.py` before generating concurrent indexing migrations.

### Gate 8: Ingestion Background Parameter Propagation Gate
- **Prerequisite:** `process_and_store_repository` accepts `user_id` and passes it directly to `generate_repository_summary` and `generate_embeddings_for_repo` (Agent B).
- **Dependent Task:** Enforce mandatory `user_id` in `gemini_service` and `BudgetService.reserve_budget` (Agent B).
- **Hazard if Violated:** If `reserve_budget` throws an error on `user_id=None`, background repository ingestion tasks crash because they currently only receive `repo_id`.
- **Enforcement Rule:** Refactor background worker signatures to receive `user_id` before enabling the strict `user_id` validation guard.

### Gate 9: The Financial Precision Migration Gate
- **Prerequisite:** Migration converts `ApiUsageLedger.cost_usd` and monetary columns to `Numeric(18, 8)` (Agent C).
- **Dependent Task:** Python `BudgetService`, `gemini_service`, and ledger balance computations adopt Python `decimal.Decimal` with `ROUND_HALF_UP` (Agent B).
- **Hazard if Violated:** Python IEEE 754 float arithmetic suffers from binary fraction representation errors (e.g. Gemini 1.5 Flash input token pricing of $0.075 per 1M tokens = $0.000000075 per token). Float rounding truncates micro-costs and leads to ledger reconciliation drift.
- **Enforcement Rule:** Apply database `Numeric(18, 8)` column types before deploying Decimal-based budget calculations.

---

## 3. Wave Execution Sequencing

| Wave | Primary Objective | Key Deliverables | Estimated Risk |
| :---: | :--- | :--- | :--- |
| **Wave 1** | **Immediate P0 Blockers** | - Reconcile BFLA & Superuser RBAC (`BACKEND-01`, `AUTH-01`)<br>- One-Time Admin CLI Bootstrap Guard (`create_superuser.py`)<br>- Ledger Cascade to `SET NULL` (`DB-06`)<br>- Universal `user_id` Propagation (`BACKEND-08`)<br>- Next.js 15.5.29 Bump & Unoptimized Images Config (`INFRA-01`, `INFRA-15`) | **High** (Core Architecture) |
| **Wave 2** | **Client & File Hardening (P1)** | - Stored/DOM XSS Removal (`FRONT-01`, `FRONT-02`)<br>- Host-Bound Cookie Auth & Route Guards (`FRONT-03`, `FRONT-04`)<br>- Anti-CSRF Header Protocol (`AUTH-07`, `FRONT-05`)<br>- Confused Deputy & ZIP Bomb Fix (`BACKEND-02`, `BACKEND-04`, `BACKEND-06`)<br>- Git Purge of venv & Compose Hardening (`INFRA-02` through `INFRA-06`) | **Medium** (UI & Container) |
| **Wave 3** | **Multi-Tenancy, Precision & DB (P2)** | - Least-Privilege RLS (`codebase_app` NOBYPASSRLS, `SECURITY DEFINER` maintenance, Pool Reset Listener) (`DB-05`)<br>- Financial Precision Migration to `Numeric(18, 8)` & `Decimal` (`DB-10`, `BACKEND-01`)<br>- FK Indexes & HNSW Vector Index (`DB-03`, `DB-04`)<br>- Statement Timeouts & Asyncpg TLS (`DB-01`, `DB-02`)<br>- Auth Route Rate Limiting (`AUTH-03`)<br>- AST Parser Batching (`BACKEND-11`) | **Medium** (Database & Perf) |
| **Wave 4** | **Defense-in-Depth & Verification** | - Security Headers CSP/HSTS (`INFRA-08`)<br>- Fernet Key & Salt Hardening (`AUTH-08`)<br>- CI/CD Security Workflows (`INFRA-14`)<br>- End-to-End Penetration Verification (Agent F) | **Low** (Governance & Polish) |

---

*Remediation dependency mapping complete. Proceed to Agent Work Ownership Matrix.*
