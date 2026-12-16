# CodeBase AI — Wave 4: Remaining Risk Register
## Residual Security Risks, Architectural Limitations & Operational Prerequisites

**Date:** November 6, 2026  
**Status:** Baseline Accepted with Documented Limitations  
**Document Purpose:** Catalogs all confirmed residual risks, architectural limitations, and external operational prerequisites before production deployment.

---

## 1. Risk Register Summary Matrix

```mermaid
quadrantChart
    title Risk Priority Matrix
    x-axis Low Likelihood --> High Likelihood
    y-axis Low Impact --> High Impact
    quadrant-1 Monitor & Plan
    quadrant-2 Immediate Remediation
    quadrant-3 Accept as Operational Risk
    quadrant-4 Compensating Controls Active
    "SEC-RISK-01 (pip-audit CVEs)": [0.65, 0.72]
    "SEC-RISK-02 (npm-audit CVEs)": [0.60, 0.65]
    "SEC-RISK-03 (Postgres TLS CA Bundle)": [0.35, 0.85]
    "SEC-RISK-04 (Custom GUC in SQL)": [0.15, 0.75]
    "SEC-RISK-05 (Audit Log Partition Archival)": [0.25, 0.55]
    "SEC-RISK-06 (Single-Region Connection Pool)": [0.30, 0.60]
    "SEC-RISK-07 (Fernet Key Rotation)": [0.20, 0.70]
```

| Risk ID | Category | Risk Description | Likelihood | Impact | Severity | Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **SEC-RISK-01** | Supply Chain | 64 Known CVEs in Python dependencies (`python-jose`, `cryptography`, `anyio`, `urllib3`) | Medium | High | **HIGH** | Compensating controls active; upgrade required |
| **SEC-RISK-02** | Supply Chain | 9 Known CVEs in NPM packages (`js-yaml`, `sharp`, `minimatch`) | Medium | Moderate | **MEDIUM** | Ingestion limits active; `npm audit fix` required |
| **SEC-RISK-03** | Infrastructure | PostgreSQL `verify-full` requires external CA bundle in container filesystem | Low | High | **MEDIUM** | Enforced in code; file mount required |
| **SEC-RISK-04** | Architecture | Custom PostgreSQL GUCs (`app.is_superuser`) settable via direct raw SQL | Very Low | High | **LOW** | ORM parameterization prevents raw SQL |
| **SEC-RISK-05** | Operations | Append-only audit log table requires cron-based partition archival | Low | Moderate | **LOW** | Design documented; cron job required |
| **SEC-RISK-06** | Availability | Single database pool exhaustion under extreme traffic | Low | Moderate | **LOW** | Pool timeout + HTTP 503 Retry-After verified |
| **SEC-RISK-07** | Cryptography | Fernet credential key rotation requires operational procedure | Low | High | **LOW** | Dual-key decryption supported in code |

---

## 2. Itemized Risk Details & Compensating Controls

### SEC-RISK-01: Python Dependency Advisories (`pip-audit`)

- **Risk Category:** Supply Chain & Third-Party Code
- **Technical Description:** `pip-audit` identified 64 known vulnerabilities across 11 installed packages in `backend/venv`:
  - `python-jose 3.5.0` (`PYSEC-2026-4298`): Asymmetric ECDSA signature verification timing vulnerability.
  - `cryptography 49.0.0` (`PYSEC-2026-3552`): Memory management bug in specific cipher operations.
  - `anyio 4.14.0` (`PYSEC-2026-4023`, `PYSEC-2026-4024`, `PYSEC-2026-4025`): Fixed in `4.14.2`.
  - `dnspython 2.8.0` (`CVE-2026-114605`): Fixed in `2.9.0`.
  - `urllib3 2.7.0` (`PYSEC-2026-4175`, `PYSEC-2026-4176`, `PYSEC-2026-4177`): Fixed in `2.8.0`.
  - `setuptools 57.4.0` / `pip 21.2.3`: Build-time packaging tools with outdated versions in local virtualenv.
