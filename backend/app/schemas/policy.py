import uuid
from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any, Union
from pydantic import BaseModel, Field, field_validator, ConfigDict


class PolicyRuleType(str, Enum):
    OPERATIONAL_RISK_THRESHOLD = "operational_risk_threshold"
    CODE_IMPACT_THRESHOLD = "code_impact_threshold"
    OVERALL_PRIORITY_THRESHOLD = "overall_priority_threshold"
    INFRASTRUCTURE_FILE_CHANGED = "infrastructure_file_changed"
    EXPORTED_CONTRACT_MODIFIED = "exported_contract_modified"
    SOURCE_BASELINE_INCOMPLETE = "source_baseline_incomplete"
    UNRESOLVED_DEPENDENCIES_PRESENT = "unresolved_dependencies_present"
    VERIFICATION_GAP_PRESENT = "verification_gap_present"


class PolicySeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PolicyOutcome(str, Enum):
    PASSED = "passed"
    TRIGGERED = "triggered"
    UNEVALUABLE = "unevaluable"
    DISABLED = "disabled"


def validate_policy_parameters(
    rule_type: Optional[Union[PolicyRuleType, str]],
    params: Dict[str, Any],
    require_required_fields: bool = True,
) -> Dict[str, Any]:
    """
    Validates policy rule parameters both for full creations and partial updates.
    Enforces bounds on threshold (0-100), max_allowed (>=0), and categories (list[str])
    even when rule_type is omitted in partial PUT payloads.
    """
    normalized = dict(params)
    rule_value = rule_type.value if isinstance(rule_type, PolicyRuleType) else rule_type

    threshold_rules = {
        PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        PolicyRuleType.CODE_IMPACT_THRESHOLD.value,
        PolicyRuleType.OVERALL_PRIORITY_THRESHOLD.value,
    }

    if "threshold" in normalized and normalized["threshold"] is not None:
        threshold = normalized["threshold"]
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError("Threshold must be a numeric value between 0 and 100.")
        if threshold < 0 or threshold > 100:
            raise ValueError("Threshold must be between 0 and 100.")
        normalized["threshold"] = int(threshold)
    elif require_required_fields and rule_value in threshold_rules:
        raise ValueError(f"Rule '{rule_value}' requires a numeric 'threshold' parameter.")

    if "max_allowed" in normalized and normalized["max_allowed"] is not None:
        max_allowed = normalized["max_allowed"]
        if isinstance(max_allowed, bool) or not isinstance(max_allowed, int) or max_allowed < 0:
            raise ValueError("'max_allowed' must be a non-negative integer.")

    if "categories" in normalized and normalized["categories"] is not None:
        cats = normalized["categories"]
        if not isinstance(cats, list) or not all(isinstance(c, str) and c.strip() for c in cats):
            raise ValueError("'categories' must be a list of non-empty category strings.")
        normalized["categories"] = [c.strip() for c in cats]

    return normalized


class PolicyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Human-readable policy name")
    description: Optional[str] = Field(None, max_length=1000, description="Optional description of purpose or gate requirements")
    rule_type: PolicyRuleType
    severity: PolicySeverity = PolicySeverity.HIGH
    is_enabled: bool = True
    parameters: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("parameters")
    @classmethod
    def validate_parameters(cls, v: Dict[str, Any], info) -> Dict[str, Any]:
        rule_type = info.data.get("rule_type")
        if not rule_type:
            return v
        return validate_policy_parameters(rule_type, v, require_required_fields=True)


class PolicyUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    rule_type: Optional[PolicyRuleType] = None
    severity: Optional[PolicySeverity] = None
    is_enabled: Optional[bool] = None
    parameters: Optional[Dict[str, Any]] = None

    @field_validator("parameters")
    @classmethod
    def validate_parameters(cls, v: Optional[Dict[str, Any]], info) -> Optional[Dict[str, Any]]:
        if v is None:
            return v
        rule_type = info.data.get("rule_type")
        return validate_policy_parameters(rule_type, v, require_required_fields=False)


