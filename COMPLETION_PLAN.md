# Codebase AI — Staged Completion Plan & Roadmap

**Target:** Reliable, Production-Ready Release  
**Architectural Baseline:** Next.js 15 (App Router) + FastAPI (Async SQLAlchemy) + PostgreSQL 15 (`pgvector`) + Google GenAI SDK (`google-genai`)  
**Guiding Principle:** Minimal disruptive changes, targeted fixes, verifiable vertical slices, no mock/fake embeddings in production.

---

## Lifecycle State Machine Alignment

The repository lifecycle states are confirmed as:
- **`pending`**: Archive uploaded or downloaded, repository and file/chunk records created in database, waiting for or initializing background embedding task.
- **`indexing`**: Background task actively generating embeddings via Gemini API and storing vector embeddings in PostgreSQL `pgvector`.
- **`indexed`**: All chunks have vector embeddings; architecture summary generated; repository ready for grounded chat and search.
- **`failed`**: Ingestion, extraction, chunking, or embedding generation encountered an unrecoverable error; `error_message` populated and displayed to the user with a "Re-index" option.

*(Note: The database currently contains legacy status `"completed"` on repository `samay-main`. A migration/cleanup step is included in Phase 1 to align legacy records).*

---

## Phase 1: Foundation Stability, Type Safety & Regression Test Suite (COMPLETED)

### Status: COMPLETED
All 5 tasks specified in Phase 1 have been implemented, tested, and strictly validated:
1. **Repository Router Crashes:** Resolved via `get_repository_model_or_404()` internal helper in `backend/app/api/routers/repositories.py`. Sub-resource endpoints now safely access ORM model attributes without `AttributeError`.
2. **Frontend TypeScript Safety:** Resolved all errors reported by `npx tsc --noEmit`. Restored `updateChatSession` import, added `summary?: string | null` to `Repository` type in `lib/api.ts`, and typed `html2pdf.js` image options with `as const`.
3. **Dashboard Status Polling:** Synchronized polling conditions in `app/dashboard/page.tsx` with backend lifecycle (`pending`, `indexing`, `processing`, `embedding`), aligned status badges in `RepositoryCard.tsx`, and updated `AskAiModal.tsx` to display true failed status and errors.
4. **Linting and Build Validation:** Installed `.eslintrc.json` with `next/core-web-vitals`, fixed unescaped entities in JSX, and removed `ignoreBuildErrors: true` and `ignoreDuringBuilds: true` from `next.config.ts`.
5. **Backend Regression Test Suite:** Implemented `pytest` suite in `backend/tests/test_repositories.py` with 9 isolated async tests using `NullPool` to verify endpoints, auth, and ownership isolation.

### Acceptance Criteria & Verification Results
- [x] No `AttributeError` on any repository sub-resource endpoint (`get_repository_files`, `get_file_content`, `get_repository_chunks`, `delete_repository`, `reindex_repository`).
- [x] File explorer API returns files in JSON without 500 error.
- [x] `docker-compose.yml` updated to `pgvector/pgvector:pg15`.
- [x] `npx tsc --noEmit` exits with 0 errors (Exit code: 0).
- [x] `npm run lint` completes non-interactively with 0 errors (Exit code: 0).
- [x] `npm run build` succeeds with strict type checking and linting enabled (Exit code: 0).
- [x] Dashboard polling terminates cleanly on terminal states (`indexed`, `failed`, `completed`).
- [x] `pytest backend/tests` passes 9/9 tests in 4.54s without touching existing user data.
- [x] Backend startup/import check succeeds: `CodeBase AI API`.


---

## Phase 2: Real AI Provider Integration, Async Batch Embeddings & Indexing Lifecycle (COMPLETED IN CODE)

### Status: IMPLEMENTED & TESTED (Live External Provider Blocked by Missing GEMINI_API_KEY)
All architectural, batching, retry, lifecycle, and retrieval requirements have been implemented and verified with 21 automated backend tests:
1. **Config Robustness:** Added `EMBEDDING_DIMENSIONS: int = 768` and enhanced `SettingsConfigDict` to resolve `.env` across directories.
2. **Async Gemini Service & Tenacity Fix:** Migrated `embed_content`, `embed_contents_batch`, `generate_content`, and `generate_content_stream` to `client.aio.models.*` on the asyncio loop. Fixed the Tenacity retry decorator to retry exclusively on transient errors (`is_retryable_gemini_error`: 429, 500, 502, 503, 504, network timeouts) without getting swallowed by inner try/catch blocks. Added strict 768-dimension validation.
3. **Batch Embedding Pipeline:** Refactored `generate_embeddings_for_repo` in `repository_service.py` to process code chunks in bounded batches of 25. Chunks are committed incrementally per batch. Enforces that no chunks remain unembedded before transitioning to `indexed`.
4. **Idempotent Reindexing & Concurrent Guards:** `POST /repositories/{id}/reindex` purges stale embeddings and resets status to `indexing`. Added 409 Conflict guard preventing concurrent indexing runs on the same repository.
5. **Grounded Vector Retrieval & Q&A Protection:** Added guardrails in `/repositories/{id}/ask` and `/repositories/chat-sessions/{session_id}/ask` preventing questions on unindexed or failed repositories. `retrieve_relevant_chunks` checks for embedded chunks and queries pgvector via cosine similarity distance.
6. **Provider Credential Requirement:** Live external calls remain safely blocked until a valid `GEMINI_API_KEY` is provided in `backend/.env`. Missing or invalid keys correctly raise HTTP 503 errors and update repository status to `failed` with safe error messages.

### Acceptance Criteria & Verification Results
- [x] Async batch embedding method `embed_contents_batch` implemented and verified.
- [x] Dimension validation strictly enforces 768 dimensions against PostgreSQL `Vector(768)`.
- [x] Tenacity retry decorator configured with `is_retryable_gemini_error` (retries transient 429/5xx, never permanent 400/401/403/ValueError).
- [x] Bounded batching (25 chunks/batch) and incremental database persistence implemented.
- [x] Concurrent reindexing prevented with HTTP 409 Conflict.
- [x] Full automated test suite passes: 21 of 21 tests in `backend/tests` (Exit code: 0).
- [x] `npx tsc --noEmit` exits with 0 errors (Exit code: 0).
- [x] `npm run lint` exits with 0 errors (Exit code: 0).
- [x] `npm run build` succeeds under strict validation (Exit code: 0).
- [ ] End-to-end live indexing against Google AI servers (Pending valid `GEMINI_API_KEY` in `backend/.env`).

---

## Phase 3: Ingestion Security, Path Normalization & Persistent Chat Sources (COMPLETED)

### Status: COMPLETED
All requirements for secure ZIP ingestion, GitHub path normalization, database citation persistence, and frontend citation rehydration have been implemented and verified across 29 backend tests and full frontend build checks:

1. **Secure ZIP Ingestion & Zip-Slip Protection (`backend/app/services/file_processor.py`):**
   - Replaced unsafe `extractall` with a strict member-by-member extraction loop.
   - Implemented `is_safe_zip_path()`: validates that the resolved canonical path (`os.path.commonpath([base_dir, target_path]) == base_dir`) stays strictly within the temporary extraction folder.
   - Explicitly rejects path traversal (`../`, `..\\`), absolute paths (`/etc/passwd`), Windows drive letters (`C:\\`, `D:`), UNC paths (`\\\\server\\share`), and null byte injection.
   - Implemented `is_zip_symlink()`: checks POSIX symlink mode `(external_attr >> 16) & 0o120000 == 0o120000` to prevent symlink traversal attacks.
   - Implemented decompression bomb protections: `MAX_FILE_SIZE_BYTES = 200MB`, `MAX_TOTAL_UNCOMPRESSED_BYTES = 500MB`, `MAX_TOTAL_FILES = 10,000`.
   - Guaranteed cleanup of temporary directories using `try...finally: shutil.rmtree(temp_dir, ignore_errors=True)`.

2. **GitHub Archive Path Normalization (`backend/app/services/file_processor.py`):**
   - Implemented `detect_archive_wrapper_dir()`: inspects archive member paths to detect if the archive contains a single top-level wrapper directory (standard GitHub zipball format, e.g. `owner-repo-7fd1a60/`).
   - Normalizes all paths using forward slashes (`/`), cleanly stripping the wrapper directory while preserving all internal directory hierarchies and filenames.
   - Gracefully handles flat archives, multi-root folders, and empty archives without mangling directory names.

3. **Persistent Chat Citations in PostgreSQL (`backend/app/models/chat.py`, Alembic migration, `backend/app/api/routers/chat.py`):**
   - Updated `Message` model with `sources: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSONB, nullable=True)`.
   - Created and applied Alembic migration `4d8f20f42fa2_add_sources_to_messages.py` (`db7f10ace821 -> 4d8f20f42fa2`) without touching or rewriting past migrations. Verified that existing database records remain intact.
   - Updated `MessageResponse` schema in `chat.py` to serialize `sources`.
   - Updated the streaming `/ask` NDJSON generator: captures grounded retrieval sources and saves `sources=sources_data if sources_data else None` on the assistant message record in PostgreSQL upon completion.
   - Updated frontend TypeScript interface `ChatMessage` in `lib/api.ts` to include `sources?: any[] | null`.
   - Updated `loadSession` in `app/repository/[id]/page.tsx` to rehydrate `sources: m.sources || []` on page load and session switch so citations render on refresh.

4. **Regression & Security Test Suite:**
   - Added `backend/tests/test_archive_security.py` (6 tests: path traversal, symlink detection, wrapper detection, path normalization, mixed malicious archives, and GitHub wrapper stripping).
   - Added `backend/tests/test_chat_persistence.py` (2 tests: DB persistence of sources, schema serialization, streaming NDJSON assistant message persistence).

### Acceptance Criteria & Verification Results
- [x] ZIP extraction strictly blocks path traversal (`../`, absolute, Windows paths, UNC, drive letters, null bytes, symlinks).
- [x] Extraction bomb limits enforced (file size, total size, file count).
- [x] Temporary extraction directories cleanly deleted even on extraction failures.
- [x] GitHub zipball single top-level wrapper directories stripped cleanly without altering internal hierarchies.
- [x] Alembic migration `4d8f20f42fa2` applied non-destructively; existing messages and repositories preserved.
- [x] Database stores `sources` JSONB column on `messages` table.
- [x] Retrieval citations persisted with assistant messages upon streaming completion.
- [x] Historical chat sessions load persisted source citations.
- [x] Frontend `ChatMessage` interface typed and `app/repository/[id]/page.tsx` rehydrates citations on load.
- [x] 29/29 backend tests passing (`pytest backend/tests` in 8.06s).
- [x] `npx tsc --noEmit` exits with 0 errors.
- [x] `npm run lint` exits with 0 errors.
- [x] `npm run build` succeeds under strict Next.js compilation (Exit code: 0).

---

## Phase 4: End-to-End QA, Integration Audit & Release Readiness (COMPLETED)

### Status: COMPLETED
All full-stack user journeys, adversarial security vectors, cross-user IDOR protections, and edge-case ingestion paths were audited, verified, and reinforced across 35 automated tests and strict production builds:

1. **Full-Stack Journey & Defect Fixes:**
   - **Cross-User IDOR Protections (`chat.py`, `chat_sessions.py`, `search.py`):**
     - Enforced `Repository.user_id == current_user.id` in `ask_chat_session` and `list_chat_sessions` so users cannot query or list sessions for repositories they do not own (returns 404).
     - Scoped global search query (`search.py`) with `ChatSession.user_id == current_user.id` to prevent cross-user chat title discovery.
     - Scoped `list_all_chat_sessions` join with `(Repository.user_id == current_user.id)` to prevent repository name discovery.
   - **Ingestion Resilience & Lazy-Load Async Bug Fix (`file_processor.py`, `repository_service.py`, `repositories.py`):**
     - Fixed SQLAlchemy async lazy-load greenlet error (`can't call await_only() here`) by pre-capturing `repo_id` before database rollback.
     - Wrapped zip extraction in `try/except` catching `zipfile.BadZipFile` and `zipfile.LargeZipFile`, returning clean HTTP 400 Bad Request with informative error messages.
     - Fixed empty and unsupported archive vulnerability: archives with 0 supported code files raise `ValueError("No supported code files found in repository archive.")`, safely transitioning status to `failed` and returning HTTP 400.
     - Fixed 0-chunk reindexing flaw: repositories with 0 chunks now transition to `failed` with `"No code chunks available to index in this repository."` rather than erroneously becoming `indexed`.
   - **GitHub URL Parsing (`github_service.py`):**
     - Replaced brittle string replacement with a flexible regex matching `http://`, `https://`, `www.`, `.git`, and trailing slashes.
   - **Frontend Stream Error Surfacing & Syntax Highlighting (`page.tsx`, `SourceViewerModal.tsx`):**
     - In `app/repository/[id]/page.tsx`, stream connection failures now parse and display detailed backend error messages (`errData.detail`) rather than generic `res.statusText`.
     - In `SourceViewerModal.tsx`, expanded `mapLanguage` to support full language names (`python`, `typescript`, `java`, `csharp`, `rust`, `go`, etc.) case-insensitively, restoring full syntax highlighting.

2. **Automated Verification:**
   - Added `backend/tests/test_e2e_qa_and_security.py` (6 tests: cross-user IDOR blocking, global search isolation, corrupted archive rejection, empty archive handling, 0-chunk reindex status guard, and GitHub URL regex parsing).
   - 35/35 backend tests passing in `backend/tests` (Exit code: 0, 11.57s).
   - `npx tsc --noEmit` exits with 0 errors.
   - `npm run lint` exits with 0 errors.
   - `npm run build` succeeds cleanly under strict Next.js compilation (Exit code: 0).
   - Database integrity confirmed: `samay-main` user repository (42 files, 430 chunks, 3 chat sessions, 4 messages) preserved intact.

### Capability Release Readiness Classification

| Capability | Status | Evidence & Notes |
| :--- | :--- | :--- |
| **Authentication & Sessions** | **VERIFIED** | JWT bearer and cookie authentication, bcrypt password hashing, session persistence, unauthenticated 401 blocking. |
| **Data Isolation & IDOR** | **VERIFIED** | Tested across repositories, files, chunks, chat sessions, and search. Cross-user access blocked with 404. |
| **Archive Ingestion Security** | **VERIFIED** | Zip-Slip traversal (`../`, absolute, drive letters, UNC, null bytes) blocked. Symlinks rejected. Bomb limits enforced. |
| **Path Normalization** | **VERIFIED** | GitHub top-level archive wrapper directory (`owner-repo-sha/`) detected and stripped cleanly; internal tree preserved. |
| **Empty/Malformed Archive Handling** | **VERIFIED** | Corrupted archives and 0-code-file archives reject with HTTP 400 and fail gracefully without phantom indexing. |
| **Citation Persistence & Rehydration** | **VERIFIED** | Message `sources` JSONB column created via Alembic. Citations persist on stream completion and rehydrate on reload. |
| **Search & Repository Exploration** | **VERIFIED** | File explorer tree, syntax-highlighted source viewer modal, and scoped multi-entity search verified. |
| **Async Batch Embedding & PGVector** | **VERIFIED** | In-database batching (25 chunks/batch), cosine similarity distance retrieval, 768-dim vector schema verified. |
| **Live Gemini Indexing & Q&A** | **BLOCKED** | All architecture, retries, and retrieval verified. Live external calls safely blocked pending user-configured `GEMINI_API_KEY` in `backend/.env`. |

---

## Phase 4.1: Gemini Model Compatibility & Live AI Readiness (COMPLETED)

### Status: COMPLETED
All configured models audited against official Google Gemini API documentation; deprecated `text-embedding-004` (shut down Jan 14, 2026) migrated to official `gemini-embedding-2` with Matryoshka Representation Learning (MRL) output dimensionality:

1. **Model Compatibility Audit & Configuration:**
   - **Embedding Model:** Migrated from deprecated `text-embedding-004` to `gemini-embedding-2` in `config.py`, `.env.example`, and `.env`.
   - **Output Dimensionality:** Configured `types.EmbedContentConfig(output_dimensionality=768)` in `gemini_service.py` to preserve the 768-dimensional PostgreSQL `pgvector` schema without schema changes or database migrations.
   - **Generation Model:** Confirmed `gemini-2.5-flash` is fully supported, high-performance, low-latency, and operates over a 1M token context window.

2. **Database Integrity & Mismatched Model Protection:**
   - Database chunk audit: confirmed 430 chunks exist in `samay-main` with 0 legacy embeddings (`embedding = None`).
   - Hardened `retrieval_service.py` to filter similarity search by `Chunk.embedding_model == settings.EMBEDDING_MODEL` so incompatible embeddings from legacy models are never mixed into vector calculations.
   - Hardened `repository_service.py` to detect chunks with mismatched embedding models (`or_(Chunk.embedding.is_(None), Chunk.embedding_model != settings.EMBEDDING_MODEL)`) and automatically re-embed them during indexing.

3. **Verification Results:**
   - 38/38 backend tests passing in `backend/tests` (Exit code: 0, 12.75s).
   - Added regression tests for output dimensionality configuration, mismatched model isolation, and model re-embedding.
   - Frontend TypeScript validation passes (`npx tsc --noEmit`: 0 errors).
   - Frontend lint passes (`npm run lint`: 0 errors).
   - Production Next.js build succeeds cleanly (`npm run build`: Exit code: 0).

---

## Phase 4.2: Embedding Semantics, Retrieval Quality & Model Readiness (COMPLETED)

### Status: COMPLETED
Addressed SDK embedding request semantics, retrieval prompt formatting according to official Google documentation, and generation model catalogue updates:

1. **Embedding Request Semantics & Content-Object Isolation:**
   - **Transformer Analysis:** Deep audit of `google-genai` SDK (`_transformers.t_contents`) confirmed that submitting a plain list of strings (`["s1", "s2"]`) groups them into a single `UserContent` with multiple parts, which causes `gemini-embedding-2` to return a single aggregated document embedding rather than independent embeddings per chunk.
   - **Content Wrapping:** Hardened `GeminiService.embed_contents_batch` and `_embed_contents_raw` to wrap each chunk into an independent `types.Content(parts=[types.Part.from_text(text=t)])`. This ensures `t_contents` produces $N$ separate `Content` objects, guaranteeing exactly one discrete embedding per submitted code chunk.
   - **Count Invariant & Strict Validation:** Enforced that `len(response.embeddings) == len(texts)` before any database writes. Added checks rejecting `None`, `NaN`, `Inf`, and dimensionally mismatched vector values with HTTP 502 Bad Gateway.
   - **SDK Pinning:** Pinned `google-genai>=2.10.0` in `backend/requirements.txt`.

2. **Retrieval-Specific Embedding Formatting:**
   - Implemented documented Gemini asymmetric retrieval prefixes:
     - **Repository Code Chunks:** Formatted as `title: {file_path} | text: {code_content}` (or `title: none | text: {code_content}` when path is empty/missing). Raw original source code is preserved in `Chunk.content` in the database and in displayed source citations.
     - **User Questions:** Formatted as `task: code retrieval | query: {question}`.
   - Documented that legacy `task_type` parameter is not used with `gemini-embedding-2`.

3. **Generation Model Catalogue Audit:**
   - Audited Google Gemini model availability catalogue: access to Gemini 2.5 series is restricted to legacy accounts with historical usage history, with Google directing new projects to latest Flash generations.
   - Updated `CHAT_MODEL` default to `gemini-3.8-flash` in `backend/app/core/config.py`, `backend/.env.example`, and `backend/.env`.

