# CodeBase AI — Security Remediation Wave 2 Plan
## Multi-Agent Architecture, Ownership & Task Breakdown

### 1. File Ownership Matrix

| Agent | Responsibilities | Assigned Files |
| :--- | :--- | :--- |
| **Agent A** (Identity & Auth) | DL-01, DL-02, DL-03, Session Cookies & CSRF | `backend/app/api/routers/auth.py`, `backend/app/api/dependencies.py`, `backend/app/auth/security.py`, `backend/app/core/rate_limiter.py` |
| **Agent B** (Backend & Data Protection) | Shared GitHub Token Removal, Zip Bomb / Upload Hardening, Secret Filtering in Indexing | `backend/app/services/github_service.py`, `backend/app/services/file_processor.py`, `backend/app/services/repository_service.py`, `backend/app/api/routers/repositories.py` |
| **Agent C** (Database & Isolation) | PostgreSQL RLS, Tenant Context, Connection Pool Isolation, Ledger Trigger & Role Privileges | `backend/app/models/` (model mappings), `backend/app/db/database.py`, `backend/alembic/versions/b2c3d4e5f6a7_wave2_rls_and_immutable_ledger.py` |
| **Agent D** (Frontend & Safe UI) | Safe Markdown, DOMPurify, PDF Export Hardening, Cookie Auth Integration, localStorage cleanup | `app/repository/[id]/page.tsx`, `components/repository/ChatMessage.tsx`, `app/login/page.tsx`, `app/signup/page.tsx`, `app/settings/page.tsx` |
| **Agent E** (Infrastructure & Supply Chain) | `.dockerignore`, Untrack `backend/venv`, Docker Compose port isolation, Security headers middleware, Uvicorn proxy headers | `.dockerignore`, `docker-compose.yml`, `backend/Dockerfile`, `backend/app/middleware/security_headers.py`, `backend/app/main.py` |
| **Agent F** (Adversarial Verification) | Exploit reproduction before & after, dedicated test suite authoring, full regression validation | `backend/tests/test_wave2_security_verification.py`, `backend/tests/` |

---

### 2. Execution Phases

- **Phase 1: Agent E — Infrastructure Hygiene & Git Untracking**
  - Create `.dockerignore` ignoring virtualenvs, git, sensitive files.
  - Remove tracked `backend/venv` files from Git index (`git rm -r --cached backend/venv`) while preserving local filesystem.
  - Fix `docker-compose.yml` (loopback binding `127.0.0.1:5432:5432`, remove default production passwords).
  - Fix `backend/Dockerfile` (`--forwarded-allow-ips`).
  - Add security headers middleware (CSP, HSTS, X-Content-Type-Options, Referrer-Policy, X-Frame-Options) in `backend/app/main.py`.

- **Phase 2: Agent C — PostgreSQL RLS & Database-Level Ledger Immutability**
  - Create database migration `b2c3d4e5f6a7_wave2_rls_and_immutable_ledger.py`:
    - Immutable trigger on `api_usage_ledger`: raises exception on any `DELETE` and rejects updates to finalized financial records.
    - Add table `oauth_link_challenges` for server-side single-use challenge storage (DL-02).
    - Enable RLS and `FORCE ROW LEVEL SECURITY` on `repositories`, `files`, `chunks`, `chat_sessions`, `chat_messages`, `repository_policies`, `api_usage_ledger`.
    - Tenant isolation policy: `USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)`.
    - For tables joined to repository (`files`, `chunks`, `repository_policies`): join check or direct user_id check.
  - Update `backend/app/db/database.py`:
    - Pool checkout/checkin listener resetting session state (`DISCARD ALL` or `RESET ALL`).
    - Context helper `set_tenant_context(session, user_id)`.

- **Phase 3: Agent A — Authentication Hardening, CSRF & DL-01/02/03**
  - DL-01: Update `User.is_verified` default to `False` for local registration; `create_superuser.py` requires explicit operator confirmation flag.
  - DL-02: Server-side challenge storage in `oauth_link_challenges` table with atomic single-use consumption. Opaque session cookie `oauth_link_session`. No token in URL query parameter.
  - DL-03: Rate limiter on `/auth/confirm-link` (IP and challenge level, max 5 attempts/10 min, HTTP 429).
  - Session cookies: Set `access_token` as HttpOnly, Secure, `SameSite=Lax`.
  - CSRF protection: Origin header validation on state-changing requests, double-submit CSRF cookie or token.

- **Phase 4: Agent B — GitHub Token Fallback Removal, Upload Hardening & Secret Filtering**
  - Remove `allow_server_fallback=True` in `backend/app/api/routers/repositories.py` and remove server fallback from user routes.
  - In `file_processor.py`:
    - Exclude `.env*`, `.pem`, `.key`, `id_rsa`, `.tfstate`, certificates, AWS credentials from extraction and storage.
    - Content-based secret scanner (regex for API keys, private keys) before storing file or chunking.
    - Strict archive limits: max compression ratio (e.g. 100:1), max nesting depth (5 levels), streaming size limits, temporary directory cleanup on exception.
    - Background job ownership validation: `generate_embeddings_for_repo` and `generate_repository_summary` validate user ownership and establish tenant context.

- **Phase 5: Agent D — Safe Markdown, DOMPurify & PDF Export Hardening**
  - Remove `dangerouslySetInnerHTML` in `app/repository/[id]/page.tsx` or sanitize with DOMPurify.
  - In `components/repository/ChatMessage.tsx`: use DOMPurify to sanitize content before `container.innerHTML`, block dangerous URL schemes (`javascript:`, `file:`, `data:`).
  - In `app/login/page.tsx` and `app/settings/page.tsx`: migrate from `localStorage` to HttpOnly cookie auth.

- **Phase 6: Agent F — Adversarial Verification & Regression Testing**
  - Author comprehensive adversarial test suite `backend/tests/test_wave2_security_verification.py`.
  - Verify all 318 baseline tests + Wave 2 tests pass.
  - Verify TypeScript, lint, and build.
  - Verify secret scanning and Gitleaks.
  - Compile `security-remediation/wave-2/WAVE-2-COMPLETION-REPORT.md`.
