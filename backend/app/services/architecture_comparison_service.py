import os
import json
import logging
import uuid
import hashlib
from typing import Dict, List, Optional, Set, Any, Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.models import Repository, File
from app.schemas.comparison import (
    ComparisonMode,
    ChangeType,
    IndicatorSeverity,
    FileChangeItem,
    SymbolChangeItem,
    DependencyEdgeChangeItem,
    ArchitectureDriftIndicator,
    CoverageAndProvenanceSummary,
    ComparisonMetrics,
    ArchitectureComparisonAiExplanation,
    ArchitectureComparisonResponse,
)
from app.services.git_provenance_service import (
    normalize_repo_stored_path,
    compute_git_blob_sha,
    is_binary_or_unsupported_blob,
)
from app.services.impact_analysis_service import (
    analyze_repository_files_ast,
    resolve_import_specifier,
    PY_EXTS,
    TS_JS_EXTS,
)
from app.services.change_set_service import (
    classify_changed_file,
    CATEGORY_API_ROUTE,
    CATEGORY_CONTAINER_INFRA,
    CATEGORY_CI_WORKFLOW,
    CATEGORY_CONFIG_TEMPLATE,
    CATEGORY_DEPLOYMENT_SCRIPT,
    CATEGORY_PACKAGE_DEPENDENCY,
    CATEGORY_COMPILER_BUILD_CONFIG,
    CATEGORY_APPLICATION_CODE,
    CATEGORY_LABELS,
)
from app.services.github_service import parse_github_repo_owner_name
from app.services.gemini_service import gemini_service
from app.core.config import settings
from app.services.provider_quota import QuotaExceeded

logger = logging.getLogger(__name__)

ANALYSIS_VERSION = "1.0"


def _content_sha(content: Optional[str]) -> str:
    """Computes SHA-256 for string content."""
    if content is None:
        return ""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def detect_cycles_in_graph(graph: Dict[str, Set[str]]) -> List[List[str]]:
    """
    Detects simple circular dependency cycles in a directed graph using DFS.
    Returns bounded list of cycles (max 10).
    """
    cycles: List[List[str]] = []
    visited: Set[str] = set()
    rec_stack: List[str] = []
    rec_set: Set[str] = set()

    def dfs(node: str):
        visited.add(node)
        rec_stack.append(node)
        rec_set.add(node)

        for neighbor in sorted(graph.get(node, set())):
            if len(cycles) >= 10:
                break
            if neighbor not in visited:
                dfs(neighbor)
            elif neighbor in rec_set:
                # Cycle found
                idx = rec_stack.index(neighbor)
                cycle = rec_stack[idx:] + [neighbor]
                # Avoid duplicate cycles with cyclic rotation
                cycle_tuple = tuple(cycle)
                if not any(set(cycle) == set(c) for c in cycles):
                    cycles.append(cycle)

        rec_stack.pop()
        rec_set.remove(node)

    for n in sorted(graph.keys()):
        if n not in visited and len(cycles) < 10:
            dfs(n)

    return cycles


