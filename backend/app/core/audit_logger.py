import json
import logging
import re
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import SecurityAuditLog

logger = logging.getLogger("security.audit")

# Sensitive keys to redact automatically from audit metadata
SENSITIVE_KEY_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in [
        r"pass(word)?",
        r"secret",
        r"token",
        r"bearer",
        r"authorization",
        r"auth_header",
        r"cookie",
        r"session_?id",
        r"api_?key",
        r"private_?key",
        r"access_?token",
        r"refresh_?token",
        r"credential",
    ]
]


def redact_sensitive_data(data: Any) -> Any:
    """
    Recursively redacts sensitive keys and patterns from dictionary/list structures.
    Preserves audit trail context without leaking authentication secrets or credentials.
    """
    if isinstance(data, dict):
        sanitized = {}
        for k, v in data.items():
            if any(pattern.search(str(k)) for pattern in SENSITIVE_KEY_PATTERNS):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = redact_sensitive_data(v)
        return sanitized
    elif isinstance(data, list):
        return [redact_sensitive_data(item) for item in data]
    elif isinstance(data, tuple):
        return tuple(redact_sensitive_data(item) for item in data)
    elif isinstance(data, str):
        # Also redact raw private key headers or potential JWT patterns if embedded in strings
        if "BEGIN PRIVATE KEY" in data or "BEGIN RSA PRIVATE KEY" in data:
            return "[REDACTED_PRIVATE_KEY]"
        if len(data) > 64 and data.count(".") == 2 and data.startswith("ey"):
            return "[REDACTED_JWT]"
        return data
    return data


async def log_security_event(
    event_type: str,
    outcome: str = "success",
    actor_id: Optional[str] = None,
    actor_ip: Optional[str] = None,
    request_id: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    reason: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    db: Optional[AsyncSession] = None,
) -> Optional[SecurityAuditLog]:
    """
    Records an append-only security audit log entry.
    Logs structured JSON to logger and persists to the PostgreSQL security_audit_logs table.
    """
    safe_metadata = redact_sensitive_data(metadata) if metadata else None
    safe_reason = redact_sensitive_data(reason) if reason else None

    # Construct structured event dictionary
    log_payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "actor_id": actor_id,
        "actor_ip": actor_ip,
        "request_id": request_id,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": outcome,
        "reason": safe_reason,
        "metadata": safe_metadata,
    }

    # Emit structured JSON log
    log_msg = json.dumps(log_payload, default=str)
    if outcome in ("failure", "blocked"):
        logger.warning(log_msg)
    else:
        logger.info(log_msg)

    # Persist to database if async session provided
    if db is not None:
        try:
            audit_entry = SecurityAuditLog(
                event_type=event_type,
                actor_id=str(actor_id) if actor_id is not None else None,
                actor_ip=str(actor_ip) if actor_ip is not None else None,
                request_id=str(request_id) if request_id is not None else None,
                resource_type=str(resource_type) if resource_type is not None else None,
                resource_id=str(resource_id) if resource_id is not None else None,
                outcome=outcome,
                reason=safe_reason,
                metadata_=safe_metadata,
            )
            db.add(audit_entry)
            await db.flush()
            return audit_entry
        except Exception as e:
            logger.error(f"Failed to persist security audit log to database: {e}")
            return None

    return None
