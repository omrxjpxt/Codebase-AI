import os
import re
import shutil
import tempfile
import uuid
import asyncio
from typing import List, Optional, Dict, Any
from pydantic import BaseModel
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, status, Header, Query, Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, case

from app.db.database import get_db
from app.models.user import User
from app.models.repository import Repository
from app.models.file import File as DBFile
from app.models.chunk import Chunk
from app.schemas.repository import (
    RepositoryResponse,
    RepositoryDetailResponse,
    GithubLinkRequest,
    PullRequestListResponse,
    PullRequestAnalyzeRequest,
)
from app.schemas.file import FileResponse
from app.schemas.chunk import ChunkResponse
from app.schemas.chat import AskRequest, AskResponse
from app.core.config import settings
from app.services.provider_quota import quota
from app.api.dependencies import get_current_user
from app.services.file_processor import ArchiveError
from app.services.repository_service import (
    IMPORT_FAILED, public_repository_error,
    process_and_store_repository,
    generate_embeddings_for_repo,
    get_repository_readiness,
    compute_readiness_from_counts,
    ensure_repository_chat_ready,
    schedule_background_task,
)
from app.core.ai_timing import measure
from app.services.retrieval_service import build_repository_prompt, repository_chat_config, retrieve_relevant_chunks
from app.schemas.impact_analysis import ImpactAnalysisRequest, ImpactAnalysisResponse
from app.services.impact_analysis_service import analyze_change_impact
from app.schemas.change_set import ChangeSetAnalysisRequest, ChangeSetAnalysisResponse, PullRequestAnalysisMetadata
from app.services.change_set_service import analyze_change_set
from app.services.github_service import (
    parse_github_repo_owner_name,
    get_effective_github_token,
    fetch_github_pull_requests,
    fetch_github_pull_request_diff,
    evaluate_snapshot_consistency,
    get_repository_commit_sha,
)
from app.schemas.comparison import ArchitectureComparisonRequest, ArchitectureComparisonResponse
from app.services.architecture_comparison_service import compare_repository_architectures

router = APIRouter(prefix="/repositories", tags=["repositories"])

def _serialize_repository(repo: Repository, readiness: dict, file_count: int) -> dict:
    return {
        "id": repo.id,
        "name": repo.name,
        "github_url": repo.github_url,
        "commit_sha": repo.commit_sha,
        "user_id": repo.user_id,
        "status": readiness["status"],
        "error_message": public_repository_error(repo.error_message),
        "indexing_limit": settings.MAX_INDEXING_CHUNKS_PER_RUN,
        "summary": repo.summary,
        "upload_date": repo.upload_date,
        "file_count": file_count,
        "chunk_count": readiness["total_chunks"],
        "indexed_chunk_count": readiness["indexed_chunks"],
        "is_indexed": readiness["is_indexed"],
    }


async def _load_and_serialize_repository(db: AsyncSession, repo: Repository) -> dict:
    readiness = await get_repository_readiness(db, repo)
    file_count_stmt = select(func.count()).select_from(DBFile).where(DBFile.repository_id == repo.id)
    file_count = (await db.execute(file_count_stmt)).scalar() or 0
    return _serialize_repository(repo, readiness, file_count)


async def _store_archive(db, user_id, name, path, **metadata):
    try:
        repo = await process_and_store_repository(db, user_id, name, path, **metadata)
        return await _load_and_serialize_repository(db, repo)
    except ArchiveError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    except Exception:
        await db.rollback()
        raise HTTPException(500, IMPORT_FAILED) from None


async def _download_archive(download):
    try:
        return await download
    except ArchiveError as exc:
        raise HTTPException(exc.status_code, str(exc)) from None
    except Exception:
        raise HTTPException(502, "GitHub download failed. Check the repository, commit and access, then retry.") from None


@router.post("/upload", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
async def upload_repository(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    if not file.filename or not file.filename.strip():
        raise HTTPException(status_code=400, detail="Filename is required")

    if "\x00" in file.filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    safe_filename = os.path.basename(file.filename.replace("\\", "/")).strip()
    if not safe_filename or safe_filename in (".", "..") or ".." in safe_filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    if not safe_filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only ZIP files are supported")

    if file.size and file.size > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE_MB} MB.")

    repo_name = safe_filename[:-4].strip() or "uploaded-repository"

    # Save uploaded file with chunked streaming and strict size limits
    os.makedirs(settings.UPLOAD_DIRECTORY, exist_ok=True)
    temp_path = os.path.join(settings.UPLOAD_DIRECTORY, f"{uuid.uuid4()}.zip")
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    total_bytes = 0

    try:
        with open(temp_path, 'wb') as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE_MB} MB."
                    )
                f.write(chunk)

        return await _store_archive(db, current_user.id, repo_name, temp_path)
    except OSError:
        raise HTTPException(500, IMPORT_FAILED) from None
    finally:
        if settings.DELETE_UPLOADED_ZIP_AFTER_INDEXING and os.path.exists(temp_path):
            os.remove(temp_path)

