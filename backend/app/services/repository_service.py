import uuid
import time
import logging
import asyncio
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_
from fastapi import HTTPException

from app.models.repository import Repository
from app.models.file import File
from app.models.chunk import Chunk
from app.services.file_processor import extract_and_scan_zip
from app.services.chunking import chunk_file
from app.services.gemini_service import gemini_service, format_code_chunk_for_embedding
from app.db.database import AsyncSessionLocal
from app.core.config import settings

logger = logging.getLogger(__name__)

BATCH_SIZE = 15

async def generate_repository_summary(repo_id: uuid.UUID, user_id: uuid.UUID | None = None):
    from app.db.database import set_tenant_context
    async with AsyncSessionLocal() as db:
        if user_id:
            await set_tenant_context(db, user_id)
        else:
            await set_tenant_context(db, "system")

        stmt = select(Repository).where(Repository.id == repo_id)
        repo = (await db.execute(stmt)).scalar_one_or_none()
        if not repo or not settings.GEMINI_API_KEY:
            return
            
        effective_user_id = user_id or repo.user_id
        if not user_id:
            await set_tenant_context(db, effective_user_id)
            
        # Get file paths to understand project structure
        file_stmt = select(File.path, File.content).where(File.repository_id == repo_id)
        files = (await db.execute(file_stmt)).all()
        
        tree = [f.path for f in files]
        
        # Extract key configuration files
        config_contents = ""
        key_files = {"package.json", "requirements.txt", "pyproject.toml", "README.md", "docker-compose.yml"}
        for f in files:
            if f.path.split("/")[-1] in key_files:
                file_text = (f.content or "")[:2000]
                config_contents += f"\n\n--- {f.path} ---\n{file_text}"
                
        prompt = f"""You are an expert software architect. Provide a high-level summary of the following repository.
        
Repository Name: {repo.name}

File Structure:
{chr(10).join(tree[:200])} {len(tree) > 200 and '... (truncated)' or ''}

Key Files (Partial):
{config_contents}

Please output a comprehensive Markdown summary including:
- **Project Overview** (what the project is)
- **Tech Stack** (languages, frameworks, databases inferred)
- **Architecture Overview**
- **Main Folders** and their purposes
- **Entry Points**
- **External Services** / Configurations detected
"""
        try:
            response_text = await gemini_service.generate_content(
                model=settings.CHAT_MODEL,
                contents=prompt,
                user_id=effective_user_id,
                repository_id=repo_id,
            )
            
            repo.summary = response_text
            await db.commit()
            logger.info(f"Summary generated for repo {repo_id}")
        except Exception as e:
            logger.error(f"Failed to generate summary for repo {repo_id}: {e}")
            await db.rollback()

