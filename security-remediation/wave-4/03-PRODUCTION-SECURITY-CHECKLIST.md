# CodeBase AI — Wave 4: Production Security Pre-Flight Checklist
## Operational Verification, Deployment Gates & Infrastructure Readiness

**Date:** November 6, 2026  
**Auditor:** Agent F (Lead Penetration Tester)  
**Version:** 1.0.0-rc  
**Status:** Pre-Flight Deployment Gate  

---

## 1. Production Deployment Workflow

```mermaid
flowchart TD
    G1["Gate 1: Secrets & Configuration Validation"]
    G2["Gate 2: Database Role & TLS Verification"]
    G3["Gate 3: Supply Chain & Dependency Audit"]
    G4["Gate 4: CI/CD & Branch Protection Sign-Off"]
    G5["Gate 5: Network, Proxy & WAF Configuration"]
    G6["Gate 6: AI Budget & Kill Switch Verification"]
    G7["Gate 7: Operational Backup & Monitoring Setup"]
    PROD["PRODUCTION LAUNCH AUTHORIZED"]

    G1 --> G2 --> G3 --> G4 --> G5 --> G6 --> G7 --> PROD
```

---

## 2. Pre-Flight Security Verification Checklist

### Gate 1: Secrets & Configuration Management

- [ ] **1.1 Zero Hardcoded Secrets:** Confirm `scripts/secret_scan.py --check-repo` reports 0 leaks across full Git history.
- [ ] **1.2 High-Entropy JWT Secret:** Ensure `JWT_SECRET` is at least 32 cryptographically random bytes (`openssl rand -hex 32`). Reject default `dev-secret-key-12345`.
- [ ] **1.3 High-Entropy Fernet Encryption Key:** Ensure `CREDENTIAL_ENCRYPTION_KEY` is a fresh URL-safe base64-encoded 32-byte key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
- [ ] **1.4 Account Rate Limit HMAC Key:** Ensure `ACCOUNT_RATE_LIMIT_KEY` is provisioned with high entropy to hash user login emails for rate limiting.
- [ ] **1.5 Secrets Vault Integration:** Secrets must be injected at runtime via AWS Secrets Manager, GCP Secret Manager, or HashiCorp Vault — never committed to Git or baked into Docker container images.
- [ ] **1.6 Environment Setting:** Confirm `ENVIRONMENT=production`.

---

### Gate 2: Database Provisioning & Network Security

- [ ] **2.1 Restricted Runtime Role:** Verify database connection uses `codebase_app_role` (`NOBYPASSRLS`, non-superuser, non-table-owner).
- [ ] **2.2 Separate Migration Role:** Database migrations (`alembic upgrade head`) must execute under a dedicated owner role (`codebase_migrator`) in CI/CD, separate from runtime application pods.
- [ ] **2.3 Force Row-Level Security:** Verify `FORCE ROW LEVEL SECURITY` is active on all 7 tenant tables:
  ```sql
  SELECT relname, relrowsecurity, relforcerowsecurity 
  FROM pg_class 
  WHERE relnamespace = 'public'::regnamespace 
    AND relname IN ('repositories', 'files', 'chunks', 'chat_sessions', 'messages', 'repository_policies', 'api_usage_ledger');
  ```
- [ ] **2.4 TLS Mode Verify-Full:** Ensure `POSTGRES_SSL_MODE=verify-full`.
- [ ] **2.5 Provisioned CA Certificate:** Verify `POSTGRES_CA_CERT_PATH` points to the provisioned database cluster root CA bundle on the container filesystem (e.g. `/etc/ssl/certs/postgres-ca.crt`).
- [ ] **2.6 Database Trigger Protection:** Verify immutability triggers are active:
  - `trg_protect_api_usage_ledger` on `api_usage_ledger`
  - `trg_protect_security_audit_logs` on `security_audit_logs`
- [ ] **2.7 Connection Timeouts:** Verify `STATEMENT_TIMEOUT_MS=30000` (30s) and `IDLE_IN_TRANSACTION_TIMEOUT_MS=60000` (60s) are configured in application connection pool settings.
- [ ] **2.8 Backup Restoration Verification:** Verify database restoration drill has been executed on an isolated test database in accordance with `security-remediation/wave-3/BACKUP-RESTORATION-RUNBOOK.md`.

---

### Gate 3: Supply Chain & Dependency Hardening

- [ ] **3.1 Python Dependency Upgrades:** Upgrade packages identified in `pip-audit`:
  - `cryptography >= 50.0.0`
  - `anyio >= 4.14.2`
  - `dnspython >= 2.9.0`
  - `urllib3 >= 2.8.0`
  - Upgrade pip and setuptools in runtime Docker container.
- [ ] **3.2 NPM Dependency Upgrades:** Execute `npm audit fix` to resolve `sharp` and `js-yaml` advisories.
- [ ] **3.3 Verified Frontend Production Build:** Execute `CI=1 NEXT_TELEMETRY_DISABLED=1 npm run build` and verify clean static page generation without warnings.
- [ ] **3.4 Pinned Dependency Versions:** Ensure all production dependencies are pinned to exact versions in `requirements.txt` and `package-lock.json`.