- **Compensating Controls in Place:**
  1. `python-jose`: CodeBase AI exclusively uses symmetric HMAC-SHA256 (`HS256`) with a 32+ character secret key. The vulnerable ECDSA curve parsing is disabled and uninvoked.
  2. `pip-audit` workflow in GitHub Actions explicitly runs with `--ignore-vuln PYSEC-2026-4298` based on this documented architecture defense.
  3. Network requests to GitHub API and LLM providers use `httpx` with verified modern TLS defaults.
- **Production Pre-requisite Action:**
  - Upgrade `requirements.txt`:
    - `cryptography >= 50.0.0`
    - `anyio >= 4.14.2`
    - `dnspython >= 2.9.0`
    - `urllib3 >= 2.8.0`
  - Upgrade pip and setuptools in runtime Docker image.
- **Owner / Target:** DevOps / Security Engineer — Prior to Staging Deployment.

---

### SEC-RISK-02: NPM Dependency Advisories (`npm audit`)

- **Risk Category:** Supply Chain & Frontend Dependencies
- **Technical Description:** `npm audit` reported 9 vulnerabilities (2 High, 7 Moderate):
  - `js-yaml <= 4.3.1`: Quadratic CPU consumption in merge-key chains and `!!omap` resolution (`GHSA-52cp-r559-cp3m`, `GHSA-5p4m-2wfm-xmqj`, `GHSA-2883-xcg3-v3hh`).
  - `sharp <= 0.35.5-rc.1`: Vulnerabilities in underlying `libvips` and `libheif` C libraries (`CVE-2026-33327`, `CVE-2026-33328`, `GHSA-rgj7-g3m4-5g8c`).
  - `minimatch >= 7.0.0 < 11.0.0`: ReDoS via globparts amplification in ESLint tooling.
  - `postcss-selector-parser < 6.1.5`: ReDoS in CSS selector processing.
- **Compensating Controls in Place:**
  1. `sharp`: Frontend and backend treat images as inert binaries (`BINARY_EXTENSIONS`). No arbitrary image transformations or decoding are exposed to unauthenticated users.
  2. `js-yaml`: Repository file ingestion enforces strict file size limits (`MAX_FILE_SIZE_BYTES = 25MB`) and timeouts.
  3. Next.js production build does not bundle `minimatch` or `eslint` into browser client bundles.
- **Production Pre-requisite Action:**
  - Execute `npm audit fix` or upgrade `sharp` to `>= 0.35.5` and `js-yaml` to patched versions.
- **Owner / Target:** Frontend Engineer — Prior to Staging Deployment.

---

### SEC-RISK-03: PostgreSQL TLS Enforcement Requires Mounted CA Bundle

- **Risk Category:** Infrastructure & Network Security
- **Technical Description:**
  `build_postgres_ssl_context()` enforces `sslmode=verify-full` in `production` and `staging` environments. In `verify-full` mode, Python `ssl` requires a trusted Certificate Authority (CA) bundle to validate the database server certificate.
- **Compensating Controls in Place:**
  1. Startup configuration validator (`validate_production_configuration`) rejects production startup if `POSTGRES_CA_CERT_PATH` points to a non-existent file or is missing.
  2. Application refuses to fall back to plaintext TCP if TLS negotiation fails.
- **Production Pre-requisite Action:**
  - Provision the Cloud SQL / RDS / managed PostgreSQL root CA certificate bundle onto the container host at `/etc/ssl/certs/postgres-ca.crt`.
  - Set environment variable `POSTGRES_CA_CERT_PATH=/etc/ssl/certs/postgres-ca.crt` in Kubernetes Secret or ECS Task Definition.
- **Owner / Target:** Infrastructure / Cloud Engineer — Infrastructure Provisioning Phase.

---

### SEC-RISK-04: Custom PostgreSQL GUCs Settable via Raw SQL

