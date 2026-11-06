# CodeBase AI

> **Intelligent Codebase Comprehension, Semantic Code Search & Pull Request Analysis**

CodeBase AI is an AI-powered codebase intelligence platform designed to ingest complex codebases and provide deep, grounded semantic search, interactive architectural Q&A, and pull request impact analysis. Engineered with enterprise security, tenant isolation, and strict financial predictability at its core, CodeBase AI bridges the gap between massive source repositories and developer understanding.

---

## 1. Overview & Problem Statement

Modern software engineering teams frequently struggle with:
- **Onboarding Friction:** Spending days or weeks reading through unfamiliar microservices, monolithic codebases, or complex domain logic.
- **Architectural Drift:** Incomplete or outdated documentation that fails to reflect how code actually operates in production.
- **Code Review Blindspots:** Pull requests that introduce unintended side effects across distant services or depend on hidden assumptions.
- **Cost & Privacy Risks with AI Tools:** Unbounded LLM API consumption without budget controls, data leaks between tenants, or exposing private repository credentials.

CodeBase AI solves these challenges by combining:
1. **Tree-Sitter / Language-Aware Chunking** for granular code indexing.
2. **Dense Vector Search with `pgvector`** for semantic similarity search grounded strictly in source code.
3. **Multi-Tenant Row-Level Security (RLS)** in PostgreSQL to guarantee complete tenant data isolation.
4. **Authoritative Financial Budgeting** with preflight token counting, distributed advisory locks, and hard spending caps.
5. **Zero-Trust Credential Storage** using AES-128-CBC + HMAC-SHA256 (Fernet) with PBKDF2 key derivation and dual-key rotation.

---

## 2. Product Screenshots & Interface

> [!NOTE]
> CodeBase AI is currently in **private-beta release candidate** evaluation. Visual dashboard previews, recorded walkthroughs, and UI design assets will be published upon the public release.

The application features:
- **Web Dashboard:** Clean, responsive Next.js 15 interface with dark mode and syntax highlighting.
- **Command Palette (`⌘K` / `Ctrl+K`):** Global navigation to instantly jump between repositories, chat sessions, and configuration settings.
- **File Explorer & AST Tree:** Interactive codebase browser with line-by-line inspection and code provenance links.
- **Side-by-Side Pull Request Analysis:** Diff viewer with AI impact summaries and policy compliance checklists.

---

## 3. Core Features

- **Semantic Code Search (RAG):** Natural language search across entire repositories powered by Google's `text-embedding-004` (768 dimensions) and PostgreSQL `pgvector`.
- **Architectural & Logic Q&A:** Grounded technical dialog with streaming responses via Google Gemini 2.5 Flash, citing exact file paths and line ranges.
- **GitHub & ZIP Repository Ingestion:** Direct synchronization of GitHub repositories via read-only GitHub REST API tokens, or drag-and-drop ZIP archive uploads.
- **Pull Request Impact Analysis:** Automatic blast-radius estimation, risk scoring, affected dependency detection, and change set categorization.
- **Immutable Financial Ledger:** Every token billed is tracked in an append-only ledger (`api_usage_ledger`) with atomic preflight validation and crash-safe claim recovery.
- **Defense-in-Depth Security:** Database-level Row Level Security, non-superuser runtime execution (`codebase_app_role`), distributed rate limiting, and automated credential sanitization.

---

## 4. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | Next.js 15, React 19, TypeScript, Tailwind CSS, Radix UI Primitives, Lucide Icons, `cmdk` |
| **Backend API** | Python 3.10+, FastAPI, Pydantic v2, Starlette, Uvicorn |
| **Database & ORM** | PostgreSQL 15+, `pgvector` extension, SQLAlchemy 2.0 (Async), Alembic migrations, `asyncpg` |
| **AI & Embeddings** | Google GenAI SDK (`google-genai` v2.10.0), Gemini 2.5 Flash (`gemini-2.5-flash`), `text-embedding-004` |
| **Security & Auth** | PyJWT / `python-jose` (HS256), `cryptography` Fernet, PBKDF2 (100k rounds), Gitleaks, `pip-audit`, `npm audit` |
| **Infrastructure** | Docker, Docker Compose, Multi-stage unprivileged containers (`appuser` UID 10001) |