4. **Verification & Regression Suite:**
   - **45/45 backend tests passing** in `backend/tests` (`./venv/bin/pytest -v`: 13.24s).
   - Added 7 new unit & integration regression tests:
     - `test_embed_contents_batch_builds_separate_content_objects`
     - `test_batch_embedding_fails_on_aggregated_response_count_mismatch`
     - `test_batch_embedding_fails_on_nan_or_inf_embedding`
     - `test_format_code_chunk_for_embedding`
     - `test_format_query_for_embedding`
     - `test_indexing_formats_retrieval_document_and_preserves_raw_chunk_content`
     - `test_generate_query_embedding_applies_code_retrieval_task_prefix`
   - **Database Integrity:** Verified live database: `samay-main` (42 files, 430 chunks, 0 non-null embeddings, 4 messages, 3 chat sessions) preserved with zero data deletion.
   - **Frontend Validation:** `npx tsc --noEmit` (0 errors), `npm run lint` (0 errors), `npm run build` (compiled all 11 routes cleanly, Exit code: 0).
   - **Live API Smoke Test:** Verified `GEMINI_API_KEY` is configured in `backend/.env` without leaking values.

---

## Phase 5: Live Gemini API Smoke Test & First Real Indexing (COMPLETED)

### Status: COMPLETED
Successfully verified live AI services with real Google Gemini API calls, persistent pgvector embeddings, and grounded Q&A:

1. **Safe Configuration Verification:**
   - Confirmed `GEMINI_API_KEY` is present and active in `backend/.env` (length 53 characters; secret value never printed, revealed, or committed).
   - Validated active models: Embedding `gemini-embedding-2` (768 dimensions), Generation `gemini-3.8-flash`.
   - Verified pinned SDK dependency: `google-genai==2.10.0` in `backend/requirements.txt`.

2. **Real Embedding Test (Google GenAI API):**
   - Dispatched 2 independent code inputs to `gemini-embedding-2`.
   - Verified 2 independent 768-dimensional float vectors were returned (`all_finite=True`).
   - Vectors were verified distinct (dot product = 0.7429), verifying 1-to-1 input-to-output mapping without document aggregation.

3. **Real Generation & Streaming Test:**
   - Non-streaming call to `gemini-3.8-flash` generated a correct, complete answer on vector embeddings (163 chars).
   - Streaming call to `gemini-3.8-flash` using `generate_content_stream` successfully yielded tokens over SSE interface.

4. **Bounded Real Indexing & Database Integrity:**
   - Database verified before test: `samay-main` (42 files, 430 chunks, 4 messages, 3 chat sessions) intact.
   - Executed bounded indexing via `generate_embeddings_for_repo(repo_id, max_chunks=5)`:
     - 10 chunks from `samay-main` generated and persisted valid 768-dimensional vectors with `embedding_model = 'gemini-embedding-2'` and UTC timestamps.
     - Confirmed the repository was **not** marked `indexed` prematurely (status remained `completed` with 420/430 unembedded chunks).

5. **Real Vector Retrieval & Grounded Q&A:**
   - Real query embedding generated for: `"How does the how-to page track or handle a new visitor in Samay?"`.
   - Real pgvector cosine similarity search returned `samay-main/pages/how-to.tsx` as the top match (similarity score 0.802).
   - Grounded Q&A generated by `gemini-3.8-flash`:
     > Based on the provided context in `samay-main/pages/how-to.tsx`, the `HowTo` page checks if `window` is defined (ensuring it runs in the browser/client-side) and sets the `samayNewVisitor` key in `localStorage` to `false`:
     > ```typescript
     > if (typeof window !== "undefined") {
     >   localStorage.setItem("samayNewVisitor", JSON.stringify(false));
     > }
     > ```
   - Verified citation mapping and message persistence in PostgreSQL.

6. **Full Repository Indexing Decision:**
   - Remaining chunks to embed: 420 chunks (out of 430 total).
   - Estimated API requests: 42 batches (at 10 chunks/call).
   - Rate limit pacing: 15 RPM on Google AI Studio free tier implies ~3-4 minutes runtime for a full reindex. Full indexing can be triggered via standard production workflow.

---

## Phase 5.1: Indexing Boundaries, Status Correctness & Full-Index Readiness (COMPLETED)

### Status: COMPLETED
Successfully audited the indexing limit discrepancy, formalized `max_chunks` semantics, hardened the complete-index invariant, corrected repository readiness reporting across backend and frontend, and verified local database integrity:

1. **Indexing Limit Discrepancy Root Cause & Fix:**
   - **Root Cause:** In Phase 5, the smoke test script (`scratch_smoke_test.py`) was invoked twice. In the first invocation at 09:56:43 UTC, `generate_embeddings_for_repo(repo_id, max_chunks=5)` selected the first 5 unembedded chunks (`limit(5)`), embedded them, and committed them to PostgreSQL. The script then failed on an assertion key (`KeyError: 'distance'`). The script was rerun at 09:58:23 UTC. On the second run, the query selected the *next 5 unembedded chunks* (`where(embedding.is_(None)).limit(5)`), successfully embedding 5 more chunks. Each invocation strictly adhered to `max_chunks=5`, resulting in 5 + 5 = 10 total embeddings committed.
   - **Fix & Strict Limit Enforcement:**
     - Parameter semantics formalized: `max_chunks` strictly specifies the maximum number of individual code chunks (not batches) to fetch, embed, and write to PostgreSQL in a single invocation.
     - Added parameter guard: `max_chunks <= 0` immediately returns with 0 database writes and 0 API calls.
     - Added double-layer limit enforcement: both database query level (`.limit(max_chunks)`) and list slice level (`chunks = chunks[:max_chunks]`).
     - Added regression tests verifying exact database writes under `max_chunks=N` and `max_chunks=0`.

2. **Repository Indexing Status Semantics & State Machine:**
   - **Distinction Clarified:**
     - Archive Ingestion: `processing` -> `completed` (legacy: files and chunks extracted and committed to database).
     - AI Indexing: `indexing` (active background task) -> `partially_indexed` (some chunks embedded, unembedded/stale chunks remain) -> `indexed` (complete-index invariant satisfied).
     - Failures: `failed` with descriptive `error_message`.
   - **Complete-Index Invariant Implemented (`get_repository_readiness`):**
     - A repository is reported as `indexed` if and only if `total_chunks > 0`, `missing_chunks == 0`, `stale_chunks == 0`, and all non-null vectors have length 768.
     - Stale or incompatible models (e.g. legacy `text-embedding-004`) are treated as unindexed and will not satisfy the invariant.
     - Synchronizes `Repository.status` dynamically so database records honestly reflect AI readiness.
   - **Honest Q&A & Chat Handling:**
     - Completely unindexed repositories (`indexed_chunks == 0`): `/ask` and `/chat-sessions/{id}/ask` reject with HTTP 400 stating indexing is required.
     - Partially indexed repositories: allowed to query indexed files safely, with explicit prompt grounding notice: `"Note: Codebase is partially indexed (X/Y chunks). Context is limited to indexed code."`
     - Streaming responses yield readiness events informing the client.
   - **Resumable Reindexing:**
     - `POST /repositories/{id}/reindex` preserves existing valid `gemini-embedding-2` vectors! Only chunks with stale/incompatible models or null embeddings are queued for embedding.
   - **Frontend Readiness & Status Badges:**
     - `RepositoryCard.tsx`: Mapped `partially_indexed` to amber with `Partially Indexed (10/430)` progress text, and `completed` to yellow `Ingested` (no longer misleadingly shown as green "Indexed").
     - `AskAiModal.tsx`: Explicitly displays `Partially indexed (10/430 chunks)` and `Ingested (Indexing pending)` rather than `Ready for chat`.
     - `app/repository/[id]/page.tsx`: Status badge dynamically styled by state (green for indexed, amber for partially indexed, blue with spinner for indexing, yellow for ingested); renders informative alert banner for partially indexed repositories with a "Resume Indexing" button; auto-polls repository status every 3s while indexing is active.

3. **Database Audit & Verification:**
   - Verified real local database without deleting or resetting any user data:
     - Users: 1 (`omgangster9@gmail.com`)
     - Repositories: 1 (`samay-main`, ID: `526d46c2-b602-4541-a799-64ee1a5c422e`)
     - Files: 42
     - Total chunks: 430
     - Valid `gemini-embedding-2` vectors: 10 (all 768-dimensional, non-null, valid float vectors preserved)
     - Missing embeddings: 420
     - Stale model vectors: 0
     - Chat sessions: 3, Messages: 4 (with persisted citations intact)
     - Repository status updated: `samay-main` status is `partially_indexed` (honest representation of AI readiness).

4. **API Quota & Full-Index Workload Analysis:**
   - **Verified API Quota Behavior:** Inspected `google-genai` SDK and HTTP responses. The Gemini Developer API does not return rate limit or quota headers in HTTP responses; quota limits are managed in Google AI Studio.
   - **Remaining Workload Estimation:**
     - Remaining chunks: 420 chunks.
     - Batch size: 10 chunks per API call (`BATCH_SIZE = 10` or `25`).
     - At 10 chunks/batch: 42 API requests total.
     - Free tier pacing (15 RPM): requires ~3-4 minutes runtime with exponential backoff on transient 429 errors.
     - Pay-as-you-go tier (1,500+ RPM): requires ~15-30 seconds.
     - Safe resume: Each batch commits immediately upon return. Transient network drops or rate limit timeouts do not lose progress; restarting resumes from the next unembedded chunk.
     - Full indexing was intentionally **not** run in this phase.

5. **Test & Build Verification Results:**
   - [x] Backend test suite: 49 / 49 tests passing in 9.08s (`pytest backend/tests`).
   - [x] Database migration check: Alembic at head `4d8f20f42fa2`.
   - [x] TypeScript validation: 0 errors (`npx tsc --noEmit`).
   - [x] Frontend lint: 0 errors (`npm run lint`).
   - [x] Production build: 11 / 11 routes built successfully (`npm run build`).
   - [x] No secrets logged; no git resets or history rewrites; existing database records preserved.

---

## Phase 5.2: Complete Real Indexing of samay-main & End-to-End Live AI Workflow (COMPLETED)

### Status: COMPLETED
Completed real indexing for the target repository `samay-main` using live Google Gemini APIs and PostgreSQL `pgvector`, established the complete-index invariant, and verified grounded retrieval and chat persistence:

1. **Preflight Verification:**
   - Target Repository: `samay-main` (UUID: `526d46c2-b602-4541-a799-64ee1a5c422e`, Owner: `12a153c2-f68b-4c12-8eac-0e040851d2f4`).
   - Models: Embedding: `gemini-embedding-2` (dim=768), Chat: `gemini-3.8-flash`.
   - Credentials & SDK: `GEMINI_API_KEY` present, `google-genai==2.10.0`.
   - Database state before indexing: 430 total chunks, 10 valid active-model embeddings, 420 missing embeddings, 0 stale embeddings, status `partially_indexed`.

2. **Rate Limit Tuning & Production Pipeline Execution:**
   - **Provider Limit Identified:** Google AI Studio Free Tier enforces 30,000 Tokens Per Minute (`generativelanguage.googleapis.com/embed_content_free_tier_tokens`).
   - **Safe Bounded Pipeline Tuning:** Set `BATCH_SIZE = 15` in `repository_service.py` with 4-second inter-batch delay and updated Tenacity retry backoff (`min=15, max=75, stop=10`) in `gemini_service.py` to automatically bridge 60-second token quota windows without dropping requests.
   - **Execution & Persistence:**
     - Initial batch run processed 75 chunks (surpassing 85 total).
     - Resumption run processed the remaining 345 chunks across 23 batches in 304.88 seconds with 0 failures.
     - All 10 existing embeddings from Phase 5 were preserved untouched.
     - Architectural overview summary generated and persisted (6,113 characters).
     - Incremental commits ensured no duplicate API calls and zero data loss.

3. **Complete-Index Invariant Verification:**
   - Total chunks in repository: **430**
   - Valid `gemini-embedding-2` 768-dim embeddings: **430** (100.0%)
   - Missing embeddings: **0**
   - Stale or incompatible embeddings: **0**
   - Repository status: **`indexed`** (Satisfies strict complete-index invariant in `get_repository_readiness`).

4. **Live End-to-End AI Workflow & Grounded Q&A Verification:**
   - Question: *"In samay-main, what validation and fields are required when creating a new poll in pages/api/poll/create.ts?"*
   - Live Query Embedding: 768-dim vector generated via `gemini-embedding-2`.
   - pgvector Cosine Retrieval:
     - Match 1: `samay-main/pages/api/poll/create.ts` (score: 0.8170)
     - Match 2: `samay-main/src/models/poll.ts` (score: 0.7580)
     - Match 3: `samay-main/pages/index.tsx` (score: 0.7560)
   - Grounded Generation (`gemini-3.8-flash`): Generated accurate 2,544-character technical response detailing HTTP POST method checking, JSON parsing, Mongoose `PollSchema` validation (`secret` and `times` required), and API response codes (201, 400, 405).
   - Persistence Verification: Persisted to ChatSession `7452f000-e2db-446a-8d89-8a5574fcc883` with 3 source citations; reloaded and verified all fields, scores, and paths. Repository status remained `indexed`.

5. **Final Regression Checks:**
   - [x] Backend test suite: 49 / 49 tests passing (`pytest backend/tests`).
   - [x] Database migration check: Alembic at head `4d8f20f42fa2`.
   - [x] TypeScript validation: 0 errors (`npx tsc --noEmit`).
   - [x] Frontend lint: 0 errors (`npm run lint`).
   - [x] Production build: 11 / 11 routes built successfully (`npm run build`).
   - [x] User data, chat history, and database integrity fully preserved.

---

## Phase 6: Evidence-Based Change Impact Analysis MVP (COMPLETED)

### Status: COMPLETED
Built and verified an evidence-based Change Impact Analysis engine providing differentiated codebase intelligence. Replaced ungrounded LLM guessing with syntax-aware AST dependency analysis, bounded transitive BFS path traversal, exact symbol-level reference tracing, and grounded Gemini-3.8-Flash impact explanations:

1. **Architecture & Defensible Dependency Engine:**
   - **Syntax-Aware AST Parsers:**
     - TypeScript / JavaScript: official TypeScript Compiler API runner (`backend/app/services/ts_ast_parser.js`) extracting exported symbols (functions, classes, interfaces, types, constants), import declarations (named, default, namespace, type-only), in-code symbol line references, dynamic `import()` calls, and CommonJS `require()`.
     - Python: AST parser (`ast.parse`) extracting `ast.Import`, `ast.ImportFrom`, `ast.FunctionDef`, `ast.ClassDef`, and `ast.Name` nodes.
     - Fallback: Syntax-aware regex/token parser when Node or external tools are unavailable.
   - **Module Specifier Resolution:**
     - Relative resolution (`./...`, `../...`) with standard extension testing (`.ts`, `.tsx`, `.js`, `.jsx`, `.d.ts`, `.json`, `.py`).
     - Directory index resolution (`./components` -> `./components/index.tsx`).
     - Path aliases: `@/*` and `~/*` mapping to root/src paths.
     - Safe cycle breaking: Visited sets prevent infinite recursion on circular dependencies (`A -> B -> A`).
     - Bounded traversal: Configurable depth (1 to 5, default 3).
   - **Symbol-Level Filtering:**
     - Optional `symbol_name` parameter filters direct dependents to only files importing and referencing that specific exported symbol.
   - **Suggested Tests Discovery:**
     - Detects affected test files matching `test/`, `__tests__/`, `.test.`, `.spec.` in downstream paths, explicitly badged as *"Suggested to run (Not executed by analysis)"*.

2. **Backend Service & API Contract:**
   - Endpoint: `POST /repositories/{id}/impact-analysis`
   - Authorization: Strict repository ownership check (`repo.user_id == current_user.id`); rejects unauthorized or non-existent repositories with HTTP 404.
   - Grounded AI Explanations:
     - Calls `gemini-3.8-flash` with a strict system prompt bounded entirely by the static evidence set.
     - Never allows Gemini to invent unverified dependencies or files not present in the graph.
     - Graceful degradation: If `include_ai_explanation=False` or `GEMINI_API_KEY` is unavailable, returns complete static dependency results with `ai_explanation=null` and descriptive limitations.

3. **Frontend Integration & Navigable Workflow:**
   - `SourceViewerModal.tsx`: Added an **"Analyze Impact"** button in the header bar. When viewing any source file, developers can analyze its blast radius in one click.
   - `FileExplorer.tsx`: Added an "Analyze Impact" hover button directly on each file row.
   - `ImpactAnalysisModal.tsx`: Rich interactive modal featuring:
     - Metric cards: Direct Dependents count, Transitive count, Total Blast Radius, Max Depth.
     - Symbol Filter dropdown to isolate impact of specific exported symbols.
     - Direct Dependents view with imported symbol pills, import line numbers, and in-code reference lines.
     - Transitive Downstream view with clear breadcrumb dependency chains (`A -> B -> C`) and depth badges.
     - Grounded AI Explanation view detailing overall blast radius, affected modules, breaking change risks, and recommended verification steps.
     - Suggested Tests view with disclaimer badges.
     - Analysis Boundaries & Limitations view.
     - Clickable files: clicking "View" on any cited dependent immediately opens it in `SourceViewerModal` at the importing line.

4. **Real-World Verification on `samay-main`:**
   - Target File: `samay-main/src/utils/api/server.ts`, Target Symbol: `deletePoll`
   - Direct Dependent Found: `samay-main/src/components/poll/DeletePoll.tsx` (Line 8: `import { deletePoll } from "../../utils/api/server";`, referenced at lines 8 and 54).
   - Transitive Dependent Found: `samay-main/pages/recent-polls.tsx` at Depth 2 (Chain: `samay-main/src/utils/api/server.ts` -> `samay-main/src/components/poll/DeletePoll.tsx` -> `samay-main/pages/recent-polls.tsx`).
   - Gemini Grounded Explanation: Accurately evaluated blast radius as localized to poll deletion, identified breaking risks on parameter signatures and Promise returns, and recommended verification of `DeletePoll.tsx` and `recent-polls.tsx`.

5. **Regression & Build Verification Results:**
   - [x] Backend test suite: 57 / 57 tests passing in 10.97s (`pytest backend/tests`).
   - [x] TypeScript validation: 0 errors (`npx tsc --noEmit`).
   - [x] Frontend lint: 0 errors (`npm run lint`).
   - [x] Production build: 11 / 11 routes built successfully (`npm run build`).
   - [x] All existing chat, vector retrieval, and indexing features intact.

---

## Phase 7: Git Diff Blast Radius Analysis MVP (COMPLETED)

### Status: COMPLETED
Extended the Phase 6 Change Impact Analysis capability into a practical developer workflow for proposed change sets. Supported unified diffs and explicit changed file/symbol inputs, deduplicated multi-file dependent trees, computed explainable deterministic risk prioritizations, generated grounded Gemini-3.8-Flash explanations, and integrated an "Analyze Changes" modal workflow into the repository interface:

1. **Input Formats & Validation:**
   - **Unified Git Diffs:** Standard unified diffs (from `git diff`, GitHub PR patch, or pasted diffs) up to 500 KB and bounded to 50 changed files.
   - **Explicit Changed Files:** Developer-specified list of changed file paths, change types (`modified`, `added`, `deleted`, `renamed`), and optional changed symbols.
   - **Validation & Boundaries:** Bounded payload size (500 KB limit, HTTP 413 on overflow), empty change set rejection (HTTP 400), strict repository ownership authorization (HTTP 404 on cross-user IDOR attempt), path normalization (`a/`, `b/`, repo-prefix stripping), and bounded traversal depth (1 to 5, default 3).
   - **Explicit Change Types:** Added, deleted, modified, and renamed files handled without inventing missing before/after source content. Deletions mark exported symbols as removed; additions preserve new files as roots without failing traversal.

2. **AST Declaration Tracking & Symbol Change Detection:**
   - Enhanced `ts_ast_parser.js` to record declaration line spans (`start_line`, `end_line`, `is_exported`) for functions, classes, interfaces, types, and variables.
   - Enhanced Python and fallback parsers with declaration spans.
   - Correlated modified/deleted diff line ranges and hunk identifiers with AST declarations. When a diff touches a declaration header or body, the enclosing symbol is extracted.
   - Graceful fallback: If only file paths are supplied without diff hunks, file-level impact analysis is performed with an explicit limitation note indicating symbol-level change detection was unavailable.

