import os
import re
import base64
import logging
from typing import Optional
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

from app.core.config import settings

logger = logging.getLogger(__name__)

CIPHERTEXT_PREFIX = "enc:v1:"
DERIVATION_SALT = b"codebase_ai_credentials_salt_v1"

# Patterns for sensitive credentials to scrub from logs or messages
CREDENTIAL_PATTERNS = [
    re.compile(r'ghp_[A-Za-z0-9_]{20,}'),
    re.compile(r'gho_[A-Za-z0-9_]{20,}'),
    re.compile(r'github_pat_[A-Za-z0-9_]{20,}'),
    re.compile(r'enc:v1:[A-Za-z0-9_\-=]{20,}'),
    re.compile(r'(?i)bearer\s+[A-Za-z0-9_\-\.]{20,}'),
    re.compile(r'(?:postgres|postgresql)(?:\+[a-z0-9_]+)?://[^:\s]+:[^@\s]+@[^\s]+'),
    re.compile(r'AIza[0-9A-Za-z-_]{35}'),
]



def derive_fernet_key_from_secret(secret_str: str) -> bytes:
    """
    Derives a standard 32-byte URL-safe base64 Fernet key from an arbitrary secret string
    using PBKDF2HMAC with SHA-256 and 100,000 iterations.
    """
    if not secret_str or not secret_str.strip():
        raise RuntimeError("Cannot derive encryption key from an empty secret.")

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=DERIVATION_SALT,
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(secret_str.strip().encode("utf-8")))


def parse_or_derive_fernet_key(key_str: str) -> bytes:
    """
    Parses a 44-character URL-safe base64 Fernet key or derives one via PBKDF2HMAC.
    """
    clean = key_str.strip()
    if len(clean) == 44:
        try:
            decoded = base64.urlsafe_b64decode(clean)
            if len(decoded) == 32:
                return clean.encode("utf-8")
        except Exception:
            pass
    return derive_fernet_key_from_secret(clean)


def validate_production_keys() -> None:
    """
    Validates that in production, CREDENTIAL_ENCRYPTION_KEY is explicitly configured,
    is valid key material, and is NOT identical to JWT_SECRET.
    Raises RuntimeError if insecure or missing in production.
    """
    env = getattr(settings, "ENVIRONMENT", "").lower()
    if env == "production":
        key = getattr(settings, "CREDENTIAL_ENCRYPTION_KEY", None)
        jwt_secret = getattr(settings, "JWT_SECRET", None)

        if not key or not key.strip():
            raise RuntimeError(
                "PRODUCTION SECURITY VIOLATION: CREDENTIAL_ENCRYPTION_KEY must be configured in production. "
                "Fallback to JWT_SECRET is strictly disabled in production."
            )

        if jwt_secret and key.strip() == jwt_secret.strip():
            raise RuntimeError(
                "PRODUCTION SECURITY VIOLATION: CREDENTIAL_ENCRYPTION_KEY cannot be identical to JWT_SECRET. "
                "Credential encryption must use a dedicated, independently generated key."
            )


def get_credential_fernet_key(explicit_key: Optional[str] = None) -> bytes:
    """
    Resolves the primary Fernet key used for credential encryption.
    Priority:
    1. explicit_key parameter (useful for testing and key rotation)
    2. settings.CREDENTIAL_ENCRYPTION_KEY from protected environment configuration
    3. In development/test only: fallback to derived settings.JWT_SECRET with warning log.
    Fails safely with RuntimeError if no key material is available or in production when missing.
    """
    candidate = explicit_key or getattr(settings, "CREDENTIAL_ENCRYPTION_KEY", None)

    if candidate and candidate.strip():
        return parse_or_derive_fernet_key(candidate.strip())

    # In production, fallback to JWT_SECRET is strictly prohibited!
    env = getattr(settings, "ENVIRONMENT", "").lower()
    if env == "production":
        raise RuntimeError(
            "CREDENTIAL_ENCRYPTION_KEY is missing or invalid in production. "
            "Server-side credential encryption cannot proceed."
        )

    # In development/test mode only:
    jwt_secret = getattr(settings, "JWT_SECRET", None)
    if jwt_secret and jwt_secret.strip():
        logger.warning("Development warning: Using derived JWT_SECRET for credential encryption.")
        return derive_fernet_key_from_secret(jwt_secret.strip())

    raise RuntimeError(
        "Credential encryption key is missing. Configure CREDENTIAL_ENCRYPTION_KEY."
    )


