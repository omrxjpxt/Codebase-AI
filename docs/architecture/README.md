# CodeBase AI — System Architecture & Security Design

## 1. High-Level Architectural Overview

CodeBase AI is an enterprise-grade codebase intelligence platform designed for deep repository comprehension, semantic code search, grounded Q&A, and pull request impact analysis. Built with a defense-in-depth architecture, it enforces strict multi-tenant data isolation, authoritative financial budgeting, distributed rate limiting, and zero-trust credential cryptography.

```mermaid
flowchart TB
    subgraph ClientLayer["Frontend Client Layer (Next.js 15 / React 19)"]
        UI["Web Dashboard & Chat UI<br/>(Tailwind CSS, Radix UI)"]
        PALETTE["Global Command Palette (⌘K)<br/>(cmdk)"]
        DIFF["Diff Viewer & PR Reviewer"]
    end

    subgraph GatewayLayer["API & Security Boundary (FastAPI Async)"]
        AUTH_MW["Authentication & JWT Guard<br/>(HS256, Exp, Issuer Verification)"]
        RL_MW["Distributed Rate Limiter<br/>(Token Bucket on PostgreSQL / Account & IP)"]
        TLS_ENF["PostgreSQL TLS Enforcement<br/>(sslmode=verify-full, CA Validation)"]
    end

    subgraph ServiceLayer["Core Application Services"]
        REPO_SVC["Repository & Archive Service<br/>(Zip-Slip Safe, Path Sanitization)"]
        RETRIEVAL_SVC["Semantic Retrieval Service<br/>(pgvector Cosine Distance, Top-K)"]
        BUDGET_SVC["Financial Budget & Ledger Service<br/>(Advisory Locks, Atomic Claims)"]
        AI_SVC["Gemini AI Service<br/>(Official Google GenAI SDK v2.10.0)"]
        AUDIT_SVC["Tamper-Evident Audit Logger<br/>(Append-Only, Redacted Credentials)"]
    end

    subgraph DataLayer["Storage & Data Isolation (PostgreSQL 15+ & pgvector)"]
        subgraph AppRole["codebase_app_role (Runtime Application Role)"]
            RLS_USERS["users (RLS Enforced)"]
            RLS_REPOS["repositories (RLS Enforced)"]
            RLS_FILES["files & code_chunks (RLS Enforced)"]
            RLS_CHATS["chat_sessions & messages (RLS Enforced)"]
            LEDGER["api_usage_ledger (Immutable Trigger)"]
            AUDIT["audit_logs (Append-Only Trigger)"]
            RATE_LIMITS["rate_limit_buckets (Distributed Locks)"]
        end
    end

    subgraph ExternalServices["External Providers"]
        GEMINI_API["Google Gemini API<br/>(text-embedding-004 & Gemini 2.5 Flash)"]
        GITHUB_API["GitHub REST API<br/>(Read-Only Token Access)"]
    end

    ClientLayer -->|HTTPS / JSON / SSE| GatewayLayer
    GatewayLayer --> ServiceLayer
    ServiceLayer -->|Asyncpg Session Pool / RLS Context| DataLayer
    AI_SVC -->|HTTPS REST Transport| GEMINI_API
    REPO_SVC -->|Read-Only HTTPS| GITHUB_API
```

---

## 2. Multi-Tenant Data Isolation & Database Hardening

### 2.1 Role Separation & Non-Superuser Execution
CodeBase AI strictly separates database administrative privileges from runtime application execution:
- **`postgres` / DDL Role:** Owns database tables, functions, triggers, and runs Alembic migrations.
- **`codebase_app_role`:** Dedicated, non-superuser, unprivileged role used for all runtime application queries.
- **`NOBYPASSRLS` & `NOSUPERUSER`:** Verified on application roles to prevent privilege escalation.

