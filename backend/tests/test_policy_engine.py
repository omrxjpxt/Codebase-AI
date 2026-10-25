import uuid
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select

from app.main import app
from app.models.repository import Repository
from app.models.file import File
from app.models.policy import RepositoryPolicy
from app.schemas.policy import (
    PolicyRuleType,
    PolicySeverity,
    PolicyOutcome,
    STARTER_POLICY_TEMPLATES,
)
from app.services.policy_service import (
    evaluate_single_policy,
    evaluate_policies_against_analysis,
)
from tests.test_infrastructure_risk import PR_219_DIFF
from tests.conftest import TestSessionLocal


# ---------------------------------------------------------------------------
# 1. Deterministic Rule Type Unit Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("obs_score,threshold,expected_outcome", [
    (44, 45, PolicyOutcome.PASSED),
    (45, 45, PolicyOutcome.TRIGGERED),
    (46, 45, PolicyOutcome.TRIGGERED),
    (0, 45, PolicyOutcome.PASSED),
    (100, 45, PolicyOutcome.TRIGGERED),
])
def test_operational_risk_threshold_boundary(obs_score, threshold, expected_outcome):
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Ops Risk Rule",
        rule_type=PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        severity="high",
        is_enabled=True,
        parameters={"threshold": threshold}
    )
    analysis = {
        "risk_prioritization": {
            "operational_risk_score": obs_score,
            "factors": [{"factor": "Container Modified", "points": obs_score, "dimension": "operational", "reason": "Docker updated"}]
        }
    }
    res = evaluate_single_policy(policy, analysis)
    assert res.outcome == expected_outcome
    assert res.observed_value == obs_score


@pytest.mark.parametrize("obs_score,threshold,expected_outcome", [
    (69, 70, PolicyOutcome.PASSED),
    (70, 70, PolicyOutcome.TRIGGERED),
    (71, 70, PolicyOutcome.TRIGGERED),
    (0, 70, PolicyOutcome.PASSED),
])
def test_code_impact_threshold_boundary(obs_score, threshold, expected_outcome):
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Code Impact Rule",
        rule_type=PolicyRuleType.CODE_IMPACT_THRESHOLD.value,
        severity="critical",
        is_enabled=True,
        parameters={"threshold": threshold}
    )
    analysis = {
        "risk_prioritization": {
            "code_impact_score": obs_score,
            "factors": [{"factor": "Direct Blast Radius", "points": obs_score, "dimension": "code", "reason": "Many files"}]
        }
    }
    res = evaluate_single_policy(policy, analysis)
    assert res.outcome == expected_outcome
    assert res.observed_value == obs_score


def test_missing_risk_fields_yield_unevaluable_never_assumed_zero():
    """
    CRITICAL INVARIANT: Missing risk fields must produce UNEVALUABLE,
    never assume 0 points or silently pass.
    """
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Ops Risk Rule",
        rule_type=PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        severity="high",
        is_enabled=True,
        parameters={"threshold": 45}
    )
    # Empty analysis with no risk_prioritization
    res_empty = evaluate_single_policy(policy, {})
    assert res_empty.outcome == PolicyOutcome.UNEVALUABLE
    assert "missing" in res_empty.explanation.lower()

    # risk_prioritization exists but operational_risk_score is None
    res_none = evaluate_single_policy(policy, {"risk_prioritization": {"operational_risk_score": None}})
    assert res_none.outcome == PolicyOutcome.UNEVALUABLE


def test_disabled_policy_never_triggers():
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Disabled Rule",
        rule_type=PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        severity="critical",
        is_enabled=False,
        parameters={"threshold": 10}
    )
    analysis = {"risk_prioritization": {"operational_risk_score": 90}}
    res = evaluate_single_policy(policy, analysis)
    assert res.outcome == PolicyOutcome.DISABLED
    assert res.is_enabled is False
    assert "disabled" in res.explanation.lower()


