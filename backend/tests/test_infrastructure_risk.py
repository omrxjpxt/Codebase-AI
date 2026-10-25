import uuid
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.repository import Repository
from app.models.file import File
from app.services.change_set_service import (
    calculate_risk_prioritization,
    classify_changed_file,
    generate_verification_recommendations,
    analyze_change_set,
    parse_unified_diff,
    CATEGORY_CONTAINER_INFRA,
    CATEGORY_CI_WORKFLOW,
    CATEGORY_CONFIG_TEMPLATE,
    CATEGORY_DEPLOYMENT_SCRIPT,
    CATEGORY_PACKAGE_DEPENDENCY,
    CATEGORY_COMPILER_BUILD_CONFIG,
    CATEGORY_API_ROUTE,
    CATEGORY_SHARED_TYPE,
    CATEGORY_APPLICATION_CODE,
    CATEGORY_STYLESHEET_ASSET,
    CATEGORY_DOCUMENTATION,
    CATEGORY_UNKNOWN,
)


# ---------------------------------------------------------------------------
# Fixture: Exact Unified Diff from PR #219
# ---------------------------------------------------------------------------
PR_219_DIFF = """diff --git a/.dockerignore b/.dockerignore
new file mode 100644
index 0000000..9dfa192
--- /dev/null
+++ b/.dockerignore
@@ -0,0 +1,5 @@
+node_modules
+.next
+.git
+.env*.local
+Dockerfile
diff --git a/.env.example b/.env.example
index d28b26f..74959db 100644
--- a/.env.example
+++ b/.env.example
@@ -1,2 +1,3 @@
 NEXT_PUBLIC_SITE_URL=http://localhost:3000
+NEXT_MONGODB_URI=mongodb://localhost:27017/samay
diff --git a/.github/workflows/linter.yml b/.github/workflows/linter.yml
index a15c4d3..b057c79 100644
--- a/.github/workflows/linter.yml
+++ b/.github/workflows/linter.yml
@@ -12,3 +12,3 @@ jobs:
       - name: Install dependencies
-        run: npm ci
+        run: npm ci --omit=dev
       - name: Run linter
diff --git a/Dockerfile b/Dockerfile
index 45f7be8..bb45a70 100644
--- a/Dockerfile
+++ b/Dockerfile
@@ -1,5 +1,6 @@
-FROM node:20-alpine AS base
+FROM node:22-alpine AS base
 WORKDIR /app
+EXPOSE 3000
 CMD ["node", "server.js"]
diff --git a/compose.yaml b/compose.yaml
new file mode 100644
index 0000000..575ee8b
--- /dev/null
+++ b/compose.yaml
@@ -0,0 +1,12 @@
+services:
+  web:
+    build: .
+    ports:
+      - "3000:3000"
+    depends_on:
+      db:
+        condition: service_healthy
+  db:
+    image: mongo:latest
+    healthcheck:
+      test: ["CMD", "mongosh", "--eval", "db.adminCommand('ping')"]
diff --git a/pages/api/ping.ts b/pages/api/ping.ts
new file mode 100644
index 0000000..343b9bb
--- /dev/null
+++ b/pages/api/ping.ts
@@ -0,0 +1,4 @@
+import type { NextApiRequest, NextApiResponse } from 'next';
+export default function handler(req: NextApiRequest, res: NextApiResponse) {
+  res.status(200).json({ status: 'ok', timestamp: Date.now() });
+}
diff --git a/public/favicon.svg b/public/favicon.svg
new file mode 100644
index 0000000..004ca37
--- /dev/null
+++ b/public/favicon.svg
@@ -0,0 +1,3 @@
+<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
+  <circle cx="50" cy="50" r="40" fill="#6366f1"/>
+</svg>
diff --git a/quickstart.sh b/quickstart.sh
new file mode 100755
index 0000000..c50549c
--- /dev/null
+++ b/quickstart.sh
@@ -0,0 +1,6 @@
+#!/usr/bin/env bash
+set -euo pipefail
+echo "Bootstrapping environment..."
+docker compose up -d
+exit 0
+"""


