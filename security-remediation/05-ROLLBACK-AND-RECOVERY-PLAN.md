# CodeBase AI — Rollback & Disaster Recovery Plan (Wave 0.1 Corrected)

**Document Reference:** `security-remediation/05-ROLLBACK-AND-RECOVERY-PLAN.md`  
**Reviewing Team:** Agents A, B, C, D, E, and Agent F (Independent Reviewer)  
**Objective:** Provide safe, deterministic rollback procedures, migration downgrade protocols, and disaster recovery runbooks for every security remediation wave.

---

## 1. Rollback Governance & Triggers

A rollback must be initiated immediately if any of the following conditions occur during deployment or verification of a remediation wave:

1. **Test Failure / Regression:** Any of the 310 baseline pytest suites or new security regression suites fail.
2. **CrashLoop / Healthcheck Timeout:** Backend or database containers fail liveness (`/health`) or readiness (`/ready`) probes within 60 seconds of deployment.
3. **Database Migration Failure:** An Alembic migration raises an unhandled DDL exception or violates table constraints.
4. **Authentication Lockout:** Valid user sessions or administrative superuser accounts are locked out of the platform.
5. **AI Spending Ledger Disconnect / Precision Drift:** Financial calculations drift between Python Decimal and PostgreSQL Numeric, or reservation locks experience deadlocks.

---

## 2. Wave-by-Wave Rollback Runbooks

### 2.1 Wave 1 Rollback Runbook (Critical Financial, Auth, and Supply Chain)

#### Components Modified in Wave 1:
- `backend/app/api/routers/budget.py` & `budget_service.py` (`BACKEND-01`, `BACKEND-08`)
- `backend/app/api/routers/auth.py` (`AUTH-01`)
- `backend/app/models/budget.py`, `user.py` & Alembic Migration (`DB-06`, `BACKEND-01`)
- `backend/scripts/create_superuser.py` (Admin CLI Bootstrap)
- `package.json`, `package-lock.json` & `next.config.ts` (`INFRA-01`, `INFRA-15`)

#### Failure Scenario 1.A: Migration Failure or Database Inconsistency
- **Symptom:** `alembic upgrade head` fails when updating `ApiUsageLedger.repository_id` constraint to `SET NULL` or adding `is_superuser` to `users`.
- **Rollback Procedure:**
  1. Alembic migrations run in transactions by default. If the transaction aborts, PostgreSQL automatically rolls back the DDL.
  2. If the migration partially committed, execute the targeted downgrade script:
     ```bash
     cd backend && alembic downgrade -1
     ```
  3. Revert git changes in the branch:
     ```bash
     git checkout main -- backend/alembic/ backend/app/models/
     ```

#### Failure Scenario 1.B: Superuser Lockout on Budget Reconciliation
- **Symptom:** Normal operations or administrative reconciliation returns 403 or unhandled exceptions due to missing superuser records.
- **Rollback Procedure:**
  1. Check if superuser exists:
     ```bash
     python -c "from app.db.session import SessionLocal; from app.models.user import User; s = SessionLocal(); print(s.query(User).filter(User.is_superuser == True).count())"
     ```
  2. If no superuser exists, run the emergency bootstrap script:
     ```bash
     python backend/scripts/create_superuser.py --email admin@codebase.ai
     ```
  3. If emergency rollback of the route is required, revert `backend/app/api/routers/budget.py` to restore `get_current_user` dependency while investigating.

#### Failure Scenario 1.C: Next.js 15.5.29 Dependency Collision or Image Regression
- **Symptom:** `npm run build` fails with unresolvable peer dependency errors, or image assets fail to render with `images: { unoptimized: true }`.
- **Rollback Procedure:**
  1. Revert `package.json`, `package-lock.json`, and `next.config.ts`:
     ```bash
     git checkout main -- package.json package-lock.json next.config.ts
     npm install
     ```
  2. Rebuild the frontend container:
     ```bash
     npm run build
     ```