---

## 5. System Architecture

CodeBase AI follows a clean, decoupled architecture separating the presentation layer, API gateway, domain services, and hardened data store.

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

For full architectural details, see [System Architecture & Security Design](docs/architecture/README.md).

---

## 6. Repository Ingestion & Indexing Workflow

Ingesting a repository transforms raw source code into high-dimensional vector representations while enforcing security boundaries and financial constraints.

```mermaid
flowchart TD
    START([Start Ingestion]) --> SOURCE{Ingestion Source}
    SOURCE -->|ZIP Archive| UPLOAD[Upload ZIP Archive]
    SOURCE -->|GitHub Sync| GITHUB[Fetch via GitHub REST API]

    UPLOAD --> ZIP_CHECK[Zip-Slip Traversal & Symlink Check<br/>Max 200MB file / 500MB total]
    GITHUB --> GH_CHECK[Validate Repo URL & Scope<br/>Ephemeral Fernet Token Decryption]

    ZIP_CHECK --> EXTRACT[Extract to Isolated Workspace]
    GH_CHECK --> EXTRACT

    EXTRACT --> CHUNKING[Language-Aware Chunking<br/>Max 500 lines / chunk with overlap]
    CHUNKING --> TOKEN_PREFLIGHT[Authoritative Token Preflight<br/>Gemini count_tokens Endpoint]

    TOKEN_PREFLIGHT --> BUDGET_CHECK{Hard Budget OK?<br/>$10/day, $50/month}
    BUDGET_CHECK -->|No / Kill Switch| REJECT([Reject: HTTP 503 / 400])
    BUDGET_CHECK -->|Yes| CLAIM[Atomic Ledger Claim<br/>status='dispatching']

    CLAIM --> BATCH_EMBED[Generate Embeddings<br/>Google text-embedding-004 768-dim]
    BATCH_EMBED --> STORE_VECTORS[Store Vectors in PostgreSQL<br/>chunks table with user_id RLS]
    STORE_VECTORS --> RECONCILE[Reconcile Ledger Record<br/>status='completed', actual_tokens]
    RECONCILE --> CLEANUP[Clean Temporary Extraction Files]
    CLEANUP --> DONE([Indexing Complete])
```

---

## 7. RAG & Semantic Retrieval Architecture

When a user asks a question about an indexed codebase, the system combines cosine distance vector similarity with tenant-isolated database retrieval and streaming generative AI:

```mermaid
sequenceDiagram
    autonumber
    actor User as User / Client
    participant API as FastAPI Backend
    participant RLS as PostgreSQL (RLS Boundary)
    participant Budget as Budget Ledger Engine
    participant Gemini as Google Gemini 2.5 Flash

    User->>API: POST /api/chat (Query + Repository IDs)
    Note over API: Check AI_SPENDING_KILL_SWITCH (true/false)
    API->>API: Distributed Rate Limit Check (IP & Account Hash)
    API->>RLS: SET LOCAL app.current_tenant_id = user_id
    API->>Gemini: Embed Query (text-embedding-004)
    Gemini-->>API: 768-dim Query Vector

    API->>RLS: SELECT chunks ORDER BY embedding <=> query_vector LIMIT 10
    Note over RLS: FORCE ROW LEVEL SECURITY ensures only user's chunks returned
    RLS-->>API: Top-K Grounding Code Chunks (File path, line ranges, content)

    API->>Budget: Authoritative Preflight count_tokens (Query + Chunks + System Prompt)
    Budget-->>API: Verified Input Token Count & Reservation OK

    API->>Budget: Atomic Claim (status='dispatching', max_output_tokens=2048)
    API-->>User: 200 OK (Stream Header)

    API->>Gemini: stream_generate_content (with exact output token bound)
    loop Stream Response
        Gemini-->>API: Content Chunk
        API-->>User: Server-Sent Event (SSE Chunk)
    end
    Gemini-->>API: UsageMetadata (actual prompt & candidate tokens)

    API->>Budget: Reconcile Reservation (status='completed', actual cost)
    Note over Budget: Immutable Trigger Prevents Any History Tampering
    API-->>User: [DONE] Event
```

---

## 8. GitHub Integration & Pull Request Intelligence