# ---------------------------------------------------------------------------
# 1. Deterministic File Classification Tests
# ---------------------------------------------------------------------------

def test_file_classification_container_infrastructure():
    df_cls = classify_changed_file("Dockerfile", None, "FROM node:22-alpine\nEXPOSE 3000\nENTRYPOINT [\"node\"]")
    assert df_cls["category"] == CATEGORY_CONTAINER_INFRA
    assert any("Node:22-alpine" in e or "node:22-alpine" in e.lower() for e in df_cls["evidence_details"])
    assert any("3000" in e for e in df_cls["evidence_details"])

    compose_cls = classify_changed_file("compose.yaml", None, "services:\n  web:\n    ports:\n      - '3000:3000'\n    healthcheck:\n      test: ping")
    assert compose_cls["category"] == CATEGORY_CONTAINER_INFRA
    assert any("health check" in e.lower() for e in compose_cls["evidence_details"])

    dockerignore_cls = classify_changed_file(".dockerignore", None, "node_modules\n.git")
    assert dockerignore_cls["category"] == CATEGORY_CONTAINER_INFRA


def test_file_classification_ci_workflow():
    ci_cls = classify_changed_file(".github/workflows/deploy.yml", None, "name: Deploy\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest")
    assert ci_cls["category"] == CATEGORY_CI_WORKFLOW
    assert ci_cls["category_label"] == "CI / Build Workflow"
    assert len(ci_cls["recommended_validations"]) > 0


def test_file_classification_config_and_scripts():
    env_cls = classify_changed_file(".env.example", None, "NEXT_MONGODB_URI=mongodb://localhost:27017")
    assert env_cls["category"] == CATEGORY_CONFIG_TEMPLATE
    assert any("NEXT_MONGODB_URI" in e for e in env_cls["evidence_details"])

    sh_cls = classify_changed_file("scripts/deploy.sh", None, "#!/usr/bin/env bash\necho deploy")
    assert sh_cls["category"] == CATEGORY_DEPLOYMENT_SCRIPT


def test_file_classification_routes_and_assets():
    api_cls = classify_changed_file("pages/api/v1/users.ts", None, "export default function handler() {}")
    assert api_cls["category"] == CATEGORY_API_ROUTE

    asset_cls = classify_changed_file("public/logo.svg", None, "<svg></svg>")
    assert asset_cls["category"] == CATEGORY_STYLESHEET_ASSET

    doc_cls = classify_changed_file("README.md", None, "# Documentation")
    assert doc_cls["category"] == CATEGORY_DOCUMENTATION


# ---------------------------------------------------------------------------
# 2. Risk Scoring Separation: Infrastructure-Only Changes (No AST Dependents)
# ---------------------------------------------------------------------------

def test_infrastructure_only_changes_not_zero_risk():
    """
    CRITICAL INVARIANT: Changes modifying Docker, Compose, and CI with 0 AST dependents
    must NOT collapse to 0/100 LOW risk.
    """
    infra_files = [
        {
            "path": "Dockerfile",
            "category": CATEGORY_CONTAINER_INFRA,
            "change_type": "modified",
            "operational_risks": ["Base image upgraded to node:22-alpine", "Exposes port 3000"]
        },
        {
            "path": "compose.yaml",
            "category": CATEGORY_CONTAINER_INFRA,
            "change_type": "added",
            "operational_risks": ["Defines service health check dependencies"]
        },
        {
            "path": ".github/workflows/ci.yml",
            "category": CATEGORY_CI_WORKFLOW,
            "change_type": "modified",
            "operational_risks": ["Workflow runner altered"]
        }
    ]

    # Statically: 0 AST dependents, 0 code contracts modified
    risk = calculate_risk_prioritization(
        changed_files=infra_files,
        direct_dependents_count=0,
        transitive_dependents_count=0,
        total_blast_radius=0,
        is_any_public_api_modified=False,
        entry_points_affected=[],
        suggested_tests=[],
        has_unresolved_dependencies=False
    )

    # Code impact is legitimately low
    assert risk["code_impact_score"] == 0
    assert risk["code_impact_level"] == "LOW"

    # Operational risk is non-zero and significant (+20 container, +15 CI)
    assert risk["operational_risk_score"] == 35
    assert risk["operational_risk_level"] in ("MEDIUM", "HIGH")

    # Overall score reflects operational risk
    assert risk["score"] == 35
    assert risk["risk_level"] == "MEDIUM"

    # Arithmetic reconciliation
    assert sum(f["points"] for f in risk["factors"]) == risk["score"]
    assert risk["raw_score"] == risk["score"]


