from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any


class ChangedFileInput(BaseModel):
    path: str
    change_type: Optional[str] = Field("modified", description="modified, added, deleted, or renamed")
    symbols: Optional[List[str]] = Field(default_factory=list, description="Optional explicit symbols changed in this file")


class ChangeSetAnalysisRequest(BaseModel):
    diff_text: Optional[str] = Field(None, description="Unified git diff text")
    changed_files: Optional[List[ChangedFileInput]] = Field(None, description="Explicit list of changed files if diff is not supplied")
    max_depth: Optional[int] = Field(3, ge=1, le=5, description="Maximum traversal depth for downstream dependencies")
    include_ai_explanation: Optional[bool] = Field(True, description="Whether to include grounded Gemini explanation")


class RiskFactor(BaseModel):
    factor: str
    points: int
    reason: str


class RiskPrioritization(BaseModel):
    risk_level: str = Field(..., description="CRITICAL, HIGH, MEDIUM, or LOW")
    score: int = Field(..., description="Deterministic heuristic priority index (0-100)")
    raw_score: Optional[int] = Field(None, description="Unclamped cumulative points before 0-100 boundary enforcement")
    factors: List[RiskFactor] = Field(default_factory=list)
    explanation: str
    summary_headline: Optional[str] = None


class ChangedFileDetail(BaseModel):
    path: str
    change_type: str = Field(..., description="modified, added, deleted, or renamed")
    changed_symbols: List[str] = Field(default_factory=list)
    modified_lines_count: int = 0
    is_public_api_modified: bool = False
    diff_snippet: Optional[str] = None
    imports_from_changed_files: List[str] = Field(default_factory=list, description="Other changed files directly imported by this file")


class ImpactCause(BaseModel):
    changed_file: str
    changed_symbols: List[str] = Field(default_factory=list)
    relationship: str = Field(..., description="direct or transitive")
    depth: int = 1
    import_line: Optional[int] = None


class MergedDependentFile(BaseModel):
    path: str
    file_id: Optional[str] = None
    relationship: str = Field(..., description="direct or transitive")
    min_depth: int
    caused_by: List[ImpactCause] = Field(default_factory=list)
    imported_symbols: List[str] = Field(default_factory=list)
    import_lines: List[int] = Field(default_factory=list)
    dependency_path: List[str] = Field(default_factory=list)


class SuggestedTest(BaseModel):
    path: str
    reason: str
    status: str = Field("suggested_not_executed", description="Test suggested for execution; not executed automatically")


class ChangeSetSummary(BaseModel):
    changed_files_count: int
    direct_dependents_count: int
    transitive_dependents_count: int
    total_blast_radius: int
    suggested_tests_count: int
    max_depth_reached: int


class PullRequestAnalysisMetadata(BaseModel):
    pr_number: int
    title: str
    html_url: str
    author: Optional[str] = None
    base_ref: str
    base_sha: str
    head_ref: str
    head_sha: str
    snapshot_sha: Optional[str] = None
    snapshot_consistency_status: str  # "verified_match", "commit_mismatch", "unknown_baseline"
    is_consistent: bool
    consistency_warning: Optional[str] = None
    analysis_completeness: str = "complete"


class ChangeSetAnalysisResponse(BaseModel):
    change_set_id: str = Field(..., description="Deterministic change set request identifier")
    repository_id: str
    summary: ChangeSetSummary
    risk_prioritization: RiskPrioritization
    changed_files: List[ChangedFileDetail]
    merged_dependents: List[MergedDependentFile]
    suggested_tests: List[SuggestedTest]
    unresolved_dependencies: List[Dict[str, Any]] = Field(default_factory=list)
    ai_explanation: Optional[Dict[str, Any]] = None
    limitations: List[str] = Field(default_factory=list)
    pr_metadata: Optional[PullRequestAnalysisMetadata] = None
    analysis_completeness: str = Field("complete", description="complete or partial based on baseline snapshot consistency")

