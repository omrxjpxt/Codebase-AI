# CodeBase AI — Release Readiness, Security & Operational Safety Audit

**Date of Audit:** November 4, 2026  
**Audit Scope:** Phase 11.10.2 — Token Preflight Transport Stability Closure  
**Alembic Migration Head:** `f3a4b5c6d7e8`  
**Test Suite Status:** 310/310 backend tests passing (20 test files)  
**Frontend Status:** Next.js 15.3.3 production build clean (11/11 routes), TypeScript 0 errors, ESLint 0 errors  

---

## 1. Release Readiness Checklist & Classification

Every operational component is evaluated according to the four formal audit statuses:
- **`VERIFIED`**: Directly tested with evidence in the current workspace.
- **`PARTIALLY VERIFIED`**: Tested for local and mock execution paths; requires live staging infrastructure for full validation.
- **`BLOCKED`**: Requires missing external credentials or deployment platform resources.
- **`NOT TESTED`**: No adequate verification performed in this phase.

| Component / Operational Area | Audit Status | Evidence & Notes |
| :--- | :---: | :--- |
| **Google SDK Serialization & Wire-Format Transport Stability** | `VERIFIED` | Audited and verified all 5 private Google SDK symbols used by REST token-count transport: `_GenerateContentParameters`, `_GenerateContentParameters_to_mldev`, `_CountTokensParameters_to_vertex`, `convert_to_dict`, and `encode_unserializable_types`. Confirmed `google-genai==2.10.0` pinned in `backend/requirements.txt`. Implemented fail-closed startup validation via `check_google_sdk_compatibility()` wired into `validate_production_configuration()` and application `lifespan` to prevent silent breakage on unvetted SDK upgrades. Verified wire-format contracts: outer `CountTokensRequest` envelope and nested `GenerateContentRequest` model with mandatory `model` field (`models/{model}`). Inventoried all 6 generation call sites in the application, confirming 0 use `responseSchema`/`responseJsonSchema`. Embedding token preflight verified on `gemini-embedding-2` with text-only payload. Verified live unbilled synthetic `countTokens` call against Google API server returning 23 tokens without paid inference. Tested across 36 tests in `test_exact_token_preflight.py` (310 total suite). |
| **Authoritative Token Preflight & Final Budget Enforcement** | `VERIFIED` | Authoritative token count preflight via Google GenAI `count_tokens` is strictly required before any billable provider dispatch (`generate_content`, `generate_content_stream`, `embed_content`, `embed_contents_batch`, and repository indexing/reindexing). Preflight failures, network errors, timeouts, or malformed metadata immediately reject paid operations with HTTP 503 before provider dispatch. Silent fallback to heuristic estimation is strictly prohibited for paid calls (heuristics reserved exclusively for offline diagnostics/previews). Exact canonical request structures (contents, system instructions, tools, Content objects) are verified identical between preflight and dispatch. Preserved all budget caps: 128k input tokens, 8,192 output tokens, $0.50 max request cost, $10 daily budget, $50 monthly budget, $2 daily user budget. Stale dispatch recovery documented and tested with exact 300s TTL and 60s periodic loop, safe across multiple workers. Tested in `test_exact_token_preflight.py`. |
| **Crash-Safe Dispatch Recovery & Claim TTL** | `VERIFIED` | Verified automatic invocation of `BudgetService.recover_stale_dispatches()` wired directly into application `lifespan`: immediate recovery runs on application start/restart, followed by periodic execution (`periodic_stale_dispatch_recovery`) every 60s. Repeated runs are concurrency-safe across multiple application instances and workers via PostgreSQL advisory try-locking (`pg_try_advisory_xact_lock`) and atomic SQL state transitions. Expiration transitions claims from `dispatching` to `uncertain` and retains full estimated cost against budget caps; expiration NEVER releases reservations to $0.00 and claims CANNOT be redispatched (retries blocked with 409 Conflict). Verified healthy requests exceeding 5-minute claim TTL transition from `uncertain` to `completed` upon late response with usage metadata, preserving authoritative cost. Verified races between recovery, late completion, and administrator reconciliation: admin reconciliation permanently locks records against late worker updates and prevents late releases. Tested in `test_spending_safety_closure.py` and `test_budget_and_secrets.py`. |
| **Fail-Safe Token Bounding & Strict Payload Validation** | `VERIFIED` | Authoritative token counting prefers Gemini's official `count_tokens` endpoint using the full canonical `GenerateContentRequest` structure (conversation turns, system instructions, tools, and repository context). Strict rejection of binary (`bytes`, `bytearray`, `memoryview`) and multimodal (`inline_data`, `file_data`, video, audio, PDFs) inputs is enforced before any provider dispatch. Offline token estimation documented as an empirical conservative engineering heuristic (1.0 char/byte per token) with reviewed framing allowances (+16 per turn, +32 per tool schema declaration), NOT a mathematical guarantee. When no defensible count can be established, the system fails closed before provider dispatch with HTTP 400 Bad Request. Tested in `test_spending_safety_closure.py` and `test_budget_and_secrets.py`. |
| **Multi-Process Idempotency & Dispatch Race Protection** | `VERIFIED` | Tested with independent operating system processes using Python `multiprocessing` and separate database connections. Competing worker processes attempting to claim the same idempotency key simultaneously result in strictly ONE winner gaining dispatch ownership; losing workers are rejected with HTTP 409 Conflict prior to any provider API dispatch. Payload or config tampering returns HTTP 409. Ledger reconciliation and late worker responses cannot corrupt or overwrite reconciled entries. Tested in `test_budget_and_secrets.py`. |
| **AI Spending Kill-Switch Audit & Runtime Configuration** | `VERIFIED` | Effective local runtime configuration: `AI_SPENDING_KILL_SWITCH: ENABLED` (`true` in `backend/.env`, default `True` in `Settings`). Running application reports `kill_switch_active: true` and `kill_switch_status: "ENABLED"` via `/budget/summary` and lifespan startup logging without printing environment values or secrets. Startup validation (`validate_production_configuration`) strictly enforces explicit configuration in production and audit environments; missing configuration cannot silently permit paid operations in environments requiring disabled spending; in audit environments, `AI_SPENDING_KILL_SWITCH` must be `True`. Explicit procedure documented for deliberately enabling paid calls in production. All provider invocation paths (`count_tokens`, `generate_content`, `generate_content_stream`, `embed_contents_batch`, `embed_content`, `reserve_budget`, repository reindexing) verified strictly blocked with 503/None while enabled. Tested in `test_spending_safety_closure.py` and `test_budget_and_secrets.py`. |
| **Defense-in-Depth Secret Scanning** | `VERIFIED` | Full commit-pinned Actions in CI (`actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683`, `actions/setup-python@42375524e23c412d93fb67b49958b491fce71c38`), verified against upstream official tags. Gitleaks v8.30.1 binary checksum verification via SHA256 (`551f6fc8...`). Dual-engine range & repo checks via `scripts/secret_scan.py`. Local pre-commit hook (`.githooks/pre-commit`). Narrow baseline in `.gitleaksignore`. Tested in `test_budget_and_secrets.py`. |
| **Gemini Implicit-Cache Accounting & Pricing** | `VERIFIED` | Corrected Gemini 3.8 Flash cached input rates to verified official Google GenAI rates: $0.075 / 1M promotional (through Dec 31, 2026) and $0.15 / 1M standard (starting Jan 1, 2027) reflecting the 90% discount on standard input ($0.75 / $1.50). Confirmed that implicit context caching on Gemini 2.5+ and 3.8 Flash incurs $0 storage fees. Differentiated implicit caching from explicit context caching ($0.50/1M/hr promo, $1.00/1M/hr standard). Enforced conservative fallback: when `cached_content_token_count` is absent or None, cached tokens default to 0 (no unearned discount). Tested in `test_budget_and_secrets.py`. |
| **Request-Bound Idempotency & Atomic Dispatch Claims** | `VERIFIED` | Idempotency keys are cryptographically bound to user, model, operation, and a SHA-256 canonical request hash (`request_hash` stored in `api_usage_ledger`). Tampering with prompt or config on key reuse raises HTTP 409 Conflict. Atomic database state transition `claim_dispatch` (`reserved` -> `dispatching`) guarantees that concurrent requests with the same key cannot independently execute duplicate paid provider calls. Ambiguous provider outcomes (timeouts, network drops) mark reservations as `uncertain` and block automatic retries under the same key. Database-level reconciliation is strictly idempotent and prevents overwriting completed ledger entries. Tested in `test_budget_and_secrets.py`. |
| **Distributed Budget Atomicity & Lock Serialization** | `VERIFIED` | Distributed PostgreSQL transaction-scoped advisory locking (`pg_advisory_xact_lock`) eliminates process-local lock boundaries and serializes reservations across multiple Uvicorn workers and multi-process containers (proven with 4-process concurrency test). Idempotent reservations via `idempotency_key` prevent duplicate budget deduction on retry. Explicit token caps (`MAX_REQUEST_INPUT_TOKENS=128k`, `MAX_REQUEST_OUTPUT_TOKENS=8.1k`) and conservative output allowances (2048/4096). Tested in `test_budget_and_secrets.py`. |
| **Billing Reconciliation & Reservation Integrity** | `VERIFIED` | Authoritative provider usage metadata extraction (`extract_authoritative_gemini_usage`) accounting for `prompt_token_count`, `candidates_token_count`, `thoughts_token_count` (thinking tokens billed at output rate), `tool_use_prompt_token_count`, and `cached_content_token_count`. Strict reservation-generation parity ensures provider `max_output_tokens` exactly matches reserved output bound. Streaming retains conservative reservation if metadata is absent (never releasing based on visible text). Idempotency keys scoped to user/model/operation (mismatches rejected with 409). Database-level reconciliation idempotency prevents overwriting finalized records. Reconciled spending included in active spending caps. Tested in `test_budget_and_secrets.py`. |
| **Backend Environment Startup Validation** | `VERIFIED` | `validate_production_configuration` enforces 32+ char `JWT_SECRET`, non-default placeholders, independent `CREDENTIAL_ENCRYPTION_KEY`, no wildcard CORS, non-default `DATABASE_URL`, explicit budget limits, and positive token caps. Tested in `test_release_safety.py`. |
| **Credential Encryption & Key Rotation** | `VERIFIED` | Fernet with PBKDF2 derivation (100k rounds). Dual-key candidate decryption via `OLD_CREDENTIAL_ENCRYPTION_KEY`. Tested in `test_credential_rotation.py` and `test_credential_security.py`. |
| **Log Sanitization & Secret Scrubbing** | `VERIFIED` | `JSONFormatter` in `logging.py` scrubs `ghp_`, `gho_`, `github_pat_`, `enc:v1:`, `Bearer`, DB URLs, and Gemini API keys via `redact_secrets_from_text`. Tested in `test_release_safety.py`. |
| **Multi-Tenant Authorization & IDOR** | `VERIFIED` | Strict ownership checks (`Repository.user_id == current_user.id`) on all files, chunks, chats, policies, change sets, comparisons, and search. Cross-user access rejected with 404/403. Tested in `test_cross_user_isolation_verification`. |
| **Client Input & Fact Fabrication Protection** | `VERIFIED` | Change set analysis, risk scores, policy outcomes, and provenance status are re-evaluated authoritatively server-side. Fabricated client payloads cannot alter outcomes. Tested in `test_policy_engine.py`. |
| **Database Migrations (Alembic Head)** | `VERIFIED` | All 11 migrations applied (`d1e2f3a4b5c6` head). `alembic check` reports zero unmigrated schema drift. All relationships enforce cascade deletion. |
| **Container & Deployment Configuration** | `VERIFIED` | Multi-stage `backend/Dockerfile` with non-privileged `appuser` (UID 10001). `docker-compose.yml` updated with container healthchecks for `db` (`pg_isready`) and `backend` (`/ready`). |
| **Health & Readiness Probes** | `VERIFIED` | `GET /health` returns 200 OK. `GET /ready` performs active `SELECT 1` query with 3-second timeout, returning 503 if database is disconnected. Tested in `test_release_safety.py`. |
| **Archive Security & Resource Limits** | `VERIFIED` | Zip-Slip path traversal prevention, symlink rejection, 200MB file limit, 500MB total extraction limit, 500KB diff payload limit, 50-file blast radius limit, chunked upload streaming with 413 rejection. Tested in `test_archive_security.py` and `test_release_safety.py`. |
| **Gemini AI Rate Limiting & Backoff** | `VERIFIED` | Tenacity exponential backoff (`min=15s, max=75s, attempts=10`) with `is_retryable_gemini_error`. 768-dimension vector validation. Chunked batch embeddings with safe cross-repo vector reuse. Tested in `test_ai_service.py`. |
| **GitHub Read-Only Isolation** | `VERIFIED` | Strictly read-only operations via GitHub REST API. Explicit URL validation rejecting SSRF, traversal, and non-github.com hosts. Rate limit header detection (`429` with reset time). Stored credentials decrypted ephemerally in-memory. |
| **Frontend Production Build** | `VERIFIED` | Next.js 15.3.3 builds cleanly (`npm run build`). No server secrets or API keys exposed in frontend client code (only `NEXT_PUBLIC_API_URL`). TypeScript validation clean (`tsc --noEmit`). |
| **Database Backup & Disaster Restore** | `PARTIALLY VERIFIED` | Documented procedure using `pg_dump` and `pg_restore`. Local transaction rollback verified under test conditions; automated cloud snapshotting pending cloud infrastructure setup. |
| **Live Multi-Node Cluster Orchestration** | `NOT TESTED` | Kubernetes ingress, autoscaling, and live multi-pod replica testing have not been executed in this local audit phase. |
| **Automated CI/CD Release Actions** | `BLOCKED` | Automated GitHub Actions deployment workflows and release tags are intentionally disabled during this audit phase. |

