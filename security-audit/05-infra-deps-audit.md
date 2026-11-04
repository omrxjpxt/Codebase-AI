# Security Audit Report: Infrastructure, Dependencies, and Deployment

**Target Repository:** CodeBase AI  
**Audit Scope:** Container Configurations, Dependency Manifests, Server Runtime Settings, Deployment Security Headers, CI/CD Pipelines, and Infrastructure Hygiene  
**Date:** 2026-11-04  
**Auditor:** Agent 5 — Infrastructure, Dependencies, and Deployment Specialist  
**Status:** Completed (Read-Only Assessment)  

---

## Executive Summary

A comprehensive, read-only security audit was performed on the infrastructure, container architecture, dependencies, runtime environments, and CI/CD automation of the CodeBase AI platform. The assessment investigated host and container isolation, supply chain integrity across JavaScript and Python dependency trees, reverse proxy trust models, Git repository hygiene, automated secret scanning efficacy, and runtime defense-in-depth posture.

The audit examined the following files and directories within the assigned scope:
- `docker-compose.yml`
- `backend/Dockerfile`
- `backend/requirements.txt`
- `backend/alembic.ini`
- `backend/pytest.ini`
- `backend/app/main.py`
- `backend/app/core/config.py`
- `backend/app/core/budget_config.py`
- `backend/app/core/logging.py`
- `package.json`
- `package-lock.json`
- `next.config.ts`
- `postcss.config.js`
- `tailwind.config.ts`
- `tsconfig.json`
- `.eslintrc.json`
- `.env.example`
- `backend/.env.example`
- `.github/workflows/secret-scanning.yml`
- `.gitleaks.toml`
- `.gitleaksignore`
- `.githooks/pre-commit`
- `scripts/secret_scan.py`
- `scripts/install_hooks.sh`
- `.gitignore`
- Historical tracking state in `backend/venv/`

### Summary of Audit Findings

| Finding ID | Vulnerability Name | Severity | CWE | CVSS v3.1 | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **INFRA-01** | Critical Remote Code Execution and Proxy Bypass Vulnerabilities in `next@15.3.3` | **Critical** | CWE-1395, CWE-22, CWE-918, CWE-288 | 9.8 | Confirmed |
| **INFRA-02** | Tracked Virtual Environment and 3,256 Unvetted Compiled Binaries Committed to Git | **High** | CWE-1188, CWE-506, CWE-1395 | 7.8 | Confirmed |
| **INFRA-03** | Insecure Gitleaks Allowlist Suppressing Secret Scans on `.env` Files and Virtualenv | **High** | CWE-215, CWE-693, CWE-540 | 7.5 | Confirmed |
| **INFRA-04** | Permissive Reverse Proxy Forwarding and Header Trust in Production Container (`--forwarded-allow-ips=*`) | **High** | CWE-345, CWE-290 | 7.5 | Confirmed |
| **INFRA-05** | Default Insecure Fallback Credentials and Host Interface Exposure in `docker-compose.yml` | **High** | CWE-1188, CWE-798, CWE-1327 | 8.1 | Confirmed |
| **INFRA-06** | Production Validation Bypass via Docker Environment Defaults and Ineffective Insecure Secret Matching | **High** | CWE-1188, CWE-693 | 7.4 | Confirmed |
| **INFRA-07** | Automatic Insecure `.env` Generation from Example Template in Non-Production Runtimes | **Medium** | CWE-1188, CWE-540 | 5.3 | Confirmed |
| **INFRA-08** | Complete Absence of HTTP Security Headers Across FastAPI and Next.js Runtimes | **Medium** | CWE-693, CWE-1021, CWE-16 | 6.5 | Confirmed |
| **INFRA-09** | Loose Version Constraints and Missing Cryptographic Hash Pinning in Python Dependencies | **Medium** | CWE-1395, CWE-1104 | 6.5 | Confirmed |
| **INFRA-10** | Unpinned Base Image Digests and Mutable Tags in Container Build Pipeline | **Low** | CWE-829, CWE-1395 | 4.0 | Confirmed |
| **INFRA-11** | Extraneous Network Binaries (`curl`) and Excessive Workspace Permissions in Runtime Container | **Low** | CWE-250, CWE-732 | 3.3 | Confirmed |
| **INFRA-12** | Missing Container Resource Limits Enabling Host Resource Exhaustion | **Low** | CWE-770, CWE-400 | 5.3 | Confirmed |
| **INFRA-13** | Healthcheck Semantic Discrepancy Between Containerfile and Orchestrator | **Informational** | CWE-1188 | 0.0 | Confirmed |
| **INFRA-14** | Absence of Automated Dependency and Container Security Scanners in CI/CD | **Medium** | CWE-1395, CWE-693 | 5.3 | Confirmed |
| **INFRA-15** | High-Severity Denial of Service and Path Traversal Vulnerabilities in Frontend Build Dependencies | **High** | CWE-22, CWE-400, CWE-407, CWE-1395 | 7.5 | Confirmed |

---

## Detailed Evaluation by Audit Domain

### Domain 1: Automated Static Scan Routing & Dependency Manifest Verification
- **Positive Findings:**
  - `package-lock.json` is committed and maintained, ensuring deterministic node module resolution across environments.
  - The repository has an established automated static scanning baseline (`security-audit/00-automated-scans.md`) providing visibility into package CVEs.
- **Deficiencies Identified:**
  - `next@15.3.3` incorporates multiple unpatched Critical and High severity vulnerabilities (*Finding INFRA-01*), including Remote Code Execution in the Image Optimization API (SVG/AVIF processing via `GHSA-2464-fhr4-w9xw`, `GHSA-2xp9-vwfh-vxw4`), Server-Side Request Forgery in Server Actions (`GHSA-89xv-2m56-2m9x`), cache key confusion (`GHSA-g5qg-72qw-gw5v`), and segment-prefetch middleware bypass (`GHSA-267c-6grr-h53f`).
  - Frontend build tooling contains multiple High-severity vulnerabilities (*Finding INFRA-15*): `postcss@8.4.31` path traversal in source map auto-loading (`GHSA-r28c-9q8g-f849`), `sharp@0.34.5` memory corruption in embedded `libvips` and `librsvg` (`GHSA-f88m-g3jw-g9cj`, `GHSA-wq5f-xc86-pv6w`), and algorithmic complexity DoS in `brace-expansion`, `source-map-js`, `js-yaml`, and `nanoid`.
  - Transitive dependency `html2pdf.js@0.14.0` pulls `dompurify@3.4.11`, which is subject to client-side XSS bypasses (`GHSA-55q2-fjhq-7xh7`, `GHSA-c2j3-45gr-mqc4`).

### Domain 2: Git Repository Hygiene & Artifact Leaks
- **Positive Findings:**
  - `.gitignore` explicitly includes `.env`, `backend/.env`, `.env.local`, `*.dump`, `*.pem`, and `scratch/`.
  - Custom script `scripts/secret_scan.py` actively validates that `.env` files are not staged for commit.
  - `.gitleaksignore` utilizes narrow commit-hash fingerprints rather than broad path wildcards for historical dummy test values.
- **Deficiencies Identified:**
  - A total of 7,656 tracked files located in `backend/venv/` are committed directly into the Git repository tree (*Finding INFRA-02*). Among these are 3,256 compiled binary files (`.so`, `.dylib`, `.dll`, `.exe`, `.pyc`) and executable scripts (`uvicorn`, `python`, `pip`).
  - `.githooks/pre-commit` explicitly falls back to executing the committed binary `$PROJECT_ROOT/backend/venv/bin/python` if system `python3` is missing (*Finding INFRA-02*), introducing supply-chain code execution risks for developers.
  - `.gitleaks.toml` explicitly adds `backend/venv/`, `backend/.env`, `.env`, and `.env.local` to its path allowlist (*Finding INFRA-03*). If an active credential is added to `.env` and committed, Gitleaks will suppress the alert and fail to flag the secret leak.

### Domain 3: Container Security Architecture (`backend/Dockerfile`)
- **Positive Findings:**
  - Multi-stage build separates build-time compilers (`gcc`, `libpq-dev`) from the final runtime container, reducing container image size and compiler availability.
  - The runtime image creates and enforces execution as an unprivileged system user (`appuser:10001`, `appgroup:10001`).
  - The runtime container employs `--no-install-recommends` and cleans `/var/lib/apt/lists/*`.
  - Python runtime optimizations `PYTHONUNBUFFERED=1` and `PYTHONDONTWRITEBYTECODE=1` are configured.
- **Deficiencies Identified:**
  - Base image uses mutable tag `python:3.10-slim` without cryptographic digest pinning (`@sha256:...`) (*Finding INFRA-10*).
  - Production entrypoint runs Uvicorn with `--forwarded-allow-ips=*` (*Finding INFRA-04*), blindly trusting proxy headers from any client IP and opening IP spoofing / protocol spoofing vulnerabilities.
  - Runtime container installs `curl` solely for container healthchecks (*Finding INFRA-11*).
  - Directory ownership `chown -R appuser:appgroup /app` permits `appuser` to overwrite application source files at runtime (*Finding INFRA-11*).