class GithubImportRequest(BaseModel):
    github_url: str

@router.post("/github-import", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
async def import_github_repository(
    request: GithubImportRequest,
    x_github_token: Optional[str] = Header(None, alias="X-GitHub-Token"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    from app.services.github_service import download_github_repo

    owner, repo_name = parse_github_repo_owner_name(request.github_url)
    canonical_url = f"https://github.com/{owner}/{repo_name}"
    token = get_effective_github_token(current_user, header_token=x_github_token, allow_server_fallback=False)

    temp_path = await _download_archive(download_github_repo(canonical_url, token=token))
    try:
        commit_sha = await get_repository_commit_sha(owner, repo_name, ref="HEAD", token=token)
        return await _store_archive(db, current_user.id, repo_name, temp_path,
                                    github_url=canonical_url, commit_sha=commit_sha)
    finally:
        if settings.DELETE_UPLOADED_ZIP_AFTER_INDEXING and os.path.exists(temp_path):
            os.remove(temp_path)

@router.get("", response_model=List[RepositoryResponse])
async def list_repositories(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    stmt = (
        select(Repository)
        .where(Repository.user_id == current_user.id)
        .order_by(Repository.upload_date.desc())
    )
    repos = (await db.execute(stmt)).scalars().all()
    if not repos:
        return []

    repo_ids = [r.id for r in repos]

    file_counts_stmt = (
        select(DBFile.repository_id, func.count(DBFile.id))
        .where(DBFile.repository_id.in_(repo_ids))
        .group_by(DBFile.repository_id)
    )
    file_counts = dict((await db.execute(file_counts_stmt)).all())

    chunk_stats_stmt = (
        select(
            Chunk.repository_id,
            func.count(Chunk.id).label("total_chunks"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (Chunk.embedding.isnot(None)) & (Chunk.embedding_model == settings.EMBEDDING_MODEL),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("valid_chunks"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (Chunk.embedding.isnot(None)) & (Chunk.embedding_model.is_distinct_from(settings.EMBEDDING_MODEL)),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("stale_chunks"),
        )
        .where(Chunk.repository_id.in_(repo_ids))
        .group_by(Chunk.repository_id)
    )
    chunk_stats_rows = (await db.execute(chunk_stats_stmt)).all()
    chunk_stats_map = {
        row.repository_id: (int(row.total_chunks or 0), int(row.valid_chunks or 0), int(row.stale_chunks or 0))
        for row in chunk_stats_rows
    }

    response_list = []
    status_updated = False
    for repo in repos:
        total_chunks, valid_chunks, stale_chunks = chunk_stats_map.get(repo.id, (0, 0, 0))
        readiness = compute_readiness_from_counts(repo.status, total_chunks, valid_chunks, stale_chunks)
        if repo.status not in ("indexing", "failed") and repo.status != readiness["status"]:
            repo.status = readiness["status"]
            status_updated = True
        response_list.append(_serialize_repository(repo, readiness, int(file_counts.get(repo.id, 0))))

    if status_updated:
        await db.commit()

    return response_list

async def get_repository_model_or_404(
    id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession
) -> Repository:
    stmt = select(Repository).where(Repository.id == id, Repository.user_id == user_id)
    result = await db.execute(stmt)
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    return repo

@router.get("/{id}", response_model=RepositoryDetailResponse)
async def get_repository(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    repo = await get_repository_model_or_404(id, current_user.id, db)
    readiness = await get_repository_readiness(db, repo)
    
    # Stable preview: rank source languages before docs, metadata and binary files.
    counts = (await db.execute(
        select(DBFile.language, func.count()).where(DBFile.repository_id == id)
        .group_by(DBFile.language)
    )).all()
    file_count = sum(n for _, n in counts)
    skipped_text_files = await db.scalar(select(func.count()).select_from(DBFile).where(
        DBFile.repository_id == id, DBFile.skip_reason.isnot(None), DBFile.language != "Binary"
    ))
    secondary = {"Markdown", "JSON", "TOML", "YAML", "XML"}
    other = {"Binary", "Text", "Gitignore", "Unknown"}
    languages = [lang for lang, _ in sorted(
        ((lang, n) for lang, n in counts if lang),
        key=lambda row: (2 if row[0] in other else int(row[0] in secondary), -row[1], row[0]),
    )]

    return {
        "id": repo.id,
        "name": repo.name,
        "github_url": repo.github_url,
        "commit_sha": repo.commit_sha,
        "user_id": repo.user_id,
        "status": readiness["status"],
        "error_message": public_repository_error(repo.error_message),
        "indexing_limit": settings.MAX_INDEXING_CHUNKS_PER_RUN,
        "summary": repo.summary,
        "upload_date": repo.upload_date,
        "file_count": file_count,
        "chunk_count": readiness["total_chunks"],
        "indexed_chunk_count": readiness["indexed_chunks"],
        "is_indexed": readiness["is_indexed"],
        "languages": languages,
        "skipped_text_files": skipped_text_files,
        "kill_switch_active": settings.AI_SPENDING_KILL_SWITCH,
    }

@router.get("/{id}/files", response_model=List[FileResponse])
async def get_repository_files(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Verify ownership
    repo = await get_repository_model_or_404(id, current_user.id, db)
    
    from sqlalchemy.orm import defer
    stmt = select(DBFile).options(defer(DBFile.content)).where(DBFile.repository_id == repo.id)
    result = await db.execute(stmt)
    return result.scalars().all()

@router.get("/{id}/files/{file_id}/content")
async def get_file_content(
    id: uuid.UUID,
    file_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Verify repo ownership
    repo = await get_repository_model_or_404(id, current_user.id, db)
    
    stmt = select(DBFile).where(DBFile.id == file_id, DBFile.repository_id == repo.id)
    file_obj = (await db.execute(stmt)).scalar_one_or_none()
    
    if not file_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
        
    return {
        "filename": file_obj.path.split("/")[-1],
        "path": file_obj.path,
        "language": file_obj.language,
        "skip_reason": file_obj.skip_reason,
        "content": file_obj.content
    }

@router.get("/{id}/chunks", response_model=List[ChunkResponse])
async def get_repository_chunks(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Verify ownership
    repo = await get_repository_model_or_404(id, current_user.id, db)
    
    stmt = select(Chunk).where(Chunk.repository_id == repo.id)
    result = await db.execute(stmt)
    return result.scalars().all()

@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_repository(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    repo = await get_repository_model_or_404(id, current_user.id, db)
    await db.delete(repo)
    await db.commit()

@router.post("/{id}/reindex", response_model=RepositoryResponse)
async def reindex_repository(
    id: uuid.UUID,
    confirm: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    repo = await get_repository_model_or_404(id, current_user.id, db)
    
    if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI operations are temporarily disabled by the emergency spending kill switch."
        )

    if repo.status == "indexing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Repository is currently being indexed. Please wait until indexing completes."
        )

    # Check total chunks for workload limits & confirmation requirement
    total_chunks_stmt = select(func.count()).select_from(Chunk).where(Chunk.repository_id == id)
    total_chunks = (await db.execute(total_chunks_stmt)).scalar() or 0

    max_indexing_chunks = getattr(settings, "MAX_INDEXING_CHUNKS_PER_RUN", 5000)
    if total_chunks > max_indexing_chunks:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Repository chunk count ({total_chunks}) exceeds the hard indexing limit of {max_indexing_chunks} chunks."
        )

    max_free_chunks = getattr(settings, "MAX_FREE_REINDEX_CHUNKS", 150)
    if total_chunks > max_free_chunks and not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Repository reindexing of {total_chunks} chunks exceeds safe limit ({max_free_chunks}). Explicit confirmation required via confirm=true."
        )
        
    await quota(settings.EMBEDDING_MODEL, current_user.id, units=2, tokens=1, check_only=True)
    # Preserve valid active-model embeddings! Only reset chunks with stale or incompatible models
    stale_stmt = select(Chunk).where(
        Chunk.repository_id == id,
        Chunk.embedding.isnot(None),
        Chunk.embedding_model.is_distinct_from(settings.EMBEDDING_MODEL)
    )
    stale_result = await db.execute(stale_stmt)
    for chunk in stale_result.scalars():
        chunk.embedding = None
        chunk.embedding_model = None
        chunk.embedding_created_at = None
        
    repo.status = "indexing"
    repo.error_message = None
    await db.commit()
    
    schedule_background_task(generate_embeddings_for_repo(repo.id, user_id=current_user.id))
    
    file_count_stmt = select(func.count()).select_from(DBFile).where(DBFile.repository_id == id)
    file_count = (await db.execute(file_count_stmt)).scalar() or 0
    readiness = await get_repository_readiness(db, repo)
    
    return _serialize_repository(repo, {**readiness, "status": "indexing", "is_indexed": False}, file_count)


@router.post("/{id}/generate-summary", response_model=RepositoryResponse)
async def generate_repository_summary_endpoint(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    repo = await get_repository_model_or_404(id, current_user.id, db)

    if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI spending kill switch is active. Summary generation is temporarily paused.",
        )

    if not settings.GEMINI_API_KEY or not settings.GEMINI_API_KEY.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GEMINI_API_KEY is not configured",
        )

    await quota(settings.CHAT_MODEL, current_user.id, units=2, tokens=1, check_only=True)
    if (repo.error_message or "").startswith("AI generation "):
        repo.error_message = None
        await db.commit()
    from app.services.repository_service import generate_repository_summary
    schedule_background_task(generate_repository_summary(repo.id, user_id=current_user.id))

    return await _load_and_serialize_repository(db, repo)


@router.post("/{id}/ask", response_model=AskResponse)
async def ask_repository_question(
    id: uuid.UUID,
    request: AskRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # Apply the same chat rate limit for the non-streaming endpoint.
    from app.core.rate_limiter import api_chat_limiter
    await api_chat_limiter.check_async(str(current_user.id), db=db)
    repo = await get_repository_model_or_404(id, current_user.id, db)
    readiness = await ensure_repository_chat_ready(db, repo)

    # The readiness aggregate already verified matching vectors.
    await db.commit()
    with measure("retrieval"):
        sources_data = await retrieve_relevant_chunks(db, id, request.question, top_k=8, user_id=current_user.id, ready=True)
    if not sources_data:
        raise HTTPException(409, "No matching sources available. Check the repository index.")
    with measure("prompt"):
        prompt = build_repository_prompt(repo.name, readiness, request.question, sources_data)
    await db.commit()

    try:
        from app.services.gemini_service import gemini_service
        response_text = await gemini_service.generate_content(
            model=settings.CHAT_MODEL,
            contents=prompt,
            config=repository_chat_config(settings.CHAT_MODEL),
            user_id=current_user.id,
            repository_id=id,
        )
        return AskResponse(answer=response_text, sources=sources_data)
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail="AI request failed.") from e

@router.post("/{id}/impact-analysis", response_model=ImpactAnalysisResponse)
async def get_change_impact_analysis(
    id: uuid.UUID,
    request: ImpactAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Evidence-based Change Impact Analysis for a file or symbol.
    Determines downstream blast radius using static AST dependency analysis
    and grounded Gemini-3.8-Flash explanation.
    """
    return await analyze_change_impact(
        db=db,
        repo_id=id,
        user_id=current_user.id,
        target_file_path=request.file_path,
        symbol_name=request.symbol_name,
        max_depth=request.max_depth or 3,
        include_ai_explanation=request.include_ai_explanation if request.include_ai_explanation is not None else True
    )

@router.post("/{id}/change-set-impact", response_model=ChangeSetAnalysisResponse)
async def get_change_set_impact_analysis(
    id: uuid.UUID,
    request: ChangeSetAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Evidence-based Git Diff and Change Set Blast Radius Analysis.
    Parses unified diff or changed files, maps modified lines to AST symbols,
    computes merged direct/transitive blast radius, deterministic risk priority,
    and grounded Gemini explanation.
    """
    return await analyze_change_set(
        db=db,
        repo_id=id,
        user_id=current_user.id,
        diff_text=request.diff_text,
        changed_files_input=[f.model_dump() for f in request.changed_files] if request.changed_files else None,
        max_depth=request.max_depth or 3,
        include_ai_explanation=request.include_ai_explanation if request.include_ai_explanation is not None else True
    )


@router.patch("/{id}/github-link", response_model=RepositoryResponse)
async def link_repository_github(
    id: uuid.UUID,
    request: GithubLinkRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Links a repository to its canonical GitHub owner/repo and optional commit SHA.
    If commit_sha is not provided, attempts to retrieve the current HEAD SHA from GitHub.
    """
    repo = await get_repository_model_or_404(id, current_user.id, db)
    owner, repo_name = parse_github_repo_owner_name(request.github_url)
    canonical_url = f"https://github.com/{owner}/{repo_name}"

    commit_sha = request.commit_sha.strip() if request.commit_sha else None
    if commit_sha and (len(commit_sha) < 7 or len(commit_sha) > 40):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Commit SHA must be between 7 and 40 hexadecimal characters."
        )

    if not commit_sha:
        token = get_effective_github_token(current_user, allow_server_fallback=False)
        commit_sha = await get_repository_commit_sha(owner, repo_name, ref="HEAD", token=token)

    repo.github_url = canonical_url
    if commit_sha:
        repo.commit_sha = commit_sha
    await db.commit()
    await db.refresh(repo)

    readiness = await get_repository_readiness(db, repo)
    file_count_stmt = select(func.count()).select_from(DBFile).where(DBFile.repository_id == repo.id)
    file_count = (await db.execute(file_count_stmt)).scalar() or 0

    return {
        "id": repo.id,
        "name": repo.name,
        "github_url": repo.github_url,
        "commit_sha": repo.commit_sha,
        "user_id": repo.user_id,
        "status": readiness["status"],
        "error_message": public_repository_error(repo.error_message),
        "indexing_limit": settings.MAX_INDEXING_CHUNKS_PER_RUN,
        "summary": repo.summary,
        "upload_date": repo.upload_date,
        "file_count": file_count,
        "chunk_count": readiness["total_chunks"],
        "indexed_chunk_count": readiness["indexed_chunks"],
        "is_indexed": readiness["is_indexed"],
    }


@router.get("/{id}/github/pulls", response_model=PullRequestListResponse)
async def list_github_pull_requests(
    id: uuid.UUID,
    state: str = Query("open", pattern="^(open|closed|all)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=50),
    x_github_token: Optional[str] = Header(None, alias="X-GitHub-Token"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Read-only discovery of pull requests for the repository's linked GitHub repository.
    Includes snapshot consistency calculation against the indexed commit SHA.
    """
    repo = await get_repository_model_or_404(id, current_user.id, db)
    if not repo.github_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository is not linked to GitHub. Please link a GitHub repository first."
        )

    owner, repo_name = parse_github_repo_owner_name(repo.github_url)
    token = get_effective_github_token(current_user, header_token=x_github_token, allow_server_fallback=False)

    prs, meta = await fetch_github_pull_requests(
        owner=owner,
        repo=repo_name,
        state=state,
        page=page,
        per_page=per_page,
        token=token,
        snapshot_sha=repo.commit_sha
    )

    return PullRequestListResponse(
        repository_id=str(repo.id),
        github_repo=f"{owner}/{repo_name}",
        total_count=len(prs),
        page=meta.get("page", page),
        per_page=meta.get("per_page", per_page),
        rate_limit_remaining=meta.get("rate_limit_remaining"),
        rate_limit_reset=meta.get("rate_limit_reset"),
        pull_requests=prs
    )


@router.post("/{id}/github/pulls/{pr_number}/analyze", response_model=ChangeSetAnalysisResponse)
async def analyze_github_pull_request(
    id: uuid.UUID,
    pr_number: int,
    request: PullRequestAnalyzeRequest = PullRequestAnalyzeRequest(),
    x_github_token: Optional[str] = Header(None, alias="X-GitHub-Token"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Retrieves real pull request diff and metadata from GitHub REST API, evaluates
    snapshot consistency with the indexed codebase, and executes Change Set Blast Radius Analysis.
    """
    repo = await get_repository_model_or_404(id, current_user.id, db)
    if not repo.github_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository is not linked to GitHub. Please link a GitHub repository first."
        )

    owner, repo_name = parse_github_repo_owner_name(repo.github_url)
    token = get_effective_github_token(current_user, header_token=x_github_token, allow_server_fallback=False)

    # 1. Fetch real PR diff and authoritative metadata from GitHub REST API
    diff_text, pr_meta = await fetch_github_pull_request_diff(
        owner=owner,
        repo=repo_name,
        pr_number=pr_number,
        token=token
    )

    # 2. Analyze change set using existing Phase 7/7.1/7.2 pipeline
    analysis = await analyze_change_set(
        db=db,
        repo_id=id,
        user_id=current_user.id,
        diff_text=diff_text,
        max_depth=request.max_depth or 3,
        include_ai_explanation=request.include_ai_explanation if request.include_ai_explanation is not None else True
    )

    # 3. Check for unindexed/missing changed files in the stored repository baseline
    from app.services.git_provenance_service import normalize_repo_stored_path
    stored_files_stmt = select(DBFile.path).where(DBFile.repository_id == id)
    stored_paths = (await db.execute(stored_files_stmt)).scalars().all()
    normalized_stored = {
        normalize_repo_stored_path(p) for p in stored_paths
    }

    unindexed_changed_files = []
    for f in analysis.get("changed_files", []):
        raw_cf = f.get("path") or f.get("file_path") or ""
        norm_cf = normalize_repo_stored_path(raw_cf)
        # If it's a modified or deleted file that does not exist in the stored baseline
        if f.get("change_type") != "added" and norm_cf not in normalized_stored:
            unindexed_changed_files.append(norm_cf)

    # 4. Evaluate snapshot consistency against repo.commit_sha and unindexed changed files
    consistency = evaluate_snapshot_consistency(
        snapshot_sha=repo.commit_sha,
        pr_base_sha=pr_meta["base_sha"],
        pr_number=pr_number,
        unindexed_changed_files=unindexed_changed_files
    )

    # 5. Construct PR analysis metadata
    pr_analysis_meta = PullRequestAnalysisMetadata(
        pr_number=pr_number,
        title=pr_meta["title"],
        html_url=pr_meta["html_url"],
        author=pr_meta.get("author"),
        base_ref=pr_meta["base_ref"],
        base_sha=pr_meta["base_sha"],
        head_ref=pr_meta["head_ref"],
        head_sha=pr_meta["head_sha"],
        snapshot_sha=repo.commit_sha,
        snapshot_consistency_status=consistency["status"],
        is_consistent=consistency["is_consistent"],
        consistency_warning=consistency.get("warning"),
        analysis_completeness=consistency["analysis_classification"]
    )

    # 6. Inject PR metadata and consistency enforcement into response
    analysis["pr_metadata"] = pr_analysis_meta.model_dump()
    analysis["analysis_completeness"] = consistency["analysis_classification"]

    if not consistency["is_consistent"] and consistency.get("warning"):
        analysis["limitations"] = [consistency["warning"]] + analysis.get("limitations", [])

    # 7. Evaluate configured repository review policies with authoritative PR metadata
    from app.models.policy import RepositoryPolicy
    from app.services.policy_service import evaluate_policies_against_analysis

    policy_stmt = select(RepositoryPolicy).where(RepositoryPolicy.repository_id == id)
    policies = (await db.execute(policy_stmt)).scalars().all()
    if policies:
        evaluation = evaluate_policies_against_analysis(
            policies=policies,
            analysis=analysis,
            is_authoritative=True,
            evaluation_mode="authoritative",
            target_pr_number=pr_number,
            target_commit_sha=repo.commit_sha
        )
        analysis["policy_evaluation"] = evaluation.model_dump()

    return analysis


@router.get("/{id}/provenance")
async def get_repository_provenance(
    id: uuid.UUID,
    x_github_token: Optional[str] = Header(None, alias="X-GitHub-Token"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Authoritative Git tree provenance verification:
    Compares stored source files against GitHub Git tree blobs at repo.commit_sha.
    Computes canonical Git blob SHA-1 hashes for all stored files.
    """
    repo = await get_repository_model_or_404(id, current_user.id, db)
    if not repo.github_url or not repo.commit_sha:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository must be linked to GitHub and have a recorded commit SHA to verify provenance."
        )

    owner, repo_name = parse_github_repo_owner_name(repo.github_url)
    token = get_effective_github_token(current_user, header_token=x_github_token, allow_server_fallback=False)

    from app.services.git_provenance_service import (
        fetch_github_git_tree,
        verify_stored_snapshot_provenance
    )

    git_blobs, meta = await fetch_github_git_tree(owner, repo_name, repo.commit_sha, token=token)
    if meta.get("status_code") != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch Git tree from GitHub for commit {repo.commit_sha[:8]}: HTTP {meta.get('status_code')}"
        )

    files_stmt = select(DBFile).where(DBFile.repository_id == id)
    files = (await db.execute(files_stmt)).scalars().all()

    report = verify_stored_snapshot_provenance(files, git_blobs)
    report["repository_id"] = str(repo.id)
    report["repository_name"] = repo.name
    report["github_url"] = repo.github_url
    report["commit_sha"] = repo.commit_sha
    return report


class CommitImportRequest(BaseModel):
    github_url: str
    commit_sha: str
    name: Optional[str] = None


@router.post("/import-commit", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
async def import_repository_at_commit(
    request: CommitImportRequest,
    x_github_token: Optional[str] = Header(None, alias="X-GitHub-Token"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Imports a repository snapshot from an exact GitHub commit SHA.
    Guarantees authoritative source baseline provenance without altering existing repositories.
    """
    owner, repo_name = parse_github_repo_owner_name(request.github_url)
    commit_sha = request.commit_sha.strip()
    if not re.fullmatch(r"[a-fA-F0-9]{7,40}", commit_sha):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Commit SHA must be between 7 and 40 hexadecimal characters."
        )

    token = get_effective_github_token(current_user, header_token=x_github_token, allow_server_fallback=False)

    from app.services.github_service import download_github_repo_at_commit
    temp_path = await _download_archive(download_github_repo_at_commit(owner, repo_name, commit_sha, token=token))
    try:
        return await _store_archive(db, current_user.id, request.name or f"{repo_name}@{commit_sha[:8]}",
                                    temp_path, github_url=f"https://github.com/{owner}/{repo_name}",
                                    commit_sha=commit_sha)
    finally:
        if settings.DELETE_UPLOADED_ZIP_AFTER_INDEXING and os.path.exists(temp_path):
            os.remove(temp_path)


# ---------------------------------------------------------------------------
# Policy Management & Review Gates Endpoints (Phase 9)
# ---------------------------------------------------------------------------
from app.models.policy import RepositoryPolicy
from app.schemas.policy import (
    PolicyCreateRequest,
    PolicyUpdateRequest,
    PolicyResponse,
    PolicyEvaluationRequest,
    PolicyEvaluationResponse,
    STARTER_POLICY_TEMPLATES,
    validate_policy_parameters,
)
from app.services.policy_service import evaluate_policies_against_analysis


@router.get("/{id}/policies", response_model=List[PolicyResponse])
async def list_repository_policies(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Lists all configured review policies for a repository. Authenticated owner only."""
    await get_repository_model_or_404(id, current_user.id, db)
    stmt = (
        select(RepositoryPolicy)
        .where(RepositoryPolicy.repository_id == id)
        .order_by(RepositoryPolicy.created_at.asc())
    )
    policies = (await db.execute(stmt)).scalars().all()
    return [PolicyResponse.model_validate(p) for p in policies]


@router.post("/{id}/policies", response_model=PolicyResponse, status_code=status.HTTP_201_CREATED)
async def create_repository_policy(
    id: uuid.UUID,
    request: PolicyCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Creates a review policy for a repository. Authenticated owner only."""
    await get_repository_model_or_404(id, current_user.id, db)
    policy = RepositoryPolicy(
        repository_id=id,
        name=request.name.strip(),
        description=request.description.strip() if request.description else None,
        rule_type=request.rule_type.value,
        severity=request.severity.value,
        is_enabled=request.is_enabled,
        parameters=request.parameters
    )
    db.add(policy)
    await db.commit()
    await db.refresh(policy)
    return PolicyResponse.model_validate(policy)


@router.get("/{id}/policies/templates", response_model=List[Dict[str, Any]])
async def get_starter_policy_templates(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Retrieves sensible starter policy templates without applying them. Authenticated owner only."""
    await get_repository_model_or_404(id, current_user.id, db)
    return STARTER_POLICY_TEMPLATES


@router.post("/{id}/policies/seed-starter", response_model=List[PolicyResponse], status_code=status.HTTP_201_CREATED)
async def seed_starter_policies(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Idempotently seeds standard starter policies for the repository without overwriting existing custom policies.
    Authenticated owner only.
    """
    await get_repository_model_or_404(id, current_user.id, db)
    existing_stmt = select(RepositoryPolicy).where(RepositoryPolicy.repository_id == id)
    existing = (await db.execute(existing_stmt)).scalars().all()
    existing_types = {p.rule_type for p in existing}

    created = []
    for tpl in STARTER_POLICY_TEMPLATES:
        if tpl["rule_type"] not in existing_types:
            pol = RepositoryPolicy(
                repository_id=id,
                name=tpl["name"],
                description=tpl.get("description"),
                rule_type=tpl["rule_type"],
                severity=tpl["severity"],
                is_enabled=True,
                parameters=tpl.get("parameters", {})
            )
            db.add(pol)
            created.append(pol)

    if created:
        await db.commit()
        for p in created:
            await db.refresh(p)

    all_policies_stmt = select(RepositoryPolicy).where(RepositoryPolicy.repository_id == id).order_by(RepositoryPolicy.created_at.asc())
    all_policies = (await db.execute(all_policies_stmt)).scalars().all()
    return [PolicyResponse.model_validate(p) for p in all_policies]


@router.put("/{id}/policies/{policy_id}", response_model=PolicyResponse)
async def update_repository_policy(
    id: uuid.UUID,
    policy_id: uuid.UUID,
    request: PolicyUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Updates a repository policy. Authenticated owner only."""
    await get_repository_model_or_404(id, current_user.id, db)
    policy_stmt = select(RepositoryPolicy).where(
        RepositoryPolicy.id == policy_id,
        RepositoryPolicy.repository_id == id
    )
    policy = (await db.execute(policy_stmt)).scalar_one_or_none()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found.")

    effective_rule_type = request.rule_type.value if request.rule_type is not None else policy.rule_type
    if request.name is not None:
        policy.name = request.name.strip()
    if request.description is not None:
        policy.description = request.description.strip() if request.description else None
    if request.rule_type is not None:
        policy.rule_type = request.rule_type.value
    if request.severity is not None:
        policy.severity = request.severity.value
    if request.is_enabled is not None:
        policy.is_enabled = request.is_enabled
    if request.parameters is not None or request.rule_type is not None:
        merged_params = dict(policy.parameters or {})
        if request.parameters is not None:
            merged_params.update(request.parameters)
        try:
            policy.parameters = validate_policy_parameters(
                effective_rule_type,
                merged_params,
                require_required_fields=True,
            )
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(e),
            )

    await db.commit()
    await db.refresh(policy)
    return PolicyResponse.model_validate(policy)


@router.delete("/{id}/policies/{policy_id}")
async def delete_repository_policy(
    id: uuid.UUID,
    policy_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Deletes a repository policy. Authenticated owner only."""
    await get_repository_model_or_404(id, current_user.id, db)
    policy_stmt = select(RepositoryPolicy).where(
        RepositoryPolicy.id == policy_id,
        RepositoryPolicy.repository_id == id
    )
    policy = (await db.execute(policy_stmt)).scalar_one_or_none()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found.")

    await db.delete(policy)
    await db.commit()
    return {"detail": "Policy deleted successfully."}


@router.post("/{id}/policies/evaluate", response_model=PolicyEvaluationResponse)
async def evaluate_repository_policies_endpoint(
    id: uuid.UUID,
    request_data: Dict[str, Any] = Body(...),
    pr_number: Optional[int] = Query(None, description="Optional GitHub PR number to evaluate authoritatively server-side"),
    x_github_token: Optional[str] = Header(None, alias="X-GitHub-Token"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Evaluates enabled repository policies against change-set evidence.
    - If pr_number is specified (query param or body), performs an AUTHORITATIVE evaluation
      grounded in server-verified GitHub diff and repository snapshot.
    - If a client analysis payload is supplied without pr_number, executes a SIMULATION
      with explicit labeling, rejecting mismatched repository IDs and unverified claims.
    Authenticated owner only.
    """
    repo = await get_repository_model_or_404(id, current_user.id, db)
    policy_stmt = select(RepositoryPolicy).where(RepositoryPolicy.repository_id == id)
    policies = (await db.execute(policy_stmt)).scalars().all()

    # Determine target PR number (query param or body)
    effective_pr_number = pr_number or request_data.get("pr_number")

    # Path 1: Authoritative Evaluation of a GitHub Pull Request
    if effective_pr_number:
        if not repo.github_url or not repo.commit_sha:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Repository must be linked to GitHub with a recorded commit SHA for authoritative PR evaluation."
            )

        owner, repo_name = parse_github_repo_owner_name(repo.github_url)
        token = get_effective_github_token(current_user, header_token=x_github_token, allow_server_fallback=False)

        # 1. Fetch authoritative PR diff from GitHub REST API
        diff_text, pr_meta = await fetch_github_pull_request_diff(
            owner=owner,
            repo=repo_name,
            pr_number=effective_pr_number,
            token=token
        )

        # 2. Server-side change-set analysis
        analysis = await analyze_change_set(
            db=db,
            repo_id=id,
            user_id=current_user.id,
            diff_text=diff_text,
            max_depth=3,
            include_ai_explanation=False
        )

        # 3. Check for unindexed changed files in stored baseline
        from app.services.git_provenance_service import normalize_repo_stored_path
        stored_files_stmt = select(DBFile.path).where(DBFile.repository_id == id)
        stored_paths = (await db.execute(stored_files_stmt)).scalars().all()
        normalized_stored = {normalize_repo_stored_path(p) for p in stored_paths}

        unindexed_changed_files = []
        for f in analysis.get("changed_files", []):
            raw_cf = f.get("path") or f.get("file_path") or ""
            norm_cf = normalize_repo_stored_path(raw_cf)
            if f.get("change_type") != "added" and norm_cf not in normalized_stored:
                unindexed_changed_files.append(norm_cf)

        # 4. Authoritative snapshot consistency check
        consistency = evaluate_snapshot_consistency(
            snapshot_sha=repo.commit_sha,
            pr_base_sha=pr_meta["base_sha"],
            pr_number=effective_pr_number,
            unindexed_changed_files=unindexed_changed_files
        )

        pr_analysis_meta = PullRequestAnalysisMetadata(
            pr_number=effective_pr_number,
            title=pr_meta["title"],
            html_url=pr_meta["html_url"],
            author=pr_meta.get("author"),
            base_ref=pr_meta["base_ref"],
            base_sha=pr_meta["base_sha"],
            head_ref=pr_meta["head_ref"],
            head_sha=pr_meta["head_sha"],
            snapshot_sha=repo.commit_sha,
            snapshot_consistency_status=consistency["status"],
            is_consistent=consistency["is_consistent"],
            consistency_warning=consistency.get("warning"),
            analysis_completeness=consistency["analysis_classification"]
        )

        analysis["pr_metadata"] = pr_analysis_meta.model_dump()
        analysis["analysis_completeness"] = consistency["analysis_classification"]

        return evaluate_policies_against_analysis(
            policies=policies,
            analysis=analysis,
            is_authoritative=True,
            evaluation_mode="authoritative",
            target_pr_number=effective_pr_number,
            target_commit_sha=repo.commit_sha
        )

    # Path 2: Client-Supplied Payload Evaluation (Simulation / Preview)
    # Check if caller strictly required an authoritative evaluation
    if request_data.get("require_authoritative") is True:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Client-supplied analysis payload cannot produce authoritative PR gate outcomes. Specify pr_number to run an authoritative server-side evaluation."
        )

    analysis_payload = request_data.get("analysis") if "analysis" in request_data and isinstance(request_data["analysis"], dict) else request_data

    # Integrity Check: Reject mismatched repository ID in client payload
    claimed_repo_id = analysis_payload.get("repository_id")
    if claimed_repo_id and str(claimed_repo_id) != str(id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Mismatched repository_id in analysis payload ('{claimed_repo_id}' != '{id}')."
        )

    # Integrity Check: Reject client spoofing of verified Git baseline
    if "pr_metadata" in analysis_payload and isinstance(analysis_payload["pr_metadata"], dict):
        pr_meta = analysis_payload["pr_metadata"]
        claimed_snapshot = pr_meta.get("snapshot_sha")
        # If the repository has a recorded commit SHA and the client provided a different or missing snapshot SHA
        if repo.commit_sha and claimed_snapshot != repo.commit_sha:
            pr_meta["snapshot_consistency_status"] = "commit_mismatch"
            pr_meta["is_consistent"] = False
            pr_meta["consistency_warning"] = (
                f"Client-supplied snapshot SHA ('{claimed_snapshot}') does not match repository authoritative commit SHA ('{repo.commit_sha}')."
            )
            analysis_payload["analysis_completeness"] = "partial"

    return evaluate_policies_against_analysis(
        policies=policies,
        analysis=analysis_payload,
        is_authoritative=False,
        evaluation_mode="simulation"
    )


@router.post("/{id}/compare-architecture", response_model=ArchitectureComparisonResponse)
async def compare_architecture(
    id: uuid.UUID,
    request: ArchitectureComparisonRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Evidence-based architecture comparison and drift analysis between baseline repository (id)
    and candidate repository (request.candidate_repository_id).
    Enforces user ownership for both repositories.
    """
    baseline_repo = await get_repository_model_or_404(id, current_user.id, db)
    candidate_repo = await get_repository_model_or_404(request.candidate_repository_id, current_user.id, db)

    return await compare_repository_architectures(
        db=db,
        baseline_repo=baseline_repo,
        candidate_repo=candidate_repo,
        include_ai_explanation=request.include_ai_explanation,
        user_id=current_user.id,
    )