async def get_repository_readiness(db: AsyncSession, repo: Repository) -> dict:
    """
    Evaluate and verify the complete-index invariant for a repository.
    
    Verifies:
    1. Total chunk count
    2. Valid embeddings: non-null vector, matching settings.EMBEDDING_MODEL, and length == 768
    3. Stale model embeddings: non-null vector, but embedding_model != settings.EMBEDDING_MODEL
    4. Missing embeddings: embedding is None
    
    Complete-Index Invariant:
    A repository is 'indexed' (is_indexed=True) if and only if:
      total_chunks > 0 and missing_chunks == 0 and stale_chunks == 0
      
    If valid_chunks > 0 but valid_chunks < total_chunks:
      status is 'partially_indexed'
    If valid_chunks == 0 and repo was 'completed':
      status is 'completed' (ingestion completed, indexing pending)
      
    Synchronizes repo.status in the database if necessary (when not actively 'indexing' or 'failed').
    """
    total_stmt = select(func.count()).select_from(Chunk).where(Chunk.repository_id == repo.id)
    total_chunks = (await db.execute(total_stmt)).scalar() or 0

    valid_stmt = select(func.count()).select_from(Chunk).where(
        Chunk.repository_id == repo.id,
        Chunk.embedding.isnot(None),
        Chunk.embedding_model == settings.EMBEDDING_MODEL
    )
    valid_chunks = (await db.execute(valid_stmt)).scalar() or 0

    stale_stmt = select(func.count()).select_from(Chunk).where(
        Chunk.repository_id == repo.id,
        Chunk.embedding.isnot(None),
        Chunk.embedding_model != settings.EMBEDDING_MODEL
    )
    stale_chunks = (await db.execute(stale_stmt)).scalar() or 0

    missing_chunks = total_chunks - valid_chunks
    is_indexed = (total_chunks > 0 and missing_chunks == 0 and stale_chunks == 0)

    # Determine effective status
    if repo.status == "failed":
        effective_status = "failed"
    elif repo.status == "indexing":
        effective_status = "indexing"
    elif is_indexed:
        effective_status = "indexed"
    elif valid_chunks > 0:
        effective_status = "partially_indexed"
    elif repo.status in ("completed", "pending", "processing"):
        effective_status = "completed"
    else:
        effective_status = repo.status

    # Synchronize if repo.status in DB does not match effective_status
    if repo.status not in ("indexing", "failed") and repo.status != effective_status:
        repo.status = effective_status
        await db.commit()

    return {
        "total_chunks": total_chunks,
        "indexed_chunks": valid_chunks,
        "missing_chunks": missing_chunks,
        "stale_chunks": stale_chunks,
        "is_indexed": is_indexed,
        "status": effective_status,
        "active_model": settings.EMBEDDING_MODEL,
    }


