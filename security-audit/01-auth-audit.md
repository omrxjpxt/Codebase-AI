# Security Audit Report: Authentication and Authorization

**Target Repository:** CodeBase AI  
**Audit Scope:** Authentication & Authorization Subsystems  
**Date:** 2026-11-04  
**Auditor:** Agent 1 — Authentication & Authorization Specialist  
**Status:** Completed (Read-Only Assessment)  

---

## Executive Summary

A comprehensive, read-only security audit was performed on the authentication and authorization architecture of CodeBase AI. The assessment covered password hashing routines, JSON Web Token (JWT) lifecycle management, authentication routes and OAuth 2.0 flows, access control patterns, server-side credential encryption, and abuse prevention mechanisms.

The audit examined the following files in the designated scope:
- `backend/app/auth/security.py`
- `backend/app/api/routers/auth.py`
- `backend/app/api/dependencies.py`
- `backend/app/core/credential_crypto.py`
- `backend/app/services/credential_migration.py`
- `backend/app/schemas/token.py`
- `backend/app/schemas/user.py`
- `backend/test_oauth.py`

### Summary of Audit Findings

| Finding ID | Vulnerability Name | Severity | CWE | CVSS v3.1 | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **AUTH-01** | Account Takeover via Insecure Account Linking & Pre-Registration in OAuth Flow | **High** | CWE-287, CWE-384 | 8.1 | Confirmed |
| **AUTH-02** | Observable Timing Discrepancy & Response Difference Enabling User Enumeration | **Medium** | CWE-208, CWE-204 | 5.3 | Confirmed |
| **AUTH-03** | Missing Rate Limiting on Auth Routes Permitting Credential Stuffing & Bcrypt DoS | **High** | CWE-307, CWE-400 | 8.6 | Confirmed |
| **AUTH-04** | Ineffective Session Invalidation on Logout & Lack of JWT Revocation Mechanism | **Medium** | CWE-613 | 5.8 | Confirmed |
| **AUTH-05** | Mutable Subject Identifier (`email`) & Missing JWT Standard Security Claims | **Medium** | CWE-287, CWE-1188 | 4.2 | Confirmed |
| **AUTH-06** | Missing Password Length & Complexity Constraints with Bcrypt Truncation Risk | **Medium** | CWE-521, CWE-20 | 6.5 | Confirmed |
| **AUTH-07** | Dual-Channel Cookie Authentication Lacking CSRF Protection for State Changes | **Medium** | CWE-352 | 6.8 | Confirmed |
| **AUTH-08** | Hardcoded PBKDF2 Salt & Insecure Cryptographic Key Reuse in Credential Encryption | **High** | CWE-760, CWE-327 | 5.9 | Confirmed |
| **AUTH-09** | GitHub OAuth Callback Overwrites Scoped Personal Access Tokens with Email-Only Token | **Medium** | CWE-684, CWE-285 | 6.3 | Confirmed |
| **AUTH-10** | Incomplete Credential Redaction Pattern Omitting GitHub User OAuth Tokens (`ghu_`) | **Low** | CWE-532 | 3.3 | Confirmed |
| **AUTH-11** | Unbounded Memory Consumption & Race Conditions in Token Migration and Rotation | **Low** | CWE-362, CWE-770 | 3.1 | Confirmed |
| **AUTH-12** | Test Script with Mock OAuth Workflow Committed to Backend Root Directory | **Informational**| CWE-540 | 0.0 | Confirmed |

---

## Detailed Evaluation by Audit Domain

### Domain 1: Password Hashing (bcrypt / passlib configuration, truncation risks, salts)
- **Positive Findings:**
  - Password hashing relies on the modern, proven `bcrypt` library (`backend/app/auth/security.py`).
  - Salt generation employs `bcrypt.gensalt()`, providing cryptographically secure per-password salt generation with default 12 rounds.
  - Password verification uses `bcrypt.checkpw()`, which enforces constant-time comparison internally against timing attacks.
- **Deficiencies Identified:**
  - `UserCreate` schema (`backend/app/schemas/user.py`) applies zero length and complexity constraints. Passwords of length 0 or 1 character are permitted.
  - Standard `bcrypt` inherently truncates passwords at 72 bytes (or raises an unhandled `ValueError` in newer versions of the `bcrypt` library). No pre-hashing validation or SHA-256 pre-hashing step is implemented (*Finding AUTH-06*).
  - Bcrypt cost factor is hardcoded to `bcrypt.gensalt()` default without configuration exposure for environment-specific tuning.

### Domain 2: JWT Lifecycle & Token Management
- **Positive Findings:**
  - Algorithm pinning is enforced during token verification in `backend/app/api/dependencies.py` via `algorithms=[settings.JWT_ALGORITHM]`, successfully preventing algorithm confusion attacks (e.g., `'none'` algorithm or HMAC-to-RSA public key confusion).
  - Token signature verification uses python-jose with explicit key verification.
  - Expiration timestamp `exp` is consistently computed with explicit timezone awareness (`datetime.now(timezone.utc)`).
- **Deficiencies Identified:**
  - No revocation or blocklist mechanism exists. JWTs are stateless without server-side tracking (e.g., in Redis). A compromised token remains valid until `exp` (*Finding AUTH-04*).
  - `sub` claim stores user email rather than persistent, immutable user UUID. If an email is modified, deleted, or re-registered, token ambiguity arises (*Finding AUTH-05*).
  - Missing security claims: tokens do not include `iat` (issued at), `nbf` (not before), `jti` (JWT ID for replay prevention), or `token_type` (e.g. `access` vs `refresh`) (*Finding AUTH-05*).
  - No refresh token flow is implemented; single short/medium-lived access tokens are issued.

### Domain 3: Authentication Endpoints & OAuth Flows
- **Positive Findings:**
  - GitHub OAuth initiation (`/auth/github/login`) generates a cryptographically secure 32-byte URL-safe state parameter via `secrets.token_urlsafe(32)`.
  - State parameter verification in `/auth/github/callback` leverages `secrets.compare_digest(oauth_state, state)` for constant-time comparison.
  - State cookie is configured with `httponly=True` and `samesite="lax"`.
  - GitHub token exchange explicitly provides `redirect_uri` matching the configured callback.
