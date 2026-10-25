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

        # Threshold rules validation
        if rule_type in (
            PolicyRuleType.OPERATIONAL_RISK_THRESHOLD,
            PolicyRuleType.CODE_IMPACT_THRESHOLD,
            PolicyRuleType.OVERALL_PRIORITY_THRESHOLD,
        ):
            threshold = v.get("threshold")
            if threshold is None or not isinstance(threshold, (int, float)):
                raise ValueError(f"Rule '{rule_type}' requires a numeric 'threshold' parameter.")
            if threshold < 0 or threshold > 100:
                raise ValueError("Threshold must be between 0 and 100.")
            v["threshold"] = int(threshold)

        # Unresolved dependencies rule validation
        elif rule_type == PolicyRuleType.UNRESOLVED_DEPENDENCIES_PRESENT:
            max_allowed = v.get("max_allowed", 0)
            if not isinstance(max_allowed, int) or max_allowed < 0:
                raise ValueError("'max_allowed' must be a non-negative integer.")
            v["max_allowed"] = max_allowed

        # Infrastructure files validation
        elif rule_type == PolicyRuleType.INFRASTRUCTURE_FILE_CHANGED:
            cats = v.get("categories")
            if cats is not None:
                if not isinstance(cats, list) or not all(isinstance(c, str) for c in cats):
                    raise ValueError("'categories' must be a list of category strings.")

        return v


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
        if rule_type in (
            PolicyRuleType.OPERATIONAL_RISK_THRESHOLD,
            PolicyRuleType.CODE_IMPACT_THRESHOLD,
            PolicyRuleType.OVERALL_PRIORITY_THRESHOLD,
        ):
            threshold = v.get("threshold")
            if threshold is not None:
                if not isinstance(threshold, (int, float)) or threshold < 0 or threshold > 100:
                    raise ValueError("Threshold must be between 0 and 100.")
                v["threshold"] = int(threshold)
        return v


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
    parameters: Dict[str, Any]


STARTER_POLICY_TEMPLATES: List[Dict[str, Any]] = [
    {
        "name": "High Operational Risk Review Gate",
        "description": "Requires specialized DevOps/SRE review when operational risk score reaches 45 or higher.",
        "rule_type": PolicyRuleType.OPERATIONAL_RISK_THRESHOLD.value,
        "severity": PolicySeverity.HIGH.value,
        "parameters": {"threshold": 45}
    },
    {
        "name": "Critical Code Impact Review Gate",
        "description": "Requires two senior reviewer approvals when downstream code blast radius reaches 70 or higher.",
        "rule_type": PolicyRuleType.CODE_IMPACT_THRESHOLD.value,
        "severity": PolicySeverity.CRITICAL.value,
        "parameters": {"threshold": 70}
    },
    {
        "name": "Container & CI Infrastructure Change Gate",
        "description": "Flags pull requests modifying Docker configuration, Compose manifests, CI workflows, or deployment shell scripts.",
        "rule_type": PolicyRuleType.INFRASTRUCTURE_FILE_CHANGED.value,
        "severity": PolicySeverity.HIGH.value,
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
        "parameters": {}
    },
    {
        "name": "Incomplete Snapshot Baseline Gate",
        "description": "Flags pull requests whose base commit does not match the verified indexed snapshot or contains unindexed files.",
        "rule_type": PolicyRuleType.SOURCE_BASELINE_INCOMPLETE.value,
        "severity": PolicySeverity.HIGH.value,
        "parameters": {}
    }
]