CodeBase AI interfaces with GitHub in a strictly read-only, non-privileged manner:
- **Read-Only API Scope:** Only requires minimal repository read access (`repo:read`). It never requests write, commit, or administrative permissions.
- **SSRF & Path Traversal Guards:** All GitHub repository URLs are validated against a strict regex whitelist. Traversal characters (`../`), internal IP addresses, and cloud metadata endpoints (`169.254.169.254`) are immediately rejected.
- **Rate Limit Resilience:** Automatically monitors GitHub API rate limit headers (`X-RateLimit-Remaining`, `X-RateLimit-Reset`), employing backoff before hitting limits.
- **Pull Request Diff Impact Analysis:** Pull requests are parsed to identify affected files, call trees, and architectural dependencies, assigning a calculated risk score (Low, Medium, High, Critical) and policy compliance summary.

---

## 9. Installation & Setup Instructions

### 9.1 Prerequisites
- **Node.js:** `v18.x` or `v20.x` LTS
- **Python:** `3.10` or higher
- **PostgreSQL:** `15` or higher with `pgvector` extension
- **Docker & Docker Compose** (optional, recommended for local dependencies)

### 9.2 Clone the Repository
```bash
git clone https://github.com/omrxjpxt/Codebase-AI.git
cd Codebase-AI
```

### 9.3 Database Setup
Run PostgreSQL with pgvector using Docker:
```bash
docker run --name codebase_db \
  -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_DB=codebase_db \
  -p 5432:5432 -d ankane/pgvector:latest
```

---

## 10. Environment Variable Reference

Create a `.env` file in `backend/` based on `backend/.env.example`:

| Variable | Required | Description | Default / Example |
| :--- | :---: | :--- | :--- |
| `ENVIRONMENT` | Yes | Environment mode (`development`, `staging`, `production`) | `development` |
| `DATABASE_URL` | Yes | Async PostgreSQL connection string | `postgresql+asyncpg://<db_host>:5432/<db_name> (with user and password)` |
| `JWT_SECRET` | Yes | High-entropy JWT signing secret ($\ge 32$ chars) | `your-cryptographically-secure-jwt-secret-min-32-chars` |
| `JWT_ALGORITHM` | Yes | Token signature algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Yes | Session JWT lifetime in minutes | `60` |
| `CREDENTIAL_ENCRYPTION_KEY` | Yes | Fernet key for token encryption at rest | Generated via `Fernet.generate_key()` |
| `OLD_CREDENTIAL_ENCRYPTION_KEY` | No | Secondary Fernet key for zero-downtime rotation | Optional base64 string |
| `CORS_ORIGINS` | Yes | Allowed CORS origins (wildcard `*` prohibited in prod) | `http://localhost:3000` |
| `GEMINI_API_KEY` | Yes | Google Gemini API key for embeddings and Q&A | Secret key from Google AI Studio |
| `AI_SPENDING_KILL_SWITCH` | Yes | Emergency breaker to pause all billable calls | `true` (fail-safe default) |
| `DAILY_AI_BUDGET_USD` | Yes | Project-wide daily spending ceiling | `10.00` |
| `MONTHLY_AI_BUDGET_USD` | Yes | Project-wide monthly spending ceiling | `50.00` |
| `USER_DAILY_AI_BUDGET_USD` | Yes | Per-user daily spending ceiling | `2.00` |
| `MAX_REQUEST_ESTIMATED_COST_USD` | Yes | Single request spending limit | `0.50` |
| `NEXT_PUBLIC_API_URL` | Yes | Frontend public API base URL | `http://localhost:8000` |

---

## 11. Database Setup & Migrations

All database schemas are managed through Alembic migrations.

```bash
cd backend

# Create and activate virtual environment
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Run migrations up to the latest head
alembic upgrade head

# Verify migration state and ensure zero schema drift
alembic current
alembic check
```

---

## 12. Running the Application

### 12.1 Backend Server
```bash
cd backend
source venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
The API documentation will be available at `http://localhost:8000/docs`.

### 12.2 Frontend Server
```bash
# In the repository root
npm install
npm run dev
```
Open `http://localhost:3000` in your browser.

---

## 13. Testing Instructions

CodeBase AI maintains comprehensive test coverage across unit, integration, and adversarial security suites.

