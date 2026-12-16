# Security Policy & Vulnerability Disclosure

CodeBase AI is built with defense-in-depth principles. We take the security and integrity of user source code, credentials, and financial spending controls very seriously.

---

## 1. Supported Versions

Security fixes and hardening patches are actively maintained on the current release candidate and integration branches.

| Branch / Release | Supported | Notes |
| :--- | :---: | :--- |
| `security/dependency-remediation` | Yes | Active Release Candidate branch (RC code verified at `ae2c162` above pre-push `bcf2a1b` via `a77f711`..`a619ac5`, `683af44`, and `ae2c162`; merges `origin/main` `f9aa22a` via `628cda0`; Alembic head `d4e5f6a7b8c9`, Python `3.11.9` local venv, Docker & CI Postgres RLS gate) |
| `security/remediation-wave-3` | Critical only | Maintained historical security wave baseline (`d0d777c`) |
| `main` (`v0.9.0-rc1`) / `origin/main` | No | Local `main` frozen at `e37b415` (untouched); remote `origin/main` at `f9aa22a` (`Update project title in README.md`, untouched on `origin` and merged into `security/dependency-remediation` via `628cda0`) |

---

## 2. Reporting a Vulnerability

If you discover a potential security vulnerability in CodeBase AI, **please do not create a public GitHub issue or discuss it in public channels.**

### Preferred Disclosure Method
Please report vulnerabilities privately using **GitHub Private Vulnerability Reporting**:
1. Navigate to the repository's **Security** tab on GitHub.
2. Select **Advisories** and click **Report a vulnerability**.
3. Provide a detailed summary, reproducible proof-of-concept, and your assessment of severity.

Alternatively, if private advisory reporting is unavailable, contact the project maintainer via email with:
- Summary of the vulnerability and attack vector.
- Affected endpoints, files, or components.
- Step-by-step reproduction instructions or proof-of-concept script.
- Any suggested mitigations.

### Response & Remediation Timeline
- **Initial Acknowledgment:** Within 48 hours of receipt.
- **Triage & Impact Assessment:** Within 5 business days.
- **Remediation & Patch Deployment:** Target resolution within 14 business days, depending on severity and upstream dependencies.

---

## 3. Security Guarantees & Built-In Controls

CodeBase AI provides explicit architectural security guarantees:

1. **Multi-Tenant Row-Level Security (RLS):**
   - Tenant isolation is enforced at the database level (`FORCE ROW LEVEL SECURITY`) using transaction-scoped `app.current_user_id`.
   - The application executes queries under the unprivileged role `codebase_app_role` (`NOBYPASSRLS`, `NOSUPERUSER`).
2. **Immutable Financial Governance:**
   - AI token expenditure is bounded by authoritative preflight token counting, advisory transaction locks (`pg_advisory_xact_lock`), and strict hard daily/monthly caps.
   - The financial ledger (`api_usage_ledger`) is protected by database trigger `trg_protect_api_usage_ledger` (hardened in `d4e5f6a7b8c9`) that strictly prevents `DELETE` and immutable field `UPDATE`s.
   - Emergency circuit breaker: `AI_SPENDING_KILL_SWITCH=true` fail-closes all paid operations with HTTP 503.
3. **Zero-Trust Credential Cryptography:**
   - GitHub tokens and OAuth secrets are encrypted at rest using Fernet (AES-128-CBC + HMAC-SHA256) with PBKDF2 key derivation.
   - Dual-key configuration facilitates zero-downtime key rotation.
4. **Distributed Rate Limiting:**
   - Sensitive endpoints enforce sliding-window limits via PostgreSQL (`rate_limit_events`) across all worker processes.
   - Authentication enforces dual-key (IP + keyed `HMAC-SHA256` account identifier) limits to mitigate credential stuffing.
5. **Tamper-Evident Audit Logging:**
   - Security-sensitive events are recorded to `security_audit_logs` with actor attribution, IP addresses, and append-only database trigger `trg_protect_security_audit_logs`.
   - Sensitive tokens (`ghp_*`, `gho_*`, `Bearer`, DB URLs) are automatically scrubbed from application logs.
6. **Encrypted Database Transport:**
   - PostgreSQL connections in staging and production enforce TLS certificate validation and hostname verification (`POSTGRES_SSL_MODE=verify-full` with optional `POSTGRES_CA_CERT_PATH`).

---

## 4. Proprietary Status & Pending License

> [!NOTE]
> CodeBase AI is currently in **private beta release candidate evaluation**. All rights are reserved by the author during this evaluation phase. An official open-source license will be selected, approved, and applied prior to general public release.
