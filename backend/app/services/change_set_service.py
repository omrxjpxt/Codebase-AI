import os
import re
import json
import logging
import uuid
import hashlib
from typing import Dict, List, Optional, Set, Any, Tuple
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status

from app.models import Repository, File
from app.services.impact_analysis_service import (
    analyze_repository_files_ast,
    resolve_import_specifier,
    match_target_file,
    TEST_PATTERN
)
from app.services.gemini_service import gemini_service
from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_DIFF_BYTES = 500 * 1024  # 500 KB limit for diff payloads
MAX_CHANGED_FILES = 50       # Bounded to 50 changed files per analysis

HUNK_HEADER_RE = re.compile(r'^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@')

# Application entry point patterns (Next.js pages/routes, API endpoints, web routers, main entry points)
ENTRY_POINT_PATTERN = re.compile(
    r'(?:^|/)(?:pages/api/|app/api/|pages/|app/|routes/|views/|controllers/|main\.[a-zA-Z0-9]+$|server\.[a-zA-Z0-9]+$)',
    re.IGNORECASE
)


def parse_unified_diff(diff_text: str) -> List[dict]:
    """
    Parses a unified git diff into structured file entries with modified line numbers.
    Handles added, deleted, modified, and renamed files.
    """
    if not diff_text or not diff_text.strip():
        return []

    files: List[dict] = []
    current_file: Optional[dict] = None

    lines = diff_text.splitlines()
    for line in lines:
        if line.startswith("diff --git "):
            parts = line[len("diff --git "):].split(" ")
            if len(parts) >= 2:
                old_p = parts[0][2:] if parts[0].startswith("a/") else parts[0]
                new_p = parts[1][2:] if parts[1].startswith("b/") else parts[1]
                current_file = {
                    "old_path": old_p,
                    "new_path": new_p,
                    "change_type": "modified",
                    "modified_lines": [],
                    "deleted_lines": [],
                    "hunks": [],
                    "raw_diff_lines": [line]
                }
                files.append(current_file)
                continue

        if not current_file:
            if line.startswith("--- "):
                raw = line[4:].strip()
                old_p = None if raw == "/dev/null" else (raw[2:] if raw.startswith("a/") else raw)
                current_file = {
                    "old_path": old_p,
                    "new_path": None,
                    "change_type": "modified",
                    "modified_lines": [],
                    "deleted_lines": [],
                    "hunks": [],
                    "raw_diff_lines": [line]
                }
                files.append(current_file)
                continue

        if current_file:
            current_file["raw_diff_lines"].append(line)

            if line.startswith("--- ") and not current_file.get("old_path"):
                raw = line[4:].strip()
                current_file["old_path"] = None if raw == "/dev/null" else (raw[2:] if raw.startswith("a/") else raw)
            elif line.startswith("+++ "):
                raw = line[4:].strip()
                current_file["new_path"] = None if raw == "/dev/null" else (raw[2:] if raw.startswith("b/") else raw)
                if current_file["old_path"] is None:
                    current_file["change_type"] = "added"
                elif current_file["new_path"] is None:
                    current_file["change_type"] = "deleted"
            elif line.startswith("new file mode"):
                current_file["change_type"] = "added"
            elif line.startswith("deleted file mode"):
                current_file["change_type"] = "deleted"
            elif line.startswith("rename from "):
                current_file["old_path"] = line[len("rename from "):].strip()
                current_file["change_type"] = "renamed"
            elif line.startswith("rename to "):
                current_file["new_path"] = line[len("rename to "):].strip()
            elif line.startswith("@@"):
                m = HUNK_HEADER_RE.match(line)
                if m:
                    old_start = int(m.group(1))
                    new_start = int(m.group(3))
                    current_hunk = {
                        "old_start": old_start,
                        "new_start": new_start,
                        "curr_new": new_start,
                        "curr_old": old_start
                    }
                    current_file["hunks"].append(current_hunk)
            elif current_file["hunks"]:
                h = current_file["hunks"][-1]
                if line.startswith("+") and not line.startswith("+++"):
                    current_file["modified_lines"].append(h["curr_new"])
                    h["curr_new"] += 1
                elif line.startswith("-") and not line.startswith("---"):
                    current_file["deleted_lines"].append(h["curr_old"])
                    h["curr_old"] += 1
                elif line.startswith(" "):
                    h["curr_new"] += 1
                    h["curr_old"] += 1

    # Cleanup snippets (cap raw diff to 60 lines per file for context)
    for f in files:
        f["diff_snippet"] = "\n".join(f.get("raw_diff_lines", [])[:60])

    return files


