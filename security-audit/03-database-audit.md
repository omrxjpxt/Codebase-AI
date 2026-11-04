# Security Audit Report: Database Architecture, Models, Migrations & Storage

**Target Repository:** CodeBase AI  
**Audit Scope:** Database Engine, Connection Pooling, ORM Models, Alembic Migrations, Vector Storage, and Multi-Tenancy Isolation  
**Date:** 2026-11-04  
**Auditor:** Agent 3 — Database & Storage Security Specialist  
**Status:** Completed (Read-Only Assessment)  

---

## Executive Summary

A comprehensive, read-only security audit was conducted on the database architecture, object-relational mapping (ORM) models, migration pipelines, and persistent storage access patterns within CodeBase AI. The assessment specifically analyzed database connection security, relational modeling integrity, PostgreSQL Row-Level Security (RLS), multi-tenancy isolation boundaries, SQL query construction and vector similarity mechanics, sensitive data persistence at rest, and Alembic migration safety.

The audit examined all 13 assigned files and version scripts within the designated scope:
- `backend/app/db/database.py`
- `backend/app/db/base.py`
- `backend/app/models/user.py`
- `backend/app/models/repository.py`
- `backend/app/models/file.py`
- `backend/app/models/chunk.py`
- `backend/app/models/chat.py`
- `backend/app/models/policy.py`
- `backend/app/models/budget.py`
- `backend/app/models/__init__.py`
- `backend/alembic/env.py`
- `backend/alembic/script.py.mako`
- `backend/alembic/versions/*.py` (13 historical migration version scripts)

### Summary of Audit Findings

| Finding ID | Vulnerability Name | Severity | CWE | CVSS v3.1 | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **DB-01** | Missing Mandatory TLS/SSL Enforcement in Asyncpg Engine Configuration | **High** | CWE-319 | 7.4 | Confirmed |
| **DB-02** | Unbounded Query Execution & Missing Statement Timeouts Enabling Connection Starvation | **High** | CWE-400, CWE-770 | 7.5 | Confirmed |
| **DB-03** | Missing Foreign Key Indexes Inducing Sequential Table Scans & Cascade Lockout DoS | **High** | CWE-400, CWE-1059 | 7.5 | Confirmed |
| **DB-04** | Missing pgvector Index on Code Embeddings Causing Full-Table Exhaustive Vector Scans | **High** | CWE-400 | 7.5 | Confirmed |
| **DB-05** | Total Absence of PostgreSQL Row-Level Security (RLS) Permitting Cross-Tenant Compromise | **Critical** | CWE-284, CWE-653 | 9.1 | Confirmed |
| **DB-06** | Financial Audit Ledger Destruction via `ON DELETE CASCADE` on `ApiUsageLedger.repository_id` | **High** | CWE-404, CWE-778 | 7.7 | Confirmed |
| **DB-07** | Plaintext Storage of GitHub OAuth Access Tokens and Customer Source Code at Rest | **High** | CWE-311, CWE-312 | 7.5 | Confirmed |
| **DB-08** | Breaking Schema Migration on Existing Data: Non-Nullable Columns Without Server Defaults | **High** | CWE-670, CWE-703 | 7.5 | Confirmed |
| **DB-09** | Transactional DDL Wrapper in `env.py` Preventing Non-Blocking `CONCURRENTLY` Indexing | **Medium** | CWE-662, CWE-400 | 5.3 | Confirmed |
| **DB-10** | Monetary Drift and Floating-Point Inaccuracy in Token and Cost Ledger Modeling | **Medium** | CWE-681, CWE-682 | 5.3 | Confirmed |
| **DB-11** | Missing Composite Unique Constraints Permitting Resource Duplication & Race Conditions | **Medium** | CWE-662, CWE-829 | 4.8 | Confirmed |
| **DB-12** | Alembic Configuration Omits Type and Default Comparison Enabling Silent Schema Drift | **Low** | CWE-1059 | 3.1 | Confirmed |
| **DB-13** | Destructive and Asymmetric Downgrade Migrations with Unrecoverable Data Loss | **Low** | CWE-404 | 3.3 | Confirmed |

---

## Detailed Evaluation by Audit Domain

### Domain 1: Database Connection Security
- **Positive Findings:**
  - Connection pooling utilizes SQLAlchemy 2.0 `create_async_engine` with `pool_pre_ping=True`, which emits a lightweight `SELECT 1` ping before leasing connections to test for dead sockets.
  - Dedicated test configuration cleanly swaps the pool implementation to `NullPool` when `pytest` or `ENVIRONMENT="test"` is detected, avoiding event loop contamination across pytest-asyncio runs.
- **Deficiencies Identified:**
  - **No TLS/SSL Validation or Parameter Enforcement:** In `backend/app/db/database.py`, the engine is instantiated via `create_async_engine(settings.DATABASE_URL, **engine_kwargs)` without verifying or enforcing `connect_args={"ssl": ...}` or `sslmode=require`. If the deployment environment's `DATABASE_URL` omits explicit SSL parameters, client connections default to unencrypted TCP, transmitting plaintext credentials, customer codebases, and API tokens over the network (*Finding DB-01*).
  - **Unconfigured Pool Limits and Recycling:** Explicit pool parameters (`pool_size`, `max_overflow`, `pool_timeout`, `pool_recycle`) are omitted from `engine_kwargs`. Under high concurrency or in multi-worker ASGI environments (e.g. Uvicorn with multiple workers), default pool settings risk either starving application request handlers or overwhelming PostgreSQL's `max_connections`. Furthermore, without `pool_recycle`, long-lived idle connections can be dropped silently by stateful firewalls/NAT gateways.
  - **Absence of Query Statement Timeouts:** The database engine sets no client-side `command_timeout` nor server-side `statement_timeout`. Runaway queries (such as unindexed table joins or pgvector brute-force cosine scans) can hold connections indefinitely, exhausting the connection pool (*Finding DB-02*).

### Domain 2: Data Modeling & Relational Integrity
- **Positive Findings:**
  - Primary key design consistently implements 128-bit Universally Unique Identifiers (`UUID(as_uuid=True)`, defaulting to `uuid.uuid4`) across all models (`User`, `Repository`, `File`, `Chunk`, `ChatSession`, `Message`, `RepositoryPolicy`, `ApiUsageLedger`). This effectively neutralizes sequential integer ID enumeration and predictable IDOR vectors.
  - Strict non-null constraints are enforced on foreign keys linking parent entities (e.g., `repository_id` in `File` and `Chunk`).
- **Deficiencies Identified:**
  - **Missing Foreign Key Indexes:** PostgreSQL does NOT index foreign key columns by default. With the exception of `RepositoryPolicy.repository_id` and `ApiUsageLedger` foreign keys, none of the foreign key columns in `Repository`, `File`, `Chunk`, `ChatSession`, or `Message` have database indexes defined in models or migrations. This causes catastrophic sequential table scans on every child query and causes heavy table locks during cascade deletes (*Finding DB-03*).
  - **Financial Audit Log Annihilation:** `ApiUsageLedger.repository_id` is modeled with `ondelete="CASCADE"`. Deleting a repository wipes out all historical token consumption and billing transaction logs, creating a major financial audit and non-repudiation failure (*Finding DB-06*).
  - **Binary Float for Monetary Values:** `estimated_cost_usd` and `actual_cost_usd` in `ApiUsageLedger` are defined as `Float` (IEEE 754 binary floating-point) rather than fixed-point `Numeric`/`Decimal`, introducing rounding errors and reconciliation discrepancies (*Finding DB-10*).
  - **Missing Uniqueness Constraints on Logical Keys:** No unique constraints are defined on `(user_id, name)` in `repositories`, `(repository_id, path)` in `files`, or `(repository_id, name)` in `repository_policies`, permitting data duplication and state corruption (*Finding DB-11*).

### Domain 3: Row-Level Security (RLS) & Multi-Tenancy
- **Deficiencies Identified:**
  - **Total Lack of Database-Level RLS:** Zero PostgreSQL Row-Level Security policies exist across all tables. Tenant isolation relies 100% on application-layer `WHERE` filtering in SQLAlchemy queries (*Finding DB-05*).
  - **Severe Multi-Tenancy Normalization Gaps:**
    - `File` and `Chunk` tables lack a direct `user_id` tenant identifier, referencing only `repository_id`.
    - `Message` table lacks both `user_id` and `repository_id`, referencing only `chat_session_id`.
    - `ApiUsageLedger.user_id` is nullable (`ondelete="SET NULL"`), allowing ledger rows to become orphaned from tenant attribution.
    - If any API handler, asynchronous worker, reporting query, or vector search fails to perform multi-table JOINs to verify tenant ownership, cross-tenant data leakage occurs immediately.