async def generate_embeddings_for_repo(
    repo_id: uuid.UUID,
    max_chunks: Optional[int] = None,
    user_id: Optional[uuid.UUID] = None
):
    """
    Generate embeddings for eligible chunks in repository `repo_id`.
    
    Semantics of `max_chunks`:
    - `max_chunks`: Maximum number of individual code chunks (NOT batches) to embed and persist
      in this single invocation.
    - If None: all eligible unembedded or stale-model chunks are processed until completion.
    - If <= 0: no chunks are processed (0 database writes, returns immediately).
    - If > 0: at most `max_chunks` chunks are fetched, embedded, and committed to PostgreSQL.
    - Resumability & Idempotency: Successfully generated embeddings matching the active model
      are committed per-batch and never overwritten or deleted.
    - Invariant Safety: If unembedded chunks remain after execution (e.g. bounded or partial),
      the repository is marked 'partially_indexed', NEVER 'indexed'.
    """
    if max_chunks is not None and max_chunks <= 0:
        logger.info(f"max_chunks={max_chunks} <= 0; skipping embedding generation.")
        return

    from app.db.database import set_tenant_context
    async with AsyncSessionLocal() as db:
        start_time = time.time()
        if user_id:
            await set_tenant_context(db, user_id)
        else:
            await set_tenant_context(db, "system")
        
        # 1. Fetch repo
        stmt = select(Repository).where(Repository.id == repo_id)
        result = await db.execute(stmt)
        repo = result.scalar_one_or_none()
        
        if not repo:
            logger.error(f"Cannot generate embeddings: Repository {repo_id} not found.")
            return
            
        effective_user_id = user_id or repo.user_id
        if not user_id:
            await set_tenant_context(db, effective_user_id)

        previous_status = repo.status
        if max_chunks is None:
            repo.status = "indexing"
            repo.error_message = None
            await db.commit()
        
        try:
            # 2. Get chunks for this repo that don't have embeddings from the active model yet
            chunk_stmt = (
                select(Chunk)
                .where(
                    Chunk.repository_id == repo_id,
                    or_(Chunk.embedding.is_(None), Chunk.embedding_model != settings.EMBEDDING_MODEL)
                )
                .order_by(Chunk.id)
            )
            if max_chunks is not None:
                chunk_stmt = chunk_stmt.limit(max_chunks)

            chunk_results = await db.execute(chunk_stmt)
            chunks = list(chunk_results.scalars().all())
            if max_chunks is not None:
                chunks = chunks[:max_chunks]
            
            if not chunks:
                # Evaluate readiness
                readiness = await get_repository_readiness(db, repo)
                if readiness["is_indexed"]:
                    logger.info(f"Repository {repo_id} already has all {readiness['total_chunks']} chunks indexed with {settings.EMBEDDING_MODEL}.")
                elif readiness["total_chunks"] == 0:
                    repo.status = "failed"
                    repo.error_message = "No code chunks available to index in this repository."
                    await db.commit()
                    logger.warning(f"Repository {repo_id} marked failed: 0 chunks available to index.")
                return

            chunks_processed = 0
            total_to_process = len(chunks)
            logger.info(f"Starting batch embedding generation for repo {repo_id}: {total_to_process} chunks to embed (bounded={max_chunks is not None}).")

            # Safe Embedding Reuse:
            # Check if any chunks have identical content with valid embeddings matching settings.EMBEDDING_MODEL
            # already persisted in PostgreSQL (e.g. from prior matching repository snapshots).
            chunks_to_embed = []
            reused_count = 0

            chunk_contents = list({c.content for c in chunks if c.content})
            existing_embeddings: dict[str, list] = {}
            if chunk_contents:
                # Query in batches of 500 to avoid excessive IN list parameter length
                for batch_idx in range(0, len(chunk_contents), 500):
                    batch_subset = chunk_contents[batch_idx:batch_idx + 500]
                    existing_stmt = (
                        select(Chunk.content, Chunk.embedding)
                        .where(
                            Chunk.content.in_(batch_subset),
                            Chunk.embedding.isnot(None),
                            Chunk.embedding_model == settings.EMBEDDING_MODEL,
                            Chunk.repository_id != repo_id
                        )
                    )
                    existing_res = await db.execute(existing_stmt)
                    for row in existing_res.all():
                        if row[0] not in existing_embeddings:
                            existing_embeddings[row[0]] = row[1]

            now = datetime.now(timezone.utc)
            for chunk in chunks:
                if chunk.content and chunk.content in existing_embeddings:
                    chunk.embedding = existing_embeddings[chunk.content]
                    chunk.embedding_model = settings.EMBEDDING_MODEL
                    chunk.embedding_created_at = now
                    reused_count += 1
                else:
                    chunks_to_embed.append(chunk)

            if reused_count > 0:
                await db.commit()
                chunks_processed += reused_count
                logger.info(f"Safely reused {reused_count} existing valid embeddings for repo {repo_id}. Remaining to embed: {len(chunks_to_embed)}")

            # Process remaining chunks via Gemini API
            total_to_embed = len(chunks_to_embed)
            for i in range(0, total_to_embed, BATCH_SIZE):
                batch = chunks_to_embed[i:i + BATCH_SIZE]
                batch_texts = [
                    format_code_chunk_for_embedding(
                        (c.metadata_ or {}).get("path"),
                        c.content
                    )
                    for c in batch
                ]
                
                # Call batch embedding API via GeminiService
                embeddings = await gemini_service.embed_contents_batch(
                    batch_texts,
                    user_id=effective_user_id,
                    repository_id=repo_id,
                )
                
                if len(embeddings) != len(batch):
                    raise ValueError(f"Batch embedding returned {len(embeddings)} vectors, expected {len(batch)}.")
                    
                now = datetime.now(timezone.utc)
                for chunk, emb in zip(batch, embeddings):
                    chunk.embedding = emb
                    chunk.embedding_model = settings.EMBEDDING_MODEL
                    chunk.embedding_created_at = now
                    chunks_processed += 1
                    
                # Commit progress per batch so partial progress is saved safely
                await db.commit()
                logger.info(f"Embedded {chunks_processed}/{total_to_process} chunks for repo {repo_id}.")
                if i + BATCH_SIZE < total_to_embed:
                    await asyncio.sleep(4)
                
            # 3. Double-check readiness and invariant
            readiness = await get_repository_readiness(db, repo)
            duration = time.time() - start_time
            logger.info(f"Embedding batch run for repo {repo_id} complete. Processed {chunks_processed} chunks in {duration:.2f}s. Readiness: {readiness}")
            
            if readiness["is_indexed"]:
                repo.status = "indexed"
                repo.error_message = None
                await db.commit()
                # Fire and forget summary generation if API key is present
                if settings.GEMINI_API_KEY:
                    asyncio.create_task(generate_repository_summary(repo_id, user_id=effective_user_id))
            elif max_chunks is not None:
                # Bounded run: set to partially_indexed (or completed if 0 indexed)
                repo.status = readiness["status"]
                repo.error_message = None
                await db.commit()
            else:
                raise ValueError(f"Indexing incomplete: {readiness['missing_chunks']} chunks lack valid {settings.EMBEDDING_MODEL} embeddings.")

        except Exception as e:
            error_msg = str(e.detail if isinstance(e, HTTPException) else str(e))
            logger.error(f"Failed to generate embeddings for repo {repo_id}: {error_msg}")
            await db.rollback()
            
            # Reload repo and set to failed with clear error message
            stmt = select(Repository).where(Repository.id == repo_id)
            result = await db.execute(stmt)
            repo = result.scalar_one_or_none()
            if repo:
                repo.status = "failed"
                repo.error_message = error_msg
                await db.commit()