---

### 2.2 Wave 2 Rollback Runbook (Client Isolation & File Hardening)

#### Components Modified in Wave 2:
- `app/repository/[id]/page.tsx`, `ChatMessage.tsx` (`FRONT-01`, `FRONT-02`)
- `middleware.ts`, `lib/api.ts`, `login/page.tsx` (`FRONT-03`, `FRONT-04`, `FRONT-05`)
- `file_processor.py`, `repository_service.py`, `github_service.py` (`BACKEND-02`, `BACKEND-04`, `BACKEND-06`)
- `Dockerfile`, `docker-compose.yml`, `.gitleaks.toml` (`INFRA-02` through `INFRA-06`)

#### Failure Scenario 2.A: Next.js `middleware.ts` Infinite Redirect Loop
- **Symptom:** Users visiting `/login` or `/dashboard` experience `ERR_TOO_MANY_REDIRECTS`.
- **Rollback Procedure:**
  1. Disable edge middleware immediately:
     ```bash
     mv middleware.ts middleware.ts.disabled
     ```
  2. Client-side authentication checks in `dashboard/page.tsx` immediately resume handling redirects as before.

#### Failure Scenario 2.B: Cookie / CORS Authentication Failure
- **Symptom:** Client API calls fail with 401 Unauthorized after moving from `localStorage` to host-bound `__Host-access_token` cookies.
- **Rollback Procedure:**
  1. The backend `get_current_user` dependency retains dual-authentication support (`Authorization: Bearer` and cookie) during the 24-hour transition window.
  2. Revert `lib/api.ts` to re-enable `localStorage.getItem("token")`:
     ```bash
     git checkout main -- lib/api.ts app/login/page.tsx
     ```
  3. Clients immediately resume attaching Bearer tokens without server downtime.

#### Failure Scenario 2.C: Anti-CSRF Rejection of Legitimate Browser Requests
- **Symptom:** Valid user actions receive HTTP 403 Forbidden with message "CSRF header validation failed".
- **Rollback Procedure:**
  1. Revert `backend/app/api/dependencies.py` to temporarily relax custom header enforcement:
     ```bash
     git checkout main -- backend/app/api/dependencies.py
     ```
  2. Verify that frontend `lib/api.ts` is consistently attaching `X-Requested-With: XMLHttpRequest` before re-enabling the check.

#### Failure Scenario 2.D: ZIP Decompression Aborting Legitimate Large Archives
- **Symptom:** Valid customer repositories fail to upload with "Extraction byte limit exceeded".
- **Rollback Procedure:**
  1. Adjust `MAX_UNCOMPRESSED_SIZE_MB` in `file_processor.py` (e.g., from 50MB to 100MB).
  2. If an immediate hotfix is needed, revert `backend/app/services/file_processor.py`.

---

### 2.3 Wave 3 Rollback Runbook (Multi-Tenancy, Precision & Database Hardening)

#### Components Modified in Wave 3:
- PostgreSQL Row-Level Security policies & `SECURITY DEFINER` maintenance procedures (`DB-05`)
- Financial precision migration to `Numeric(18, 8)` & `Decimal` (`DB-10`, `BACKEND-01`, `BACKEND-08`)
- Foreign Key and pgvector HNSW indexes (`DB-03`, `DB-04`, `DB-09`)
- Asyncpg TLS and statement timeouts (`DB-01`, `DB-02`)