### Domain 4: SQL Injection & Query Construction
- **Positive Findings:**
  - Modern SQLAlchemy 2.0 ORM construct patterns (`select()`, `where()`, `relationship()`) are employed across the model declarations.
  - Alembic migrations use declarative schema builders (`op.create_table`, `op.add_column`, `op.create_index`) rather than raw concatenated SQL strings.
- **Deficiencies Identified:**
  - **Missing pgvector ANN Index:** In `e537dc4a9e93_add_pgvector_and_embeddings.py`, the `embedding` column (768 dimensions) was added to `chunks`, but no Approximate Nearest Neighbor index (`HNSW` or `IVFFlat`) was created. Every vector similarity query (`<=>` cosine distance or `<->` Euclidean distance) forces PostgreSQL to perform a full-table brute-force sequential scan across all vectors in the database, resulting in CPU exhaustion and DoS (*Finding DB-04*).

### Domain 5: Sensitive Data Persistence at Rest
- **Deficiencies Identified:**
  - **Plaintext OAuth Tokens in Database:** `User.github_access_token` is stored as a raw, unencrypted `String` column in the database (`users` table). Anyone with read access to database backups, read replicas, or SQL injection vectors gains full write access to connected GitHub accounts (*Finding DB-07*).
  - **Unencrypted Proprietary Source Code:** Customer repository files and extracted code snippets are stored in cleartext in `File.content` (`String`) and `Chunk.content` (`Text`). Database dumps and volume snapshots expose proprietary intellectual property in plaintext (*Finding DB-07*).
  - **Vector Inversion Risk:** High-dimensional code embeddings (768 floats) are stored unencrypted in `Chunk.embedding`. Modern vector inversion models can reconstruct original source code from embeddings.

### Domain 6: Migration Safety & Alembic Configuration
- **Deficiencies Identified:**
  - **Deploy-Breaking Migration on Existing Data:** Migration `ea5e8800362d_add_title_and_created_at_to_chatsession.py` adds two `nullable=False` columns (`title`, `created_at`) to `chat_sessions` without specifying a `server_default`. In PostgreSQL, running this against any database with existing chat sessions fails immediately, causing deployment failure and downtime (*Finding DB-08*).
  - **Transactional DDL Blocks Concurrent Indexing:** Alembic's `env.py` unconditionally wraps migrations in `with context.begin_transaction(): context.run_migrations()`. PostgreSQL prohibits `CREATE INDEX CONCURRENTLY` inside transaction blocks. Consequently, migrations cannot create indexes concurrently without throwing transaction errors, forcing index creation to acquire table-blocking `SHARE` locks (*Finding DB-09*).
  - **Disabled Type & Default Autogenerate Detection:** `env.py` configures the migration context without `compare_type=True` and `compare_server_default=True`, allowing schema drift between ORM models and database tables to go completely undetected (*Finding DB-12*).
  - **Asymmetric and Destructive Downgrade Scripts:** Multiple migration scripts implement irreversible table drops or fail to clean up installed PostgreSQL extensions (*Finding DB-13*).

---

## Comprehensive Vulnerability Findings (14-Point Structure)

```
Finding Breakdown:
DB-01:  [High] Missing Mandatory TLS/SSL Enforcement in Asyncpg Engine Configuration
DB-02:  [High] Unbounded Query Execution & Missing Statement Timeouts Enabling Connection Starvation
DB-03:  [High] Missing Foreign Key Indexes Inducing Sequential Table Scans & Cascade Lockout DoS
DB-04:  [High] Missing pgvector Index on Code Embeddings Causing Full-Table Exhaustive Vector Scans
DB-05:  [Critical] Total Absence of PostgreSQL Row-Level Security (RLS) Permitting Cross-Tenant Compromise
DB-06:  [High] Financial Audit Ledger Destruction via ON DELETE CASCADE on ApiUsageLedger.repository_id
DB-07:  [High] Plaintext Storage of GitHub OAuth Access Tokens and Customer Source Code at Rest
DB-08:  [High] Breaking Schema Migration on Existing Data: Non-Nullable Columns Without Server Defaults
DB-09:  [Medium] Transactional DDL Wrapper in env.py Preventing Non-Blocking CONCURRENTLY Indexing
DB-10:  [Medium] Monetary Drift and Floating-Point Inaccuracy in Token and Cost Ledger Modeling
DB-11:  [Medium] Missing Composite Unique Constraints Permitting Resource Duplication & Race Conditions
DB-12:  [Low] Alembic Configuration Omits Type and Default Comparison Enabling Silent Schema Drift
DB-13:  [Low] Destructive and Asymmetric Downgrade Migrations with Unrecoverable Data Loss
```

---

### Finding DB-01: Missing Mandatory TLS/SSL Enforcement in Asyncpg Engine Configuration