def get_decryption_fernet_keys(explicit_key: Optional[str] = None) -> list[bytes]:
    """
    Resolves candidate Fernet keys for decrypting credentials, supporting key rotation:
    1. Primary key (explicit_key or settings.CREDENTIAL_ENCRYPTION_KEY)
    2. Rotation candidate key (settings.OLD_CREDENTIAL_ENCRYPTION_KEY if configured)
    3. Legacy derived key from settings.JWT_SECRET (for backward compatibility during migration)
    """
    keys: list[bytes] = []

    # 1. Primary key
    try:
        primary = get_credential_fernet_key(explicit_key=explicit_key)
        keys.append(primary)
    except Exception:
        pass

    # 2. Old key for rotation
    old_key = getattr(settings, "OLD_CREDENTIAL_ENCRYPTION_KEY", None)
    if old_key and old_key.strip():
        try:
            k = parse_or_derive_fernet_key(old_key.strip())
            if k not in keys:
                keys.append(k)
        except Exception as e:
            logger.warning(f"Failed to parse OLD_CREDENTIAL_ENCRYPTION_KEY: {e}")

    # 3. Legacy JWT_SECRET derived key (for backward compatibility if not production or during rotation)
    jwt_secret = getattr(settings, "JWT_SECRET", None)
    if jwt_secret and jwt_secret.strip():
        try:
            jwt_k = derive_fernet_key_from_secret(jwt_secret.strip())
            if jwt_k not in keys:
                keys.append(jwt_k)
        except Exception:
            pass

    return keys


def encrypt_credential(plaintext: Optional[str], key: Optional[bytes] = None) -> Optional[str]:
    """
    Encrypts a sensitive credential (e.g. GitHub access token) using Fernet.
    Returns format: enc:v1:<fernet_token>.
    Fails safely if encryption key is unavailable; NEVER silently returns plaintext.
    """
    if plaintext is None:
        return None

    clean = plaintext.strip()
    if not clean:
        return None

    # Idempotent: do not double-encrypt
    if clean.startswith(CIPHERTEXT_PREFIX):
        return clean

    fernet_key = key or get_credential_fernet_key()
    fernet = Fernet(fernet_key)

    encrypted_bytes = fernet.encrypt(clean.encode("utf-8"))
    return f"{CIPHERTEXT_PREFIX}{encrypted_bytes.decode('utf-8')}"


def decrypt_credential(
    ciphertext: Optional[str],
    key: Optional[bytes] = None,
    candidate_keys: Optional[list[bytes]] = None
) -> Optional[str]:
    """
    Decrypts a stored credential.
    If prefixed with enc:v1:, decrypts using Fernet.
    Tries primary key first, then candidate fallback keys (e.g. OLD_CREDENTIAL_ENCRYPTION_KEY)
    to support seamless key rotation.
    If legacy plaintext (not starting with enc:v1:), returns it for backward compatibility.
    Raises RuntimeError on key mismatch or corrupted ciphertext.
    """
    if ciphertext is None:
        return None

    clean = ciphertext.strip()
    if not clean:
        return None

    if clean.startswith(CIPHERTEXT_PREFIX):
        raw_payload = clean[len(CIPHERTEXT_PREFIX):]

        # Assemble candidate keys
        keys_to_try = [key] if key else (candidate_keys or get_decryption_fernet_keys())
        if not keys_to_try:
            raise RuntimeError("No decryption keys available to decrypt credential.")

        last_error = None
        for k in keys_to_try:
            try:
                fernet = Fernet(k)
                decrypted_bytes = fernet.decrypt(raw_payload.encode("utf-8"))
                return decrypted_bytes.decode("utf-8")
            except InvalidToken as e:
                last_error = e
                continue

        logger.error("Failed to decrypt stored credential: key mismatch or corrupted ciphertext.")
        raise RuntimeError("Failed to decrypt stored credential: key mismatch or corrupted ciphertext.") from last_error
    else:
        # Legacy plaintext token (pre-migration)
        return clean


def is_credential_encrypted(value: Optional[str]) -> bool:
    """Returns True if the value is non-empty and starts with enc:v1:."""
    return bool(value and value.strip().startswith(CIPHERTEXT_PREFIX))


def mask_credential(token: Optional[str]) -> Optional[str]:
    """
    Safely masks a token for diagnostic logging without exposing the secret.
    Example: ghp_1234567890abcdef -> ghp_...cdef
    """
    if not token or not token.strip():
        return None

    clean = token.strip()
    if clean.startswith(CIPHERTEXT_PREFIX):
        return "enc:v1:[PROTECTED]"

    if len(clean) <= 8:
        return "[REDACTED]"

    return f"{clean[:4]}...{clean[-4:]}"


def redact_secrets_from_text(text: str) -> str:
    """
    Scans a string and replaces any occurrences of GitHub tokens or ciphertexts
    with [REDACTED].
    """
    if not text:
        return ""

    result = text
    for pattern in CREDENTIAL_PATTERNS:
        result = pattern.sub("[REDACTED_CREDENTIAL]", result)

    return result