def detect_changed_symbols(
    target_path: str,
    diff_file: dict,
    file_ast: dict,
    explicit_symbols: Optional[List[str]] = None
) -> Tuple[List[str], bool]:
    """
    Correlates modified lines from the diff with AST declarations and exports.
    Returns: (list_of_changed_symbols, is_public_api_modified)
    """
    changed_symbols_set: Set[str] = set(explicit_symbols or [])
    is_public_api_modified = False

    declarations = file_ast.get("declarations", [])
    exports = file_ast.get("exports", [])
    exported_names = {e["name"] for e in exports}

    # If the file was completely deleted or added, mark all exports as affected
    if diff_file.get("change_type") in ("deleted", "added"):
        if exported_names:
            is_public_api_modified = True
            changed_symbols_set.update(exported_names)
        return sorted(list(changed_symbols_set)), is_public_api_modified

    raw_diff_lines = diff_file.get("raw_diff_lines", [])
    raw_diff_text = "\n".join(raw_diff_lines)

    # 1. Match against declarations mentioned directly in diff hunks / headers
    for decl in declarations:
        d_name = decl["name"]
        if d_name and re.search(r'\b' + re.escape(d_name) + r'\b', raw_diff_text):
            changed_symbols_set.add(d_name)
            if d_name in exported_names or decl.get("is_exported"):
                is_public_api_modified = True

    # 2. Match against exports mentioned directly in diff hunks
    for exp in exports:
        exp_name = exp["name"]
        if exp_name and re.search(r'\b' + re.escape(exp_name) + r'\b', raw_diff_text):
            changed_symbols_set.add(exp_name)
            is_public_api_modified = True

    # 3. Match against line ranges: deleted lines (base file) and modified lines
    deleted_lines = set(diff_file.get("deleted_lines", []))
    modified_lines = set(diff_file.get("modified_lines", []))

    for decl in declarations:
        d_name = decl["name"]
        s_line = decl.get("start_line", 0)
        e_line = decl.get("end_line", s_line)

        # Check line overlap with deleted_lines in base file
        if deleted_lines and any(s_line <= l <= e_line for l in deleted_lines):
            changed_symbols_set.add(d_name)
            if d_name in exported_names or decl.get("is_exported"):
                is_public_api_modified = True
        elif not deleted_lines and any(s_line <= l <= e_line for l in modified_lines):
            # Fallback to modified_lines if no symbol was matched yet
            if not changed_symbols_set:
                changed_symbols_set.add(d_name)
                if d_name in exported_names or decl.get("is_exported"):
                    is_public_api_modified = True

    return sorted(list(changed_symbols_set)), is_public_api_modified