### 2.2 PostgreSQL Row-Level Security (RLS)
All tenant-isolated tables (`repositories`, `files`, `chunks`, `chat_sessions`, `messages`, `policies`, `change_sets`, `architecture_comparisons`) enforce Row Level Security via `FORCE ROW LEVEL SECURITY`.
- **Tenant Context Setting:** At connection checkout from the SQLAlchemy `AsyncAdaptedQueuePool`, the application executes `SELECT set_config('app.current_user_id', :uid, true), set_config('app.is_superuser', :is_super, true)` within the transaction boundary.
- **Policy Enforcement:** RLS policies evaluate `user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid OR current_setting('app.is_superuser', true) = 'on'`.
- **Reset on Connection Release:** Session checkin hooks and `get_db` finally blocks explicitly reset `app.current_user_id` to `''` and `app.is_superuser` to `'off'` to prevent connection-pool context leakage across concurrent requests.

### 2.3 Immutable Triggers & Append-Only Tables
- **Financial Ledger (`api_usage_ledger`):** Protected by a PostgreSQL trigger (`trg_api_usage_ledger_immutable`) that raises an exception on `UPDATE` or `DELETE`. Records can only be inserted.
- **Audit Logs (`audit_logs`):** Protected by a PostgreSQL trigger (`trg_audit_logs_append_only`) preventing any modification or truncation by the application role.

---

## 3. Financial Governance & AI Spending Safety

The financial safety engine ensures zero unmetered or unbounded API spend through a three-stage locking and verification pipeline.

```mermaid
sequenceDiagram
    autonumber
    actor Client as User Client
    participant API as FastAPI Backend
    participant Ledger as api_usage_ledger (PostgreSQL)
    participant Gemini as Google Gemini API

    Note over API: Check AI_SPENDING_KILL_SWITCH (true/false)
    Client->>API: POST /api/chat (Query + Repositories)
    API->>API: Calculate Canonical Request Hash (SHA-256)
    API->>Ledger: pg_advisory_xact_lock(user_id)
    API->>Ledger: Evaluate Daily ($10) & Monthly ($50) Hard Caps
    API->>Gemini: Preflight count_tokens (Full Canonical Payload)
    Gemini-->>API: Authoritative Prompt Token Count
    API->>Ledger: INSERT claim (status='dispatching', reserved_cost)
    API-->>Client: Stream Response Chunks (SSE)
    API->>Gemini: stream_generate_content (with exact max_output_tokens bound)
    Gemini-->>API: Response Chunks + UsageMetadata
    API->>Ledger: Reconcile Reservation (status='completed', actual_tokens, authoritative_cost)
    Note over Ledger: Immutable Trigger Enforces Append-Only State
```

### 3.1 Three-Stage Financial Pipeline
1. **Authoritative Preflight Counting:** Before any billable dispatch to Google Gemini, the application sends the full canonical request payload (dialog history, system instructions, retrieved code context, tool definitions) to Gemini's `count_tokens` endpoint using official REST transport. Heuristic estimations are strictly prohibited for paid dispatches.
2. **Transaction-Scoped Advisory Locking:** PostgreSQL transaction-scoped advisory locks (`pg_advisory_xact_lock`) serialize spending checks across independent operating system processes, multi-container instances, and application restarts.
3. **Atomic Claim & Crash Recovery:**
   - Claims transition atomically: `reserved` $\rightarrow$ `dispatching` $\rightarrow$ `completed` (or `uncertain`).
   - A background recovery engine (`BudgetService.recover_stale_dispatches`) identifies stale `dispatching` claims older than 300 seconds using distributed try-locks (`pg_try_advisory_xact_lock`), marking them as `uncertain` while retaining reserved funds against budget caps to guarantee fail-safe accounting.

### 3.2 Emergency Kill Switch
The `AI_SPENDING_KILL_SWITCH` environment variable acts as a master circuit breaker. When active (`true`), all paid Gemini generation, embedding batching, and reindexing operations fail closed with HTTP 503 before any network socket to Gemini is opened.

---

## 4. Semantic Code Indexing & Retrieval Architecture

