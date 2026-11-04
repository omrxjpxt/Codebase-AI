# Automated Static Security Testing (Phase 2 Report)

**Date**: 2026-11-04  
**Audit Scope**: CodeBase AI Repository (Root & Workspaces)  
**Execution Mode**: Strict Read-Only Static Analysis  

---

## 1. Scanner Availability Matrix

| Tool | Status | Version | Execution Summary |
| :--- | :--- | :--- | :--- |
| **npm audit** | Available | 11.16.0 | Scanned `package.json` / `package-lock.json` in root workspace |
| **gitleaks** | Available | 8.30.1 | Full historical Git commit scan with redaction enabled |
| **scripts/secret_scan.py** | Available | Custom v1.0 | Scanned tracked repository files against forbidden patterns |
| **pip-audit** | Unavailable | N/A | Not installed in system or backend virtualenv |
| **safety** | Unavailable | N/A | Not installed in system or backend virtualenv |
| **semgrep** | Unavailable | N/A | Not installed in system; no external rule downloads permitted |
| **osv-scanner** | Unavailable | N/A | Not installed in system |
| **bandit / flake8 / snyk / trivy** | Unavailable | N/A | Not installed in system |

---

## 2. Scan Execution Details & Actionable Findings

### 2.1 Scanner 1: `npm audit`

- **Tool Name & Version**: npm CLI v11.16.0
- **Exact Command Executed**: `npm audit --json`
- **Scan Target & Coverage**: Frontend root dependencies (`package.json`, `package-lock.json`). Total dependencies scanned: 520 (prod: 115, dev: 360, optional: 74).
- **Exit Code**: `1` (Vulnerabilities detected)
- **Number of Findings**: 25 vulnerabilities (2 Critical, 7 High, 16 Moderate, 0 Low, 0 Info)
- **Severity Classification**:
  - **Critical**: 2
  - **High**: 7
  - **Moderate**: 16
  - **Low / Info**: 0

#### Actionable Alerts (Critical & High)

1. **`next` (v15.3.3) — Critical Severity (Multiple Advisories)**
   - **Advisories**:
     - `GHSA-2464-fhr4-w9xw`: Unauthenticated Remote Code Execution in Image Optimization API when SVG files are processed (CVSS 9.8 / High-Critical).
     - `GHSA-p293-qw3h-jr36`: Unauthenticated Remote Code Execution on Windows-hosted servers (CVSS 9.8).
     - `GHSA-89xv-2m56-2m9x`: Server-Side Request Forgery (SSRF) in Server Actions on custom servers.
     - `GHSA-c4j6-fc7j-m34r`: SSRF in applications using WebSocket upgrades.
     - `GHSA-g5qg-72qw-gw5v` & `GHSA-xv57`: Cache key confusion and content injection in Image Optimization API.
     - `GHSA-267c-6grr-h53f`: Middleware / Proxy bypass in App Router applications via segment-prefetch routes.
   - **Impact**: Server compromise, SSRF, authentication/middleware bypass, and denial of service.
   - **Remediation Recommendation**: Upgrade `next` to patched version `>=15.5.29`.
   - **Routing**: **Agent 5** (Dependencies) and **Agent 4** (Frontend Architecture).

2. **`dompurify` (v3.2.4 via `html2pdf.js`) — Critical Severity**
   - **Advisories**: `GHSA-55q2-fjhq-7xh7`, `GHSA-c2j3-45gr-mqc4`, `GHSA-6688-9rhm-gjv2`, `GHSA-cg2g-xh64-v4q7`, `GHSA-mrv2-3pqr-j5jr`, `GHSA-c6gr-qvv4-5v3f`
   - **Impact**: `IN_PLACE` hook removal leaves detached subtree executable; template expression bypasses lead to client-side Cross-Site Scripting (XSS).
   - **Remediation Recommendation**: Pin or override `dompurify` to patched version `>=3.4.17` or evaluate `html2pdf.js` replacement.
   - **Routing**: **Agent 4** (Frontend Client Security) and **Agent 5** (Dependencies).

3. **`postcss` (v8.4.38) & `sharp` (v0.33.5) — High Severity**
   - **Advisories**: `GHSA-r28c-9q8g-f849` (Path traversal in source map auto-loading), `GHSA-f88m-g3jw-g9cj` / `GHSA-wq5f-xc86-pv6w` (Libvips/librsvg memory corruption).
   - **Impact**: Arbitrary `.map` file disclosure, potential denial of service or crashes.
   - **Routing**: **Agent 5** (Dependencies & Build Tooling).

4. **`brace-expansion`, `browserslist`, `js-yaml`, `nanoid`, `source-map-js` — High Severity**
   - **Advisories**: Multiple DoS and ReDoS vulnerabilities via uncontrolled recursion or quadratic complexity.
   - **Routing**: **Agent 5** (Dependencies).

---

### 2.2 Scanner 2: `gitleaks`

- **Tool Name & Version**: Gitleaks v8.30.1
- **Exact Command Executed**: `gitleaks detect --redact -v --report-format json --report-path /tmp/gitleaks_report.json`
- **Scan Target & Coverage**: 58 commits in repository history (~53.17 MB total diff data scanned). Configured via `.gitleaks.toml` with baseline exclusions in `.gitleaksignore`.
- **Exit Code**: `0`
- **Number of Findings**: `0` active secret leaks.
- **Severity Classifications**: Clean.
- **Actionable Alerts**: Historical non-functional test fixture hashes are recorded in `.gitleaksignore`. No live API keys, tokens, database passwords, or private keys detected in git history.
- **Limitations**: Scans tracked git tree history; untracked files or local `.env` files outside git must be audited via filesystem checks.
- **Routing**: Main Auditor, Agent 1 (Auth), Agent 5 (Infra).

---

### 2.3 Scanner 3: Custom Repository Secret Scanner (`scripts/secret_scan.py`)

- **Tool Name & Version**: CodeBase AI Pre-Commit Secret Scanner v1.0
- **Exact Command Executed**: `python3 scripts/secret_scan.py --check-repo`
- **Scan Target & Coverage**: Tracked repository files for forbidden files (`.env`, `.pem`, `.dump`, private keys).
- **Exit Code**: `0`
- **Number of Findings**: `0` forbidden files tracked.
- **Actionable Alerts**: Verified that neither `.env` nor `.env.local` are tracked in git repository.
- **Routing**: Main Auditor, Agent 5 (Infra).

---

## 3. Alerts Routing & Specialist Assignment

| Finding Category | Affected Packages / Areas | Assigned Specialist Agent |
| :--- | :--- | :--- |
| **Next.js Critical Vulnerabilities** | `next@15.3.3` (SSRF, RCE, Middleware Bypass) | **Agent 5** (Dependencies), **Agent 4** (Frontend) |
| **DOMPurify Client-Side XSS** | `dompurify` (via `html2pdf.js`) | **Agent 4** (Frontend Security), **Agent 5** (Dependencies) |
| **Build & Tooling DoS** | `postcss`, `sharp`, `brace-expansion`, `js-yaml` | **Agent 5** (Infrastructure & Dependencies) |
| **Secret & Key Management** | `.gitleaksignore`, environment configs | **Agent 1** (Auth) & **Agent 5** (Infra) |