### Domain 4: Orchestration & Docker Compose Security (`docker-compose.yml`)
- **Positive Findings:**
  - PostgreSQL container utilizes `pgvector/pgvector:pg15` with persistent volume management and a Docker healthcheck probe (`pg_isready`).
  - Backend service declares a healthcheck dependency (`condition: service_healthy`) on the database service.
- **Deficiencies Identified:**
  - Fallback environment variable substitutions specify insecure default credentials (`postgres:postgres`, `insecure_dev_jwt_secret_change_in_production_32chars`) (*Finding INFRA-05*).
  - Database service binds port `"5432:5432"` to all host network interfaces (`0.0.0.0`), exposing the PostgreSQL instance to external networks (*Finding INFRA-05*).
  - Neither container declares CPU or memory limits in `docker-compose.yml`, allowing denial-of-service via resource exhaustion (*Finding INFRA-12*).
  - Orchestration sets `ENVIRONMENT: ${ENVIRONMENT:-development}`, silently disabling production safety validations when launched without an explicit environment variable file (*Finding INFRA-06*).

### Domain 5: Application Runtime & Server Security (`backend/app/main.py`, `backend/app/core/config.py`, `next.config.ts`)
- **Positive Findings:**
  - Structured JSON logging (`backend/app/core/logging.py`) sanitizes output through `redact_secrets_from_text` and correlates requests with a UUID `X-Request-ID`.
  - `validate_production_configuration` implements startup checks against short JWT secrets and spending limit consistency.
  - Next.js explicitly sets `poweredByHeader: false` in `next.config.ts` to suppress framework fingerprinting.
  - Centralized budget controller (`backend/app/core/budget_config.py`) implements fail-closed unknown model handling and conservative token calculations.
- **Deficiencies Identified:**
  - `backend/app/main.py` copies `.env.example` to `.env` whenever `ENVIRONMENT` is not "production" or "prod" (*Finding INFRA-07*).
  - `validate_production_configuration` contains blind spots: it checks `postgres:postgres@localhost` (bypassed by `postgres:postgres@db` in Docker) and does not detect the 51-character default `insecure_dev_jwt_secret_change_in_production_32chars` (*Finding INFRA-06*).
  - Complete lack of essential HTTP security headers (CSP, HSTS, X-Content-Type-Options, X-Frame-Options) across both FastAPI and Next.js (*Finding INFRA-08*).

### Domain 6: Dependency Management & Python Supply Chain (`backend/requirements.txt`)
- **Positive Findings:**
  - Key runtime library `google-genai==2.10.0` is pinned to an exact release.
- **Deficiencies Identified:**
  - 13 out of 14 Python dependencies rely on unbounded `>=` operators with zero cryptographic hash verification (*Finding INFRA-09*).
  - Test suites (`pytest`, `pytest-asyncio`) are packaged in `requirements.txt` and installed into the production runtime container (*Finding INFRA-09*).
  - Abandoned / deprecated dependencies (`python-jose`, `passlib`) are present in runtime requirements (*Finding INFRA-09*).

### Domain 7: CI/CD Pipeline & Tooling Hygiene (`.github/workflows/secret-scanning.yml`)
- **Positive Findings:**
  - GitHub Actions workflow pins actions to immutable commit SHAs (`actions/checkout@11bd7190...`, `actions/setup-python@42375524...`).
  - Gitleaks release tarball is verified against a hardcoded SHA256 checksum prior to execution.
  - Automated scans execute on PRs, main branch pushes, and weekly cron schedules.
- **Deficiencies Identified:**
  - CI pipeline completely lacks dependency vulnerability scanning (`npm audit`, `pip-audit`), container image scanning (`trivy`), or SAST tooling (*Finding INFRA-14*).

---

## Detailed Vulnerability Findings

### Finding INFRA-01: Critical Remote Code Execution and Proxy Bypass Vulnerabilities in `next@15.3.3`