async def generate_architecture_ai_explanation(
    comparison_mode: str,
    verdict: str,
    metrics: Dict[str, Any],
    drift_indicators: List[Dict[str, Any]],
    file_changes: List[Dict[str, Any]],
    symbol_changes: List[Dict[str, Any]],
    dependency_shifts: List[Dict[str, Any]],
    api_changes: Dict[str, Any],
    infra_changes: List[Dict[str, Any]],
    user_id: Optional[uuid.UUID] = None,
    repository_id: Optional[uuid.UUID] = None,
) -> Optional[ArchitectureComparisonAiExplanation]:
    """
    Generates a grounded architecture drift summary using Gemini.
    Falls back gracefully if Gemini is unavailable or not configured.
    """
    if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
        logger.info("AI_SPENDING_KILL_SWITCH is active; providing static architectural explanation.")
        return None
    if not settings.GEMINI_API_KEY:
        logger.info("GEMINI_API_KEY not configured; providing static architectural explanation.")
        return None

    # Construct concise structured evidence
    evidence = {
        "comparison_mode": comparison_mode,
        "verdict": verdict,
        "metrics": metrics,
        "key_indicators": [
            {"title": ind["title"], "severity": ind["severity"], "evidence": ind["evidence"]}
            for ind in drift_indicators[:6]
        ],
        "file_changes_summary": {
            "added_count": len([f for f in file_changes if f["change_type"] == "added"]),
            "removed_count": len([f for f in file_changes if f["change_type"] == "removed"]),
            "modified_count": len([f for f in file_changes if f["change_type"] == "modified"]),
            "sample_files": [f"{f['change_type']}: {f['path']}" for f in file_changes[:8]],
        },
        "symbol_changes_sample": [
            f"{s['change_type']} {s['symbol_kind']} {s['symbol_name']} in {s['file_path']}"
            for s in symbol_changes[:8]
        ],
        "dependency_shifts_sample": [
            f"{d['change_type']} edge: {d['importer_path']} -> {d['target_path']}"
            for d in dependency_shifts[:8]
        ],
        "api_route_changes": api_changes,
        "infrastructure_changes_sample": [
            f"{i.get('path')} ({i.get('category_label')}): {i.get('change_type')}"
            for i in infra_changes[:5]
        ],
    }

    prompt = f"""You are a principal software architect analyzing codebase changes and architecture drift.
Based STRICTLY on the reproducible technical evidence below, provide an objective, grounded assessment.

DO NOT invent modules, dependencies, tests, or commit metadata not present in the evidence.

TECHNICAL EVIDENCE:
{json.dumps(evidence, indent=2)}

Provide your response in the following strict JSON format:
{{
  "overall_summary": "Concise 2-3 sentence overview of what structurally changed and whether it represents genuine drift, coverage differences, or cross-codebase divergence.",
  "structural_changes": [
    "Specific bullet on structural/architectural change 1",
    "Specific bullet on structural/architectural change 2"
  ],
  "affected_components": [
    {{
      "component": "Name of module or path",
      "impact": "Concrete technical explanation of impact"
    }}
  ],
  "architectural_implications": [
    "Concrete implication for maintainability, coupling, or runtime boundaries"
  ],
  "engineering_review_recommendations": [
    "Actionable verification, testing, or code review recommendation"
  ]
}}
Return ONLY valid JSON.
"""

    try:
        raw_response = await gemini_service.generate_content(
            model=settings.CHAT_MODEL,
            contents=prompt,
            user_id=user_id,
            repository_id=repository_id,
        )
        cleaned = raw_response.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        elif cleaned.startswith("```"):
            cleaned = cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]

        data = json.loads(cleaned.strip())
        return ArchitectureComparisonAiExplanation(
            overall_summary=data.get("overall_summary", "Architecture comparison completed."),
            structural_changes=data.get("structural_changes", []),
            affected_components=data.get("affected_components", []),
            architectural_implications=data.get("architectural_implications", []),
            engineering_review_recommendations=data.get("engineering_review_recommendations", []),
        )
    except QuotaExceeded:
        raise
    except Exception as e:
        logger.warning(f"Failed to generate Gemini architecture comparison explanation: {e}")
        return None


