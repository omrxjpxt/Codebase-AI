#!/usr/bin/env python3
"""
Purge Sensitive Indexed Data Script (Wave 3 - Phase 7)

Scans the database for any historical indexed files and chunks that contain
sensitive filenames, secrets, private keys, or credential material.
Supports dry-run verification and transactional atomic purging with audit logging.
"""

import sys
import os
import argparse
import asyncio
import logging
from typing import List, Dict, Any

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select, delete, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.services.file_processor import is_sensitive_path, contains_secret_material
from app.models.file import File
from app.models.chunk import Chunk
from app.models.audit import SecurityAuditLog

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("purge_sensitive_data")


async def scan_and_purge(dry_run: bool = True) -> Dict[str, Any]:
    # Use migration/admin URL to ensure necessary administrative privileges for maintenance
    admin_url = getattr(settings, "MIGRATION_DATABASE_URL", None) or settings.DATABASE_URL
    engine = create_async_engine(admin_url, echo=False)
    async_session = sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    results = {
        "files_scanned": 0,
        "sensitive_files_found": [],
        "chunks_scanned": 0,
        "sensitive_chunks_found": [],
        "purged_files_count": 0,
        "purged_chunks_count": 0,
        "dry_run": dry_run,
    }

    async with async_session() as session:
        # 1. Scan files by path and content
        file_stmt = select(File)
        file_rows = (await session.execute(file_stmt)).scalars().all()
        results["files_scanned"] = len(file_rows)

        sensitive_file_ids = []
        for f in file_rows:
            is_sensitive = False
            reason = []

            # Check filename / path
            if is_sensitive_path(f.path):
                is_sensitive = True
                reason.append(f"Sensitive path pattern: {f.path}")

            # Check content if text
            if f.content and contains_secret_material(f.content):
                is_sensitive = True
                reason.append("Contains secret or private key material in content")

            if is_sensitive:
                sensitive_file_ids.append(f.id)
                results["sensitive_files_found"].append({
                    "id": str(f.id),
                    "repository_id": str(f.repository_id),
                    "path": f.path,
                    "reasons": reason,
                })

        # 2. Scan chunks for embedded secrets
        chunk_stmt = select(Chunk)
        chunk_rows = (await session.execute(chunk_stmt)).scalars().all()
        results["chunks_scanned"] = len(chunk_rows)

        sensitive_chunk_ids = []
        for c in chunk_rows:
            # Chunk belongs to an identified sensitive file, or its content contains secret material
            if c.file_id in sensitive_file_ids or (c.content and contains_secret_material(c.content)):
                sensitive_chunk_ids.append(c.id)
                results["sensitive_chunks_found"].append({
                    "id": str(c.id),
                    "repository_id": str(c.repository_id),
                    "file_id": str(c.file_id),
                })

        # 3. Purge if not dry run
        if not dry_run:
            if sensitive_chunk_ids:
                del_chunks = delete(Chunk).where(Chunk.id.in_(sensitive_chunk_ids))
                await session.execute(del_chunks)
                results["purged_chunks_count"] = len(sensitive_chunk_ids)

            if sensitive_file_ids:
                del_files = delete(File).where(File.id.in_(sensitive_file_ids))
                await session.execute(del_files)
                results["purged_files_count"] = len(sensitive_file_ids)

            # Audit record
            audit_entry = SecurityAuditLog(
                event_type="security.data_purge",
                actor_id="system_maintenance",
                outcome="success",
                reason=f"Purged {len(sensitive_file_ids)} sensitive files and {len(sensitive_chunk_ids)} chunks",
                metadata_={
                    "files_purged": len(sensitive_file_ids),
                    "chunks_purged": len(sensitive_chunk_ids),
                }
            )
            session.add(audit_entry)
            await session.commit()
            logger.info("Successfully purged %d files and %d chunks and logged security audit event.",
                        len(sensitive_file_ids), len(sensitive_chunk_ids))
        else:
            logger.info("[DRY RUN] Identified %d sensitive files and %d sensitive chunks.",
                        len(sensitive_file_ids), len(sensitive_chunk_ids))

    await engine.dispose()
    return results


def main():
    parser = argparse.ArgumentParser(description="Purge sensitive files and chunks from database.")
    parser.add_argument("--execute", action="store_true", help="Execute the actual purge (defaults to dry-run)")
    args = parser.parse_args()

    dry_run = not args.execute
    if dry_run:
        logger.info("Running in DRY-RUN mode. Use --execute to commit deletions.")
    else:
        logger.warning("EXECUTE MODE: Deleting identified sensitive files and chunks!")

    res = asyncio.run(scan_and_purge(dry_run=dry_run))
    print("\n" + "=" * 60)
    print("PURGE SCAN SUMMARY:")
    print(f"  Files scanned: {res['files_scanned']}")
    print(f"  Sensitive files found: {len(res['sensitive_files_found'])}")
    print(f"  Chunks scanned: {res['chunks_scanned']}")
    print(f"  Sensitive chunks found: {len(res['sensitive_chunks_found'])}")
    if not dry_run:
        print(f"  Files purged: {res['purged_files_count']}")
        print(f"  Chunks purged: {res['purged_chunks_count']}")
    print("=" * 60)


if __name__ == "__main__":
    main()
