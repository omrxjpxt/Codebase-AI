import uuid
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from app.models.policy import RepositoryPolicy
from app.schemas.policy import (
    PolicyRuleType,
    PolicySeverity,
    PolicyOutcome,
    PolicyEvaluationRuleResult,
    PolicyEvaluationSummary,
    PolicyEvaluationResponse,
)


def evaluate_single_policy(
    policy: RepositoryPolicy,
    analysis: Dict[str, Any]
) -> PolicyEvaluationRuleResult:
    """
    Deterministically evaluates a single repository policy against structured change-set evidence.
    Returns a PolicyEvaluationRuleResult with outcome: 'passed', 'triggered', or 'unevaluable'.
    """
    rule_type = policy.rule_type
    params = policy.parameters or {}
    evidence: List[str] = []
    recommended_action: Optional[str] = None
    observed_value: Optional[Any] = None

    # Disabled policies should never trigger and return explicit DISABLED outcome
    if not policy.is_enabled:
        return PolicyEvaluationRuleResult(
            policy_id=str(policy.id),
            name=policy.name,
            rule_type=PolicyRuleType(rule_type),
            severity=PolicySeverity(policy.severity),
            is_enabled=False,
            outcome=PolicyOutcome.DISABLED,
            configured_condition="Policy is disabled",
            observed_value="disabled",
            explanation="This policy is currently disabled and was not evaluated as an active review gate.",
            actual_evidence=[],
            recommended_action=None
        )

    risk_info = analysis.get("risk_prioritization")
    changed_files = analysis.get("changed_files")
    summary = analysis.get("summary")

    # 1. Operational Risk Threshold
    if rule_type == PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value:
        threshold = params.get("threshold", 45)
        configured_condition = f"operational_risk_score >= {threshold}"

        if not risk_info or risk_info.get("operational_risk_score") is None:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Operational risk score is missing from the change-set analysis payload; cannot evaluate threshold.",
                actual_evidence=[],
                recommended_action="Re-run change-set analysis to calculate operational risk factors."
            )

        score = risk_info["operational_risk_score"]
        observed_value = score
        if score >= threshold:
            outcome = PolicyOutcome.TRIGGERED
            explanation = f"Operational risk score ({score}/100) meets or exceeds the configured policy threshold of {threshold}/100."
            # Extract operational factors as evidence
            for f in risk_info.get("factors", []):
                if f.get("dimension") == "operational":
                    evidence.append(f"{f.get('factor')} (+{f.get('points')} pts): {f.get('reason')}")
            recommended_action = "Require operations/infrastructure lead review and verify container/workflow runtime behavior."
        else:
            outcome = PolicyOutcome.PASSED
            explanation = f"Operational risk score ({score}/100) is safely below the configured policy threshold of {threshold}/100."

    # 2. Code Impact Threshold
    elif rule_type == PolicyRuleType.CODE_IMPACT_THRESHOLD.value:
        threshold = params.get("threshold", 70)
        configured_condition = f"code_impact_score >= {threshold}"

        if not risk_info or risk_info.get("code_impact_score") is None:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Code impact score is missing from the change-set analysis payload; cannot evaluate threshold.",
                actual_evidence=[],
                recommended_action="Re-run change-set analysis to calculate code impact factors."
            )

        score = risk_info["code_impact_score"]
        observed_value = score
        if score >= threshold:
            outcome = PolicyOutcome.TRIGGERED
            explanation = f"Code impact score ({score}/100) meets or exceeds the configured policy threshold of {threshold}/100."
            for f in risk_info.get("factors", []):
                if f.get("dimension") == "code":
                    evidence.append(f"{f.get('factor')} ({f.get('points'):+d} pts): {f.get('reason')}")
            recommended_action = "Require two senior peer reviews and verify downstream modules with integration tests."
        else:
            outcome = PolicyOutcome.PASSED
            explanation = f"Code impact score ({score}/100) is safely below the configured policy threshold of {threshold}/100."

    # 3. Overall Priority Threshold
    elif rule_type == PolicyRuleType.OVERALL_PRIORITY_THRESHOLD.value:
        threshold = params.get("threshold", 70)
        configured_condition = f"overall_priority_score >= {threshold}"

        if not risk_info or risk_info.get("score") is None:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Overall priority score is missing from the change-set analysis payload; cannot evaluate threshold.",
                actual_evidence=[],
                recommended_action="Re-run change-set analysis to calculate priority index."
            )

        score = risk_info["score"]
        observed_value = score
        if score >= threshold:
            outcome = PolicyOutcome.TRIGGERED
            explanation = f"Overall heuristic priority score ({score}/100) meets or exceeds the configured threshold of {threshold}/100."
            for f in risk_info.get("factors", [])[:4]:
                evidence.append(f"{f.get('factor')} ({f.get('points'):+d} pts): {f.get('reason')}")
            recommended_action = "Review change-set blast radius and perform suggested validation checks before merging."
        else:
            outcome = PolicyOutcome.PASSED
            explanation = f"Overall heuristic priority score ({score}/100) is below the configured threshold of {threshold}/100."

    # 4. Infrastructure File Changed
    elif rule_type == PolicyRuleType.INFRASTRUCTURE_FILE_CHANGED.value:
        target_cats = params.get("categories") or [
            "container_infrastructure",
            "ci_workflow",
            "deployment_script",
            "configuration_template"
        ]
        configured_condition = f"any changed file in categories: {', '.join(sorted(target_cats))}"

        if changed_files is None:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Changed files list is missing from the analysis payload.",
                actual_evidence=[],
                recommended_action="Supply a valid diff or list of changed files."
            )

        matching = [f for f in changed_files if f.get("category") in target_cats]
        observed_value = f"{len(matching)} file(s)"

        if matching:
            outcome = PolicyOutcome.TRIGGERED
            matched_cats = sorted(set(f.get("category", "") for f in matching))
            explanation = f"Detected {len(matching)} changed file(s) matching monitored infrastructure categories ({', '.join(matched_cats)})."
            for f in matching:
                evidence.append(f"{f.get('path')} [{f.get('category_label', f.get('category'))}]: {f.get('classification_reason', '')}")
            recommended_action = "Audit container manifests, CI workflows, and scripts to ensure build stability and configuration safety."
        else:
            outcome = PolicyOutcome.PASSED
            explanation = "No changed files belong to monitored infrastructure or configuration categories."

    # 5. Exported Contract Modified
    elif rule_type == PolicyRuleType.EXPORTED_CONTRACT_MODIFIED.value:
        configured_condition = "is_any_public_api_modified == True or shared type contract modified"

        if changed_files is None:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Changed files list is missing from the analysis payload.",
                actual_evidence=[],
                recommended_action="Supply a valid diff or list of changed files."
            )

        contract_files = [
            f for f in changed_files
            if f.get("is_public_api_modified") or f.get("category") == "shared_type_contract"
        ]
        is_any_contract = bool(contract_files) or (risk_info and risk_info.get("is_any_public_api_modified"))

        if is_any_contract:
            outcome = PolicyOutcome.TRIGGERED
            observed_value = f"{len(contract_files)} contract file(s)"
            explanation = f"Detected modifications to {len(contract_files)} exported contract(s), public API route(s), or shared type definition(s)."
            for f in contract_files:
                syms = f.get("changed_symbols", [])
                sym_str = f" (symbols: {', '.join(syms)})" if syms else ""
                evidence.append(f"{f.get('path')}{sym_str}")
            recommended_action = "Verify downstream consumers and check for breaking API or serialization contract regressions."
        else:
            outcome = PolicyOutcome.PASSED
            observed_value = "No contract changes"
            explanation = "No exported public API routes, shared type contracts, or exported symbols were modified."

    # 6. Source Baseline Incomplete
    elif rule_type == PolicyRuleType.SOURCE_BASELINE_INCOMPLETE.value:
        configured_condition = "analysis_completeness == 'complete' and snapshot_consistency == 'verified_match'"

        completeness = analysis.get("analysis_completeness")
        pr_meta = analysis.get("pr_metadata")

        # A complete-provenance requirement cannot be satisfied without authoritative PR metadata
        if not pr_meta:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Pull request baseline metadata is absent; snapshot provenance cannot be verified.",
                actual_evidence=[],
                recommended_action="Execute pull request analysis against a linked repository with verified commit SHA."
            )

        consistency_status = pr_meta.get("snapshot_consistency_status")
        is_consistent = (pr_meta.get("is_consistent") is not False) and (consistency_status == "verified_match")
        is_complete = (completeness == "complete")

        if not is_complete or not is_consistent:
            outcome = PolicyOutcome.TRIGGERED
            observed_value = f"completeness={completeness}, status={consistency_status}"
            explanation = "Pull request source baseline is incomplete or mismatched against the stored repository snapshot. Analysis may omit modified baseline files."
            if pr_meta.get("consistency_warning"):
                evidence.append(pr_meta["consistency_warning"])
            else:
                evidence.append(f"Analysis classified as '{completeness}' due to unindexed files or commit divergence ({consistency_status}).")
            recommended_action = "Import the exact baseline commit SHA or re-synchronize the repository before trusting blast radius calculations."
        else:
            outcome = PolicyOutcome.PASSED
            observed_value = "verified_match (complete)"
            explanation = "Pull request base commit SHA matches the verified indexed repository snapshot exactly."

    # 7. Unresolved Dependencies Present
    elif rule_type == PolicyRuleType.UNRESOLVED_DEPENDENCIES_PRESENT.value:
        max_allowed = params.get("max_allowed", 0)
        configured_condition = f"len(unresolved_dependencies) <= {max_allowed}"

        unresolved = analysis.get("unresolved_dependencies")
        if unresolved is None:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Unresolved dependency list is missing from the analysis payload.",
                actual_evidence=[],
                recommended_action="Re-run change-set analysis to capture static dependency resolution results."
            )

        count = len(unresolved)
        observed_value = f"{count} unresolved"
        if count > max_allowed:
            outcome = PolicyOutcome.TRIGGERED
            explanation = f"Detected {count} unresolved dynamic or relative import(s) (maximum allowed is {max_allowed})."
            for u in unresolved[:4]:
                evidence.append(f"{u.get('source_file')}:{u.get('line')}: import '{u.get('specifier')}' ({u.get('reason')})")
            recommended_action = "Audit dynamic or non-literal import paths to verify no downstream callers are omitted."
        else:
            outcome = PolicyOutcome.PASSED
            explanation = f"Unresolved dependencies count ({count}) is within the allowed limit of {max_allowed}."

    # 8. Verification Gap Present
    elif rule_type == PolicyRuleType.VERIFICATION_GAP_PRESENT.value:
        configured_condition = "downstream test suites exist for non-empty blast radius"

        blast_radius = summary.get("total_blast_radius", 0) if summary else 0
        suggested_tests = analysis.get("suggested_tests")

        if suggested_tests is None:
            return PolicyEvaluationRuleResult(
                policy_id=str(policy.id),
                name=policy.name,
                rule_type=PolicyRuleType(rule_type),
                severity=PolicySeverity(policy.severity),
                is_enabled=True,
                outcome=PolicyOutcome.UNEVALUABLE,
                configured_condition=configured_condition,
                observed_value=None,
                explanation="Suggested tests list is missing from analysis payload.",
                actual_evidence=[],
                recommended_action="Re-run analysis to identify relevant test suites."
            )

        test_count = len(suggested_tests)
        observed_value = f"blast_radius={blast_radius}, tests={test_count}"

        if blast_radius > 0 and test_count == 0:
            outcome = PolicyOutcome.TRIGGERED
            explanation = f"Blast radius affects {blast_radius} downstream module(s), but zero existing test suites directly or transitively import them."
            evidence.append(f"No test coverage found in blast radius affecting {blast_radius} file(s).")
            recommended_action = "Add targeted unit or integration tests for modified symbols before merging."
        else:
            outcome = PolicyOutcome.PASSED
            explanation = f"Downstream test coverage is present ({test_count} suite(s) identified) or blast radius is localized."

    else:
        # Unknown rule type
        return PolicyEvaluationRuleResult(
            policy_id=str(policy.id),
            name=policy.name,
            rule_type=PolicyRuleType.OPERATIONAL_RISK_THRESHOLD,  # fallback enum
            severity=PolicySeverity(policy.severity),
            is_enabled=True,
            outcome=PolicyOutcome.UNEVALUABLE,
            configured_condition=f"Unsupported rule type: {rule_type}",
            observed_value=None,
            explanation=f"Policy rule type '{rule_type}' is not supported by the evaluation engine.",
            actual_evidence=[],
            recommended_action="Update or recreate this policy using a supported rule type."
        )

    return PolicyEvaluationRuleResult(
        policy_id=str(policy.id),
        name=policy.name,
        rule_type=PolicyRuleType(rule_type),
        severity=PolicySeverity(policy.severity),
        is_enabled=True,
        outcome=outcome,
        configured_condition=configured_condition,
        observed_value=observed_value,
        explanation=explanation,
        actual_evidence=evidence,
        recommended_action=recommended_action
    )