1. **Finding ID:** INFRA-01
2. **Vulnerability Name:** Critical Remote Code Execution, SSRF, and Middleware Bypass in Next.js App Router Framework
3. **Severity:** Critical
4. **CWE Classification:** CWE-1395 (Use of Vulnerable Third-Party Component), CWE-22 (Improper Limitation of a Pathname to a Restricted Directory), CWE-918 (Server-Side Request Forgery), CWE-288 (Authentication Bypass Using an Alternate Path or Channel)
5. **CVSS v3.1 Score & Vector:** 9.8 (Critical) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H`
6. **Exact Affected Files & Line Numbers:**
   - `package.json:24`
   - `package-lock.json` (`node_modules/next: 15.3.3`)
7. **Relevant Code Evidence:**
   ```json
   // package.json:24
   "dependencies": {
     ...
     "next": "15.3.3",
     ...
   }
   ```
   ```json
   // npm audit snippet (Node: node_modules/next)
   {
     "name": "next",
     "version": "15.3.3",
     "advisories": [
       "GHSA-2464-fhr4-w9xw", // Unauthenticated RCE in Image Optimization API (SVG files)
       "GHSA-2xp9-vwfh-vxw4", // Unauthenticated RCE in Image Optimization API (AVIF files)
       "GHSA-p293-qw3h-jr36", // Unauthenticated RCE on Windows-hosted servers
       "GHSA-89xv-2m56-2m9x", // SSRF in Server Actions on custom servers
       "GHSA-267c-6grr-h53f", // Middleware / Proxy bypass in App Router via segment-prefetch
       "GHSA-g5qg-72qw-gw5v"  // Cache key confusion in Image Optimization API
     ]
   }
   ```
8. **Technical Explanation:**
   The frontend application is pinned to `next@15.3.3`. This version contains multiple publicly catalogued vulnerabilities:
   - **RCE via Image Optimization (`GHSA-2464-fhr4-w9xw`, `GHSA-2xp9-vwfh-vxw4`):** The built-in Next.js image optimization endpoint (`/_next/image`) fails to sufficiently isolate image processing when parsing untrusted SVG or AVIF payloads, permitting arbitrary shell command execution or unhandled native memory corruption.
   - **SSRF via Server Actions (`GHSA-89xv-2m56-2m9x`):** Server Actions on custom or self-hosted servers fail to validate internal routing targets, allowing remote unauthenticated attackers to forge HTTP requests targeting internal infrastructure endpoints (e.g. backend FastAPI service or cloud metadata services).
   - **Middleware / Proxy Bypass (`GHSA-267c-6grr-h53f`, `GHSA-26hh-7cqf-hhc6`):** App Router routes utilizing segment prefetching (`Next-Router-Prefetch` header) circumvent security checks implemented in Next.js middleware, allowing attackers to access guarded routes without passing authentication gates.
9. **Root Cause:**
   Failure to regularly update core framework dependencies and lack of automated dependency scanning in CI to detect upstream security advisories.
10. **Reproducible Attack Scenario (Conceptual):**
    An external attacker sends a crafted HTTP GET request to `/_next/image?url=<malicious_svg>&w=640&q=75` referencing a maliciously crafted SVG with embedded execution primitives, triggering command execution under the Node.js process context. Alternatively, an attacker queries a protected path with `Next-Router-Prefetch: 1` and `RSC: 1` headers to retrieve server-side rendered data while evading middleware authentication logic.
11. **Potential User & Business Impact:**
    Total compromise of the frontend hosting server, extraction of environment variables (e.g., API keys, private backend tokens), lateral network movement into internal cloud infrastructure, and bypass of user authentication.
12. **Recommended Remediation:**
    Upgrade `next` and `eslint-config-next` in `package.json` to patched version `>=15.5.29` (or the latest stable `15.x` release):
    ```bash
    npm install next@latest eslint-config-next@latest
    ```
    If upgrading is delayed, disable image optimization in `next.config.ts`:
    ```typescript
    images: {
      unoptimized: true,
    }
    ```
13. **Verification or Regression Test:**
    Execute `npm audit` in the root workspace and verify that zero advisories are reported against `next`. Confirm through regression testing that frontend page navigation, Server Actions, and asset rendering continue to function as expected.
14. **Confidence Level & Status:**
    Confirmed. (Directly reported by `npm audit` with exit code 1; verified in `package-lock.json`).

---

### Finding INFRA-02: Tracked Virtual Environment and 3,256 Unvetted Compiled Binaries Committed to Git Repository

1. **Finding ID:** INFRA-02
2. **Vulnerability Name:** Unvetted Binary Executables and Environment Artifacts Committed Directly to Git Tree
3. **Severity:** High
4. **CWE Classification:** CWE-1188 (Insecure Default Initialization of Resource), CWE-506 (Embedded Malicious Code), CWE-1395 (Use of Vulnerable Third-Party Component)
5. **CVSS v3.1 Score & Vector:** 7.8 (High) — `CVSS:3.1/AV:L/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:H`
6. **Exact Affected Files & Line Numbers:**
   - `backend/venv/` (7,656 tracked files)
   - `.githooks/pre-commit:37-44`
7. **Relevant Code Evidence:**
   ```bash
   $ git ls-files backend/venv/ | wc -l
   7656
   
   $ git ls-files backend/venv/ | grep -E '\.(so|dylib|dll|exe|pyc)$' | wc -l
   3256
   ```
   From `.githooks/pre-commit:37-44`:
   ```bash
   elif [ -f "$PROJECT_ROOT/backend/venv/bin/python" ]; then
       SCANNER_FOUND=1
       if ! "$PROJECT_ROOT/backend/venv/bin/python" "$PROJECT_ROOT/scripts/secret_scan.py" --staged; then
           echo ""
           echo "❌ [pre-commit] COMMIT BLOCKED: Secret scanner detected forbidden credential or file."
           exit 1
       fi
   fi
   ```
8. **Technical Explanation:**
   A local Python virtual environment containing 7,656 tracked files was committed to the Git repository. Among these files are 3,256 compiled binaries, shared libraries (`.so`, `.dylib`), and Windows `.exe` files, along with shell wrappers (`activate`, `pip`, `uvicorn`, `python`).
   
   Committing a virtual environment directly into Git introduces severe operational and security liabilities:
   - **Untrusted Binary Execution:** Compiled binaries cannot be audited by code review. An attacker with commit access (or via a compromised developer account/PR) can substitute a legitimate `.so` library or `backend/venv/bin/python` with a trojanized binary.
   - **Automated Execution in Git Hooks:** `.githooks/pre-commit` explicitly checks for `$PROJECT_ROOT/backend/venv/bin/python` and executes it if `python3` is not found on the system PATH. Any developer installing the pre-commit hook who lacks a system `python3` binary will execute the untrusted binary from the repository.
   - **Repository Bloat & Non-Reproducible Builds:** The repository size is inflated with platform-specific binaries compiled for a single OS/architecture, breaking reproducibility across Darwin/Linux/Windows.
9. **Root Cause:**
   The `backend/venv/` directory was committed before it was added to `.gitignore`, or was added using `git add -f`. Because Git continues to track files already in the index even if they match `.gitignore`, the directory remained in the repository tree.
10. **Reproducible Attack Scenario (Conceptual):**
    A malicious contributor submits a pull request containing a subtle bug fix, but stealthily modifies `backend/venv/bin/python` or a compiled `.so` extension in `backend/venv/lib/`. When a developer pulls the branch and executes a Git hook or runs a local script, the tampered binary executes arbitrary payload commands with the developer's permissions, stealing SSH keys or cloud credentials.
11. **Potential User & Business Impact:**
    Developer workstation compromise, supply-chain contamination of CI/CD runners, repository corruption, and loss of build reproducibility.
12. **Recommended Remediation:**
    Untrack the virtual environment from Git without deleting local files from disk:
    ```bash
    git rm -r --cached backend/venv/
    git commit -m "chore(infra): untrack committed virtualenv binaries and artifacts"
    ```
    Ensure `backend/venv/` remains in `.gitignore`. Update `.githooks/pre-commit` to remove fallback execution of `$PROJECT_ROOT/backend/venv/bin/python`.
13. **Verification or Regression Test:**
    Run `git ls-files backend/venv/` and assert that the output count is `0`. Verify that running `git status` does not mark `backend/venv/` as untracked when `.gitignore` is present.
14. **Confidence Level & Status:**
    Confirmed. (Tracked file count of 7,656 verified via `git ls-files`).

---

### Finding INFRA-03: Insecure Gitleaks Allowlist Suppressing Secret Scans on `.env` Files and Virtualenv

1. **Finding ID:** INFRA-03
2. **Vulnerability Name:** Gitleaks Path Allowlist Suppresses Secret Detection in Environment and Virtualenv Files
3. **Severity:** High
4. **CWE Classification:** CWE-215 (Information Exposure Through Debug Information), CWE-693 (Protection Mechanism Failure), CWE-540 (Inclusion of Sensitive Information in Source Code)
5. **CVSS v3.1 Score & Vector:** 7.5 (High) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `.gitleaks.toml:7-22`
7. **Relevant Code Evidence:**
   ```toml
   # .gitleaks.toml:7-22
   [allowlist]
   description = "Allowlist build artifacts, package dependencies, temporary test caches, and ignored environment files"
   paths = [
       '''^\.next/''',
       '''^node_modules/''',
       '''^backend/venv/''',
       '''^backend/\.env$''',
       '''^\.env\.local$''',
       '''^\.env$''',
       '''^backend/uploads/''',
       '''^\.system_generated/''',
       '''__pycache__''',
       '''\.pytest_cache''',
       '''\.dump$''',
       '''\.pyc$''',
   ]
   ```
8. **Technical Explanation:**
   Gitleaks uses the `[allowlist]` table to suppress secret detection. When a regex matches in `allowlist.paths`, Gitleaks completely skips secret analysis for all commits and diffs affecting that path.
   
   The `.gitleaks.toml` configuration includes `'''^backend/\.env$'''`, `'''^\.env\.local$'''`, and `'''^\.env$'''` in the allowlist. The intended purpose was likely to avoid scanning local uncommitted `.env` files. However, Git and Gitleaks only scan files that are *committed* or *staged* in Git history. If a developer accidentally stages or commits `.env` or `backend/.env` containing a real `GEMINI_API_KEY`, `JWT_SECRET`, or `CREDENTIAL_ENCRYPTION_KEY`, Gitleaks will silently ignore all secrets within those files.
9. **Root Cause:**
   Misunderstanding of Gitleaks allowlist semantics: confusing Git ignore behavior (`.gitignore`) with scanner suppression (`[allowlist] paths`).
10. **Reproducible Attack Scenario (Conceptual):**
    A developer configures production secrets in `backend/.env`. Due to a misconfigured script or accidental `git add -A`, `backend/.env` is staged and committed to a branch. During pre-commit scanning or GitHub Actions CI (`gitleaks git`), Gitleaks encounters `backend/.env`, matches `^backend/\.env$`, and skips scanning. The branch is merged to `main`, publishing live API keys to the repository.
11. **Potential User & Business Impact:**
    Undetected credential exposure, leading to complete database compromise, unauthorized AI model consumption, or account takeover.
12. **Recommended Remediation:**
    Remove `.env` file paths and virtualenv paths from `.gitleaks.toml`:
    ```toml
    [allowlist]
    description = "Allowlist build artifacts, temporary test caches, and non-secret data files"
    paths = [
        '''^\.next/''',
        '''^node_modules/''',
        '''^backend/uploads/''',
        '''^\.system_generated/''',
        '''__pycache__''',
        '''\.pytest_cache''',
    ]
    ```
    Ensure secret scanning always flags credentials, even if located in a file named `.env`.
13. **Verification or Regression Test:**
    Create a temporary test commit on a scratch branch containing a fake high-entropy secret in `.env` and verify that `gitleaks protect --staged` blocks the commit.
14. **Confidence Level & Status:**
    Confirmed. (Verified in `.gitleaks.toml` lines 12-15).

---

### Finding INFRA-04: Permissive Reverse Proxy Forwarding and Header Trust in Production Container (`--forwarded-allow-ips=*`)

1. **Finding ID:** INFRA-04
2. **Vulnerability Name:** Insecure Reverse Proxy Header Trust Permitting Client IP and Protocol Spoofing
3. **Severity:** High
4. **CWE Classification:** CWE-345 (Insufficient Verification of Data Authenticity), CWE-290 (Authentication Bypass by Spoofing)
5. **CVSS v3.1 Score & Vector:** 7.5 (High) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:H/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `backend/Dockerfile:53`
7. **Relevant Code Evidence:**
   ```dockerfile
   # backend/Dockerfile:53
   CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
   ```
8. **Technical Explanation:**
   In `backend/Dockerfile`, the production entrypoint command starts Uvicorn with `--proxy-headers` and `--forwarded-allow-ips=*`.
   
   The `--proxy-headers` flag instructs Uvicorn to parse incoming `X-Forwarded-For` and `X-Forwarded-Proto` headers and use them to populate the client IP address (`request.client.host`) and request scheme (`request.url.scheme`). The `--forwarded-allow-ips=*` argument instructs Uvicorn to trust these headers from **any** upstream IP address, rather than restricting trust to known, trusted reverse proxies (e.g., NGINX, Cloudflare, AWS ALB).
   
   If the container is deployed directly to the internet, or deployed behind an edge proxy that does not strip untrusted client-supplied headers, any client can send:
   ```http
   X-Forwarded-For: 127.0.0.1
   X-Forwarded-Proto: https
   ```
   This allows an attacker to:
   - Spoof their source IP address, bypassing IP-based rate limiting, geo-blocking, or IP allowlisting.
   - Corrupt audit logs with false client IP addresses.
   - Trick application logic relying on `request.url.scheme == "https"` into believing an unencrypted plaintext HTTP connection is secure.
9. **Root Cause:**
   Using wildcard `*` for `--forwarded-allow-ips` as a convenience during local Docker development without overriding it for production deployments.
10. **Reproducible Attack Scenario (Conceptual):**
    An attacker wishes to brute-force authentication endpoints or bypass rate limiting. The attacker issues requests with rotating `X-Forwarded-For: 198.51.100.<random>` headers. Uvicorn accepts the forged header, reporting a different client IP to any rate-limiting middleware or security log on every request.
11. **Potential User & Business Impact:**
    Evasion of rate limits, spoofed audit trails, and potential bypass of security controls that rely on client IP addresses.
12. **Recommended Remediation:**
    Remove `--forwarded-allow-ips=*` from the default `Dockerfile` CMD. Instead, configure it via an environment variable (`FORWARDED_ALLOW_IPS`) that defaults to `127.0.0.1` or explicit internal subnet CIDRs (e.g., `10.0.0.0/8`, `172.16.0.0/12`):
    ```dockerfile
    CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-127.0.0.1}"]
    ```
13. **Verification or Regression Test:**
    Deploy container behind a test proxy. Send an HTTP request with `X-Forwarded-For: 8.8.8.8` directly to Uvicorn port 8000 from an untrusted IP. Confirm that `request.client.host` reflects the actual socket IP and ignores the header.
14. **Confidence Level & Status:**
    Confirmed. (Inspected in `backend/Dockerfile:53`).

---

### Finding INFRA-05: Default Insecure Fallback Credentials and Host Interface Exposure in `docker-compose.yml`

1. **Finding ID:** INFRA-05
2. **Vulnerability Name:** Hardcoded Default Credentials and Unrestricted Host Database Port Binding in Docker Compose
3. **Severity:** High
4. **CWE Classification:** CWE-1188 (Insecure Default Initialization of Resource), CWE-798 (Use of Hard-coded Credentials), CWE-1327 (Binding to an Unrestricted IP Address)
5. **CVSS v3.1 Score & Vector:** 8.1 (High) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `docker-compose.yml:7-11,26-27,31`
7. **Relevant Code Evidence:**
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
         - "5432:5432"
   ...
   # docker-compose.yml:26-27,31
     backend:
       environment:
         DATABASE_URL: postgresql+asyncpg://<POSTGRES_USER>:<POSTGRES_PASSWORD> [at] db:5432/<POSTGRES_DB>
         JWT_SECRET: ${JWT_SECRET:-insecure_dev_jwt_secret_change_in_production_32chars}
         ENVIRONMENT: ${ENVIRONMENT:-development}
   ```