- **Deficiencies Identified:**
  - Automatic account linking creates an Account Takeover vulnerability: if a user registered with password `victim@example.com` (which has no email verification requirement), an attacker with a verified GitHub email can link to that account, or an attacker can pre-register victim's email before the victim links GitHub (*Finding AUTH-01*).
  - GitHub OAuth authorization requests only `scope=user:email`, yet writes the returned access token to `user.github_access_token` (clobbering repo-level access tokens configured for PR analysis) (*Finding AUTH-09*).
  - Dual authentication accepting both Bearer headers and ambient cookies without CSRF validation on state-modifying endpoints (`DELETE /me`, `POST /github-token`) (*Finding AUTH-07*).
  - Observable response and timing discrepancies enable user enumeration on `/register` and `/login` (*Finding AUTH-02*).

### Domain 4: Authorization & Access Control
- **Positive Findings:**
  - Object-Level Authorization (BOLA/IDOR prevention): The authenticated endpoints (`/auth/me`, `/auth/github-token`) resolve target user records strictly through the dependency `get_current_user` extracted from the cryptographically validated token. No client-supplied user ID is accepted, eliminating IDOR risks on these user-management routes.
  - The `UserResponse` schema (`backend/app/schemas/user.py`) cleanly filters internal fields (`password_hash`, `github_access_token`), ensuring sensitive credentials are never leaked in API responses.
- **Deficiencies Identified:**
  - Complete absence of Role-Based Access Control (RBAC) or permission scopes. The user model and dependency hierarchy do not support role differentiation or privilege levels.
  - Sensitive operations (`DELETE /auth/me`, updating API keys) require no step-up authentication or password confirmation.

### Domain 5: GitHub Access Token Encryption and Storage
- **Positive Findings:**
  - Tokens are encrypted at rest using Fernet symmetric encryption before being committed to the database.
  - Fernet tokens are prefixed with `enc:v1:`, enabling clean identification of encrypted payloads and migration idempotency.
  - Key rotation service (`rotate_credential_encryption_keys`) implements preflight canary checks, supports graceful fallback to older keys, and wraps updates in database transactions.
  - String masking utilities (`mask_credential`, `redact_secrets_from_text`) are implemented.
- **Deficiencies Identified:**
  - Algorithm choice: The cryptographic engine utilizes `Fernet` (AES-128-CBC + HMAC-SHA256), rather than modern hardware-accelerated AEAD ciphers like AES-256-GCM.
  - Static Salt: Key derivation uses PBKDF2HMAC with a hardcoded static salt `DERIVATION_SALT = b"codebase_ai_credentials_salt_v1"` (*Finding AUTH-08*).
  - Key Reuse / Fallback: `get_credential_fernet_key` falls back to deriving keys from `JWT_SECRET` in non-production. In `get_decryption_fernet_keys`, the derived `JWT_SECRET` key is included unconditionally, even in production (*Finding AUTH-08*).
  - `validate_production_keys()` is defined in `credential_crypto.py` but is never executed during startup or in any auth routine.
  - Token Redaction Regex Gap: `CREDENTIAL_PATTERNS` fails to scrub `ghu_` (GitHub User-to-Server) OAuth tokens (*Finding AUTH-10*).
  - Migration & Rotation Concurrency: `migrate_plaintext_user_tokens` and `rotate_credential_encryption_keys` lack row-level locking (`with_for_update()`) and batching, risking race conditions and memory exhaustion (*Finding AUTH-11*).

### Domain 6: Rate Limiting & Abuse Prevention
- **Deficiencies Identified:**
  - Zero rate limiting or brute force throttling across all authentication routes (`/auth/login`, `/auth/register`, `/auth/github-token`, `/auth/github/login`).
  - Bcrypt hashing requires significant CPU time (~100-300ms per attempt). Unauthenticated attackers can bombard `/auth/login` and `/auth/register` with concurrent requests, inducing severe CPU starvation and Denial of Service (*Finding AUTH-03*).

---

## Comprehensive Vulnerability Findings (14-Point Structure)

```
Finding Breakdown:
AUTH-01: [High] Account Takeover via Insecure Account Linking & Pre-Registration
AUTH-02: [Medium] Observable Timing Discrepancy & Response Difference Enabling User Enumeration
AUTH-03: [High] Missing Rate Limiting on Auth Routes Permitting Credential Stuffing & Bcrypt DoS
AUTH-04: [Medium] Ineffective Session Invalidation on Logout & Lack of JWT Revocation Mechanism
AUTH-05: [Medium] Mutable Subject Identifier (`email`) & Missing JWT Standard Security Claims
AUTH-06: [Medium] Missing Password Length & Complexity Constraints with Bcrypt Truncation Risk
AUTH-07: [Medium] Dual-Channel Cookie Authentication Lacking CSRF Protection for State Changes
AUTH-08: [High] Hardcoded PBKDF2 Salt & Insecure Cryptographic Key Reuse in Credential Encryption
AUTH-09: [Medium] GitHub OAuth Callback Overwrites Scoped Personal Access Tokens with Email-Only Token
AUTH-10: [Low] Incomplete Credential Redaction Pattern Omitting GitHub User OAuth Tokens (`ghu_`)
AUTH-11: [Low] Unbounded Memory Consumption & Race Conditions in Token Migration and Rotation
AUTH-12: [Informational] Test Script with Mock OAuth Workflow Committed to Backend Root Directory
```

---

### Finding AUTH-01: Account Takeover via Insecure Account Linking & Pre-Registration in OAuth Flow

1. **Finding ID:** AUTH-01
2. **Vulnerability Name:** Pre-Account Takeover and Insecure Account Linking in GitHub OAuth Callback
3. **Severity:** High
4. **CWE Classification:** CWE-287 (Improper Authentication), CWE-384 (Session Fixation), CWE-863 (Incorrect Authorization)
5. **CVSS v3.1 Score & Vector:** 8.1 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/api/routers/auth.py`, lines 165–179
7. **Relevant Code Evidence:**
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
       await db.refresh(user)
   else:
       user.github_access_token = encrypt_credential(access_token)
       await db.commit()
       await db.refresh(user)
       
   access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
   jwt_token = create_access_token(
       data={"sub": user.email}, expires_delta=access_token_expires
   )
   ```