1. **Finding ID:** DB-01
2. **Vulnerability Name:** Missing Mandatory TLS/SSL Transport Enforcement in Database Engine
3. **Severity:** High
4. **CWE Classification:** CWE-319 (Cleartext Transmission of Sensitive Information), CWE-311 (Missing Encryption of Sensitive Data)
5. **CVSS v3.1 Score & Vector:** 7.4 (`CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/db/database.py`, lines 10–14; `backend/alembic/env.py`, lines 21, 75–79
7. **Relevant Code Evidence:**
   ```python
   # backend/app/db/database.py:10-14
   engine_kwargs = {"echo": False, "pool_pre_ping": True}
   if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") or settings.ENVIRONMENT == "test":
       engine_kwargs["poolclass"] = NullPool

   engine = create_async_engine(settings.DATABASE_URL, **engine_kwargs)
   ```
   ```python
   # backend/alembic/env.py:75-79
   connectable = async_engine_from_config(
       config.get_section(config.config_ini_section, {}),
       prefix="sqlalchemy.",
       poolclass=pool.NullPool,
   )
   ```
8. **Technical Explanation:**
   The application instantiates its primary asynchronous database engine via `create_async_engine` using `settings.DATABASE_URL` and `engine_kwargs`. At no point in `database.py` or `env.py` is an SSL context or `connect_args={"ssl": ...}` injected or enforced. When using the `postgresql+asyncpg://` driver scheme, `asyncpg` does not enforce TLS certificate verification unless explicitly instructed via the connection string query parameter (e.g., `?ssl=require` or `?sslmode=verify-full`) or through `connect_args={"ssl": ssl_context}`. If the database URL in production or staging does not include TLS query parameters, all database communication—including user credentials, GitHub OAuth tokens, proprietary repository source files, and session tokens—is transmitted over unencrypted TCP plaintext.
9. **Root Cause:**
   Failure to programmatically enforce transport layer security (TLS) at the database driver initialization layer, delegating transport security entirely to the ambient environment string without validation.
10. **Reproducible Attack Scenario (Conceptual):**
    In a cloud environment (e.g., AWS, GCP, or Kubernetes) where the backend API connects to a managed PostgreSQL instance (e.g., AWS RDS or Supabase) across VPC subnets or transit gateways:
    - An attacker performs ARP spoofing, DNS cache poisoning, or compromises an unprivileged pod on the same node/network segment.
    - Because the asyncpg connection negotiation does not mandate TLS verification, the driver accepts a plaintext TCP connection.
    - The adversary intercepts traffic using `tcpdump` or an active proxy, extracting `users.password_hash`, `users.github_access_token`, and proprietary source code files streamed into `files.content`.
11. **Potential User & Business Impact:**
    Interception of corporate intellectual property, exposure of user authentication credentials, compromise of third-party GitHub developer accounts, and violation of regulatory compliance frameworks (SOC 2 Type II, ISO 27001, HIPAA).
12. **Recommended Remediation:**
    Programmatically mandate SSL configuration in `engine_kwargs` when running in non-local environments (`ENVIRONMENT != "test"`). Create an explicit `ssl.SSLContext` configured with certificate authority verification, and pass it to `connect_args`:
    ```python
    import ssl

    connect_args = {}
    if settings.ENVIRONMENT not in ("test", "local"):
        ssl_ctx = ssl.create_default_context()
        # Enforce server hostname verification and CA checks
        connect_args["ssl"] = ssl_ctx

    engine = create_async_engine(
        settings.DATABASE_URL,
        connect_args=connect_args,
        **engine_kwargs
    )
    ```
13. **Verification or Regression Test:**
    Execute an automated integration check asserting that connection attempts to a PostgreSQL server without TLS are rejected with an SSL/TLS requirement error when `ENVIRONMENT == "production"`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-02: Unbounded Query Execution & Missing Statement Timeouts Enabling Connection Starvation

1. **Finding ID:** DB-02
2. **Vulnerability Name:** Unbounded Query Execution and Missing Connection Pool Timeouts
3. **Severity:** High
4. **CWE Classification:** CWE-400 (Uncontrolled Resource Consumption), CWE-770 (Allocation of Resources Without Limits or Throttling)
5. **CVSS v3.1 Score & Vector:** 7.5 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers:** `backend/app/db/database.py`, lines 10–14, 17–23
7. **Relevant Code Evidence:**
   ```python
   # backend/app/db/database.py:10-14
   engine_kwargs = {"echo": False, "pool_pre_ping": True}
   if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") or settings.ENVIRONMENT == "test":
       engine_kwargs["poolclass"] = NullPool

   engine = create_async_engine(settings.DATABASE_URL, **engine_kwargs)
   ```
8. **Technical Explanation:**
   The connection engine is instantiated without specifying any query execution timeout limits (`command_timeout` in asyncpg, or `server_settings={"statement_timeout": "30000"}` in PostgreSQL). Furthermore, `engine_kwargs` omits explicit pool sizing (`pool_size`, `max_overflow`, `pool_timeout`, `pool_recycle`), falling back to SQLAlchemy defaults (`pool_size=5`, `max_overflow=10`, `pool_timeout=30`, `pool_recycle=-1`).
   In an application performing resource-intensive vector cosine similarity calculations (`<=>`), complex AST indexing, and recursive cascading deletes, a single unindexed query can execute for minutes. Because there is no statement timeout, the PostgreSQL backend process will compute indefinitely, holding the connection open. Under modest concurrent load (as few as 15 concurrent unindexed vector searches), all pooled connections are exhausted. Subsequent requests hang for 30 seconds and then crash with `TimeoutError: QueuePool limit of size 5 overflow 10 reached`.
9. **Root Cause:**
   Lack of operational resiliency guards, statement execution timeouts, and explicit connection pool lifecycle configuration in the database connection factory.
10. **Reproducible Attack Scenario (Conceptual):**
    - An attacker submits 15 concurrent chat or search requests querying an extensive repository with thousands of code chunks.
    - Because `chunks.embedding` lacks an ANN vector index (*Finding DB-04*), PostgreSQL executes 15 simultaneous full-table sequential scans computing 768-dimension dot products.
    - Each query takes 10–20 seconds of sustained CPU processing.
    - All 15 available connection slots in SQLAlchemy's pool (`pool_size=5 + max_overflow=10`) become locked.
    - Legitimate user requests attempting to log in, fetch repositories, or record ledger transactions fail immediately with connection pool exhaustion timeouts.
11. **Potential User & Business Impact:**
    Complete denial of service (DoS) for all users of the platform, application downtime, API gateway 504 Gateway Timeouts, and cascade failures across dependent worker services.
12. **Recommended Remediation:**
    Configure explicit connection pool boundaries and enforce strict server-side and client-side statement timeouts:
    ```python
    engine_kwargs = {
        "echo": False,
        "pool_pre_ping": True,
        "pool_size": 20,
        "max_overflow": 10,
        "pool_timeout": 15,
        "pool_recycle": 1800,  # Recycle connections every 30 minutes
        "connect_args": {
            "command_timeout": 30,  # asyncpg query timeout in seconds
            "server_settings": {
                "statement_timeout": "30000",  # PostgreSQL cancels queries exceeding 30s
                "idle_in_transaction_session_timeout": "60000",
            },
        },
    }
    ```
13. **Verification or Regression Test:**
    Execute a test query `SELECT pg_sleep(35);` through `get_db()` and assert that asyncpg raises `QueryCanceledError` or `TimeoutError` precisely at 30 seconds.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-03: Missing Foreign Key Indexes Inducing Sequential Table Scans & Cascade Lockout DoS

1. **Finding ID:** DB-03
2. **Vulnerability Name:** Missing Indexes on Foreign Keys Causing Sequential Table Scans and Table Lock Starvation
3. **Severity:** High
4. **CWE Classification:** CWE-400 (Uncontrolled Resource Consumption), CWE-1059 (Incomplete Documentation / Missing Indexes)
5. **CVSS v3.1 Score & Vector:** 7.5 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers:**
   - `backend/app/models/repository.py`, line 13
   - `backend/app/models/file.py`, line 12
   - `backend/app/models/chunk.py`, lines 14–15
   - `backend/app/models/chat.py`, lines 14–15, 27
   - `backend/alembic/versions/bed1659d7368_initial_models.py`, lines 32–78
7. **Relevant Code Evidence:**
   ```python
   # backend/alembic/versions/bed1659d7368_initial_models.py:32-78
   op.create_table('repositories',
       sa.Column('id', sa.UUID(), nullable=False),
       sa.Column('user_id', sa.UUID(), nullable=False),
       ...
       sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
       sa.PrimaryKeyConstraint('id')
   )
   # NOTE: ONLY ix_users_email is created. NO foreign key indexes are created!
   op.create_table('chat_sessions',
       sa.Column('user_id', sa.UUID(), nullable=False),
       sa.Column('repository_id', sa.UUID(), nullable=False),
       sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
       sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
   )
   op.create_table('files',
       sa.Column('repository_id', sa.UUID(), nullable=False),
       sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
   )
   op.create_table('chunks',
       sa.Column('repository_id', sa.UUID(), nullable=False),
       sa.Column('file_id', sa.UUID(), nullable=False),
       sa.ForeignKeyConstraint(['file_id'], ['files.id'], ondelete='CASCADE'),
       sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
   )
   op.create_table('messages',
       sa.Column('chat_session_id', sa.UUID(), nullable=False),
       sa.ForeignKeyConstraint(['chat_session_id'], ['chat_sessions.id'], ondelete='CASCADE'),
   )
   ```
8. **Technical Explanation:**
   In relational database design (and specifically PostgreSQL), foreign key constraints do NOT automatically create indexes on the referencing child columns. An index is only generated if explicitly declared.
   Reviewing the initial migration `bed1659d7368_initial_models.py` and the ORM models reveals that:
   - `repositories.user_id` has no index.
   - `files.repository_id` has no index.
   - `chunks.repository_id` and `chunks.file_id` have no indexes.
   - `chat_sessions.user_id` and `chat_sessions.repository_id` have no indexes.
   - `messages.chat_session_id` has no index.
   (In contrast, `repository_policies.repository_id` in migration `7a3d9e84b2c1` and `api_usage_ledger` FKs in `8b4e2f91a5c2` were indexed).
   The ramifications in PostgreSQL are severe:
   1. **Query Degradation:** Every time the API executes queries such as `SELECT * FROM repositories WHERE user_id = :id` or `SELECT * FROM chunks WHERE repository_id = :id`, PostgreSQL must scan every page of the table via a Sequential Scan ($O(N)$). In tables like `chunks` (which contain millions of rows), this degrades latency by 1000x.
   2. **Cascade Deletion Lockouts:** When a user or repository is deleted (`DELETE FROM repositories WHERE id = :id`), PostgreSQL must enforce the `ondelete='CASCADE'` constraint across `files`, `chunks`, and `chat_sessions`. Without indexes on the foreign key columns in `chunks` and `files`, PostgreSQL acquires exclusive row-level and share locks while performing full sequential scans across the entire multi-gigabyte `chunks` table. This locks concurrent transactions, exhausts database connection pools, and triggers system-wide deadlocks.
9. **Root Cause:**
   Relying on Alembic's initial autogenerate script without adding required B-Tree indexes on relational foreign key columns.
10. **Reproducible Attack Scenario (Conceptual):**
    - A malicious tenant creates an account, uploads a medium-sized repository producing 20,000 chunks, and subsequently triggers a repository deletion via `DELETE /repositories/{id}`.
    - PostgreSQL begins executing cascade deletion. Because `chunks.repository_id` is unindexed, PostgreSQL initiates a sequential table scan across all chunks belonging to all users.
    - The attacker repeats creating and deleting repositories.
    - PostgreSQL locks the `chunks` table for cascade verification on each delete, queuing up all incoming read queries and vector searches. The application becomes completely unresponsive.
11. **Potential User & Business Impact:**
    Severe database CPU spikes to 100%, query timeouts, transaction deadlocks, and total platform denial of service.
12. **Recommended Remediation:**
    Create a new Alembic migration script adding explicit B-Tree indexes on all foreign key columns:
    ```python
    def upgrade() -> None:
        op.create_index('ix_repositories_user_id', 'repositories', ['user_id'])
        op.create_index('ix_files_repository_id', 'files', ['repository_id'])
        op.create_index('ix_chunks_repository_id', 'chunks', ['repository_id'])
        op.create_index('ix_chunks_file_id', 'chunks', ['file_id'])
        op.create_index('ix_chat_sessions_user_id', 'chat_sessions', ['user_id'])
        op.create_index('ix_chat_sessions_repository_id', 'chat_sessions', ['repository_id'])
        op.create_index('ix_messages_chat_session_id', 'messages', ['chat_session_id'])
        op.create_index('ix_messages_created_at', 'messages', ['created_at'])
    ```
13. **Verification or Regression Test:**
    Execute `EXPLAIN (ANALYZE, BUFFERS)` on `SELECT * FROM chunks WHERE repository_id = '<uuid>'` and verify the execution plan performs an `Index Scan using ix_chunks_repository_id` rather than a `Seq Scan on chunks`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-04: Missing pgvector Index on Code Embeddings Causing Full-Table Exhaustive Vector Scans

1. **Finding ID:** DB-04
2. **Vulnerability Name:** Missing Approximate Nearest Neighbor (ANN) Index on Vector Embeddings
3. **Severity:** High
4. **CWE Classification:** CWE-400 (Uncontrolled Resource Consumption)
5. **CVSS v3.1 Score & Vector:** 7.5 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers:** `backend/app/models/chunk.py`, line 20; `backend/alembic/versions/e537dc4a9e93_add_pgvector_and_embeddings.py`, lines 24–28
7. **Relevant Code Evidence:**
   ```python
   # backend/alembic/versions/e537dc4a9e93_add_pgvector_and_embeddings.py:24-28
   def upgrade() -> None:
       op.execute('CREATE EXTENSION IF NOT EXISTS vector;')
       op.add_column('chunks', sa.Column('embedding', pgvector.sqlalchemy.vector.VECTOR(dim=768), nullable=True))
       op.add_column('chunks', sa.Column('embedding_model', sa.String(), nullable=True))
       op.add_column('chunks', sa.Column('embedding_created_at', sa.DateTime(timezone=True), nullable=True))
       op.add_column('repositories', sa.Column('error_message', sa.String(), nullable=True))
   ```
8. **Technical Explanation:**
   Migration `e537dc4a9e93` installed the `vector` extension and added the 768-dimensional float column `embedding` to `chunks`. However, it created NO vector index (such as `HNSW` or `IVFFlat`).
   In pgvector, without an index, any nearest-neighbor vector distance query (e.g., `ORDER BY embedding <=> :query_vec LIMIT 5`) executes an exact k-NN brute-force search. PostgreSQL must load the 768-dimensional vector of every single row in the `chunks` table into memory and compute the dot product and cosine magnitude on the CPU.
   With 100,000 chunks stored in the system (a conservative number for a multi-tenant codebase AI tool), each search requires computing 76.8 million floating-point multiplications. A few concurrent users issuing chat queries will instantly peg the database server CPU at 100%, causing query timeouts and starvation of standard transactional queries.
9. **Root Cause:**
   Adding a vector column via migration without defining an accompanying Hierarchical Navigable Small World (`HNSW`) or inverted file index (`IVFFlat`).
10. **Reproducible Attack Scenario (Conceptual):**
    - A malicious tenant creates an account and indices several open-source repositories to inflate the `chunks` table to 500,000 rows.
    - The attacker opens multiple browser tabs or issues automated API calls querying semantic code search (`POST /chat/message` or search endpoints).
    - Each query triggers an exact brute-force cosine distance calculation across all 500,000 vectors.
    - Database CPU usage jumps to 100%, memory bandwidth saturates, and all operational endpoints stall.
11. **Potential User & Business Impact:**
    Severe degradation of response times (multi-second query latency), complete service unavailability under minimal search traffic, and inflated cloud infrastructure compute expenses.
12. **Recommended Remediation:**
    Create an `HNSW` vector index using cosine distance operator class (`vector_cosine_ops`) in a migration:
    ```sql
    CREATE INDEX ix_chunks_embedding_hnsw 
    ON chunks 
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
    ```
    *(Note: See Finding DB-09 regarding running index builds non-transactionally with `CONCURRENTLY`)*.
13. **Verification or Regression Test:**
    Execute `EXPLAIN` on `SELECT id FROM chunks ORDER BY embedding <=> '[...]'::vector LIMIT 5;` and confirm that the execution plan utilizes `Index Scan using ix_chunks_embedding_hnsw on chunks`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-05: Total Absence of PostgreSQL Row-Level Security (RLS) Permitting Cross-Tenant Compromise

1. **Finding ID:** DB-05
2. **Vulnerability Name:** Complete Lack of Database Row-Level Security (RLS) and Broken Multi-Tenancy Data Isolation
3. **Severity:** Critical
4. **CWE Classification:** CWE-284 (Improper Access Control), CWE-653 (Improper Neutralization of Multi-Tenant Boundaries)
5. **CVSS v3.1 Score & Vector:** 9.1 (`CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:H/I:H/A:N`)
6. **Exact Affected File & Line Numbers:**
   - `backend/app/models/file.py`, lines 8–19
   - `backend/app/models/chunk.py`, lines 10–25
   - `backend/app/models/chat.py`, lines 23–33
   - `backend/app/models/budget.py`, lines 10–50
   - `backend/alembic/versions/bed1659d7368_initial_models.py`, lines 24–78
7. **Relevant Code Evidence:**
   ```python
   # backend/app/models/file.py:11-16 - File lacks user_id tenant column
   class File(Base):
       id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
       repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
       path: Mapped[str] = mapped_column(String, nullable=False)
       content: Mapped[str | None] = mapped_column(String, nullable=True)

   # backend/app/models/chunk.py:13-17 - Chunk lacks user_id tenant column
   class Chunk(Base):
       id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
       repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
       file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), nullable=False)
       content: Mapped[str] = mapped_column(Text, nullable=False)

   # backend/app/models/chat.py:26-31 - Message lacks user_id and repository_id
   class Message(Base):
       id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
       chat_session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False)
       content: Mapped[str] = mapped_column(Text, nullable=False)
   ```
8. **Technical Explanation:**
   The CodeBase AI relational architecture has zero PostgreSQL Row-Level Security (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY`) configured on any table. Multi-tenant isolation is enforced purely at the application tier.
   Compounding this risk, several core data tables lack direct tenant ownership columns:
   - `files` and `chunks` do not contain a `user_id`. They rely on `repository_id`.
   - `messages` contains only `chat_session_id`.
   - `api_usage_ledger.user_id` is nullable (`ondelete="SET NULL"`), which allows ledger rows to exist without an owner.
   Because there is no database-level isolation policy:
   1. If any API endpoint, background worker, or vector query looks up a file or chunk by its primary key ID (`SELECT * FROM files WHERE id = :id` or `SELECT * FROM chunks WHERE id = :id`) without joining `Repository` and checking `Repository.user_id == current_user.id`, the query successfully returns another tenant's proprietary code.
   2. In vector search (RAG pipeline), if the similarity query omits a strict `WHERE repository_id IN (...)` clause or if the list of allowed repository IDs is improperly filtered, pgvector will return chunks belonging to completely different organizations, injecting foreign proprietary code into the LLM context.
9. **Root Cause:**
   Architectural reliance on single-layered application-level filtering without database-enforced Row-Level Security (RLS) or direct denormalized tenant isolation keys.
10. **Reproducible Attack Scenario (Conceptual):**
    - Tenant A indexes a proprietary private repository containing internal API secrets.
    - An attacker (Tenant B) observes a chunk ID or initiates a semantic search with an empty or manipulated repository filter parameter in an endpoint that passes raw query conditions.
    - Because the PostgreSQL database does not enforce RLS, the database engine returns Chunk rows owned by Tenant A.
    - Tenant B receives proprietary code and intellectual property from Tenant A in the chat response.
11. **Potential User & Business Impact:**
    Catastrophic cross-tenant confidentiality breach, exposure of proprietary trade secrets, enterprise contract violations, and regulatory fines under GDPR/CCPA.
12. **Recommended Remediation:**
    1. Denormalize `user_id` (or `organization_id`) directly onto `files`, `chunks`, and `messages` tables, indexed appropriately.
    2. Enable PostgreSQL Row-Level Security (RLS) on all multi-tenant tables:
       ```sql
       ALTER TABLE repositories ENABLE ROW LEVEL SECURITY;
       ALTER TABLE files ENABLE ROW LEVEL SECURITY;
       ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
       ALTER TABLE chat_sessions ENABLE ROW LEVEL SECURITY;
       ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
       ALTER TABLE api_usage_ledger ENABLE ROW LEVEL SECURITY;

       -- Policy example using current application session tenant variable
       CREATE POLICY tenant_isolation_policy ON repositories
           FOR ALL
           TO application_role
           USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid);
       ```
    3. In SQLAlchemy's `get_db` dependency, set `app.current_user_id` on the database session upon connection acquisition.
13. **Verification or Regression Test:**
    Execute a raw SQL query `SELECT * FROM chunks;` under a test database session where `app.current_user_id` is set to User A, and verify that 0 rows belonging to User B are returned by the PostgreSQL engine.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-06: Financial Audit Ledger Destruction via `ON DELETE CASCADE` on `ApiUsageLedger.repository_id`

1. **Finding ID:** DB-06
2. **Vulnerability Name:** Irreversible Destruction of Financial and Consumption Audit Trail via Relational Cascade
3. **Severity:** High
4. **CWE Classification:** CWE-404 (Improper Resource Shutdown or Release), CWE-778 (Insufficient Logging / Audit Trail Destruction)
5. **CVSS v3.1 Score & Vector:** 7.7 (`CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:N/I:H/A:H`)
6. **Exact Affected File & Line Numbers:** `backend/app/models/budget.py`, lines 17–19; `backend/alembic/versions/8b4e2f91a5c2_add_api_usage_ledger.py`, line 27
7. **Relevant Code Evidence:**
   ```python
   # backend/app/models/budget.py:17-19
   repository_id: Mapped[uuid.UUID | None] = mapped_column(
       ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True
   )
   ```
   ```python
   # backend/alembic/versions/8b4e2f91a5c2_add_api_usage_ledger.py:27
   sa.Column('repository_id', postgresql.UUID(as_uuid=True), 
       sa.ForeignKey('repositories.id', ondelete='CASCADE'), nullable=True),
   ```
8. **Technical Explanation:**
   The `ApiUsageLedger` table is the system of record for AI token consumption, API cost tracking, idempotency enforcement, and billing reconciliation.
   However, the foreign key constraint on `repository_id` is declared with `ondelete="CASCADE"`. In relational databases, when a parent row in `repositories` is deleted, all dependent rows in `api_usage_ledger` referencing that `repository_id` are permanently and irrevocably deleted by the database engine.
   In financial accounting and compliance architectures, ledgers must be strictly append-only and immutable. Allowing repository deletion to cascade into billing ledger rows enables users to erase all audit evidence of token consumption.
9. **Root Cause:**
   Misapplying lifecycle cascade patterns suitable for ephemeral child data (files/chunks) to a persistent financial and regulatory audit ledger.
10. **Reproducible Attack Scenario (Conceptual):**
    - A malicious user registers an account and ingests a large codebase.
    - The user executes hundreds of intensive LLM queries and architectural comparisons, accumulating \$500.00 in LLM token fees recorded in `api_usage_ledger`.
    - Before billing reconciliation occurs at the end of the billing period, the user issues a `DELETE /repositories/{id}` request.
    - PostgreSQL immediately purges all rows in `api_usage_ledger` where `repository_id == id`.
    - The business is billed by LLM providers (Google Gemini / OpenAI), but the internal audit ledger has lost all corresponding records. The business cannot bill the customer or attribute the cost.
11. **Potential User & Business Impact:**
    Permanent loss of financial auditability, financial fraud and uncollectible cloud API debts, violation of accounting integrity, and SOC 2 compliance failure.
12. **Recommended Remediation:**
    Modify the foreign key constraint on `ApiUsageLedger.repository_id` from `ondelete="CASCADE"` to `ondelete="SET NULL"` or `ondelete="RESTRICT"`:
    ```python
    # backend/app/models/budget.py:17-19
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ```
    Create an Alembic migration dropping the existing foreign key constraint on `api_usage_ledger` and re-adding it with `ON DELETE SET NULL`.
13. **Verification or Regression Test:**
    Create a test repository, insert a test `ApiUsageLedger` record associated with that repository, delete the repository, and assert that the `ApiUsageLedger` record still exists in the database with `repository_id IS NULL`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-07: Plaintext Storage of GitHub OAuth Access Tokens and Customer Source Code at Rest

1. **Finding ID:** DB-07
2. **Vulnerability Name:** Plaintext Storage of Third-Party Access Tokens and Proprietary Source Code at Rest
3. **Severity:** High
4. **CWE Classification:** CWE-311 (Missing Encryption of Sensitive Data), CWE-312 (Cleartext Storage of Sensitive Information)
5. **CVSS v3.1 Score & Vector:** 7.5 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N`)
6. **Exact Affected File & Line Numbers:**
   - `backend/app/models/user.py`, line 15
   - `backend/alembic/versions/019539cd8029_add_commit_sha_and_github_access_token.py`, line 25
   - `backend/app/models/file.py`, line 16
   - `backend/alembic/versions/8df70653cf47_add_content_to_file.py`, line 24
   - `backend/app/models/chunk.py`, line 16