def test_infrastructure_file_changed_rule():
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Infra Gate",
        rule_type=PolicyRuleType.INFRASTRUCTURE_FILE_CHANGED.value,
        severity="high",
        is_enabled=True,
        parameters={"categories": ["container_infrastructure", "ci_workflow"]}
    )

    # Triggered case: contains Dockerfile
    analysis_triggered = {
        "changed_files": [
            {"path": "Dockerfile", "category": "container_infrastructure", "category_label": "Container Infrastructure", "classification_reason": "Build def"}
        ]
    }
    res_trig = evaluate_single_policy(policy, analysis_triggered)
    assert res_trig.outcome == PolicyOutcome.TRIGGERED
    assert len(res_trig.actual_evidence) == 1

    # Passed case: only app code
    analysis_passed = {
        "changed_files": [
            {"path": "src/utils.ts", "category": "application_code", "category_label": "Application Code"}
        ]
    }
    res_pass = evaluate_single_policy(policy, analysis_passed)
    assert res_pass.outcome == PolicyOutcome.PASSED


def test_exported_contract_modified_rule():
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Contract Gate",
        rule_type=PolicyRuleType.EXPORTED_CONTRACT_MODIFIED.value,
        severity="medium",
        is_enabled=True,
        parameters={}
    )

    # Triggered: public API modified
    analysis_trig = {
        "changed_files": [
            {"path": "src/models/poll.ts", "category": "shared_type_contract", "is_public_api_modified": True, "changed_symbols": ["Poll"]}
        ]
    }
    res_trig = evaluate_single_policy(policy, analysis_trig)
    assert res_trig.outcome == PolicyOutcome.TRIGGERED
    assert "src/models/poll.ts" in res_trig.actual_evidence[0]

    # Passed: local code without contract change
    analysis_pass = {
        "changed_files": [
            {"path": "src/internal.ts", "category": "application_code", "is_public_api_modified": False}
        ]
    }
    res_pass = evaluate_single_policy(policy, analysis_pass)
    assert res_pass.outcome == PolicyOutcome.PASSED


def test_source_baseline_incomplete_rule():
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Provenance Baseline Gate",
        rule_type=PolicyRuleType.SOURCE_BASELINE_INCOMPLETE.value,
        severity="high",
        is_enabled=True,
        parameters={}
    )

    # Partial completeness triggers rule
    analysis_partial = {
        "analysis_completeness": "partial",
        "pr_metadata": {
            "snapshot_consistency_status": "commit_mismatch",
            "consistency_warning": "Base commit diverged from snapshot"
        }
    }
    res_trig = evaluate_single_policy(policy, analysis_partial)
    assert res_trig.outcome == PolicyOutcome.TRIGGERED
    assert "Base commit diverged" in res_trig.actual_evidence[0]

    # Verified match passes
    analysis_verified = {
        "analysis_completeness": "complete",
        "pr_metadata": {
            "snapshot_consistency_status": "verified_match"
        }
    }
    res_pass = evaluate_single_policy(policy, analysis_verified)
    assert res_pass.outcome == PolicyOutcome.PASSED


def test_unresolved_dependencies_rule():
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Dynamic Import Gate",
        rule_type=PolicyRuleType.UNRESOLVED_DEPENDENCIES_PRESENT.value,
        severity="medium",
        is_enabled=True,
        parameters={"max_allowed": 0}
    )

    # 1 unresolved import triggers
    analysis_unres = {
        "unresolved_dependencies": [
            {"source_file": "src/loader.ts", "line": 10, "specifier": "./plugin_" + "x", "reason": "Non-literal dynamic import"}
        ]
    }
    res_trig = evaluate_single_policy(policy, analysis_unres)
    assert res_trig.outcome == PolicyOutcome.TRIGGERED

    # 0 unresolved imports passes
    analysis_clean = {"unresolved_dependencies": []}
    res_pass = evaluate_single_policy(policy, analysis_clean)
    assert res_pass.outcome == PolicyOutcome.PASSED