---

### Gate 4: CI/CD & Repository Security

- [ ] **4.1 GitHub Branch Protection Rules:**
  - Branch protection enabled on `main` and release branches.
  - Require signed commits.
  - Require pull request reviews (minimum 1 approval from security code owners).
  - Require status checks to pass before merging (`Gitleaks Secret Scan`, `pip-audit`, `npm-audit`, `pytest full test suite`, `next build`).
  - Dismiss stale pull request approvals when new commits are pushed.
  - Restrict who can push to `main` (no direct pushes, no force pushes).
- [ ] **4.2 Action SHA Pinning:** Confirm all GitHub Actions workflows reference immutable commit SHAs (e.g. `actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683`) rather than mutable version tags.
- [ ] **4.3 Least-Privilege Workflow Permissions:** Verify all workflow files specify top-level `permissions: contents: read`.
- [ ] **4.4 Untrusted PR Protection:** Workflows triggered by community PRs must use `pull_request` (read-only token) and never `pull_request_target` with secrets access.

---

### Gate 5: Network, Reverse Proxy & Container Hardening

- [ ] **5.1 Docker Non-Root User:** Verify container execution user is non-root (`USER appuser`, UID `10001`).
- [ ] **5.2 Proxy Trust Configuration:** Configure `FORWARDED_ALLOW_IPS` to trust ONLY the specific private IP address or subnet of the reverse proxy (e.g. NGINX, Cloudflare tunnel, AWS ALB).
- [ ] **5.3 HTTP Security Headers:** Verify reverse proxy or application emits:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: strict-origin-when-cross-origin`
  - `Permissions-Policy: camera=(), microphone=(), geolocation=()`
  - `Content-Security-Policy: default-src 'self' ...`
  - `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`
- [ ] **5.4 Restrictive CORS Origins:** Ensure `CORS_ORIGINS` contains only verified production frontend domains (e.g. `https://codebase.ai`), rejecting wildcards or localhost URLs.
- [ ] **5.5 Cloud Web Application Firewall (WAF):** Deploy AWS WAF, Cloudflare, or Google Cloud Armor in front of the application to filter volumetric DDoS, bad bots, and malformed requests.

---

### Gate 6: AI Safety & Financial Budget Controls

- [ ] **6.1 Emergency Kill Switch:** Verify `AI_SPENDING_KILL_SWITCH` mechanism:
  - Default initial state: `True` until financial telemetry and payment gateway are verified.
  - Operational procedure defined to activate kill switch immediately upon budget anomaly.
- [ ] **6.2 Daily & Monthly Platform Budget Caps:** Configure `DAILY_AI_BUDGET_USD` and `MONTHLY_AI_BUDGET_USD` to hard thresholds matching financial risk appetite.
- [ ] **6.3 Per-User Daily Budget Limits:** Verify `USER_DAILY_AI_BUDGET_USD` is active to prevent single-tenant denial-of-wallet attacks.
- [ ] **6.4 Authoritative Usage Metadata Extraction:** Verify that remote provider usage metadata (`extract_authoritative_gemini_usage`) reconciles token consumption accurately.
- [ ] **6.5 Idempotency Key Storage:** Verify request hashes and idempotency keys prevent duplicate generation charges.

---

### Gate 7: Incident Response, Logging & Monitoring

- [ ] **7.1 Centralized Security Audit Log Ingestion:** Stream `security_audit_logs` records to an external SIEM (e.g., Datadog, Splunk, CloudWatch Logs, Google Cloud Logging).
- [ ] **7.2 Real-time Security Alerting:** Configure automated alerts for:
  - Rate limit tripping (`RateLimitEvent` spike > 20 in 5 minutes).
  - Database pool saturation (HTTP 503 response rate > 1%).
  - Authentication failure spikes (> 10 consecutive failures for an account).
  - CSRF origin rejection events.
  - Kill-switch activation events.
- [ ] **7.3 Disaster Recovery & Key Rotation Runbook:** Ensure operations team has verified runbooks for:
  - PostgreSQL database restoration from point-in-time backup.
  - Fernet credential encryption key rotation (`scripts/reencrypt_credentials.py`).
  - JWT secret rotation and forced session invalidation.

---

## 3. Pre-Deployment Sign-Off Matrix

| Reviewer Role | Name / Identifier | Verification Status | Signature / Date |
| :--- | :--- | :---: | :--- |
| **Lead Penetration Tester** | Agent F | **APPROVED (WITH LIMITATIONS)** | Nov 6, 2026 |
| **Database Security Architect** | Agent C | **APPROVED** | Nov 6, 2026 |
| **Identity & Authentication Specialist**| Agent A | **APPROVED** | Nov 6, 2026 |
| **AI & Backend Security Specialist** | Agent B | **APPROVED** | Nov 6, 2026 |
| **Frontend Security Specialist** | Agent D | **APPROVED** | Nov 6, 2026 |
| **Infrastructure & SRE Specialist** | Agent E | **PENDING ACTIONS (GATES 2 & 3)** | Nov 6, 2026 |
| **Production Release Manager** | DevOps Lead | *Pending Final Pre-Flight* | — |