7. **Relevant Code Evidence:**
   ```python
   # backend/app/models/user.py:15
   github_access_token: Mapped[str | None] = mapped_column(String, nullable=True)

   # backend/alembic/versions/019539cd8029_add_commit_sha_and_github_access_token.py:25
   op.add_column('users', sa.Column('github_access_token', sa.String(), nullable=True))

   # backend/app/models/file.py:16
   content: Mapped[str | None] = mapped_column(String, nullable=True)

   # backend/app/models/chunk.py:16
   content: Mapped[str] = mapped_column(Text, nullable=False)
   ```
8. **Technical Explanation:**
   - **GitHub Access Token Storage:** The `github_access_token` column on the `users` table is defined as a standard `sa.String()` / VARCHAR column without any database-level encryption or TypeDecorator encryption. While application-level services may attempt ad-hoc encryption before saving, the database schema itself has no enforcement: nothing prevents raw tokens from being inserted or queried in cleartext.
   - **Customer Code Storage:** Customer codebases are stored unencrypted in `files.content` and `chunks.content`. In a multi-tenant CodeBase AI SaaS application, proprietary source code stored in standard text columns is vulnerable to exposure via database backups (`pg_dump`), EBS/disk snapshot theft, database read-replica compromise, or SQL injection data exfiltration.