def evaluate_policies_against_analysis(
    policies: List[RepositoryPolicy],
    analysis: Dict[str, Any],
    is_authoritative: bool = False,
    evaluation_mode: str = "simulation",
    target_pr_number: Optional[int] = None,
    target_commit_sha: Optional[str] = None
) -> PolicyEvaluationResponse:
    """
    Evaluates a collection of repository policies deterministically against a change-set analysis.
    Produces an aggregate summary with strict mathematical agreement and itemized results for each policy.
    Differentiates between authoritative review gates and client simulations.
    """
    # Deterministic sorting by policy id
    sorted_policies = sorted(policies, key=lambda p: str(p.id))

    results: List[PolicyEvaluationRuleResult] = []
    disabled_count = 0
    triggered_count = 0
    passed_count = 0
    unevaluable_count = 0
    highest_severity: Optional[str] = None
    has_blocking = False

    severity_rank = {
        PolicySeverity.LOW.value: 1,
        PolicySeverity.MEDIUM.value: 2,
        PolicySeverity.HIGH.value: 3,
        PolicySeverity.CRITICAL.value: 4,
    }

    current_max_rank = 0

    for pol in sorted_policies:
        res = evaluate_single_policy(pol, analysis)
        results.append(res)

        if not pol.is_enabled or res.outcome == PolicyOutcome.DISABLED:
            disabled_count += 1
            continue

        if res.outcome == PolicyOutcome.TRIGGERED:
            triggered_count += 1
            rank = severity_rank.get(res.severity.value, 1)
            if rank > current_max_rank:
                current_max_rank = rank
                highest_severity = res.severity.value
            if rank >= severity_rank[PolicySeverity.HIGH.value]:
                has_blocking = True
        elif res.outcome == PolicyOutcome.PASSED:
            passed_count += 1
        elif res.outcome == PolicyOutcome.UNEVALUABLE:
            unevaluable_count += 1

    total_policies = len(sorted_policies)
    evaluated_count = passed_count + triggered_count + unevaluable_count
    enabled_count = evaluated_count

    summary = PolicyEvaluationSummary(
        total_policies_count=total_policies,
        total_policies=total_policies,
        enabled_policies_count=enabled_count,
        disabled_policies_count=disabled_count,
        disabled_count=disabled_count,
        evaluated_count=evaluated_count,
        triggered_count=triggered_count,
        passed_count=passed_count,
        unevaluable_count=unevaluable_count,
        highest_triggered_severity=highest_severity,
        has_blocking_violations=has_blocking
    )

    if is_authoritative:
        disclaimer = (
            f"AUTHORITATIVE REVIEW GATE: Grounded in GitHub PR #{target_pr_number} diff and verified repository snapshot ({target_commit_sha[:8] if target_commit_sha else 'verified'}). "
            "Policies provide deterministic review guidance and do not automatically approve, block, or merge pull requests."
        )
    elif evaluation_mode == "change_set_preview":
        disclaimer = (
            "CHANGE-SET PREVIEW GATE: Grounded in server-side AST impact analysis and repository source snapshot. "
            "Policies provide review guidance and do not constitute an authoritative GitHub pull-request review gate."
        )
    else:
        disclaimer = (
            "SIMULATION ONLY: This evaluation was executed on client-supplied input and does NOT constitute an authoritative review gate. "
            "Risk scores, changed files, and provenance status have not been verified by the server."
        )

    return PolicyEvaluationResponse(
        summary=summary,
        results=results,
        evaluated_at=datetime.now(timezone.utc),
        is_authoritative=is_authoritative,
        evaluation_mode=evaluation_mode,
        target_pr_number=target_pr_number,
        target_commit_sha=target_commit_sha,
        disclaimer=disclaimer
    )