def test_verification_gap_present_rule():
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Test Coverage Gate",
        rule_type=PolicyRuleType.VERIFICATION_GAP_PRESENT.value,
        severity="high",
        is_enabled=True,
        parameters={}
    )

    # Blast radius > 0 with suggested_tests = [] triggers
    analysis_gap = {
        "summary": {"total_blast_radius": 3},
        "suggested_tests": []
    }
    res_trig = evaluate_single_policy(policy, analysis_gap)
    assert res_trig.outcome == PolicyOutcome.TRIGGERED

    # Suggested tests exist -> passes
    analysis_covered = {
        "summary": {"total_blast_radius": 3},
        "suggested_tests": [{"path": "tests/card.test.ts"}]
    }
    res_pass = evaluate_single_policy(policy, analysis_covered)
    assert res_pass.outcome == PolicyOutcome.PASSED


def test_deterministic_repeated_evaluation():
    """Evaluating identical policies and analysis 10 times produces identical output."""
    policies = [
        RepositoryPolicy(
            id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
            repository_id=uuid.uuid4(),
            name="Policy 1",
            rule_type=PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
            severity="high",
            is_enabled=True,
            parameters={"threshold": 45}
        ),
        RepositoryPolicy(
            id=uuid.UUID("22222222-2222-2222-2222-222222222222"),
            repository_id=uuid.uuid4(),
            name="Policy 2",
            rule_type=PolicyRuleType.CODE_IMPACT_THRESHOLD.value,
            severity="critical",
            is_enabled=True,
            parameters={"threshold": 70}
        )
    ]
    analysis = {
        "risk_prioritization": {"operational_risk_score": 60, "code_impact_score": 20, "factors": []},
        "changed_files": []
    }

    first = evaluate_policies_against_analysis(policies, analysis)
    for _ in range(10):
        repeat = evaluate_policies_against_analysis(policies, analysis)
        assert repeat.summary.triggered_count == first.summary.triggered_count
        assert repeat.summary.passed_count == first.summary.passed_count
        assert len(repeat.results) == len(first.results)
        for r1, r2 in zip(first.results, repeat.results):
            assert r1.policy_id == r2.policy_id
            assert r1.outcome == r2.outcome


# ---------------------------------------------------------------------------
# 2. Evaluation Against Live PR #219 Analysis Fixture
# ---------------------------------------------------------------------------