def calculate_risk_prioritization(
    changed_files: List[dict],
    direct_dependents_count: int,
    transitive_dependents_count: int,
    total_blast_radius: int,
    is_any_public_api_modified: bool,
    entry_points_affected: List[str],
    suggested_tests: List[dict],
    has_unresolved_dependencies: bool
) -> dict:
    """
    Computes a transparent, explainable impact risk score and classification.
    Produces: CRITICAL, HIGH, MEDIUM, or LOW with explicit scoring factors.
    """
    score = 0
    factors = []

    # Factor 1: Blast Radius Size
    if direct_dependents_count >= 8:
        pts = 40
        factors.append({
            "factor": "Blast Radius (Direct)",
            "points": pts,
            "reason": f"Broad direct blast radius ({direct_dependents_count} directly dependent files)"
        })
        score += pts
    elif direct_dependents_count >= 3:
        pts = 25
        factors.append({
            "factor": "Blast Radius (Direct)",
            "points": pts,
            "reason": f"Moderate direct blast radius ({direct_dependents_count} directly dependent files)"
        })
        score += pts
    elif direct_dependents_count > 0:
        pts = 10
        factors.append({
            "factor": "Blast Radius (Direct)",
            "points": pts,
            "reason": f"Narrow direct blast radius ({direct_dependents_count} directly dependent files)"
        })
        score += pts

    if transitive_dependents_count > 0:
        trans_pts = min(20, transitive_dependents_count * 5)
        factors.append({
            "factor": "Transitive Propagation",
            "points": trans_pts,
            "reason": f"Propagates to {transitive_dependents_count} downstream transitive files across multiple hops"
        })
        score += trans_pts

    # Factor 2: Public API & Shared Types Modification
    deleted_files = [f for f in changed_files if f.get("change_type") == "deleted"]
    if deleted_files:
        pts = 35
        factors.append({
            "factor": "File Deletion",
            "points": pts,
            "reason": f"{len(deleted_files)} file(s) deleted; existing imports are at immediate risk of breakage"
        })
        score += pts
    elif is_any_public_api_modified:
        pts = 25
        factors.append({
            "factor": "Exported Contract Modified",
            "points": pts,
            "reason": "Change touches exported symbols, public APIs, or shared type definitions"
        })
        score += pts

    # Factor 3: Application Entry Points & API Routes Affected
    if entry_points_affected:
        pts = 20
        factors.append({
            "factor": "Entry Points / Routes Affected",
            "points": pts,
            "reason": f"Blast radius touches {len(entry_points_affected)} entry points or API routes: {', '.join([p.split('/')[-1] for p in entry_points_affected[:3]])}"
        })
        score += pts

    # Factor 4: Test Coverage Presence
    if total_blast_radius > 0:
        if len(suggested_tests) == 0:
            pts = 15
            factors.append({
                "factor": "Test Coverage Gap",
                "points": pts,
                "reason": "No downstream test suites detected to catch regressions in the blast radius"
            })
            score += pts
        else:
            pts = -10
            factors.append({
                "factor": "Test Suites Available",
                "points": pts,
                "reason": f"{len(suggested_tests)} downstream test suite(s) available to verify changes"
            })
            score += pts

    # Factor 5: Unresolved / Dynamic Dependency Uncertainty
    if has_unresolved_dependencies:
        pts = 10
        factors.append({
            "factor": "Unresolved Dependency Uncertainty",
            "points": pts,
            "reason": "Dynamic or unresolvable imports detected; actual blast radius could extend beyond static graph"
        })
        score += pts

    # Bound score to [0, 100]
    raw_score = score
    final_score = max(0, min(100, raw_score))

    # Boundary normalization: ensure displayed factors sum mathematically to final_score
    if raw_score > 100:
        capping_pts = 100 - raw_score
        factors.append({
            "factor": "Scale Boundary (Capped at 100)",
            "points": capping_pts,
            "reason": f"Cumulative raw risk points ({raw_score} pts) exceed maximum heuristic index scale; capped at 100."
        })
    elif raw_score < 0:
        capping_pts = -raw_score
        factors.append({
            "factor": "Scale Boundary (Floored at 0)",
            "points": capping_pts,
            "reason": f"Cumulative raw risk points ({raw_score} pts) fell below 0; floored at 0."
        })

    if final_score >= 70:
        risk_level = "CRITICAL"
        explanation = "Critical heuristic risk priority: broad blast radius, public API modifications, or entry points affected without test coverage."
    elif final_score >= 45:
        risk_level = "HIGH"
        explanation = "High heuristic risk priority: elevated impact affecting multiple dependent components or shared contracts."
    elif final_score >= 25 or is_any_public_api_modified or has_unresolved_dependencies:
        risk_level = "MEDIUM"
        if is_any_public_api_modified:
            explanation = "Moderate heuristic risk priority: public contracts or exported symbols were modified, requiring verification across consumers."
        elif has_unresolved_dependencies:
            explanation = "Moderate heuristic risk priority: dynamic or unresolved dependencies detected; actual blast radius may extend beyond static graph."
        else:
            explanation = "Moderate heuristic risk priority: localized impact with defined dependents or existing test coverage."
    else:
        risk_level = "LOW"
        explanation = "Low heuristic risk priority: minimal or isolated downstream dependencies with low blast radius."

    return {
        "risk_level": risk_level,
        "score": final_score,
        "raw_score": raw_score,
        "factors": factors,
        "explanation": explanation,
        "summary_headline": explanation
    }


def compute_change_set_id(
    repo_id: uuid.UUID,
    normalized_changed_files: List[dict],
    max_depth: int
) -> str:
    """
    Computes a deterministic SHA-256 identifier uniquely identifying this change set request.
    Associates analysis results and AI explanations with the exact input state,
    preventing cross-analysis contamination or re-use of stale explanations.
    """
    hasher = hashlib.sha256()
    hasher.update(str(repo_id).encode("utf-8"))
    hasher.update(f":depth={max_depth}".encode("utf-8"))

    sorted_files = sorted(normalized_changed_files, key=lambda f: f["path"])
    for f in sorted_files:
        path = f["path"]
        ctype = f.get("change_type", "modified")
        syms = ",".join(sorted(f.get("changed_symbols", [])))
        snippet = f.get("diff_snippet") or ""
        snip_hash = hashlib.md5(snippet.encode("utf-8")).hexdigest()
        entry_repr = f"|{path}:{ctype}:{syms}:{snip_hash}"
        hasher.update(entry_repr.encode("utf-8"))

    return f"cs_{hasher.hexdigest()[:16]}"


