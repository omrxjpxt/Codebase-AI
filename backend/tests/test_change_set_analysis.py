import uuid
import pytest
from app.models.repository import Repository
from app.models.file import File
from app.services.change_set_service import (
    parse_unified_diff,
    detect_changed_symbols,
    calculate_risk_prioritization,
    analyze_change_set,
    compute_change_set_id,
    validate_ai_explanation,
    generate_fallback_static_explanation
)


def test_parse_unified_diff_multi_file():
    diff = """diff --git a/src/models/user.ts b/src/models/user.ts
index 1111..2222 100644
--- a/src/models/user.ts
+++ b/src/models/user.ts
@@ -10,4 +10,6 @@ export interface User {
   name: string;
+  role: string;
+  active: boolean;
 }
diff --git a/src/legacy.ts b/src/legacy.ts
deleted file mode 100644
--- a/src/legacy.ts
+++ /dev/null
@@ -1,5 +0,0 @@
-export const oldCode = true;
diff --git a/src/new_feature.ts b/src/new_feature.ts
new file mode 100644
--- /dev/null
+++ b/src/new_feature.ts
@@ -0,0 +1,5 @@
+export const newFeature = true;
"""
    parsed = parse_unified_diff(diff)
    assert len(parsed) == 3

    # Modified file
    f1 = parsed[0]
    assert f1["new_path"] == "src/models/user.ts"
    assert f1["change_type"] == "modified"
    assert 12 in f1["modified_lines"]

    # Deleted file
    f2 = parsed[1]
    assert f2["old_path"] == "src/legacy.ts"
    assert f2["change_type"] == "deleted"

    # Added file
    f3 = parsed[2]
    assert f3["new_path"] == "src/new_feature.ts"
    assert f3["change_type"] == "added"


def test_detect_changed_symbols():
    diff_file = {
        "change_type": "modified",
        "modified_lines": [15, 16],
        "deleted_lines": [15],
        "raw_diff_lines": ["+ export function updateProfile() {"]
    }
    file_ast = {
        "declarations": [
            {"name": "getUser", "start_line": 5, "end_line": 10, "kind": "function", "is_exported": True},
            {"name": "updateProfile", "start_line": 14, "end_line": 20, "kind": "function", "is_exported": True}
        ],
        "exports": [
            {"name": "getUser", "line": 5, "kind": "function"},
            {"name": "updateProfile", "line": 14, "kind": "function"}
        ]
    }

    symbols, is_api_mod = detect_changed_symbols(
        target_path="src/user.ts",
        diff_file=diff_file,
        file_ast=file_ast
    )

    assert "updateProfile" in symbols
    assert "getUser" not in symbols
    assert is_api_mod is True


def test_deterministic_risk_prioritization_scoring():
    # 1. High risk scenario: public API modified, 5 direct dependents, entry point affected, no tests
    risk_high = calculate_risk_prioritization(
        changed_files=[{"path": "src/api.ts", "change_type": "modified"}],
        direct_dependents_count=5,
        transitive_dependents_count=3,
        total_blast_radius=8,
        is_any_public_api_modified=True,
        entry_points_affected=["pages/api/submit.ts"],
        suggested_tests=[],
        has_unresolved_dependencies=False
    )
    assert risk_high["risk_level"] in ("HIGH", "CRITICAL")
    assert risk_high["score"] >= 50
    factors = [f["factor"] for f in risk_high["factors"]]
    assert "Exported Contract Modified" in factors
    assert "Entry Points / Routes Affected" in factors
    assert "Test Coverage Gap" in factors

    # 2. Low risk scenario: 1 direct dependent, no public API, test suite available
    risk_low = calculate_risk_prioritization(
        changed_files=[{"path": "src/helper.ts", "change_type": "modified"}],
        direct_dependents_count=1,
        transitive_dependents_count=0,
        total_blast_radius=1,
        is_any_public_api_modified=False,
        entry_points_affected=[],
        suggested_tests=[{"path": "tests/helper.test.ts"}],
        has_unresolved_dependencies=False
    )
    assert risk_low["risk_level"] in ("LOW", "MEDIUM")
    assert risk_low["score"] < 45