def test_pr_219_against_starter_policies():
    """
    Evaluates PR #219 (Node 22, Compose healthcheck, quickstart.sh, linter --omit=dev, ping API)
    against standard starter policies.
    """
    # Create the 5 starter policies
    policies = [
        RepositoryPolicy(
            id=uuid.uuid4(),
            repository_id=uuid.uuid4(),
            name=tpl["name"],
            rule_type=tpl["rule_type"],
            severity=tpl["severity"],
            is_enabled=True,
            parameters=tpl["parameters"]
        )
        for tpl in STARTER_POLICY_TEMPLATES
    ]

    # PR #219 analysis fixture from Phase 8.4
    pr_219_analysis = {
        "summary": {
            "changed_files_count": 8,
            "total_blast_radius": 0,
        },
        "risk_prioritization": {
            "score": 75,
            "code_impact_score": 0,
            "operational_risk_score": 75,
            "factors": [
                {"factor": "Container Infrastructure Modified", "points": 20, "dimension": "operational", "reason": "Dockerfile / Compose"},
                {"factor": "CI / Build Workflow Modified", "points": 15, "dimension": "operational", "reason": "linter.yml"},
                {"factor": "Deployment / Shell Script Added", "points": 15, "dimension": "operational", "reason": "quickstart.sh"},
                {"factor": "Configuration Template Modified", "points": 10, "dimension": "operational", "reason": ".env.example"},
                {"factor": "Unbacked API Route Added", "points": 15, "dimension": "operational", "reason": "pages/api/ping.ts"}
            ]
        },
        "changed_files": [
            {"path": "Dockerfile", "category": "container_infrastructure", "category_label": "Container Infrastructure", "classification_reason": "Node 22"},
            {"path": "compose.yaml", "category": "container_infrastructure", "category_label": "Container Infrastructure", "classification_reason": "Healthcheck"},
            {"path": ".dockerignore", "category": "container_infrastructure", "category_label": "Container Infrastructure"},
            {"path": ".github/workflows/linter.yml", "category": "ci_workflow", "category_label": "CI / Build Workflow", "classification_reason": "omit dev"},
            {"path": "quickstart.sh", "category": "deployment_script", "category_label": "Deployment Script"},
            {"path": ".env.example", "category": "configuration_template", "category_label": "Configuration Template"},
            {"path": "pages/api/ping.ts", "category": "api_route_or_endpoint", "category_label": "API Route / Endpoint"},
            {"path": "public/favicon.svg", "category": "stylesheet_or_asset", "category_label": "Stylesheet & Static Assets"},
        ],
        "suggested_tests": [],
        "unresolved_dependencies": [],
        "analysis_completeness": "complete",
        "pr_metadata": {
            "snapshot_consistency_status": "verified_match",
            "is_consistent": True
        }
    }

    eval_res = evaluate_policies_against_analysis(policies, pr_219_analysis)

    # 1. High Operational Risk Gate: TRIGGERED (75 >= 45)
    ops_rule = next(r for r in eval_res.results if r.rule_type == PolicyRuleType.OPERATIONAL_RISK_THRESHOLD)
    assert ops_rule.outcome == PolicyOutcome.TRIGGERED
    assert ops_rule.observed_value == 75

    # 2. Critical Code Impact Gate: PASSED (0 < 70)
    code_rule = next(r for r in eval_res.results if r.rule_type == PolicyRuleType.CODE_IMPACT_THRESHOLD)
    assert code_rule.outcome == PolicyOutcome.PASSED
    assert code_rule.observed_value == 0

    # 3. Infrastructure File Changed Gate: TRIGGERED (matches Docker, Compose, CI, script)
    infra_rule = next(r for r in eval_res.results if r.rule_type == PolicyRuleType.INFRASTRUCTURE_FILE_CHANGED)
    assert infra_rule.outcome == PolicyOutcome.TRIGGERED
    assert len(infra_rule.actual_evidence) >= 4

    # 4. Incomplete Baseline Gate: PASSED (verified_match complete against samay-exact-a36d01fb!)
    base_rule = next(r for r in eval_res.results if r.rule_type == PolicyRuleType.SOURCE_BASELINE_INCOMPLETE)
    assert base_rule.outcome == PolicyOutcome.PASSED

    # Summary checks
    assert eval_res.summary.triggered_count >= 2
    assert eval_res.summary.has_blocking_violations is True


# ---------------------------------------------------------------------------
# 3. Authorized Policy Management API & Cross-User Security Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_policy_crud_lifecycle_and_cross_user_isolation(test_user_a, test_user_b, auth_headers_a, auth_headers_b):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create repository owned by User A
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(id=repo_id, user_id=test_user_a.id, name="policy-repo", status="indexed")
            session.add(repo)
            await session.commit()

        # 1. User A lists policies -> empty initially
        res = await client.get(f"/repositories/{repo_id}/policies", headers=auth_headers_a)
        assert res.status_code == 200
        assert res.json() == []

        # 2. User A creates a custom policy
        create_payload = {
            "name": "Block High Operational Risk",
            "description": "Block merging if operational risk is above 50",
            "rule_type": "operational_risk_threshold",
            "severity": "high",
            "is_enabled": True,
            "parameters": {"threshold": 50}
        }
        res_create = await client.post(f"/repositories/{repo_id}/policies", headers=auth_headers_a, json=create_payload)
        assert res_create.status_code == 201
        created_data = res_create.json()
        policy_id = created_data["id"]
        assert created_data["name"] == "Block High Operational Risk"
        assert created_data["parameters"]["threshold"] == 50

        # 3. User A updates the policy threshold to 40
        res_update = await client.put(
            f"/repositories/{repo_id}/policies/{policy_id}",
            headers=auth_headers_a,
            json={"parameters": {"threshold": 40}, "severity": "critical"}
        )
        assert res_update.status_code == 200
        assert res_update.json()["parameters"]["threshold"] == 40
        assert res_update.json()["severity"] == "critical"

        # 4. User A seeds starter policies idempotently
        res_seed = await client.post(f"/repositories/{repo_id}/policies/seed-starter", headers=auth_headers_a)
        assert res_seed.status_code == 201
        policies_after_seed = res_seed.json()
        assert len(policies_after_seed) >= 5

        # Calling seed-starter again does not duplicate policies
        res_seed_again = await client.post(f"/repositories/{repo_id}/policies/seed-starter", headers=auth_headers_a)
        assert len(res_seed_again.json()) == len(policies_after_seed)

        # 5. CROSS-USER AUTHORIZATION: User B cannot view User A's policies (404)
        res_b_list = await client.get(f"/repositories/{repo_id}/policies", headers=auth_headers_b)
        assert res_b_list.status_code == 404

        # User B cannot update User A's policy (404)
        res_b_update = await client.put(
            f"/repositories/{repo_id}/policies/{policy_id}",
            headers=auth_headers_b,
            json={"parameters": {"threshold": 10}}
        )
        assert res_b_update.status_code == 404

        # User B cannot delete User A's policy (404)
        res_b_del = await client.delete(f"/repositories/{repo_id}/policies/{policy_id}", headers=auth_headers_b)
        assert res_b_del.status_code == 404

        # 6. User A evaluates policies on an analysis payload
        eval_payload = {
            "risk_prioritization": {"operational_risk_score": 60, "code_impact_score": 10, "factors": []},
            "changed_files": []
        }
        res_eval = await client.post(f"/repositories/{repo_id}/policies/evaluate", headers=auth_headers_a, json=eval_payload)
        assert res_eval.status_code == 200
        eval_json = res_eval.json()
        assert "summary" in eval_json
        assert eval_json["summary"]["evaluated_count"] >= 5

        # 7. User A deletes the custom policy
        res_del = await client.delete(f"/repositories/{repo_id}/policies/{policy_id}", headers=auth_headers_a)
        assert res_del.status_code == 200
        assert res_del.json()["detail"] == "Policy deleted successfully."