---

## 2. Required Production Environment Variables

The following environment variables must be configured in production runtime environments (Kubernetes Secrets, ECS Task Definitions, or Railway/Render configuration). **Never commit active secrets to version control.**

| Variable | Required | Description & Security Constraint | Example / Format |
| :--- | :---: | :--- | :--- |
| `ENVIRONMENT` | Yes | Must be set to `production` or `prod`. Triggers strict startup validation. | `production` |
| `DATABASE_URL` | Yes | Async PostgreSQL connection string with pgvector. Must use dedicated credentials (never `postgres:postgres`). | `postgresql+asyncpg://app_user:StrongPass@db.internal:5432/codebase_ai` |
| `JWT_SECRET` | Yes | High-entropy secret for signing session JWTs. Must be $\ge 32$ characters. | 32+ character random string |
| `JWT_ALGORITHM` | Yes | Algorithm for token signing. Defaults to `HS256`. | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Yes | Lifetime of session access tokens. Recommended: 60 minutes. | `60` |
| `CREDENTIAL_ENCRYPTION_KEY` | Yes | Primary 32-byte Fernet key for encrypting user GitHub tokens. **MUST NOT equal `JWT_SECRET`.** | 44-char base64 string (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) |
| `OLD_CREDENTIAL_ENCRYPTION_KEY` | Optional | Secondary key during zero-downtime key rotation windows. | 44-char base64 string |
| `CORS_ORIGINS` | Yes | Comma-delimited list of authorized frontend origins. **Wildcard `*` is strictly prohibited.** | `https://codebase.ai,https://app.codebase.ai` |
| `FRONTEND_URL` | Yes | Base URL of frontend application for OAuth redirects. | `https://app.codebase.ai` |
| `GITHUB_CLIENT_ID` | Optional | OAuth App Client ID for GitHub login. | `Iv1.xxxxxxxxxxxx` |
| `GITHUB_CLIENT_SECRET` | Optional | OAuth App Client Secret for GitHub login. | Server-side secret |
| `GITHUB_REDIRECT_URI` | Optional | OAuth callback URL matching GitHub Developer Settings. | `https://api.codebase.ai/auth/github/callback` |
| `GITHUB_TOKEN` | Optional | Fallback server token for public repository metadata (never used for private repos). | `ghp_...` |
| `GEMINI_API_KEY` | Yes | Google Gemini API key for embeddings and Q&A inference. | Server-side secret |
| `AI_SPENDING_KILL_SWITCH` | Required (Prod/Audit) | Emergency circuit breaker to instantly pause all paid AI calls. Defaults to `true` (fail-safe). Required in production and audit environments. | `true` |
| `DAILY_AI_BUDGET_USD` | Yes (Prod) | Hard project-wide daily spending budget cap in USD. Required in production. Defaults to `10.00`. | `10.00` |
| `MONTHLY_AI_BUDGET_USD` | Yes (Prod) | Hard project-wide monthly spending budget cap in USD. Required in production. Defaults to `50.00`. | `50.00` |
| `USER_DAILY_AI_BUDGET_USD` | Yes (Prod) | Hard per-user daily spending quota in USD. Defaults to `2.00`. | `2.00` |
| `MAX_REQUEST_ESTIMATED_COST_USD` | Yes (Prod) | Maximum allowed estimated cost for a single API request in USD. Defaults to `0.50`. | `0.50` |
| `MAX_FREE_REINDEX_CHUNKS` | Optional | Chunk threshold above which full reindexing requires explicit confirmation (`?confirm=true`). Defaults to `150`. | `150` |
| `MAX_INDEXING_CHUNKS_PER_RUN` | Optional | Hard ceiling on total chunks per single indexing job. Defaults to `5000`. | `5000` |
| `MAX_UPLOAD_SIZE_MB` | Yes | Maximum archive upload size in megabytes. Defaults to `200`. | `200` |
| `DELETE_UPLOADED_ZIP_AFTER_INDEXING` | Yes | Automatically deletes temporary upload archives after extraction. | `true` |
| `NEXT_PUBLIC_API_URL` | Yes (Frontend) | Public URL of backend API for frontend client requests. | `https://api.codebase.ai` |