8. **Technical Explanation:**
   The GitHub OAuth callback receives a verified email address from GitHub and queries the database for an existing user matching that email. If a user already exists with that email (originally registered via email/password), the application automatically associates the OAuth session with that existing account and issues a valid session JWT, without prompting for the existing password or requiring user confirmation.
   Simultaneously, the `/auth/register` endpoint has no email verification requirement. Anyone can register any email address with an arbitrary password.
9. **Root Cause:**
   Absence of an explicit account-linking verification workflow and absence of mandatory email ownership verification during local registration.
10. **Reproducible Attack Scenario:**
    - *Scenario A (Pre-Account Takeover / Trap Account):*
      1. Attacker identifies that victim uses `developer@victim-company.com` on GitHub.
      2. Attacker visits `/auth/register` and registers `developer@victim-company.com` with attacker's password (`P@ssw0rd123!`). No verification email is sent.
      3. Later, the victim visits the platform and clicks "Login with GitHub".
      4. GitHub authenticates the victim and redirects to `/auth/github/callback`.
      5. The backend locates the existing record created by the attacker, stores the victim's GitHub access token, and logs the victim in.
      6. The attacker can now log in at any time via `/auth/login` using `developer@victim-company.com` and `P@ssw0rd123!`, gaining full access to the victim's account, projects, and the victim's stored GitHub credentials.
    - *Scenario B (Secondary Email Hijack):*
      An attacker who controls a domain or email alias added to their own GitHub profile (which may match an existing password user) can trigger OAuth login and hijack the target account if primary/verified email parsing matches.
11. **Potential User & Business Impact:**
    Total compromise of user accounts, exposure of private codebases and GitHub tokens, and violation of confidentiality and integrity of all user assets.
12. **Recommended Remediation:**
    - When a user signs in via OAuth and a local password account already exists:
      1. Do NOT automatically log them in or link accounts.
      2. Prompt the user to authenticate using their existing password to authorize linking the GitHub identity to the local account.
      3. Alternatively, decouple OAuth identities into an `OAuthAccount` table referencing `user_id`, requiring explicit user-initiated linking from within an authenticated session.
    - Enforce email verification (e.g. sending a time-limited signed verification token via email) before activating local password accounts.
13. **Verification or Regression Test:**
    - Create a test where user `test@example.com` is registered via `/auth/register`.
    - Simulate an OAuth callback returning `primary_email = "test@example.com"`.
    - Assert that the response refuses automatic token minting and redirects to an account linking confirmation challenge requiring password verification.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-02: Observable Timing Discrepancy & Response Difference Enabling User Enumeration

1. **Finding ID:** AUTH-02
2. **Vulnerability Name:** Observable Timing Discrepancy and Response Discrepancy Enabling User Enumeration
3. **Severity:** Medium
4. **CWE Classification:** CWE-208 (Observable Timing Discrepancy), CWE-204 (Observable Response Discrepancy)
5. **CVSS v3.1 Score & Vector:** 5.3 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/api/routers/auth.py`, lines 26–29, 40–49
7. **Relevant Code Evidence:**
   ```python
   # Registration response discrepancy (backend/app/api/routers/auth.py:26-29)
   stmt = select(User).where(User.email == user_in.email)
   result = await db.execute(stmt)
   if result.scalar_one_or_none():
       raise HTTPException(status_code=400, detail="Email already registered")
   
   # Login timing discrepancy (backend/app/api/routers/auth.py:40-49)
   stmt = select(User).where(User.email == form_data.username)
   result = await db.execute(stmt)
   user = result.scalar_one_or_none()
   
   if not user or not verify_password(form_data.password, user.password_hash):
       raise HTTPException(
           status_code=status.HTTP_401_UNAUTHORIZED,
           detail="Incorrect email or password",
           headers={"WWW-Authenticate": "Bearer"},
       )
   ```
8. **Technical Explanation:**
   Two distinct user enumeration vectors exist:
   1. On `/auth/register`, if the email exists, the endpoint explicitly returns HTTP 400 with `"Email already registered"`. If it does not exist, it proceeds to hash the password and return HTTP 201.
   2. On `/auth/login`, Python short-circuit evaluation (`if not user or not verify_password(...)`) causes requests with non-existent usernames to return immediately (~1–5ms database lookup), while requests with valid registered emails incur the computationally intensive `bcrypt.checkpw()` calculation (~100–300ms).
9. **Root Cause:**
   Direct exposure of email uniqueness conflicts on registration, and short-circuit boolean evaluation skipping password hashing for invalid usernames.
10. **Reproducible Attack Scenario:**
    An unauthenticated external attacker sends a list of 1,000 corporate email addresses to `/auth/login`. By measuring response times (e.g. <10ms vs >150ms), or by querying `/auth/register` and checking for "Email already registered", the attacker identifies exactly which employees possess accounts on the system for targeted phishing or password spraying.
11. **Potential User & Business Impact:**
    Reconnaissance enabling targeted spear-phishing, credential stuffing, and user privacy exposure.
12. **Recommended Remediation:**
    - On `/auth/login`: If `user is None`, execute a dummy bcrypt hash check against a pre-computed dummy hash with identical rounds before raising HTTP 401, equalizing execution time.
    - On `/auth/register`: In production environments with email verification, return a generic message ("If an account exists, a verification link has been sent") rather than leaking registration presence.
13. **Verification or Regression Test:**
    Perform statistical timing analysis measuring latency of 50 requests with existing emails vs 50 requests with nonexistent emails. The mean latency difference should not be statistically distinguishable.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-03: Missing Rate Limiting on Auth Routes Permitting Credential Stuffing & Bcrypt DoS

1. **Finding ID:** AUTH-03
2. **Vulnerability Name:** Absence of Rate Limiting and Brute Force Protections Leading to Credential Stuffing and Bcrypt Resource Exhaustion (DoS)
3. **Severity:** High
4. **CWE Classification:** CWE-307 (Improper Restriction of Excessive Authentication Attempts), CWE-400 (Uncontrolled Resource Consumption)
5. **CVSS v3.1 Score & Vector:** 8.6 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:L/A:H`)
6. **Exact Affected File & Line Numbers:** `backend/app/api/routers/auth.py`, lines 23–56, 77–102
7. **Relevant Code Evidence:**
   ```python
   # backend/app/api/routers/auth.py:23, 38, 77
   @router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
   async def register(user_in: UserCreate, db: AsyncSession = Depends(get_db)):
   ...
   @router.post("/login", response_model=Token)
   async def login(form_data: OAuth2PasswordRequestForm = Depends(), db: AsyncSession = Depends(get_db)):
   ...
   @router.get("/github/login")
   async def github_login(response: Response):
   ```