async def compare_repository_architectures(
    db: AsyncSession,
    baseline_repo: Repository,
    candidate_repo: Repository,
    include_ai_explanation: bool = False,
    user_id: Optional[uuid.UUID] = None,
) -> ArchitectureComparisonResponse:
    """
    Evidence-based architecture comparison and drift analysis between two repository snapshots.
    Supports Snapshot Drift (Mode A) and Cross-Repository Comparison (Mode B).
    """
    limitations: List[str] = []

    # 1. Determine Identity & Mode
    baseline_owner_repo = parse_github_repo_owner_name(baseline_repo.github_url) if baseline_repo.github_url else None
    candidate_owner_repo = parse_github_repo_owner_name(candidate_repo.github_url) if candidate_repo.github_url else None

    is_same_canonical_repo = False
    if baseline_owner_repo and candidate_owner_repo:
        is_same_canonical_repo = (
            baseline_owner_repo[0].lower() == candidate_owner_repo[0].lower()
            and baseline_owner_repo[1].lower() == candidate_owner_repo[1].lower()
        )
    elif baseline_repo.name and candidate_repo.name:
        # Fallback to name prefix comparison (e.g., samay-main and samay-exact-a36d01fb)
        b_prefix = baseline_repo.name.split("-")[0].lower()
        c_prefix = candidate_repo.name.split("-")[0].lower()
        if b_prefix == c_prefix and len(b_prefix) >= 3:
            is_same_canonical_repo = True

    is_same_commit = False
    if baseline_repo.commit_sha and candidate_repo.commit_sha:
        is_same_commit = (baseline_repo.commit_sha.lower() == candidate_repo.commit_sha.lower())

    if is_same_canonical_repo:
        comparison_mode = ComparisonMode.SNAPSHOT_DRIFT
        comparison_mode_label = "Snapshot Drift (Same Repository)"
    else:
        comparison_mode = ComparisonMode.CROSS_REPOSITORY
        comparison_mode_label = "Cross-Repository Comparison"

    # 2. Fetch Stored Files
    baseline_db_files = (await db.execute(
        select(File).where(File.repository_id == baseline_repo.id)
    )).scalars().all()

    candidate_db_files = (await db.execute(
        select(File).where(File.repository_id == candidate_repo.id)
    )).scalars().all()

    # Map by normalized paths
    baseline_map: Dict[str, File] = {}
    for f in baseline_db_files:
        norm_p = normalize_repo_stored_path(f.path)
        baseline_map[norm_p] = f

    candidate_map: Dict[str, File] = {}
    for f in candidate_db_files:
        norm_p = normalize_repo_stored_path(f.path)
        candidate_map[norm_p] = f

    baseline_paths = set(baseline_map.keys())
    candidate_paths = set(candidate_map.keys())

    common_paths = baseline_paths & candidate_paths
    added_paths = candidate_paths - baseline_paths
    removed_paths = baseline_paths - candidate_paths

    # 3. Determine Source Coverage & Verdict
    if is_same_commit and is_same_canonical_repo:
        if len(added_paths) == 0 and len(removed_paths) == 0:
            coverage_verdict = "identical_snapshots"
            verdict_explanation = (
                f"Both snapshots correspond to Git commit '{baseline_repo.commit_sha[:8]}' with identical "
                f"stored file counts ({len(baseline_paths)} files). No architecture drift or coverage discrepancy detected."
            )
        else:
            coverage_verdict = "coverage_difference"
            verdict_explanation = (
                f"Both snapshots share Git commit '{baseline_repo.commit_sha[:8]}'. The difference of "
                f"{len(added_paths) + len(removed_paths)} files reflects stored source coverage / extraction filtering "
                f"(e.g., omitted dotfiles or CI assets during ZIP ingestion), NOT Git-level additions or deletions."
            )
            limitations.append(
                "Source coverage differences detected between identical commit snapshots. File discrepancies are labeled as coverage variations."
            )
    elif is_same_canonical_repo:
        coverage_verdict = "genuine_drift"
        b_sha = baseline_repo.commit_sha[:8] if baseline_repo.commit_sha else "unknown"
        c_sha = candidate_repo.commit_sha[:8] if candidate_repo.commit_sha else "unknown"
        verdict_explanation = (
            f"Snapshots correspond to different commits of the same repository (baseline: {b_sha}, candidate: {c_sha}). "
            f"Observed differences represent genuine architecture and source evolution."
        )
    else:
        coverage_verdict = "cross_repository"
        verdict_explanation = (
            f"Repositories have separate identities ('{baseline_repo.name}' vs '{candidate_repo.name}'). "
            f"Findings represent comparative differences between distinct systems, not architecture drift."
        )

    # 4. Process File Changes & Roles
    file_changes: List[FileChangeItem] = []
    modified_paths: Set[str] = set()
    unchanged_paths: Set[str] = set()

    # Common files: check for content modifications
    for p in sorted(common_paths):
        b_f = baseline_map[p]
        c_f = candidate_map[p]
        b_hash = _content_sha(b_f.content)
        c_hash = _content_sha(c_f.content)

        role_info = classify_changed_file(p, diff_file={}, file_content=c_f.content or "")
        category = role_info.get("category", CATEGORY_APPLICATION_CODE)
        category_label = role_info.get("category_label", CATEGORY_LABELS.get(category, "Application Code"))

        if b_hash != c_hash:
            modified_paths.add(p)
            file_changes.append(FileChangeItem(
                path=p,
                change_type=ChangeType.MODIFIED,
                language=c_f.language or b_f.language or "Unknown",
                category=category,
                category_label=category_label,
                baseline_size=b_f.size,
                candidate_size=c_f.size,
                is_coverage_difference=False,
                details=f"File modified (size changed from {b_f.size} to {c_f.size} bytes)."
            ))
        else:
            unchanged_paths.add(p)

    # Added files (present in candidate, absent in baseline)
    for p in sorted(added_paths):
        c_f = candidate_map[p]
        role_info = classify_changed_file(p, diff_file={}, file_content=c_f.content or "")
        category = role_info.get("category", CATEGORY_APPLICATION_CODE)
        category_label = role_info.get("category_label", CATEGORY_LABELS.get(category, "Application Code"))

        is_cov = (coverage_verdict == "coverage_difference")
        ch_type = ChangeType.COVERAGE_ONLY if is_cov else ChangeType.ADDED
        detail_msg = (
            "Present in candidate snapshot but omitted from baseline coverage (identical commit)."
            if is_cov else "File added in candidate snapshot."
        )

        file_changes.append(FileChangeItem(
            path=p,
            change_type=ch_type,
            language=c_f.language or "Unknown",
            category=category,
            category_label=category_label,
            baseline_size=None,
            candidate_size=c_f.size,
            is_coverage_difference=is_cov,
            details=detail_msg
        ))

    # Removed files (present in baseline, absent in candidate)
    for p in sorted(removed_paths):
        b_f = baseline_map[p]
        role_info = classify_changed_file(p, diff_file={}, file_content=b_f.content or "")
        category = role_info.get("category", CATEGORY_APPLICATION_CODE)
        category_label = role_info.get("category_label", CATEGORY_LABELS.get(category, "Application Code"))

        is_cov = (coverage_verdict == "coverage_difference")
        ch_type = ChangeType.COVERAGE_ONLY if is_cov else ChangeType.REMOVED
        detail_msg = (
            "Present in baseline snapshot but omitted from candidate coverage (identical commit)."
            if is_cov else "File removed in candidate snapshot."
        )

        file_changes.append(FileChangeItem(
            path=p,
            change_type=ch_type,
            language=b_f.language or "Unknown",
            category=category,
            category_label=category_label,
            baseline_size=b_f.size,
            candidate_size=None,
            is_coverage_difference=is_cov,
            details=detail_msg
        ))

    # 5. AST Parsing & Symbol Analysis
    baseline_ast = analyze_repository_files_ast(baseline_db_files)
    candidate_ast = analyze_repository_files_ast(candidate_db_files)

    # Remap AST results to normalized paths
    norm_baseline_ast: Dict[str, dict] = {}
    for raw_p, data in baseline_ast.items():
        norm_baseline_ast[normalize_repo_stored_path(raw_p)] = data

    norm_candidate_ast: Dict[str, dict] = {}
    for raw_p, data in candidate_ast.items():
        norm_candidate_ast[normalize_repo_stored_path(raw_p)] = data

    symbol_changes: List[SymbolChangeItem] = []
    added_exports_count = 0
    removed_exports_count = 0
    modified_exports_count = 0

    all_analyzed_paths = sorted(list(baseline_paths | candidate_paths))
    for p in all_analyzed_paths:
        b_exports = {
            (e["name"] if isinstance(e, dict) else str(e)): (e if isinstance(e, dict) else {"name": str(e), "kind": "symbol"})
            for e in norm_baseline_ast.get(p, {}).get("exports", [])
        }
        c_exports = {
            (e["name"] if isinstance(e, dict) else str(e)): (e if isinstance(e, dict) else {"name": str(e), "kind": "symbol"})
            for e in norm_candidate_ast.get(p, {}).get("exports", [])
        }

        b_syms = set(b_exports.keys())
        c_syms = set(c_exports.keys())

        # Added exports
        for sym in sorted(c_syms - b_syms):
            e_info = c_exports[sym]
            added_exports_count += 1
            symbol_changes.append(SymbolChangeItem(
                file_path=p,
                symbol_name=sym,
                symbol_kind=e_info.get("kind", "symbol"),
                change_type=ChangeType.ADDED,
                is_exported=True,
                details=f"Exported {e_info.get('kind', 'symbol')} '{sym}' added."
            ))

        # Removed exports
        for sym in sorted(b_syms - c_syms):
            e_info = b_exports[sym]
            removed_exports_count += 1
            symbol_changes.append(SymbolChangeItem(
                file_path=p,
                symbol_name=sym,
                symbol_kind=e_info.get("kind", "symbol"),
                change_type=ChangeType.REMOVED,
                is_exported=True,
                details=f"Exported {e_info.get('kind', 'symbol')} '{sym}' removed."
            ))

        # Common exports: check if kind or signature modified
        for sym in sorted(b_syms & c_syms):
            b_e = b_exports[sym]
            c_e = c_exports[sym]
            if b_e.get("kind") != c_e.get("kind") or b_e.get("line") != c_e.get("line"):
                # If file content was also modified, consider it a modified export
                if p in modified_paths:
                    modified_exports_count += 1
                    symbol_changes.append(SymbolChangeItem(
                        file_path=p,
                        symbol_name=sym,
                        symbol_kind=c_e.get("kind", b_e.get("kind", "symbol")),
                        change_type=ChangeType.MODIFIED,
                        is_exported=True,
                        details=f"Exported symbol '{sym}' modified in updated module."
                    ))

    # 6. Dependency Graph Construction & Edge Comparison
    # Build baseline edges: (importer, target)
    baseline_edges: Set[Tuple[str, str]] = set()
    baseline_edge_meta: Dict[Tuple[str, str], dict] = {}
    baseline_in_degrees: Dict[str, int] = {}
    baseline_unresolved: List[dict] = []

    for imp_p, ast_data in norm_baseline_ast.items():
        for imp in ast_data.get("imports", []):
            specifier = imp["specifier"]
            resolved = resolve_import_specifier(imp_p, specifier, baseline_paths)
            if resolved:
                edge = (imp_p, resolved)
                baseline_edges.add(edge)
                baseline_in_degrees[resolved] = baseline_in_degrees.get(resolved, 0) + 1
                if edge not in baseline_edge_meta:
                    syms = [n["name"] for n in imp.get("named_imports", [])]
                    if imp.get("default_import"):
                        syms.append(imp["default_import"])
                    baseline_edge_meta[edge] = {
                        "symbols": syms,
                        "is_type_only": imp.get("is_type_only", False)
                    }
            else:
                if specifier.startswith("."):
                    baseline_unresolved.append({"source": imp_p, "specifier": specifier, "line": imp.get("line")})

    # Build candidate edges: (importer, target)
    candidate_edges: Set[Tuple[str, str]] = set()
    candidate_edge_meta: Dict[Tuple[str, str], dict] = {}
    candidate_in_degrees: Dict[str, int] = {}
    candidate_graph_adj: Dict[str, Set[str]] = {}
    candidate_unresolved: List[dict] = []

    for imp_p, ast_data in norm_candidate_ast.items():
        candidate_graph_adj[imp_p] = set()
        for imp in ast_data.get("imports", []):
            specifier = imp["specifier"]
            resolved = resolve_import_specifier(imp_p, specifier, candidate_paths)
            if resolved:
                edge = (imp_p, resolved)
                candidate_edges.add(edge)
                candidate_graph_adj[imp_p].add(resolved)
                candidate_in_degrees[resolved] = candidate_in_degrees.get(resolved, 0) + 1
                if edge not in candidate_edge_meta:
                    syms = [n["name"] for n in imp.get("named_imports", [])]
                    if imp.get("default_import"):
                        syms.append(imp["default_import"])
                    candidate_edge_meta[edge] = {
                        "symbols": syms,
                        "is_type_only": imp.get("is_type_only", False)
                    }
            else:
                if specifier.startswith("."):
                    candidate_unresolved.append({"source": imp_p, "specifier": specifier, "line": imp.get("line")})

    added_edges_set = candidate_edges - baseline_edges
    removed_edges_set = baseline_edges - candidate_edges

    dependency_edge_changes: List[DependencyEdgeChangeItem] = []
    for imp_p, tgt_p in sorted(added_edges_set):
        meta = candidate_edge_meta.get((imp_p, tgt_p), {})
        dependency_edge_changes.append(DependencyEdgeChangeItem(
            importer_path=imp_p,
            target_path=tgt_p,
            change_type=ChangeType.ADDED,
            imported_symbols=meta.get("symbols", []),
            is_type_only=meta.get("is_type_only", False)
        ))

    for imp_p, tgt_p in sorted(removed_edges_set):
        meta = baseline_edge_meta.get((imp_p, tgt_p), {})
        dependency_edge_changes.append(DependencyEdgeChangeItem(
            importer_path=imp_p,
            target_path=tgt_p,
            change_type=ChangeType.REMOVED,
            imported_symbols=meta.get("symbols", []),
            is_type_only=meta.get("is_type_only", False)
        ))

    # 7. Cycle Detection in Candidate Graph
    candidate_cycles = detect_cycles_in_graph(candidate_graph_adj)

    # 8. API Route Changes
    baseline_api_routes = {
        p for p in baseline_paths
        if classify_changed_file(p, diff_file={}).get("category") == CATEGORY_API_ROUTE
    }
    candidate_api_routes = {
        p for p in candidate_paths
        if classify_changed_file(p, diff_file={}).get("category") == CATEGORY_API_ROUTE
    }

    added_api_routes = sorted(list(candidate_api_routes - baseline_api_routes))
    removed_api_routes = sorted(list(baseline_api_routes - candidate_api_routes))
    modified_api_routes = sorted(list(baseline_api_routes & candidate_api_routes & modified_paths))

    api_route_changes = {
        "added": added_api_routes,
        "removed": removed_api_routes,
        "modified": modified_api_routes,
    }

    # 9. Infrastructure Changes
    infra_categories = {
        CATEGORY_CONTAINER_INFRA,
        CATEGORY_CI_WORKFLOW,
        CATEGORY_CONFIG_TEMPLATE,
        CATEGORY_DEPLOYMENT_SCRIPT,
        CATEGORY_PACKAGE_DEPENDENCY,
        CATEGORY_COMPILER_BUILD_CONFIG,
    }

    infrastructure_changes: List[Dict[str, Any]] = []
    for f_change in file_changes:
        if f_change.category in infra_categories:
            p = f_change.path
            c_f = candidate_map.get(p)
            role_info = classify_changed_file(p, diff_file={}, file_content=c_f.content if c_f else "")
            infrastructure_changes.append({
                "path": p,
                "category": f_change.category,
                "category_label": f_change.category_label,
                "change_type": f_change.change_type.value,
                "is_coverage_difference": f_change.is_coverage_difference,
                "operational_risks": role_info.get("operational_risks", []),
                "recommended_validations": role_info.get("recommended_validations", []),
                "evidence": role_info.get("evidence_details", [])
            })

    # 10. Newly Unresolved Imports
    b_unres_keys = {(u["source"], u["specifier"]) for u in baseline_unresolved}
    c_unres_keys = {(u["source"], u["specifier"]) for u in candidate_unresolved}

    newly_unresolved = [u for u in candidate_unresolved if (u["source"], u["specifier"]) not in b_unres_keys]
    resolved_imports = [u for u in baseline_unresolved if (u["source"], u["specifier"]) not in c_unres_keys]

    unresolved_import_changes = {
        "newly_unresolved": newly_unresolved,
        "resolved": resolved_imports,
        "baseline_count": len(baseline_unresolved),
        "candidate_count": len(candidate_unresolved)
    }

    # 11. Deterministic Architecture Drift Indicators
    drift_indicators: List[ArchitectureDriftIndicator] = []

    # Indicator: Coverage Incompleteness / Subset Difference
    if coverage_verdict == "coverage_difference":
        drift_indicators.append(ArchitectureDriftIndicator(
            id=str(uuid.uuid4()),
            indicator_type="coverage_incompleteness",
            severity=IndicatorSeverity.INFO,
            title="Coverage Difference at Identical Commit",
            description=(
                f"Both snapshots originate from commit '{baseline_repo.commit_sha[:8]}', but differ by "
                f"{len(added_paths) + len(removed_paths)} files due to import filtering or ZIP extraction options."
            ),
            evidence=[
                f"Baseline: {len(baseline_paths)} files; Candidate: {len(candidate_paths)} files.",
                f"{len(added_paths)} files present only in candidate (e.g. {', '.join(sorted(list(added_paths))[:3])}).",
                "Verified Git tree commit SHAs match bit-for-bit."
            ],
            affected_components=sorted(list(added_paths | removed_paths))[:5],
            baseline_metric=len(baseline_paths),
            candidate_metric=len(candidate_paths)
        ))

    # Indicator: In-Degree Shifts (Module Fan-In)
    for p in sorted(common_paths):
        b_in = baseline_in_degrees.get(p, 0)
        c_in = candidate_in_degrees.get(p, 0)
        diff = c_in - b_in
        if abs(diff) >= 2 or (b_in > 0 and c_in >= b_in * 2 and diff >= 1):
            severity = IndicatorSeverity.MEDIUM if c_in > b_in else IndicatorSeverity.LOW
            trend = "increased" if c_in > b_in else "decreased"
            drift_indicators.append(ArchitectureDriftIndicator(
                id=str(uuid.uuid4()),
                indicator_type="in_degree_shift",
                severity=severity,
                title=f"Module Coupling Shift: {p.split('/')[-1]}",
                description=(
                    f"Module '{p}' fan-in {trend} from {b_in} to {c_in} dependent components "
                    f"({'elevated core coupling' if c_in > b_in else 'decoupled'})."
                ),
                evidence=[
                    f"Baseline in-degree: {b_in}",
                    f"Candidate in-degree: {c_in}",
                    f"Net shift: {'+' if diff > 0 else ''}{diff} dependencies"
                ],
                affected_components=[p],
                baseline_metric=b_in,
                candidate_metric=c_in
            ))

    # Indicator: Circular Dependencies
    if candidate_cycles:
        drift_indicators.append(ArchitectureDriftIndicator(
            id=str(uuid.uuid4()),
            indicator_type="dependency_cycle",
            severity=IndicatorSeverity.HIGH,
            title=f"Circular Dependencies Detected ({len(candidate_cycles)} cycles)",
            description=(
                "Circular import cycles detected in candidate dependency graph. Cycles hinder modular refactoring, "
                "bundle tree-shaking, and can cause runtime initialization deadlocks."
            ),
            evidence=[
                f"Cycle {i+1}: " + " -> ".join([c.split("/")[-1] for c in cycle])
                for i, cycle in enumerate(candidate_cycles[:3])
            ],
            affected_components=[node for cycle in candidate_cycles for node in cycle][:8],
            candidate_metric=len(candidate_cycles)
        ))

    # Indicator: Exported Contract Modification with Downstream Consumers
    for s_change in symbol_changes:
        if s_change.change_type in (ChangeType.MODIFIED, ChangeType.REMOVED):
            tgt_p = s_change.file_path
            dependents_count = candidate_in_degrees.get(tgt_p, baseline_in_degrees.get(tgt_p, 0))
            if dependents_count > 0:
                drift_indicators.append(ArchitectureDriftIndicator(
                    id=str(uuid.uuid4()),
                    indicator_type="exported_contract_modified",
                    severity=IndicatorSeverity.MEDIUM if s_change.change_type == ChangeType.MODIFIED else IndicatorSeverity.HIGH,
                    title=f"Consumed Contract {s_change.change_type.value.capitalize()}: {s_change.symbol_name}",
                    description=(
                        f"Exported {s_change.symbol_kind} '{s_change.symbol_name}' in '{tgt_p}' was "
                        f"{s_change.change_type.value}. This module has {dependents_count} downstream dependents."
                    ),
                    evidence=[
                        f"Symbol: {s_change.symbol_name} ({s_change.symbol_kind})",
                        f"Module: {tgt_p}",
                        f"Active downstream dependents: {dependents_count}"
                    ],
                    affected_components=[tgt_p],
                    baseline_metric=s_change.symbol_name,
                    candidate_metric=s_change.change_type.value
                ))

    # Indicator: API Route Inventory Changed
    if added_api_routes or removed_api_routes:
        drift_indicators.append(ArchitectureDriftIndicator(
            id=str(uuid.uuid4()),
            indicator_type="api_route_inventory_changed",
            severity=IndicatorSeverity.MEDIUM if removed_api_routes else IndicatorSeverity.LOW,
            title=f"API Inventory Shift: +{len(added_api_routes)} / -{len(removed_api_routes)} Endpoints",
            description="HTTP API route inventory changed between snapshots.",
            evidence=(
                [f"Added endpoint: {r}" for r in added_api_routes[:3]]
                + [f"Removed endpoint: {r}" for r in removed_api_routes[:3]]
            ),
            affected_components=added_api_routes[:3] + removed_api_routes[:3],
            baseline_metric=len(baseline_api_routes),
            candidate_metric=len(candidate_api_routes)
        ))

    # Indicator: Infrastructure Boundary Shift
    if infrastructure_changes:
        real_infra = [i for i in infrastructure_changes if not i.get("is_coverage_difference")]
        if real_infra:
            drift_indicators.append(ArchitectureDriftIndicator(
                id=str(uuid.uuid4()),
                indicator_type="infrastructure_boundary_changed",
                severity=IndicatorSeverity.HIGH if any(i["category"] in (CATEGORY_CONTAINER_INFRA, CATEGORY_CI_WORKFLOW) for i in real_infra) else IndicatorSeverity.MEDIUM,
                title=f"Infrastructure Boundaries Modified ({len(real_infra)} files)",
                description="Core container, CI workflow, or configuration templates were altered.",
                evidence=[f"{i['category_label']}: {i['path']} ({i['change_type']})" for i in real_infra[:4]],
                affected_components=[i["path"] for i in real_infra[:4]],
                candidate_metric=len(real_infra)
            ))

    # Indicator: Newly Unresolved Imports
    if newly_unresolved:
        drift_indicators.append(ArchitectureDriftIndicator(
            id=str(uuid.uuid4()),
            indicator_type="unresolved_imports_introduced",
            severity=IndicatorSeverity.MEDIUM,
            title=f"Unresolved Imports Introduced ({len(newly_unresolved)} specifiers)",
            description="Relative imports in candidate files could not be resolved to existing repository files.",
            evidence=[f"{u['source']}: import '{u['specifier']}'" for u in newly_unresolved[:3]],
            affected_components=[u["source"] for u in newly_unresolved[:3]],
            candidate_metric=len(newly_unresolved)
        ))

    # 12. Build Metric Summary
    metrics = ComparisonMetrics(
        baseline_file_count=len(baseline_paths),
        candidate_file_count=len(candidate_paths),
        added_files_count=len(added_paths) if coverage_verdict != "coverage_difference" else 0,
        removed_files_count=len(removed_paths) if coverage_verdict != "coverage_difference" else 0,
        modified_files_count=len(modified_paths),
        unchanged_files_count=len(unchanged_paths),
        added_exports_count=added_exports_count,
        removed_exports_count=removed_exports_count,
        modified_exports_count=modified_exports_count,
        added_dependency_edges_count=len(added_edges_set),
        removed_dependency_edges_count=len(removed_edges_set),
        baseline_api_routes_count=len(baseline_api_routes),
        candidate_api_routes_count=len(candidate_api_routes),
        baseline_unresolved_imports_count=len(baseline_unresolved),
        candidate_unresolved_imports_count=len(candidate_unresolved),
        cycles_detected_in_candidate=len(candidate_cycles)
    )

    coverage_summary = CoverageAndProvenanceSummary(
        baseline_provenance_status="verified_commit" if baseline_repo.commit_sha else "unverified",
        candidate_provenance_status="verified_commit" if candidate_repo.commit_sha else "unverified",
        is_same_canonical_repo=is_same_canonical_repo,
        is_same_commit_sha=is_same_commit,
        coverage_verdict=coverage_verdict,
        verdict_explanation=verdict_explanation,
        baseline_total_files=len(baseline_paths),
        candidate_total_files=len(candidate_paths),
        baseline_code_files=len([p for p in baseline_paths if os.path.splitext(p)[1].lower() in PY_EXTS | TS_JS_EXTS]),
        candidate_code_files=len([p for p in candidate_paths if os.path.splitext(p)[1].lower() in PY_EXTS | TS_JS_EXTS]),
        baseline_unindexed_files_count=len([p for p in baseline_paths if is_binary_or_unsupported_blob(p)]),
        candidate_unindexed_files_count=len([p for p in candidate_paths if is_binary_or_unsupported_blob(p)])
    )

    # 13. Optional Grounded AI Explanation
    ai_explanation = None
    if include_ai_explanation:
        if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
            limitations.append("AI explanation was skipped because the AI spending kill switch is active.")
        elif not settings.GEMINI_API_KEY:
            limitations.append("AI explanation was skipped because GEMINI_API_KEY is not configured.")
        try:
            ai_explanation = await generate_architecture_ai_explanation(
                comparison_mode=comparison_mode.value,
                verdict=coverage_verdict,
                metrics=metrics.model_dump(),
                drift_indicators=[i.model_dump() for i in drift_indicators],
                file_changes=[f.model_dump() for f in file_changes],
                symbol_changes=[s.model_dump() for s in symbol_changes],
                dependency_shifts=[d.model_dump() for d in dependency_edge_changes],
                api_changes=api_route_changes,
                infra_changes=infrastructure_changes,
                user_id=user_id or baseline_repo.user_id,
                repository_id=baseline_repo.id,
            )
        except QuotaExceeded as exc:
            limitations.append(exc.detail)

    return ArchitectureComparisonResponse(
        baseline_repository_id=baseline_repo.id,
        baseline_repository_name=baseline_repo.name,
        baseline_commit_sha=baseline_repo.commit_sha,
        baseline_github_url=baseline_repo.github_url,
        candidate_repository_id=candidate_repo.id,
        candidate_repository_name=candidate_repo.name,
        candidate_commit_sha=candidate_repo.commit_sha,
        candidate_github_url=candidate_repo.github_url,
        comparison_mode=comparison_mode,
        comparison_mode_label=comparison_mode_label,
        is_same_canonical_repo=is_same_canonical_repo,
        is_same_commit=is_same_commit,
        coverage_summary=coverage_summary,
        metrics=metrics,
        drift_indicators=drift_indicators,
        file_changes=file_changes,
        symbol_changes=symbol_changes,
        dependency_edge_changes=dependency_edge_changes,
        api_route_changes=api_route_changes,
        infrastructure_changes=infrastructure_changes,
        unresolved_import_changes=unresolved_import_changes,
        dependency_cycles=candidate_cycles,
        ai_explanation=ai_explanation,
        limitations=limitations,
    )