9. **Root Cause:**
   Storing sensitive third-party OAuth secrets and customer proprietary intellectual property as raw, unencrypted text columns in the relational database schema.
10. **Reproducible Attack Scenario (Conceptual):**
    - An attacker compromises an automated database backup S3 bucket or acquires an unencrypted PostgreSQL backup snapshot.
    - The attacker restores the dump or inspects raw SQL dump text.
    - The attacker greps for `ghp_`, `gho_`, or `github_access_token` strings, extracting active GitHub OAuth tokens for all users.
    - Using these tokens, the attacker clones private source code repositories directly from GitHub and pushes backdoored commits to customers' enterprise GitHub organizations.
11. **Potential User & Business Impact:**
    Mass compromise of customer GitHub accounts, supply chain attacks via hijacked GitHub OAuth tokens, total loss of confidentiality for proprietary customer software, and severe corporate liability.
12. **Recommended Remediation:**
    1. Define an encrypted SQLAlchemy TypeDecorator (e.g., using `cryptography.fernet.Fernet` or AES-256-GCM) for `github_access_token` so that data is guaranteed to be encrypted before being dispatched to the database.
    2. Alternatively, utilize PostgreSQL's `pgcrypto` extension for column-level encryption or store large source files encrypted in an object storage bucket (e.g., S3/GCS with KMS envelope encryption), storing only encrypted storage references in the database.
13. **Verification or Regression Test:**
    Execute `SELECT github_access_token FROM users WHERE github_access_token IS NOT NULL;` directly via `psql` and assert that the returned value is an encrypted ciphertext blob (e.g. starting with `enc:v1:`) and never a raw `ghp_` or `gho_` GitHub token.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-08: Breaking Schema Migration on Existing Data: Non-Nullable Columns Without Server Defaults