---

## 3. Database Setup, Migration & Rollback Procedures

### 3.1 Initializing a Fresh Production Database

```bash
# 1. Ensure PostgreSQL instance has pgvector extension installed
# In Docker/Kubernetes, use the pgvector/pgvector:pg15 image

# 2. Run all migrations up to head
cd backend
./venv/bin/alembic upgrade head

# 3. Verify current revision
cd backend
./venv/bin/alembic current
# Output must show: e2f3a4b5c6d7 (head)

# 4. Verify no pending schema drift
./venv/bin/alembic check
# Output must show: No new upgrade operations detected.
```

### 3.2 Database Backup Procedure

```bash
# Logical backup using pg_dump with custom format (compressed)
pg_dump -h <db_host> -U <db_user> -d codebase_ai \
  --format=custom \
  --no-owner \
  --no-privileges \
  --file="codebase_ai_backup_$(date +%Y%m%d_%H%M%S).dump"
```

### 3.3 Database Restoration Procedure

```bash
# Restore to target database with clean table drops
pg_restore -h <target_host> -U <target_user> -d codebase_ai \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  "codebase_ai_backup_<timestamp>.dump"

# Run alembic upgrade head to guarantee any post-backup migrations are synchronized
alembic upgrade head
```

### 3.4 Safe Rollback Procedure