# ---------------------------------------------------------------------------
# 3. Code-Only vs Mixed Change Sets
# ---------------------------------------------------------------------------

def test_code_only_change_with_large_dependency_graph():
    code_files = [
        {
            "path": "src/models/user.ts",
            "category": CATEGORY_SHARED_TYPE,
            "change_type": "modified",
            "operational_risks": []
        }
    ]

    # 4 direct dependents, 6 transitive dependents, public API modified, 1 entry point, 1 suggested test
    risk = calculate_risk_prioritization(
        changed_files=code_files,
        direct_dependents_count=4,
        transitive_dependents_count=6,
        total_blast_radius=10,
        is_any_public_api_modified=True,
        entry_points_affected=["pages/profile.tsx"],
        suggested_tests=[{"path": "tests/user.test.ts"}],
        has_unresolved_dependencies=False
    )

    # Code impact is high (+25 direct, +20 transitive, +25 contract, +20 entrypoint, -10 test = 80)
    assert risk["code_impact_score"] == 80
    assert risk["code_impact_level"] == "CRITICAL"

    # Operational risk is 0
    assert risk["operational_risk_score"] == 0
    assert risk["operational_risk_level"] == "LOW"

    # Overall score is 80
    assert risk["score"] == 80
    assert risk["risk_level"] == "CRITICAL"
    assert sum(f["points"] for f in risk["factors"]) == risk["score"]


def test_mixed_code_and_infrastructure_change_set():
    mixed_files = [
        {
            "path": "src/models/poll.ts",
            "category": CATEGORY_SHARED_TYPE,
            "change_type": "modified",
            "operational_risks": []
        },
        {
            "path": "Dockerfile",
            "category": CATEGORY_CONTAINER_INFRA,
            "change_type": "modified",
            "operational_risks": ["Exposes port 8080"]
        }
    ]

    risk = calculate_risk_prioritization(
        changed_files=mixed_files,
        direct_dependents_count=2,
        transitive_dependents_count=1,
        total_blast_radius=3,
        is_any_public_api_modified=True,
        entry_points_affected=[],
        suggested_tests=[],
        has_unresolved_dependencies=False
    )

    # Code factors: direct (+10), transitive (+5), contract (+25), test coverage gap (+15) = 55
    # Ops factors: container (+20) = 20
    # Raw sum: 75
    assert risk["code_impact_score"] == 55
    assert risk["operational_risk_score"] == 20
    assert risk["score"] == 75
    assert risk["risk_level"] == "CRITICAL"
    assert sum(f["points"] for f in risk["factors"]) == risk["score"]


def test_zero_change_or_documentation_only():
    doc_files = [
        {
            "path": "README.md",
            "category": CATEGORY_DOCUMENTATION,
            "change_type": "modified",
            "operational_risks": []
        }
    ]

    risk = calculate_risk_prioritization(
        changed_files=doc_files,
        direct_dependents_count=0,
        transitive_dependents_count=0,
        total_blast_radius=0,
        is_any_public_api_modified=False,
        entry_points_affected=[],
        suggested_tests=[],
        has_unresolved_dependencies=False
    )

    assert risk["code_impact_score"] == 0
    assert risk["operational_risk_score"] == 0
    assert risk["score"] == 0
    assert risk["risk_level"] == "LOW"
    assert sum(f["points"] for f in risk["factors"]) == 0


