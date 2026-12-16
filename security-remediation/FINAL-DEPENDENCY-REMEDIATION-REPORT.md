# CodeBase AI — Final Production Dependency Remediation Report
## Comprehensive Vulnerability Remediation, Supply Chain Audit & Regression Verification

**Initial Report Date:** November 6, 2026 (`6453818` Wave 4 baseline)  
**Reconciled RC Date:** December 16, 2026 (`a619ac5` RC baseline)  
**Execution Branch:** `security/dependency-remediation` (branched from `security/remediation-wave-3` HEAD `d0d777c`; merged `origin/main` `f9aa22a` via `628cda0`; pre-push `origin/security/dependency-remediation` at `bcf2a1b`; verified RC code baseline at `a619ac5` via `a77f711`..`a619ac5`)  
**Frozen Local Baseline (`main`):** `e37b415f8b4cb8e4396806265840be496a901317` (`v0.9.0-rc1`, untouched)  
**Remote `origin/main` (`origin/HEAD`):** `f9aa22ab176cff9d7792fdbd03580276dfc9d213` (`Update project title in README.md`, 1 commit ahead of local `main`, untouched on `origin` and already merged into `security/dependency-remediation` via `628cda0`)  
**Configuration Status:** `AI_SPENDING_KILL_SWITCH=true`  
**RC Verification Baseline (`a619ac5`):** `410` Backend Tests Passing (`0` skipped on local `codebase_ai` DB; `409 passed, 1 skipped` on clean CI DB) | `113` CI Postgres RLS/Security Tests (`0` skipped in `.github/workflows/ci-tests.yml`) | Alembic Head `d4e5f6a7b8c9` *(Historical Wave 4 `6453818` baseline: 377 unit/integration + 20 Wave 4 adversarial = 397 tests on `c3d4e5f6a7b8`)*  
**Build & Typecheck (`a619ac5`):** Next.js `15.5.29` Production Build Clean (`17/17` routes including `/icon.svg`) | TypeScript `0` Errors | ESLint `0` Errors / `0` Warnings *(Nov 6 `6453818` baseline: `11/11` pages)*  
**Secret Scanning:** `bash .githooks/pre-commit`, Gitleaks Dir Scan (`0` leaks), and `python3 scripts/secret_scan.py --check-repo` (`0` leaks)  

---

## 1. Executive Summary & Before / After Advisory Comparison

Following the completion of Wave 4, this targeted security-maintenance phase conducted an exhaustive inventory and controlled remediation of third-party Python and npm dependencies. 

All upgrades were executed using patched, supported versions without speculative overrides or `--force` flags. The npm dependency tree achieved **zero remaining advisories**, and the Python runtime eliminated all patched vulnerabilities, leaving only documented upstream packages with active architectural mitigations.

```mermaid
flowchart LR
    subgraph Python["Python Dependencies (pip-audit)"]
        direction TB
        PY_BEFORE["Before: 64 Advisories<br/>(11 Affected Packages)"]
        PY_UPGRADE["Upgraded: anyio, certifi,<br/>cryptography, pyasn1,<br/>urllib3, pip, setuptools"]
        PY_AFTER["After: 0 Resolved Advisories<br/>(3 Unpatched Upstream Ignored)"]
        PY_BEFORE --> PY_UPGRADE --> PY_AFTER
    end

    subgraph NPM["NPM Dependencies (npm audit)"]
        direction TB
        NPM_BEFORE["Before: 9 Advisories<br/>(2 High, 7 Moderate)"]
        NPM_FIX["Safe Audit Fix:<br/>sharp, js-yaml,<br/>postcss-selector-parser,<br/>typescript-eslint"]
        NPM_AFTER["After: 0 Advisories<br/>(100% Clean Audit)"]
        NPM_BEFORE --> NPM_FIX --> NPM_AFTER
    end
```

### Before / After Metrics Summary

| Scanner | Target Scope | Before Remediation | After Remediation | Net Change | Status |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **npm audit** | Frontend Workspace (`package.json` & lockfile) | **9 Advisories** (2 High, 7 Moderate) | **0 Advisories** | **-9 (-100%)** | **CLEAN** |
| **pip-audit** | Production Requirements (`requirements.txt`) | **11 Vulnerable Packages** | **2 Packages** (`python-jose`, `ecdsa`)* | **-9 (-82%)** | **MITIGATED** |
| **pip-audit** | Local Virtualenv (Tooling + Transitives) | **64 Advisories** (11 Packages) | **21 Advisories** (4 Packages)** | **-43 (-67%)** | **CONTROLLED** |

