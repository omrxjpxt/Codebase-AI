import logging
from typing import Optional, Any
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


async def rotate_credential_encryption_keys(
    db: AsyncSession,
    old_key: str,
    new_key: str,
    user_id: Optional[Any] = None,
    strict: bool = True
) -> dict:
    """
    Controlled, transaction-safe key rotation procedure:
    1. Preflight validates old_key and new_key on test canaries.
    2. Decrypts stored encrypted user credentials using old_key.
    3. Re-encrypts each credential using new_key.
    4. Commits atomically. If any error occurs (in strict mode), rolls back completely without altering rows.
    """
    if not old_key or not old_key.strip():
        raise RuntimeError("Old key must be provided for key rotation.")
    if not new_key or not new_key.strip():
        raise RuntimeError("New key must be provided for key rotation.")
    if old_key.strip() == new_key.strip():
        raise RuntimeError("New key must differ from old key to perform rotation.")

    from app.core.credential_crypto import parse_or_derive_fernet_key

    old_fernet_key = parse_or_derive_fernet_key(old_key.strip())
    new_fernet_key = parse_or_derive_fernet_key(new_key.strip())

    # 1. Preflight check
    try:
        canary = "rotation_canary_test_123"
        enc_old = encrypt_credential(canary, key=old_fernet_key)
        dec_old = decrypt_credential(enc_old, key=old_fernet_key)
        enc_new = encrypt_credential(canary, key=new_fernet_key)
        dec_new = decrypt_credential(enc_new, key=new_fernet_key)
        if dec_old != canary or dec_new != canary:
            raise RuntimeError("Key rotation preflight canary verification failed.")
    except Exception as e:
        logger.error(f"Key rotation preflight check failed: {e}")
        raise RuntimeError(f"Cannot perform key rotation: preflight validation failed: {e}") from e

    # 2. Query users with tokens (optionally scoped by user_id)
    stmt = select(User).where(User.github_access_token.isnot(None))
    if user_id:
        stmt = stmt.where(User.id == user_id)
    result = await db.execute(stmt)
    users = result.scalars().all()

    rotated_count = 0
    skipped_count = 0

    try:
        for user in users:
            raw_val = user.github_access_token
            if not raw_val or not raw_val.strip():
                continue

            if not is_credential_encrypted(raw_val):
                # Plaintext token: encrypt directly with new key
                user.github_access_token = encrypt_credential(raw_val, key=new_fernet_key)
                rotated_count += 1
                continue

            # Decrypt with old key
            try:
                decrypted_val = decrypt_credential(raw_val, key=old_fernet_key)
            except Exception as e:
                if strict:
                    logger.error(f"Rotation failure: failed to decrypt token for user {user.id} with old key.")
                    raise RuntimeError(
                        f"Key rotation aborted: unable to decrypt user credential with provided old key. "
                        f"Transaction rolled back; existing database records unchanged."
                    ) from e
                else:
                    logger.info(f"Skipping user {user.id}: token not encrypted with old key.")
                    skipped_count += 1
                    continue

            # Re-encrypt with new key
            reencrypted_val = encrypt_credential(decrypted_val, key=new_fernet_key)
            user.github_access_token = reencrypted_val
            rotated_count += 1

        if rotated_count > 0:
            await db.commit()
            logger.info(f"Successfully rotated encryption keys for {rotated_count} user credentials.")
        else:
            logger.info("No credentials required key rotation.")

        return {
            "status": "success",
            "total_users_examined": len(users),
            "rotated_count": rotated_count,
            "skipped_count": skipped_count
        }

    except Exception as e:
        await db.rollback()
        logger.error(f"Key rotation encountered an error and rolled back cleanly: {e}")
        raise e