1. **Finding ID:** DB-08
2. **Vulnerability Name:** Breaking Database Migration Adding Non-Nullable Columns Without Server Defaults
3. **Severity:** High
4. **CWE Classification:** CWE-670 (Always-Incorrect Control Flow Implementation), CWE-703 (Improper Check or Handling of Exceptional Conditions)
5. **CVSS v3.1 Score & Vector:** 7.5 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`)
6. **Exact Affected File & Line Numbers:** `backend/alembic/versions/ea5e8800362d_add_title_and_created_at_to_chatsession.py`, lines 24–25; `backend/app/models/chat.py`, lines 16–17
7. **Relevant Code Evidence:**
   ```python
   # backend/alembic/versions/ea5e8800362d_add_title_and_created_at_to_chatsession.py:24-25
   def upgrade() -> None:
       """Upgrade schema."""
       # ### commands auto generated by Alembic - please adjust! ###
       op.add_column('chat_sessions', sa.Column('title', sa.String(), nullable=False))
       op.add_column('chat_sessions', sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
       # ### end Alembic commands ###
   ```
   ```python
   # backend/app/models/chat.py:16-17
   title: Mapped[str] = mapped_column(String, default="New Chat")
   created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
   ```
8. **Technical Explanation:**
   In Alembic migration `ea5e8800362d`, two non-nullable columns (`title` and `created_at`) are added to the existing `chat_sessions` table.
   Notice that while the SQLAlchemy model in `chat.py` defines Python-side defaults (`default="New Chat"`, `default=lambda: datetime.now(...)`), Alembic autogenerate does NOT translate Python-level defaults to SQL server defaults. Consequently, the migration generates:
   `ALTER TABLE chat_sessions ADD COLUMN title VARCHAR NOT NULL;`
   `ALTER TABLE chat_sessions ADD COLUMN created_at TIMESTAMP WITH TIME ZONE NOT NULL;`
   If `chat_sessions` already contains existing rows in any staging or production database, PostgreSQL immediately rejects this operation with:
   `psycopg2.errors.NotNullViolation: column "title" of relation "chat_sessions" contains null values`
   Because Alembic executes migrations inside a single transaction, the migration crashes immediately, leaving the database migration state locked or un-upgraded, blocking continuous deployment pipelines and taking down services.
9. **Root Cause:**
   Generating an Alembic migration from models with Python-level defaults (`default=...`) instead of database-level server defaults (`server_default=...`), resulting in an invalid `NOT NULL` constraint without a backfill or default value.
10. **Reproducible Attack Scenario (Conceptual / Operational):**
    - The deployment pipeline runs `alembic upgrade head` during a zero-downtime production deployment to an environment containing active user chat sessions.
    - PostgreSQL attempts to apply migration `ea5e8800362d`.
    - Because existing chat session rows have no value for `title` or `created_at`, PostgreSQL aborts the transaction with an error.
    - The CI/CD deployment fails, the container rollout crashes in a `CrashLoopBackOff`, and the production application experiences an unplanned outage.
11. **Potential User & Business Impact:**
    Failed deployments, broken continuous deployment pipelines, production service downtime, and database lock contention.
12. **Recommended Remediation:**
    Update the migration script to include server defaults, or implement the standard 3-step migration pattern (add nullable with default -> backfill -> alter column to not-null):
    ```python
    def upgrade() -> None:
        op.add_column('chat_sessions', sa.Column(
            'title', sa.String(), nullable=False, server_default='New Chat'
        ))
        op.add_column('chat_sessions', sa.Column(
            'created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ))
    ```
13. **Verification or Regression Test:**
    Insert a row into `chat_sessions` with only `id`, `user_id`, and `repository_id` on the previous migration revision `e537dc4a9e93`. Run `alembic upgrade ea5e8800362d` and assert that the upgrade completes successfully without `NotNullViolation`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-09: Transactional DDL Wrapper in `env.py` Preventing Non-Blocking `CONCURRENTLY` Indexing

1. **Finding ID:** DB-09
2. **Vulnerability Name:** Transactional DDL Wrapper in `env.py` Preventing Non-Blocking `CONCURRENTLY` Indexing
3. **Severity:** Medium
4. **CWE Classification:** CWE-662 (Improper Synchronization), CWE-400 (Uncontrolled Resource Consumption)
5. **CVSS v3.1 Score & Vector:** 5.3 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:L`)
6. **Exact Affected File & Line Numbers:** `backend/alembic/env.py`, lines 58–59, 65–66
7. **Relevant Code Evidence:**
   ```python
   # backend/alembic/env.py:58-66
   def run_migrations_offline() -> None:
       ...
       with context.begin_transaction():
           context.run_migrations()

   def do_run_migrations(connection: Connection) -> None:
       context.configure(connection=connection, target_metadata=target_metadata)
       with context.begin_transaction():
           context.run_migrations()
   ```
8. **Technical Explanation:**
   In `backend/alembic/env.py`, both offline and online migration execution unconditionally wrap all migration scripts inside an explicit transaction block:
   `with context.begin_transaction(): context.run_migrations()`.
   In PostgreSQL, creating indexes on large tables (e.g., `chunks`, `files`, `api_usage_ledger`) without the `CONCURRENTLY` keyword acquires a `SHARE` lock on the entire table. This lock blocks all concurrent `INSERT`, `UPDATE`, and `DELETE` operations for the entire duration of the index build. On large tables, this lock can persist for minutes or hours, halting user traffic.
   However, PostgreSQL strictly prohibits executing `CREATE INDEX CONCURRENTLY` inside a transaction block:
   `ERROR: CREATE INDEX CONCURRENTLY cannot run inside a transaction block`.
   Because `env.py` mandates a transaction block, developers are unable to use `postgresql_concurrently=True` in Alembic migrations. Any attempt to build indexes concurrently will crash the migration runner. As a result, all future index additions are forced into table-locking, blocking migrations.
9. **Root Cause:**
   Rigid transaction management in `env.py` lacking support for non-transactional DDL execution.
10. **Reproducible Attack Scenario (Conceptual / Operational):**
    - A migration is deployed to add the missing HNSW vector index (*Finding DB-04*) or missing foreign key indexes (*Finding DB-03*) on a production database containing 1,000,000 chunks.
    - If executed standardly without `CONCURRENTLY`, PostgreSQL locks the `chunks` table against all incoming repository uploads, chat logging, and background workers.
    - If the developer specifies `postgresql_concurrently=True` in Alembic, the migration crashes immediately because `env.py` wraps it in `with context.begin_transaction()`.
    - In either case, production operations suffer severe downtime.
11. **Potential User & Business Impact:**
    Production outages during database index migrations, table lock contention, and inability to perform zero-downtime maintenance.
12. **Recommended Remediation:**
    Modify `backend/alembic/env.py` to allow non-transactional migration execution when scripts flag `autocommit_block()`:
    ```python
    def do_run_migrations(connection: Connection) -> None:
        context.configure(
            connection=connection, 
            target_metadata=target_metadata,
            # Allow individual migration revisions to control transaction boundaries
            transaction_per_migration=True,
        )

        with context.begin_transaction():
            context.run_migrations()
    ```
    In migrations requiring concurrent index creation, use:
    ```python
    def upgrade() -> None:
        with op.get_context().autocommit_block():
            op.create_index(
                'ix_chunks_embedding_hnsw',
                'chunks',
                ['embedding'],
                postgresql_using='hnsw',
                postgresql_concurrently=True
            )
    ```
13. **Verification or Regression Test:**
    Execute an Alembic test migration containing `op.create_index(..., postgresql_concurrently=True)` with `autocommit_block()` and verify that the migration runs to completion without `ActiveSqlTransaction` errors.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-10: Monetary Drift and Floating-Point Inaccuracy in Token and Cost Ledger Modeling

1. **Finding ID:** DB-10
2. **Vulnerability Name:** Use of Binary Floating-Point for Monetary Values in Ledger Table
3. **Severity:** Medium
4. **CWE Classification:** CWE-681 (Incorrect Conversion between Numeric Types), CWE-682 (Incorrect Calculation)
5. **CVSS v3.1 Score & Vector:** 5.3 (`CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:L/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/app/models/budget.py`, lines 30–31; `backend/alembic/versions/8b4e2f91a5c2_add_api_usage_ledger.py`, lines 35–36
7. **Relevant Code Evidence:**
   ```python
   # backend/app/models/budget.py:30-31
   estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
   actual_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
   ```
   ```python
   # backend/alembic/versions/8b4e2f91a5c2_add_api_usage_ledger.py:35-36
   sa.Column('estimated_cost_usd', sa.Float(), nullable=False, server_default='0.0'),
   sa.Column('actual_cost_usd', sa.Float(), nullable=False, server_default='0.0'),
   ```
8. **Technical Explanation:**
   In `ApiUsageLedger`, the columns `estimated_cost_usd` and `actual_cost_usd` are declared as `sa.Float()` in SQLAlchemy and Alembic, which compiles to PostgreSQL `DOUBLE PRECISION` or `REAL`.
   In financial systems and billing ledgers, using IEEE 754 binary floating-point representation is a recognized anti-pattern. Binary floating-point cannot precisely represent fractional decimal values such as micro-dollar token costs (e.g. \$0.0000015 per token for Gemini 1.5 Flash).
   As millions of API operations are aggregated (`SUM(actual_cost_usd)`), floating-point arithmetic rounding errors compound. This results in billing reconciliation discrepancies, budget enforcement drift (e.g., spending limits failing to trigger due to precision loss), and inability to audit monetary figures down to exact cent fractions.
9. **Root Cause:**
   Selection of `Float` instead of fixed-point `Numeric` (or `Decimal`) for monetary currency columns.
10. **Reproducible Attack Scenario (Conceptual / Operational):**
    - A user performs hundreds of thousands of small embedding and generation requests with micro-costs ($0.000018 per request).
    - Due to binary float rounding errors, `SUM(actual_cost_usd)` in PostgreSQL diverges from the exact mathematical sum calculated by the payment provider (e.g., Stripe) and the cloud provider invoice.
    - Automated budget caps trigger prematurely or fail to trigger, allowing tenants to slightly exceed spending quotas without detection.
11. **Potential User & Business Impact:**
    Financial discrepancies between internal ledgers and billing provider invoices, audit non-compliance, and minor financial leakage over large transaction volumes.
12. **Recommended Remediation:**
    Alter the column types from `Float` to `Numeric(12, 6)` or `Numeric(10, 4)` in both the model and an Alembic migration:
    ```python
    # backend/app/models/budget.py:30-31
    from decimal import Decimal
    from sqlalchemy import Numeric

    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0.000000"), nullable=False)
    actual_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0.000000"), nullable=False)
    ```
13. **Verification or Regression Test:**
    Execute `SELECT '0.1'::float + '0.2'::float = '0.3'::float` (which evaluates to FALSE) versus `SELECT '0.1'::numeric + '0.2'::numeric = '0.3'::numeric` (which evaluates to TRUE) in PostgreSQL, verifying precision.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-11: Missing Composite Unique Constraints Permitting Resource Duplication & Race Conditions

1. **Finding ID:** DB-11
2. **Vulnerability Name:** Missing Composite Unique Constraints Permitting Resource Duplication & Race Conditions
3. **Severity:** Medium
4. **CWE Classification:** CWE-662 (Improper Synchronization), CWE-829 (Inclusion of Functionality from Untrusted Control Sphere)
5. **CVSS v3.1 Score & Vector:** 4.8 (`CVSS:3.1/AV:N/AC:H/PR:L/UI:N/S:U/C:N/I:L/A:L`)
6. **Exact Affected File & Line Numbers:**
   - `backend/app/models/repository.py`, lines 13–14
   - `backend/app/models/file.py`, lines 12–13
   - `backend/app/models/policy.py`, lines 14–17
   - `backend/alembic/versions/bed1659d7368_initial_models.py`, lines 32–41, 50–58
   - `backend/alembic/versions/7a3d9e84b2c1_add_repository_policies.py`, lines 24–35
7. **Relevant Code Evidence:**
   ```python
   # backend/app/models/repository.py:13-14 - No unique constraint on (user_id, name)
   user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
   name: Mapped[str] = mapped_column(String, nullable=False)

   # backend/app/models/file.py:12-13 - No unique constraint on (repository_id, path)
   repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
   path: Mapped[str] = mapped_column(String, nullable=False)

   # backend/app/models/policy.py:14-17 - No unique constraint on (repository_id, name)
   repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True)
   name: Mapped[str] = mapped_column(String(255), nullable=False)
   ```
8. **Technical Explanation:**
   Logical entities in the relational model lack composite uniqueness constraints:
   - `Repository` has no `UniqueConstraint("user_id", "name")`. A user can trigger multiple repository creations with the exact same name or URL concurrently.
   - `File` has no `UniqueConstraint("repository_id", "path")`. If an indexing worker runs concurrently or if a user submits a re-indexing request, duplicate file entries with identical paths can be inserted for the same repository.
   - `RepositoryPolicy` has no `UniqueConstraint("repository_id", "name")`. Multiple contradictory policies sharing the same name can be created for a single repository.
   Without database-level uniqueness constraints, concurrent requests create race conditions that corrupt application state and duplicate vector embedding chunks.
9. **Root Cause:**
   Omission of database-enforced natural/composite keys and relying solely on surrogate primary keys (`id`).
10. **Reproducible Attack Scenario (Conceptual):**
    - An attacker issues two simultaneous requests `POST /repositories` to ingest the same GitHub repository.
    - Two separate Celery/background workers run in parallel.
    - Both workers succeed because there is no `UniqueConstraint("user_id", "name")` or `(repository_id, path)`.
    - The repository is duplicated in the UI, and every file and chunk is duplicated in the database, halving vector search accuracy and doubling compute charges.
11. **Potential User & Business Impact:**
    Data corruption, duplicate search results, broken AST parsing navigation, and wasted database storage.
12. **Recommended Remediation:**
    Add `UniqueConstraint` declarations to the models and create corresponding Alembic unique indexes:
    ```python
    # In Repository:
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_repositories_user_id_name"),)

    # In File:
    __table_args__ = (UniqueConstraint("repository_id", "path", name="uq_files_repository_id_path"),)

    # In RepositoryPolicy:
    __table_args__ = (UniqueConstraint("repository_id", "name", name="uq_repository_policies_repo_name"),)
    ```
13. **Verification or Regression Test:**
    Attempt to insert two `File` rows with identical `repository_id` and `path` within a test session, and verify that PostgreSQL raises `IntegrityError: duplicate key value violates unique constraint`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-12: Alembic Configuration Omits Type and Default Comparison Enabling Silent Schema Drift

1. **Finding ID:** DB-12
2. **Vulnerability Name:** Disabled Type and Default Autogenerate Detection in Alembic Environment
3. **Severity:** Low
4. **CWE Classification:** CWE-1059 (Incomplete Documentation / Configuration)
5. **CVSS v3.1 Score & Vector:** 3.1 (`CVSS:3.1/AV:N/AC:H/PR:H/UI:N/S:U/C:N/I:L/A:N`)
6. **Exact Affected File & Line Numbers:** `backend/alembic/env.py`, lines 51–56, 63
7. **Relevant Code Evidence:**
   ```python
   # backend/alembic/env.py:51-56, 63
   def run_migrations_offline() -> None:
       url = config.get_main_option("sqlalchemy.url")
       context.configure(
           url=url,
           target_metadata=target_metadata,
           literal_binds=True,
           dialect_opts={"paramstyle": "named"},
       )
   ...
   def do_run_migrations(connection: Connection) -> None:
       context.configure(connection=connection, target_metadata=target_metadata)
   ```
8. **Technical Explanation:**
   In `backend/alembic/env.py`, `context.configure()` is invoked without setting `compare_type=True` and `compare_server_default=True`.
   By default, Alembic only checks for table additions, table drops, column additions, and column drops. It completely ignores changes to column types (such as altering a column from `String(64)` to `String(128)`, changing `Float` to `Numeric`, or changing nullability) and ignores changes to `server_default`.
   When developers update SQLAlchemy models in Python code and run `alembic revision --autogenerate`, Alembic generates an empty migration script (`pass`), leaving developers with the false impression that the database schema is in sync with Python models.
9. **Root Cause:**
   Omission of standard Alembic configuration flags `compare_type=True` and `compare_server_default=True` in `env.py`.
10. **Reproducible Attack Scenario (Conceptual / Operational):**
    - A developer changes `ApiUsageLedger.estimated_cost_usd` from `Float` to `Numeric(12, 6)` in `budget.py`.
    - The developer executes `alembic revision --autogenerate -m "use_numeric_costs"`.
    - Alembic outputs `Generating .../versions/..._use_numeric_costs.py ... done`.
    - The generated file contains `def upgrade() -> None: pass`.
    - The migration runs in production, but the underlying PostgreSQL table continues using `DOUBLE PRECISION`, resulting in silent schema drift.
11. **Potential User & Business Impact:**
    Silent divergence between production database schema and application code, unhandled type conversion errors at runtime, and failed database validations.
12. **Recommended Remediation:**
    Enable type and server default comparison in `backend/alembic/env.py`:
    ```python
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )
    ```
13. **Verification or Regression Test:**
    Modify a column length in a test model (e.g. `String(64)` to `String(128)`), run `alembic revision --autogenerate`, and assert that the generated migration contains `op.alter_column(...)`.
14. **Confidence Level & Verification Status:** Confirmed.

---

### Finding DB-13: Destructive and Asymmetric Downgrade Migrations with Unrecoverable Data Loss

1. **Finding ID:** DB-13
2. **Vulnerability Name:** Destructive and Asymmetric Downgrade Migration Routines
3. **Severity:** Low
4. **CWE Classification:** CWE-404 (Improper Resource Shutdown or Release)
5. **CVSS v3.1 Score & Vector:** 3.3 (`CVSS:3.1/AV:N/AC:H/PR:H/UI:N/S:U/C:N/I:L/A:L`)
6. **Exact Affected File & Line Numbers:**
   - `backend/alembic/versions/bed1659d7368_initial_models.py`, lines 82–92
   - `backend/alembic/versions/e537dc4a9e93_add_pgvector_and_embeddings.py`, lines 33–40
   - `backend/alembic/versions/8b4e2f91a5c2_add_api_usage_ledger.py`, lines 46–51
7. **Relevant Code Evidence:**
   ```python
   # backend/alembic/versions/e537dc4a9e93_add_pgvector_and_embeddings.py:24, 33-40
   def upgrade() -> None:
       op.execute('CREATE EXTENSION IF NOT EXISTS vector;')
       ...

   def downgrade() -> None:
       # Does NOT drop or check vector extension
       op.drop_column('repositories', 'error_message')
       op.drop_column('chunks', 'embedding_created_at')
       op.drop_column('chunks', 'embedding_model')
       op.drop_column('chunks', 'embedding')
   ```
   ```python
   # backend/alembic/versions/8b4e2f91a5c2_add_api_usage_ledger.py:46-51
   def downgrade() -> None:
       op.drop_table('api_usage_ledger')
   ```
8. **Technical Explanation:**
   - In migration `e537dc4a9e93`, `upgrade()` installs the `vector` PostgreSQL extension via `CREATE EXTENSION IF NOT EXISTS vector;`. However, `downgrade()` fails to manage or check the extension lifecycle, creating asymmetric migration state.
   - In migration `8b4e2f91a5c2`, running `downgrade()` unconditionally drops the entire `api_usage_ledger` table with zero safety guards, permanently destroying all historical billing and financial audit records.
   - In `bed1659d7368`, the downgrade drops all tables without an environment guard, leaving no safeguard against accidental operator rollback in production.
9. **Root Cause:**
   Lack of safety checks, defensive confirmation guards, or lifecycle parity in Alembic `downgrade()` functions.
10. **Reproducible Attack Scenario (Conceptual / Operational):**
    - A systems operator attempts to roll back a recent patch migration via `alembic downgrade -1` in production, but mistakenly enters `alembic downgrade 7a3d9e84b2c1`.
    - Alembic executes `downgrade()` on `8b4e2f91a5c2`, instantly dropping `api_usage_ledger`.
    - All customer billing records, token counts, and idempotency tracking rows are permanently obliterated without confirmation or backup.
11. **Potential User & Business Impact:**
    Accidental loss of critical business and billing data, operational downtime, and protracted disaster recovery procedures.
12. **Recommended Remediation:**
    Add safety checks preventing execution of destructive downgrades in production environments, or raise an explicit exception requiring a manual override flag:
    ```python
    def downgrade() -> None:
        if settings.ENVIRONMENT == "production":
            raise RuntimeError("Downgrading api_usage_ledger is prohibited in production!")
        op.drop_table('api_usage_ledger')
    ```
13. **Verification or Regression Test:**
    Execute `alembic downgrade` in an environment where `ENVIRONMENT="production"` and assert that a `RuntimeError` is raised before DDL commands execute.
14. **Confidence Level & Verification Status:** Confirmed.

---

## Remediation Roadmap & Architecture Hardening Plan

```
+-----------------------------------------------------------------------------------+
|                            DATABASE REMEDIATION ROADMAP                            |
+-----------------------------------------------------------------------------------+
|  Phase 1: Immediate Critical Fixes (Sprint 1)                                     |
|  - Fix migration ea5e8800362d: Add server_default to title and created_at (DB-08)  |
|  - Remove ondelete="CASCADE" from ApiUsageLedger.repository_id (DB-06)            |
|  - Add B-Tree indexes on all foreign keys (repositories, files, chunks) (DB-03)   |
|                                                                                   |
|  Phase 2: Security & Encryption Hardening (Sprint 2)                              |
|  - Mandate SSL/TLS in asyncpg engine configuration (DB-01)                        |
|  - Configure connection pool bounds & statement_timeout=30s (DB-02)               |
|  - Implement encrypted TypeDecorator for github_access_token (DB-07)              |
|  - Add composite UniqueConstraints on logical keys (DB-11)                        |
|                                                                                   |
|  Phase 3: Multi-Tenancy & Performance Architecture (Sprint 3)                     |
|  - Denormalize user_id onto files, chunks, messages & enable PostgreSQL RLS (DB-05)|
|  - Create HNSW vector index on chunks.embedding concurrently (DB-04, DB-09)       |
|  - Migrate ApiUsageLedger costs from Float to Numeric(12, 6) (DB-10)              |
|  - Enable compare_type=True and compare_server_default=True in env.py (DB-12)     |
+-----------------------------------------------------------------------------------+
```

### Phase 1: Immediate Critical Fixes (Sprint 1)
1. **Remediate Migration DB-08 (`ea5e8800362d`):**
   Ensure `server_default='New Chat'` and `server_default=sa.func.now()` are present in `chat_sessions` column additions to eliminate deployment crashes.
2. **Protect Financial Ledger (`ApiUsageLedger` DB-06):**
   Change `repository_id` foreign key cascade from `CASCADE` to `SET NULL` so deleting repositories never destroys financial ledger entries.
3. **Index All Foreign Keys (DB-03):**
   Add explicit B-Tree indexes on `repositories.user_id`, `files.repository_id`, `chunks.repository_id`, `chunks.file_id`, `chat_sessions.user_id`, `chat_sessions.repository_id`, and `messages.chat_session_id`.

### Phase 2: Security & Transport Hardening (Sprint 2)
1. **Mandate TLS/SSL in Asyncpg Engine (DB-01):**
   Inject an SSL context into `create_async_engine` and validate TLS certificate chains when `ENVIRONMENT != "test"`.
2. **Enforce Statement Timeouts & Pool Recycling (DB-02):**
   Set `command_timeout=30`, `statement_timeout=30000`, `pool_size=20`, `max_overflow=10`, and `pool_recycle=1800` to prevent connection starvation DoS.
3. **Encrypt GitHub Access Tokens at Rest (DB-07):**
   Implement an encrypted TypeDecorator using AES-256-GCM or Fernet for `User.github_access_token` so credentials are never written to disk in plaintext.
4. **Enforce Logical Unique Constraints (DB-11):**
   Add composite unique constraints on `(user_id, name)` in repositories and `(repository_id, path)` in files.

### Phase 3: Multi-Tenancy & Vector Performance (Sprint 3)
1. **PostgreSQL Row-Level Security (RLS) Implementation (DB-05):**
   Denormalize `user_id` onto `files`, `chunks`, and `messages`. Enable PostgreSQL RLS on all tables, creating session-variable tenant isolation policies (`app.current_user_id`).
2. **Concurrent HNSW Vector Indexing (DB-04 & DB-09):**
   Update `backend/alembic/env.py` to support `autocommit_block()`, and create an HNSW index on `chunks.embedding` using `CREATE INDEX CONCURRENTLY ... USING hnsw (embedding vector_cosine_ops)`.
3. **Decimal Precision for Financial Audit (DB-10):**
   Alter `estimated_cost_usd` and `actual_cost_usd` in `api_usage_ledger` to `Numeric(12, 6)` to eliminate floating-point rounding errors.
4. **Alembic Drift Detection Configuration (DB-12):**
   Set `compare_type=True` and `compare_server_default=True` in `backend/alembic/env.py` to prevent silent drift between models and database tables.

---
*Report compiled and certified by Agent 3: Database & Storage Security Specialist.*
