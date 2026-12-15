#!/usr/bin/env python3
"""
CodeBase AI — Secure Offline Administrator Bootstrap CLI

Promotes an existing, verified user account to superuser status.
Requirements:
1. Offline CLI execution only (no public endpoint can create administrators).
2. Requires an existing, verified account.
3. Concurrency-safe via transaction-scoped advisory locking.
4. Clean audit logging without exposing credentials or tokens.
"""

import sys
import os
import argparse
import asyncio
import logging
from sqlalchemy import select, text

# Add backend directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.db.database import AsyncSessionLocal
from app.models.user import User

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("create_superuser")

SUPERUSER_BOOTSTRAP_LOCK_ID = 718291039


async def promote_superuser(email: str, confirm_approval: bool = False) -> bool:
    normalized_email = email.strip().lower()
    if not normalized_email:
        logger.error("Email address cannot be empty.")
        return False

    if not confirm_approval:
        logger.error("Account promotion requires explicit operator approval flag: --confirm-approval (DL-01).")
        logger.error("Operator must explicitly authorize granting superuser privileges to this account.")
        return False

    async with AsyncSessionLocal() as session:
        async with session.begin():
            # Acquire transaction-scoped advisory lock if running on PostgreSQL
            if session.bind and session.bind.dialect.name == "postgresql":
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(:lock_id)"),
                    {"lock_id": SUPERUSER_BOOTSTRAP_LOCK_ID}
                )

            stmt = select(User).where(User.email == normalized_email).with_for_update()
            result = await session.execute(stmt)
            user = result.scalar_one_or_none()

            if user is None:
                logger.error(f"Account promotion failed: No account found for email '{normalized_email}'.")
                logger.error("Promotion requires an existing, pre-registered account.")
                return False

            if not getattr(user, "is_verified", False):
                logger.error(f"Account promotion failed: Account '{normalized_email}' is not verified.")
                logger.error("Promotion requires an existing, verified account.")
                return False

            if getattr(user, "is_superuser", False):
                logger.info(f"Account '{normalized_email}' is already an administrator. No changes applied.")
                return True

            user.is_superuser = True
            logger.info(f"AUDIT: Operator explicitly confirmed superuser promotion for '{normalized_email}' (UUID: {user.id}).")
            return True


def main():
    parser = argparse.ArgumentParser(description="CodeBase AI Administrator Bootstrap Utility")
    parser.add_argument("--email", type=str, required=True, help="Email of existing account to promote")
    parser.add_argument("--confirm-approval", action="store_true", help="Explicit operator authorization to promote the selected account")
    args = parser.parse_args()

    success = asyncio.run(promote_superuser(args.email, confirm_approval=args.confirm_approval))
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