8. **Technical Explanation:**
   `docker-compose.yml` is commonly used for staging, testing, and single-host production deployments. It contains two critical configuration weaknesses:
   - **Default Credentials:** Fallback expressions default `POSTGRES_PASSWORD` to `postgres` and `JWT_SECRET` to `insecure_dev_jwt_secret_change_in_production_32chars`. If `docker compose up` is run on a server without supplying an explicit `.env` file, the system initializes with these known public defaults.
   - **Unrestricted Host Port Binding:** `ports: - "5432:5432"` binds the PostgreSQL port to `0.0.0.0:5432` on the host machine. If the host is a cloud VM (e.g. AWS EC2, DigitalOcean Droplet, GCP Compute Engine) without an external firewall, the database port is accessible to the entire internet with default password `postgres`.
9. **Root Cause:**
   Developer convenience in local orchestration taking precedence over secure-by-default configurations.
10. **Reproducible Attack Scenario (Conceptual):**
    A team launches `docker compose up -d` on a cloud VM for integration testing. An internet scanner probes port 5432, finds PostgreSQL listening, and connects using username `postgres` and password `postgres`. The attacker gains full read/write access to `codebase_ai`, dumping user records, tokens, and code snippets.
11. **Potential User & Business Impact:**
    Complete database compromise, credential exfiltration, data destruction, and unauthorized access to customer source code.
12. **Recommended Remediation:**
    - Restrict the database port binding to `127.0.0.1:5432:5432` or remove the port mapping entirely so PostgreSQL is accessible only within the internal Docker network.
    - Remove insecure fallbacks for sensitive variables in `docker-compose.yml`:
      ```yaml
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?Error: POSTGRES_PASSWORD must be explicitly set}
      JWT_SECRET: ${JWT_SECRET:?Error: JWT_SECRET must be explicitly set}
      ```
13. **Verification or Regression Test:**
    Execute `docker compose config` with empty environment variables. Verify that the Docker CLI aborts with an error requiring secrets to be supplied.
14. **Confidence Level & Status:**
    Confirmed. (Inspected in `docker-compose.yml`).

---

### Finding INFRA-06: Production Validation Bypass via Docker Environment Defaults and Ineffective Insecure Secret Matching

1. **Finding ID:** INFRA-06
2. **Vulnerability Name:** Startup Security Validation Ineffective Against Docker Compose Defaults and Remote DB Strings
3. **Severity:** High
4. **CWE Classification:** CWE-1188 (Insecure Default Initialization of Resource), CWE-693 (Protection Mechanism Failure)
5. **CVSS v3.1 Score & Vector:** 7.4 (High) — `CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:H/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `backend/app/core/config.py:61-70,99-101,120-148`
   - `docker-compose.yml:27,31`
7. **Relevant Code Evidence:**
   From `backend/app/core/config.py:61-70`:
   ```python
   INSECURE_JWT_SECRETS = {
       "your_super_secure_random_string",
       "supersecretkey",
       "secret",
       "changeme",
       "password",
       "your-secret-key",
       "default",
       "123456",
   }
   ```
   From `backend/app/core/config.py:126-128,146-147`:
   ```python
   if len(jwt_secret.strip()) < 32:
       errors.append("JWT_SECRET must be at least 32 characters long in production.")
   if jwt_secret.strip().lower() in INSECURE_JWT_SECRETS:
       errors.append("JWT_SECRET is using an insecure default or placeholder string.")
   ...
   elif "postgres:postgres@localhost" in db_url:
       errors.append("DATABASE_URL is using default postgres:postgres localhost credentials in production.")
   ```
   From `docker-compose.yml:27,31`:
   ```yaml
   JWT_SECRET: ${JWT_SECRET:-insecure_dev_jwt_secret_change_in_production_32chars}
   ENVIRONMENT: ${ENVIRONMENT:-development}
   ```
8. **Technical Explanation:**
   The function `validate_production_configuration()` in `backend/app/core/config.py` was introduced as a defensive control to prevent running production with insecure secrets. However, it contains critical logic gaps:
   - **Environment Guard Bypass:** The validation is gated by:
     ```python
     if env not in ("production", "prod", "audit"):
         return
     ```
     In `docker-compose.yml`, `ENVIRONMENT` defaults to `development` (`${ENVIRONMENT:-development}`). If an administrator deploys the compose stack to a production host without explicitly specifying `ENVIRONMENT=production`, all validation checks are silently skipped.
   - **Secret Matching Blind Spot:** The fallback JWT secret in `docker-compose.yml` is `"insecure_dev_jwt_secret_change_in_production_32chars"`. Its length is 51 characters (satisfying `len >= 32`), and it is **not** present in `INSECURE_JWT_SECRETS`. If someone sets `ENVIRONMENT=production` but forgets to set `JWT_SECRET`, `validate_production_configuration()` does not raise any error and allows the insecure default to pass.
   - **Database Host Blind Spot:** The credential check tests `elif "postgres:postgres@localhost" in db_url:`. In Docker Compose, the database URL defaults to `postgresql+asyncpg://<postgres-credentials> [at] db:5432/codebase_ai` (with `postgres:postgres@db`). Because the host is `@db:5432` rather than `@localhost`, this check evaluates to `False`, allowing the default `postgres:postgres` credentials to pass even in production.
9. **Root Cause:**
   Brittle string-matching heuristics and rigid assumptions that default database hosts are always `localhost`.
10. **Reproducible Attack Scenario (Conceptual):**
    An administrator deploys the container stack to production, setting `ENVIRONMENT=production` in the environment. Because `validate_production_configuration` does not recognize `insecure_dev_jwt_secret_change_in_production_32chars` as insecure and ignores `@db:5432`, the application starts up without error. An attacker inspects the open-source `docker-compose.yml` file, signs a forged JWT using `insecure_dev_jwt_secret_change_in_production_32chars`, and achieves instant administrator access.
11. **Potential User & Business Impact:**
    Complete authentication bypass, token forgery, unauthorized access to all user accounts and indexed repositories.
12. **Recommended Remediation:**
    - Add the docker-compose default string to `INSECURE_JWT_SECRETS`:
      ```python
      INSECURE_JWT_SECRETS.add("insecure_dev_jwt_secret_change_in_production_32chars")
      ```
    - Check Shannon entropy or forbid substrings containing `"insecure"`, `"dev"`, `"change_in_production"`, `"test"`.
    - Change the database URL check to match the credential pattern regardless of hostname:
      ```python
      if "postgres:postgres@" in db_url:
          errors.append("DATABASE_URL is using default postgres:postgres credentials in production.")
      ```
13. **Verification or Regression Test:**
    Write a unit test in `backend/tests/test_config_validation.py` that passes `JWT_SECRET="insecure_dev_jwt_secret_change_in_production_32chars"` and `DATABASE_URL="postgresql+asyncpg://<postgres-credentials> [at] db:5432/codebase_ai"` with `ENVIRONMENT="production"`. Assert that `validate_production_configuration()` raises `RuntimeError`.
