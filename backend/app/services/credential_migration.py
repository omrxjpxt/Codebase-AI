import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.user import User
from app.core.credential_crypto import (
    encrypt_credential,
    decrypt_credential,
    is_credential_encrypted,
)

logger = logging.getLogger(__name__)


async def migrate_plaintext_user_tokens(db: AsyncSession) -> dict:
    """
    Transaction-safe, restartable, and idempotent procedure to migrate any legacy plaintext
    github_access_token records in the database to Fernet encryption-at-rest (enc:v1:...).
    Preserves all existing user records. Does not overwrite or destroy credentials if
    the encryption key is missing or invalid.
    """
    # 1. Preflight safety check: verify encryption key is functional before touching database
    try:
        probe = "probe_test_token_123456"
        encrypted_probe = encrypt_credential(probe)
        decrypted_probe = decrypt_credential(encrypted_probe)
        if decrypted_probe != probe:
            raise RuntimeError("Credential encryption sanity check failed.")
    except Exception as e:
        logger.error(f"Cannot perform token migration: encryption key is invalid or unavailable: {e}")
        raise RuntimeError(f"Cannot perform token migration: encryption key is unavailable: {e}") from e

    # 2. Query users with tokens
    stmt = select(User).where(User.github_access_token.isnot(None))
    result = await db.execute(stmt)
    users = result.scalars().all()

    migrated_count = 0
    already_encrypted_count = 0

    for user in users:
        raw_val = user.github_access_token
        if not raw_val or not raw_val.strip():
            continue

        if is_credential_encrypted(raw_val):
            already_encrypted_count += 1
            continue

        # Encrypt the plaintext token
        encrypted_token = encrypt_credential(raw_val)
        user.github_access_token = encrypted_token
        migrated_count += 1

    if migrated_count > 0:
        await db.commit()
        logger.info(f"Successfully migrated {migrated_count} user GitHub access tokens to encrypted storage.")
    else:
        logger.info(f"No plaintext tokens to migrate. {already_encrypted_count} tokens already encrypted.")

    return {
        "total_users_with_tokens": len(users),
        "migrated_count": migrated_count,
        "already_encrypted_count": already_encrypted_count
    }