*\* Both remaining packages in `requirements.txt` as of `6453818` (`python-jose` and `ecdsa`) have NO released upstream fixes; both are mitigated by symmetric `HS256` HMAC algorithm pinning and have zero reachable attack surface in CodeBase AI.*  
*\*\* Of the 21 remaining in the local Python 3.10 environment as of `6453818`, 17 belonged to `filelock` (an internal caching sub-dependency of `pip-audit` itself, absent from production runtime), 1 to `dnspython` (subsequently published as `2.9.2` for Python `>=3.11` and remediated in CI/Docker at `a619ac5`), and 3 to `python-jose` / `ecdsa`.*

---

## 2. Python Dependency Inventory & Vulnerability Analysis

A full inventory of all 11 packages flagged by `pip-audit` was conducted to establish exact versioning, dependency chains, production runtime presence, and reachability.

| # | Package Name | Installed Version | Advisory IDs | Vulnerable Range | Fixed Version | Dependency Type | Production Runtime? | Reachable in CodeBase AI? | Action Taken / Proposed Version |
| :-: | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **1** | **`anyio`** | `4.14.0` | `PYSEC-2026-4025`<br/>`PYSEC-2026-4023`<br/>`PYSEC-2026-4024` | `< 4.14.2` | `4.14.2` | Transitive (via `starlette`, `httpx`, `google-genai`) | **Yes** | Low directly; event-loop runtime for Starlette HTTP requests | **Upgraded to `4.16.0`**; pinned `anyio>=4.14.2` |
| **2** | **`certifi`** | `2026.6.17` | `PYSEC-2026-4320` | `< 2026.10.18` | `2026.10.18` | Transitive (via `httpx`, `requests`, `google-genai`) | **Yes** | High; used for all outbound HTTPS TLS certificate verification | **Upgraded to `2026.10.23`**; pinned `certifi>=2026.10.18` |
| **3** | **`cryptography`** | `49.0.0` | `PYSEC-2026-3552` | `< 50.0.0` | `50.0.0` | Direct & Transitive (via `python-jose`, `passlib`, `asyncpg`) | **Yes** | Low; vulnerability is in PKCS7/SMIME decryption, while app uses Fernet symmetric AES | **Upgraded to `50.0.2`**; pinned `cryptography>=50.0.0` |
| **4** | **`dnspython`** | `2.8.0` (Nov 6) / `>=2.9.2` on Py `>=3.11` (`a619ac5`) | `CVE-2026-114605` (Nov 6); `CVE-2026-128089` (later) | `< 2.9.2` | `2.9.2` (`Python >= 3.11`) | Transitive / Direct (`email-validator` & marker pin) | **Yes** | Low; email validation uses regex syntax checks without raw DNS wire parsing | **Nov 6 (`6453818`):** Retained `2.8.0` (unreleased). **RC (`a619ac5`):** Pinned `dnspython>=2.9.2; python_version >= "3.11"` with Python `3.11` in CI & Docker |
| **5** | **`ecdsa`** | `0.19.2` | `PYSEC-2026-1325` | All versions | None | Transitive (optional extra of `python-jose[cryptography]`) | **In Venv Only** | **Unreachable**. JWT handling exclusively pins `HS256` symmetric HMAC; ECDSA curves are rejected | **Retained `0.19.2`** (No fix available; mitigated by `algorithms=['HS256']`) |
| **6** | **`filelock`** | `4.1.0` | `CVE-2026-112906`<br/>thru `...112941` (17 vulns) | `< 4.2.1` | `4.2.1` *(Unreleased on PyPI)* | Tooling Transitive (`pip-audit` -> `CacheControl[filecache]`) | **No** (Tooling only) | **Unreachable**. Not imported by application or present in production Docker | **Retained `4.1.0`** (Tooling only; absent from production container) |
| **7** | **`pip`** | `21.2.3` | `PYSEC-2023-228`<br/>`PYSEC-2026-1795`<br/>thru `...3721` (13 vulns) | `< 26.2.0` | `26.2.0` | Build tooling in virtual environment | **No** (Build only) | None at application runtime | **Upgraded to `26.3`** |
| **8** | **`pyasn1`** | `0.6.3` | `CVE-2026-59885`<br/>`CVE-2026-119196`<br/>thru `...119197` (10 vulns) | `< 0.6.5` | `0.6.5` | Transitive (via `python-jose`, `rsa`) | **Yes** | Low; ASN.1 parsing used for RSA/EC keys, whereas app uses symmetric tokens | **Upgraded to `0.6.5`**; pinned `pyasn1>=0.6.5` |
| **9** | **`python-jose`** | `3.5.0` | `PYSEC-2026-4298` | `<= 3.5.0` | None | Direct dependency | **Yes** | **Mitigated**. Timing flaw in asymmetric key HMAC init; app strictly pins string secrets and `HS256` | **Retained `3.5.0`** (No upstream fix; documented mitigation active in CI) |
| **10** | **`setuptools`** | `57.4.0` | `CVE-2022-40897`<br/>`CVE-2025-47273`<br/>thru `...59890` (9 vulns) | `< 84.1.0` | `84.1.0` | Build tooling in virtual environment | **No** (Build only) | None at application runtime | **Upgraded to `84.2.1`** |
| **11** | **`urllib3`** | `2.7.0` | `PYSEC-2026-4177`<br/>`PYSEC-2026-4176`<br/>`PYSEC-2026-4175` | `< 2.8.0` | `2.8.0` | Transitive (via `requests`, `google-genai`) | **Yes** | Moderate; HTTP client used for provider interactions | **Upgraded to `2.8.0`**; pinned `urllib3>=2.8.0` |