# ---------------------------------------------------------------------------
# 4. Strict Score Arithmetic Invariant & Boundary Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("direct,transitive,contract,entrypoints,tests,unres,infra_cats", [
    (0, 0, False, [], [], False, []),
    (1, 0, False, [], [], False, []),
    (3, 2, True, ["pages/a.tsx"], [{"path": "t.test.ts"}], False, [CATEGORY_CONTAINER_INFRA]),
    (8, 12, True, ["pages/a.tsx", "pages/b.tsx"], [], True, [CATEGORY_CONTAINER_INFRA, CATEGORY_CI_WORKFLOW, CATEGORY_DEPLOYMENT_SCRIPT]),
    (0, 0, False, [], [], False, [CATEGORY_CONTAINER_INFRA, CATEGORY_CI_WORKFLOW, CATEGORY_DEPLOYMENT_SCRIPT, CATEGORY_CONFIG_TEMPLATE, CATEGORY_PACKAGE_DEPENDENCY]),
])
def test_score_arithmetic_invariant(direct, transitive, contract, entrypoints, tests, unres, infra_cats):
    """
    CRITICAL ARITHMETIC INVARIANT:
    For EVERY possible combination, sum(factor['points']) MUST EXACTLY EQUAL score.
    """
    files = [{"path": f"file_{i}", "category": cat, "change_type": "modified", "operational_risks": []} for i, cat in enumerate(infra_cats)]
    risk = calculate_risk_prioritization(
        changed_files=files,
        direct_dependents_count=direct,
        transitive_dependents_count=transitive,
        total_blast_radius=direct + transitive,
        is_any_public_api_modified=contract,
        entry_points_affected=entrypoints,
        suggested_tests=tests,
        has_unresolved_dependencies=unres
    )

    factor_sum = sum(f["points"] for f in risk["factors"])
    assert factor_sum == risk["score"], f"Sum {factor_sum} != displayed score {risk['score']}"
    assert 0 <= risk["score"] <= 100, f"Score {risk['score']} outside [0, 100]"

    # Verify risk level thresholds
    if risk["score"] >= 70:
        assert risk["risk_level"] == "CRITICAL"
    elif risk["score"] >= 45:
        assert risk["risk_level"] == "HIGH"
    elif risk["score"] >= 25:
        assert risk["risk_level"] == "MEDIUM"
    else:
        assert risk["risk_level"] == "LOW"


# ---------------------------------------------------------------------------
# 5. Verification Recommendations & Safety Policy Tests
# ---------------------------------------------------------------------------

def test_verification_recommendations_generation_and_policy():
    files = [
        {"path": "Dockerfile", "category": CATEGORY_CONTAINER_INFRA, "change_type": "modified"},
        {"path": "compose.yaml", "category": CATEGORY_CONTAINER_INFRA, "change_type": "modified"},
        {"path": ".github/workflows/ci.yml", "category": CATEGORY_CI_WORKFLOW, "change_type": "modified"},
        {"path": ".env.example", "category": CATEGORY_CONFIG_TEMPLATE, "change_type": "modified"},
        {"path": "scripts/setup.sh", "category": CATEGORY_DEPLOYMENT_SCRIPT, "change_type": "added"},
    ]

    recs = generate_verification_recommendations(files, {}, [])
    assert len(recs) >= 5

    # All recommendations MUST be marked as suggested/recommended, NEVER executed
    for rec in recs:
        assert rec["status"] == "recommended_not_executed"
        assert "Analysis-only" in rec.get("execution_notes", "")
        assert len(rec["target_files"]) > 0

    cats = [r["category"] for r in recs]
    assert "container" in cats
    assert "compose" in cats
    assert "ci_workflow" in cats
    assert "configuration" in cats
    assert "deployment_script" in cats


# ---------------------------------------------------------------------------
# 6. Evaluation of Real PR #219 Diff
# ---------------------------------------------------------------------------