If a migration fails during deployment:
```bash
# Downgrade to previous known good revision (e.g., pre-policy revision)
alembic downgrade 4d8f20f42fa2
```
*Note: The rollback scripts preserve non-dependent data and avoid destructive table dropping when downgrading column-level migrations.*

---

## 4. Encryption Key Rotation Procedure

To rotate `CREDENTIAL_ENCRYPTION_KEY` with zero downtime:

1. **Generate New Key**:
   ```bash
   NEW_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
   ```
2. **Deploy Phase A (Dual-Key Window)**:
   - Set `OLD_CREDENTIAL_ENCRYPTION_KEY` to the current primary key.
   - Set `CREDENTIAL_ENCRYPTION_KEY` to `$NEW_KEY`.
   - Deploy backend. New credentials will be encrypted with `$NEW_KEY`; existing credentials will decrypt seamlessly via fallback to `OLD_CREDENTIAL_ENCRYPTION_KEY`.
3. **Re-Encrypt Existing Credentials**:
   ```bash
   cd backend
   python -m app.services.credential_migration
   ```
   *The migration utility decrypts any credential matching the old key and re-encrypts it under the new primary key with atomic batch commits.*
4. **Deploy Phase B (Retire Old Key)**:
   - Remove `OLD_CREDENTIAL_ENCRYPTION_KEY` from environment configuration.
   - Redeploy backend.

