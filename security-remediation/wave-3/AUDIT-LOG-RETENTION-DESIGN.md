# Security Audit Log Retention Architecture & Partitioning Design
**Document Version:** 1.0.0  
**Phase:** Security Remediation Wave 3.1  
**Target System:** CodeBase AI Audit Infrastructure  
**Classification:** Internal Technical Architecture & Compliance Specification  

---

## 1. Executive Summary & Compliance Mandates

CodeBase AI's `security_audit_logs` table records security-critical authentication, authorization, budget, and administrative events. Under Wave 3, this table was hardened with append-only database triggers (`protect_security_audit_logs()`), restricted role permissions (`REVOKE UPDATE, DELETE FROM codebase_app_role`), and structured indexing.

As audit volume accumulates over multi-year production operation, an unpartitioned single-table design risks performance degradation and bloat. However, traditional historical data pruning using `DELETE` queries directly contradicts append-only immutability guarantees and violates compliance controls.

This architecture establishes a high-performance, legally compliant data tiering and retention system satisfying:
- **SOC 2 Type II (Trust Services Criteria CC7.2, CC7.3):** Complete, immutable audit trail of all access and modification events.
- **ISO/IEC 27001:2022 (Control A.8.15 Logging):** Secure logging, protection against tampering, and verifiable retention.
- **PCI DSS v4.0 (Requirement 10.5.1):** Retain audit trail history for at least one year, with a minimum of three months immediately available for analysis.
- **GDPR (Article 32 & 5(1)(e) Storage Limitation):** Defined retention horizons with encrypted segregation and controlled lifecycle pruning.

---

## 2. Multi-Tier Retention Policy

```mermaid
flowchart TD
    App[CodeBase AI FastAPI Application] -->|INSERT only| HotDB[(PostgreSQL Hot Tier\n0 - 90 Days\nActive Partitions)]
    Cron[Scheduled Maintenance Worker\ncodebase_audit_maintenance] -->|DETACH PARTITION| Detached[(Detached Partition Table\nZero DELETEs)]
    Detached -->|Export & Verify SHA-256| CloudArchiver[Batch Archival Worker]
    CloudArchiver -->|WORM PutObject| ColdStore[(Encrypted Cloud Storage\nAWS S3 Object Lock / GCS Bucket Lock\n91 Days - 7 Years)]
    CloudArchiver -->|Verify Receipt| DropDetached[DROP TABLE detached_partition]
```

| Tier | Retention Period | Storage Engine | Access Characteristics | SLA & Immutability |
| :--- | :--- | :--- | :--- | :--- |
| **Hot (Operational)** | **0 to 90 Days** | PostgreSQL Declarative Partitions (`security_audit_logs_yYYYYmMM`) | Real-time indexing, sub-second query latency for admin UI and SIEM forwarding. | Append-only database triggers active. Strict `NO UPDATE`, `NO DELETE`. |
| **Warm (Nearline)** | **91 to 365 Days** | Compressed Columnar Parquet in S3 Standard-IA / GCS Nearline | Searchable via AWS Athena or Google BigQuery external tables. | WORM Compliance Mode (Object Lock). 256-bit AES-GCM envelope encryption. |
| **Cold (Archive)** | **1 to 7 Years** | AWS S3 Glacier Flexible / Deep Archive or GCS Archive | Asynchronous retrieval (1–5 hours) for forensic discovery and regulatory audit. | Legal hold capability. Immutable ledger checksum manifest. |

---

## 3. Database Architecture: Declarative Time-Partitioning

PostgreSQL declarative range partitioning allows tables to be partitioned by month on the `timestamp` column.

### 3.1 Composite Primary Key Constraint
In PostgreSQL, any unique or primary key constraint on a partitioned table must include all partition key columns. Therefore, the primary key for the partitioned table is:
$$\text{PRIMARY KEY} \ (id, timestamp)$$
This guarantees globally unique identification while fully satisfying PostgreSQL's partitioning engine invariants.

