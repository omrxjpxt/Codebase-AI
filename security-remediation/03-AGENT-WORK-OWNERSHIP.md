# CodeBase AI — Specialist Agent Work Ownership Matrix (Wave 0.1 Corrected)

**Document Reference:** `security-remediation/03-AGENT-WORK-OWNERSHIP.md`  
**Reviewing Team:** Agents A, B, C, D, E, and Agent F (Independent Reviewer)  
**Rule:** Strict Single-Ownership. No two agents may modify the same source file concurrently.

---

## 1. Governance & Multi-Agent Collaboration Protocol

1. **Strict File Ownership:** To prevent merge collisions, git race conditions, and architectural inconsistencies, every source file, configuration manifest, and database migration is assigned to exactly **one specialist agent**.
2. **Shared Migration Authority:** **Agent C (Database)** is the sole owner of the `backend/alembic/` directory and all database migration generation. When Agent A or Agent B requires a schema modification (e.g. adding `is_superuser` to `User` or `Numeric(18, 8)` to `ApiUsageLedger`), Agent C implements the Alembic migration script and ORM model changes in coordination with the specialist.
3. **Branch Isolation:** Each wave of changes must be developed in an isolated git worktree / branch (`security/remediation-wave-<N>`).
4. **Architectural Sign-off:** No code patch is merged into the release candidate baseline without formal approval from the Lead Security Coordinator and independent verification by Agent F.

---

## 2. Comprehensive Agent-to-File Ownership Matrix

### 2.1 Agent A: Identity and Authentication Specialist

| Owned File Path | Primary Security Responsibilities | Associated Findings |
| :--- | :--- | :--- |
| `backend/app/auth/security.py` | Password hashing bounds (12–72 bytes), constant-time dummy hash, JWT claims (`iat`, `nbf`, `jti`, `sub=user.id`), algorithm enforcement. | `AUTH-02`, `AUTH-05`, `AUTH-06` |
| `backend/app/api/routers/auth.py` | OAuth account linking protection (refuse auto-link to local user, require intermediate challenge verification), host-bound cookie issuance (`__Host-access_token` on HTTPS / `access_token` in local dev; `HttpOnly; Secure; SameSite=Lax; Path=/`), logout token revocation, anti-CSRF validation. | `AUTH-01`, `AUTH-02`, `AUTH-04`, `AUTH-07`, `AUTH-09` |
| `backend/app/api/dependencies.py` | Admin RBAC dependency (`get_current_admin_user` checking `is_superuser`), CSRF validation (`X-Requested-With`, `X-CSRF-Token`) for mutating cookie requests, M2M token exemption (`type="m2m"`), 24-hr Bearer fallback transition window, token parsing by UUID. | `AUTH-04`, `AUTH-05`, `AUTH-07`, `BACKEND-01` |
| `backend/app/core/credential_crypto.py` | 32-byte Fernet key enforcement, removal of production `JWT_SECRET` fallback, credential pattern regex updates (`ghu_`, `ghr_`). | `AUTH-08`, `AUTH-10` |
| `backend/app/services/credential_migration.py` | Chunked batch token migration with row-level `.with_for_update()` locking. | `AUTH-11` |
| `backend/app/schemas/token.py` | Token payload schema update supporting `user_id: UUID` and `type: str`. | `AUTH-05` |
| `backend/app/schemas/user.py` | Password complexity & byte-length bounds (12–72 bytes). Strict exclusion of `is_superuser` from all user-facing schemas. | `AUTH-06`, `BACKEND-01` |
| `backend/test_oauth.py` | Purge unneeded script causing pytest collection failures. | `AUTH-12` |
| `backend/tests/test_auth_security.py` *(New)* | Unit and integration test suite for authentication security, OAuth account linking guards, and host-bound cookie issuance. | Validation |

---

### 2.2 Agent B: Backend Authorization and Financial Security Specialist