@pytest.mark.asyncio
async def test_multi_file_change_set_merged_impact(db_session, test_user_a):
    """
    Test multi-file change set where changes in two separate files impact overlapping downstream files.
    Asserts merged dependents deduplication and distinct 'caused_by' records.
    """
    repo = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="multi-change-repo",
        status="indexed"
    )
    db_session.add(repo)
    await db_session.flush()

    # File A: models/poll.ts
    f_poll = File(
        repository_id=repo.id,
        path="src/models/poll.ts",
        language="TypeScript",
        size=200,
        content="export interface Poll { id: string; title: string; }\nexport const DEFAULT_OPEN = true;"
    )
    # File B: utils/api.ts
    f_api = File(
        repository_id=repo.id,
        path="src/utils/api.ts",
        language="TypeScript",
        size=200,
        content="import { Poll } from '../models/poll';\nexport function fetchPoll(id: string): Poll { return { id, title: 'test' }; }"
    )
    # File C: pages/poll.tsx (imports BOTH models/poll.ts AND utils/api.ts)
    f_page = File(
        repository_id=repo.id,
        path="src/pages/poll.tsx",
        language="TypeScript",
        size=300,
        content="import { Poll } from '../models/poll';\nimport { fetchPoll } from '../utils/api';\nexport default function Page() { return null; }"
    )
    # File D: tests/poll.test.ts (imports utils/api.ts)
    f_test = File(
        repository_id=repo.id,
        path="src/tests/poll.test.ts",
        language="TypeScript",
        size=200,
        content="import { fetchPoll } from '../utils/api';\n// test goes here"
    )

    db_session.add_all([f_poll, f_api, f_page, f_test])
    await db_session.commit()

    # Change set modifying BOTH models/poll.ts and utils/api.ts
    diff = """diff --git a/src/models/poll.ts b/src/models/poll.ts
--- a/src/models/poll.ts
+++ b/src/models/poll.ts
@@ -1,3 +1,4 @@
 export interface Poll { id: string; title: string;
+  votes?: number;
 }
diff --git a/src/utils/api.ts b/src/utils/api.ts
--- a/src/utils/api.ts
+++ b/src/utils/api.ts
@@ -1,3 +1,4 @@
 import { Poll } from '../models/poll';
-export function fetchPoll(id: string): Poll { return { id, title: 'test' }; }
+export function fetchPoll(id: string, auth?: boolean): Poll { return { id, title: 'test' }; }
"""

    res = await analyze_change_set(
        db=db_session,
        repo_id=repo.id,
        user_id=test_user_a.id,
        diff_text=diff,
        max_depth=3,
        include_ai_explanation=False
    )

    assert res["summary"]["changed_files_count"] == 2
    # pages/poll.tsx is affected by BOTH changed files, but must appear ONCE in merged_dependents
    merged_paths = [d["path"] for d in res["merged_dependents"]]
    assert "src/pages/poll.tsx" in merged_paths
    assert len([p for p in merged_paths if p == "src/pages/poll.tsx"]) == 1

    # Check caused_by links on pages/poll.tsx
    page_rec = next(d for d in res["merged_dependents"] if d["path"] == "src/pages/poll.tsx")
    causes = [c["changed_file"] for c in page_rec["caused_by"]]
    assert "src/models/poll.ts" in causes
    assert "src/utils/api.ts" in causes

    # Suggested tests detected
    suggested_test_paths = [t["path"] for t in res["suggested_tests"]]
    assert "src/tests/poll.test.ts" in suggested_test_paths


@pytest.mark.asyncio
async def test_change_set_endpoint_authorized(client, auth_headers_a, db_session, test_user_a):
    """Test POST /repositories/{id}/change-set-impact returns structured response."""
    repo = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="endpoint-change-repo",
        status="indexed"
    )
    db_session.add(repo)
    await db_session.flush()

    f1 = File(
        repository_id=repo.id,
        path="src/calc.ts",
        language="TypeScript",
        size=100,
        content="export function add(a: number, b: number) { return a + b; }"
    )
    f2 = File(
        repository_id=repo.id,
        path="src/app.tsx",
        language="TypeScript",
        size=150,
        content="import { add } from './calc';\nconst val = add(1, 2);"
    )
    db_session.add_all([f1, f2])
    await db_session.commit()

    payload = {
        "changed_files": [
            {"path": "src/calc.ts", "change_type": "modified", "symbols": ["add"]}
        ],
        "max_depth": 2,
        "include_ai_explanation": False
    }

    res = await client.post(
        f"/repositories/{repo.id}/change-set-impact",
        headers=auth_headers_a,
        json=payload
    )

    assert res.status_code == 200
    data = res.json()
    assert data["summary"]["changed_files_count"] == 1
    assert data["summary"]["direct_dependents_count"] == 1
    assert data["merged_dependents"][0]["path"] == "src/app.tsx"
    assert data["risk_prioritization"]["risk_level"] in ("LOW", "MEDIUM", "HIGH", "CRITICAL")


