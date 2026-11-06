# Contributing to CodeBase AI

Thank you for your interest in contributing to CodeBase AI! We are building an enterprise-grade codebase intelligence platform with rigorous standards for security, data privacy, and architectural resilience.

---

## 1. Code of Conduct

All contributors and maintainers are expected to uphold a professional, respectful, and inclusive environment. Harassment, abusive language, and disrespectful behavior are not tolerated.

---

## 2. Development & Branching Model

To preserve stability and reproducibility, we follow a strict branching model:

- **`main` Branch:** Protected and frozen for verified release candidates. Direct pushes to `main` are strictly forbidden.
- **Topic Branches:** Create a feature or remediation branch from the current active integration branch:
  - Feature branches: `feat/<feature-name>`
  - Bug fixes: `fix/<issue-name>`
  - Security hardening: `security/<remediation-name>`
  - Documentation: `docs/<topic-name>`
- **No Force Pushing:** Never force-push (`--force`) or rewrite shared remote branch history.

---

## 3. Local Development Environment Setup

### 3.1 Prerequisites
- **Python:** 3.10 or higher
- **Node.js:** 18.x or 20.x LTS
- **PostgreSQL:** 15+ with the `pgvector` extension installed
- **Git:** 2.30+

### 3.2 Setting Up the Database
Start a local PostgreSQL container with `pgvector`:
```bash
docker run --name codebase_db \
  -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_DB=codebase_db \
  -p 5432:5432 -d ankane/pgvector:latest
```

### 3.3 Backend Setup
```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Ensure AI_SPENDING_KILL_SWITCH=true is set during development

# Run Alembic migrations
alembic upgrade head

# Start FastAPI development server
uvicorn app.main:app --reload --port 8000
```

### 3.4 Frontend Setup
```bash
# In the root repository directory
npm install

# Configure frontend environment
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local

# Start Next.js development server
npm run dev
```

---

## 4. Coding & Security Standards

### 4.1 Python (Backend)
- Adhere to **PEP 8** style conventions.
- Format with **Black** and lint with **Flake8** / **Ruff**.
- Maintain 100% type annotations on all new functions and public methods.
- Database access MUST use SQLAlchemy async sessions with parameterized queries. Raw string interpolation in SQL queries is prohibited.
- Always enforce tenant ownership checks via Row-Level Security (`app.current_tenant_id`) and explicit query filters.

### 4.2 TypeScript & Next.js (Frontend)
- Enable strict mode in TypeScript; avoid `any`.
- Keep components modular, accessible, and responsive using Tailwind CSS and Radix UI primitives.
- Never place backend API keys or database secrets in frontend client code. Only public configuration prefixed with `NEXT_PUBLIC_` may exist client-side.

### 4.3 Security Principles
- **Financial Kill Switch:** Keep `AI_SPENDING_KILL_SWITCH=true` during all automated test runs. Never make paid external provider calls in CI or local test suites.
- **Secret Hygiene:** Never commit `.env` files, private keys, access tokens, or credentials. Pre-commit hooks verify that no secrets enter git history.
- **Log Sanitization:** Ensure any new log messages use `backend.app.core.logging` formatters to scrub sensitive tokens and URLs.

---

## 5. Verification & Testing Requirements

Before opening a pull request, all automated quality gates must pass locally:

```bash
# 1. Full Backend Test Suite
cd backend
./venv/bin/pytest tests/

# 2. Check Alembic Migrations
./venv/bin/alembic check

# 3. Frontend Validation & Build
cd ..
npx tsc --noEmit
npm run lint
CI=1 NEXT_TELEMETRY_DISABLED=1 npm run build

# 4. Dependency Audits
npm audit
cd backend && ./venv/bin/pip-audit -r requirements.txt --ignore-vuln PYSEC-2026-4298 --ignore-vuln PYSEC-2026-1325

# 5. Secret Scanning
python3 scripts/secret_scan.py --check-repo
gitleaks dir --no-banner .
```

---

## 6. Submitting a Pull Request

1. Push your branch to GitHub.
2. Open a Pull Request against the designated integration branch using our [PR Template](.github/PULL_REQUEST_TEMPLATE.md).
3. Fill out all sections of the template, including the security checklist and testing verification.
4. Ensure all CI status checks (security scanning, linting, test suites) pass with zero errors.
5. Address any reviewer feedback promptly.