8. **Technical Explanation:**
   None of the authentication endpoints implement rate limiting, request throttling, IP reputation filtering, CAPTCHA, or account lockout mechanisms.
   Furthermore, bcrypt is designed to be CPU-heavy. Each invocation of `verify_password` or `get_password_hash` consumes substantial CPU cycles.
9. **Root Cause:**
   No rate limiting middleware or decorators (such as `slowapi` or Redis-backed token bucket limiters) are applied to the authentication router.
10. **Reproducible Attack Scenario:**
    - *Scenario 1 (Credential Stuffing):* Attacker streams millions of known leaked credentials against `/auth/login` without experiencing delays or bans until valid credentials succeed.
    - *Scenario 2 (Asymmetric DoS via Bcrypt):* Attacker sends 100 concurrent requests per second to `/auth/login` with valid usernames or to `/auth/register`. Each request pins a CPU core for 100–300ms, driving server CPU utilization to 100% and causing denial of service for all application users.
11. **Potential User & Business Impact:**
    Account takeover via brute-force dictionary attacks and total application outage due to CPU exhaustion.
12. **Recommended Remediation:**
    - Integrate rate limiting (e.g., using `slowapi` with Redis) on `/auth/login` (e.g., 5 requests/minute per IP, 10 requests/minute per username).
    - Implement exponential backoff or progressive delays for failed login attempts.
    - Add rate limiting to `/auth/register` (e.g., 3 registrations/hour per IP).
13. **Verification or Regression Test:**
    Execute 20 rapid successive POST requests to `/auth/login` from the same client test harness. Verify that HTTP 429 Too Many Requests is triggered after the configured threshold.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-04: Ineffective Session Invalidation on Logout & Lack of JWT Revocation Mechanism