14. **Confidence Level & Status:**
    Confirmed. (Verified through code review of `backend/app/core/config.py` and `docker-compose.yml`).

---

### Finding INFRA-07: Automatic Insecure `.env` Generation from Example Template in Non-Production Runtimes

1. **Finding ID:** INFRA-07
2. **Vulnerability Name:** Automatic `.env` Creation Copies Insecure Defaults to Persistent Filesystem
3. **Severity:** Medium
4. **CWE Classification:** CWE-1188 (Insecure Default Initialization of Resource), CWE-540 (Inclusion of Sensitive Information in Source Code)
5. **CVSS v3.1 Score & Vector:** 5.3 (Medium) — `CVSS:3.1/AV:L/AC:L/PR:N/UI:N/S:U/C:L/I:L/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `backend/app/main.py:8-15`
7. **Relevant Code Evidence:**
   ```python
   # backend/app/main.py:8-15
   env_name = os.environ.get("ENVIRONMENT", "development").lower()
   if env_name not in ("production", "prod"):
       env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
       env_example_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env.example")
       if not os.path.exists(env_path) and os.path.exists(env_example_path):
           shutil.copy(env_example_path, env_path)
           print("Created .env from .env.example")
   ```
8. **Technical Explanation:**
   At application module import time, `backend/app/main.py` checks if `ENVIRONMENT` is anything other than `"production"` or `"prod"` (including staging, dev, local, test, or unset). If no `.env` file exists, it copies `backend/.env.example` directly to `backend/.env`.
   
   This automated copy behavior has multiple security side effects:
   - It silently generates a persistent file on disk containing weak placeholder secrets (`your_super_secure_random_string`, `postgres:postgres`).
   - If an engineer runs the backend locally or in a staging environment to test something, a `.env` file is created. If the engineer later promotes the container or disk image, the generated `.env` file remains on disk and overrides system environment variables.
   - If developers create automated builds or staging containers, `backend/.env` may be inadvertently packaged into Docker build contexts or backups.
9. **Root Cause:**
   Developer onboarding shortcut implemented directly in application entrypoint code instead of via setup scripts (`setup.sh` / `make init`).
10. **Reproducible Attack Scenario (Conceptual):**
    A staging container is booted without pre-provisioned environment variables. `main.py` runs and copies `.env.example` to `.env`. An admin later adjusts external environment variables in the container orchestrator, but Pydantic's `SettingsConfigDict(env_file=".env")` reads the created `.env` file on disk, overriding orchestrator settings with insecure defaults.
11. **Potential User & Business Impact:**
    Silent retention of insecure configurations across environment boundaries and accidental leakage of static defaults.
12. **Recommended Remediation:**
    Remove automatic file copying from `backend/app/main.py`. The application should fail fast or log an error informing the developer to manually create their `.env` file from `.env.example`:
    ```python
    if not os.path.exists(env_path):
        logger.warning("No .env file found. Ensure environment variables are configured or copy .env.example to .env.")
    ```
13. **Verification or Regression Test:**
    Delete `backend/.env`, set `ENVIRONMENT=development`, and import `app.main`. Verify that no new `.env` file is generated on disk.
14. **Confidence Level & Status:**
    Confirmed. (Inspected in `backend/app/main.py:8-15`).

---

### Finding INFRA-08: Complete Absence of HTTP Security Headers Across FastAPI and Next.js Runtimes

1. **Finding ID:** INFRA-08
2. **Vulnerability Name:** Missing Standard Security Headers (CSP, HSTS, X-Content-Type-Options, X-Frame-Options)
3. **Severity:** Medium
4. **CWE Classification:** CWE-693 (Protection Mechanism Failure), CWE-1021 (Improper Restriction of Rendered UI Layers or Frames), CWE-16 (Configuration)
5. **CVSS v3.1 Score & Vector:** 6.5 (Medium) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:L/I:L/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `backend/app/main.py:110-128`
   - `next.config.ts:1-8`
7. **Relevant Code Evidence:**
   From `backend/app/main.py:110-128`:
   ```python
   # CORS middleware
   app.add_middleware(
       CORSMiddleware,
       allow_origins=[origin.strip() for origin in settings.CORS_ORIGINS.split(',')],
       allow_credentials=True,
       allow_methods=["*"],
       allow_headers=["*"],
   )
   app.add_middleware(RequestIDMiddleware)
   ```
   From `next.config.ts:1-8`:
   ```typescript
   import type { NextConfig } from "next";

   const nextConfig: NextConfig = {
     reactStrictMode: true,
     poweredByHeader: false,
   };

   export default nextConfig;
   ```
8. **Technical Explanation:**
   Neither the FastAPI backend nor the Next.js frontend emits standard HTTP security headers:
   - **`Strict-Transport-Security` (HSTS):** Missing on both tiers. Users connecting over plaintext HTTP are vulnerable to SSL-stripping and man-in-the-middle attacks.
   - **`Content-Security-Policy` (CSP):** Missing on both tiers. Without a robust CSP, any Cross-Site Scripting (XSS) vulnerability (such as those catalogued in `dompurify` or React components) can execute arbitrary JavaScript, exfiltrate localStorage tokens, or issue unauthorized requests.
   - **`X-Content-Type-Options: nosniff`:** Missing on both tiers. Browsers may MIME-sniff response bodies, potentially treating untrusted user uploads (e.g. text/code snippets) as executable HTML or script.
   - **`X-Frame-Options` / `frame-ancestors`:** Missing on both tiers. The frontend can be embedded inside arbitrary malicious `<iframe>` tags, enabling Clickjacking attacks against authenticated sessions.
   - **`Referrer-Policy`:** Missing on both tiers. Outbound links may leak internal URLs or sensitive route parameters in the `Referer` header.
   - **`Permissions-Policy`:** Missing on frontend. Unused browser APIs (camera, microphone, geolocation) are not explicitly restricted.
9. **Root Cause:**
   Absence of a centralized security headers middleware in FastAPI and omission of the `headers()` configuration block in `next.config.ts`.
10. **Reproducible Attack Scenario (Conceptual):**
    An attacker sets up a malicious site `evil-phish.com` and embeds `https://codebase-ai.example.com/settings` within an invisible `<iframe>`. The attacker lures an authenticated user to the page and aligns a benign "Click here" button with the application's "Delete Account" or "Revoke API Key" button. The user clicks, triggering the underlying state change via clickjacking.
11. **Potential User & Business Impact:**
    Clickjacking exploitation, credential theft via XSS amplification, and exposure to SSL stripping attacks.
12. **Recommended Remediation:**
    - **In `next.config.ts`:** Add a security `headers()` async method:
      ```typescript
      const nextConfig: NextConfig = {
        reactStrictMode: true,
        poweredByHeader: false,
        async headers() {
          return [
            {
              source: "/:path*",
              headers: [
                { key: "X-DNS-Prefetch-Control", value: "on" },
                { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
                { key: "X-Frame-Options", value: "DENY" },
                { key: "X-Content-Type-Options", value: "nosniff" },
                { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
                { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
                {
                  key: "Content-Security-Policy",
                  value: "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self' data:; connect-src 'self' http://localhost:8000 https:;",
                },
              ],
            },
          ];
        },
      };
      ```
    - **In `backend/app/main.py`:** Add a custom middleware or Starlette middleware injecting:
      ```python
      @app.middleware("http")
      async def add_security_headers(request, call_next):
          response = await call_next(request)
          response.headers["X-Content-Type-Options"] = "nosniff"
          response.headers["X-Frame-Options"] = "DENY"
          response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
          response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
          return response
      ```
13. **Verification or Regression Test:**
    Execute `curl -I http://localhost:3000` and `curl -I http://localhost:8000/health`. Verify that `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Strict-Transport-Security` are returned in the response headers.
14. **Confidence Level & Status:**
    Confirmed. (Inspected `next.config.ts` and `backend/app/main.py`).

---

### Finding INFRA-09: Loose Version Constraints and Missing Cryptographic Hash Pinning in Python Dependencies