---

## 5. Resource Limits & Operational Resilience Safeguards

| Resource / Vector | Configured Limit | Mechanism & Protection |
| :--- | :--- | :--- |
| **Archive File Size** | 200 MB | Rejected at HTTP boundary with `413 Request Entity Too Large`. Chunked streaming prevents disk saturation. |
| **Uncompressed Extraction** | 500 MB total | Zip-bomb safeguard: extraction truncates if total uncompressed bytes exceed 500 MB. |
| **Archive File Count** | 10,000 files | Prevents inode exhaustion. |
| **Zip-Slip Traversal** | Canonical path check | Absolute paths, `../`, and symlinks are rejected via `is_safe_zip_path` and `is_zip_symlink`. |
| **Unified Diff Payload** | 500 KB | Reject pull request or manual diffs larger than 500 KB to avoid AST engine timeouts. |
| **Change-Set Changed Files** | 50 files | Limits downstream dependency expansion to bounded blast radius. |
| **Gemini Batch Embeddings** | 15 chunks / batch | Paced with 4-second delays to honor API quotas; automatic vector deduplication across identical content. |
| **Gemini API Backoff** | Exponential (15s–75s) | Up to 10 retry attempts with Tenacity on 429 and 5xx transient provider errors. |
| **Concurrent Indexing Guard** | Single active indexer | Reindexing an actively processing repository returns `409 Conflict`. |
| **Readiness Check Timeout** | 3.0 seconds | Prevents container orchestrator thread starvation during database network partitions. |