- **Risk Category:** Architectural Boundary / Defense-in-Depth Limitation
- **Technical Description:**
  In PostgreSQL, custom variables (e.g., `SET app.is_superuser = 'on'`) can be executed by any database role, including `codebase_app_role`. If an SQL injection vulnerability were introduced in application code, an attacker could execute this command to bypass RLS policies within their transaction.
- **Compensating Controls in Place:**
  1. CodeBase AI exclusively uses SQLAlchemy ORM / parameterized queries with asyncpg. No dynamic SQL query string construction exists in any endpoint.
  2. The application layer sets `app.current_user_id` and `app.is_superuser` strictly from validated server-side JWT claims.
  3. Every transaction resets GUCs via `after_begin` event hooks and `finally:` cleanup blocks.
- **Future Hardening Recommendation:**
  - For high-assurance environments, deploy an event trigger or PostgreSQL C-extension to restrict `SET app.*` parameters to superusers.
- **Owner / Target:** Database Architect — Post-Launch Hardening.

---

### SEC-RISK-05: Append-Only Audit Log Storage Growth

- **Risk Category:** Database Operations & Capacity
- **Technical Description:**
  The `security_audit_logs` table is strictly append-only. The database trigger `protect_security_audit_logs` raises an exception on any `UPDATE` or `DELETE`. Over time, high traffic and security event volume will continuously expand disk usage.
- **Compensating Controls in Place:**
  1. Comprehensive design documented in `security-remediation/wave-3/AUDIT-LOG-RETENTION-DESIGN.md`.
  2. Architectural strategy uses monthly range partitioning (`security_audit_logs_y2026m11`, etc.).
  3. Archival protocol exports partitions older than 90 days to cold WORM storage (S3 Glacier / Google Cloud Storage Archive) without weakening runtime database triggers.
- **Production Pre-requisite Action:**
  - Implement the monthly partition creation and automated archival cron job prior to platform launch.
- **Owner / Target:** Site Reliability Engineer (SRE) — Post-Launch Day 30.

---

### SEC-RISK-06: Database Connection Pool Exhaustion under Peak Concurrency

- **Risk Category:** Availability & Denial of Service
- **Technical Description:**
  Under extreme concurrent load exceeding `DB_POOL_SIZE (20)` + `DB_MAX_OVERFLOW (10)`, connection pool checkout will block for `DB_POOL_TIMEOUT (30s)` before raising `TimeoutError`.
- **Compensating Controls in Place:**
  1. Wave 3.1 implemented global exception handler catching `SATimeoutError` and returning `HTTP 503 Service Unavailable` with `Retry-After: 5` header.
  2. Prevents worker thread lockup or unhandled 500 internal server errors.
- **Production Pre-requisite Action:**
  - Configure cloud load balancer (e.g. AWS ALB / GCP HTTPS Load Balancer) rate limiting and auto-scaling rules based on HTTP 503 response rates.
  - Scale connection pool size to match provisioned database vCPUs.
- **Owner / Target:** SRE / Cloud Engineer — Infrastructure Provisioning Phase.

---

### SEC-RISK-07: Fernet Encryption Key Rotation Protocol

- **Risk Category:** Cryptographic Lifecycle
- **Technical Description:**
  GitHub Personal Access Tokens (PATs) and sensitive credentials are encrypted at rest using AES-128-CBC with HMAC-SHA256 (Fernet). Periodic key rotation is required to maintain compliance (SOC 2, ISO 27001).
- **Compensating Controls in Place:**
  1. `credential_crypto.py` supports dual-key operation via `MultiFernet`: encrypts with `CREDENTIAL_ENCRYPTION_KEY` while supporting decryption with `OLD_CREDENTIAL_ENCRYPTION_KEY`.
  2. Re-encryption script `scripts/reencrypt_credentials.py` handles online data migration.
- **Production Pre-requisite Action:**
  - Document key rotation calendar (annual or on-demand).
  - Store Fernet keys in AWS Secrets Manager or HashiCorp Vault.
- **Owner / Target:** Security Operations — Pre-Launch Runbook Sign-off.