class PolicyResponse(BaseModel):
    id: Union[uuid.UUID, str]
    repository_id: Union[uuid.UUID, str]
    name: str
    description: Optional[str] = None
    rule_type: PolicyRuleType
    severity: PolicySeverity
    is_enabled: bool
    parameters: Dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PolicyEvaluationRuleResult(BaseModel):
    policy_id: Union[uuid.UUID, str]
    name: str
    rule_type: PolicyRuleType
    severity: PolicySeverity
    is_enabled: bool
    outcome: PolicyOutcome  # "passed", "triggered", "unevaluable"
    configured_condition: str
    observed_value: Optional[Any] = None
    explanation: str
    actual_evidence: List[str] = Field(default_factory=list)
    recommended_action: Optional[str] = None


class PolicyEvaluationSummary(BaseModel):
    total_policies_count: int
    total_policies: int
    enabled_policies_count: int
    disabled_policies_count: int
    disabled_count: int
    evaluated_count: int
    triggered_count: int
    passed_count: int
    unevaluable_count: int
    highest_triggered_severity: Optional[str] = None
    has_blocking_violations: bool = False


class PolicyEvaluationResponse(BaseModel):
    summary: PolicyEvaluationSummary
    results: List[PolicyEvaluationRuleResult]
    evaluated_at: datetime
    is_authoritative: bool = False
    evaluation_mode: str = "simulation"  # "authoritative", "simulation", "change_set_preview"
    target_pr_number: Optional[int] = None
    target_commit_sha: Optional[str] = None
    disclaimer: str = ""


class PolicyEvaluationRequest(BaseModel):
    pr_number: Optional[int] = Field(None, description="GitHub PR number for authoritative server-side analysis and evaluation")
    analysis: Optional[Dict[str, Any]] = Field(None, description="Change-set analysis payload for simulation/preview")
    require_authoritative: bool = Field(False, description="Reject client-supplied simulation payloads without verified server provenance")


class PolicyTemplate(BaseModel):
    name: str
    description: str
    rule_type: PolicyRuleType
    severity: PolicySeverity
    is_enabled: bool = True
    category: str = ""
    parameters: Dict[str, Any]


STARTER_POLICY_TEMPLATES: List[Dict[str, Any]] = [
    {
        "name": "High Operational Risk Review Gate",
        "description": "Requires specialized DevOps/SRE review when operational risk score reaches 45 or higher.",
        "rule_type": PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        "severity": PolicySeverity.HIGH.value,
        "is_enabled": True,
        "category": "operational_risk",
        "parameters": {"threshold": 45}
    },
    {
        "name": "Critical Code Impact Review Gate",
        "description": "Requires two senior reviewer approvals when downstream code blast radius reaches 70 or higher.",
        "rule_type": PolicyRuleType.CODE_IMPACT_THRESHOLD.value,
        "severity": PolicySeverity.CRITICAL.value,
        "is_enabled": True,
        "category": "code_impact",
        "parameters": {"threshold": 70}
    },
    {
        "name": "Container & CI Infrastructure Change Gate",
        "description": "Flags pull requests modifying Docker configuration, Compose manifests, CI workflows, or deployment shell scripts.",
        "rule_type": PolicyRuleType.INFRASTRUCTURE_FILE_CHANGED.value,
        "severity": PolicySeverity.HIGH.value,
        "is_enabled": True,
        "category": "container_infrastructure",
        "parameters": {
            "categories": [
                "container_infrastructure",
                "ci_workflow",
                "deployment_script",
                "configuration_template"
            ]
        }
    },
    {
        "name": "Exported Contract Modification Gate",
        "description": "Flags changes modifying exported functions, public API endpoints, or shared interface models.",
        "rule_type": PolicyRuleType.EXPORTED_CONTRACT_MODIFIED.value,
        "severity": PolicySeverity.MEDIUM.value,
        "is_enabled": True,
        "category": "exported_contract",
        "parameters": {}
    },
    {
        "name": "Incomplete Snapshot Baseline Gate",
        "description": "Flags pull requests whose base commit does not match the verified indexed snapshot or contains unindexed files.",
        "rule_type": PolicyRuleType.SOURCE_BASELINE_INCOMPLETE.value,
        "severity": PolicySeverity.HIGH.value,
        "is_enabled": True,
        "category": "source_baseline",
        "parameters": {}
    }
]