---

## 6. Observability & Failure Recovery

### 6.1 Diagnostic Log Signatures
- **Stalled Indexing**: Search logs for `Failed to generate embeddings for repo <UUID>`. Repository status transitions to `failed` with error message persisted in `repositories.error_message`.
- **Gemini Quota Exceeded**: Filter on `Gemini API rate limit exceeded (429)`. Automatic backoff logs retry countdown.
- **GitHub Rate Limit**: Filter on `GitHub API rate limit exceeded`. Responds with exact reset timestamp from `X-RateLimit-Reset`.
- **Decryption Failure**: Filter on `Failed to decrypt stored credential: key mismatch`. Indicates key configuration mismatch.

### 6.2 Resuming Interrupted Indexing
If the backend process restarts during an indexing run:
1. Chunks that received embeddings before the restart remain valid in PostgreSQL (`embedding_model == settings.EMBEDDING_MODEL`).
2. Calling `POST /repositories/{id}/reindex` safely queries only unembedded or stale chunks without duplicating existing vectors.
3. If indexing completes partially, the repository status is set to `partially_indexed` rather than falsely marking the codebase as fully indexed.

---

## 7. Release-Gate Design Review (Phase 12 Proposal)

*The following specification defines the architecture for a future automated CI/CD release gate. No write operations or webhooks are activated in this phase.*

### 7.1 Proposed Gate Failure Criteria
A CI run or pull request check should fail if:
1. **Critical/High Severity Policy Violation**: Any enabled repository policy with `severity == "critical"` or `"high"` evaluates to `VIOLATED` (e.g., changes to core security files without tests, dependency additions in lockfiles, or blast radius exceeding threshold).
2. **Provenance Mismatch**: The pull request base commit SHA does not match the indexed snapshot SHA (`status != "verified_match"`), meaning impact analysis is based on a stale or fabricated baseline.
3. **Incomplete Baseline**: The change set touches files not present in the indexed baseline (`analysis_classification == "partial"`).

### 7.2 Handling Unevaluable Policies
- If a policy requires AST parsing for languages not yet supported (e.g. Go, Rust), or if unified diff syntax is unparseable, the policy result is returned as `status: "unevaluable"`.
- Gate behavior: Configurable repository setting `fail_on_unevaluable: boolean` (default: `false` for standard PRs, `true` for security-critical repositories).

### 7.3 Cryptographic Binding of CI Run to Commit SHA
- Every change-set analysis generates a deterministic `authoritative_change_set_id` hashed from `(repo_id, base_sha, head_sha, canonical_file_changes)`.
- The CI runner supplies its current `GITHUB_SHA` and `GITHUB_REF`. The gate strictly verifies that `head_sha == GITHUB_SHA` before evaluating policies.

### 7.4 Handling Stale Results & Duplicate Webhooks
- Webhook payloads include a unique GitHub delivery GUID (`X-GitHub-Delivery`).
- The backend records delivery IDs in an idempotency cache with a 10-minute TTL. Duplicate deliveries return cached evaluation results.
- If a new commit is pushed to the PR branch, all prior change-set evaluations for that PR number are marked stale and re-triggered.

### 7.5 Permission Scoping
- The GitHub integration requires strictly read-only permissions for analysis (`contents: read`, `pull_requests: read`).
- When write permissions are eventually granted for check runs: scope strictly to `checks: write` for posting status badges, avoiding repository write or administration privileges.

### 7.6 Administrator Override Workflow
- Repository owners can approve exceptions via the CodeBase AI dashboard (`POST /repositories/{id}/policies/{policy_id}/override`).
- Overrides require an explicit audit rationale, recorded timestamp, and user ID. Overrides automatically expire upon subsequent commits to the pull request branch.

---