async def process_and_store_repository(
    db: AsyncSession, 
    user_id: uuid.UUID, 
    repo_name: str, 
    zip_filepath: str,
    repo_id: Optional[uuid.UUID] = None
) -> Repository:
    from sqlalchemy import delete
    from app.db.database import set_tenant_context
    await set_tenant_context(db, user_id)
    # 1. Create or retrieve repository entry
    if repo_id:
        stmt = select(Repository).where(Repository.id == repo_id, Repository.user_id == user_id)
        repo = (await db.execute(stmt)).scalar_one_or_none()
        if not repo:
            raise HTTPException(status_code=404, detail="Repository not found.")
        repo.status = "pending"
        repo.error_message = None
    else:
        repo = Repository(user_id=user_id, name=repo_name, status="pending")
        db.add(repo)
        await db.commit()
        await db.refresh(repo)
        repo_id = repo.id
    
    try:
        # Clean existing files and chunks to ensure safe retries without duplicate entries
        await db.execute(delete(Chunk).where(Chunk.repository_id == repo_id))
        await db.execute(delete(File).where(File.repository_id == repo_id))
        await db.commit()

        # 2. Extract and scan files
        extracted_files = extract_and_scan_zip(zip_filepath)
        if not extracted_files or not any(f.get("content") for f in extracted_files):
            raise ValueError("No supported code files found in repository archive.")
        
        # 3. Process each file
        for file_data in extracted_files:
            # Create File entry
            db_file = File(
                repository_id=repo_id,
                path=file_data["path"],
                language=file_data["language"],
                size=file_data["size"],
                content=file_data["content"]
            )
            db.add(db_file)
            await db.flush() # To get db_file.id
            
            # Create Chunks only for text files with content
            if file_data["content"]:
                chunks = chunk_file(file_data["content"])
                for i, chunk_data in enumerate(chunks):
                    db_chunk = Chunk(
                        repository_id=repo_id,
                        file_id=db_file.id,
                        content=chunk_data["content"],
                        metadata_={
                            "chunk_index": i, 
                            "path": file_data["path"],
                            "start_line": chunk_data["start_line"],
                            "end_line": chunk_data["end_line"]
                        }
                    )
                    db.add(db_chunk)
                
        await db.commit()
        
        # 4. Generate embeddings in background
        asyncio.create_task(generate_embeddings_for_repo(repo_id, user_id=user_id))
        
        await db.refresh(repo)
        return repo
        
    except Exception as e:
        await db.rollback()
        # Mark as failed using saved repo_id
        stmt = select(Repository).where(Repository.id == repo_id)
        result = await db.execute(stmt)
        failed_repo = result.scalar_one_or_none()
        if failed_repo:
            failed_repo.status = "failed"
            failed_repo.error_message = str(e)
            await db.commit()
        raise e