@pytest.mark.asyncio
async def test_change_set_cross_user_forbidden(client, auth_headers_b, db_session, test_user_a):
    """User B cannot perform change set impact analysis on User A's repository."""
    repo = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="private-change-repo",
        status="indexed"
    )
    db_session.add(repo)
    await db_session.commit()

    payload = {
        "changed_files": [{"path": "src/foo.ts"}],
        "include_ai_explanation": False
    }

    res = await client.post(
        f"/repositories/{repo.id}/change-set-impact",
        headers=auth_headers_b,
        json=payload
    )
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_change_set_empty_input_rejected(client, auth_headers_a, db_session, test_user_a):
    """Empty change set input raises 400 Bad Request."""
    repo = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="empty-change-repo",
        status="indexed"
    )
    db_session.add(repo)
    await db_session.commit()

    res = await client.post(
        f"/repositories/{repo.id}/change-set-impact",
        headers=auth_headers_a,
        json={"diff_text": "", "include_ai_explanation": False}
    )
    assert res.status_code == 400


def test_ai_explanation_validation_detects_unrelated_symbols():
    """
    Validates that an AI explanation misattributing changes to an unchanged symbol
    (e.g., markFinalTime when only deletePoll was modified) is rejected.
    """
    changed_files = [{
        "path": "src/utils/api/server.ts",
        "change_type": "modified",
        "changed_symbols": ["deletePoll"],
        "is_public_api_modified": True
    }]
    merged_dependents = [{
        "path": "src/components/poll/DeletePoll.tsx",
        "relationship": "direct",
        "min_depth": 1,
        "caused_by": [{"changed_file": "src/utils/api/server.ts"}]
    }]
    all_repo_ast = {
        "src/utils/api/server.ts": {
            "exports": [
                {"name": "getPoll"},
                {"name": "createPoll"},
                {"name": "markFinalTime"},
                {"name": "deletePoll"}
            ]
        }
    }

    hallucinated_explanation = {
        "summary": "Modifications to the markFinalTime API function in src/utils/api/server.ts break the poll workflow.",
        "breaking_risks": [
          "Changes to markFinalTime will cause runtime invocation failures."
        ],
        "component_impacts": [
          {"component": "src/components/poll/DeletePoll.tsx", "risk": "Direct dependency"}
        ],
        "verification_checklist": [
          "Verify markFinalTime function signature."
        ]
    }

    is_valid, errors = validate_ai_explanation(
        explanation=hallucinated_explanation,
        changed_files=changed_files,
        merged_dependents=merged_dependents,
        all_repo_ast=all_repo_ast
    )

    assert is_valid is False
    assert any("markFinalTime" in e for e in errors)


def test_ai_explanation_validation_accepts_valid_aligned_explanation():
    """Validates that an explanation adhering to actual changed symbols and dependents is accepted."""
    changed_files = [{
        "path": "src/utils/api/server.ts",
        "change_type": "modified",
        "changed_symbols": ["deletePoll"],
        "is_public_api_modified": True
    }]
    merged_dependents = [{
        "path": "src/components/poll/DeletePoll.tsx",
        "relationship": "direct",
        "min_depth": 1,
        "caused_by": [{"changed_file": "src/utils/api/server.ts"}]
    }]
    all_repo_ast = {
        "src/utils/api/server.ts": {
            "exports": [
                {"name": "getPoll"},
                {"name": "createPoll"},
                {"name": "markFinalTime"},
                {"name": "deletePoll"}
            ]
        }
    }

    valid_explanation = {
        "summary": "Modifications to the deletePoll API in src/utils/api/server.ts impact poll deletion workflows.",
        "breaking_risks": [
          "Signature changes to deletePoll may cause runtime failure in DeletePoll component."
        ],
        "component_impacts": [
          {"component": "src/components/poll/DeletePoll.tsx", "risk": "Direct consumer of deletePoll"}
        ],
        "verification_checklist": [
          "Verify deletePoll contract in DeletePoll component."
        ]
    }

    is_valid, errors = validate_ai_explanation(
        explanation=valid_explanation,
        changed_files=changed_files,
        merged_dependents=merged_dependents,
        all_repo_ast=all_repo_ast
    )

    assert is_valid is True
    assert len(errors) == 0