1. **Finding ID:** INFRA-09
2. **Vulnerability Name:** Unpinned Python Dependencies and Deprecated Upstream Libraries in Runtime Manifest
3. **Severity:** Medium
4. **CWE Classification:** CWE-1395 (Use of Vulnerable Third-Party Component), CWE-1104 (Use of Unmaintained Third Party Components)
5. **CVSS v3.1 Score & Vector:** 6.5 (Medium) — `CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:L/I:H/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `backend/requirements.txt:1-15`
   - `backend/Dockerfile:12`
7. **Relevant Code Evidence:**
   ```text
   # backend/requirements.txt:1-15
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
   ```
8. **Technical Explanation:**
   `backend/requirements.txt` presents three distinct supply-chain risks:
   - **Loose Version Constraints (`>=`):** 13 of 14 dependencies specify loose minimum bounds without maximum boundaries (`>=0.111.0`). When Docker builds run (`pip install -r requirements.txt`), `pip` resolves and installs whatever the latest release on PyPI happens to be. A breaking change or compromised release published upstream will be pulled immediately into production builds.
   - **Lack of Cryptographic Hash Pinning:** No lockfile (e.g. `requirements.lock` generated by `pip-tools` or `poetry.lock`) or SHA256 hashes (`--hash=sha256:...`) are enforced. This leaves the deployment vulnerable to dependency confusion, mirror tampering, or malicious package replacement.
   - **Deprecated Upstream Libraries:**
     - `python-jose` has been abandoned since 2021 and suffers from unpatched algorithmic confusion vulnerabilities.
     - `passlib` has been unmaintained since 2020 and has known incompatibilities with modern `bcrypt` releases (e.g. `bcrypt>=4.0.0`).
   - **Test Tooling in Production Image:** `pytest` and `pytest-asyncio` are included in the base `requirements.txt` and installed into the production runtime container, unnecessarily expanding the attack surface.
9. **Root Cause:**
   Ad-hoc dependency specification without a modern lockfile workflow (`pip-compile`, `poetry`, or `uv`).
10. **Reproducible Attack Scenario (Conceptual):**
    A maintainer account for an unpinned transitive dependency (e.g. a sub-dependency of `uvicorn` or `alembic`) is hijacked via credential stuffing on PyPI. The attacker publishes version `x.y.z+1` containing a malicious reverse shell. The next CI/CD container build automatically downloads and executes the compromised package during `pip install`.
11. **Potential User & Business Impact:**
    Supply chain compromise, non-reproducible deployments, and unexpected production breakage due to breaking upstream updates.
12. **Recommended Remediation:**
    - Separate test dependencies into `backend/requirements-dev.txt`.
    - Adopt `pip-tools` or `uv` to generate a fully locked and hashed manifest `backend/requirements.lock`:
      ```bash
      pip-compile --generate-hashes requirements.in -o requirements.lock
      ```
    - Replace abandoned `python-jose` with `pyjwt[crypto]` and `passlib` with direct `bcrypt` calls.
13. **Verification or Regression Test:**
    Verify that `pip install --no-deps --require-hashes -r requirements.lock` installs cleanly and rejects any modified wheel or unpinned dependency.
14. **Confidence Level & Status:**
    Confirmed. (Inspected `backend/requirements.txt`).

---

### Finding INFRA-10: Unpinned Base Image Digests and Mutable Tags in Container Build Pipeline

1. **Finding ID:** INFRA-10
2. **Vulnerability Name:** Mutable Base Image Tag Usage Without Cryptographic Digest Pinning
3. **Severity:** Low
4. **CWE Classification:** CWE-829 (Inclusion of Functionality from Untrusted Control Sphere), CWE-1395 (Use of Vulnerable Third-Party Component)
5. **CVSS v3.1 Score & Vector:** 4.0 (Low) — `CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:N/I:L/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `backend/Dockerfile:2,15`
7. **Relevant Code Evidence:**
   ```dockerfile
   # backend/Dockerfile:2,15
   FROM python:3.10-slim as builder
   ...
   FROM python:3.10-slim
   ```
8. **Technical Explanation:**
   Both the `builder` stage and runtime stage in `backend/Dockerfile` inherit from `python:3.10-slim`.
   
   The tag `python:3.10-slim` is mutable. Upstream maintainers at Docker Hub frequently update the tag to point to newer underlying Debian snapshots, patch releases, or base utility updates. Because the tag is mutable:
   - Builds performed on different dates or machines may pull completely different Debian package sets and base Python binaries.
   - If an upstream upstream base image is compromised or an unintentional regression is introduced, the build pipeline will ingest it automatically.
9. **Root Cause:**
   Relying on floating Docker tags rather than immutable SHA256 digest references.
10. **Reproducible Attack Scenario (Conceptual):**
    An attacker compromises the Docker Hub registry or upstream Python image publishing pipeline, replacing the layer for `python:3.10-slim` with a backdoored image. The CI/CD runner pulls the new layer during the next scheduled build, baking the backdoor into the production artifact.
11. **Potential User & Business Impact:**
    Non-deterministic builds, inability to audit base image provenance, and supply chain exposure.
12. **Recommended Remediation:**
    Pin base images to their immutable SHA256 content digests:
    ```dockerfile
    FROM python:3.10-slim@sha256:4a02e604f3db... as builder
    ...
    FROM python:3.10-slim@sha256:4a02e604f3db...
    ```
13. **Verification or Regression Test:**
    Execute `docker build backend/` and verify that Docker inspect displays the exact pinned digest hash.
14. **Confidence Level & Status:**
    Confirmed. (Inspected `backend/Dockerfile:2,15`).

---

### Finding INFRA-11: Extraneous Network Binaries (`curl`) and Excessive Workspace Permissions in Runtime Container

