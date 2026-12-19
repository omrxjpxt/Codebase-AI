from pydantic import BaseModel, ConfigDict
import uuid
from datetime import datetime
from typing import Optional

class RepositoryBase(BaseModel):
    name: str
    github_url: Optional[str] = None

class RepositoryCreate(RepositoryBase):
    pass

class RepositoryResponse(RepositoryBase):
    id: uuid.UUID
    user_id: uuid.UUID
    status: str
    error_message: Optional[str] = None
    summary: Optional[str] = None
    upload_date: datetime
    commit_sha: Optional[str] = None
    file_count: Optional[int] = None
    chunk_count: Optional[int] = None
    indexed_chunk_count: Optional[int] = None
    is_indexed: Optional[bool] = None
    indexing_limit: int | None = None

    model_config = ConfigDict(from_attributes=True)

class RepositoryDetailResponse(RepositoryResponse):
    kill_switch_active: bool
    file_count: int
    chunk_count: int
    indexed_chunk_count: int = 0
    is_indexed: bool = False
    languages: list[str]
    skipped_text_files: int = 0


class GithubLinkRequest(BaseModel):
    github_url: str
    commit_sha: Optional[str] = None


class PullRequestAuthor(BaseModel):
    login: str
    avatar_url: Optional[str] = None
    html_url: Optional[str] = None


class PullRequestCommitRef(BaseModel):
    ref: str
    sha: str
    label: Optional[str] = None


class PullRequestItem(BaseModel):
    number: int
    title: str
    state: str
    html_url: str
    created_at: str
    updated_at: str
    draft: bool = False
    author: Optional[PullRequestAuthor] = None
    base: PullRequestCommitRef
    head: PullRequestCommitRef
    snapshot_consistency: dict


class PullRequestListResponse(BaseModel):
    repository_id: str
    github_repo: str
    total_count: int
    page: int
    per_page: int
    rate_limit_remaining: Optional[int] = None
    rate_limit_reset: Optional[int] = None
    pull_requests: list[PullRequestItem]


class PullRequestAnalyzeRequest(BaseModel):
    max_depth: Optional[int] = 3
    include_ai_explanation: Optional[bool] = True