def test_ai_explanation_validation_rejects_invented_components():
    """Validates that an explanation referencing components outside the blast radius is rejected."""
    changed_files = [{"path": "src/api.ts", "change_type": "modified", "changed_symbols": ["fetchUser"]}]
    merged_dependents = [{"path": "src/user_card.tsx", "min_depth": 1, "relationship": "direct", "caused_by": []}]

    invented_explanation = {
        "summary": "Modifications to fetchUser in src/api.ts impact user rendering.",
        "breaking_risks": ["Potential API break"],
        "component_impacts": [
            {"component": "src/billing/stripe_payment.ts", "risk": "Invented component not in repo"}
        ],
        "verification_checklist": ["Check stripe"]
    }

    is_valid, errors = validate_ai_explanation(
        explanation=invented_explanation,
        changed_files=changed_files,
        merged_dependents=merged_dependents
    )

    assert is_valid is False
    assert any("stripe_payment.ts" in e for e in errors)


def test_deterministic_change_set_id_stability_and_distinctness():
    """Tests that change_set_id is deterministic for identical inputs and distinct for different inputs."""
    repo_id = uuid.uuid4()
    cf1 = [{"path": "src/models/poll.ts", "change_type": "modified", "changed_symbols": ["Poll"], "diff_snippet": "foo"}]
    cf2 = [{"path": "src/models/poll.ts", "change_type": "modified", "changed_symbols": ["Poll"], "diff_snippet": "foo"}]
    cf3 = [{"path": "src/models/poll.ts", "change_type": "modified", "changed_symbols": ["Vote"], "diff_snippet": "foo"}]

    id1 = compute_change_set_id(repo_id, cf1, max_depth=3)
    id2 = compute_change_set_id(repo_id, cf2, max_depth=3)
    id3 = compute_change_set_id(repo_id, cf3, max_depth=3)
    id_depth4 = compute_change_set_id(repo_id, cf1, max_depth=4)

    assert id1 == id2  # Identical inputs produce identical ID
    assert id1 != id3  # Different symbols produce different ID
    assert id1 != id_depth4  # Different depth produces different ID
    assert id1.startswith("cs_")


def test_unresolved_dependencies_prevent_low_risk_classification():
    """Tests that incomplete analysis with unresolved dependencies cannot produce a reassuring LOW risk."""
    risk = calculate_risk_prioritization(
        changed_files=[{"path": "src/helper.ts", "change_type": "modified"}],
        direct_dependents_count=0,
        transitive_dependents_count=0,
        total_blast_radius=0,
        is_any_public_api_modified=False,
        entry_points_affected=[],
        suggested_tests=[],
        has_unresolved_dependencies=True  # Unresolved dynamic imports
    )

    assert risk["risk_level"] != "LOW"
    assert risk["risk_level"] == "MEDIUM"
    assert "Unresolved Dependency Uncertainty" in [f["factor"] for f in risk["factors"]]


def test_zero_impact_internal_change_classified_as_low_risk():
    """Tests that an isolated change with zero dependents and no public API modifications is classified as LOW."""
    risk = calculate_risk_prioritization(
        changed_files=[{"path": "src/internal_util.ts", "change_type": "modified"}],
        direct_dependents_count=0,
        transitive_dependents_count=0,
        total_blast_radius=0,
        is_any_public_api_modified=False,
        entry_points_affected=[],
        suggested_tests=[],
        has_unresolved_dependencies=False
    )

    assert risk["risk_level"] == "LOW"
    assert risk["score"] <= 20