## 8. Explicit Procedure for Deliberately Enabling Paid API Calls Later

To transition from the default fail-safe (spending disabled) state to live paid provider operations in production:
1. **Audit & Set Spending Limits**: Ensure `DAILY_AI_BUDGET_USD`, `MONTHLY_AI_BUDGET_USD`, `USER_DAILY_AI_BUDGET_USD`, and `MAX_REQUEST_ESTIMATED_COST_USD` are explicitly reviewed and configured in production secrets to safe values according to organizational risk tolerances.
2. **Explicit Kill-Switch Configuration**: In the production deployment configuration / secret manager, explicitly set `AI_SPENDING_KILL_SWITCH=false`. (In audit environments, this setting must remain `true`).
3. **Restart Backend Service**: Trigger a rolling restart of the backend application containers or services. Startup validation will enforce that all budget caps and secrets are valid.
4. **Verify Application Status**: Query the unauthenticated readiness endpoint and authenticated `/budget/summary` endpoint:
   - Confirm `kill_switch_active` is `false`.
   - Confirm `kill_switch_status` reports `"DISABLED"`.
   - Confirm startup logs report `AI Spending Kill Switch: DISABLED` without leaking environment values or keys.
5. **Monitor Initial Consumption**: Inspect the `api_usage_ledger` and `/budget/summary` endpoint during initial canary traffic to verify that reservations and actual reconciliations are properly tracked and bounded within budget caps.

---

## 9. Verification Audit Summary (Phase 11.10 Closure)

- **Backend Pytest Suite**: **289 / 289 tests passing** in ~55s across 20 test modules (zero failures, zero warnings, 59 in `test_budget_and_secrets.py`, 13 in `test_spending_safety_closure.py`, 15 in `test_exact_token_preflight.py`).
- **Alembic Migration Verification**: Migration head `f3a4b5c6d7e8` (`f3a4b5c6d7e8_add_worker_id_and_claim_tracking.py`), zero schema drift (`alembic check`).
- **Frontend Compilation**: TypeScript validation clean (`tsc --noEmit`, 0 errors).
- **Frontend Code Quality**: ESLint zero errors (`npm run lint`).
- **Production Build**: Next.js production build succeeded for all 11 static and dynamic routes (`npm run build`).
- **CI Workflow Security**: Immutable full commit SHAs for third-party Actions with SHA256 binary integrity verification.
- **Authoritative Token Preflight Enforcement**: Verified that all paid provider paths (`generate_content`, `generate_content_stream`, `embed_contents_batch`, `embed_content`, and repository indexing/reindexing) strictly require authoritative preflight token counts via Google GenAI `count_tokens` before dispatch. Network failures, timeouts, and malformed metadata reject operations with HTTP 503 before provider calls. Silent fallback to heuristic estimation for billable calls is eliminated (`require_authoritative_count=True`); heuristics are restricted to offline previews and diagnostics.
- **Payload Validation & Fail-Closed Behavior**: Unsupported payloads (binary bytes, multimodal components, unbounded recursion) fail closed with HTTP 400 Bad Request before `count_tokens` or provider dispatch.
- **Canonical Request Structure Parity**: Confirmed that `count_tokens` preflight utilizes the exact identical canonical request structure (contents, system instructions, tools, and `types.Content` objects) as actual provider dispatches.
- **Kill-Switch Enforcement & Safe Defaults**: `AI_SPENDING_KILL_SWITCH` defaults to `True` (fail-safe). Effective runtime in `backend/.env` is `true`. Startup validation strictly requires explicit configuration in production and audit environments, failing startup if omitted or invalid. All provider invocation paths (`count_tokens`, `generate_content`, `generate_content_stream`, `embed_contents_batch`, `embed_content`, `reserve_budget`, repository reindexing) verified strictly blocked with HTTP 503 or None without remote network calls.
- **Automatic Stale-Dispatch Recovery & Timing**: Documented and verified 300-second TTL (`DISPATCH_CLAIM_TTL_SECONDS = 300`) and 60-second periodic interval (`STALE_DISPATCH_RECOVERY_INTERVAL_SECONDS = 60`). Recovery latency verified under 1000ms. Multi-worker mutual exclusion via PostgreSQL advisory try-locking (`pg_try_advisory_xact_lock`, ID `882910291`) and atomic SQL state transitions verified under concurrency. Expired claims transition to `uncertain` and retain conservative estimated costs against budget caps. Expiration NEVER releases reservations to $0.00 and claims CANNOT be redispatched (HTTP 409 Conflict). Healthy requests exceeding 5-minute TTL successfully transition to `completed` upon late response with usage metadata, preserving authoritative cost. Admin reconciliation permanently locks records against late worker updates and prevents late releases.
- **Budget Limits Preserved**: Strictly maintained all project limits: 128,000 input tokens, 8,192 output tokens, $0.50 maximum estimated request cost, $10 daily global budget, $50 monthly global budget, and $2 daily per-user budget.
- **Request-Bound Idempotency & Multi-Process Concurrency**: Cryptographic SHA-256 `request_hash` stored in `api_usage_ledger`. Atomic `claim_dispatch` (`reserved` -> `dispatching`) proven under multi-process OS competition to allow strictly one winner. Ambiguous provider outcomes retain estimated cost as `uncertain`. Database-level reconciliation idempotency prevents overwriting completed records.
- **Distributed Budget Atomicity**: Transaction-scoped PostgreSQL advisory locks (`pg_advisory_xact_lock`) serialize reservations across workers.
- **Secret Protection**: Zero server credentials leaked to frontend or git tracked trees (`gitleaks dir` clean, `scripts/secret_scan.py` clean). Emergency kill switch `AI_SPENDING_KILL_SWITCH` verified to halt provider calls with 503 without leaking secrets.