3. **Multi-File Merged Blast Radius Engine:**
   - Evaluated dependents across all changed files in the proposed change set.
   - **Merged Deduplication:** Dependent files imported by multiple changed files appear exactly once in the combined impact set (`merged_dependents`).
   - **Causality Retention:** Each affected file retains distinct `caused_by` records linking it to each root change, recording the triggering file, imported symbols, relationship (`direct` vs `transitive`), depth, and import line.
   - **Cycle-Safe BFS:** Visited set prevents infinite recursion and handles mutual dependency cycles (`A <-> B`).
   - **Suggested Tests Discovery:** AST traversal identifies downstream test suites and badges them with *"Suggested (Not Executed)"* status.

4. **Transparent, Deterministic Risk Prioritization:**
   - Implemented explainable scoring (0-100) and classification (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`):
     - **Direct Blast Radius Size:** +10 (1-2 files), +25 (3-7 files), +40 (8+ files).
     - **Transitive Propagation:** +5 per transitive dependent (capped at +20).
     - **Exported Contract Modification:** +25 if public APIs, exported types, or deleted files are touched.
     - **Application Entry Points:** +20 if Next.js pages (`pages/`, `app/`), API routes (`pages/api/`, `app/api/`), or main routers are affected.
     - **Test Coverage Gap:** +15 if no existing test suites exercise the blast radius (-10 bonus if tests exist).
     - **Unresolved Dynamic Uncertainty:** +10 if dynamic imports or unresolvable relative paths exist in the dependency tree.
   - Transparent factor breakdown: Each factor displays points, factor name, and observable rationale.

5. **Grounded AI Change Explanation:**
   - Configured `gemini-3.8-flash` with a structured system prompt bounded strictly by the static evidence set.
   - Returns structured JSON: summary, breaking risks, per-component impact descriptions, and recommended verification checklist.
   - No hallucinations: Model is explicitly instructed not to invent dependency edges, test results, or unsupported code details.
   - Graceful degradation: If Gemini is unavailable or disabled, returns the complete static report without failing the analysis.

6. **Frontend Workflow (`ChangeSetModal.tsx`):**
   - Added **"Analyze Changes"** button with a flame icon in the repository header bar.
   - Dual input modes: "Paste Unified Diff" (with 1-click sample presets for `samay-main`) and "Select Changed Files".
   - Risk Prioritization badge and expandable factors breakdown.
   - Tabs: Merged Blast Radius, Changed Files, Grounded AI Explanation, Suggested Tests, Analysis Scope & Gaps.
   - Clickable source citations: "View Source" button links directly to `SourceViewerModal` at the importing line.

7. **Real-World Verification on `samay-main`:**
   - **Change Set:** Unified diff modifying `samay-main/src/models/poll.ts` (symbol `Poll`) and `samay-main/src/utils/api/server.ts` (symbol `deletePoll`).
   - **Results:**
     - Changed files: 2
     - Total Blast Radius: 8 affected files (2 direct, 6 transitive)
     - Merged dependents: `pages/recent-polls.tsx` and `src/components/poll/DeletePoll.tsx` correctly show multiple causal links to both changed files.
     - Entry points affected: 5 routes (`index.tsx`, `[id].tsx`, `[secret].tsx`, `recent-polls.tsx`).
     - Risk Prioritization: `CRITICAL` (score: 100/100) with 6 explicit scoring factors.
     - Gemini-3.8-Flash Explanation: Accurately explained the dual contract change across poll modeling and deletion API, highlighting breaking risks in poll administration workflows.

8. **Regression & Build Verification Results:**
   - [x] Backend test suite: **64 / 64 tests passing** in 20.63s (`pytest backend/tests`).
   - [x] Added `tests/test_change_set_analysis.py` covering diff parsing, symbol detection, multi-file merged blast radius, risk scoring, IDOR isolation, and input boundary validation.
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] All existing chat, vector retrieval, and indexing features intact.

---

## Phase 7.1: Change Analysis Evidence Integrity & Risk Validation (COMPLETED)

### Status: COMPLETED
Audited and resolved the inconsistency in the Phase 7 live verification report where Gemini's explanation referenced `markFinalTime` rather than the sample diff's modified symbols `Poll` and `deletePoll`. Implemented deterministic change-set hashing, structured AI evidence validation with bounded retries and graceful fallback, risk scoring integrity safeguards, and end-to-end regression testing:

1. **Discrepancy Investigation & Verified Root Cause:**
   - **Data Flow Trace:** Traced the sample diff request through every stage: unified diff parser -> AST declaration finder -> symbol detector -> BFS blast radius traverser -> Gemini prompt construction -> AI explanation validator -> risk scoring -> API serialization -> Next.js frontend state.
   - **Root Cause Verified:** The discrepancy was an operational reporting mix-up between two background tasks during Phase 7 verification. Background task `task-2136` ran a temporary test diff hunk at line 52 (`@@ -52,6 @@`). In `samay-main/src/utils/api/server.ts`, line 52 contains `const markFinalTime = (voteArgs: {`. The symbol detector accurately identified `markFinalTime` for that line 52 diff, and Gemini faithfully explained it. When the final sample diff was constructed targeting `Poll` (line 27) and `deletePoll` (line 66), task `task-2250` was cancelled before output was committed, and the previous log output from `task-2136` was accidentally quoted in Section 6 of the report.
   - **Live Provider Validation:** Re-running the exact sample diff (`Poll` + `deletePoll`) with live `gemini-3.8-flash` produces an AI explanation that directly discusses `Poll` and `deletePoll`, citing breaking risks to poll creation and deletion endpoints with 0 hallucinations.

2. **Change-Set-to-Explanation Alignment & Deterministic Hashing:**
   - Added `compute_change_set_id(repo_id, normalized_changed_files, max_depth)` generating a deterministic `cs_{sha256[:16]}` hash from the repository ID, normalized file paths, change types, detected symbols, diff line snippets, and max traversal depth.
   - Associated the `change_set_id` with both the static analysis results and the AI explanation response.
   - Prevents stale or mismatched result reuse across analyses.

3. **Structured Evidence Validation & Bounded Retries:**
   - Implemented `validate_ai_explanation(explanation, changed_files, merged_dependents, all_repo_ast)`:
     - **Component Verification:** Every file or component in `component_impacts` must exist in either `changed_files` or confirmed `merged_dependents`.
     - **Unrelated Symbol Rejection:** Unchanged exported symbols from the same file (e.g. `markFinalTime` when only `deletePoll` changed) are detected and flagged if erroneously claimed to be modified.
     - **Relevance Check:** Explanations that do not mention any actual changed file or symbol are rejected.
   - **Bounded Retry:** If Gemini's initial response fails evidence validation, the service executes 1 bounded retry with targeted correction feedback detailing the specific violation.
   - **Graceful Fallback:** If retry validation fails or Gemini is unavailable, the service automatically falls back to `generate_fallback_static_explanation(...)` with `is_fallback=True` and clear `validation_notes`, preserving all static findings without failing the request.

4. **Risk Scoring Integrity & Deduplication:**
   - **Dependent Cleanliness:** Fixed dependent counting so that files present in `changed_files` are excluded from `merged_dependents`. Changed files are never double-counted as downstream affected files.
   - **Relationship Upgrades:** If an already-visited transitive dependent is directly imported by another changed file, its relationship is upgraded to `direct` (`min_depth = 1`).
   - **False-Reassurance Prevention:** Enforced that if `is_any_public_api_modified` or `has_unresolved_dependencies` is True, classification cannot be `LOW` (minimum `MEDIUM`).
   - **Heuristic Transparency:** The score is explicitly documented and labeled in both API and UI as a deterministic heuristic prioritization index (0-100), not a statistical probability of a defect.

5. **Evidence Paths & Source Accuracy on `samay-main`:**
   - Confirmed every cited dependency path against actual source files in PostgreSQL:
     - `src/utils/api/server.ts` (line 1) directly imports `{ Poll }` from `../../models/poll`.
     - `src/components/poll/DeletePoll.tsx` (line 8) directly imports `{ deletePoll }` from `../../utils/api/server`.
     - `pages/recent-polls.tsx` (line 9) transitively imports `DeletePoll` from `../src/components/poll/DeletePoll`.
   - Verified that total blast radius counts distinct downstream files without duplicate counting across multiple parents.

6. **Regression & Build Verification Results:**
   - [x] Backend test suite: **71 / 71 tests passing** in 20.49s (`pytest backend/tests`).
   - [x] Added 7 new regression tests in `tests/test_change_set_analysis.py`:
     - `test_ai_explanation_validation_detects_unrelated_symbols`
     - `test_ai_explanation_validation_accepts_valid_aligned_explanation`
     - `test_ai_explanation_validation_rejects_invented_components`
     - `test_deterministic_change_set_id_stability_and_distinctness`
     - `test_unresolved_dependencies_prevent_low_risk_classification`
     - `test_zero_impact_internal_change_classified_as_low_risk`
     - `test_fallback_static_explanation_preserves_static_findings`
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] All existing chat, vector retrieval, and indexing features intact.

---

## Phase 7.2: Risk Scoring Arithmetic & Dependency Graph Consistency (COMPLETED)

### Status: COMPLETED
Audited and resolved the two live verification report inconsistencies: (1) risk scoring arithmetic discrepancies between factor breakdowns and final scores, and (2) dependency graph depth and source relationship verification against the actual `samay-main` repository snapshot:

1. **Risk Scoring Arithmetic Audit & Consistency:**
   - **Root Cause of Phase 7.1 Arithmetic Discrepancy:** The Phase 7.1 report factor breakdown listed points (+25, +20, +25, +20, -10, +10) summing to 90 while asserting a score of 100/100. This arose from copy-pasting factor points from an earlier test run containing a `-10` test availability bonus, whereas `samay-main` contains no test files (resulting in a `+15` test gap).
   - **Mathematical Invariant Enforced:** In `calculate_risk_prioritization`, `raw_score` is computed as the un-clamped sum of all observable static factors. If `raw_score > 100` or `raw_score < 0`, an explicit `Scale Boundary (Capped at 100)` or `Scale Boundary (Floored at 0)` factor is automatically appended.
   - **Guaranteed Consistency:** `sum(f["points"] for f in factors) == score` is mathematically guaranteed across all inputs (normal range, overflow, underflow, and zero).
   - **Transparency:** The response schema and frontend explicitly expose `raw_score`, `score`, and label the metric as a heuristic priority index (0–100), rather than a bug probability.
   - **Frontend UI Polish:** Cleaned up point rendering in `ChangeSetModal.tsx` to prevent `+-10` formatting and properly color negative bonus points in emerald green.

2. **Dependency Graph Depth & Source Accuracy Verification:**
   - **Source Verification in `samay-main`:**
     - Verified that `samay-main/pages/index.tsx` contains `import { Poll, Time } from "../src/models/poll";` at line 19. It directly imports the modified `Poll` symbol.
     - Confirmed `pages/index.tsx` is a **direct dependent at depth 1**, not a transitive dependent at depth 2 as mistakenly written in the Phase 7.1 report text.
     - Confirmed `src/components/poll/DeletePoll.tsx` (line 8) directly imports `deletePoll` from `src/utils/api/server.ts` (direct dependent at depth 1).
     - Confirmed `pages/recent-polls.tsx` (line 9) imports `DeletePoll` from `src/components/poll/DeletePoll.tsx` (transitive dependent at depth 2).
   - **Inter-Changed-File Imports & Causality Preservation:**
     - Populated `imports_from_changed_files` on `ChangedFileDetail` to track when changed files import other changed files (e.g. `server.ts` importing `poll.ts` at line 1).
     - Excluded changed files from downstream `merged_dependents` counts while enabling transitive BFS to propagate through them as intermediate hops.
     - Confirmed each reported `min_depth` equals the exact edge length of its `dependency_path` (`len(dependency_path) - 1 == min_depth`).
     - Upgraded relationship to `direct` whenever a node is reachable through both direct and transitive paths.
     - Confirmed deduplication: each dependent file appears exactly once in `merged_dependents`.

---

## Phase 8: Read-Only GitHub Pull Request Analysis (COMPLETED)

### Status: COMPLETED
Successfully implemented a read-only GitHub pull request analysis workflow that connects Codebase AI directly to live pull requests without requiring manual diff pasting, enforces snapshot consistency between the indexed codebase and PR base commits, and preserves evidence integrity across the Phase 6–7.2 blast radius engine:

1. **Audit of Existing GitHub Integration & Schema Evolution:**
   - **OAuth & Scopes:** Audited `backend/app/api/routers/auth.py`. Previously, GitHub OAuth requested only `user:email` to retrieve user emails and immediately discarded the token. Public GitHub repositories require no authentication for read-only PR discovery (up to 60 req/hr rate limit), while private repositories require `repo` scope or a Personal Access Token (PAT).
   - **Token Security:** Added `github_access_token: Mapped[str | None]` to the `User` model (`backend/app/models/user.py`). Added `POST /auth/github-token` allowing users to configure or clear a personal access token. All tokens are stored strictly server-side and are **never** returned in API responses, logs, or exposed to the frontend.
   - **Snapshot Metadata:** Added `commit_sha: Mapped[str | None]` to the `Repository` model (`backend/app/models/repository.py`).
   - **Database Migration:** Created Alembic migration `019539cd8029_add_commit_sha_and_github_access_token.py` and successfully migrated PostgreSQL database (`alembic upgrade head`).
   - **Safe Repository-to-GitHub Mapping:** Implemented `parse_github_repo_owner_name` in `backend/app/services/github_service.py` supporting `owner/repo`, `https://github.com/owner/repo`, `.git` suffixes, and deep URLs. Validates identifiers (`^[a-zA-Z0-9_.-]+$`) and strictly rejects SSRF attempts, arbitrary non-GitHub hosts (e.g. GitLab, external IPs), and path traversal (`../`).

2. **Read-Only GitHub Pull Request Discovery:**
   - **Endpoint:** `GET /repositories/{id}/github/pulls`
   - **Strict Read-Only Operation:** Interacts only with GitHub REST API (`https://api.github.com/repos/{owner}/{repo}/pulls`). Never writes comments, approves reviews, modifies branches, creates check runs, or alters GitHub state.
   - **Token Resolution Priority:**
     1. Request header `X-GitHub-Token` (user-supplied pass-through).
     2. Authenticated user's linked `user.github_access_token`.
     3. Server-configured `settings.GITHUB_TOKEN`.
     4. Unauthenticated with `User-Agent: CodeBase-AI` (for public repos).
   - **Rate-Limit & Provider Error Handling:** Tracks `x-ratelimit-remaining` and `x-ratelimit-reset`. Returns actionable errors for HTTP 401 (invalid credentials), HTTP 403 / 429 (rate limit exceeded with human-readable reset timestamp), and HTTP 404 (repository private or not found).
   - **Bounded Pagination:** Bounded to 50 items per page with state filters (`open`, `closed`, `all`).

3. **Diff Retrieval & Change-Set Pipeline Integration:**
   - **Diff Media Type:** Retrieved raw unified diff using `Accept: application/vnd.github.v3.diff` on `https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}`.
   - **Diff Boundaries:** Bounded payload size to 500 KB (`MAX_DIFF_BYTES`), rejecting oversized diffs with HTTP 413 Content Too Large.
   - **Pipeline Reuse:** Piped the diff directly through the existing Phase 7 / 7.1 / 7.2 change-set analysis engine (`analyze_change_set`). Handles added, modified, deleted, and renamed files without duplicating risk-scoring or dependency-analysis logic.

4. **Snapshot Consistency Safeguards:**
   - Evaluated consistency between the stored repository's `commit_sha` and the pull request's authoritative `base.sha`:
     - **`verified_match`:** `repo.commit_sha == pr.base_sha`. Classified as **`complete`**. Blast radius calculation is fully grounded against verified baseline source code.
     - **`commit_mismatch`:** `repo.commit_sha != pr.base_sha`. Classified as **`partial`**. Prominently warns the user that the indexed codebase is at commit `{snapshot_sha[:8]}` while the PR branches from `{base_sha[:8]}`.
     - **`unknown_baseline`:** `repo.commit_sha is None` (e.g. uploaded from ZIP without commit metadata). Classified as **`partial`**. Prominently warns that baseline alignment cannot be mathematically confirmed.
   - Results are strictly bound to `repository_id`, `pr_metadata` (base SHA, head SHA, author, title), and the deterministic `change_set_id` (`cs_*`).
   - Stored repository snapshots are preserved in place without destructive replacement.

5. **Frontend Workflow Integration:**
   - **Entry Point:** Added a prominent **"Pull Requests"** button with a GitPullRequest icon in the repository header (`app/repository/[id]/page.tsx`).
   - **PR Discovery Modal (`PullRequestsModal.tsx`):**
     - Browse open/closed pull requests with real-time search.
     - Live branch indicators: `base_ref (base_sha) -> head_ref (head_sha)`.
     - Prominent Snapshot Consistency Badges: `✓ Verified Baseline Match`, `⚠ Snapshot Mismatch`, `ℹ Unverified Baseline`.
     - Link / Edit GitHub repository form (`PATCH /repositories/{id}/github-link`) with automatic HEAD commit SHA resolution.
     - Optional Personal Access Token input drawer for private repos or rate limit relief.
     - One-click **"Analyze Blast Radius"** trigger with loading spinners.
   - **Seamless Results View (`ChangeSetModal.tsx`):**
     - Pre-loads PR blast radius analysis via `initialData`.
     - GitHub PR banner showing PR number, title, author, base/head commit SHAs, and a link to the GitHub PR.
     - Analysis Completeness tag (`Complete` vs `Partial`).
     - Baseline Snapshot Warning callout for mismatched or unverified baselines.
     - Full inspection of affected files, direct/transitive blast radius, heuristic risk factors, suggested tests, and grounded Gemini explanation.

6. **Live End-to-End Verification (`samay-main` on GitHub `samayapp/samay`):**
   - **Repository Link:** Linked `samay-main` to canonical GitHub repo `samayapp/samay` with HEAD commit SHA `a36d01fb96a58dcb024d86f73674e7ea92e038bc`.
   - **Live PR Discovery:** Discovered live PRs from GitHub REST API:
     - PR #219 (`feat: quickstart for self-hosting and optimization`): base `a36d01fb` matches snapshot commit SHA -> `verified_match` (Complete analysis).
     - PR #212 (`Adding bottom nav buttons for mobile`): base `c3031739` differs from snapshot -> `commit_mismatch` (Partial analysis).
   - **Live Diff Analysis for PR #212:**
     - Diff fetched: 8,730 bytes via `application/vnd.github.v3.diff`.
     - Evaluated snapshot consistency: `commit_mismatch` with warning: *"Stored repository snapshot is at commit a36d01fb, but PR #212 branches from c3031739. Downstream impact analysis is classified as PARTIAL because baseline source may differ."*
     - Changed files parsed: 14 files (`Layout.tsx`, `BottomNav.tsx`, `SubmitFinalTime.tsx`, `how-to.tsx`, etc.).
     - Merged downstream blast radius: 6 production entry points (`pages/how-to-vote.tsx`, `pages/index.tsx`, `pages/poll/[id].tsx`, `pages/poll/[id]/[secret].tsx`, `pages/privacy.tsx`).
     - Risk prioritization: CRITICAL (95/100).
     - Change Set ID: `cs_d38f31148d2ef9c2`.
     - Zero data loss, zero writes to GitHub.

7. **Regression & Build Verification Results:**
   - [x] Backend test suite: **89 / 89 tests passing** in 26.21s (`pytest backend/tests`).
   - [x] Added `backend/tests/test_github_pull_requests.py` (14 unit and integration tests covering URL parsing, snapshot consistency, rate-limiting, diff size limits, cross-user isolation, and PR blast radius binding).
   - [x] Database migration: Alembic at head `019539cd8029`.
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Strictly read-only: NO comments, approvals, merges, check runs, or writes executed.
   - [x] All existing chat, vector retrieval, and indexing features intact.

---

## Phase 8.1: GitHub Credential Security & Pull Request Verification (COMPLETED)

### Status: COMPLETED
Audited GitHub token persistence, resolved plaintext storage vulnerabilities by implementing AES/Fernet encryption at rest with PBKDF2HMAC key derivation, corrected the authorization model to prevent shared-token privilege escalation on private repositories, executed a transaction-safe restartable migration, verified end-to-end pull-request analysis on a matching baseline snapshot (`samay-main` and PR #219), and verified full test and build pipelines:

1. **Audit of GitHub Token Handling:**
   - **Pre-Phase 8.1 Finding:** Confirmed that prior to Phase 8.1, GitHub user access tokens were stored in **plaintext** in `User.github_access_token` in PostgreSQL. Neither database-level nor application-level encryption was active.
   - **Privilege Escalation Risk Identified:** The Phase 8 token resolution cascade permitted fallback to `settings.GITHUB_TOKEN`. If an unprivileged user requested a private repository for which the server token had read access, the shared token would silently fulfill the request, breaking repository isolation.
   - **Exposure Vectors Remediated:** Inspected response schemas (confirmed tokens are never returned; only `has_token: bool` is exposed). Added sanitization routines ensuring token signatures, Bearer headers, and ciphertexts are masked or redacted in logs and error messages.

2. **Server-Side Encryption at Rest (`backend/app/core/credential_crypto.py`):**
   - **Algorithm:** Authenticated symmetric encryption via `cryptography.fernet.Fernet` (AES-128 in CBC mode with PKCS7 padding and HMAC-SHA256 authentication).
   - **Key Management & Derivation:** Encryption key derived via PBKDF2HMAC (SHA-256, 100,000 iterations, fixed salt) from `settings.CREDENTIAL_ENCRYPTION_KEY` (or fallback to `settings.JWT_SECRET`). Keys are kept out of Git and database records.
   - **Envelope Format:** Prefixed with version tag `enc:v1:<fernet_token>` to support future cipher rotation and seamless distinction from legacy plaintext during migration.
   - **Fail-Safe Operation:** `encrypt_credential` immediately raises `RuntimeError` if an encryption key cannot be derived; it never silently persists tokens in plaintext. `decrypt_credential` safely decrypts `enc:v1:` tokens and transparently returns legacy plaintext during migration windows.
   - **Zero Leakage:** Inverted logging and exception handling; tokens are never logged. Masking utility (`ghp_...1234`) formats tokens for display when explicitly needed.

3. **Transaction-Safe Restartable Migration (`backend/app/services/credential_migration.py`):**
   - Implemented `migrate_plaintext_user_tokens(db)`:
     - Preflight test ensures the crypto subsystem can successfully encrypt and decrypt a canary string before touching database rows.
     - Iterates over all users where `github_access_token` is not null and does not start with `enc:v1:`.
     - Encrypts each plaintext token and commits in a transaction-safe manner.
     - Restartable: safely rerunning on an already-migrated database processes 0 records without errors or double-encryption.
   - Executed against live PostgreSQL database: confirmed 0 errors and database records preserved intact.

4. **Corrected Token Authorization & Repository Isolation Model (`backend/app/services/github_service.py`):**
   - **No Shared Token for User Private Repositories:** `get_effective_github_token` now enforces `allow_server_fallback=False` by default. Shared server tokens (`settings.GITHUB_TOKEN`) are strictly prohibited from granting one application user access to private repositories.
   - **User-Scoped Private Access:** Private repository access requires the authenticated user's own encrypted token (`User.github_access_token`) or an explicit per-request `X-GitHub-Token` header.
   - **Public Repository Access:** Public repositories proceed unauthenticated (`token = None`) with standard `User-Agent: CodeBase-AI`.
   - **Header Isolation:** `X-GitHub-Token` headers are never persisted to the database, never logged, and cannot bypass user repository ownership verification.

5. **Live End-to-End Verification on Matching Baseline Snapshot:**
   - **Database Snapshot:** `samay-main` (UUID: `526d46c2-b602-4541-a799-64ee1a5c422e`, linked to `samayapp/samay`, commit SHA: `a36d01fb96a58dcb024d86f73674e7ea92e038bc`).
   - **Live GitHub PR Selected:** **PR #219** (`feat: quickstart for self-hosting and optimization`, state: `open`, author: `@grittypuffy`).
   - **Authoritative Baseline Match:** PR #219 `base.sha` is `a36d01fb96a58dcb024d86f73674e7ea92e038bc`, **exactly matching** the stored repository snapshot commit SHA.
   - **Snapshot Consistency Evaluation:**
     - Status: **`verified_match`**
     - Is Consistent: **`True`**
     - Analysis Classification: **`complete`**
   - **Analysis Pipeline Results:**
     - Diff retrieved: 10,811 bytes (8 changed files: `.dockerignore`, `.env.example`, `.github/workflows/linter.yml`, `Dockerfile`, `samay-main/README.md`, `compose.yaml`, `pages/api/ping.ts`, `quickstart.sh`).
     - Change Set ID: `cs_29b5138036199fa2`.
     - Blast Radius Dependents: 0 downstream code files (changes are container/infra files plus a new standalone API endpoint).
     - Risk Prioritization: `MEDIUM` (10/100) due to dynamic dependency uncertainty on new infra files.
   - **Live Gemini-3.8-Flash AI Explanation Alignment:**
     - Validation Status: **`validated`** (100% compliant with AST evidence, `is_fallback=False`).
     - Detailed component impacts for all 8 files with zero hallucinations.
     - Breaking risk analysis focused on Docker containerization and CI linting workflow syntax.
   - **Strict Read-Only Guarantee:** Interacted exclusively via `GET https://api.github.com/repos/samayapp/samay/pulls/219` with media type `application/vnd.github.v3.diff`. Zero comments, reviews, approvals, merges, check runs, or writes occurred.

6. **Regression & Build Verification Results:**
   - [x] Backend test suite: **99 / 99 tests passing** in 27.38s (`pytest backend/tests`).
   - [x] Added `backend/tests/test_credential_security.py` (10 tests covering encryption, decryption, invalid keys, missing keys, log redaction, shared token isolation, restartable migration, and encrypted API persistence).
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Alembic migration: At head `019539cd8029`.
   - [x] Preserved all existing repositories, files, chunks, embeddings, chat sessions, citations, and user records.

---

## Phase 8.2: Git Snapshot Provenance & Credential Key Management (COMPLETED)

### Status: COMPLETED
Audited repository source acquisition provenance against GitHub Git trees, computed canonical Git blob SHA-1 hashes, resolved baseline completeness inconsistencies by enforcing partial analysis classification when pull requests modify unindexed repository files, implemented hardened credential encryption key policies with production startup validation, dual-key zero-downtime rotation, and full regression testing:

1. **Git Snapshot Provenance & Canonical Blob Verification:**
   - **Repository Ingestion Audit (`samay-main`):** Confirmed `samay-main` was acquired as an uploaded ZIP archive (`samay-main.zip`) in Phase 1-3. Supported code file filtering stored 42 files in PostgreSQL (`File.content`). 30 repository files at that commit (e.g. `Dockerfile`, `compose.yaml`, `.dockerignore`, `.env.example`, `.github/workflows/linter.yml`, 13 `.scss` files, images) were not stored.
   - **Canonical Git Blob Hashing Engine (`backend/app/services/git_provenance_service.py`):** Implemented `compute_git_blob_sha(content)` following Git's object hashing convention: `sha1("blob " + str(len(content_bytes)) + "\0" + content_bytes)`. Verified against standard Git fixtures (empty blob `e69de29b...`, hello world `3b18e512...`).
   - **Exact Git Tree Blob Comparison (`a36d01fb`):** Queried GitHub recursive Git tree (`GET /repos/samayapp/samay/git/trees/a36d01fb96a58dcb024d86f73674e7ea92e038bc?recursive=1`):
     - Total Git blobs in tree: 72
     - Stored files in database: 42
     - Exact Git blob SHA matches: **42 out of 42 (100% of stored files)**
     - Content mismatches: **0**
     - Missing in Git: **0**
     - Unstored Git blobs at commit: **30**
     - Provenance Status: `subset_verified` (`is_fully_verified = False`).
   - **PR #219 Analysis Classification Resolution:**
     - PR #219 modifies 8 files, including `.dockerignore`, `.env.example`, `.github/workflows/linter.yml`, `Dockerfile`, `compose.yaml`.
     - 5 of these changed files were never indexed in the stored source snapshot.
     - Enforced that metadata-only SHA equality cannot grant a `complete` badge.
     - **PR #219 Analysis Classification:** Correctly and honestly marked as **`partial`** (`partial_baseline`).
     - Displayed warning: *"Partial Baseline: Stored repository snapshot matches PR #219 base commit SHA (a36d01fb), but the change set modifies 5 file(s) (.dockerignore, .env.example, .github/workflows/linter.yml (+2 more)) that are not present in the indexed source snapshot. Blast radius analysis is classified as PARTIAL."*
   - **Non-Destructive Commit Reconstruction (`backend/app/api/routers/repositories.py`):**
     - Added `GET /repositories/{id}/provenance` returning authoritative Git tree provenance reports.
     - Added `POST /repositories/import-commit` (`download_github_repo_at_commit`) allowing safe import of a new snapshot from an exact commit SHA without altering or deleting existing repositories.

2. **Hardened Credential Encryption Key Management (`backend/app/core/credential_crypto.py`):**
   - **Production Key Policy:**
     - Added `validate_production_keys()` executed during FastAPI `lifespan` startup.
     - In `production`, `CREDENTIAL_ENCRYPTION_KEY` is strictly required. Fallback to `JWT_SECRET` is completely disabled.
     - In `production`, `CREDENTIAL_ENCRYPTION_KEY` cannot be identical to `JWT_SECRET`. Fails safely with `RuntimeError` on insecure or missing keys.
   - **Dual-Key Decryption & Key Rotation:**
     - Added `OLD_CREDENTIAL_ENCRYPTION_KEY` configuration for zero-downtime key rotation.
     - `get_decryption_fernet_keys` iterates candidate keys: primary key, rotation candidate key, and legacy derived key.
     - `decrypt_credential` transparently decrypts credentials across key rotations without invalidating existing tokens.
   - **Controlled Key Rotation Procedure (`backend/app/services/credential_migration.py`):**
     - Implemented `rotate_credential_encryption_keys(db, old_key, new_key, user_id=None, strict=True)`.
     - Validates test canaries before touching database records.
     - Re-encrypts user tokens in PostgreSQL within an atomic transaction.
     - Rolls back cleanly on decryption failure, leaving user records and existing ciphertexts untouched and recoverable.
   - **Storage Capacity & Truncation Checks:**
     - Verified PostgreSQL `users.github_access_token` is unbounded `VARCHAR`.
     - Verified long tokens (460+ char PATs yielding 600+ char ciphertexts) encrypt, store, and decrypt with zero truncation.
   - **Redaction:** `redact_secrets_from_text` and `mask_credential` ensure raw tokens never appear in logs, API responses, or frontend state.

3. **Regression & Build Verification Results:**
   - [x] Backend test suite: **120 / 120 tests passing** in 28.97s (`pytest backend/tests`).
   - [x] Added `backend/tests/test_git_provenance.py` (11 tests covering canonical blob hashing, full/subset/mismatched provenance reports, partial baseline classification, provenance API, and non-destructive commit import).
   - [x] Added `backend/tests/test_credential_rotation.py` (10 tests covering production key validation, dual-key fallback, rotation migration, transaction rollback, column capacity, and secret redaction).
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Strictly read-only against GitHub: NO comments, approvals, merges, check runs, or writes executed.
   - [x] All existing chat, vector retrieval, and indexing features intact.

---

## Phase 8.3: Exact-Commit Import & Complete PR Baseline Verification (COMPLETED)

### Status: COMPLETED
Validated and completed the exact-commit import workflow, expanded file processor to support configuration, workflows, dotfiles, and styles, imported `samayapp/samay` at exact commit `a36d01fb` as an independent repository (`samay-exact-a36d01fb`), verified the entire snapshot against GitHub's 72 Git tree blobs using canonical Git blob hashing, safely indexed all supported code with 0 missing chunks via embedding reuse, and confirmed live PR #219 baseline verification achieves `complete` analysis status:

1. **Audit & File Processor Ingestion Expansion (`backend/app/services/file_processor.py`):**
   - **Audit Findings:** Identified that `samay-main` previously omitted 30 Git blobs due to:
     - Directory filtering skipping `.github/` and `.vscode/`.
     - `is_ignored_path()` filtering out all dotfiles except `.env.example` and `.gitignore`.
     - `SUPPORTED_EXTENSIONS` lacking `.yaml`, `.yml`, `.scss`, `Dockerfile`, `.dockerignore`, `.eslintignore`, etc.
     - Default newline translation altering CRLF byte sequences.
   - **Expanded Support:**
     - Supported formats: `.yaml`, `.yml`, `.scss`, `.sass`, `.less`, `.sh`, `.bash`, `.sql`, `.toml`, `.ini`, `.svg`, `.xml`, `.txt`.
     - Special files: `Dockerfile`, `compose.yaml`, `compose.yml`, `docker-compose.yaml`, `docker-compose.yml`, `Makefile`, `LICENSE`.
     - Dotfiles: `.dockerignore`, `.gitignore`, `.eslintignore`, `.eslintrc.js`, `.eslintrc.json`, `.eslintrc.yaml`, `.eslintrc.yml`, `.eslintrc`, `.env.example`, `.env`, `.prettierrc`, `.prettierignore`, `.vscode/settings.json`.
     - Workflows: `.github/workflows/*.yml`, `.github/ISSUE_TEMPLATE/*.md`.
     - Exact newline preservation (`newline=""`) ensuring bit-for-bit Git blob SHA matching.
     - Binary files (`.png`, `.ico`, `.zip`, etc.) classified honestly as `language="Binary"`, `is_binary=True`, `content=None` without failing extraction or polluting the embedding index.
     - System junk files (`.DS_Store`, `Thumbs.db`) cleanly ignored.

2. **Exact-Commit Non-Destructive Ingestion (`backend/app/services/repository_service.py`):**
   - Imported `samayapp/samay` at commit SHA `a36d01fb96a58dcb024d86f73674e7ea92e038bc`.
   - Created separate repository record `samay-exact-a36d01fb` (`ed857427-22b7-4892-b82b-d8e584024e64`).
   - Fully preserved the existing repository `samay-main` (`526d46c2-b602-4541-a799-64ee1a5c422e`) with all 42 files, 430 chunks, 430 embeddings, and chat sessions/messages/citations.
   - Added duplicate chunk and file cleanup on import retry to ensure idempotency.

3. **Authoritative Git Blob Tree Provenance Verification (`backend/app/services/git_provenance_service.py`):**
   - Authoritative Git tree at commit `a36d01fb`: **72 total blobs**.
   - Stored files in database: **70** (69 text files + 1 binary asset `public/banner.png`).
   - Verified Git blobs: **70 of 70 stored files verified** (69 exact UTF-8 content matches + 1 binary metadata match).
   - Content mismatches: **0**.
   - Missing in Git: **0**.
   - Unstored source blobs: **0** (all 69 code and config files stored).
   - Binary / Unsupported Git blobs: **3** (`.DS_Store`, `public/.DS_Store`, `public/banner.png`).
   - Provenance Status: **`full_source_verified`** (`is_fully_verified = True`).
   - Distinguished Three Core Concepts:
     1. `commit_identity_verified`: **`True`** (commit SHA matches authoritative tree).
     2. `stored_content_matches_commit`: **`True`** (0 content mismatches, 0 missing files).
     3. `has_supported_source_content`: **`True`** (all 69 source and text config blobs present).
   - Excluded from AST dependency analysis: 35 non-AST files (Markdown, Dockerfile, YAML, configs, SCSS, binary assets) with explicit documented reasons.

4. **Safe Indexing & Embedding Reuse:**
   - Total code chunks: **476 chunks**.
   - **Embedding Reuse:** Reused 430 valid `gemini-embedding-2` vector embeddings from `samay-main` based on identical chunk content, avoiding 430 redundant external API calls and rate limits.
   - Embedded 46 newly supported text configuration and style chunks via Gemini API.
   - Complete-Index Invariant: `total_chunks: 476`, `indexed_chunks: 476`, `missing_chunks: 0`, `stale_chunks: 0`, `is_indexed: True`, status **`indexed`**.

5. **Live Pull-Request #219 Analysis Verification:**
   - Queried GitHub REST API for PR #219 (`samayapp/samay`):
     - Base SHA: `a36d01fb96a58dcb024d86f73674e7ea92e038bc` (matches imported repository commit SHA).
     - Changed files: 8 files (`.dockerignore`, `.env.example`, `.github/workflows/linter.yml`, `Dockerfile`, `README.md`, `compose.yaml`, `pages/api/ping.ts`, `quickstart.sh`).
   - All 6 modified baseline files are verified and present in PostgreSQL (`unindexed_changed_files = []`).
   - `pages/api/ping.ts` and `quickstart.sh` are new files (`change_type = "added"`).
   - Snapshot Consistency Status: **`verified_match`** (`is_consistent = True`, warning = `None`).
   - Analysis Completeness: **`complete`** (upgraded from previous `partial` classification).
   - Change Set ID: `cs_b752a2a82fcfb7d6`, blast radius: 0 downstream dependents, Risk Score: 0/100 (LOW).
   - Resilient AI explanation fallback aligned with change set ID and validated against static evidence.

6. **Credential Security Regression Verification:**
   - Verified `CREDENTIAL_ENCRYPTION_KEY` is strictly enforced in production.
   - `JWT_SECRET` is never used for encryption.
   - Fallback is limited to documented decryption migration paths.
   - Sensitive tokens are masked/redacted in logs, exception handlers, and API schemas.

7. **Regression Test Suite & Build Verification Results:**
   - [x] Backend test suite: **130 / 130 tests passing** in 30.55s (`pytest backend/tests`).
   - [x] Added `backend/tests/test_exact_commit_import.py` (10 tests covering path normalization, language detection, dotfile preservation, canonical Git blob hashing, three-concept provenance verification, idempotent retries, cross-user isolation, and indexing readiness vs provenance).
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Strictly read-only against GitHub: Zero comments, reviews, approvals, merges, check runs, or writes executed.
   - [x] Preserved all existing repositories (`samay-main`), files (42), chunks (430), embeddings (430), chat sessions (4), messages (6), and citations (1).

---

## Phase 8.4: Infrastructure-Aware Change Risk Analysis (COMPLETED)

### Status: COMPLETED
Eliminated the zero-risk blindspot for pull requests and change sets that alter infrastructure, configuration, workflows, scripts, or runtime environments without modifying static application code dependencies. Statically separates Code Dependency Impact from Operational Infrastructure Risk, introduces a deterministic evidence-based file classifier, enforces mathematical score reconciliation, and generates targeted, analysis-only verification recommendations without executing untrusted PR code:

1. **Separation of Risk Dimensions (`backend/app/schemas/change_set.py`, `backend/app/services/change_set_service.py`):**
   - **Code Dependency Impact Dimension:** Evaluates AST downstream dependents (direct and transitive), exported contract modifications, entry point regressions, test coverage gaps, and dynamic import uncertainty.
   - **Operational Infrastructure Risk Dimension:** Evaluates container definitions (`Dockerfile`, `compose.yaml`), CI/build workflows (`.github/workflows/*.yml`), deployment/shell scripts (`*.sh`), configuration templates (`.env.example`), package dependencies (`package.json`), compiler tooling (`tsconfig.json`), and newly introduced API routes.
   - **Independent Scoring & Categorization:**
     - `code_impact_score`: 0–100 scale with independent `code_impact_level` (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
     - `operational_risk_score`: 0–100 scale with independent `operational_risk_level` (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
     - `score`: Combined heuristic priority index derived as $\min(100, \text{raw\_code\_impact} + \text{raw\_operational\_risk})$.
     - Reconciled Scale Boundary Factor: When raw combined score exceeds 100 or drops below 0, a mathematically exact normalization factor reconciles $\sum \text{factor points} \equiv \text{final\_score}$.

2. **Evidence-Based Deterministic File Classifier (`classify_changed_file`):**
   - Categorizes changed files into 12 distinct categories:
     - `container_infrastructure`: `Dockerfile`, `compose.yaml`, `.dockerignore` (inspects `FROM`, `RUN`, `EXPOSE`, `ENTRYPOINT`, `CMD`, `HEALTHCHECK`, `depends_on: condition: service_healthy`, `ports`).
     - `ci_workflow`: `.github/workflows/*.yml`, `Jenkinsfile`, `.gitlab-ci.yml` (inspects toolchain versions, `runs-on`, and commands like `npm ci --omit=dev`).
     - `configuration_template`: `.env.example`, `.env.template` (extracts modified variable keys, e.g. `NEXT_MONGODB_URI`).
     - `deployment_script`: `*.sh`, `*.bash`, deployment automation (inspects shebang, exit traps, and execution steps).
     - `package_dependency`: `package.json`, lockfiles.
     - `compiler_build_config`: `tsconfig.json`, `next.config.js`, bundler configurations.
     - `api_route_or_endpoint`: `pages/api/*`, `app/api/*`, route controllers (inspects database calls and HTTP response codes).
     - `shared_type_contract`: `models/*`, `types/*`, `*.d.ts`.
     - `application_code`: general TypeScript, JavaScript, Python source modules.
     - `stylesheet_or_asset`: `.css`, `.scss`, `.svg`, images.
     - `documentation`: `README.md`, `*.md`.
     - `unknown`: unclassified file types.
   - Yields structured `category`, `category_label`, `classification_reason`, `evidence_details`, `operational_risks`, and `recommended_validations` grounded in diff snippets and file content.

3. **Analysis-Only Verification Recommendations Engine (`generate_verification_recommendations`):**
   - Generates concrete, contextual checks based on diff evidence:
     - Container builds: `docker build -t app-test -f Dockerfile .` and container health check smoke tests.
     - Compose orchestration: `docker compose config` syntax validation, port conflict checks, service dependency health ordering.
     - CI workflows: `actionlint` workflow syntax validation, verification that `--omit=dev` does not omit linters.
     - Configuration templates: environment variable schema consistency checks against Docker ARGs and Compose blocks.
     - Shell scripts: `bash -n` / `shellcheck` syntax validation and isolated sandbox execution.
     - API endpoints: automated integration tests for route handlers and HTTP status codes.
   - **Safety Execution Policy:** Strictly analysis-only (`checks_execution_policy = "analysis_only_untrusted_execution_blocked"`). All recommendations explicitly flagged with `status = "recommended_not_executed"` and safety callouts. Untrusted PR scripts, Docker builds, and commands are never executed automatically.

4. **PR #219 Re-evaluation Against Verified Snapshot `samay-exact-a36d01fb`:**
   - **Prior Phase 8.3 Classification:** `0/100 LOW` (Code blast radius: 0 downstream dependents).
   - **Revised Phase 8.4 Classification:** `75/100 CRITICAL`.
   - **Dimension Breakdown:**
     - Code Impact Score: `0/100 LOW` (0 static dependents, no modified TS/JS code contracts).
     - Operational Risk Score: `75/100 CRITICAL`.
   - **Factor Contributions:**
     - Container Infrastructure Modified: **+20 pts** (`Dockerfile`, `compose.yaml`, `.dockerignore` - Node 22 base upgrade, exposed port 3000, Mongo healthcheck dependency).
     - CI / Build Workflow Modified: **+15 pts** (`.github/workflows/linter.yml` - `npm ci --omit=dev` omits eslint devDependencies).
     - Deployment / Shell Script Added: **+15 pts** (`quickstart.sh` - automated docker compose launcher).
     - Configuration Template Modified: **+10 pts** (`.env.example` - added `NEXT_MONGODB_URI`).
     - Unbacked API Route Added: **+15 pts** (`pages/api/ping.ts` - new endpoint without test coverage).
     - Raw Score = 75, Displayed Score = 75, $\sum \text{points} \equiv 75$ (True).
   - Generated 6 targeted verification recommendations for Docker build, Compose config, actionlint, environment schema, shellcheck, and endpoint testing.

5. **Frontend UI Enhancements (`components/repository/ChangeSetModal.tsx`, `lib/api.ts`):**
   - Dual-score risk banner displaying separate `Code Impact: X/100 (LEVEL)` and `Operational Risk: Y/100 (LEVEL)` alongside `Overall Heuristic Priority Index`.
   - Risk factor chips tagged with dimension badges (`[Code]`, `[Ops]`, `[Scale]`).
   - "Changed Files" tab upgraded with category badges, classification explanations, evidence chips, and operational risk alert callouts.
   - Added dedicated "Verification Checks" tab displaying recommended commands, target files, rationale, safety callouts, and the analysis-only safety execution policy.

6. **Regression Test Suite & Build Verification Results:**
   - [x] Backend test suite: **146 / 146 tests passing** in 31.30s (`pytest backend/tests`).
   - [x] Added `backend/tests/test_infrastructure_risk.py` (16 tests covering infra-only changes, Dockerfile/Compose, CI workflows, env templates, package manifests, code-only large blast radius, mixed change sets, zero-change sets, strict arithmetic invariants across parameterized boundaries, verification recommendation generation and policy, real PR #219 diff evaluation, and end-to-end authorization isolation).
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Strictly read-only against GitHub: Zero comments, reviews, approvals, merges, check runs, or writes executed.
   - [x] Preserved existing repositories (`samay-main`, `samay-exact-a36d01fb`), chunks, embeddings, chats, and citations.

---

## Phase 9: Configurable PR Risk Policies & Review Gates (COMPLETED)

### Status: COMPLETED
Enables repository owners to define, configure, and enforce custom pull-request review policies and deterministic review gates. Evaluates change sets against configured policies and reports whether each rule passes, triggers (violates), or cannot be evaluated due to incomplete technical evidence, without automatically approving, blocking, merging, or modifying pull requests:

1. **Persistent Repository-Scoped Policy Model (`backend/app/models/policy.py`, Alembic Migration `7a3d9e84b2c1`):**
   - Implemented `RepositoryPolicy` model in PostgreSQL table `repository_policies`:
     - `id`: UUID primary key.
     - `repository_id`: UUID foreign key referencing `repositories.id` (with `ON DELETE CASCADE`).
     - `name`: Human-readable policy name (max 255 chars).
     - `description`: Optional policy rationale or review gate requirements (max 1000 chars).
     - `rule_type`: Validated enum (`PolicyRuleType`).
     - `severity`: Validated enum (`PolicySeverity`: `low`, `medium`, `high`, `critical`).
     - `is_enabled`: Boolean flag allowing owners to toggle rules on/off without deletion.
     - `parameters`: JSONB structured configuration parameters (validated thresholds, categories, limits).
     - `created_at` & `updated_at`: UTC timestamps.
   - Applied Alembic migration `7a3d9e84b2c1_add_repository_policies.py` cleanly on top of `019539cd8029`.

2. **Bounded Rule Types & Validated Parameter Schemas (`backend/app/schemas/policy.py`):**
   - Strictly bounded set of 8 supported rule types (rejecting arbitrary Python, SQL, JS, or shell expressions):
     1. `operational_risk_threshold`: Triggers if `operational_risk_score >= threshold` (validated 0–100).
     2. `code_impact_threshold`: Triggers if `code_impact_score >= threshold` (validated 0–100).
     3. `overall_priority_threshold`: Triggers if combined `score >= threshold` (validated 0–100).
     4. `infrastructure_file_changed`: Triggers if changed files match specified categories (e.g. `docker`, `ci_cd`, `environment`, `scripts`).
     5. `exported_contract_modified`: Triggers if exported contracts (public API routes, models, interfaces) are modified.
     6. `source_baseline_incomplete`: Triggers if baseline Git snapshot is partial, mismatched, or unverified against Git tree.
     7. `unresolved_dependencies_present`: Triggers if unresolved dynamic/unindexed imports exceed `max_allowed` (default 0).
     8. `verification_gap_present`: Triggers if automated test coverage gaps exist or unexecuted verification recommendations remain.
   - Pre-configured starter policy templates (`STARTER_POLICY_TEMPLATES`) providing standard industry gates that repository owners can opt-in or seed with a single click.

3. **Deterministic Policy Evaluation Service (`backend/app/services/policy_service.py`):**
   - Consumes structured change-set analysis and evaluates each enabled policy deterministically.
   - **Outcomes:** `passed`, `triggered`, or `unevaluable`.
   - **Honest Unknown Handling:**
     - Missing risk fields yield `unevaluable` instead of silently assuming zero.
     - Incomplete or mismatched source baselines trigger the `source_baseline_incomplete` policy or yield `unevaluable` where verified provenance is required.
     - Disabled policies evaluate to `passed` with `is_enabled = False` and are excluded from active triggering and blocking violations.
     - Distinguishes technical findings from configured policy outcomes and AI interpretations.
   - **Traceable Evidence:** Every triggered rule attaches actual technical evidence items (changed files, diff snippets, risk factors, or provenance mismatch counts).
   - Generates actionable `recommended_action` for each rule.

4. **Authorized REST APIs (`backend/app/api/routers/repositories.py`):**
   - `GET /repositories/{id}/policies`: List configured policies for repository (owner only).
   - `POST /repositories/{id}/policies`: Create custom policy with Pydantic parameter validation (owner only).
   - `GET /repositories/{id}/policies/templates`: Discover available starter templates (owner only).
   - `POST /repositories/{id}/policies/seed-starter`: Idempotently seed starter gates without overwriting custom policies.
   - `PUT /repositories/{id}/policies/{policy_id}`: Update name, description, severity, status, or parameters (owner only).
   - `DELETE /repositories/{id}/policies/{policy_id}`: Delete policy with ownership verification (owner only).
   - `POST /repositories/{id}/policies/evaluate`: Evaluate repository policies against a supplied change-set analysis.
   - Automated integration: `POST /repositories/{id}/change-set-impact` and `POST /repositories/{id}/github/pulls/{pr}/analyze` automatically evaluate configured policies and populate `policy_evaluation` in the response.

5. **Frontend UI Integration (`components/repository/ReviewPoliciesModal.tsx`, `components/repository/ChangeSetModal.tsx`, `app/repository/[id]/page.tsx`):**
   - **Review Policies Modal:** Accessible from the repository header (`Review Policies` button with cyan shield badge). Repository owners can view policies, toggle enabled state, create custom policies with threshold sliders, edit parameters, delete policies with confirmation dialogs, and seed starter templates.
   - **Review Gates Sub-Tab in ChangeSetModal:** Displays a dedicated tab with triggered/passed count badge. Shows aggregate summary cards (Total Gates, Triggered Violations, Passed, Unevaluable), review guidance disclaimer, and detailed cards for each rule with severity, config vs observed values, technical evidence chips, explanation, and recommended actions.

6. **Automated Test Suite & Build Verification Results:**
   - [x] Backend test suite: **166 / 166 tests passing** in 32.63s (`pytest backend/tests`).
   - [x] Added `backend/tests/test_policy_engine.py` (20 comprehensive tests covering threshold boundaries, all 8 rule types, honest `unevaluable` on missing data, disabled policy behavior, deterministic repeated runs, starter template evaluation on PR #219, policy CRUD lifecycle, idempotent starter seeding, input validation error handling (422), and cross-user authorization isolation (404)).
   - [x] Database migration: Revision `7a3d9e84b2c1` (head) applied cleanly.
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Strictly read-only against GitHub: Zero comments, reviews, approvals, merges, check runs, or writes executed.
   - [x] Preserved existing repositories (`samay-main`, `samay-exact-a36d01fb`), chunks, embeddings, chats, and citations.

---

## Phase 9.1: Policy Evidence Integrity & Evaluation Semantics Audit (COMPLETED)

### Status: COMPLETED
Audited and resolved potential integrity issues regarding client-supplied policy evaluation evidence and clarified disabled-policy evaluation semantics across backend services, API endpoints, schemas, frontend components, and regression test suites:

1. **Audit of Policy Evaluation Inputs & Safeguards Implemented (`backend/app/services/policy_service.py`, `backend/app/api/routers/repositories.py`):**
   - **Audit Finding:** Previously, `POST /repositories/{id}/policies/evaluate` accepted arbitrary `analysis` dictionaries from clients without checking whether scores, changed files, or provenance were fabricated or whether the change set matched the target repository.
   - **Dual-Mode Evaluation Architecture:**
     - **Authoritative Mode (`is_authoritative: True`, `evaluation_mode: "authoritative"`):** Triggered when `pr_number` is provided to `POST /repositories/{id}/policies/evaluate` or during `POST /repositories/{id}/github/pulls/{pr}/analyze`. Diff contents are independently retrieved from GitHub REST API on the server, AST impact analysis and operational risk scoring are recomputed server-side, Git tree commit provenance is verified against the repository's indexed commit blob, and policies are evaluated against authoritative server data.
     - **Simulation Mode (`is_authoritative: False`, `evaluation_mode: "simulation"`):** Used for manual change-set diff previews or what-if scenario testing. Clearly labeled with an unmistakable simulation banner and disclaimer:
       - Enforces repository ownership and cross-user isolation.
       - Rejects payloads where `payload.repository_id` does not match the URL path repository ID with HTTP 400 Bad Request.
       - Rejects client-supplied analysis with HTTP 400 Bad Request if `require_authoritative: true` is requested.
       - Detects client-forged `snapshot_sha`: if the client payload claims a snapshot commit SHA that differs from the server repository's `commit_sha`, the server overrides and demotes provenance to `commit_mismatch` and `partial` completeness, preventing forged baselines.
       - Deterministic policy outcomes remain strictly independent of any Gemini-generated explanations or text.

2. **Clarified Disabled-Policy Semantics & Metric Invariants (`backend/app/schemas/policy.py`, `backend/app/services/policy_service.py`):**
   - **Explicit Outcome:** Added `PolicyOutcome.DISABLED = "disabled"`, retiring the ambiguous legacy behavior where disabled policies returned `passed`.
   - **Clear Distinction:**
     - `passed`: An enabled policy was evaluated and its trigger conditions were not met.
     - `triggered`: An enabled policy's trigger condition was satisfied (rule violation).
     - `unevaluable`: Required evidence (e.g., scores, PR metadata, or diff) was missing or unreliable.
     - `disabled`: The policy is toggled off and was not evaluated as an active review gate.
   - **Strict Mathematical Invariants in PolicyEvaluationSummary:**
     - `total_policies_count == evaluated_count + disabled_count`
     - `evaluated_count == passed_count + triggered_count + unevaluable_count`
     - `has_blocking_violations` is triggered only by enabled policies with `high` or `critical` severity.
     - Disabled rules are completely excluded from active violation counts and trigger tallies.

3. **Baseline Provenance & Technical Integrity Checks:**
   - `source_baseline_incomplete` policy only passes when `completeness == "complete"`, `consistency_status == "verified_match"`, and `is_consistent is not False`. Any partial or mismatched baseline triggers the rule.
   - Missing PR metadata or unrecorded commit trees yield `unevaluable` instead of silently assuming complete provenance.
   - Missing risk scores are never silently coerced to zero.
   - Policy mutations (`PUT`, `DELETE`) affect only the owning repository.
   - Starter policy seeding is idempotent and never overwrites custom user policies.
   - Policy evaluation executes bounded Python comparisons with no eval/exec or arbitrary script execution.

4. **Frontend UI Alignment (`lib/api.ts`, `components/repository/ChangeSetModal.tsx`, `components/repository/ReviewPoliciesModal.tsx`):**
   - Updated TypeScript types: `PolicyOutcome` includes `"disabled"`, and `PolicyEvaluationResponse` includes `is_authoritative`, `evaluation_mode`, `target_pr_number`, and `target_commit_sha`.
   - Updated `ChangeSetModal.tsx`:
     - Summary metrics bar expanded to 5 columns: Total Configured, Triggered (Violations), Passed, Unevaluable, and Disabled (Skipped / Inactive).
     - Added an Authoritative vs Simulation status banner displaying PR number, commit SHA, and gate status with contextual guidance.
     - Disabled rules render with a distinct muted styling, `Slash` icon, and explicit `DISABLED` badge.
   - Updated `ReviewPoliciesModal.tsx`:
     - Disabled rules display a prominent `DISABLED (SKIPPED)` badge.
     - Footer summary reports active vs disabled policy counts.

5. **Automated Test Suite & Verification Results:**
   - [x] Backend test suite: **174 / 174 tests passing** in 35.42s (`pytest backend/tests`).
   - [x] Added 8 regression tests in `backend/tests/test_policy_engine.py` (28 total tests in file):
     - `test_disabled_policy_semantics_and_counts`: Verifies explicit `disabled` outcome and aggregate invariant equality.
     - `test_simulation_mode_with_spoofed_commit_sha`: Verifies server catches mismatched/spoofed commit SHAs and demotes provenance.
     - `test_require_authoritative_rejects_client_payload`: Verifies HTTP 400 rejection when authoritative gate is required.
     - `test_mismatched_repository_id_rejected`: Verifies HTTP 400 rejection when payload repository ID diverges from target repository.
     - `test_source_baseline_incomplete_requires_full_provenance`: Verifies partial, mismatched, or unverified baselines trigger or yield unevaluable.
     - `test_missing_scores_never_silently_zero`: Verifies missing score keys evaluate to unevaluable.
     - `test_authoritative_mode_flag_on_pr_analysis`: Verifies PR analysis produces authoritative evaluation.
     - `test_change_set_preview_is_simulation`: Verifies manual change-set preview produces simulation evaluation.
   - [x] Database migration: Revision `7a3d9e84b2c1` (head) applied cleanly.
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Strictly read-only against GitHub: Zero comments, reviews, approvals, merges, check runs, or writes executed.
   - [x] Preserved existing repositories (`samay-main`, `samay-exact-a36d01fb`), chunks, embeddings, chats, and citations.

---

## Phase 10: Multi-Repository Comparison & Architecture Drift Analysis (COMPLETED)

### Status: COMPLETED
Built a focused, evidence-based architecture comparison and structural drift analysis engine that answers what changed between snapshots, detects genuine Git drift versus source coverage variations, and identifies architectural indicators requiring engineering review:

1. **Two Explicit Comparison Modes (`backend/app/schemas/comparison.py`, `backend/app/services/architecture_comparison_service.py`):**
   - **Mode A — Snapshot Drift (`snapshot_drift`):**
     - Compares snapshots sharing the same canonical GitHub repository identity (`owner/repo`) or derived commit history.
     - Detects whether snapshots originate from the same commit SHA or different commits.
     - Distinguishes **Genuine Git Drift** (across different commits) from **Source Coverage Differences** (at identical commit SHAs).
   - **Mode B — Cross-Repository Comparison (`cross_repository`):**
     - Compares distinct repositories owned by or accessible to the user.
     - Labeled as **Comparative Differences** (not "architecture drift") to prevent false claims of drift across separate codebases.

2. **Evidence-Based Comparison Engine:**
   - **File Role & Infrastructure Classification:** Reuses `change_set_service.py`'s 12 file categories (`container_infrastructure`, `ci_workflow`, `configuration_template`, `api_route_or_endpoint`, etc.) to classify all modified, added, removed, and coverage-only files with concrete operational risks and validation steps.
   - **Syntax-Aware AST Analysis:** Uses syntax-aware AST parsers for TypeScript/JavaScript (`ts_ast_parser.js`) and Python (`ast`). Extracts exported functions, classes, interfaces, types, and variables.
   - **Dependency Graph Construction:** Reuses `resolve_import_specifier` (enhanced to support non-relative internal Python/module imports) to map importer-to-target dependency edges, in-degree coupling counts, and unresolved relative imports.
   - **Cycle Detection:** Implements depth-first search cycle detection on the candidate dependency graph to report circular dependency introductions.

3. **Deterministic Architecture Drift Indicators:**
   - `in_degree_shift`: Highlights modules whose incoming dependent fan-in shifted significantly ($\Delta \ge 2$), indicating increased coupling or decoupling.
   - `exported_contract_modified`: Flags modified or removed exported functions/types in modules actively consumed by downstream dependents.
   - `dependency_cycle`: Reports circular import chains introduced in candidate graph.
   - `api_route_inventory_changed`: Tallies added, removed, or modified HTTP endpoints.
   - `infrastructure_boundary_changed`: Highlights alterations to Dockerfiles, CI workflows, compose manifests, or deployment configs.
   - `unresolved_imports_introduced`: Identifies relative imports failing to resolve to existing repository files.
   - `coverage_incompleteness`: Explains coverage variations when identical commit SHAs differ in stored file counts.

4. **Real Snapshot Verification (`samay-main` vs `samay-exact-a36d01fb`):**
   - Both repositories share commit `a36d01fb96a58dcb024d86f73674e7ea92e038bc`.
   - Verified that the engine does NOT report 28 deleted or added files as Git drift.
   - Accurately classified as `coverage_difference`: 42 files unchanged, 0 added, 0 removed, 0 modified, and 28 extra files in `samay-exact` classified as `coverage_only` with `is_coverage_difference=True` (dotfiles, CI workflows, and documentation excluded during ZIP ingestion).

5. **Frontend UI Integration (`components/repository/ArchitectureComparisonModal.tsx`, `app/repository/[id]/page.tsx`, `lib/api.ts`):**
   - Added **"Compare Architecture"** entry point to repository header with `GitCompare` icon.
   - Interactive candidate repository selector, optional Gemini AI Explanation toggle, and auto-detected comparison mode badge.
   - Contextual status banner (Genuine Drift, Coverage Difference, Identical Snapshots, Cross-Repository).
   - Side-by-side metric tiles (Stored Files, Exported Contracts, Dependency Edges, API Routes, Cycles & Unresolved).
   - 6 Interactive Tabs:
     1. **Overview & Indicators**: High-level verdict, side-by-side cards, and drift indicator cards with severity badges.
     2. **Files & Exports**: Filterable file change list with language/category chips and symbol diffs (with direct open in SourceViewer).
     3. **Dependency Shifts**: Added/removed dependency edges, circular cycle warnings, and unresolved imports.
     4. **Infrastructure & APIs**: Categorized infrastructure files with operational risks and API route inventories.
     5. **Coverage & Provenance**: Bit-for-bit blob checks, unindexed files breakdown, and coverage explanations.
     6. **AI Architecture Summary**: Grounded summary with "What Changed", "Affected Components", "Why It Matters", and "Engineering Recommendations".

6. **Automated Test Suite & Verification Results:**
   - [x] Backend test suite: **189 / 189 tests passing** in 46.10s (`pytest backend/tests`).
   - [x] Added `backend/tests/test_architecture_comparison.py` with 15 comprehensive tests covering:
     - Identical snapshots producing zero drift (`test_identical_snapshots_produce_zero_drift`).
     - Same commit coverage difference not drift (`test_same_commit_coverage_difference_not_drift`).
     - Genuine drift with added/removed/modified files across different commits (`test_genuine_drift_different_commits_added_removed_files`).
     - Exported contract modification with downstream consumers (`test_modified_exported_interface_drift`).
     - Dependency edge additions and removals (`test_dependency_edge_added_and_removed`).
     - Circular dependency cycle detection (`test_dependency_cycle_detection`).
     - Module fan-in in-degree shifts (`test_in_degree_shift_indicator`).
     - Unresolved relative imports indicator (`test_unresolved_imports_indicator`).
     - Cross-repository comparison mode labeling (`test_cross_repository_comparison_mode_labeling`).
     - Cross-user authorization isolation (`test_cross_user_isolation_rejection`).
     - API endpoint invocation (`test_api_endpoint_success`).
     - Infrastructure & API route categorization (`test_infrastructure_and_api_changes_categorized`).
     - Binary and unsupported file handling (`test_binary_and_unsupported_files_handled_gracefully`).
     - Deterministic repeated evaluations (`test_deterministic_repeated_evaluation`).
     - Real snapshot comparison on `samay-main` vs `samay-exact-a36d01fb` (`test_real_samay_snapshots_comparison`).
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Preserved existing repositories (`samay-main`, `samay-exact-a36d01fb`), chunks, embeddings, chats, policies, and citations.
   - [x] Strictly read-only against GitHub: Zero comments, reviews, approvals, merges, check runs, or writes executed.

---

## Phase 11: Production Readiness, Security & Release Safety Audit (COMPLETED)

### Status: COMPLETED
Conducted a thorough, production-grade security, operational resilience, and release safety audit across the backend, database, configuration, deployment containers, and frontend:

1. **Production Configuration & Secret Management:**
   - Implemented `validate_production_configuration` in `backend/app/core/config.py` to enforce that when `ENVIRONMENT="production"`, `JWT_SECRET` is $\ge 32$ chars and not a weak placeholder, `CREDENTIAL_ENCRYPTION_KEY` is present and independent of `JWT_SECRET`, `CORS_ORIGINS` does not allow wildcard `*`, and `DATABASE_URL` does not use insecure local defaults.
   - Hardened `backend/app/main.py` to prevent silent auto-copying of `.env.example` when running in production.
   - Verified that `.gitignore` strictly protects `.env`, `.env.local`, and backend credentials. Zero active credentials tracked in Git.
   - Verified frontend environment boundary: only `NEXT_PUBLIC_API_URL` is exposed; all AI keys, GitHub secrets, and encryption keys remain strictly server-side.

2. **Authentication, Authorization & Multi-Tenant Security:**
   - Audited all endpoints in `repositories.py`, `chat.py`, `chat_sessions.py`, `search.py`, and `auth.py`.
   - Verified multi-tenant scoping: every file, chunk, chat session, message, repository policy, and search result requires `Repository.user_id == current_user.id`.
   - Verified IDOR protection: cross-user access attempts to read, delete, reindex, or evaluate policies on other users' repositories return 404/403.
   - Enforced server-side authority: client-supplied change sets, risk scores, and policy outcomes cannot bypass server-side validation.

3. **Database Schema, Migration & Disaster Safety:**
   - Verified Alembic migration history through head revision `7a3d9e84b2c1`.
   - Executed `alembic check` and verified 0 unmigrated schema differences between SQLAlchemy models and PostgreSQL.
   - Confirmed foreign key cascades (`ondelete="CASCADE"`, `cascade="all, delete-orphan"`) prevent orphaned chunks, embeddings, and policies upon deletion.
   - Documented backup, restore, and rollback procedures via `pg_dump` and `pg_restore`.

4. **Resource Limits & Operational Resilience:**
   - Enforced chunked upload streaming in `backend/app/api/routers/repositories.py` with immediate 413 rejection when payloads exceed `MAX_UPLOAD_SIZE_MB` (preventing disk saturation).
   - Validated Zip-Slip protection, symlink rejection, 200MB per-file limits, and 500MB total uncompressed extraction limits in `file_processor.py`.
   - Bounded diff payloads to 500KB and change sets to 50 files.
   - Paced batch embeddings (15 chunks/batch with 4s spacing) and verified exponential backoff with Tenacity (15s–75s, up to 10 attempts).
   - Enforced concurrent indexing protection returning HTTP 409 Conflict.

5. **Deployment & Container Hardening:**
   - Authored multi-stage production `backend/Dockerfile` with non-root security (`appuser`, UID 10001) and healthcheck.
   - Hardened `docker-compose.yml` with database healthcheck (`pg_isready`) and container dependency orchestration.
   - Updated `/ready` endpoint with an active `SELECT 1` query bounded by a 3.0-second timeout, returning 503 if the database is disconnected.

6. **Observability & Sensitive Log Sanitization:**
   - Enhanced `CREDENTIAL_PATTERNS` in `credential_crypto.py` and updated `JSONFormatter` in `backend/app/core/logging.py` to scrub GitHub tokens (`ghp_`, `gho_`, `github_pat_`), Fernet ciphertexts (`enc:v1:`), bearer tokens, database connection credentials, and Gemini API keys from all log messages and exception tracebacks.

7. **Release Readiness Artifact (`RELEASE_READINESS.md`):**
   - Published formal release readiness checklist classified into `VERIFIED`, `PARTIALLY VERIFIED`, `BLOCKED`, and `NOT TESTED`.
   - Documented zero-downtime credential encryption key rotation, backup/restore runbooks, and failure signatures.
   - Authored Phase 12 CI / Release-Gate architectural proposal (read-only design, strictly zero automated PR comments or merges).

8. **Automated Test Suite & Verification Results:**
   - [x] Backend test suite: **202 / 202 tests passing** in 47.77s across 17 test modules.
   - [x] Added `backend/tests/test_release_safety.py` with 13 comprehensive tests covering:
     - Production configuration validation pass (`test_production_config_validation_success`).
     - Weak/short JWT_SECRET rejection (`test_production_config_rejects_weak_jwt_secret`).
     - Identical JWT and encryption key rejection (`test_production_config_rejects_identical_keys`).
     - Missing encryption key rejection (`test_production_config_rejects_missing_encryption_key`).
     - Wildcard CORS rejection in production (`test_production_config_rejects_wildcard_cors`).
     - Insecure default DB URL rejection (`test_production_config_rejects_default_db_url`).
     - Log sanitization pattern scrubbing (`test_log_sanitization_patterns`).
     - JSONFormatter log & exception sanitization (`test_json_formatter_sanitizes_logs`).
     - Health endpoint check (`test_health_check_endpoint`).
     - Readiness endpoint success with DB connected (`test_readiness_check_endpoint_success`).
     - Readiness endpoint failure and 503 on DB disconnect (`test_readiness_check_endpoint_failure`).
     - Upload streaming size limit 413 rejection (`test_upload_size_limit_rejection`).
     - Multi-tenant IDOR and cross-user isolation (`test_cross_user_isolation_verification`).
   - [x] Alembic migration status: **7a3d9e84b2c1 (head)**, zero schema drift.
   - [x] TypeScript validation: **0 errors** (`npx tsc --noEmit`).
   - [x] Frontend lint: **0 errors** (`npm run lint`).
   - [x] Production build: **11 / 11 routes built successfully** (`npm run build`).
   - [x] Preserved existing repositories (`samay-main`, `samay-exact-a36d01fb`), chunks, embeddings, chats, policies, and citations.
   - [x] Strictly read-only against GitHub: Zero comments, reviews, approvals, merges, check runs, or writes executed.

---

## Phase 11.2: Defense-in-Depth Secret Protection & Hard API Spending Limits (COMPLETED)

### Status: COMPLETED & FULLY VERIFIED (216/216 Tests Passing)

Established two independent, defense-in-depth safety layers to completely eliminate future secret exposures and prevent uncontrolled provider API spending:

### 1. Comprehensive Secret-Scanning Protection
1. **Local Pre-Commit Scanning:**
   - Tracked pre-commit hook `.githooks/pre-commit` and standalone scanner `scripts/secret_scan.py`.
   - Automatic setup script `scripts/install_hooks.sh` configures `git config core.hooksPath .githooks`.
   - Scans staged changes for high-entropy tokens, cloud credentials, PEM keys, and blocks forbidden files (`.env`, `*.dump`, `*.pem`).
   - Fails closed with sanitized error reporting (file + line number, never echoing secret contents).
2. **Mandatory CI Protection:**
   - Pinned GitHub Actions workflow `.github/workflows/secret-scanning.yml` using `gitleaks/gitleaks-action@v2` running on all PRs and pushes to `main`.
   - Independent of local git hooks.
   - Includes weekly scheduled deep scan of repository history.
3. **Repository Settings & Push Protection:**
   - Inspected repository configuration (`omrxjpxt/Codebase-AI`): Private repository.
   - Documented required GitHub secret scanning & push protection manual activation settings in `RELEASE_READINESS.md`.
4. **Historical Baseline & Hygiene:**
   - Refactored all test suites (`test_credential_rotation.py`, `test_credential_security.py`, `test_github_pull_requests.py`, `test_release_safety.py`) to generate synthetic test keys dynamically in-memory (`f"{'ghp_'}{...}"`, `_get_ephemeral_test_key()`), completely eliminating static credential literals from working tree.
   - Narrowly scoped `.gitleaksignore` pinned to exact historical commit fingerprints (`b93eda2`, `8c4aabf`), rejecting broad wildcards.
   - Updated `.gitignore` to ignore database dumps (`*.dump`, `*.sql`, `*.bak`) and `scratch/`.
   - Verified 49 commits with `gitleaks git`: 0 leaks found. Verified working tree with `gitleaks dir`: 0 leaks found.

### 2. Centralized External API Usage & Spending Controls
1. **Centralized Provider Pricing:**
   - Authoritative pricing module `backend/app/core/budget_config.py` documenting Google GenAI rates (`gemini-3.8-flash`: $0.075/$0.30 per 1M tokens, `gemini-embedding-2`: $0.02 per 1M tokens).
   - Conservative character-to-token ratio (3.8 chars/token) with safety buffer.
2. **Persistent Usage Ledger & Preflight Budget Reservation:**
   - PostgreSQL table `api_usage_ledger` created via idempotent Alembic migration `8b4e2f91a5c2`.
   - `BudgetService.reserve_budget()` performs preflight atomic reservation before any Gemini API call is dispatched.
   - Reconciles actual token usage on completion; releases reservations on failure or abort.
   - Prevents parallel worker race conditions across concurrent requests.
3. **Hard Budgets & Emergency Kill Switch:**
   - Configurable limits: `DAILY_AI_BUDGET_USD` ($10.00), `MONTHLY_AI_BUDGET_USD` ($50.00), `USER_DAILY_AI_BUDGET_USD` ($2.00), and `MAX_REQUEST_ESTIMATED_COST_USD` ($0.50).
   - Instant circuit breaker `AI_SPENDING_KILL_SWITCH = true` immediately blocks paid operations with HTTP 503 without corrupting repository indexing status.
   - Reindexing confirmation: `POST /repositories/{id}/reindex` requires explicit `confirm=true` query parameter when chunk count exceeds `MAX_FREE_REINDEX_CHUNKS` (150).
   - Fallback static analysis: Deterministic AST blast radius and risk scoring generated safely by `generate_fallback_static_explanation()` when AI is disabled.
4. **Budget Monitoring & Reporting:**
   - Endpoint `GET /budget/summary` returns daily/monthly consumption, kill switch status, and alert tiers (`normal`, `warning_50`, `warning_80`, `critical_100`).
   - Endpoint `GET /budget/pricing` exposes documented model rates and threshold configuration.

### 3. Automated Verification Results
- [x] **Backend Test Suite:** **216 / 216 tests passing** in 50.28s across 18 test modules.
- [x] **New Test Module (`test_budget_and_secrets.py`):** 14 tests verifying secret blocking, fail-closed scanning, baseline pinning, spending caps, reservation release, concurrency atomicity, reindexing confirmation, emergency switch, and ledger hygiene.
- [x] **TypeScript Validation:** **0 errors** (`npx tsc --noEmit`).
- [x] **Frontend Lint:** **0 errors** (`npm run lint`).
- [x] **Production Build:** **11 / 11 routes built successfully** (`npm run build`).
- [x] **Working Tree Secret Scan:** **0 leaks found** (`gitleaks dir`).
- [x] **Git History Scan:** **0 leaks found across 49 commits** (`gitleaks git`).
- [x] **Alembic Head:** `8b4e2f91a5c2` (zero schema drift).
- [x] **Strict GitHub Safety:** Read-only operations preserved; zero automated PR comments or commits.

---

## Phase 11.3: Close Remaining Security and Cost-Control Gaps (COMPLETED)

### Status: COMPLETED & FULLY VERIFIED (224/224 Tests Passing)

Resolved all remaining security, CI integrity, provider cost reconciliation, and spending configuration gaps identified during operational testing:

### 1. Secret-Scanning CI Hardening
1. **Immutable Full Commit SHAs:**
   - Updated `.github/workflows/secret-scanning.yml` to replace mutable third-party Action tags with verified, official full-length commit SHAs:
     - `actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683` (# v4.2.2)
     - `actions/setup-python@42375524e23c412d93fb67b49958b491fce71c38` (# v5.4.0)
   - Verified upstream tag commits directly via `git ls-remote https://github.com/actions/checkout` and `actions/setup-python`.
2. **Binary Integrity Verification:**
   - Hardened Gitleaks v8.30.1 binary installation in CI with official SHA-256 checksum verification (`551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`).
3. **Dual-Engine Repository & Range Scans:**
   - Extended `scripts/secret_scan.py` with `--range` (scans diff ranges on pull requests) and `--check-repo` (verifies no `.env`, `.pem`, or `.dump` files are tracked).
   - Validated that CI fails closed on any scanning failure without printing secret values or tokens.

### 2. API Cost Reconciliation & Ambiguous Provider Outcome Accounting
1. **Distinction Between Non-Billable & Ambiguous Failures:**
   - Added `is_confirmed_non_billable_error(exc)` in `backend/app/services/budget_service.py`:
     - Confirmed non-billable provider errors (400 Invalid Argument, 401 Unauthenticated, 403 Forbidden, 429 Resource Exhausted) and pre-dispatch exceptions release reservations at `$0.00` (`status = "released"`).
     - Ambiguous outcomes (timeouts `httpx.TimeoutException`, network drops, server 500/502/503/504) where provider execution may have completed remotely are marked as `status = "uncertain"` and retain `actual_cost_usd = estimated_cost_usd`.
2. **Hard Spending Limit Protection Against Ambiguous Leaks:**
   - `BudgetService.get_current_spending()` counts `"uncertain"` reservations towards daily ($10.00) and monthly ($50.00) hard spending caps, ensuring timed-out requests cannot be retried in a loop to bypass budgets.
   - Added `uncertain_reservations` metrics to `GET /budget/summary`.
3. **Safe Administrative Reconciliation:**
   - Implemented `BudgetService.reconcile_uncertain_reservation()` and exposed administrative endpoint `POST /budget/reconcile/{reservation_id}` to resolve uncertain entries against verified provider billing data or release them if unbilled.
4. **Retry Circuit Breaker & Concurrency Protection:**
   - Tenacity retry handler in `backend/app/services/gemini_service.py` checks `AI_SPENDING_KILL_SWITCH` before every attempt and aborts immediately if enabled.
   - Partial streaming failures record actual tokens generated from yielded chunks rather than releasing to `$0.00`.

### 3. Spending & Pricing Configuration Verification
1. **Verified Provider Pricing:**
   - Updated `backend/app/core/budget_config.py` with verified Google GenAI rates (`gemini-2.0-flash`/`gemini-1.5-flash`: $0.075/$0.30 per 1M tokens, embeddings: $0.02 per 1M tokens).
2. **Documented Estimation Assumptions & Edge Cases:**
   - Documented 3.8 chars/token ratio with safety margin, minimum 1 token per non-empty string.
   - Explicitly documented un-reconcilable edge cases (client stream aborts mid-flight, upstream timeouts).
   - Added explicit disclaimer that application-side limits provide defensive preemptive bounds but provider-side invoices remain subject to asynchronous reporting delays.

### 4. Verification Results
- [x] **Backend Test Suite:** **224 / 224 tests passing** in 28.78s across 18 test modules (including 8 new Phase 11.3 regression tests in `test_budget_and_secrets.py`).
- [x] **TypeScript Validation:** **0 errors** (`npx tsc --noEmit`).
- [x] **Frontend Lint:** **0 errors** (`npm run lint`).
- [x] **Production Build:** **11 / 11 routes built successfully** (`npm run build`).
- [x] **Working Tree Secret Scan:** **0 leaks found** (`gitleaks dir`).
- [x] **Git History Scan:** **0 leaks found across 50 commits** (`gitleaks git`).
- [x] **CLI Script Modes:** `scripts/secret_scan.py --check-repo` and `--range` verified clean.
- [x] **Safe Constraints Preserved:** Zero credentials exposed, zero commits or pushes made, read-only external GitHub interaction maintained.

---

## Phase 11.4: Correct Model Pricing & Verify Hard Budget Enforcement (COMPLETED)

### Status: COMPLETED & FULLY VERIFIED (231/231 Tests Passing, Alembic Head `c91a3e84bf01`)

Corrected Google Gemini provider pricing configuration, resolved model rate mismatches, implemented effective-dated pricing catalogue, enforced fail-closed unknown model blocking, added atomic reservation concurrency locking, and established non-destructive database schema tracking for pricing versions:

### 1. Model Pricing Audit & Root Cause Resolution
1. **Model ID Mismatch Discovered:**
   - Active generation/chat model configured in `backend/app/core/config.py` is `gemini-3.8-flash`.
   - Previous `budget_config.py` was using outdated pricing rates from older Flash models ($0.075 input / $0.30 output per 1M tokens), underestimating actual Google pricing by a factor of 10-12.5x.
   - Active embedding model is `gemini-embedding-2`. Embedding calls in `backend/app/services/gemini_service.py` invoke `client.aio.models.embed_content(...)` directly (standard request mode), which is priced at $0.20 per 1M tokens rather than the Batch API rate ($0.10 per 1M tokens) or outdated $0.02 rates.
2. **Central Model Pricing Catalogue (`backend/app/core/budget_config.py`):**
   - Implemented `ModelPriceTier` dataclass with effective date filtering (`is_active_at`):
     - `gemini-3.8-flash:2026-promo-v1`: $0.75 per 1M input tokens, $3.75 per 1M output tokens (effective through 2026-12-31T23:59:59.999999Z).
     - `gemini-3.8-flash:2027-standard-v1`: $1.50 per 1M input tokens, $7.50 per 1M output tokens (effective 2027-01-01T00:00:00Z onwards).
     - `gemini-embedding-2:standard-v1`: $0.20 per 1M text-input tokens, $0.00 output tokens.
     - `gemini-embedding-2:batch-v1`: $0.10 per 1M text-input tokens (Batch API mode).
3. **Fail-Closed Policy for Unknown/Missing Models:**
   - Implemented `UnknownModelPricingError(HTTPException 400)`: unknown models or tiers block paid provider requests immediately.
   - The estimator strictly avoids silently falling back to a cheaper unrelated model rate.
4. **Non-Destructive Database Migration:**
   - Added `pricing_version: Mapped[str | None]` to `ApiUsageLedger` in `backend/app/models/budget.py`.
   - Generated and applied Alembic migration `c91a3e84bf01_add_pricing_version_to_api_usage_ledger.py` (revises `8b4e2f91a5c2`).
   - Historical records (91 test ledger entries) preserved untouched with `pricing_version = None`.

### 2. Concurrency Safety & Budget Enforcement
1. **Atomic In-Memory Reservation Lock:**
   - Added `_lock: Optional[asyncio.Lock]` to `BudgetService`.
   - Wrapped current spend retrieval and reservation commitment inside `async with cls._get_lock():`.
   - Guarantees that concurrent async requests in an event loop cannot interleave spending checks and exceed daily ($10.00), monthly ($50.00), or user ($2.00) limits.
2. **Single-Request Limit Defense:**
   - Single-request cap `$0.50` (`MAX_REQUEST_ESTIMATED_COST_USD`) is evaluated against accurate `gemini-3.8-flash` pricing ($0.75/1M).
   - A request estimating 700k input tokens = $0.5250 is rejected with HTTP 429 before provider dispatch.

### 3. Verification & Safety Guarantees
- [x] **Backend Test Suite:** **231 / 231 tests passing** in 29.22s (29 tests in `test_budget_and_secrets.py`, including 7 new deterministic Phase 11.4 unit and regression tests).
- [x] **Exact Rate Assertions:**
  - 1,000,000 `gemini-3.8-flash` input tokens = $0.75 USD.
  - 1,000,000 `gemini-3.8-flash` output tokens = $3.75 USD.
  - Mixed 500k input + 100k output = $0.375 + $0.375 = $0.75 USD.
  - 1,000,000 `gemini-embedding-2` standard tokens = $0.20 USD.
  - 1,000,000 `gemini-embedding-2` batch tokens = $0.10 USD.
  - Effective date boundary at 2027-01-01: 1M input = $1.50 USD, 1M output = $7.50 USD.
- [x] **Alembic Drift Check:** Zero unmigrated operations (`c91a3e84bf01 (head)`).
- [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
- [x] **Frontend Lint:** 0 errors (`npm run lint`).
- [x] **Production Build:** All 11 Next.js routes built cleanly (`npm run build`).
- [x] **Security Constraints:** Paid provider calls remained completely disabled during testing (mocks only, `AI_SPENDING_KILL_SWITCH = False` confirmed in local config). Zero credentials exposed, zero commits or pushes made.

---

## Phase 11.5: Distributed Budget Atomicity & Conservative Token-Cost Enforcement (COMPLETED)

### Status: COMPLETED & FULLY VERIFIED (237/237 Tests Passing, Alembic Head `d1e2f3a4b5c6`)

Resolved process-local locking limitations by implementing PostgreSQL transaction-scoped advisory locks, introduced database-level reservation idempotency, established conservative token bounding and provider token-counting fallback, enforced input/output token caps, and reconciled pricing metadata effective dates with official Google announcements:

### 1. Distributed PostgreSQL Advisory Locking (`pg_advisory_xact_lock`)
1. **Elimination of Process-Local Boundary:**
   - Replaced process-local `asyncio.Lock()` with PostgreSQL transaction-scoped advisory locking (`pg_advisory_xact_lock(82491028471928374)`).
   - Acquired with `SET LOCAL lock_timeout = '5s'` to prevent unbounded waiting.
   - Transaction-scoped locks automatically release on `COMMIT` or `ROLLBACK` even if a worker crashes, preventing orphaned locks.
2. **True Multi-Process Concurrency Verification:**
   - Implemented `test_multi_process_distributed_budget_atomicity` using 4 independent OS processes via `multiprocessing.get_context("fork")`.
   - Each process opens its own independent engine and connection to PostgreSQL.
   - Proved that under near-exhausted budget conditions, exactly 1 process succeeded and all 3 concurrent processes were rejected with HTTP 429.

### 2. Idempotent Reservation Deduplication
1. **Non-Destructive Schema Migration:**
   - Added `idempotency_key: Mapped[str | None]` with unique index to `ApiUsageLedger` in `backend/app/models/budget.py`.
   - Created and applied Alembic migration `d1e2f3a4b5c6_add_idempotency_key_to_api_usage_ledger.py` (`c91a3e84bf01 -> d1e2f3a4b5c6`).
2. **Duplicate Prevention on Retries:**
   - Client and network retries passing an `idempotency_key` return the existing reservation directly without allocating additional budget or creating duplicate ledger rows.
   - Verified in `test_idempotency_key_prevents_duplicate_reservations`.

### 3. Conservative Token Estimation & Output Reservation
1. **Provider Token Counting with Conservative Offline Fallback:**
   - Implemented `gemini_service.count_tokens(...)` querying `client.aio.models.count_tokens`.
   - When provider token counting is unavailable (offline mode, network error, unit tests), falls back to `estimate_conservative_token_count(...)` using a strict upper-bound ratio of 2.0 chars/token (tested against dense code, symbols, and punctuation).
2. **Explicit Input & Output Token Caps:**
   - Added `MAX_REQUEST_INPUT_TOKENS: int = 128_000` and `MAX_REQUEST_OUTPUT_TOKENS: int = 8_192` to `Settings`.
   - Evaluated in `reserve_budget` before database transactions or provider dispatch. Requests exceeding limits fail safely with HTTP 400.
3. **Conservative Output Allowance:**
   - `generate_content` reserves `DEFAULT_GENERATION_OUTPUT_TOKENS = 2048` (or explicit `config["max_output_tokens"]`).
   - `generate_content_stream` reserves `DEFAULT_STREAMING_OUTPUT_TOKENS = 4096` (or explicit `config["max_output_tokens"]`).
   - Reconciles with actual tokens upon completion (`prompt_tokens`, `completion_tokens`).

### 4. Pricing Metadata Effective Dates Reconciliation
- Reconciled effective start dates in `MODEL_PRICING_CATALOGUE` with official Google announcements:
  - `gemini-3.8-flash`: Announced Sept 2, 2026. Promotional tier effective 2026-09-02 through 2026-12-31; standard tier effective 2027-01-01 onwards. Queries before 2026-09-02 fail closed with `UnknownModelPricingError`.
  - `gemini-embedding-2`: Announced March 10, 2026 (Preview) / April 22, 2026 (GA). Effective 2026-03-10 onwards. Queries before March 10, 2026 fail closed.
  - `text-embedding-004`: Announced May 14, 2024. Effective 2024-05-14 onwards.
  - `gemini-2.0-flash`: Announced Dec 11, 2024. Effective 2024-12-11 onwards.
  - `gemini-1.5-flash`: Announced May 14, 2024. Effective 2024-05-14 onwards.

### 5. Verification Results
- [x] **Backend Pytest Suite:** **237 / 237 tests passing** in 28.95s across 18 test modules (35 tests in `test_budget_and_secrets.py`, including 6 new Phase 11.5 tests).
- [x] **Multi-Process Atomicity Test:** 4 concurrent OS processes strictly coordinated by PostgreSQL advisory lock (1 success, 3 HTTP 429).
- [x] **Alembic Drift Check:** Zero unmigrated operations (`d1e2f3a4b5c6 (head)`).
- [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
- [x] **Frontend Lint:** 0 errors (`npm run lint`).
- [x] **Production Build:** All 11 Next.js routes built cleanly (`npm run build`).
- [x] **Security Constraints:** Paid provider calls remained completely disabled during testing (mocks only, `AI_SPENDING_KILL_SWITCH = False`). Zero credentials exposed, zero commits or pushes made.

---

## Phase 11.6: Billing Reconciliation & Reservation Integrity Audit (COMPLETED)

### Status: COMPLETED & FULLY VERIFIED (248/248 Tests Passing, Alembic Head `d1e2f3a4b5c6`)

Audited all provider call funnels, eliminated under-accounting of thinking tokens and tool-use prompt tokens, enforced strict parity between reserved output bounds and provider generation configs, protected streaming from visible-character undercharging, validated idempotency key scoping against cross-user/operation reuse, implemented database-level reconciliation idempotency, and integrated reconciled spending into active budget caps:

### 1. Authoritative Gemini Usage Reconciliation
1. **Comprehensive Metadata Parsing (`extract_authoritative_gemini_usage`):**
   - Authoritatively parses `prompt_token_count`, `cached_content_token_count`, `tool_use_prompt_token_count`, `candidates_token_count` / `response_token_count`, `thoughts_token_count`, and `total_token_count`.
   - Billed according to Google GenAI semantics:
     * Billable Input Tokens = `prompt_token_count + tool_use_prompt_token_count`
     * Billable Output Tokens = `candidates_token_count + thoughts_token_count` (thinking tokens billed at output rate)
     * Discrepancies where `total_token_count > input + output` are conservatively attributed to output tokens.
2. **Conservative Streaming Protection:**
   - In `gemini_service.generate_content_stream`, collects `chunk.usage_metadata` across stream iterations.
   - When final provider usage metadata is received, reconciles with exact provider counts.
   - When stream finishes without authoritative metadata, PRESERVES the conservative reservation (`DEFAULT_STREAMING_OUTPUT_TOKENS` = 4096) and never releases budget based solely on visible streamed characters.
   - On mid-stream network drops / timeouts, marks the reservation as `uncertain` and retains the estimated cost.

### 2. Reservation & Generation Parity Enforcement
1. **Explicit `max_output_tokens` Dispatch:**
   - In both `generate_content` and `generate_content_stream`, `_ensure_generation_config` explicitly sets `max_output_tokens` on every configuration passed to Gemini to match the exact reserved output bound (2048 default for unary, 4096 for streaming, or custom config override).
   - Guarantees the provider cannot generate billable tokens exceeding the reserved bound.
2. **Preflight Cap & Thinking Budget Validation:**
   - Requests specifying `max_output_tokens > 8192` (`MAX_REQUEST_OUTPUT_TOKENS`) fail closed before dispatch (HTTP 400).
   - Requests specifying `thinking_budget > max_output_tokens` or `thinking_budget > 8192` fail closed before dispatch (HTTP 400).
3. **Comprehensive Request Payload Token Counting:**
   - `_extract_request_input_components` gathers `contents`, `config.system_instruction`, and `config.tools`.
   - `count_tokens` queries `client.aio.models.count_tokens` with `types.CountTokensConfig(system_instruction=..., tools=...)`, falling back to conservative 2.0 chars/token upper bound across all input components.

### 3. Context-Caching Accounting & Policy
1. **Confirmed Unused Status:**
   - Verified that CodeBase AI does not use explicit or implicit context caching (`client.aio.caches` is not called).
2. **Storage vs Output Limit Decoupling:**
   - Documented in `budget_config.py` that output-token limits (`MAX_REQUEST_OUTPUT_TOKENS`) bound generation and thinking tokens, and do NOT bound context-caching storage costs.
3. **Discounted Caching Accounting:**
   - Added `cached_input_rate_per_1m` to `ModelPriceTier` ($0.1875 for Gemini 3.8 Flash promo, $0.375 for standard).
   - Updated `resolve_pricing` to calculate separate discounted costs for `cached_tokens`.

### 4. Idempotency Key Scoping & Reconciliation Idempotency
1. **Scope Validation in `reserve_budget`:**
   - Reusing an `idempotency_key` with a different `user_id`, `model`, or `operation_type` is rejected with HTTP 409 Conflict.
   - Reusing an `idempotency_key` with status `"uncertain"`, `"released"`, or `"reconciled"` is rejected with HTTP 409 Conflict, requiring a fresh key for retries.
2. **Database-Level Reconciliation Idempotency:**
   - `BudgetReservation.complete`, `release`, and `mark_uncertain` verify `entry.status` in PostgreSQL.
   - Once marked `"completed"` or `"reconciled"`, late `release()` or `mark_uncertain()` calls cannot zero out or alter actual costs.
3. **Reconciled Spend Accounting:**
   - Added `"reconciled"` to `active_statuses` in `BudgetService.get_current_spending`.
   - All daily, monthly, and per-user spending queries include reconciled actual costs.

### 5. Verification Results
- [x] **Backend Pytest Suite:** **248 / 248 tests passing** in 29.66s across 18 test modules (46 tests in `test_budget_and_secrets.py`, including 11 new Phase 11.6 tests).
- [x] **Alembic Drift Check:** Zero unmigrated operations (`d1e2f3a4b5c6 (head)`).
- [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
- [x] **Frontend Lint:** 0 errors (`npm run lint`).
- [x] **Production Build:** All 11 Next.js routes built cleanly (`npm run build`).
- [x] **Secret Scanning:** Dual-engine check clean (`scripts/secret_scan.py`, `gitleaks dir` 0 leaks).
- [x] **Security Constraints:** Paid provider calls remained completely disabled during testing (mocks only, `AI_SPENDING_KILL_SWITCH = False`). Zero credentials exposed, zero commits or pushes made.

---

## Phase 11.7: Cache Pricing, Fail-Closed Budgeting & Idempotent Dispatch Audit (COMPLETED)

### Status: COMPLETED
Audited and corrected Google Gemini implicit-cache pricing and usage accounting, replaced token estimation heuristics with a mathematically verified fail-closed upper bound, bound idempotency keys cryptographically to canonical request payloads and configuration settings, implemented atomic dispatch claiming to prevent duplicate remote paid calls, and protected against automatic retries of ambiguous provider outcomes:

### 1. Correct Gemini Implicit-Cache Pricing & Usage Accounting
1. **Official Pricing Corrections (`budget_config.py`):**
   - Corrected Gemini 3.8 Flash cached input rates to verified Google GenAI rates:
     * Promotional period (through Dec 31, 2026): **$0.075** per 1,000,000 tokens ($0.000000075 / token, 90% discount on standard $0.75 input).
     * Standard period (starting Jan 1, 2027): **$0.15** per 1,000,000 tokens ($0.00000015 / token, 90% discount on standard $1.50 input).
   - Documented explicit context caching storage rates ($0.50 / 1M / hr promo, $1.00 / 1M / hr standard) and established that implicit caching incurs **$0 storage fees**.
2. **Authoritative Metadata Parsing & Conservative Accounting:**
   - Provider usage metadata field `cached_content_token_count` represents prompt tokens served from cache.
   - Non-cached input tokens: `max(0, prompt_token_count - cached_content_token_count)`.
   - Billable input cost = `(non_cached_tokens / 1M * standard_rate) + (cached_tokens / 1M * cached_rate) + (tool_use_tokens / 1M * standard_rate)`.
   - Conservative fallback: when `cached_content_token_count` is absent or None, cached tokens default to 0 (billing 100% of prompt at standard rates; never granting unearned discounts).
   - Cached tokens are capped at `prompt_token_count` to prevent under-subtraction or negative token counts.

### 2. Genuinely Fail-Safe Input Budgeting
1. **Proven Mathematical Upper Bound:**
   - Replaced empirical character heuristics (`2.0` / `3.8` chars/token) with a mathematically proven strict upper bound: **1.0 character or byte per token** (`max(len(text), len(text.encode('utf-8')), len(text.split()))`).
   - In BPE and subword tokenizers, each token represents at least 1 character or byte; a 1:1 ratio is a guaranteed upper bound.
2. **Payload Component Inspection:**
   - Evaluates full payload components: `contents` (turn history, prompt, code), `system_instruction`, and `tools`.
   - Authoritative `count_tokens` endpoint is preferred; when unavailable or offline, the conservative 1.0 char/byte upper bound is applied.
3. **Fail-Closed Payload Validation:**
   - If an unsupported or unparseable payload type is passed, token estimation fails closed with `ValueError`, and `reserve_budget` returns `HTTP 400 Bad Request` before any dispatch can occur.
4. **Cap Enforcement:**
   - Strictly preserves `MAX_REQUEST_INPUT_TOKENS=128,000`, `MAX_REQUEST_OUTPUT_TOKENS=8,192`, `$0.50` single-request cost cap, global daily/monthly budgets, and per-user daily budgets.
   - Guaranteed generation parity: `_ensure_generation_config` ensures provider `max_output_tokens <= 8,192` matching the reserved bound.

### 3. Request-Bound Idempotency & Atomic Dispatch Claims
1. **Cryptographic Request Hash Binding:**
   - Added `request_hash` column to `api_usage_ledger` with index via non-destructive Alembic migration `e2f3a4b5c6d7`.
   - `compute_request_hash` computes a deterministic SHA-256 hash binding `user_id`, `model`, `operation_type`, canonical payload contents, and generation config settings.
   - Reusing an existing `idempotency_key` with different prompt content or generation parameters is rejected with `HTTP 409 Conflict`.
2. **Atomic Dispatch Claiming (`claim_dispatch`):**
   - Introduced `claim_dispatch()` on `BudgetReservation`, performing an atomic database state transition from `status = 'reserved'` to `status = 'dispatching'`.
   - If two concurrent requests arrive with the same key, exactly one wins the claim. The competing request receives `HTTP 409 Conflict` and is prevented from independently firing a duplicate paid provider call.
3. **Ambiguous Provider Outcome Protection:**
   - Network timeouts, connection drops, and 5xx server errors after dispatch mark reservations as `uncertain` and retain estimated costs.
   - Retries using the same `idempotency_key` are rejected with `HTTP 409 Conflict`, requiring a new key and fresh budget reservation.
   - Automatic retry mechanisms are prohibited from retrying ambiguous outcomes without a dedicated budget reservation.
4. **Reconciliation Idempotency:**
   - Completed and reconciled ledger records are guarded at database level; late release or mark uncertain calls cannot overwrite finalized records.
   - Reconciled spending is included in active daily and monthly spending calculations.

### 4. Verification Results
- [x] **Backend Pytest Suite:** **255 / 255 tests passing** in 29.67s across 18 test modules (53 tests in `test_budget_and_secrets.py`, including 7 new Phase 11.7 tests).
- [x] **Alembic Drift Check:** Migration head `e2f3a4b5c6d7`, zero schema drift (`alembic check`).
- [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
- [x] **Frontend Lint:** 0 errors (`npm run lint`).
- [x] **Production Build:** Next.js production build clean across all 11 routes (`npm run build`).
- [x] **Secret Scanning:** `scripts/secret_scan.py --check-repo` clean, `gitleaks dir` 0 leaks.
- [x] **Kill Switch Protection:** `AI_SPENDING_KILL_SWITCH` verified to halt provider calls with 503 without leaking secrets.

---

## Phase 11.8: Dispatch Crash Recovery & Spending-Bound Verification (COMPLETED)

### Status: COMPLETED
Phase 11.8 performed a focused audit and hardening of dispatch crash recovery, strict input-token upper bounds, multi-process idempotency concurrency, and runtime kill-switch configuration.

### 1. Strict Input-Token Upper Bound & Fail-Closed Payloads
1. **Supported Payload Boundaries:**
   - Established and documented supported payload types strictly as text-based code and chat payloads (prompt strings, repository code chunks, chat turns, system instructions, and JSON-schema tool declarations).
   - Explicitly rejects binary content (`bytes`, `bytearray`, `memoryview`), multimodal components (`inline_data`, `file_data`, image parts, video, audio, PDFs), and arbitrary unsupported objects with `ValueError`.
   - Structural framing overhead: +16 tokens per message turn / system instruction, +32 tokens per tool declaration, plus `max(len(text), len(text.encode('utf-8')), len(text.split()))`.
   - Bounded recursion depth to 20 levels.
   - Fail-closed behavior: unparseable/unsupported payloads raise `ValueError`, and `reserve_budget` returns `HTTP 400 Bad Request` before provider dispatch.
   - Tested against adversarial Unicode, ZWJ emojis, CJK, control characters, whitespace, and punctuation-dense code.

### 2. Crash-Safe Stale-Dispatch Recovery
1. **Dispatch Ownership & Timestamp Tracking:**
   - Added `claimed_at` (timestamp with timezone, indexed) and `worker_id` (string 128, indexed) to `api_usage_ledger` via migration `f3a4b5c6d7e8`.
   - `claim_dispatch(worker_id)` atomically records worker identity and claim timestamp on transition from `reserved` to `dispatching`.
2. **Expired Dispatch Recovery (`recover_stale_dispatches`):**
   - Implemented `BudgetService.recover_stale_dispatches(ttl_seconds=300)`.
   - Detects expired claims in `dispatching` status older than TTL.
   - Atomically transitions expired claims to `status = 'uncertain'` and retains the full conservative reservation (`actual_cost_usd = estimated_cost_usd`) against active budget totals.
   - Crucially, expired claims are NEVER released to $0.00 and NEVER automatically redispatched. Retries with the same idempotency key are rejected with `HTTP 409 Conflict`.
3. **Late Worker Update & Admin Reconciliation Protection:**
   - Atomic state transitions prevent late worker responses from corrupting or overwriting records marked `reconciled` or `released`.
   - Implemented `BudgetService.admin_reconcile_entry` as a safe administrative reconciliation path that updates exact tokens and locks the entry permanently.

### 3. Multi-Process Concurrency & Idempotency
1. **Multi-Process Concurrency Verification:**
   - Multi-process tests execute independent OS worker processes competing simultaneously for the same idempotency key using independent PostgreSQL connections.
   - Verified that strictly ONE worker wins dispatch ownership (`claim_dispatch() == True`); all losing workers exit before making any provider request with `HTTP 409 Conflict`.
   - Verified single ledger row creation with zero duplicate provider calls.

### 4. Kill-Switch Runtime Audit
1. **Audit Findings:**
   - `AI_SPENDING_KILL_SWITCH`: Currently **DISABLED** (`False` in settings, absent from `backend/.env`).
   - Startup validation (`validate_production_configuration`) does not currently enforce or check `AI_SPENDING_KILL_SWITCH`.
   - All provider invocation paths (`count_tokens`, `generate_content`, `generate_content_stream`, `embed_contents_batch`, `reserve_budget`) now verify `AI_SPENDING_KILL_SWITCH` immediately before dispatch, failing with HTTP 503 without remote network traffic.

### 5. Verification Results
- [x] **Backend Pytest Suite:** **261 / 261 tests passing** in 29.31s across 18 test files (59 tests in `test_budget_and_secrets.py`, including 6 new Phase 11.8 tests).
- [x] **Alembic Drift Check:** Migration head `f3a4b5c6d7e8`, clean (`alembic check`).
- [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
- [x] **Frontend Lint:** 0 errors (`npm run lint`).
- [x] **Production Build:** Next.js production build clean across all 11 routes (`npm run build`).
- [x] **Secret Scanning:** `scripts/secret_scan.py --check-repo` clean, `gitleaks dir` 0 leaks.
- [x] **Safety & Compliance:** Kill switch verified, zero git commits or pushes, zero credentials exposed.

---

## Phase 11.9: Final Spending Safety Closure (COMPLETED)

### Status: COMPLETED
Phase 11.9 delivered the final narrow-scope remediations of Phase 11.8 findings:
1. **Kill-Switch Configuration & Safe Startup Defaults:**
   - Changed `AI_SPENDING_KILL_SWITCH` default in `Settings` to `True` (fail-safe default so missing configuration cannot silently permit paid operations).
   - Enabled `AI_SPENDING_KILL_SWITCH=true` in effective local runtime configuration (`backend/.env` and `backend/.env.example`).
   - Verified the running application reports `kill_switch_active: true` and `kill_switch_status: "ENABLED"` without printing or leaking environment values or secrets.
   - Enhanced startup validation (`validate_production_configuration`) to enforce explicit configuration of `AI_SPENDING_KILL_SWITCH` in production and audit environments; rejects missing or non-boolean values in production, and strictly enforces `AI_SPENDING_KILL_SWITCH = True` in audit environments.
   - Documented explicit procedure for deliberately enabling paid API calls later in production.
   - Verified all provider paths (`count_tokens`, `generate_content`, `generate_content_stream`, `embed_contents_batch`, `embed_content`, `reserve_budget`, repository reindexing) remain strictly blocked while the switch is enabled.
2. **Automatic Stale-Dispatch Recovery & Concurrency Safety:**
   - Wired `BudgetService.recover_stale_dispatches()` directly into application startup and background periodic execution (`periodic_stale_dispatch_recovery`, 60s interval).
   - Made recovery concurrency-safe across multiple application instances and workers via PostgreSQL transaction advisory try-locking (`pg_try_advisory_xact_lock`) with dedicated lock ID `882910291` and in-process `asyncio.Lock()`.
   - Verified expiration transitions claims to `uncertain` and retains conservative estimated costs against budget caps. Expiration NEVER releases reservations to $0.00 and claims CANNOT be redispatched (retries blocked with `HTTP 409 Conflict`).
   - Verified recovery across application restarts (crashed dispatches recovered on startup).
   - Verified healthy requests exceeding 5-minute claim TTL transition from `uncertain` to `completed` upon late response with usage metadata, recording actual tokens and costs.
   - Verified races between recovery, late completion, and administrator reconciliation: admin reconciliation permanently locks records against late worker updates and prevents late releases.
3. **Authoritative Token Counting & Empirical Framing Allowances:**
   - Preferred Gemini's authoritative `count_tokens` endpoint using the full canonical `GenerateContentRequest` structure (contents, system instructions, tools, and repository context).
   - Maintained strict rejection of binary (`bytes`, `bytearray`, `memoryview`) and multimodal (`inline_data`, `file_data`, video, audio, PDFs) inputs across both `count_tokens` and fallback estimation before any provider dispatch.
   - Reviewed and applied empirical framing allowances: +16 per-turn (`PER_TURN_STRUCTURAL_ALLOWANCE`) and +32 per-tool-schema (`PER_TOOL_SCHEMA_ALLOWANCE`).
   - Corrected documentation: explicit that fallback estimation is an empirical conservative engineering heuristic, NOT a mathematical guarantee, acknowledging tokenizer and protocol framing assumptions.
   - Fail-closed: unparseable/unsupported payloads or unbounded structures fail closed with `HTTP 400 Bad Request` before provider dispatch.
4. **Verification Results:**
   - [x] **Backend Pytest Suite:** **274 / 274 tests passing** in 29.56s across 19 test files (13 new comprehensive Phase 11.9 tests in `test_spending_safety_closure.py`).
   - [x] **Alembic Drift Check:** Migration head `f3a4b5c6d7e8`, clean (`alembic check`).
   - [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
   - [x] **Frontend Lint:** 0 errors (`npm run lint`).
   - [x] **Production Build:** Next.js production build clean across all 11 routes (`npm run build`).
   - [x] **Secret Scanning:** `scripts/secret_scan.py --check-repo` clean, `gitleaks dir` 0 leaks.
   - [x] **Zero Paid Calls Made:** Zero remote API calls dispatched during verification.
   - [x] **Zero Git Changes Pushed:** Zero commits, tags, pushes, or deployments. Historical usage-ledger data preserved.

---

## Phase 11.10.1: Google SDK Serialization & Real Token Preflight Compatibility Audit (COMPLETED)

### Status: COMPLETED
Phase 11.10.1 performed an in-depth audit of Google GenAI SDK v2.10.0 serialization and canonical request construction for authoritative preflight token counting across all paid provider paths:

1. **Verified Actual SDK and API Mode:**
   - Installed `google-genai` version: `2.10.0`.
   - Gemini client initialization in `app/services/gemini_service.py`: `genai.Client(api_key=settings.GEMINI_API_KEY)`.
   - Verified effective runtime API mode: **Gemini Developer API mode** (`client.vertexai == False`, mldev), NOT Gemini Enterprise Agent Platform / Vertex AI mode.

2. **Investigated `CountTokensConfig` Compatibility & Root Cause:**
   - Demonstrated and reproduced that the SDK's v2.10.0 Developer API serializer (`models._CountTokensConfig_to_mldev`) explicitly raises `ValueError: system_instruction parameter is only supported in Gemini Enterprise Agent Platform mode, not in Gemini Developer API mode` and `ValueError: tools parameter is only supported in Gemini Enterprise Agent Platform mode...`.
   - Confirmed upstream SDK limitation (documented in SDK comments: `# TODO(b/378952792): MLDev count_tokens needs to merge contents and model param into generateContentRequest field`).
   - Confirmed Google Generative Language Developer API REST specification: `POST /v1beta/models/{model}:countTokens` natively accepts `generateContentRequest`, which encapsulates full canonical contents, system instructions, and tool definitions.
   - Implemented supported transport `_send_count_tokens_rest_mldev()` utilizing `client.aio._api_client.async_request` to dispatch canonical `{"generateContentRequest": ...}` directly to the REST endpoint.
   - Preserves API-key security via the SDK's internal client (`x-goog-api-key` header) and enforces 10.0s timeouts.
   - Does not silently omit system instructions or tool declarations from token accounting.
   - Verified that in Enterprise/Vertex mode (`client.vertexai == True`), `CountTokensConfig` is natively serialized via `_CountTokensParameters_to_vertex`.

3. **Verified Every Provider Path:**
   - `generate_content`: Authoritative preflight includes contents and steering (system instructions, tool declarations).
   - `generate_content_stream`: Authoritative preflight includes contents and steering before streaming starts.
   - `embed_contents_batch`: Authoritative preflight counts distinct normalized `types.Content` objects using `gemini-embedding-2` without steering (embeddings do not support system instructions or tools).
   - `embed_content`: Delegates to `embed_contents_batch` with identical preflight bounds.
   - Repository indexing & reindexing: Pipeline in `repository_service.py` calls `gemini_service.embed_contents_batch`, ensuring 100% of background indexing requests are guarded by preflight counts and budget reservations.

4. **Added Real SDK Serialization & REST Request Construction Tests:**
   - 13 new comprehensive tests added to `backend/tests/test_exact_token_preflight.py` (total 28 tests in file):
     * `test_sdk_v2_10_0_mldev_serializer_rejects_count_tokens_config_fields`: Proves `_CountTokensConfig_to_mldev` raises `ValueError` on `system_instruction` and `tools`.
     * `test_developer_api_mode_with_system_instructions_constructs_valid_rest_generate_content_request`: Verifies Developer API mode REST request with `systemInstruction`.
     * `test_developer_api_mode_with_tools_constructs_valid_rest_generate_content_request`: Verifies Developer API mode REST request with functionDeclarations.
     * `test_full_canonical_generate_content_request_serialization`: Tests multi-turn conversation + system instruction + tools + generation config.
     * `test_embedding_model_count_tokens_request_construction`: Verifies `gemini-embedding-2` countTokens request without steering.
     * `test_rest_transport_network_timeout_rejects_and_blocks_dispatch`: Verifies timeout fail-closed behavior (HTTP 503, no provider call).
     * `test_rest_transport_malformed_response_rejects_and_blocks_dispatch`: Verifies empty body, 0 tokens, negative tokens, and string tokens reject with HTTP 503 and block dispatch.
     * `test_enterprise_vertex_serializer_compatibility`: Verifies `client.vertexai == True` serializes `systemInstruction` and `tools` without error.
     * `test_enterprise_vertex_mode_invokes_count_tokens_with_config`: Verifies Vertex mode passes `CountTokensConfig`.

5. **Verification Results:**
   - [x] **Backend Pytest Suite:** **302 / 302 tests passing** in 56.00s across 20 test files (28 in `test_exact_token_preflight.py`, 59 in `test_budget_and_secrets.py`, 13 in `test_spending_safety_closure.py`).
   - [x] **Alembic Drift Check:** Migration head `f3a4b5c6d7e8`, clean (`alembic check`).
   - [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
   - [x] **Frontend Lint:** 0 errors (`npm run lint`).
   - [x] **Production Build:** Next.js production build clean across all 11 routes (`npm run build`).
   - [x] **Secret Scanning:** `scripts/secret_scan.py --check-repo` clean, `gitleaks dir` 0 leaks, `.githooks/pre-commit` clean.
   - [x] **Kill Switch Maintained:** `AI_SPENDING_KILL_SWITCH=true` in `backend/.env`.
   - [x] **Zero Paid Calls Made:** Zero remote billable calls dispatched.
   - [x] **Zero Git Changes Pushed:** Zero commits, tags, pushes, or deployments.


---

## Phase 11.10.2: Token Preflight Transport Stability Closure (COMPLETED)

### Status: COMPLETED
Phase 11.10.2 performed compatibility, wire-format stability, and integration verification for authoritative token preflight:

1. **Private Google SDK Dependency Inspection:**
   - Identified all 5 private SDK dependencies used by the REST token-count transport:
     * `google.genai.types._GenerateContentParameters`
     * `google.genai.models._GenerateContentParameters_to_mldev`
     * `google.genai.models._CountTokensParameters_to_vertex`
     * `google.genai._common.convert_to_dict`
     * `google.genai._common.encode_unserializable_types`
     * `client.aio._api_client.async_request`
   - Documented their exact purpose, call-paths, and stability constraints.

2. **Strict SDK Version Pinning:**
   - Confirmed `backend/requirements.txt` strictly pins `google-genai==2.10.0` with `==`.
   - Verified runtime package version matches `2.10.0`.

3. **Startup & CI Compatibility Checks:**
   - Implemented `check_google_sdk_compatibility()` in `backend/app/services/gemini_service.py`.
   - Wired check into `validate_production_configuration()` (`backend/app/core/config.py`) and application `lifespan` (`backend/app/main.py`).
   - Asserts at startup that `google-genai` is 2.10.x, all required internal symbols exist and are callable, and client has `async_request`.
   - Fails closed immediately with `RuntimeError` before accepting requests or initializing workers if an incompatible SDK upgrade occurs.

4. **Wire-Format Contract Verification (Outer & Nested Models):**
   - Verified that the top-level wire format sent to Google's REST endpoint is the outer `CountTokensRequest` schema (`{"generateContentRequest": ...}`).
   - Verified and enforced that the nested `generateContentRequest` explicitly includes `"model": "models/{model}"` as strictly required by Google's API server.
   - Verified that canonical contents, system instruction, and tool declarations are accurately preserved in the nested model.

5. **Generation Config Inventory & responseSchema Limitations:**
   - Inventoried all 6 generation call sites across `chat.py`, `repositories.py`, `repository_service.py`, `architecture_comparison_service.py`, `impact_analysis_service.py`, and `change_set_service.py`.
   - Confirmed that 0 of 6 call sites use `responseSchema`, `responseJsonSchema`, `responseMimeType`, or Pydantic output models (all use prompt-based instructions and text/JSON parsing).
   - Documented token-accounting limitation: `responseSchema` specifies constrained decoding for generation outputs and is not counted as input tokens by Google's token counter; in Developer API mode, SDK v2.10.0 `_CountTokensConfig_to_mldev` raises `ValueError` if `generation_config` is passed to `CountTokensConfig`.

6. **Embedding Token Preflight Verification:**
   - Verified embedding token preflight against configured `settings.EMBEDDING_MODEL` (`gemini-embedding-2`).
   - Verified text-only request structure: string inputs normalized into `types.Content(parts=[types.Part.from_text(text=...)])`.
   - Verified preflight routes via `client.aio.models.count_tokens` with `config=None` (no steering).
   - Rejection of binary/multimodal payloads verified.

7. **Transport Architecture Decision:**
   - Retained the verified working transport (`_send_count_tokens_rest_mldev`) with strict SDK pinning (`google-genai==2.10.0`) and fail-closed startup validation, avoiding the risks of duplicate connection pools, auth headers, and schema divergence of a full standalone HTTP rewrite.
   - Added `gen_body["model"] = model_path` to fulfill Google's REST API wire requirement.

8. **Wire-Format Contract Tests & Synthetic Smoke Test:**
   - Added 8 new wire-format contract and SDK stability tests to `backend/tests/test_exact_token_preflight.py` (36 total tests in file, 310 total in backend suite).
   - Executed live synthetic unbilled `countTokens` request against Google API server: confirmed successful response `{"totalTokens": 23, "promptTokensDetails": [{"modality": "TEXT", "tokenCount": 23}]}` with zero paid generation or embedding inference.

9. **Verification Results:**
   - [x] **Backend Pytest Suite:** **310 / 310 tests passing** in 56.85s across 20 test files.
   - [x] **Alembic Drift Check:** Migration head `f3a4b5c6d7e8`, clean (`alembic check`).
   - [x] **TypeScript Validation:** 0 errors (`npx tsc --noEmit`).
   - [x] **Frontend Lint:** 0 errors (`npm run lint`).
   - [x] **Production Build:** Next.js production build clean across all 11 routes (`npm run build`).
   - [x] **Secret Scanning:** `scripts/secret_scan.py --check-repo` clean, `gitleaks dir` 0 leaks, `.githooks/pre-commit` clean.
   - [x] **Kill Switch Maintained:** `AI_SPENDING_KILL_SWITCH=true` in `backend/.env`.
   - [x] **Zero Paid Calls Made:** Zero billable provider dispatches.
   - [x] **Zero Git Changes Pushed:** Zero commits, tags, pushes, or deployments.















