## Description

Provide a clear and concise summary of the changes introduced in this pull request and the problem they solve.

---

## Type of Change

Select all that apply:

- [ ] **Bug fix** (non-breaking change fixing an issue)
- [ ] **New feature** (non-breaking change adding functionality)
- [ ] **Security hardening** (vulnerability fix, RLS policy, rate limiting, cryptography)
- [ ] **Performance improvement** (query optimization, caching, indexing)
- [ ] **Refactoring** (no functional or architectural changes)
- [ ] **Documentation update** (README, architecture docs, guides)

---

## Security & Architectural Impact

- [ ] **Tenant Isolation:** Changes maintain Row-Level Security (RLS) guarantees and do not expose cross-tenant data.
- [ ] **Financial Budget Safety:** Does this change affect Gemini token preflight, spending caps, or ledger records? If so, verify that authoritative counting and advisory locking remain intact.
- [ ] **Kill Switch Invariant:** Confirmed that `AI_SPENDING_KILL_SWITCH=true` continues to prevent paid API dispatches.
- [ ] **Input Sanitization:** User and file inputs are strictly validated (e.g. zip-slip checks, regex guards, schema validations).
- [ ] **Rate Limiting:** New or modified endpoints enforce appropriate IP and/or account-level distributed rate limits.
- [ ] **Credential Protection:** Secrets are encrypted via Fernet; no credentials or tokens are printed to logs.

---

## Testing & Verification

Detail the tests executed and attach evidence where applicable:

- [ ] **Backend Pytest Suite:** Passed (`cd backend && ./venv/bin/pytest tests/`)
- [ ] **Alembic Drift Check:** Zero schema drift (`cd backend && ./venv/bin/alembic check`)
- [ ] **Frontend TypeScript:** Passed with 0 errors (`npx tsc --noEmit`)
- [ ] **Frontend ESLint:** Passed with 0 errors (`npm run lint`)
- [ ] **Next.js Production Build:** Successful build (`CI=1 NEXT_TELEMETRY_DISABLED=1 npm run build`)
- [ ] **Secret Scanner:** Clean scan (`python3 scripts/secret_scan.py --check-repo && gitleaks dir .`)

---

## Pre-Submission Checklist

- [ ] My code follows the project's coding standards and PEP 8 / TypeScript conventions.
- [ ] I have added comprehensive automated tests covering the changes.
- [ ] I have updated corresponding documentation (`README.md`, `docs/`, etc.).
- [ ] No temporary files, `.env` secrets, or local caches are staged or tracked.
- [ ] This branch is cleanly rebased on the intended integration branch without merge conflicts.