### 3.2 Target Schema DDL
```sql
-- Create base partitioned table
CREATE TABLE security_audit_logs_partitioned (
    id UUID NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    event_type VARCHAR(64) NOT NULL,
    actor_id VARCHAR(128),
    actor_ip VARCHAR(64),
    request_id VARCHAR(64),
    resource_type VARCHAR(64),
    resource_id VARCHAR(128),
    outcome VARCHAR(32) NOT NULL,
    reason TEXT,
    metadata JSONB,
    PRIMARY KEY (id, timestamp)
) PARTITION BY RANGE (timestamp);

-- Local indexes automatically propagated to all attached partitions
CREATE INDEX ix_audit_part_timestamp ON security_audit_logs_partitioned (timestamp DESC);
CREATE INDEX ix_audit_part_event_type ON security_audit_logs_partitioned (event_type);
CREATE INDEX ix_audit_part_actor_id ON security_audit_logs_partitioned (actor_id);
CREATE INDEX ix_audit_part_request_id ON security_audit_logs_partitioned (request_id);
CREATE INDEX ix_audit_part_outcome ON security_audit_logs_partitioned (outcome);

-- Monthly partition example
CREATE TABLE security_audit_logs_y2026m11 PARTITION OF security_audit_logs_partitioned
    FOR VALUES FROM ('2026-11-01 00:00:00+00') TO ('2026-12-01 00:00:00+00');

CREATE TABLE security_audit_logs_y2026m12 PARTITION OF security_audit_logs_partitioned
    FOR VALUES FROM ('2026-12-01 00:00:00+00') TO ('2027-01-01 00:00:00+00');
```

---

## 4. Append-Only Integrity & Non-Destructive Partition Detachment

### 4.1 Immutability Enforcement
The append-only trigger function `protect_security_audit_logs()` attaches to each partition (or the root partitioned table in PostgreSQL 13+):
```sql
CREATE OR REPLACE FUNCTION protect_security_audit_logs()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'Database privilege violation: security_audit_logs records are immutable (AUDIT-01)';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Database privilege violation: security_audit_logs records cannot be deleted (AUDIT-01)';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_protect_security_audit_logs
BEFORE UPDATE OR DELETE ON security_audit_logs_partitioned
FOR EACH ROW EXECUTE FUNCTION protect_security_audit_logs();
```

### 4.2 Non-Destructive Detachment
Rather than executing destructive `DELETE` statements (which are rejected by the trigger), aging partitions are removed via DDL partition detachment:
```sql
ALTER TABLE security_audit_logs_partitioned 
    DETACH PARTITION security_audit_logs_y2026m08 CONCURRENTLY;
```
**Benefits:**
1. **Zero Row Mutations:** No `DELETE` queries are executed. Triggers are not bypassed.
2. **Zero Lock Contention:** `DETACH PARTITION CONCURRENTLY` avoids global exclusive locks on the root table, preventing application connection pool exhaustion.
3. **Instantaneous:** Metadata-only operation completes in milliseconds regardless of row count.
4. **Isolated Standalone Table:** The detached partition becomes an ordinary table (`security_audit_logs_y2026m08`), completely isolated from application queries.

---

## 5. Least-Privilege Maintenance Role Architecture

To preserve least privilege, the normal application role `codebase_app_role` is **NEVER** granted partition management or DDL privileges.

A dedicated maintenance role `codebase_audit_maintenance` is established:
```sql
-- Role creation with explicit restrictions
CREATE ROLE codebase_audit_maintenance WITH LOGIN NOBYPASSRLS NOSUPERUSER;

-- Security Definer maintenance functions
CREATE OR REPLACE FUNCTION create_future_audit_partition(target_month DATE)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    start_date TIMESTAMPTZ := date_trunc('month', target_month);
    end_date TIMESTAMPTZ := start_date + INTERVAL '1 month';
    partition_name TEXT := 'security_audit_logs_y' || to_char(start_date, 'YYYY') || 'm' || to_char(start_date, 'MM');
    sql_stmt TEXT;
BEGIN
    sql_stmt := format(
        'CREATE TABLE IF NOT EXISTS %I PARTITION OF security_audit_logs_partitioned FOR VALUES FROM (%L) TO (%L);',
        partition_name, start_date, end_date
    );
    EXECUTE sql_stmt;
END;
$$;

REVOKE ALL ON FUNCTION create_future_audit_partition(DATE) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION create_future_audit_partition(DATE) TO codebase_audit_maintenance;
```

---

## 6. Zero-Downtime Transition & Migration Strategy

For existing deployments:
1. **Pre-Creation:** Create `security_audit_logs_partitioned` and current monthly partitions alongside the existing `security_audit_logs` table.
2. **Dual-Writing / Cursor Copy:** Backfill existing records in batches (e.g. 5,000 rows per transaction) ordered by timestamp.
3. **Atomic Cutover Transaction:**
   ```sql
   BEGIN;
   ALTER TABLE security_audit_logs RENAME TO security_audit_logs_legacy;
   ALTER TABLE security_audit_logs_partitioned RENAME TO security_audit_logs;
   COMMIT;
   ```
4. **Grant Inheritance:** Reapply `GRANT SELECT, INSERT ON security_audit_logs TO codebase_app_role;`.

---

## 7. Operational Schedule & Roadmap

- **Phase 3.1 Status:** Architecture, data lifecycle specification, and migration DDL validated.
- **Phase 4 Implementation Gate:** Pre-create partitions and deploy maintenance worker prior to production general availability (GA) traffic ramp.