1. **Finding ID:** AUTH-04
2. **Vulnerability Name:** Ineffective Session Invalidation on Logout and Lack of Token Revocation
3. **Severity:** Medium
4. **CWE Classification:** CWE-613 (Insufficient Session Expiration)
5. **CVSS v3.1 Score & Vector:** 5.8 (`CVSS:3.1/AV:N/AC:H/PR:L/UI:N/S:U/C:H/I:L/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/api/routers/auth.py`, lines 61–75; `backend/app/auth/security.py`, lines 14–22; `backend/app/api/dependencies.py`, lines 21–35
7. **Relevant Code Evidence:**
   ```python
   # backend/app/api/routers/auth.py:66-75
   @router.post("/logout")
   async def logout(response: Response):
       response.delete_cookie(
           key="access_token",
           httponly=True,
           secure=settings.ENVIRONMENT != "development",
           samesite="lax",
           path="/"
       )
       return {"message": "Logged out successfully"}
   ```
8. **Technical Explanation:**
   JWTs are stateless. The `/auth/logout` endpoint merely deletes the client cookie `access_token`. It does not take any parameter identifying the token, does not check authentication, and does not record the token in a server-side revocation list or Redis blocklist.
   If a client authenticates using the Authorization Bearer header, or if an attacker has intercepted the cookie/token before logout, the token remains fully functional and accepted by `get_current_user` until its `exp` duration (configured by `ACCESS_TOKEN_EXPIRE_MINUTES`) expires.
   Similarly, when an account is deleted via `DELETE /auth/me`, issued tokens are not tracked or invalidated.
9. **Root Cause:**
   Stateless JWT issuance without a token revocation or blocklist persistence layer.
10. **Reproducible Attack Scenario:**
    1. User logs in on a shared computer or browser session and receives an access token (stored in cookie or local storage).
    2. An eavesdropper or malicious extension extracts the JWT token.
    3. The user explicitly clicks "Log Out", receiving `{"message": "Logged out successfully"}`.
    4. The attacker transmits the previously extracted JWT in the `Authorization: Bearer <token>` header to `/auth/me` or other protected APIs.
    5. The backend accepts the token and permits full unauthorized access.
11. **Potential User & Business Impact:**
    Post-logout session persistence, token hijacking, and unauthorized continued access after user logout.
12. **Recommended Remediation:**
    - Introduce a token revocation store (e.g. Redis key `revoked_tokens:{jti}` with TTL matching remaining token lifespan).
    - Include a unique `jti` (JWT ID) in every token.
    - In `logout`, extract the current user's token and store its `jti` in the revocation store.
    - Check token `jti` against the revocation store in `get_current_user`.
13. **Verification or Regression Test:**
    - Obtain token via login.
    - Call `/auth/logout`.
    - Immediately attempt to access `/auth/me` using the same token in the `Authorization` header.
    - Assert that HTTP 401 Unauthorized is returned.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-05: Mutable Subject Identifier (`email`) & Missing JWT Standard Security Claims

1. **Finding ID:** AUTH-05
2. **Vulnerability Name:** Mutable Subject Identifier (`email`) and Missing Standard JWT Security Claims
3. **Severity:** Medium
4. **CWE Classification:** CWE-287 (Improper Authentication), CWE-1188 (Insecure Default Initialization of Resource)
5. **CVSS v3.1 Score & Vector:** 4.2 (`CVSS:3.1/AV:N/AC:H/PR:L/UI:N/S:U/C:L/I:L/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/auth/security.py`, lines 14–22; `backend/app/api/routers/auth.py`, lines 52–54, 181–183; `backend/app/api/dependencies.py`, lines 27–35
7. **Relevant Code Evidence:**
   ```python
   # backend/app/auth/security.py:14-22
   def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
       to_encode = data.copy()
       if expires_delta:
           expire = datetime.now(timezone.utc) + expires_delta
       else:
           expire = datetime.now(timezone.utc) + timedelta(minutes=15)
       to_encode.update({"exp": expire})
       encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
       return encoded_jwt
   
   # backend/app/api/routers/auth.py:52-54
   access_token = create_access_token(
       data={"sub": user.email}, expires_delta=access_token_expires
   )
   ```
8. **Technical Explanation:**
   - Under RFC 7519 §4.1.2, the `sub` (Subject) claim must uniquely and immutably identify the principal. Using `user.email` binds the token identity to a mutable string. If an account is deleted and another user later registers the same email address, pre-existing unexpired tokens become valid for the new account holder.
   - The token payload omits crucial claims:
     - `iat` (Issued At): prevents tokens from being accepted if issued prior to a password reset.
     - `nbf` (Not Before): prevents early token consumption.
     - `jti` (JWT ID): prevents token replay and precludes revocation tracking.
     - `token_type`: prevents token confusion if other token types (e.g., refresh or password reset tokens) are introduced.
9. **Root Cause:**
   Minimal dictionary construction in `create_access_token` omitting standard RFC 7519 security claims.
10. **Reproducible Attack Scenario:**
    User A deletes their account associated with `dev@company.com`. User B subsequently signs up with `dev@company.com`. If User A preserved an active token (or if an attacker stole User A's token before deletion), the token immediately resolves to User B's new account because `dependencies.py` queries `where(User.email == token_data.email)`.
11. **Potential User & Business Impact:**
    Cross-user identity collision, token confusion across disparate workflows, and lack of replay defense.
12. **Recommended Remediation:**
    - Use `str(user.id)` (UUID) as the `sub` claim in `create_access_token`.
    - Update `dependencies.py` to select users by `User.id == uuid.UUID(payload.get("sub"))`.
    - Add `iat`, `jti` (`secrets.token_urlsafe(16)`), and `token_type: "access"` claims to the token payload.
13. **Verification or Regression Test:**
    Decode an issued token using `jwt.decode` (without verify) and assert that `sub` is a valid UUID, `iat` is present, `jti` is present, and `token_type == "access"`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-06: Missing Password Length & Complexity Constraints with Bcrypt Truncation Risk

1. **Finding ID:** AUTH-06
2. **Vulnerability Name:** Missing Password Length and Complexity Constraints with Bcrypt 72-Byte Truncation Risk
3. **Severity:** Medium
4. **CWE Classification:** CWE-521 (Weak Password Requirements), CWE-20 (Improper Input Validation)
5. **CVSS v3.1 Score & Vector:** 6.5 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:L/A:L`)
6. **Exact Affected File & Line Numbers:** `backend/app/schemas/user.py`, lines 8–9; `backend/app/auth/security.py`, lines 10–12
7. **Relevant Code Evidence:**
   ```python
   # backend/app/schemas/user.py:8-9
   class UserCreate(UserBase):
       password: str
       
   # backend/app/auth/security.py:10-12
   def get_password_hash(password: str) -> str:
       salt = bcrypt.gensalt()
       return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')
   ```
8. **Technical Explanation:**
   - In `UserCreate`, `password` is typed simply as `str` without Pydantic validators (`min_length`, `max_length`, regex). A user can register with a single whitespace or single character password.
   - The Bcrypt algorithm operates on a maximum byte length of 72 bytes. When passwords exceed 72 bytes, standard bcrypt behavior silently truncates all subsequent bytes. Two passwords identical in their first 72 bytes (or ~18 multi-byte UTF-8 characters) match the exact same hash.
   - In modern Python `bcrypt` (>= 4.0.0), passing >72 bytes directly to `bcrypt.hashpw` raises an unhandled `ValueError: password cannot be longer than 72 bytes`, resulting in an unhandled 500 Internal Server Error when users submit long passwords or passphrases.
9. **Root Cause:**
   Lack of input validation on `UserCreate.password` and lack of pre-hashing or length capping before `bcrypt.hashpw`.
10. **Reproducible Attack Scenario:**
    - An attacker submits a 73-character password during registration: `A` * 72 + `B`.
    - During login, the attacker provides `A` * 72 + `C`.
    - Bcrypt truncates both to `A` * 72 and grants access, violating password integrity.
    - Alternatively, an attacker submits a 20MB string payload in `password`, causing excessive CPU and memory consumption during `password.encode('utf-8')` before crashing with 500.
11. **Potential User & Business Impact:**
    Weak user passwords susceptible to dictionary attacks, unexpected login collisions, and server 500 errors on valid passphrases.
12. **Recommended Remediation:**
    - Update `UserCreate` with Pydantic field validation:
      `password: str = Field(..., min_length=12, max_length=128)`
    - Implement a pre-hashing step (e.g. SHA-256 digest or HMAC) before bcrypt hashing if arbitrary passphrase lengths must be supported, or enforce max length <= 72 bytes.
13. **Verification or Regression Test:**
    - Attempt to register with password `"short"`. Assert HTTP 422 Unprocessable Entity is returned.
    - Attempt to register with password of 100 characters. Assert validation cleanly handles or rejects according to specification.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-07: Dual-Channel Cookie Authentication Lacking CSRF Protection for State Changes

1. **Finding ID:** AUTH-07
2. **Vulnerability Name:** Dual-Channel Cookie/Bearer Authentication Without CSRF Protection for State-Changing Operations
3. **Severity:** Medium
4. **CWE Classification:** CWE-352 (Cross-Site Request Forgery)
5. **CVSS v3.1 Score & Vector:** 6.8 (`CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:U/C:L/I:H/A:H`)
6. **Exact Affected File & Line Numbers:** `backend/app/api/dependencies.py`, lines 21–25; `backend/app/api/routers/auth.py`, lines 61–65, 203–218
7. **Relevant Code Evidence:**
   ```python
   # backend/app/api/dependencies.py:21-25
   if not token:
       token = request.cookies.get("access_token")
       
   if not token:
       raise credentials_exception
   
   # backend/app/api/routers/auth.py:61-65
   @router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
   async def delete_user_me(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
       await db.delete(current_user)
       await db.commit()
       
   # backend/app/api/routers/auth.py:203-208
   @router.post("/github-token")
   async def update_github_token(
       request: GithubTokenUpdateRequest,
       current_user: User = Depends(get_current_user),
       db: AsyncSession = Depends(get_db)
   ):
   ```
8. **Technical Explanation:**
   `get_current_user` allows authentication via an ambient `access_token` cookie. The cookie is configured with `samesite="lax"`.
   While `samesite="lax"` prevents standard cross-site POST form submissions in modern browsers, dual-channel APIs that accept cookies for state-changing operations (`DELETE /auth/me`, `POST /auth/github-token`, `POST /auth/logout`) lack standard anti-CSRF token verification (such as custom header validation `X-CSRF-Token` or Double-Submit Cookie).
   In situations involving subdomain takeovers, cross-site scripting on adjacent subdomains, top-level navigations, or legacy browser clients, the ambient cookie is sent automatically, allowing CSRF execution.
9. **Root Cause:**
   Ambient cookie acceptance as an authentication fallback without enforcing anti-CSRF headers or CSRF tokens for cookie-authenticated sessions.
10. **Reproducible Attack Scenario:**
    If CodeBase AI is hosted under a domain with shared subdomains or if CORS credentials are unintentionally permitted, a malicious page on an affiliated domain can issue requests to `/auth/me` or `/auth/github-token`. Because credentials (cookies) are attached automatically by the browser and no anti-CSRF header is required by `get_current_user`, the backend deletes the user's account or mutates their GitHub token.
11. **Potential User & Business Impact:**
    Unintended account deletion, unauthorized tampering with user GitHub tokens, or forced logout.
12. **Recommended Remediation:**
    - If cookie authentication is supported, require an `X-Requested-With` or `X-CSRF-Token` header on all non-idempotent HTTP methods (`POST`, `PUT`, `PATCH`, `DELETE`).
    - Alternatively, restrict API authentication purely to the `Authorization: Bearer <token>` header, leaving cookie storage solely for frontend-to-BFF proxy architectures.
13. **Verification or Regression Test:**
    Submit a POST request to `/auth/github-token` with the `access_token` cookie attached but lacking an `Authorization` header and anti-CSRF token. Ensure the request is rejected if CSRF defenses are active.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-08: Hardcoded PBKDF2 Salt & Insecure Cryptographic Key Reuse in Credential Encryption

1. **Finding ID:** AUTH-08
2. **Vulnerability Name:** Hardcoded Static PBKDF2 Salt and Insecure Cryptographic Key Fallback in Credential Encryption
3. **Severity:** High
4. **CWE Classification:** CWE-760 (Use of One-Way Hash with a Predictable Salt), CWE-327 (Use of a Broken or Risky Cryptographic Algorithm)
5. **CVSS v3.1 Score & Vector:** 5.9 (`CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/core/credential_crypto.py`, lines 14–15, 30–45, 95–116, 146–154
7. **Relevant Code Evidence:**
   ```python
   # backend/app/core/credential_crypto.py:14-15
   CIPHERTEXT_PREFIX = "enc:v1:"
   DERIVATION_SALT = b"codebase_ai_credentials_salt_v1"
   
   # backend/app/core/credential_crypto.py:38-44
   kdf = PBKDF2HMAC(
       algorithm=hashes.SHA256(),
       length=32,
       salt=DERIVATION_SALT,
       iterations=100000,
   )
   
   # backend/app/core/credential_crypto.py:146-154
   jwt_secret = getattr(settings, "JWT_SECRET", None)
   if jwt_secret and jwt_secret.strip():
       try:
           jwt_k = derive_fernet_key_from_secret(jwt_secret.strip())
           if jwt_k not in keys:
               keys.append(jwt_k)
       except Exception:
           pass
   ```
8. **Technical Explanation:**
   - *Static Salt:* `DERIVATION_SALT` is a hardcoded constant across all installations. When users supply arbitrary secrets via `CREDENTIAL_ENCRYPTION_KEY` or `JWT_SECRET`, deriving keys with a globally known salt enables attackers to compute precomputed dictionary/rainbow attacks against derived keys.
   - *Key Reuse Violation:* In non-production environments, credential encryption derives its key directly from `JWT_SECRET`. Worse, in `get_decryption_fernet_keys()`, `JWT_SECRET` is added to candidate decryption keys unconditionally, even in production environments.
   - *Unenforced Startup Validation:* The function `validate_production_keys()` is defined in `credential_crypto.py` (lines 62–85) but is never called anywhere in the authentication or credential lifecycle modules.
   - *Cipher Choice Discrepancy:* `Fernet` provides AES-128 in CBC mode with PKCS7 padding and HMAC-SHA256, rather than AES-256-GCM.
9. **Root Cause:**
   Static derivation parameters and fallback key logic violating cryptographic key separation principles.
10. **Reproducible Attack Scenario:**
    1. An operator misconfigures `CREDENTIAL_ENCRYPTION_KEY` or an attacker dumps database records containing `enc:v1:...` tokens.
    2. Because `DERIVATION_SALT` is hardcoded in the open-source codebase, an attacker with a leaked hash or guessable `JWT_SECRET` can compute offline PBKDF2 rainbow tables to decrypt all stored GitHub tokens in the database.
11. **Potential User & Business Impact:**
    Decryption of stored third-party credentials (GitHub access tokens) across all tenant accounts.
12. **Recommended Remediation:**
    - Call `validate_production_keys()` on application startup (e.g. inside FastAPI lifespan handler) and fail hard if `CREDENTIAL_ENCRYPTION_KEY` is missing or equal to `JWT_SECRET`.
    - Remove the automatic fallback to `JWT_SECRET` from `get_decryption_fernet_keys()` in production.
    - Require `CREDENTIAL_ENCRYPTION_KEY` to be a pre-generated, cryptographically secure 256-bit Fernet key (generated via `Fernet.generate_key()`) rather than deriving from arbitrary strings with a static salt.
13. **Verification or Regression Test:**
    - Set `ENVIRONMENT=production`, configure `CREDENTIAL_ENCRYPTION_KEY` equal to `JWT_SECRET`, and assert that the application refuses to start up.
    - Verify that `get_decryption_fernet_keys()` does not load `JWT_SECRET` when `ENVIRONMENT=production`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-09: GitHub OAuth Callback Overwrites Scoped Personal Access Tokens with Email-Only Token

1. **Finding ID:** AUTH-09
2. **Vulnerability Name:** GitHub OAuth Callback Overwrites Scoped Personal Access Tokens with Email-Only Token
3. **Severity:** Medium
4. **CWE Classification:** CWE-684 (Incorrect Provisioning of Specified Functionality), CWE-285 (Improper Authorization)
5. **CVSS v3.1 Score & Vector:** 6.3 (`CVSS:3.1/AV:N/AC:L/PR:L/UI:R/S:U/C:N/I:L/A:H`)
6. **Exact Affected File & Line Numbers:** `backend/app/api/routers/auth.py`, lines 88, 171, 176, 203–218
7. **Relevant Code Evidence:**
   ```python
   # backend/app/api/routers/auth.py:88
   github_auth_url = (
       f"https://github.com/login/oauth/authorize"
       f"?client_id={settings.GITHUB_CLIENT_ID}"
       f"&redirect_uri={settings.GITHUB_REDIRECT_URI}"
       f"&scope=user:email"
       f"&state={state}"
   )
   
   # backend/app/api/routers/auth.py:175-178
   else:
       user.github_access_token = encrypt_credential(access_token)
       await db.commit()
       await db.refresh(user)
   ```
8. **Technical Explanation:**
   The GitHub OAuth flow requests only `scope=user:email` (line 88). This token has zero repository read/write access.
   However, upon successful authentication in `github_callback` (line 176), the application overwrites `user.github_access_token` with this new token.
   According to line 210, `user.github_access_token` is the personal GitHub access token used by the system for read-only PR analysis.
   If a user previously entered a personal access token with repository scopes via `POST /auth/github-token`, signing in via GitHub OAuth silently destroys that token and replaces it with a token restricted solely to reading the user's email address.
9. **Root Cause:**
   Conflating identity authentication tokens (OAuth `user:email`) with resource access tokens (repository analysis PAT) in the same database field.
10. **Reproducible Attack Scenario:**
    1. A legitimate user configures a repository access token via `POST /auth/github-token` to enable automated PR analysis.
    2. At a later date, the user logs in using "Sign in with GitHub".
    3. The application replaces the user's repository access token with the OAuth token containing only `user:email` scope.
    4. Subsequent PR reviews or repository integrations fail with HTTP 403 / 404 from GitHub due to insufficient scope.
11. **Potential User & Business Impact:**
    Silent degradation of application functionality, breaking code analysis features, and user workflow disruption.
12. **Recommended Remediation:**
    - Separate database columns: use `oauth_identity_token` for OAuth login artifacts and `github_pat` for repository access credentials.
    - If `github_access_token` is intended to power repo features, request appropriate repository scopes (`repo` or `public_repo`) in `github_login`, or do not overwrite `github_access_token` if already populated.
13. **Verification or Regression Test:**
    - Set `user.github_access_token` to a dummy PAT.
    - Execute GitHub OAuth callback for that user.
    - Assert that existing repository tokens are preserved or stored in distinct fields.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-10: Incomplete Credential Redaction Pattern Omitting GitHub User OAuth Tokens (`ghu_`)

1. **Finding ID:** AUTH-10
2. **Vulnerability Name:** Incomplete Credential Redaction Pattern Omitting GitHub User OAuth Tokens (`ghu_`)
3. **Severity:** Low
4. **CWE Classification:** CWE-532 (Insertion of Sensitive Information into Log File)
5. **CVSS v3.1 Score & Vector:** 3.3 (`CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:L/I:N/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/core/credential_crypto.py`, lines 18–26, 250–262
7. **Relevant Code Evidence:**
   ```python
   # backend/app/core/credential_crypto.py:18-26
   CREDENTIAL_PATTERNS = [
       re.compile(r'ghp_[A-Za-z0-9_]{20,}'),
       re.compile(r'gho_[A-Za-z0-9_]{20,}'),
       re.compile(r'github_pat_[A-Za-z0-9_]{20,}'),
       re.compile(r'enc:v1:[A-Za-z0-9_\-=]{20,}'),
       re.compile(r'(?i)bearer\s+[A-Za-z0-9_\-\.]{20,}'),
       re.compile(r'(?:postgres|postgresql)(?:\+[a-z0-9_]+)?://[^:\s]+:[^@\s]+@[^\s]+'),
       re.compile(r'AIza[0-9A-Za-z-_]{35}'),
   ]
   ```
8. **Technical Explanation:**
   GitHub OAuth user-to-server tokens are prefixed with `ghu_` (GitHub User token), and refresh tokens are prefixed with `ghr_`.
   The `CREDENTIAL_PATTERNS` compiled list includes `ghp_` (personal access token), `gho_` (OAuth access token for OAuth Apps), and `github_pat_` (fine-grained PAT), but completely omits `ghu_` and `ghr_`.
   If a `ghu_` token is passed into `redact_secrets_from_text(text)`, it is not detected and remains in plaintext in application logs or diagnostic outputs.
9. **Root Cause:**
   Incomplete regex coverage of GitHub token prefix formats in `CREDENTIAL_PATTERNS`.
10. **Reproducible Attack Scenario:**
    An unhandled exception occurs while interacting with the GitHub API using a `ghu_` token. The exception message or response body is logged via `logger.error(redact_secrets_from_text(error_msg))`. Because `ghu_` is not matched, the valid user token is printed directly into application logs accessible to unauthorized operators or log aggregation systems.
11. **Potential User & Business Impact:**
    Exposure of live user GitHub tokens in log aggregation platforms, leading to credential leakage.
12. **Recommended Remediation:**
    Add `re.compile(r'ghu_[A-Za-z0-9_]{20,}')` and `re.compile(r'ghr_[A-Za-z0-9_]{20,}')` to `CREDENTIAL_PATTERNS`.
13. **Verification or Regression Test:**
    Execute `redact_secrets_from_text("Token: ghu_ABCDEFGHIJKLMNOPQRSTUVWXYZ123456")`. Assert that the output equals `"Token: [REDACTED_CREDENTIAL]"`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-11: Unbounded Memory Consumption & Race Conditions in Token Migration and Rotation

1. **Finding ID:** AUTH-11
2. **Vulnerability Name:** Unbounded Memory Consumption and Concurrency Hazards in Batch Token Migration and Rotation
3. **Severity:** Low
4. **CWE Classification:** CWE-362 (Concurrent Execution using Shared Resource with Improper Synchronization), CWE-770 (Allocation of Resources Without Limits or Throttling)
5. **CVSS v3.1 Score & Vector:** 3.1 (`CVSS:3.1/AV:N/AC:H/PR:H/UI:N/S:U/C:N/I:L/A:L`)
6. **Exact Affected File & Line Numbers:** `backend/app/services/credential_migration.py`, lines 34–36, 108–112
7. **Relevant Code Evidence:**
   ```python
   # backend/app/services/credential_migration.py:34-36
   stmt = select(User).where(User.github_access_token.isnot(None))
   result = await db.execute(stmt)
   users = result.scalars().all()
   
   # backend/app/services/credential_migration.py:108-112
   stmt = select(User).where(User.github_access_token.isnot(None))
   if user_id:
       stmt = stmt.where(User.id == user_id)
   result = await db.execute(stmt)
   users = result.scalars().all()
   ```
8. **Technical Explanation:**
   Both `migrate_plaintext_user_tokens` and `rotate_credential_encryption_keys` execute `.scalars().all()`, fetching the entire set of users with tokens into memory at once without batching or pagination.
   Additionally, the queries do not acquire pessimistic row locks (`with_for_update()`). If a user invokes `/auth/github-token` concurrently while a background migration or key rotation is executing, a lost-update anomaly can occur where a freshly updated token is overwritten with stale re-encrypted data, or vice versa.
9. **Root Cause:**
   Absence of pagination/chunking in batch queries and omission of row-level locking during sensitive bulk cryptographic updates.
10. **Reproducible Attack Scenario:**
    An administrator initiates key rotation on a large production database while active users are updating their GitHub tokens. The lack of row locking results in a race condition where several active user tokens are overwritten with outdated values or rendered un-decryptable.
11. **Potential User & Business Impact:**
    Out-Of-Memory (OOM) backend crashes during migration on large datasets, and database credential corruption for concurrently active users.
12. **Recommended Remediation:**
    - Batch migration queries using pagination (e.g. chunks of 100 rows).
    - Apply `.with_for_update()` to the query during key rotation to lock the rows until transaction commit.
13. **Verification or Regression Test:**
    Execute key rotation concurrently with an async task updating a user's token. Verify data consistency and confirm that no updates are lost.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding AUTH-12: Test Script with Mock OAuth Workflow Committed to Backend Root Directory

1. **Finding ID:** AUTH-12
2. **Vulnerability Name:** Test Script with Mock OAuth Workflow Committed to Backend Root Directory
3. **Severity:** Informational
4. **CWE Classification:** CWE-540 (Inclusion of Functionality in an Improper Context)
5. **CVSS v3.1 Score & Vector:** 0.0 (`CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:N/I:N/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/test_oauth.py`, lines 1–25
7. **Relevant Code Evidence:**
   ```python
   # backend/test_oauth.py:7-21
   async def main():
       async with httpx.AsyncClient(base_url="http://localhost:8000") as client:
           try:
               # 1. Get the state cookie
               res1 = await client.get("/auth/github/login", follow_redirects=False)
               ...
               # 2. Hit the callback with fake code
               res2 = await client.get(f"/auth/github/callback?code=FAKE_CODE_123&state={state}", cookies={"github_oauth_state": cookie})
   ```
8. **Technical Explanation:**
   `test_oauth.py` is located directly in the root backend package directory rather than under a dedicated `tests/` directory. It contains ad-hoc debugging code that targets `http://localhost:8000`.
9. **Root Cause:**
   Developer diagnostic test script committed to the operational codebase.
10. **Reproducible Attack Scenario:**
    Non-exploitable directly. However, leaving unmaintained test scripts in runtime containers increases attack surface and causes confusion regarding supported testing procedures.
11. **Potential User & Business Impact:**
    Code hygiene degradation and potential execution in production environments if accidentally triggered.
12. **Recommended Remediation:**
    Relocate `test_oauth.py` to `backend/tests/test_oauth.py` and incorporate it into the standard pytest test suite.
13. **Verification or Regression Test:**
    Verify that `backend/test_oauth.py` is removed from the root directory and standard unit tests pass.
14. **Confidence Level & Verification Status:** Confirmed.

---

## Remediation Roadmap & Prioritization

```mermaid
flowchart TD
    Phase1["Phase 1: Critical & High Priority (Immediate)"]
    Phase2["Phase 2: Medium Priority (Sprint 1)"]
    Phase3["Phase 3: Low & Architectural Hardening (Sprint 2)"]

    Phase1 --> P1_1["AUTH-01: Disallow Auto OAuth Account Linking & Require Password Challenge"]
    Phase1 --> P1_2["AUTH-03: Implement Redis Rate Limiting on /login & /register"]
    Phase1 --> P1_3["AUTH-08: Enforce validate_production_keys() & Remove Static Salt"]

    Phase2 --> P2_1["AUTH-02: Fix Timing Discrepancy & Email Enumeration"]
    Phase2 --> P2_2["AUTH-04: Implement Redis Token Revocation Blocklist for Logout"]
    Phase2 --> P2_3["AUTH-05: Transition JWT sub to UUID & Add jti/iat Claims"]
    Phase2 --> P2_4["AUTH-06: Add Pydantic Password Validators & Bcrypt Bounds"]
    Phase2 --> P2_5["AUTH-07: Require Anti-CSRF Headers for Cookie Requests"]
    Phase2 --> P2_6["AUTH-09: Separate OAuth Identity Token from Repo Analysis PAT"]

    Phase3 --> P3_1["AUTH-10: Add ghu_ and ghr_ to Regex Redaction"]
    Phase3 --> P3_2["AUTH-11: Add Batch Chunking & Row Locks to Credential Migration"]
    Phase3 --> P3_3["AUTH-12: Move test_oauth.py to Test Suite"]
```

---

## Conclusion

The CodeBase AI authentication and authorization subsystem exhibits several well-constructed baseline security practices, notably constant-time OAuth state comparison, algorithm pinning during JWT decode, and encrypted credential storage at rest using Fernet.

However, significant vulnerabilities exist around **OAuth account linking (AUTH-01)**, **unrestricted rate limits and bcrypt DoS risks (AUTH-03)**, and **cryptographic key derivation with hardcoded salts (AUTH-08)**. Immediate remediation of the High-priority findings will protect against account takeover and denial of service. Subsequent execution of the Medium-priority roadmap will bring the platform into alignment with industry security standards.