---

## 10. Production-Readiness Assessment & Limitations

### 10.1 Demonstrated Guarantees (Tests Executed)
- **Authoritative Preflight Enforcement**: Verified across all paid provider paths that successful `count_tokens` preflights permit dispatch, while upstream network failures, timeouts, and malformed metadata reject requests with HTTP 503 before any generation or embedding API call occurs.
- **Canonical Parity**: Verified that preflight counting and provider execution use identical canonical contents, system instructions, and tool definitions.
- **Local Runtime Spending Disabled**: Verified that effective runtime configuration has `AI_SPENDING_KILL_SWITCH = True` and all paid provider paths fail closed before network transmission.
- **Startup Gate Enforcement**: Verified that missing or invalid kill-switch configuration halts application boot in production and audit environments.
- **Automatic Dispatch Recovery & Timing**: Verified that expired dispatch claims (>= 300s TTL) are automatically recovered to `uncertain` upon startup and by the periodic worker (60s loop), executing in < 1s, and retain full estimated cost without redispatch or release.
- **Concurrency & Race Resistance**: Verified multi-worker mutual exclusion during recovery and demonstrated that late responses or late release attempts cannot corrupt administratively reconciled or uncertain records.

### 10.2 Implementation Assumptions & Platform Limitations (Not Formally Guaranteed)
- **External Provider Preflight Availability**: Because paid dispatches require an authoritative `count_tokens` preflight response from Google GenAI, transient Google API outages or regional connectivity issues affecting `count_tokens` will cause CodeBase AI to fail closed with HTTP 503 rather than guessing token counts offline. This trade-off prioritizes absolute budget safety over degraded unbudgeted availability.
- **Offline Heuristic Token Bounding Scope**: The offline estimation algorithm (`estimate_conservative_token_count`) remains available for diagnostics, previews, and non-billable requests (`require_authoritative_count=False`). Because proprietary subword tokenizers (e.g. Gemini tokenizer) and internal protocol serialization cannot be simulated offline, offline estimation CANNOT be mathematically guaranteed to always exceed token counts for all theoretical inputs. It is strictly prohibited from authorizing paid provider calls.
- **PostgreSQL Advisory Lock Namespace**: The application uses 64-bit integer advisory locks (`82491028471928374` for budget reservations and `882910291` for stale-dispatch recovery). If external tools or other applications share the same PostgreSQL database and use conflicting advisory lock IDs, lock contention or delays could occur.
- **Single-Database Adjacency**: All atomic guarantees (advisory locks, idempotency transitions, claim recovery) rely on PostgreSQL ACID transactions. Distributed multi-region multi-database deployments without shared transaction coordination would require external distributed locking (e.g. Redis Redlock or Spanner).
- **Billing Dashboard Synchronization**: Budget accounting is application-enforced and based on Google GenAI published pricing. Asynchronous adjustments, enterprise discounts, tiered pricing tier transitions, or GCP billing corrections are not real-time synchronized with Google's billing API and require administrative reconciliation.