@pytest.mark.asyncio
async def test_policy_create_validation_errors(test_user_a, auth_headers_a):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(id=repo_id, user_id=test_user_a.id, name="val-repo", status="indexed")
            session.add(repo)
            await session.commit()

        # Missing threshold parameter for threshold rule -> 422
        bad_payload = {
            "name": "Invalid Threshold Rule",
            "rule_type": "operational_risk_threshold",
            "parameters": {}
        }
        res = await client.post(f"/repositories/{repo_id}/policies", headers=auth_headers_a, json=bad_payload)
        assert res.status_code == 422

        # Out-of-bounds threshold (150 > 100) -> 422
        bad_threshold_payload = {
            "name": "Invalid Threshold Rule",
            "rule_type": "operational_risk_threshold",
            "parameters": {"threshold": 150}
        }
        res_oob = await client.post(f"/repositories/{repo_id}/policies", headers=auth_headers_a, json=bad_threshold_payload)
        assert res_oob.status_code == 422

        # Invalid rule type -> 422
        bad_type_payload = {
            "name": "Invalid Rule Type",
            "rule_type": "arbitrary_python_script",
            "parameters": {}
        }
        res_bad_type = await client.post(f"/repositories/{repo_id}/policies", headers=auth_headers_a, json=bad_type_payload)
        assert res_bad_type.status_code == 422


# ---------------------------------------------------------------------------
# Phase 9.1: Policy Evidence Integrity & Evaluation Semantics Audit Tests
# ---------------------------------------------------------------------------

def test_disabled_policy_aggregate_summary_metrics():
    """Disabled policies must evaluate to DISABLED, contribute to disabled_count, and never block."""
    p_enabled = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Enabled Low Threshold",
        rule_type=PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        severity="critical",
        is_enabled=True,
        parameters={"threshold": 20}
    )
    p_disabled = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Disabled Strict Rule",
        rule_type=PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        severity="critical",
        is_enabled=False,
        parameters={"threshold": 10}
    )
    analysis = {"risk_prioritization": {"operational_risk_score": 15}}
    eval_res = evaluate_policies_against_analysis([p_enabled, p_disabled], analysis)

    assert eval_res.summary.total_policies_count == 2
    assert eval_res.summary.evaluated_count == 1
    assert eval_res.summary.enabled_policies_count == 1
    assert eval_res.summary.disabled_count == 1
    assert eval_res.summary.disabled_policies_count == 1
    assert eval_res.summary.passed_count == 1
    assert eval_res.summary.triggered_count == 0
    assert eval_res.summary.has_blocking_violations is False

    disabled_rule = next(r for r in eval_res.results if r.policy_id == str(p_disabled.id))
    assert disabled_rule.outcome == PolicyOutcome.DISABLED
    assert disabled_rule.is_enabled is False