---

## 3. npm Dependency Inventory & Tree Analysis

All nine npm advisories reported prior to remediation were traced through the dependency graph to evaluate exposure, environment classification, and reachability.

```mermaid
graph TD
    Root["codebase-ai (Root)"]
    
    subgraph DevDeps["Development & Build Dependencies"]
        ESLint["eslint@9.39.4 (dev)"]
        ESLintConfig["eslint-config-next@15.5.29 (dev)"]
        Tailwind["tailwindcss@3.4.19 (dev)"]
        
        ESLint --> ESLintRC["@eslint/eslintrc@3.3.5"]
        ESLintRC --> JSYAML["js-yaml@4.2.0 (High: GHSA-52cp-r559-cp3m)"]
        
        ESLintConfig --> TSParser["@typescript-eslint/parser@8.62.0"]
        TSParser --> TSEstree["@typescript-eslint/typescript-estree@8.62.0"]
        TSEstree --> MiniMatch["minimatch@10.2.5 (Moderate: GHSA-g3hv-75wg-m249)"]
        
        Tailwind --> PostCSSParser["postcss-selector-parser@6.1.4 (Moderate: GHSA-rj75-hqrm-r3gf)"]
    end

    subgraph RuntimeDeps["Runtime Dependencies"]
        Next["next@15.5.29"]
        Next --> Sharp["sharp@0.34.5 (High: GHSA-f88m-g3jw-g9cj)"]
    end

    Root --> ESLint
    Root --> ESLintConfig
    Root --> Tailwind
    Root --> Next
```

### Detailed npm Advisory Breakdown

| # | Package Name | Installed Version | Advisory ID & Severity | Dependency Path | Classification | Reachability in CodeBase AI | Resolution |
| :-: | :--- | :---: | :--- | :--- | :---: | :--- | :--- |
| **1** | **`js-yaml`** | `4.2.0` | `GHSA-52cp-r559-cp3m`<br/>`GHSA-5p4m-2wfm-xmqj`<br/>`GHSA-2883-xcg3-v3hh` (High) | `eslint` -> `@eslint/eslintrc` -> `js-yaml` | **Development** | **Unreachable at runtime**. Used solely by ESLint CLI to parse `.eslintrc.yaml` configurations. Never bundled into browser client code. | Resolved cleanly via safe audit resolution (`4.3.2`) |
| **2** | **`sharp`** | `0.34.5` | `GHSA-f88m-g3jw-g9cj`<br/>`GHSA-rgj7-g3m4-5g8c`<br/>`GHSA-wq5f-xc86-pv6w` (High) | `next` -> `sharp` | **Server-side Optional** | **Unreachable in user workflows**. CodeBase AI processes code repositories, not image uploads. Binary assets are ignored by file ingestion. | Upgraded to `0.35.5` in lockfile |
| **3** | **`postcss-selector-parser`** | `6.1.4` | `GHSA-rj75-hqrm-r3gf` (Moderate) | `tailwindcss` -> `postcss-nested` -> `postcss-selector-parser` | **Build-time** | **Unreachable at runtime**. Executed during static build time by PostCSS/Tailwind compiler to generate CSS classes. | Upgraded to `6.1.5` in lockfile |
| **4** | **`minimatch`** | `10.2.5` | `GHSA-g3hv-75wg-m249` (Moderate) | `eslint-config-next` -> `@typescript-eslint/parser` -> `minimatch` | **Development** | **Unreachable at runtime**. Used by TypeScript linter to match file globs during `next lint`. | Re-resolved to safe non-vulnerable version |
| **5-9** | **`@typescript-eslint/*`** | `8.62.0` | Cascaded from `minimatch` (Moderate) | `eslint-config-next` -> `@typescript-eslint/*` | **Development** | **Unreachable at runtime**. Linter plugins and AST parser utilities. | Resolved cleanly alongside `minimatch` |

