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


def get_credential_fernet_key(explicit_key: Optional[str] = None) -> bytes:
    """
    Resolves the Fernet key used for credential encryption-at-rest.
    Priority:
    1. explicit_key parameter (useful for testing and key rotation)
    2. settings.CREDENTIAL_ENCRYPTION_KEY from protected environment configuration
    3. Derived deterministically from settings.JWT_SECRET
    Fails safely if no key material is available.
    """
    candidate = explicit_key or getattr(settings, "CREDENTIAL_ENCRYPTION_KEY", None)

    if candidate and candidate.strip():
        key_str = candidate.strip()
        # Check if already a valid 32-byte url-safe base64 key (44 chars ending in '=')
        if len(key_str) == 44:
            try:
                decoded = base64.urlsafe_b64decode(key_str)
                if len(decoded) == 32:
                    return key_str.encode("utf-8")
            except Exception:
                pass
        # Otherwise derive a standard key from the supplied passphrase
        return derive_fernet_key_from_secret(key_str)

    # Derive from JWT_SECRET as safe fallback
    jwt_secret = getattr(settings, "JWT_SECRET", None)
    if jwt_secret and jwt_secret.strip():
        return derive_fernet_key_from_secret(jwt_secret.strip())

    raise RuntimeError(
        "Credential encryption key is missing. Configure CREDENTIAL_ENCRYPTION_KEY or JWT_SECRET."
    )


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


def decrypt_credential(ciphertext: Optional[str], key: Optional[bytes] = None) -> Optional[str]:
    """
    Decrypts a stored credential.
    If prefixed with enc:v1:, decrypts using Fernet.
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
        fernet_key = key or get_credential_fernet_key()
        fernet = Fernet(fernet_key)
        try:
            decrypted_bytes = fernet.decrypt(raw_payload.encode("utf-8"))
            return decrypted_bytes.decode("utf-8")
        except InvalidToken as e:
            logger.error("Failed to decrypt stored credential: key mismatch or corrupted ciphertext.")
            raise RuntimeError("Failed to decrypt stored credential: key mismatch or corrupted ciphertext.") from e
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
