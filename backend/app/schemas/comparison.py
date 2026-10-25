import uuid
from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class ComparisonMode(str, Enum):
    SNAPSHOT_DRIFT = "snapshot_drift"
    CROSS_REPOSITORY = "cross_repository"


class ChangeType(str, Enum):
    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"
    COVERAGE_ONLY = "coverage_only"
    UNCHANGED = "unchanged"


class IndicatorSeverity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FileChangeItem(BaseModel):
    path: str
    change_type: ChangeType
    language: str
    category: str
    category_label: str
    baseline_size: Optional[int] = None
    candidate_size: Optional[int] = None
    is_coverage_difference: bool = False
    details: Optional[str] = None


class SymbolChangeItem(BaseModel):
    file_path: str
    symbol_name: str
    symbol_kind: str  # function, class, interface, type, variable
    change_type: ChangeType
    is_exported: bool = True
    details: str


class DependencyEdgeChangeItem(BaseModel):
    importer_path: str
    target_path: str
    change_type: ChangeType  # added or removed
    imported_symbols: List[str] = Field(default_factory=list)
    is_type_only: bool = False


class ArchitectureDriftIndicator(BaseModel):
    id: str
    indicator_type: str
    severity: IndicatorSeverity
    title: str
    description: str
    evidence: List[str] = Field(default_factory=list)
    affected_components: List[str] = Field(default_factory=list)
    baseline_metric: Optional[Any] = None
    candidate_metric: Optional[Any] = None


class CoverageAndProvenanceSummary(BaseModel):
    baseline_provenance_status: str
    candidate_provenance_status: str
    is_same_canonical_repo: bool
    is_same_commit_sha: bool
    coverage_verdict: str  # "genuine_drift" | "coverage_difference" | "cross_repository" | "identical_snapshots"
    verdict_explanation: str
    baseline_total_files: int
    candidate_total_files: int
    baseline_code_files: int
    candidate_code_files: int
    baseline_unindexed_files_count: int = 0
    candidate_unindexed_files_count: int = 0


class ComparisonMetrics(BaseModel):
    baseline_file_count: int
    candidate_file_count: int
    added_files_count: int
    removed_files_count: int
    modified_files_count: int
    unchanged_files_count: int
    added_exports_count: int
    removed_exports_count: int
    modified_exports_count: int
    added_dependency_edges_count: int
    removed_dependency_edges_count: int
    baseline_api_routes_count: int
    candidate_api_routes_count: int
    baseline_unresolved_imports_count: int
    candidate_unresolved_imports_count: int
    cycles_detected_in_candidate: int


class ArchitectureComparisonAiExplanation(BaseModel):
    overall_summary: str
    structural_changes: List[str] = Field(default_factory=list)
    affected_components: List[Dict[str, Any]] = Field(default_factory=list)
    architectural_implications: List[str] = Field(default_factory=list)
    engineering_review_recommendations: List[str] = Field(default_factory=list)


class ArchitectureComparisonRequest(BaseModel):
    candidate_repository_id: uuid.UUID
    include_ai_explanation: bool = False


class ArchitectureComparisonResponse(BaseModel):
    baseline_repository_id: uuid.UUID
    baseline_repository_name: str
    baseline_commit_sha: Optional[str] = None
    baseline_github_url: Optional[str] = None
    candidate_repository_id: uuid.UUID
    candidate_repository_name: str
    candidate_commit_sha: Optional[str] = None
    candidate_github_url: Optional[str] = None

    comparison_mode: ComparisonMode
    comparison_mode_label: str
    is_same_canonical_repo: bool
    is_same_commit: bool

    coverage_summary: CoverageAndProvenanceSummary
    metrics: ComparisonMetrics
    drift_indicators: List[ArchitectureDriftIndicator] = Field(default_factory=list)

    file_changes: List[FileChangeItem] = Field(default_factory=list)
    symbol_changes: List[SymbolChangeItem] = Field(default_factory=list)
    dependency_edge_changes: List[DependencyEdgeChangeItem] = Field(default_factory=list)

    api_route_changes: Dict[str, List[str]] = Field(default_factory=dict)
    infrastructure_changes: List[Dict[str, Any]] = Field(default_factory=list)
    unresolved_import_changes: Dict[str, Any] = Field(default_factory=dict)
    dependency_cycles: List[List[str]] = Field(default_factory=list)

    ai_explanation: Optional[ArchitectureComparisonAiExplanation] = None
    limitations: List[str] = Field(default_factory=list)