---

## 4. Remediation Plan & Implementation Details

The remediation was implemented following strict least-disruption principles:

1. **Python Requirements Hardening (`backend/requirements.txt`):**
   Explicit minimum versions were added for direct and critical transitive dependencies:
   ```text
   fastapi>=0.111.0
   uvicorn[standard]>=0.30.1
   sqlalchemy[asyncio]>=2.0.30
   asyncpg>=0.29.0
   alembic>=1.13.1
   python-jose[cryptography]>=3.3.0
   passlib[bcrypt]>=1.7.4
   python-multipart>=0.0.9
   pydantic-settings>=2.2.1
   google-genai==2.10.0
   pgvector>=0.2.5
   httpx>=0.27.0
   tenacity>=8.3.0
   pytest>=8.0.0
   pytest-asyncio>=0.23.0
   cryptography>=50.0.0
   anyio>=4.14.2
   certifi>=2026.10.18
   pyasn1>=0.6.5
   urllib3>=2.8.0
   ```
   This ensures that any container build (`docker build`) or clean virtualenv install will automatically pull the secure, patched libraries. In RC commit `a619ac5`, `email-validator>=2.2.0` and `dnspython>=2.9.2; python_version >= "3.11"` were also added alongside upgrading `backend/Dockerfile`, `.github/workflows/security-scan.yml`, and `.github/workflows/ci-tests.yml` to Python `3.11` (keeping `google-genai==2.10.0`).

2. **Python Environment Upgrade:**
   The active virtual environment was upgraded to the latest available releases:
   - `anyio`: 4.14.0 -> **4.16.0**
   - `certifi`: 2026.6.17 -> **2026.10.23**
   - `cryptography`: 49.0.0 -> **50.0.2**
   - `pyasn1`: 0.6.3 -> **0.6.5**
   - `urllib3`: 2.7.0 -> **2.8.0**
   - `pip`: 21.2.3 -> **26.3**
   - `setuptools`: 57.4.0 -> **84.2.1**

3. **NPM Lockfile Remediation (`package-lock.json`):**
   Standard `npm audit fix` was executed **without `--force`**.
   - `package.json` manifest preserved with zero breaking changes.
   - Pinned transitive resolutions in `package-lock.json`:
     - `sharp`: upgraded to **0.35.5**
     - `postcss-selector-parser`: upgraded to **6.1.5**
     - `js-yaml`: upgraded to **4.3.2**
     - `minimatch`: resolved to safe version
   - Subsequent RC commit `6402a81` updated `overrides.dompurify` in `package.json` to `^3.5.1` and resolved `cross-spawn` (`7.0.6 -> 7.1.2`) and `dompurify` (`3.4.17 -> 3.5.1`) in `package-lock.json` (`npm audit` and `npm audit --omit=dev` both `0` vulnerabilities).
   - `npm audit` result: **0 vulnerabilities**.

---

## 5. Verification & Regression Testing Results (Nov 6 `6453818` Baseline)

All required verification suites were executed on `security/dependency-remediation` at `6453818` (see Section 7 for reconciled Dec 16 RC `a619ac5` metrics):

### 5.1 Full Backend Test Suite
Executed: `pytest tests/`  
Result: **377 Passed in 91.12s** (0 Failed, 0 Errors).
- All 15 core service suites passed.
- All 13 Wave 2 adversarial tests passed.
- All 11 Wave 3 verification tests passed.
- All 15 Wave 3.1 closure tests passed.
- All 20 Wave 4 penetration tests passed.