1. **Finding ID:** INFRA-11
2. **Vulnerability Name:** Unnecessary Network Utilities and Overly Permissive Application Directory Ownership
3. **Severity:** Low
4. **CWE Classification:** CWE-250 (Execution with Unnecessary Privileges), CWE-732 (Incorrect Permission Assignment)
5. **CVSS v3.1 Score & Vector:** 3.3 (Low) — `CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:L/I:N/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `backend/Dockerfile:19-22,37-38`
7. **Relevant Code Evidence:**
   ```dockerfile
   # backend/Dockerfile:19-22
   RUN apt-get update && apt-get install -y --no-install-recommends \
       libpq5 \
       curl \
       && rm -rf /var/lib/apt/lists/*
   ...
   # backend/Dockerfile:37-38
   RUN mkdir -p /app/uploads && \
       chown -R appuser:appgroup /app /home/appuser
   ```
8. **Technical Explanation:**
   - **Extraneous Binary (`curl`):** The runtime container installs `curl` solely to execute the Docker healthcheck (`HEALTHCHECK CMD curl -f http://localhost:8000/health`). Living-off-the-land utilities like `curl` are the primary tools used by attackers post-exploitation to download secondary payloads, initiate reverse shells, and exfiltrate credentials.
   - **Overly Permissive Ownership:** The build executes `chown -R appuser:appgroup /app`. This grants the unprivileged user `appuser` write access to the entire application code directory (`/app/app/`, `/app/alembic/`, `/app/alembic.ini`). The only directory requiring write permissions is `/app/uploads`. If an attacker achieves code execution (e.g. via an arbitrary file write or template injection), they can modify Python source files or Alembic migrations directly in the running container.
9. **Root Cause:**
   Convenience of broad ownership assignment (`chown -R /app`) and reliance on external shell binaries for health checking instead of built-in Python utilities.
10. **Reproducible Attack Scenario (Conceptual):**
    An attacker discovers an arbitrary file write vulnerability in an upload handler. Because `/app/app/` is owned by `appuser`, the attacker overwrites `backend/app/main.py` with malicious code that captures all passwords on login. If `/app/app/` were read-only, the write attempt would be blocked by the operating system kernel with `EACCES` (Permission Denied).
11. **Potential User & Business Impact:**
    Container persistence, runtime code tampering, and heightened risk of lateral network exfiltration post-compromise.
12. **Recommended Remediation:**
    - Use Python's built-in `urllib.request` for the container healthcheck instead of installing `curl`:
      ```dockerfile
      HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
          CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1
      ```
    - Retain root ownership for `/app` and `/app/app`, granting write ownership *only* to `/app/uploads`:
      ```dockerfile
      RUN mkdir -p /app/uploads && \
          chown -R appuser:appgroup /app/uploads /home/appuser
      ```
13. **Verification or Regression Test:**
    Enter the running container as `appuser` and attempt `touch /app/app/test.py`. Verify that the shell responds with `Permission denied`.
14. **Confidence Level & Status:**
    Confirmed. (Inspected `backend/Dockerfile:19-22,37-38`).

---

### Finding INFRA-12: Missing Container Resource Limits Enabling Host Resource Exhaustion

1. **Finding ID:** INFRA-12
2. **Vulnerability Name:** Omission of CPU and Memory Limits in Docker Compose Services
3. **Severity:** Low
4. **CWE Classification:** CWE-770 (Allocation of Resources Without Limits or Throttling), CWE-400 (Uncontrolled Resource Consumption)
5. **CVSS v3.1 Score & Vector:** 5.3 (Medium) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:L`
6. **Exact Affected Files & Line Numbers:**
   - `docker-compose.yml:3-43`
7. **Relevant Code Evidence:**
   ```yaml
   # docker-compose.yml:3-43
   services:
     db:
       image: pgvector/pgvector:pg15
       # No deploy or resource limit block
     backend:
       build:
         context: ./backend
         dockerfile: Dockerfile
       # No deploy or resource limit block
   ```
8. **Technical Explanation:**
   In `docker-compose.yml`, neither the `db` service nor the `backend` service configures CPU or memory boundaries (`deploy.resources.limits`).
   
   Without resource limits:
   - A single memory-intensive operation (e.g. generating embeddings for a massive repository, indexing a large zip file, or building an IVFFlat/HNSW vector index) can consume all available RAM on the host machine.
   - When host memory is exhausted, the Linux Out-Of-Memory (OOM) killer indiscriminately terminates processes, frequently killing the Docker daemon, SSH daemon, or host database services.
9. **Root Cause:**
   Resource limits were omitted in the compose template during development.
10. **Reproducible Attack Scenario (Conceptual):**
    An authenticated or unauthenticated attacker repeatedly triggers repository indexing on large multipart files or submits concurrent large embedding queries. The backend process consumes gigabytes of RAM until the host kernel invokes the OOM killer, bringing down the entire host and causing service downtime.
11. **Potential User & Business Impact:**
    Host-wide denial of service, database corruption during ungraceful process termination, and operational downtime.
12. **Recommended Remediation:**
    Define resource limits under `deploy.resources.limits` in `docker-compose.yml`:
    ```yaml
    services:
      db:
        deploy:
          resources:
            limits:
              cpus: '2.0'
              memory: 2048M
      backend:
        deploy:
          resources:
            limits:
              cpus: '2.0'
              memory: 2048M
    ```
13. **Verification or Regression Test:**
    Run `docker stats` during heavy load testing to verify that memory consumption is capped at 2GB and does not exceed host allocations.
14. **Confidence Level & Status:**
    Confirmed. (Inspected `docker-compose.yml`).

---

### Finding INFRA-13: Healthcheck Semantic Discrepancy Between Containerfile and Orchestrator

1. **Finding ID:** INFRA-13
2. **Vulnerability Name:** Mismatch Between Dockerfile Healthcheck (`/health`) and Compose Healthcheck (`/ready`)
3. **Severity:** Informational
4. **CWE Classification:** CWE-1188 (Insecure Default Initialization of Resource)
5. **CVSS v3.1 Score & Vector:** 0.0 (Informational)
6. **Exact Affected Files & Line Numbers:**
   - `backend/Dockerfile:50-51`
   - `docker-compose.yml:38`
   - `backend/app/main.py:134-160`
7. **Relevant Code Evidence:**
   From `backend/Dockerfile:50-51`:
   ```dockerfile
   HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
       CMD curl -f http://localhost:8000/health || exit 1
   ```
   From `docker-compose.yml:38`:
   ```yaml
   healthcheck:
     test: ["CMD", "curl", "-f", "http://localhost:8000/ready"]
   ```
   From `backend/app/main.py:134-150`:
   ```python
   @app.get("/health")
   async def health_check():
       return {"status": "ok"} # Shallow liveness check

   @app.get("/ready")
   async def readiness_check():
       # Deep readiness probe: tests SELECT 1 against database
   ```
8. **Technical Explanation:**
   `backend/app/main.py` defines two distinct probe endpoints:
   - `/health`: A shallow liveness check that returns `{"status": "ok"}` unconditionally as long as Uvicorn can dispatch an HTTP request.
   - `/ready`: A deep readiness check that actively executes `SELECT 1` against PostgreSQL with a bounded 3.0-second timeout.
   
   The `Dockerfile` defines a default `HEALTHCHECK` pointing to `/health`. However, `docker-compose.yml` overrides this with `/ready`. If the container is deployed outside of Docker Compose (for example, in AWS ECS, Google Cloud Run, Nomad, or standalone `docker run`), the orchestrator defaults to the Dockerfile's `/health` check. In this scenario, if PostgreSQL fails or network connectivity drops, the container continues to report healthy even though every API route fails with database errors.
9. **Root Cause:**
   Inconsistent probe endpoint alignment between standalone container metadata and compose orchestration.
10. **Reproducible Attack Scenario (Conceptual):**
    During an infrastructure outage or database partition, an autoscaling group or cloud container service checks the container's default Dockerfile health probe. Because `/health` returns 200 OK, the orchestrator routes incoming user traffic to the broken instance instead of replacing it or shifting traffic to healthy replicas.
11. **Potential User & Business Impact:**
    Prolonged silent failure during database outages, degraded user experience, and delayed automated recovery.
12. **Recommended Remediation:**
    Align the `Dockerfile` default health check with `/ready`:
    ```dockerfile
    HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
        CMD curl -f http://localhost:8000/ready || exit 1
    ```
13. **Verification or Regression Test:**
    Stop PostgreSQL and run `docker run` on the backend container. Confirm that the container enters an `unhealthy` state within 3 intervals.
14. **Confidence Level & Status:**
    Confirmed. (Inspected `backend/Dockerfile` line 51 and `docker-compose.yml` line 38).

---

### Finding INFRA-14: Absence of Automated Dependency and Container Security Scanners in CI/CD

1. **Finding ID:** INFRA-14
2. **Vulnerability Name:** CI/CD Automation Lacks Automated Vulnerability and Container Security Scanning
3. **Severity:** Medium
4. **CWE Classification:** CWE-1395 (Use of Vulnerable Third-Party Component), CWE-693 (Protection Mechanism Failure)
5. **CVSS v3.1 Score & Vector:** 5.3 (Medium) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:N/A:N`
6. **Exact Affected Files & Line Numbers:**
   - `.github/workflows/secret-scanning.yml:1-55`
7. **Relevant Code Evidence:**
   ```yaml
   # .github/workflows/secret-scanning.yml:17-55
   jobs:
     gitleaks:
       name: Gitleaks Security Scan
       runs-on: ubuntu-latest
       steps:
         # Only runs gitleaks and scripts/secret_scan.py
         - name: Run Gitleaks PR / Commit Scan
         ...
         - name: Run Gitleaks Push / Full History Scan
   ```
8. **Technical Explanation:**
   The repository's only automated GitHub Actions workflow is `.github/workflows/secret-scanning.yml`. This workflow performs secret detection via Gitleaks and `scripts/secret_scan.py`.
   
   The pipeline completely lacks:
   - **Node.js Dependency Auditing:** No step runs `npm audit` or checks `package-lock.json` against GitHub Advisory Database.
   - **Python Dependency Auditing:** No step runs `pip-audit`, `safety`, or `osv-scanner` on `backend/requirements.txt`.
   - **Container Scanning:** No step scans `backend/Dockerfile` or built container images using tools such as `trivy`, `grype`, or Docker Scout.
   - **Static Application Security Testing (SAST):** No automated CodeQL, Semgrep, or Bandit scanning is integrated into PR gates.
   
   Because dependency scanning is absent in CI, all 25 vulnerabilities catalogued in `npm audit` (including Critical RCEs in Next.js) were committed to the repository and progressed through to release candidates without triggering any CI pipeline failure.
9. **Root Cause:**
   CI pipeline scope was restricted to secret scanning without expanding to full DevSecOps dependency and container gating.
10. **Reproducible Attack Scenario (Conceptual):**
    A developer introduces a vulnerable third-party package or upgrades a library to a version containing a known CVE. The developer opens a pull request. The CI workflow passes green because Gitleaks finds no secrets. The PR is merged, introducing known exploitable vulnerabilities into production.
11. **Potential User & Business Impact:**
    Regression into vulnerable dependency states, zero automated visibility into newly published CVEs affecting platform dependencies.
12. **Recommended Remediation:**
    Expand `.github/workflows` to include an automated dependency audit job in PRs:
    ```yaml
    name: Dependency Audit
    on: [push, pull_request]
    jobs:
      npm-audit:
        runs-on: ubuntu-latest
        steps:
          - uses: actions/checkout@v4
          - uses: actions/setup-node@v4
            with:
              node-version: 20
          - run: npm audit --audit-level=high

      pip-audit:
        runs-on: ubuntu-latest
        steps:
          - uses: actions/checkout@v4
          - uses: actions/setup-python@v5
            with:
              python-version: '3.10'
          - run: |
              pip install pip-audit
              pip-audit -r backend/requirements.txt
    ```
13. **Verification or Regression Test:**
    Trigger a workflow dispatch on a test PR containing a package with a known vulnerability and confirm that the GitHub Actions job fails with exit code 1.
14. **Confidence Level & Status:**
    Confirmed. (Inspected `.github/workflows/secret-scanning.yml`).

---

### Finding INFRA-15: High-Severity Denial of Service and Path Traversal Vulnerabilities in Frontend Build Dependencies

1. **Finding ID:** INFRA-15
2. **Vulnerability Name:** Multiple High-Severity Vulnerabilities in Transitive Frontend Build Tooling (`postcss`, `sharp`, `brace-expansion`, `source-map-js`, `js-yaml`, `nanoid`)
3. **Severity:** High
4. **CWE Classification:** CWE-22 (Path Traversal), CWE-400 (Uncontrolled Resource Consumption), CWE-407 (Algorithmic Complexity), CWE-1395 (Use of Vulnerable Third-Party Component)
5. **CVSS v3.1 Score & Vector:** 7.5 (High) — `CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H`
6. **Exact Affected Files & Line Numbers:**
   - `package.json:39-40`
   - `package-lock.json`
7. **Relevant Code Evidence:**
   From `npm audit --json` results:
   ```json
   {
     "postcss": {
       "version": "8.4.31",
       "advisories": [
         "GHSA-r28c-9q8g-f849", // Path traversal in source map auto-loading (.map disclosure)
         "GHSA-6g55-p6wh-862q", // Arbitrary file read via sourceMappingURL
         "GHSA-qx2v-qp2m-jg93"  // XSS via unescaped </style>
       ]
     },
     "sharp": {
       "version": "0.34.5",
       "advisories": [
         "GHSA-f88m-g3jw-g9cj", // Memory corruption in libvips
         "GHSA-wq5f-xc86-pv6w"  // Use-after-free in librsvg (CVE-2026-96889)
       ]
     },
     "brace-expansion": {
       "version": "1.1.15",
       "advisories": [
         "GHSA-3jxr-9vmj-r5cp", // Exponential-time CPU DoS
         "GHSA-mh99-v99m-4gvg", // Unbounded expansion length OOM crash
         "GHSA-qhr7-859c-m2p7"  // Stack exhaustion recursion
       ]
     },
     "source-map-js": {
       "version": "1.2.1",
       "advisories": [
         "GHSA-68fv-2mgg-jv7q"  // Event-loop DoS via indexed source-map offsets
       ]
     },
     "js-yaml": {
       "version": "4.2.0",
       "advisories": [
         "GHSA-52cp-r559-cp3m"  // Quadratic CPU consumption in merge-key chains
       ]
     },
     "nanoid": {
       "version": "3.3.15",
       "advisories": [
         "GHSA-28wg-ghj8-5hjv"  // Infinite loop in non-secure generators
       ]
     }
   }
   ```
8. **Technical Explanation:**
   In addition to framework-level vulnerabilities in `next`, the frontend dependency tree includes several high-severity security defects in utility and build tooling:
   - **`postcss` Path Traversal (`GHSA-r28c-9q8g-f849`):** PostCSS automatically loads source maps referenced in `/*# sourceMappingURL=... */` comments. When processing untrusted CSS inputs, an attacker can specify path traversal characters (`../`) to cause PostCSS to read and disclose arbitrary `.map` files or sensitive system files.
   - **`sharp` Native Library Vulnerabilities (`GHSA-f88m-g3jw-g9cj`, `GHSA-wq5f-xc86-pv6w`):** Sharp bundles pre-compiled binaries of `libvips` and `librsvg`. Vulnerabilities in these C libraries include use-after-free conditions and heap memory corruptions that can crash worker threads or lead to remote code execution during image transformations.
   - **Denial of Service via Algorithmic Complexity:**
     - `brace-expansion`: Exponential time complexity on crafted nested braces causes Node.js event-loop freeze or OOM process termination.
     - `source-map-js`: Processing crafted indexed source maps triggers an infinite event-loop block, rendering the server unresponsive.
     - `js-yaml`: Recursive merge keys cause quadratic CPU spikes during YAML parsing.
9. **Root Cause:**
   Outdated transitive dependencies locked in `package-lock.json` through direct dependencies (`postcss: "^8"`, `tailwindcss: "^3.4.17"`).
10. **Reproducible Attack Scenario (Conceptual):**
    If the application accepts user-supplied markdown, themes, or CSS containing crafted source-map URLs or nested brace expansions, parsing these inputs on the server causes 100% CPU utilization across the Node.js event loop, preventing all other users from loading pages or completing actions.
11. **Potential User & Business Impact:**
    Frontend denial of service, event-loop starvation, information disclosure via source-map traversal, and potential native crashes in image processing pipelines.
12. **Recommended Remediation:**
    - Run `npm audit fix` or update direct build dependencies in `package.json`:
      ```bash
      npm update postcss sharp brace-expansion source-map-js
      ```
    - Use npm `overrides` in `package.json` to enforce patched versions across transitive dependencies:
      ```json
      "overrides": {
        "postcss": ">=8.5.18",
        "sharp": ">=0.35.5",
        "source-map-js": ">=1.2.2",
        "brace-expansion": ">=2.0.2",
        "js-yaml": ">=4.2.1"
      }
      ```
13. **Verification or Regression Test:**
    Execute `npm audit` and assert that zero High severity vulnerabilities remain in the dependency tree.
14. **Confidence Level & Status:**
    Confirmed. (Verified via `npm audit --json` and `package-lock.json`).

---

## Strategic Remediation Roadmap

The identified vulnerabilities should be addressed in three prioritized phases to ensure immediate containment of remote exploitation vectors followed by structural hardening of deployment pipelines.

```mermaid
flowchart TD
    subgraph Phase1["Phase 1: Immediate Containment (P0 — 24 to 48 Hours)"]
        P1_1["Upgrade next to >=15.5.29<br/>(INFRA-01)"]
        P1_2["Untrack backend/venv from Git<br/>(INFRA-02)"]
        P1_3["Remove .env from Gitleaks Allowlist<br/>(INFRA-03)"]
        P1_4["Remove --forwarded-allow-ips=*<br/>(INFRA-04)"]
        P1_5["Bind DB to 127.0.0.1 in Compose<br/>(INFRA-05)"]
    end

    subgraph Phase2["Phase 2: Configuration & Validation Hardening (P1 — 1 to 2 Weeks)"]
        P2_1["Harden validate_production_configuration<br/>(INFRA-06)"]
        P2_2["Eliminate automatic .env copying<br/>(INFRA-07)"]
        P2_3["Implement HTTP Security Headers<br/>(INFRA-08)"]
        P2_4["Pin and Lock Python Dependencies<br/>(INFRA-09)"]
        P2_5["Add npm/pip/trivy Audits to CI<br/>(INFRA-14)"]
    end

    subgraph Phase3["Phase 3: Container & Host Resilience (P2 — 2 to 4 Weeks)"]
        P3_1["Pin Base Image Digests<br/>(INFRA-10)"]
        P3_2["Remove curl & Restrict App Permissions<br/>(INFRA-11)"]
        P3_3["Apply CPU and Memory Limits<br/>(INFRA-12)"]
        P3_4["Align Container Healthcheck with /ready<br/>(INFRA-13)"]
        P3_5["Remediate Transitive Build CVEs<br/>(INFRA-15)"]
    end

    Phase1 --> Phase2
    Phase2 --> Phase3