| Owned File Path | Primary Security Responsibilities | Associated Findings |
| :--- | :--- | :--- |
| `backend/app/api/routers/budget.py` | Admin RBAC guard on reconciliation endpoint (`get_current_admin_user`), reservation status transition validation (forbid transitions from `completed`), Decimal financial serialization. | `BACKEND-01`, `DB-10` |
| `backend/app/api/routers/repositories.py` | Disable server GitHub token fallback (`allow_server_fallback=False`), pass `user_id` to AI summaries, add pagination to file/chunk queries. | `BACKEND-02`, `BACKEND-08`, `BACKEND-14` |
| `backend/app/api/routers/chat.py` | Enforce question string bounds, derive deterministic chat idempotency keys, pass `user_id` to streaming chat, system instruction isolation. | `BACKEND-08`, `BACKEND-09`, `BACKEND-10`, `BACKEND-12` |
| `backend/app/api/routers/chat_sessions.py` | Enforce tenant isolation on session management. | Multi-tenancy |
| `backend/app/api/routers/search.py` | Query string length limits (max 200) and SQL wildcard escaping (`\`, `%`, `_`). | `BACKEND-13` |
| `backend/app/services/budget_service.py` | Mandatory `user_id` validation in `reserve_budget`, adopt `decimal.Decimal` with `ROUND_HALF_UP` for all quota calculations and aggregation, forbid status transitions from `completed`. | `BACKEND-01`, `BACKEND-08`, `DB-10` |
| `backend/app/services/gemini_service.py` | Pass `user_id` and `repository_id` into all reservation calls, calculate token costs using `decimal.Decimal` (e.g. $0.000000075/token), GenAI SDK `system_instruction` config separation. | `BACKEND-08`, `BACKEND-09`, `DB-10` |
| `backend/app/services/file_processor.py` | Bounded streaming ZIP copy (`copyfileobj_bounded`), remove `.env` from allowed files, batch file ingestion. | `BACKEND-04`, `BACKEND-05`, `BACKEND-06` |
| `backend/app/services/repository_service.py` | Scope embedding reuse queries to tenant, pass `user_id` into background summary and embedding tasks. | `BACKEND-03`, `BACKEND-05`, `BACKEND-08` |
| `backend/app/services/github_service.py` | Disable default server token fallback, enforce streaming size limits on repo downloads. | `BACKEND-02`, `BACKEND-07` |
| `backend/app/services/impact_analysis_service.py` | Batch TS/JS files in AST parsing, pass `user_id` to AI analysis. | `BACKEND-08`, `BACKEND-11` |
| `backend/app/services/ts_ast_parser.js` | Free AST nodes per file, avoid V8 heap memory exhaustion. | `BACKEND-11` |
| `backend/app/services/architecture_comparison_service.py` | Pass `user_id` and `repository_id` into AI generation calls. | `BACKEND-08` |
| `backend/app/services/change_set_service.py` | Pass `user_id` into AI analysis calls. | `BACKEND-08` |
| `backend/app/services/retrieval_service.py` | Pass `user_id` into query embedding generation. | `BACKEND-08` |
| `backend/app/schemas/chat.py` | Add `Field(..., min_length=2, max_length=10000)` to `AskRequest.question`. | `BACKEND-12` |
| `backend/tests/test_backend_security.py` *(New)* | Unit and integration test suite for backend business security, decimal financial precision, and token spending caps. | Validation |

---

### 2.3 Agent C: Database and Multi-Tenant Security Specialist

| Owned File Path | Primary Security Responsibilities | Associated Findings |
| :--- | :--- | :--- |
| `backend/app/db/database.py` | Enforce asyncpg TLS in production, configure 15s statement timeout, 30s command timeout, and pool reset listener (`RESET ALL;` on connection checkin). | `DB-01`, `DB-02`, `DB-05` |
| `backend/app/db/base.py` | Centralized database declarative base. | Shared |
| `backend/app/models/budget.py` | Change `ApiUsageLedger.repository_id` constraint to `ondelete="SET NULL"`. Migrate `cost_usd` and monetary columns to `Numeric(18, 8)`. | `DB-06`, `DB-10` |
| `backend/app/models/user.py` | Add `is_superuser`, `is_verified`, `auth_provider`, and `github_oauth_token` columns to `User`. | `AUTH-01`, `AUTH-09`, `BACKEND-01` |
| `backend/app/models/repository.py` | Add composite unique constraint `(user_id, name)` and RLS policy declaration. | `DB-05`, `DB-11` |
| `backend/app/models/file.py` | Add foreign key index, composite unique constraint `(repository_id, path)`, denormalized `user_id` for RLS. | `DB-03`, `DB-05`, `DB-11` |
| `backend/app/models/chunk.py` | Add foreign key index on `repository_id` and `file_id`, HNSW vector index, denormalized `user_id` for RLS. | `DB-03`, `DB-04`, `DB-05` |
| `backend/app/models/chat.py` | Add foreign key indexes, server defaults on `title` and `created_at`. | `DB-03`, `DB-08` |
| `backend/app/models/policy.py` | Add foreign key indexes and unique constraints. | `DB-03`, `DB-11` |
| `backend/alembic/env.py` | Add `autocommit_block()` support for `CREATE INDEX CONCURRENTLY`, enable `compare_type=True`, configure TLS. | `DB-01`, `DB-09`, `DB-12` |
| `backend/alembic/versions/*.py` | Sole authority to author, review, and execute database migration scripts: `SET NULL` FK (`DB-06`), `Numeric(18, 8)` (`DB-10`), `is_superuser` column (`BACKEND-01`), Least-Privilege RLS policies with `codebase_app` (`NOBYPASSRLS`), and `SECURITY DEFINER` procedures (`fn_recover_stale_dispatches`, `fn_get_global_spend`). | All DB findings |
| `backend/scripts/create_superuser.py` *(New)* | Administrative CLI bootstrap utility with check `SELECT count(*) FROM users WHERE is_superuser = true` (raises `RuntimeError` if superuser already exists). Secure credential handling. | `BACKEND-01` bootstrap |
| `backend/tests/test_database_security.py` *(New)* | Test suite for RLS isolation, missing tenant context, connection pool context leakage, decimal precision, and indexing. | Validation |

---

### 2.4 Agent D: Frontend and Client-Side Security Specialist

| Owned File Path | Primary Security Responsibilities | Associated Findings |
| :--- | :--- | :--- |
| `app/repository/[id]/page.tsx` | Remove `dangerouslySetInnerHTML`, render sanitized markdown/text, replace raw fetch with `fetchStreamApi`. | `FRONT-01`, `FRONT-07` |
| `components/repository/ChatMessage.tsx` | Replace unescaped `innerHTML` with programmatic DOM creation (`textContent`) for PDF exports. | `FRONT-02` |
| `lib/api.ts` | Overhaul fetch client to eliminate `localStorage.getItem("token")`, attach `X-Requested-With: XMLHttpRequest` and `X-CSRF-Token` headers, configure `credentials: "include"`, handle host-bound cookies. | `FRONT-03`, `FRONT-05`, `FRONT-07` |
| `middleware.ts` *(New)* | Implement Next.js App Router server-side route guards (HTTP 307 redirect for unauthenticated visitors checking session cookie presence). | `FRONT-04` |
| `app/login/page.tsx` | Remove `localStorage.setItem("token")`, rely on ambient HttpOnly session cookie. | `FRONT-03` |
| `app/signup/page.tsx` | Remove `localStorage` checks, update password length constraints. | `FRONT-03`, `AUTH-06` |
| `app/settings/page.tsx` | Replace client-side token deletion with `POST /auth/logout` cookie invalidation call. | `FRONT-03`, `AUTH-04` |
| `components/repository/PullRequestsModal.tsx` | Update PAT placeholder text, connect to server encrypted vault. | `FRONT-06` |
| `components/repository/SourceViewerModal.tsx` | Add file line-count thresholds (>2,000 lines) and plain text fallback to prevent DOM freeze. | `FRONT-08` |
| `components/dashboard/SearchModal.tsx` & `app/dashboard/page.tsx` | Eliminate duplicate global `⌘K` listener; consolidate into `GlobalSearch`. | `FRONT-09` |
| `frontend/tests/` *(New)* | Frontend component and integration tests (Jest / Playwright). | Validation |

---

### 2.5 Agent E: Infrastructure, Dependencies and Deployment Specialist

| Owned File Path | Primary Security Responsibilities | Associated Findings |
| :--- | :--- | :--- |
| `package.json` & `package-lock.json` | Upgrade Next.js & eslint-config-next to `15.5.29`, add dependency `overrides` for `dompurify`, `postcss`, `sharp`, `brace-expansion`. | `INFRA-01`, `INFRA-15` |
| `next.config.ts` | Configure `images: { unoptimized: true }` (eliminating reachable `/_next/image` endpoint) and configure HTTP security headers (CSP, HSTS, X-Content-Type-Options, X-Frame-Options). | `INFRA-01`, `INFRA-08` |
| `.gitignore` | Ensure `backend/venv/` and `venv/` are strictly ignored. | `INFRA-02` |
| `.dockerignore` *(New)* & `backend/.dockerignore` *(New)* | Exclude `backend/venv/`, `node_modules/`, `.next/` from Docker build context. | `INFRA-02`, Agent F Trap 5 |
| `.githooks/pre-commit` | Remove execution fallback to committed virtualenv binary; invoke system `python3` only. | `INFRA-02` |
| `scripts/secret_scan.py` | Verify secret scanning rules and path filtering. | `INFRA-02` |
| `.gitleaks.toml` | Delete `.env`, `backend/.env`, and `.env.local` from allowlist. | `INFRA-03` |
| `backend/Dockerfile` | Parameterize `--forwarded-allow-ips`, remove `curl`, add Python `urllib` healthcheck, enforce read-only `/app`. | `INFRA-04`, `INFRA-10`, `INFRA-11`, `INFRA-13` |
| `docker-compose.yml` | Bind PostgreSQL port to `127.0.0.1:5432`, eliminate fallback passwords, add CPU/memory resource limits. | `INFRA-05`, `INFRA-12`, `INFRA-13` |
| `backend/app/core/config.py` | Patch `validate_production_configuration` to check `postgres:postgres@` across all hosts. | `INFRA-06` |
| `backend/app/main.py` | Remove top-level `shutil.copy` of `.env.example`, inject `SecurityHeadersMiddleware`. | `INFRA-07`, `INFRA-08` |
| `backend/requirements.txt` & `requirements.lock` *(New)* | Pin exact dependency versions with cryptographic SHA-256 hashes. | `INFRA-09` |
| `.github/workflows/security-ci.yml` *(New)* | Automated GitHub Actions workflow running `npm audit`, `pip-audit`, Trivy container scanner. | `INFRA-14` |

---

### 2.6 Agent F: Independent Security Reviewer

- **Responsibilities:**
  1. Adversarial code review of all pull requests from Agents A, B, C, D, and E.
  2. Independent verification of exploitability closure across all 52 actionable findings.
  3. Verification that `codebase_app` runs with `NOBYPASSRLS` and that background maintenance operations rely strictly on `SECURITY DEFINER` functions with fixed `search_path`.
  4. Execution of penetration regression test cases, including missing tenant context, pool context leakage, and decimal precision drift.
  5. Verification that `create_superuser.py` aborts when an existing admin is detected.
  6. Final release candidate tag authorization.

---

*Ownership matrix finalized. Proceed to Test and Verification Plan.*