def test_fallback_static_explanation_preserves_static_findings():
    """Tests that generate_fallback_static_explanation produces complete grounded output."""
    cf = [{"path": "src/models/poll.ts", "change_type": "modified", "changed_symbols": ["Poll"], "is_public_api_modified": True}]
    md = [{
        "path": "src/components/poll/DeletePoll.tsx",
        "min_depth": 1,
        "relationship": "direct",
        "caused_by": [{"changed_file": "src/models/poll.ts"}]
    }]
    risk_info = {"risk_level": "HIGH", "score": 60, "explanation": "High risk"}
    suggested_tests = [{"path": "tests/poll.test.ts"}]

    fallback = generate_fallback_static_explanation(
        change_set_id="cs_test123",
        changed_files=cf,
        merged_dependents=md,
        risk_info=risk_info,
        suggested_tests=suggested_tests,
        validation_status="fallback_gemini_unavailable"
    )

    assert fallback["change_set_id"] == "cs_test123"
    assert fallback["is_fallback"] is True
    assert fallback["validation_status"] == "fallback_gemini_unavailable"
    assert len(fallback["breaking_risks"]) > 0
    assert fallback["component_impacts"][0]["component"] == "src/components/poll/DeletePoll.tsx"
    assert "poll.test.ts" in fallback["verification_checklist"][0]


def test_risk_factor_arithmetic_always_equals_final_score():
    """
    Tests that the sum of factor points always mathematically equals final_score.
    Validates normal range [0, 100], capping of scores > 100, flooring of scores < 0, and zero.
    """
    # 1. Normal Range: e.g. 2 direct (+10), 1 transitive (+5), public API (+25), entry points (+20), test gap (+15), unresolved (+10) = 85
    risk_normal = calculate_risk_prioritization(
        changed_files=[{"path": "src/api.ts", "change_type": "modified"}],
        direct_dependents_count=2,
        transitive_dependents_count=1,
        total_blast_radius=3,
        is_any_public_api_modified=True,
        entry_points_affected=["pages/index.tsx"],
        suggested_tests=[],
        has_unresolved_dependencies=True
    )
    factor_sum_normal = sum(f["points"] for f in risk_normal["factors"])
    assert factor_sum_normal == risk_normal["score"] == 85
    assert risk_normal["raw_score"] == 85
    assert risk_normal["risk_level"] == "CRITICAL"

    # 2. Score Capped at 100: Raw score = 40 + 20 + 25 + 20 + 15 + 10 = 130
    risk_capped = calculate_risk_prioritization(
        changed_files=[{"path": "src/core.ts", "change_type": "modified"}],
        direct_dependents_count=10,        # +40
        transitive_dependents_count=5,     # +20
        total_blast_radius=15,
        is_any_public_api_modified=True,   # +25
        entry_points_affected=["pages/api/a.ts", "pages/api/b.ts"], # +20
        suggested_tests=[],                # +15 (gap)
        has_unresolved_dependencies=True   # +10
    )
    factor_sum_capped = sum(f["points"] for f in risk_capped["factors"])
    assert risk_capped["raw_score"] == 130
    assert risk_capped["score"] == 100
    assert factor_sum_capped == 100
    # Must have explicit Scale Boundary factor
    boundary_factor = next((f for f in risk_capped["factors"] if "Scale Boundary" in f["factor"]), None)
    assert boundary_factor is not None
    assert boundary_factor["points"] == -30

    # 3. Score Floored at 0: e.g. 0 direct, 0 transitive, test bonus (-10) -> raw_score = -10
    risk_floored = calculate_risk_prioritization(
        changed_files=[{"path": "src/util.ts", "change_type": "modified"}],
        direct_dependents_count=0,
        transitive_dependents_count=0,
        total_blast_radius=1,
        is_any_public_api_modified=False,
        entry_points_affected=[],
        suggested_tests=[{"path": "tests/util.test.ts"}], # -10
        has_unresolved_dependencies=False
    )
    factor_sum_floored = sum(f["points"] for f in risk_floored["factors"])
    assert risk_floored["raw_score"] == -10
    assert risk_floored["score"] == 0
    assert factor_sum_floored == 0
    floor_factor = next((f for f in risk_floored["factors"] if "Scale Boundary" in f["factor"]), None)
    assert floor_factor is not None
    assert floor_factor["points"] == 10

    # 4. Zero Impact: raw_score = 0
    risk_zero = calculate_risk_prioritization(
        changed_files=[{"path": "src/local.ts", "change_type": "modified"}],
        direct_dependents_count=0,
        transitive_dependents_count=0,
        total_blast_radius=0,
        is_any_public_api_modified=False,
        entry_points_affected=[],
        suggested_tests=[],
        has_unresolved_dependencies=False
    )
    assert risk_zero["raw_score"] == 0
    assert risk_zero["score"] == 0
    assert sum(f["points"] for f in risk_zero["factors"]) == 0
    assert risk_zero["risk_level"] == "LOW"