```

### Phase 1: Immediate Containment (P0 — 24 to 48 Hours)
1. **Remediate Next.js Vulnerabilities (INFRA-01):** Upgrade `next` and `eslint-config-next` to `>=15.5.29` to patch the critical RCE in Image Optimization and SSRF in Server Actions.
2. **Purge Tracked Virtual Environment from Git (INFRA-02):** Execute `git rm -r --cached backend/venv/` and commit the change to eliminate 3,256 unvetted binaries from version control.
3. **Fix Gitleaks Allowlist (INFRA-03):** Remove `^\.env$`, `^backend/\.env$`, and `^\.env\.local$` from `.gitleaks.toml` so future secret leaks in environment files are flagged.
4. **Harden Reverse Proxy Forwarding (INFRA-04):** Remove `--forwarded-allow-ips=*` from `backend/Dockerfile` to prevent client IP and HTTPS protocol spoofing.
5. **Secure Docker Compose Ports & Passwords (INFRA-05):** Bind PostgreSQL port `5432` to `127.0.0.1:5432:5432` in `docker-compose.yml` and replace fallback defaults with mandatory environment checks.

### Phase 2: Configuration & Validation Hardening (P1 — 1 to 2 Weeks)
1. **Strengthen Production Startup Validation (INFRA-06):** Update `validate_production_configuration()` to detect `insecure_dev_jwt_secret_change_in_production_32chars` and match generic `postgres:postgres@` database URLs.
2. **Remove Auto-Generated `.env` Files (INFRA-07):** Remove `shutil.copy` logic from `backend/app/main.py`. Require manual configuration via setup scripts.
3. **Deploy HTTP Security Headers (INFRA-08):** Configure HSTS, CSP, X-Frame-Options, and X-Content-Type-Options across both Next.js (`next.config.ts`) and FastAPI (`app/main.py`).
4. **Lock and Hash Python Dependencies (INFRA-09):** Generate `requirements.lock` with pinned versions and SHA256 hashes using `pip-tools` or `uv`. Remove `pytest` from the production image.
5. **Automate Security Scans in CI/CD (INFRA-14):** Integrate `npm audit` and `pip-audit` into `.github/workflows/secret-scanning.yml` to fail PR builds on high or critical vulnerabilities.

### Phase 3: Container & Host Resilience (P2 — 2 to 4 Weeks)
1. **Pin Base Image Digests (INFRA-10):** Update `backend/Dockerfile` to pin immutable SHA256 digests for `python:3.10-slim`.
2. **Strip Living-off-the-Land Binaries (INFRA-11):** Remove `curl` from the runtime container image and change ownership of `/app/app` to read-only for `appuser`.
3. **Enforce Container Resource Limits (INFRA-12):** Configure CPU and memory constraints under `deploy.resources.limits` in `docker-compose.yml`.
4. **Align Probes (INFRA-13):** Point `backend/Dockerfile`'s default `HEALTHCHECK` to `/ready` for deep dependency validation.
5. **Remediate Transitive Build Vulnerabilities (INFRA-15):** Apply npm `overrides` in `package.json` to resolve advisories in `postcss`, `sharp`, `source-map-js`, and `brace-expansion`.

---
*End of Report — Agent 5: Infrastructure, Dependencies and Deployment Specialist*