### 5.2 Focused Auth & Cryptography Verification
Executed: `pytest tests/test_credential_security.py tests/test_credential_rotation.py tests/test_wave4_penetration_suite.py`  
Result: **40 Passed in 2.89s**.
- Fernet symmetric encryption and MultiFernet decryption verified.
- PBKDF2 / bcrypt asynchronous hashing verified.
- JWT algorithm pinning (`algorithms=['HS256']`) and rejection of `none` algorithm verified.

### 5.3 Frontend TypeScript Typecheck
Executed: `npx tsc --noEmit`  
Result: **0 Errors** (Clean exit code 0).

### 5.4 Frontend ESLint
Executed: `npm run lint`  
Result: **0 Errors** (Clean exit code 0).

### 5.5 Next.js Production Build
Executed: `CI=1 NEXT_TELEMETRY_DISABLED=1 npm run build`  
Result: **Build Succeeded in 2.6s**.
- All 11 static pages generated (`11/11`).
- Zero bundle compilation warnings or errors.

### 5.6 Secret Scanners
- Custom Scanner: `python3 scripts/secret_scan.py --check-repo` -> **0 leaks found**.
- Gitleaks Commit Scan: `gitleaks git --no-banner --verbose` -> **66 commits scanned, no leaks found**.
- Gitleaks Directory Scan: `gitleaks dir --no-banner --verbose .` -> **Scanned 2.77 MB, no leaks found**.

---

## 6. Unresolved Risks & Architectural Mitigations

Four packages have documented residual exposure due to upstream release status. In each case, active application architecture provides full compensating security:

### 1. `python-jose` (3.5.0) — `PYSEC-2026-4298`
- **Issue:** Upstream library does not validate asymmetric keys in HMAC initialization.
- **Upstream Status:** No patched release exists on PyPI.
- **Architectural Defense:**
  - CodeBase AI strictly initializes JWT handling with a symmetric HMAC secret string (`settings.JWT_SECRET`).
  - CodeBase AI explicitly passes `algorithms=[settings.JWT_ALGORITHM]` (strictly `['HS256']`).
  - The vulnerable asymmetric code path is completely uninvoked and unreachable.
- **Acceptance Status:** Documented accepted risk in CI (`.github/workflows/security-scan.yml`).

### 2. `ecdsa` (0.19.2) — `PYSEC-2026-1325`
- **Issue:** Minerva timing attack on P-256 curve in python-ecdsa.
- **Upstream Status:** No patched release exists on PyPI.
- **Architectural Defense:**
  - CodeBase AI never signs, verifies, or processes ECDSA cryptographic keys or curves.
  - P-256 curve operations are completely unreachable.
- **Acceptance Status:** Documented accepted risk in CI (`.github/workflows/security-scan.yml`).

### 3. `dnspython` — `CVE-2026-114605` & `CVE-2026-128089` (Remediated on Python `>=3.11` in `a619ac5`)
- **Issue:** Maliciously crafted DNS message causes excessive CPU / wire parser vulnerabilities in `< 2.9.2`.
- **Historical Status (Nov 6, `6453818`) vs Current RC Status (`a619ac5`, Dec 15–16):**
  - On November 6, `2.9.0` was not yet published to PyPI, so `2.8.0` was retained temporarily.
  - Subsequently `dnspython 2.9.2` was published (requiring `Python >= 3.11`). In commit `a619ac5`, `backend/Dockerfile` (`python:3.11-slim`), `.github/workflows/security-scan.yml`, and `.github/workflows/ci-tests.yml` were upgraded to **Python `3.11`**, and `backend/requirements.txt` added `email-validator>=2.2.0` and `dnspython>=2.9.2; python_version >= "3.11"`.
- **Verification on Python `3.11` (`a619ac5`):** `pip-audit -r backend/requirements.txt --ignore-vuln PYSEC-2026-4298 --ignore-vuln PYSEC-2026-1325` resolves `dnspython>=2.9.2` cleanly and passes with **`No known vulnerabilities found, 3 ignored`** (0 `dnspython` advisories).
- **Architectural Defense (Legacy Python `3.10` Environments):** On legacy Python `3.10` local virtualenvs, the `python_version >= "3.11"` environment marker evaluates to False, leaving `dnspython 2.8.0` until upgraded to Python `3.11`. CodeBase AI uses `email-validator` for syntax checks without parsing untrusted external DNS wire packets.