def test_pr_219_diff_evaluation():
    parsed_files = parse_unified_diff(PR_219_DIFF)
    assert len(parsed_files) == 8

    classified_files = []
    for pf in parsed_files:
        cls = classify_changed_file(pf["path"], pf, None)
        cf_dict = {
            "path": pf["path"],
            "change_type": pf["change_type"],
            "category": cls["category"],
            "category_label": cls["category_label"],
            "classification_reason": cls["classification_reason"],
            "evidence_details": cls["evidence_details"],
            "operational_risks": cls["operational_risks"],
            "recommended_validations": cls["recommended_validations"],
            "diff_snippet": pf.get("diff_snippet")
        }
        classified_files.append(cf_dict)

    # In PR #219, AST code dependents count is 0
    risk = calculate_risk_prioritization(
        changed_files=classified_files,
        direct_dependents_count=0,
        transitive_dependents_count=0,
        total_blast_radius=0,
        is_any_public_api_modified=False,
        entry_points_affected=["pages/api/ping.ts"],  # newly added API route is an entry point
        suggested_tests=[],
        has_unresolved_dependencies=False
    )

    # Code Impact is LOW (0/100)
    assert risk["code_impact_score"] == 0
    assert risk["code_impact_level"] == "LOW"

    # Operational Risk is CRITICAL (75/100)
    # Container (+20) + CI (+15) + Shell script (+15) + Config template (+10) + Unbacked API route (+15) = 75
    assert risk["operational_risk_score"] == 75
    assert risk["operational_risk_level"] == "CRITICAL"

    # Overall score matches operational risk
    assert risk["score"] == 75
    assert risk["risk_level"] == "CRITICAL"
    assert sum(f["points"] for f in risk["factors"]) == 75

    # Verification recommendations
    recs = generate_verification_recommendations(classified_files, risk, [])
    rec_cats = [r["category"] for r in recs]
    assert "container" in rec_cats
    assert "compose" in rec_cats
    assert "ci_workflow" in rec_cats
    assert "configuration" in rec_cats
    assert "deployment_script" in rec_cats
    assert "api_endpoint" in rec_cats


# ---------------------------------------------------------------------------
# 7. End-to-End Async Change Set Analysis & Authorization Isolation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_e2e_change_set_analysis_with_infrastructure_diff(db_session, test_user_a, test_user_b):
    repo = Repository(
        id=uuid.uuid4(),
        user_id=test_user_a.id,
        name="infra-aware-repo",
        status="indexed"
    )
    f = File(
        repository_id=repo.id,
        path="pages/index.tsx",
        language="TypeScript",
        size=100,
        content="export default function Home() { return <div>Home</div>; }"
    )
    db_session.add_all([repo, f])
    await db_session.commit()

    res = await analyze_change_set(
        db=db_session,
        repo_id=repo.id,
        user_id=test_user_a.id,
        diff_text=PR_219_DIFF,
        max_depth=3,
        include_ai_explanation=False
    )

    # Asserts on response structure
    assert res["summary"]["changed_files_count"] == 8
    assert res["summary"]["total_blast_radius"] == 0  # No downstream code dependents
    assert res["risk_prioritization"]["score"] == 75
    assert res["risk_prioritization"]["risk_level"] == "CRITICAL"
    assert res["risk_prioritization"]["code_impact_score"] == 0
    assert res["risk_prioritization"]["operational_risk_score"] == 75
    assert len(res["verification_recommendations"]) >= 6
    assert res["executed_checks"] == []
    assert res["checks_execution_policy"] == "analysis_only_untrusted_execution_blocked"

    # Cross-user authorization check: User B cannot access User A's repository
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc_info:
        await analyze_change_set(
            db=db_session,
            repo_id=repo.id,
            user_id=test_user_b.id,
            diff_text=PR_219_DIFF,
            max_depth=3,
            include_ai_explanation=False
        )
    assert exc_info.value.status_code == 404