def test_unverified_source_baseline_cannot_pass_without_pr_metadata():
    """An analysis payload without authoritative PR metadata must never satisfy complete provenance."""
    policy = RepositoryPolicy(
        id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        name="Verified Baseline Rule",
        rule_type=PolicyRuleType.SOURCE_BASELINE_INCOMPLETE.value,
        severity="high",
        is_enabled=True,
        parameters={}
    )

    # 1. Client provides completeness="complete" but NO pr_metadata -> UNEVALUABLE (never passed)
    analysis_no_meta = {"analysis_completeness": "complete", "pr_metadata": None}
    res = evaluate_single_policy(policy, analysis_no_meta)
    assert res.outcome == PolicyOutcome.UNEVALUABLE
    assert "metadata is absent" in res.explanation.lower()

    # 2. Client provides empty analysis -> UNEVALUABLE
    res_empty = evaluate_single_policy(policy, {})
    assert res_empty.outcome == PolicyOutcome.UNEVALUABLE


def test_aggregate_summary_count_consistency_invariants():
    """Test strict mathematical invariants across passed, triggered, unevaluable, and disabled rules."""
    p_pass1 = RepositoryPolicy(id=uuid.uuid4(), repository_id=uuid.uuid4(), name="P1", rule_type="operational_risk_threshold", severity="low", is_enabled=True, parameters={"threshold": 50})
    p_pass2 = RepositoryPolicy(id=uuid.uuid4(), repository_id=uuid.uuid4(), name="P2", rule_type="code_impact_threshold", severity="low", is_enabled=True, parameters={"threshold": 50})
    p_trig = RepositoryPolicy(id=uuid.uuid4(), repository_id=uuid.uuid4(), name="T1", rule_type="operational_risk_threshold", severity="high", is_enabled=True, parameters={"threshold": 10})
    p_uneval = RepositoryPolicy(id=uuid.uuid4(), repository_id=uuid.uuid4(), name="U1", rule_type="source_baseline_incomplete", severity="medium", is_enabled=True, parameters={})
    p_dis1 = RepositoryPolicy(id=uuid.uuid4(), repository_id=uuid.uuid4(), name="D1", rule_type="operational_risk_threshold", severity="critical", is_enabled=False, parameters={"threshold": 5})
    p_dis2 = RepositoryPolicy(id=uuid.uuid4(), repository_id=uuid.uuid4(), name="D2", rule_type="code_impact_threshold", severity="critical", is_enabled=False, parameters={"threshold": 5})

    analysis = {
        "risk_prioritization": {"operational_risk_score": 25, "code_impact_score": 25, "score": 25},
        # Missing pr_metadata makes U1 unevaluable
    }

    policies = [p_pass1, p_pass2, p_trig, p_uneval, p_dis1, p_dis2]
    eval_res = evaluate_policies_against_analysis(policies, analysis)

    summary = eval_res.summary
    assert summary.total_policies_count == 6
    assert summary.disabled_count == 2
    assert summary.evaluated_count == 4
    assert summary.passed_count == 2
    assert summary.triggered_count == 1
    assert summary.unevaluable_count == 1

    # Exact mathematical invariants:
    assert summary.total_policies_count == summary.evaluated_count + summary.disabled_count
    assert summary.evaluated_count == summary.passed_count + summary.triggered_count + summary.unevaluable_count
    assert summary.has_blocking_violations is True  # p_trig is high severity
    assert summary.highest_triggered_severity == "high"