#### Failure Scenario 3.A: Row-Level Security Blocks Legitimate Queries or Background Workers
- **Symptom:** Background repository summaries fail or users see 0 files in imported repositories due to RLS misconfiguration.
- **Rollback Procedure:**
  1. Connect to PostgreSQL as superuser `postgres` and execute emergency SQL disabling RLS across all tables:
     ```sql
     ALTER TABLE repositories DISABLE ROW LEVEL SECURITY;
     ALTER TABLE files DISABLE ROW LEVEL SECURITY;
     ALTER TABLE chunks DISABLE ROW LEVEL SECURITY;
     ALTER TABLE chat_sessions DISABLE ROW LEVEL SECURITY;
     ALTER TABLE messages DISABLE ROW LEVEL SECURITY;
     ALTER TABLE api_usage_ledger DISABLE ROW LEVEL SECURITY;
     ```
  2. The application immediately resumes application-level filtering without database-tier blocking, while table structures, data, and constraints remain intact.
  3. If necessary, execute Alembic downgrade to drop policies and `SECURITY DEFINER` procedures:
     ```bash
     cd backend && alembic downgrade -1
     ```

#### Failure Scenario 3.B: Financial Precision Divergence or Schema Rollback
- **Symptom:** Float/Decimal arithmetic conversion raises type mismatch exceptions, or a rollback from `Numeric(18, 8)` is required.
- **Rollback Procedure:**
  1. If reverting the database schema, ensure historical ledger records are preserved without data truncation:
     ```sql
     -- Safe downcast preserving up to 6 decimal places:
     ALTER TABLE api_usage_ledger ALTER COLUMN cost_usd TYPE NUMERIC(12, 6) USING cost_usd::NUMERIC(12, 6);
     ```
  2. Revert Python `budget_service.py` and `gemini_service.py`:
     ```bash
     git checkout main -- backend/app/services/budget_service.py backend/app/services/gemini_service.py
     ```
  3. Re-run financial verification suite to verify ledger integrity.

#### Failure Scenario 3.C: Concurrent Index Creation Lock Contention
- **Symptom:** `CREATE INDEX CONCURRENTLY` hangs due to an uncommitted long-running transaction.
- **Rollback Procedure:**
  1. Cancel the hanging index query:
     ```sql
     SELECT pg_cancel_backend(pid) FROM pg_stat_activity WHERE query LIKE '%CREATE INDEX CONCURRENTLY%';
     ```
  2. Drop the invalid index if left in an invalid state:
     ```sql
     DROP INDEX CONCURRENTLY IF EXISTS ix_chunks_embedding_hnsw;
     DROP INDEX CONCURRENTLY IF EXISTS ix_files_repository_id;
     ```

#### Failure Scenario 3.D: Statement Timeout Canceling Legitimate Vector Searches
- **Symptom:** Complex semantic queries fail with `canceling statement due to statement timeout`.
- **Rollback Procedure:**
  1. Increase statement timeout in `database.py` from `15000` to `30000` (30 seconds) or configure dynamically via `DATABASE_STATEMENT_TIMEOUT_MS`.

---

## 3. Database Pre-Migration Snapshot & Restoration Protocol

Prior to executing any Alembic database migration across Waves 1, 2, or 3, the following snapshot procedure must be executed:

```bash
# 1. Capture Pre-Migration PostgreSQL Snapshot
docker exec -t $(docker ps -qf "name=db") pg_dump -U postgres -d codebase_ai --clean --format=custom > pre_migration_backup_$(date +%Y%m%d_%H%M%S).dump

# 2. In Case of Unrecoverable Schema Corruption: Restore Snapshot
docker exec -i $(docker ps -qf "name=db") pg_restore -U postgres -d codebase_ai --clean --if-exists < pre_migration_backup_*.dump
```

---

## 4. Disaster Recovery & Emergency Contacts

- **Lead Security Coordinator:** `0a3cc540-9148-4145-8208-b87efccfaeff`
- **Emergency Kill Switch:** If any financial ledger anomaly occurs, immediately ensure `AI_SPENDING_KILL_SWITCH=true` in `backend/.env` and restart the backend container.
- **Post-Rollback Review:** Any rollback event mandates a full post-mortem review by Agent F before re-attempting deployment.

---

*Rollback and recovery plan completed and verified across all implementation waves.*