def validate_ai_explanation(
    explanation: dict,
    changed_files: List[dict],
    merged_dependents: List[dict],
    all_repo_ast: Optional[Dict[str, dict]] = None
) -> Tuple[bool, List[str]]:
    """
    Validates that the Gemini explanation strictly aligns with the submitted change set
    and static blast radius evidence.
    Returns: (is_valid, list_of_validation_errors)
    """
    errors: List[str] = []
    if not isinstance(explanation, dict):
        return False, ["Explanation response is not a valid JSON object."]

    summary = explanation.get("summary", "")
    breaking_risks = explanation.get("breaking_risks", [])
    component_impacts = explanation.get("component_impacts", [])
    verification_checklist = explanation.get("verification_checklist", [])

    if not summary or not isinstance(summary, str):
        errors.append("Missing or non-string 'summary' field.")
    if not isinstance(breaking_risks, list):
        errors.append("'breaking_risks' must be a list.")
    if not isinstance(component_impacts, list):
        errors.append("'component_impacts' must be a list.")
    if not isinstance(verification_checklist, list):
        errors.append("'verification_checklist' must be a list.")

    if errors:
        return False, errors

    # 1. Component Grounding: Every component in component_impacts must exist in changed_files or merged_dependents
    allowed_paths = {f["path"].lower() for f in changed_files}.union(
        {d["path"].lower() for d in merged_dependents}
    )
    allowed_basenames = {p.split("/")[-1].lower() for p in allowed_paths}

    for idx, ci in enumerate(component_impacts):
        comp = ci.get("component", "") if isinstance(ci, dict) else str(ci)
        clean_comp = comp.lower().strip()
        comp_basename = clean_comp.split("/")[-1]

        matches = any(
            clean_comp in ap or ap in clean_comp or comp_basename == ab
            for ap in allowed_paths for ab in [ap.split("/")[-1]]
        )
        if not matches:
            errors.append(f"Component '{comp}' at index {idx} does not match any analyzed or affected repository file.")

    # 2. Changed Symbol Grounding: Check if unchanged symbols from the same files are misattributed as modified
    combined_explanation_text = (summary + " " + " ".join(str(r) for r in breaking_risks)).lower()

    if all_repo_ast:
        for cf in changed_files:
            file_path = cf["path"]
            ast_data = all_repo_ast.get(file_path, {})
            exports = [e["name"] for e in ast_data.get("exports", [])]
            changed_syms = set(cf.get("changed_symbols", []))

            # Symbols in this file that were NOT changed
            unchanged_exports = [e for e in exports if e not in changed_syms]

            for sym in unchanged_exports:
                # Check if this unchanged symbol is described as being modified/changed
                pattern = re.compile(
                    r'(?:modification|change|alteration|update|regression)s?\s+(?:to|in|of)\s+(?:the\s+)?(?:[`\'\"])?' +
                    re.escape(sym.lower()) + r'\b',
                    re.IGNORECASE
                )
                if pattern.search(combined_explanation_text):
                    errors.append(
                        f"Explanation misattributes changes to '{sym}', which was not modified in '{file_path.split('/')[-1]}'."
                    )

    # 3. Minimum Grounding: Explanation must mention at least one changed file or changed symbol
    mentioned_any = False
    for cf in changed_files:
        p_base = cf["path"].split("/")[-1].lower()
        if p_base in combined_explanation_text:
            mentioned_any = True
            break
        for s in cf.get("changed_symbols", []):
            if s.lower() in combined_explanation_text:
                mentioned_any = True
                break
    if not mentioned_any:
        errors.append("Explanation does not mention any of the submitted changed files or symbols.")

    return len(errors) == 0, errors


def generate_fallback_static_explanation(
    change_set_id: str,
    changed_files: List[dict],
    merged_dependents: List[dict],
    risk_info: dict,
    suggested_tests: List[dict],
    validation_status: str = "fallback_validation_failed",
    validation_errors: Optional[List[str]] = None
) -> dict:
    """
    Generates a deterministic, evidence-grounded explanation directly from the AST graph.
    Used when Gemini explanation is unavailable or rejected by strict validation.
    """
    sym_details = []
    for cf in changed_files:
        syms = cf.get("changed_symbols", [])
        if syms:
            sym_details.append(f"{cf['path'].split('/')[-1]} ({', '.join(syms)})")
        else:
            sym_details.append(cf['path'].split('/')[-1])

    summary = (
        f"Proposed changes affect {len(changed_files)} file(s) [{', '.join(sym_details)}], "
        f"producing an impact blast radius across {len(merged_dependents)} downstream dependent file(s). "
        f"Overall risk is classified as {risk_info['risk_level']} (Score: {risk_info['score']}/100) based on observable dependency evidence."
    )

    breaking_risks = []
    for cf in changed_files:
        p = cf["path"].split("/")[-1]
        syms = cf.get("changed_symbols", [])
        if cf.get("is_public_api_modified"):
            if syms:
                breaking_risks.append(
                    f"Modifications to exported interface/contract `{', '.join(syms)}` in `{p}` may break downstream importers."
                )
            else:
                breaking_risks.append(
                    f"Public API or contract changes in `{p}` require downstream dependency verification."
                )

    component_impacts = []
    for d in merged_dependents[:8]:
        causes = [f"`{c['changed_file'].split('/')[-1]}`" for c in d.get("caused_by", [])]
        cause_str = ", ".join(causes) or "modified modules"
        component_impacts.append({
            "component": d["path"],
            "risk": f"{d['relationship'].capitalize()} dependent (depth {d['min_depth']}) consuming {cause_str}."
        })

    verification_checklist = []
    if suggested_tests:
        test_names = [t["path"].split("/")[-1] for t in suggested_tests]
        verification_checklist.append(f"Execute relevant repository test suite(s): {', '.join(test_names)}.")
    else:
        verification_checklist.append("No automated test suite directly imports the modified modules; manual verification is recommended.")

    verification_checklist.append(f"Verify TypeScript type check and compilation across {len(merged_dependents)} affected downstream files.")

    val_notes = None
    if validation_errors:
        val_notes = f"AI explanation was rejected and replaced with static analysis due to evidence-alignment check: {'; '.join(validation_errors)}"

    return {
        "change_set_id": change_set_id,
        "summary": summary,
        "breaking_risks": breaking_risks or ["No immediate exported contract breaks identified by static analysis."],
        "component_impacts": component_impacts,
        "verification_checklist": verification_checklist,
        "is_fallback": True,
        "validation_status": validation_status,
        "validation_notes": val_notes
    }