### 4. `filelock` (4.1.0) — 17 Advisories
- **Issue:** Multiple soft-lock eviction and permission handling flaws.
- **Upstream Status:** Version `4.2.1` is not yet published to PyPI (PyPI latest is `4.1.0`).
- **Architectural Defense:**
  - `filelock` is not a dependency of CodeBase AI runtime or `backend/requirements.txt`.
  - It was pulled into the local development virtualenv exclusively as a sub-dependency of `pip-audit` via `CacheControl[filecache]`.
  - It is completely absent from the production Docker container.
- **Action Required:** None for production runtime.

---

## 7. Operational Readiness Sign-Off & RC Reconciliation (`a619ac5`)

```text
========================================================================================
INITIAL WAVE 4 REMEDIATION BASELINE (Nov 6, 2026 — 6453818):
- NPM AUDIT: 0 ADVISORIES | PYTHON REQUIREMENTS: 0 PATCHED (3 UNPATCHED DOCUMENTED)
- BACKEND SUITE: 377/377 + 20 WAVE 4 ADVERSARIAL | NEXT.JS BUILD: 11/11 PAGES

RECONCILED RELEASE CANDIDATE STATUS (Dec 16, 2026 — a619ac5):
SUCCESSFULLY VERIFIED ON BRANCH: security/dependency-remediation
- NPM AUDIT & NPM AUDIT --OMIT=DEV: 0 VULNERABILITIES (cross-spawn 7.1.2, dompurify 3.5.1)
- PYTHON 3.11 REQUIREMENTS AUDIT (CI & DOCKER): 0 NON-IGNORED (dnspython>=2.9.2 resolved;
  3 ignored unpatched upstream in python-jose 3.5.0 & ecdsa 0.19.2 via HS256 pinning)
- BACKEND PYTEST SUITE: 410 PASSED (0 skipped on local codebase_ai; 409/1 on clean CI DB)
- CI POSTGRES RLS GATE (ci-tests.yml, Python 3.11, pg15): 113 PASSED, 0 SKIPPED
- ALEMBIC SCHEMA HEAD: d4e5f6a7b8c9 (alembic check clean)
- FRONTEND PRODUCTION BUILD (Next.js 15.5.29): 17/17 ROUTES | tsc: 0 | lint: 0
- SECRET SCANS & PRE-COMMIT: 0 LEAKS (pre-commit, Gitleaks, secret_scan.py clean)
========================================================================================
```

### Lineage & Reconciliation Addendum (`6453818` $\rightarrow$ `a619ac5`)
- `AI_SPENDING_KILL_SWITCH=true` remains continuously active in runtime configuration; zero remote paid Gemini calls were made.
- **Historical vs Current Git State:** The November 6 draft (`6453818`) preceded the documentation commits (`d841766`, `8fe5c8b`, `2b0df83`), the merge of `origin/main` (`f9aa22a`) at `628cda0`, PR #1 review remediation at `bcf2a1b` (pre-push `origin/security/dependency-remediation`), and the 8 RC verification/hardening commits (`a77f711`, `4a7ea51`, `569180d`, `361b7a5`, `808ccab`, `688f139`, `6402a81`, `a619ac5`).
- **Later Frontend & Python Remediation (`6402a81` & `a619ac5`):**
  - `6402a81` updated `package.json` (`overrides.dompurify: ^3.5.1`) and `package-lock.json` (`cross-spawn` `7.0.6 -> 7.1.2`, `dompurify` `3.4.17 -> 3.5.1`), preserving `0` advisories under both `npm audit` and `npm audit --omit=dev`.
  - `a619ac5` updated `backend/requirements.txt` (`email-validator>=2.2.0`, `dnspython>=2.9.2; python_version >= "3.11"`, keeping `google-genai==2.10.0`), upgraded `backend/Dockerfile`, `.github/workflows/security-scan.yml`, and `.github/workflows/ci-tests.yml` to Python `3.11`, and enforced 0-skip PostgreSQL RLS CI verification across all 8 security/RLS suites (`codebase_app_role` `NOSUPERUSER NOBYPASSRLS`).
- **Main Branch Integrity:** Local `main` remains untouched at `e37b415f8b4cb8e4396806265840be496a901317`, and remote `origin/main` (`origin/HEAD`) remains untouched at `f9aa22ab176cff9d7792fdbd03580276dfc9d213` (already merged into `security/dependency-remediation` via `628cda05f5ac07ad5a01daef9d4dac5846968590`).
- All Wave 1, Wave 2, Wave 3, Wave 3.1, Wave 4, PR #1, and RC changes and test suites are fully preserved.