```mermaid
flowchart TD
    subgraph Ingestion["Repository Ingestion"]
        SRC["Source Code Input<br/>(ZIP Archive or GitHub Sync)"]
        ZIP_GUARD["Zip-Slip & Symlink Guard<br/>(Max 200MB, Canonical Path Check)"]
        CHUNKER["Tree-Sitter / Language Chunking<br/>(Max 500 lines / chunk, overlap)"]
    end

    subgraph Embedding["Vector Embedding & Indexing"]
        TOKEN_CHECK["Token Preflight Validation<br/>(Max 128k request tokens)"]
        BATCH_EMB["Gemini text-embedding-004<br/>(768 dimensions, Batch API)"]
        PG_STORE["pgvector HNSW / IVFFlat Index<br/>(Cosine Distance: chunks.embedding <=> query)"]
    end

    subgraph Retrieval["RAG Retrieval Flow"]
        QUERY["User Code Question"]
        Q_EMB["Query Embedding (text-embedding-004)"]
        COS_SEARCH["Cosine Similarity Vector Search<br/>(WHERE rls_context = tenant_id)"]
        TOP_K["Top-K Chunks + Source Provenance<br/>(File path, line ranges, score)"]
        CONTEXT_ASM["Grounding Context Assembly<br/>(Sanitized snippet formatting)"]
    end

    SRC --> ZIP_GUARD --> CHUNKER --> TOKEN_CHECK --> BATCH_EMB --> PG_STORE
    QUERY --> Q_EMB --> COS_SEARCH
    PG_STORE -.-> COS_SEARCH
    COS_SEARCH --> TOP_K --> CONTEXT_ASM
```

### 4.1 Ingestion Security & Limits
- **Zip-Slip Prevention:** Extraction verifies that all resolved member file paths reside strictly within the intended temporary workspace directory. Symlinks, hardlinks, and device files are explicitly rejected.
- **Resource Constraints:** 200MB maximum archive upload, 500MB extracted total size limit, 5,000 maximum chunks per repository indexing run, and a 50-file blast radius cap on PR impact analysis.

### 4.2 pgvector Retrieval Engine
- Embeddings are generated with Google's `text-embedding-004` (768-dimensional float vectors).
- Vectors are stored in the `chunks` table using PostgreSQL's `vector(768)` type with indexed cosine distance operator (`<=>`).
- Search queries execute inside the tenant-isolated RLS transaction boundary, ensuring users can never retrieve code chunks belonging to another tenant under any search query.

---

## 5. Authentication, Rate Limiting & Cryptography

### 5.1 Token-Based Authentication
- **Session Tokens:** Stateless JWTs signed using HMAC-SHA256 (`HS256`) with a cryptographically random secret of $\ge 32$ characters. Tokens include expiration (`exp`), user ID (`sub`), and role claims.
- **Algorithm Enforcement:** The authentication middleware strictly enforces the configured signing algorithm, rejecting `none` algorithm attacks or unexpected asymmetric keys.

### 5.2 Zero-Trust Credential Encryption
- **GitHub Personal Access Tokens & OAuth Secrets:** Encrypted at rest using AES-128 in CBC mode with HMAC-SHA256 authentication via Fernet.
- **Key Derivation & Rotation:** Encryption keys are derived using PBKDF2 with 100,000 rounds. A dual-key migration mechanism (`CREDENTIAL_ENCRYPTION_KEY` and `OLD_CREDENTIAL_ENCRYPTION_KEY`) allows seamless zero-downtime key rotation.

### 5.3 Distributed Rate Limiting
- **Token Bucket on PostgreSQL:** Rate limits are tracked in `rate_limit_buckets` using atomic PostgreSQL queries, operating correctly across multiple worker processes and server restarts.
- **Dual-Key Enforcement:** Sensitive endpoints (such as `/api/auth/login`) enforce both IP-level rate limits (e.g. 10 attempts/minute) and account-level rate limits (e.g. 5 attempts/minute).
- **Privacy Preservation:** Account rate-limit keys hash user identifiers using SHA-256 (`sha256(email)`), preventing email addresses and usernames from appearing in rate-limiting logs or tables.

---

## 6. Audit Logging & Observability

- **Tamper-Evident Logs:** All security-relevant actions (authentication events, credential access, repository indexing, budget cap updates, policy modifications) emit structured events to `audit_logs`.
- **Actor Attribution:** Every audit record captures `actor_user_id`, client `ip_address`, user agent, action type, resource ID, and execution status.
- **Automatic Secret Scrubbing:** Log formatters automatically scrub GitHub tokens (`ghp_*`, `gho_*`, `github_pat_*`), Fernet encrypted payloads (`enc:v1:*`), Bearer tokens, database connection URLs, and API keys before writing to console or file outputs.