```bash
# 1. Full Backend Test Suite (377+ tests)
cd backend
./venv/bin/pytest tests/

# 2. Focused Wave 1-4 Security & Adversarial Test Suites
./venv/bin/pytest tests/test_wave4_penetration_suite.py
./venv/bin/pytest tests/test_spending_safety_closure.py
./venv/bin/pytest tests/test_exact_token_preflight.py
./venv/bin/pytest tests/test_credential_security.py
./venv/bin/pytest tests/test_rate_limiter.py

# 3. Frontend Typechecking & Linting
cd ..
npx tsc --noEmit
npm run lint

# 4. Frontend Production Build
CI=1 NEXT_TELEMETRY_DISABLED=1 npm run build

# 5. Secret Scanner Verification
python3 scripts/secret_scan.py --check-repo
gitleaks dir --no-banner .
```

---

## 14. Security Architecture Overview

CodeBase AI enforces defense-in-depth across six distinct layers:

1. **Database Role Separation & RLS:** The application executes under `codebase_app_role` without superuser or bypass privileges. All tenant-isolated tables enforce `FORCE ROW LEVEL SECURITY`.
2. **Authoritative Financial Safeguards:** Dispatches to Google Gemini require preflight token counting, advisory transaction locks, and hard spending caps. An immutable PostgreSQL trigger prevents updates or deletions to ledger records.
3. **Emergency Circuit Breaker:** `AI_SPENDING_KILL_SWITCH=true` fail-closes all paid operations before provider socket initialization.
4. **Zero-Trust Credential Storage:** User tokens are encrypted using Fernet (PBKDF2 100k rounds) with dual-key rotation support.
5. **Distributed Rate Limiting:** Token-bucket rate limiting across multiple workers backed by PostgreSQL, using SHA-256 hashed identifiers for privacy.
6. **Log Sanitization & Secret Scrubbing:** Structured JSON logs automatically scrub authentication headers, GitHub PATs, Fernet ciphertext, and database credentials.

---

## 15. Release Status & Known Operational Limitations

CodeBase AI is currently designated as a **Private-Beta Release Candidate** (`v0.9.0-rc1` baseline + Security Remediation Waves 1–4).

### Documented Limitations
- **Upstream Transitive Dependencies:** 3 unpatched advisories in `python-jose`/`ecdsa` (GHSA-c3gm-wh55-m8c3) and `dnspython` (CVE-2026-0994) have no upstream fix published on PyPI. They are mitigated through strict HS256 algorithm pinning and parameterized database connection pools.
- **Alembic Down-Migration Limitations:** Certain database hardening features (such as `FORCE ROW LEVEL SECURITY`, custom table ownership, and immutable database triggers) are irreversible in down-migrations without database superuser privileges.
- **Kill-Switch Invariant:** The AI spending kill-switch is deliberately enabled (`true`) by default to prevent unintentional provider charges during testing and staging deployments.
- **Single-Host Advisory Locks:** Current advisory locks rely on PostgreSQL transaction locks. Multi-region database replication requires centralized locking orchestration.

---

## 16. Development Roadmap

- [x] Wave 1: Financial authorization precision, superuser RBAC, and ledger immutability.
- [x] Wave 2: PostgreSQL Row-Level Security, tenant isolation, and frontend hardening.
- [x] Wave 3 & 3.1: Defense-in-depth, PostgreSQL TLS `verify-full`, distributed rate limiting, and audit logging.
- [x] Wave 4: Adversarial penetration verification across 7 threat domains.
- [x] Final Dependency Remediation: npm audit (0 advisories) and python runtime upgrades.
- [ ] Staging cluster deployment and multi-region read replica validation.
- [ ] Enterprise SAML / SSO authentication provider integration.
- [ ] GitLab and Bitbucket repository connectors.
- [ ] General availability (GA) public release.

---

## 17. Contributing

We welcome contributions! Please review our [Contributing Guidelines](CONTRIBUTING.md) and [Security Policy](SECURITY.md) before submitting pull requests.

---

## 18. License & Proprietary Notice

> [!NOTE]
> CodeBase AI is currently proprietary and in **private beta release candidate evaluation**. All rights are reserved by the author. An open-source license will be selected and applied prior to general public release.