async def generate_change_set_explanation(
    change_set_id: str,
    changed_files: List[dict],
    merged_dependents: List[dict],
    risk_info: dict,
    suggested_tests: List[dict],
    all_repo_ast: Optional[Dict[str, dict]] = None
) -> Optional[dict]:
    """
    Generates an executive, evidence-backed change set explanation via Gemini-3.8-Flash.
    Validates returned explanation against static evidence and falls back safely on misalignment.
    """
    if not settings.GEMINI_API_KEY:
        return generate_fallback_static_explanation(
            change_set_id=change_set_id,
            changed_files=changed_files,
            merged_dependents=merged_dependents,
            risk_info=risk_info,
            suggested_tests=suggested_tests,
            validation_status="fallback_gemini_unavailable"
        )

    # Machine-readable evidence passed into prompt
    machine_changes = [
        {
            "file": f["path"],
            "change_type": f["change_type"],
            "changed_symbols": f.get("changed_symbols", []),
            "is_public_api_modified": f.get("is_public_api_modified", False)
        }
        for f in changed_files
    ]

    machine_dependents = [
        {
            "file": d["path"],
            "depth": d["min_depth"],
            "relationship": d["relationship"],
            "caused_by": [f"{c['changed_file']} ({', '.join(c.get('changed_symbols', []))})" for c in d.get("caused_by", [])]
        }
        for d in merged_dependents[:15]
    ]

    tests_summary = [t["path"] for t in suggested_tests]

    prompt = f"""You are a senior software architect performing Change Set Blast Radius Analysis.
Request ID: {change_set_id}

CRITICAL INTEGRITY INSTRUCTIONS:
1. Base your explanation ENTIRELY on the provided static evidence below.
2. The change set modifies ONLY the files and symbols listed in PROPOSED_CHANGES.
   DO NOT claim or imply that any other function or symbol in these files was changed!
   (For example, if 'deletePoll' is changed in server.ts, you must NOT describe 'markFinalTime' or 'getPoll' as changed).
3. Every item in 'component_impacts' MUST reference either one of the changed files or one of the confirmed downstream dependents.
4. DO NOT invent unverified dependencies, external files, or fake test results.

PROPOSED_CHANGES:
{json.dumps(machine_changes, indent=2)}

STATIC_BLAST_RADIUS ({len(merged_dependents)} affected files):
{json.dumps(machine_dependents, indent=2)}

DETERMINISTIC_RISK:
- Level: {risk_info['risk_level']} (Score: {risk_info['score']}/100)
- Assessment: {risk_info['explanation']}

IDENTIFIED_TESTS:
{json.dumps(tests_summary, indent=2)}

Return your response in valid JSON matching this schema:
{{
  "summary": "Concise 2-3 sentence overview of the change set blast radius and risk posture.",
  "breaking_risks": [
    "Specific potential breaking change or contract regression based on the modified files"
  ],
  "component_impacts": [
    {{
      "component": "Module / File Name",
      "risk": "Description of why and how this component is impacted by the changes"
    }}
  ],
  "verification_checklist": [
    "Targeted manual or automated verification step to guarantee stability"
  ]
}}

Return ONLY valid JSON.
"""

    async def _call_gemini_and_parse(p: str) -> Optional[dict]:
        try:
            raw = await gemini_service.generate_content(
                model=settings.CHAT_MODEL,
                contents=p
            )
            cleaned = raw.strip()
            if cleaned.startswith("```json"):
                cleaned = cleaned[7:]
            elif cleaned.startswith("```"):
                cleaned = cleaned[3:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            return json.loads(cleaned.strip())
        except Exception as e:
            logger.warning(f"Gemini generate_content failed: {e}")
            return None

    parsed = await _call_gemini_and_parse(prompt)
    if parsed:
        is_valid, errors = validate_ai_explanation(parsed, changed_files, merged_dependents, all_repo_ast)
        if is_valid:
            parsed["change_set_id"] = change_set_id
            parsed["is_fallback"] = False
            parsed["validation_status"] = "validated"
            return parsed
        else:
            logger.warning(f"AI explanation failed validation: {errors}. Attempting bounded retry...")
            # Bounded retry with explicit correction feedback
            retry_prompt = prompt + f"\n\nNOTICE: Your previous response failed static evidence validation due to:\n- " + "\n- ".join(errors) + "\nPlease regenerate strictly following all rules."
            retry_parsed = await _call_gemini_and_parse(retry_prompt)
            if retry_parsed:
                retry_valid, retry_errors = validate_ai_explanation(retry_parsed, changed_files, merged_dependents, all_repo_ast)
                if retry_valid:
                    retry_parsed["change_set_id"] = change_set_id
                    retry_parsed["is_fallback"] = False
                    retry_parsed["validation_status"] = "validated"
                    return retry_parsed

    # Fallback to deterministic static explanation
    return generate_fallback_static_explanation(
        change_set_id=change_set_id,
        changed_files=changed_files,
        merged_dependents=merged_dependents,
        risk_info=risk_info,
        suggested_tests=suggested_tests,
        validation_status="fallback_validation_failed",
        validation_errors=errors if parsed else ["Gemini API did not return valid JSON."]
    )


async def analyze_change_set(
    db: AsyncSession,
    repo_id: uuid.UUID,
    user_id: uuid.UUID,
    diff_text: Optional[str] = None,
    changed_files_input: Optional[List[dict]] = None,
    max_depth: int = 3,
    include_ai_explanation: bool = True
) -> dict:
    """
    Executes Git Diff & Change Set Blast Radius Analysis across a multi-file change set.
    """
    # 1. Input Validation & Boundaries
    if diff_text and len(diff_text.encode("utf-8")) > MAX_DIFF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Diff payload exceeds maximum allowed size ({MAX_DIFF_BYTES // 1024} KB)."
        )

    max_depth = max(1, min(max_depth or 3, 5))

    # 2. Authorization: verify repository ownership
    repo = (await db.execute(
        select(Repository).where(Repository.id == repo_id, Repository.user_id == user_id)
    )).scalar_one_or_none()

    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found or access denied."
        )

    # 3. Fetch all repository files
    files = (await db.execute(
        select(File).where(File.repository_id == repo_id)
    )).scalars().all()

    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository contains no files."
        )

    all_repo_paths = {f.path for f in files}
    file_map_by_path = {f.path: f for f in files}

    # 4. Parse Changed Files (from diff_text or changed_files_input)
    raw_changed_files: List[dict] = []
    if diff_text:
        raw_changed_files = parse_unified_diff(diff_text)
    elif changed_files_input:
        for item in changed_files_input:
            raw_changed_files.append({
                "old_path": item.get("path"),
                "new_path": item.get("path"),
                "change_type": item.get("change_type", "modified"),
                "modified_lines": [],
                "deleted_lines": [],
                "explicit_symbols": item.get("symbols", []),
                "diff_snippet": None
            })

    if not raw_changed_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No changed files identified. Please supply a valid git diff or list of changed files."
        )

    if len(raw_changed_files) > MAX_CHANGED_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Change set exceeds maximum limit of {MAX_CHANGED_FILES} files ({len(raw_changed_files)} received)."
        )

    # 5. AST Analysis of Repository Files
    parsed_analysis = analyze_repository_files_ast(files)

    # 6. Build Importers Graph (Target -> Importers)
    importers_graph: Dict[str, List[dict]] = {}
    unresolved_dependencies: List[dict] = []

    for file_path, analysis in parsed_analysis.items():
        file_obj = file_map_by_path.get(file_path)
        file_id = str(file_obj.id) if file_obj else None

        for imp in analysis.get("imports", []):
            specifier = imp["specifier"]
            resolved_path = resolve_import_specifier(file_path, specifier, all_repo_paths)

            if resolved_path:
                if resolved_path not in importers_graph:
                    importers_graph[resolved_path] = []

                imported_sym_names = [n["name"] for n in imp.get("named_imports", [])]
                if imp.get("default_import"):
                    imported_sym_names.append(imp["default_import"])
                if imp.get("namespace_import"):
                    imported_sym_names.append(f"* as {imp['namespace_import']}")

                refs_map = {}
                for sym in imported_sym_names:
                    clean = sym.replace("* as ", "")
                    refs = analysis.get("references", {}).get(clean, [])
                    if refs:
                        refs_map[clean] = refs

                importers_graph[resolved_path].append({
                    "importer_path": file_path,
                    "file_id": file_id,
                    "line_number": imp["line"],
                    "imported_symbols": imported_sym_names,
                    "is_type_only": imp.get("is_type_only", False),
                    "is_dynamic": imp.get("is_dynamic", False),
                    "references": refs_map
                })
            else:
                if specifier.startswith("."):
                    unresolved_dependencies.append({
                        "source_file": file_path,
                        "specifier": specifier,
                        "line": imp["line"],
                        "reason": "Relative import path does not resolve to any repository file"
                    })

        for unres in analysis.get("unresolved", []):
            unresolved_dependencies.append({
                "source_file": file_path,
                "specifier": "dynamic_import",
                "line": unres.get("line", 1),
                "reason": unres.get("reason", "Dynamic or non-literal import")
            })

    # 7. Normalize & Analyze Each Changed File
    normalized_changed_files: List[dict] = []
    seen_changed_paths: Set[str] = set()
    is_any_public_api_modified = False

    for cf in raw_changed_files:
        raw_path = cf.get("new_path") or cf.get("old_path") or ""
        matched_path = match_target_file(raw_path, all_repo_paths)

        # If file is added and doesn't exist yet, preserve raw path
        effective_path = matched_path or raw_path
        if effective_path in seen_changed_paths:
            continue
        seen_changed_paths.add(effective_path)

        # Detect changed symbols
        file_ast = parsed_analysis.get(effective_path, {})
        explicit_syms = cf.get("explicit_symbols", [])
        changed_syms, is_api_mod = detect_changed_symbols(
            target_path=effective_path,
            diff_file=cf,
            file_ast=file_ast,
            explicit_symbols=explicit_syms
        )

        if is_api_mod:
            is_any_public_api_modified = True

        normalized_changed_files.append({
            "path": effective_path,
            "change_type": cf.get("change_type", "modified"),
            "changed_symbols": changed_syms,
            "modified_lines_count": len(cf.get("modified_lines", [])),
            "is_public_api_modified": is_api_mod,
            "diff_snippet": cf.get("diff_snippet")
        })

    # 8. Compute Combined Blast Radius Across All Changed Files
    # Map: affected_file_path -> MergedDependentRecord
    merged_map: Dict[str, dict] = {}
    suggested_tests_map: Dict[str, dict] = {}
    entry_points_affected_set: Set[str] = set()

    changed_paths_set = {f["path"] for f in normalized_changed_files}

    # Record inter-changed-file imports (changed files that import one another)
    for cf in normalized_changed_files:
        cf_path = cf["path"]
        file_ast = parsed_analysis.get(cf_path, {})
        inter_imports = []
        for imp in file_ast.get("imports", []):
            resolved = resolve_import_specifier(cf_path, imp["specifier"], all_repo_paths)
            if resolved and resolved in changed_paths_set and resolved != cf_path:
                inter_imports.append(resolved)
        cf["imports_from_changed_files"] = sorted(list(set(inter_imports)))

    for cf in normalized_changed_files:
        src_path = cf["path"]
        cf_syms = cf["changed_symbols"]

        direct_importers = importers_graph.get(src_path, [])
        direct_paths_for_this_file = set()
        changed_hops_to_queue = []

        for imp in direct_importers:
            imp_path = imp["importer_path"]

            # Symbol matching: if changed symbols are identified, check if importer consumes them
            matches_symbol = True
            if cf_syms:
                matches_symbol = any(
                    s in imp["imported_symbols"]
                    or any(isym.startswith("* as") for isym in imp["imported_symbols"])
                    for s in cf_syms
                )

            # If symbol matches or if module-level import changed
            if matches_symbol or not cf_syms:
                if imp_path in changed_paths_set:
                    # File is in the change set: exclude from downstream dependent counts,
                    # but queue as an intermediate hop so downstream consumers preserve causality.
                    changed_hops_to_queue.append((imp_path, [src_path, imp_path], 1))
                    continue

                direct_paths_for_this_file.add(imp_path)

                cause_entry = {
                    "changed_file": src_path,
                    "changed_symbols": cf_syms,
                    "relationship": "direct",
                    "depth": 1,
                    "import_line": imp["line_number"]
                }

                if imp_path not in merged_map:
                    merged_map[imp_path] = {
                        "path": imp_path,
                        "file_id": imp["file_id"],
                        "relationship": "direct",
                        "min_depth": 1,
                        "caused_by": [cause_entry],
                        "imported_symbols": list(set(imp["imported_symbols"])),
                        "import_lines": [imp["line_number"]],
                        "dependency_path": [src_path, imp_path]
                    }
                else:
                    rec = merged_map[imp_path]
                    rec["caused_by"].append(cause_entry)
                    rec["relationship"] = "direct"
                    rec["min_depth"] = 1
                    rec["dependency_path"] = [src_path, imp_path]
                    rec["imported_symbols"] = list(set(rec["imported_symbols"]).union(imp["imported_symbols"]))
                    if imp["line_number"] not in rec["import_lines"]:
                        rec["import_lines"].append(imp["line_number"])

                # Check if entry point
                if ENTRY_POINT_PATTERN.search(imp_path):
                    entry_points_affected_set.add(imp_path)

                # Check if test
                if TEST_PATTERN.search(imp_path):
                    suggested_tests_map[imp_path] = {
                        "path": imp_path,
                        "reason": f"Directly tests/imports modified module `{src_path.split('/')[-1]}`",
                        "status": "suggested_not_executed"
                    }

        # Transitive Traversal (BFS) starting from direct dependents and changed hops
        visited: Set[str] = {src_path}.union(direct_paths_for_this_file).union({h[0] for h in changed_hops_to_queue})
        queue: List[Tuple[str, List[str], int]] = [
            (dp, [src_path, dp], 1) for dp in direct_paths_for_this_file
        ] + changed_hops_to_queue

        while queue:
            curr_p, path_chain, depth = queue.pop(0)
            if depth >= max_depth:
                continue

            for down in importers_graph.get(curr_p, []):
                down_p = down["importer_path"]
                if down_p not in visited:
                    visited.add(down_p)
                    new_chain = path_chain + [down_p]
                    new_depth = depth + 1

                    if down_p not in changed_paths_set:
                        cause_entry = {
                            "changed_file": src_path,
                            "changed_symbols": cf_syms,
                            "relationship": "transitive",
                            "depth": new_depth,
                            "import_line": down["line_number"]
                        }

                        if down_p not in merged_map:
                            merged_map[down_p] = {
                                "path": down_p,
                                "file_id": down["file_id"],
                                "relationship": "transitive",
                                "min_depth": new_depth,
                                "caused_by": [cause_entry],
                                "imported_symbols": list(set(down["imported_symbols"])),
                                "import_lines": [down["line_number"]],
                                "dependency_path": new_chain
                            }
                        else:
                            rec = merged_map[down_p]
                            rec["caused_by"].append(cause_entry)
                            if new_depth < rec["min_depth"]:
                                rec["min_depth"] = new_depth
                                rec["dependency_path"] = new_chain
                            rec["imported_symbols"] = list(set(rec["imported_symbols"]).union(down["imported_symbols"]))
                            if down["line_number"] not in rec["import_lines"]:
                                rec["import_lines"].append(down["line_number"])

                        if ENTRY_POINT_PATTERN.search(down_p):
                            entry_points_affected_set.add(down_p)

                        if TEST_PATTERN.search(down_p):
                            suggested_tests_map[down_p] = {
                                "path": down_p,
                                "reason": f"Transitively exercises components affected by `{src_path.split('/')[-1]}`",
                                "status": "suggested_not_executed"
                            }

                    # Enqueue down_p to continue propagation
                    queue.append((down_p, new_chain, new_depth))

    # Format merged dependents list
    merged_dependents = list(merged_map.values())
    # Sort by min_depth then path
    merged_dependents.sort(key=lambda x: (x["min_depth"], x["path"]))

    direct_count = sum(1 for d in merged_dependents if d["relationship"] == "direct")
    transitive_count = len(merged_dependents) - direct_count
    total_blast = len(merged_dependents)
    suggested_tests = list(suggested_tests_map.values())

    # 9. Compute Deterministic Change Set Identifier
    change_set_id = compute_change_set_id(repo.id, normalized_changed_files, max_depth)

    # 10. Deterministic Risk Prioritization
    risk_info = calculate_risk_prioritization(
        changed_files=normalized_changed_files,
        direct_dependents_count=direct_count,
        transitive_dependents_count=transitive_count,
        total_blast_radius=total_blast,
        is_any_public_api_modified=is_any_public_api_modified,
        entry_points_affected=sorted(list(entry_points_affected_set)),
        suggested_tests=suggested_tests,
        has_unresolved_dependencies=bool(unresolved_dependencies)
    )

    # 11. AI Grounded Explanation
    ai_explanation = None
    if include_ai_explanation:
        ai_explanation = await generate_change_set_explanation(
            change_set_id=change_set_id,
            changed_files=normalized_changed_files,
            merged_dependents=merged_dependents,
            risk_info=risk_info,
            suggested_tests=suggested_tests,
            all_repo_ast=parsed_analysis
        )

    # 12. Compile Limitations
    limitations = [
        "Static analysis is limited to repository-internal files. Third-party package side-effects are not tracked.",
        "Dynamic imports with non-literal string expressions cannot be statically resolved.",
        "Suggested tests are identified from downstream dependency paths; tests are NOT automatically executed by this analysis.",
        "Absence of static dependency does not guarantee absolute safety (e.g. reflection, runtime string lookups, or global state)."
    ]
    if not settings.GEMINI_API_KEY and include_ai_explanation:
        limitations.append("AI explanation was skipped because GEMINI_API_KEY is not configured.")

    max_depth_reached = max([d["min_depth"] for d in merged_dependents], default=0)

    return {
        "change_set_id": change_set_id,
        "repository_id": str(repo.id),
        "summary": {
            "changed_files_count": len(normalized_changed_files),
            "direct_dependents_count": direct_count,
            "transitive_dependents_count": transitive_count,
            "total_blast_radius": total_blast,
            "suggested_tests_count": len(suggested_tests),
            "max_depth_reached": max_depth_reached
        },
        "risk_prioritization": risk_info,
        "changed_files": normalized_changed_files,
        "merged_dependents": merged_dependents,
        "suggested_tests": suggested_tests,
        "unresolved_dependencies": unresolved_dependencies,
        "ai_explanation": ai_explanation,
        "limitations": limitations
    }