def test_score_boundaries_and_classification_thresholds():
    """Validates classification thresholds across score ranges."""
    # Score 70 -> CRITICAL
    r70 = calculate_risk_prioritization([], 8, 2, 10, False, [], [{"path": "t.ts"}], False) # 40 + 10 - 10 = 40 (HIGH)
    r_crit = calculate_risk_prioritization([], 8, 4, 12, True, ["pages/a.ts"], [], False) # 40 + 20 + 25 + 20 + 15 = 120 -> 100 (CRITICAL)
    assert r_crit["risk_level"] == "CRITICAL"
    assert r_crit["score"] >= 70

    # Score in [45, 69] -> HIGH
    r_high = calculate_risk_prioritization([], 3, 2, 5, True, [], [{"path": "t.ts"}], False) # 25 + 10 + 25 - 10 = 50 (HIGH)
    assert r_high["risk_level"] == "HIGH"
    assert 45 <= r_high["score"] < 70

    # Score in [25, 44] -> MEDIUM
    r_med = calculate_risk_prioritization([], 1, 0, 1, False, ["pages/home.tsx"], [], False) # 10 + 20 + 15 = 45 -> HIGH, let's test 10 + 20 - 10 = 20 + public_api -> MEDIUM
    r_med2 = calculate_risk_prioritization([], 1, 0, 1, True, [], [{"path": "t.ts"}], False) # 10 + 25 - 10 = 25 (MEDIUM)
    assert r_med2["risk_level"] == "MEDIUM"
    assert 25 <= r_med2["score"] < 45


@pytest.mark.asyncio
async def test_node_reachable_through_both_direct_and_transitive_paths(db_session, test_user_a):
    """
    Test scenario where a node (File C) is directly imported by Changed File A,
    and also transitively reached from Changed File B -> File Y -> File C.
    Asserts:
    - File C appears EXACTLY ONCE in merged_dependents.
    - min_depth == 1 (direct path dominates).
    - relationship == 'direct'.
    - dependency_path is length 2 (1 hop).
    - caused_by contains both causes with correct depths.
    """
    repo = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="multi-path-repo",
        status="indexed"
    )
    db_session.add(repo)
    await db_session.flush()

    # Changed File A: src/models/poll.ts
    f_a = File(
        repository_id=repo.id,
        path="src/models/poll.ts",
        language="TypeScript",
        size=150,
        content="export interface Poll { id: string; title: string; }"
    )
    # Changed File B: src/utils/api.ts
    f_b = File(
        repository_id=repo.id,
        path="src/utils/api.ts",
        language="TypeScript",
        size=150,
        content="export function fetchPoll(): string { return 'ok'; }"
    )
    # Intermediate File Y: src/helpers/poll_helper.ts (imports fetchPoll from B)
    f_y = File(
        repository_id=repo.id,
        path="src/helpers/poll_helper.ts",
        language="TypeScript",
        size=200,
        content="import { fetchPoll } from '../utils/api';\nexport function getFormattedPoll() { return fetchPoll(); }"
    )
    # Target File C: src/components/card.tsx (imports Poll directly from A, and getFormattedPoll from Y)
    f_c = File(
        repository_id=repo.id,
        path="src/components/card.tsx",
        language="TypeScript",
        size=250,
        content="import { Poll } from '../models/poll';\nimport { getFormattedPoll } from '../helpers/poll_helper';\nexport const Card = () => null;"
    )

    db_session.add_all([f_a, f_b, f_y, f_c])
    await db_session.commit()

    diff = """diff --git a/src/models/poll.ts b/src/models/poll.ts
--- a/src/models/poll.ts
+++ b/src/models/poll.ts
@@ -1,2 +1,3 @@
 export interface Poll { id: string; title: string;
+  archived?: boolean;
 }
diff --git a/src/utils/api.ts b/src/utils/api.ts
--- a/src/utils/api.ts
+++ b/src/utils/api.ts
@@ -1,2 +1,3 @@
-export function fetchPoll(): string { return 'ok'; }
+export function fetchPoll(secret?: string): string { return 'ok'; }
"""

    res = await analyze_change_set(
        db=db_session,
        repo_id=repo.id,
        user_id=test_user_a.id,
        diff_text=diff,
        max_depth=3,
        include_ai_explanation=False
    )

    merged = res["merged_dependents"]
    c_records = [d for d in merged if d["path"] == "src/components/card.tsx"]
    assert len(c_records) == 1, "File C must appear exactly once in merged_dependents"

    card = c_records[0]
    assert card["min_depth"] == 1, "Direct import depth (1) must dominate transitive depth (2)"
    assert card["relationship"] == "direct"
    assert card["dependency_path"] == ["src/models/poll.ts", "src/components/card.tsx"]
    assert len(card["dependency_path"]) - 1 == card["min_depth"]

    # Verify both causal records are preserved
    causes = card["caused_by"]
    assert len(causes) >= 2
    cause_files = [c["changed_file"] for c in causes]
    assert "src/models/poll.ts" in cause_files
    assert "src/utils/api.ts" in cause_files