@pytest.mark.asyncio
async def test_forged_risk_score_simulation_flagged_not_authoritative(test_user_a, auth_headers_a):
    """Client-supplied analysis payload without server recomputation must be flagged as simulation."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(id=repo_id, user_id=test_user_a.id, name="sim-repo", status="indexed")
            session.add(repo)
            policy = RepositoryPolicy(
                id=uuid.uuid4(),
                repository_id=repo_id,
                name="Strict Gate",
                rule_type="operational_risk_threshold",
                severity="high",
                is_enabled=True,
                parameters={"threshold": 30}
            )
            session.add(policy)
            await session.commit()

        # Client fabricates a low risk score
        forged_payload = {
            "analysis": {
                "repository_id": str(repo_id),
                "risk_prioritization": {"operational_risk_score": 5}
            }
        }
        res = await client.post(f"/repositories/{repo_id}/policies/evaluate", headers=auth_headers_a, json=forged_payload)
        assert res.status_code == 200
        data = res.json()
        assert data["is_authoritative"] is False
        assert data["evaluation_mode"] == "simulation"
        assert "SIMULATION ONLY" in data["disclaimer"]


@pytest.mark.asyncio
async def test_require_authoritative_rejects_client_supplied_payload(test_user_a, auth_headers_a):
    """If client demands authoritative evaluation but sends client payload without pr_number, reject with 400."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(id=repo_id, user_id=test_user_a.id, name="auth-repo", status="indexed")
            session.add(repo)
            await session.commit()

        payload = {
            "require_authoritative": True,
            "analysis": {"risk_prioritization": {"operational_risk_score": 10}}
        }
        res = await client.post(f"/repositories/{repo_id}/policies/evaluate", headers=auth_headers_a, json=payload)
        assert res.status_code == 400
        assert "cannot produce authoritative" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_mismatched_repository_id_rejected_in_evaluation_endpoint(test_user_a, auth_headers_a):
    """Analysis payload with mismatched repository_id must be rejected with 400."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        other_repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(id=repo_id, user_id=test_user_a.id, name="repo-real", status="indexed")
            session.add(repo)
            await session.commit()

        payload = {
            "analysis": {
                "repository_id": str(other_repo_id),
                "risk_prioritization": {"operational_risk_score": 10}
            }
        }
        res = await client.post(f"/repositories/{repo_id}/policies/evaluate", headers=auth_headers_a, json=payload)
        assert res.status_code == 400
        assert "mismatched repository_id" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_client_spoofed_provenance_overridden_by_authoritative_snapshot(test_user_a, auth_headers_a):
    """If repository has commit SHA 'a36d01fb' and client claims 'forged_sha', the server overrides to commit_mismatch."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(id=repo_id, user_id=test_user_a.id, name="spoof-repo", status="indexed", commit_sha="a36d01fb12345678")
            session.add(repo)
            policy = RepositoryPolicy(
                id=uuid.uuid4(),
                repository_id=repo_id,
                name="Provenance Gate",
                rule_type="source_baseline_incomplete",
                severity="critical",
                is_enabled=True,
                parameters={}
            )
            session.add(policy)
            await session.commit()

        # Client claims verified match with forged snapshot SHA
        payload = {
            "analysis": {
                "repository_id": str(repo_id),
                "analysis_completeness": "complete",
                "pr_metadata": {
                    "snapshot_sha": "forged_sha_9999",
                    "snapshot_consistency_status": "verified_match",
                    "is_consistent": True
                }
            }
        }
        res = await client.post(f"/repositories/{repo_id}/policies/evaluate", headers=auth_headers_a, json=payload)
        assert res.status_code == 200
        data = res.json()
        rule_res = data["results"][0]
        # Must be TRIGGERED because server caught the mismatched snapshot SHA!
        assert rule_res["outcome"] == "triggered"
        assert "mismatch" in rule_res["observed_value"].lower()


@pytest.mark.asyncio
async def test_cross_user_isolation_on_evaluation_endpoint(test_user_a, test_user_b, auth_headers_b):
    """User B cannot evaluate policies on User A's repository (must return 404)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        repo_id = uuid.uuid4()
        async with TestSessionLocal() as session:
            repo = Repository(id=repo_id, user_id=test_user_a.id, name="user-a-repo", status="indexed")
            session.add(repo)
            await session.commit()

        res = await client.post(f"/repositories/{repo_id}/policies/evaluate", headers=auth_headers_b, json={})
        assert res.status_code == 404