@pytest.mark.asyncio
async def test_changed_files_that_import_one_another(db_session, test_user_a):
    """
    Test scenario where Changed File B directly imports Changed File A.
    Asserts:
    - Neither Changed File A nor Changed File B appears in merged_dependents.
    - Changed File B records 'imports_from_changed_files': ['src/models/poll.ts'].
    - Downstream File C that imports B is in merged_dependents and records causality.
    """
    repo = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="inter-changed-repo",
        status="indexed"
    )
    db_session.add(repo)
    await db_session.flush()

    # Changed File A: src/models/poll.ts
    f_a = File(
        repository_id=repo.id,
        path="src/models/poll.ts",
        language="TypeScript",
        size=150,
        content="export interface Poll { id: string; }"
    )
    # Changed File B: src/utils/server.ts (imports Poll from A!)
    f_b = File(
        repository_id=repo.id,
        path="src/utils/server.ts",
        language="TypeScript",
        size=200,
        content="import { Poll } from '../models/poll';\nexport function deletePoll(id: string): void {}"
    )
    # Downstream File C: src/components/del.tsx (imports deletePoll from B)
    f_c = File(
        repository_id=repo.id,
        path="src/components/del.tsx",
        language="TypeScript",
        size=180,
        content="import { deletePoll } from '../utils/server';\nexport const DelBtn = () => null;"
    )

    db_session.add_all([f_a, f_b, f_c])
    await db_session.commit()

    diff = """diff --git a/src/models/poll.ts b/src/models/poll.ts
--- a/src/models/poll.ts
+++ b/src/models/poll.ts
@@ -1,2 +1,3 @@
 export interface Poll { id: string;
+  archived?: boolean;
 }
diff --git a/src/utils/server.ts b/src/utils/server.ts
--- a/src/utils/server.ts
+++ b/src/utils/server.ts
@@ -1,3 +1,4 @@
 import { Poll } from '../models/poll';
-export function deletePoll(id: string): void {}
+export function deletePoll(id: string, force?: boolean): void {}
"""

    res = await analyze_change_set(
        db=db_session,
        repo_id=repo.id,
        user_id=test_user_a.id,
        diff_text=diff,
        max_depth=3,
        include_ai_explanation=False
    )

    # 1. Changed files verification
    changed_paths = [cf["path"] for cf in res["changed_files"]]
    assert "src/models/poll.ts" in changed_paths
    assert "src/utils/server.ts" in changed_paths

    # 2. Inter-changed-file imports tracking
    server_cf = next(cf for cf in res["changed_files"] if cf["path"] == "src/utils/server.ts")
    assert "src/models/poll.ts" in server_cf.get("imports_from_changed_files", [])

    # 3. Neither changed file is in merged_dependents
    merged_paths = [d["path"] for d in res["merged_dependents"]]
    assert "src/models/poll.ts" not in merged_paths
    assert "src/utils/server.ts" not in merged_paths

    # 4. Downstream file C is in merged_dependents
    assert "src/components/del.tsx" in merged_paths
    del_dep = next(d for d in res["merged_dependents"] if d["path"] == "src/components/del.tsx")
    assert del_dep["relationship"] == "direct"
    assert del_dep["min_depth"] == 1
    assert len(del_dep["dependency_path"]) - 1 == del_dep["min_depth"]


