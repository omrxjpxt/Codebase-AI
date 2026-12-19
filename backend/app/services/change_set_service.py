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
from app.services.provider_quota import QuotaExceeded

logger = logging.getLogger(__name__)

MAX_DIFF_BYTES = 500 * 1024  # 500 KB limit for diff payloads
MAX_CHANGED_FILES = 50       # Bounded to 50 changed files per analysis

HUNK_HEADER_RE = re.compile(r'^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@')

# Application entry point patterns (Next.js pages/routes, API endpoints, web routers, main entry points)
ENTRY_POINT_PATTERN = re.compile(
    r'(?:^|/)(?:pages/api/|app/api/|pages/|app/|routes/|views/|controllers/|main\.[a-zA-Z0-9]+$|server\.[a-zA-Z0-9]+$)',
    re.IGNORECASE
)

# Evidence-Based File Category Constants
CATEGORY_CONTAINER_INFRA = "container_infrastructure"
CATEGORY_CI_WORKFLOW = "ci_workflow"
CATEGORY_CONFIG_TEMPLATE = "configuration_template"
CATEGORY_DEPLOYMENT_SCRIPT = "deployment_script"
CATEGORY_PACKAGE_DEPENDENCY = "package_dependency"
CATEGORY_COMPILER_BUILD_CONFIG = "compiler_build_config"
CATEGORY_API_ROUTE = "api_route_or_endpoint"
CATEGORY_SHARED_TYPE = "shared_type_contract"
CATEGORY_STYLESHEET_ASSET = "stylesheet_or_asset"
CATEGORY_DOCUMENTATION = "documentation"
CATEGORY_APPLICATION_CODE = "application_code"
CATEGORY_UNKNOWN = "unknown"

CATEGORY_LABELS = {
    CATEGORY_CONTAINER_INFRA: "Container Infrastructure",
    CATEGORY_CI_WORKFLOW: "CI / Build Workflow",
    CATEGORY_CONFIG_TEMPLATE: "Configuration Template",
    CATEGORY_DEPLOYMENT_SCRIPT: "Deployment Script",
    CATEGORY_PACKAGE_DEPENDENCY: "Package Dependency",
    CATEGORY_COMPILER_BUILD_CONFIG: "Compiler / Build Tooling",
    CATEGORY_API_ROUTE: "API Route / Endpoint",
    CATEGORY_SHARED_TYPE: "Shared Type Contract",
    CATEGORY_STYLESHEET_ASSET: "Stylesheet & Static Assets",
    CATEGORY_DOCUMENTATION: "Documentation",
    CATEGORY_APPLICATION_CODE: "Application Code",
    CATEGORY_UNKNOWN: "Unknown / Unclassified"
}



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
        f["path"] = f.get("new_path") or f.get("old_path") or ""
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


def classify_changed_file(
    file_path: str,
    diff_file: dict,
    file_content: Optional[str] = None
) -> dict:
    """
    Evidence-based deterministic classifier for changed files in pull requests and change sets.
    Categorizes files into operational and code dimensions, inspecting actual filenames,
    diff changes, modified lines, and content to provide grounded evidence.
    """
    p_norm = file_path.replace("\\", "/").strip()
    p_lower = p_norm.lower()
    base_name = p_norm.split("/")[-1]
    base_lower = base_name.lower()

    diff_file = diff_file or {}
    raw_lines = diff_file.get("raw_diff_lines", [])
    raw_diff_text = "\n".join(raw_lines) if raw_lines else (file_content or "")
    added_lines = [l[1:].strip() for l in raw_lines if l.startswith("+") and not l.startswith("+++")]
    deleted_lines = [l[1:].strip() for l in raw_lines if l.startswith("-") and not l.startswith("---")]
    if not added_lines and not deleted_lines and file_content:
        added_lines = [l.strip() for l in file_content.splitlines() if l.strip()]

    evidence: List[str] = []
    risks: List[str] = []
    validations: List[str] = []

    # 1. Container Infrastructure: Dockerfile, Compose, .dockerignore
    if (
        base_lower in ("dockerfile", "containerfile", ".dockerignore")
        or base_lower.startswith("dockerfile.")
        or base_lower.endswith(".dockerfile")
        or base_lower in ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
        or base_lower.startswith("compose.")
        or base_lower.startswith("docker-compose.")
    ):
        category = CATEGORY_CONTAINER_INFRA
        if "dockerfile" in base_lower or "containerfile" in base_lower:
            classification_reason = f"Identified container build definition ({base_name})."
            for l in added_lines:
                if l.startswith("FROM "):
                    evidence.append(f"Container base image updated: {l}")
                    risks.append(f"Base image update ({l}) alters the runtime environment and OS libraries.")
                elif l.startswith("RUN ") and any(pkg in l for pkg in ("npm", "yarn", "pip", "apk", "apt")):
                    evidence.append(f"Container dependency install command: {l}")
                    if "--omit=dev" in l:
                        risks.append("Using '--omit=dev' in container build omits devDependencies needed during build phases.")
                elif l.startswith("EXPOSE "):
                    evidence.append(f"Exposed container port: {l}")
                elif l.startswith("ENTRYPOINT ") or l.startswith("CMD "):
                    evidence.append(f"Container runtime entrypoint: {l}")
                    risks.append("Altered entrypoint or command changes how the container executes at runtime.")
                elif l.startswith("HEALTHCHECK "):
                    evidence.append(f"Container healthcheck: {l}")
            for l in deleted_lines:
                if l.startswith("ARG "):
                    evidence.append(f"Removed build argument: {l}")
            if not evidence:
                evidence.append(f"Modified container build instructions in {base_name}.")
            validations.append(f"Run 'docker build -t {base_name.lower()}-test -f {p_norm} .' to verify clean build.")
            validations.append("Execute container smoke test verifying clean startup and health check response.")

        elif "compose" in base_lower:
            classification_reason = f"Identified multi-container Compose orchestration manifest ({base_name})."
            for l in added_lines:
                if "healthcheck:" in l or ("test:" in l and ("wget" in l or "curl" in l)):
                    evidence.append(f"Service health check definition: {l}")
                elif "depends_on:" in l or "service_healthy" in l:
                    evidence.append(f"Service dependency ordering condition: {l}")
                    risks.append("Service startup depends on healthy state; misconfigured healthchecks will prevent container startup.")
                elif "ports:" in l or re.match(r'^\d+:\d+', l):
                    evidence.append(f"Port mapping: {l}")
                elif "environment:" in l or "env_file:" in l:
                    evidence.append(f"Environment variable mapping: {l}")
            if not evidence:
                evidence.append(f"Modified multi-service orchestration in {base_name}.")
            validations.append("Run 'docker compose config' to validate syntax and environment variable interpolation.")
            validations.append("Execute 'docker compose up -d' in a staging sandbox and verify service health transitions.")

        else:  # .dockerignore
            classification_reason = f"Identified Docker build context filter ({base_name})."
            evidence.append(f"Modified build context exclusion patterns in {base_name}.")
            validations.append("Verify that necessary build files are not accidentally excluded from the container context.")

        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 2. CI / Build Workflow: GitHub Actions, GitLab CI, etc.
    if (
        "/.github/workflows/" in p_lower
        or p_lower.startswith(".github/workflows/")
        or base_lower in (".gitlab-ci.yml", ".gitlab-ci.yaml", "jenkinsfile", ".travis.yml")
        or "/.circleci/" in p_lower
    ):
        category = CATEGORY_CI_WORKFLOW
        classification_reason = f"Identified continuous integration workflow pipeline ({base_name})."
        for l in added_lines:
            if "node-version:" in l or "python-version:" in l or "go-version:" in l:
                evidence.append(f"CI runtime toolchain version: {l}")
                risks.append(f"Runtime version change ({l}) may introduce toolchain incompatibilities in CI.")
            elif "run:" in l and any(k in l for k in ("npm", "yarn", "pip", "pytest", "eslint", "test")):
                evidence.append(f"CI execution command: {l}")
                if "eslint" in raw_diff_text and "--omit=dev" in l:
                    risks.append("Running '--omit=dev' in CI workflow omits devDependencies, which will cause 'eslint' to fail if not globally installed.")
            elif "runs-on:" in l:
                evidence.append(f"CI runner operating system: {l}")
        if not evidence:
            evidence.append(f"Modified automated CI pipeline workflow in {base_name}.")
        validations.append(f"Run actionlint or CI syntax validation on {p_norm}.")
        validations.append("Test workflow steps in an isolated environment to verify dependencies and linters pass.")
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 3. Configuration Template: .env.example, .env.template, config schemas
    if (
        base_lower in (".env.example", ".env.template", ".env.sample", "env.example", "env.template", "env.sample")
        or base_lower.endswith(".env.example")
        or base_lower.endswith(".env.template")
        or base_lower in ("config.example.json", "config.schema.json")
    ):
        category = CATEGORY_CONFIG_TEMPLATE
        classification_reason = f"Identified configuration template or environment schema ({base_name})."
        var_keys = set()
        for l in added_lines + deleted_lines:
            m = re.match(r'^#?\s*([A-Z0-9_]{3,})\s*=', l)
            if m:
                var_keys.add(m.group(1))
        if var_keys:
            evidence.append(f"Altered environment configuration keys: {', '.join(sorted(var_keys))}.")
            risks.append(f"Environment variables ({', '.join(sorted(var_keys))}) modified; missing variables in production will cause runtime startup failures.")
        else:
            evidence.append(f"Modified configuration documentation/defaults in {base_name}.")
        validations.append(f"Audit {base_name} against production environment configuration and deployment templates.")
        validations.append("Verify application initialization handles missing or optional environment variables gracefully.")
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 4. Deployment Script: *.sh, *.bash, *.zsh, scripts/*
    if (
        base_lower.endswith((".sh", ".bash", ".zsh"))
        or p_lower.startswith("scripts/")
        or "/scripts/" in p_lower
        or p_lower.startswith("bin/")
    ):
        category = CATEGORY_DEPLOYMENT_SCRIPT
        classification_reason = f"Identified executable deployment or automation script ({base_name})."
        commands_found = []
        for cmd in ("docker", "docker compose", "openssl", "git", "curl", "wget", "chmod", "systemctl"):
            if re.search(r'\b' + re.escape(cmd) + r'\b', raw_diff_text):
                commands_found.append(cmd)
        if commands_found:
            evidence.append(f"Script invokes host utilities: {', '.join(commands_found)}.")
            risks.append(f"Script executes host commands ({', '.join(commands_found)}) with ambient system privileges.")
        if diff_file.get("change_type") == "added":
            evidence.append(f"New executable script added ({len(diff_file.get('modified_lines', []))} lines).")
        validations.append(f"Run 'bash -n {p_norm}' or 'shellcheck {p_norm}' to verify script syntax.")
        validations.append("Execute script strictly in an isolated container/sandbox, never with elevated host privileges.")
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 5. Package Dependency: package.json, requirements.txt, lockfiles
    if base_lower in (
        "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
        "requirements.txt", "pipfile", "pipfile.lock", "pyproject.toml",
        "go.mod", "go.sum", "cargo.toml", "cargo.lock"
    ):
        category = CATEGORY_PACKAGE_DEPENDENCY
        classification_reason = f"Identified package manifest or dependency lockfile ({base_name})."
        evidence.append(f"Package dependency manifest modified ({base_name}).")
        risks.append("Altered dependency tree may introduce transitive version drift or supply chain vulnerabilities.")
        validations.append("Run clean dependency installation ('npm ci' / 'yarn install --frozen-lockfile') to verify lockfile integrity.")
        validations.append("Execute package security audit ('npm audit' / 'safety check').")
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 6. Compiler / Build Config: tsconfig, next.config, etc.
    if (
        base_lower in (
            "next.config.js", "next.config.mjs", "next.config.ts",
            "webpack.config.js", "vite.config.js", "vite.config.ts",
            "tailwind.config.js", "tailwind.config.ts"
        )
        or base_lower == "tsconfig.json"
        or base_lower.startswith("tsconfig.")
    ):
        category = CATEGORY_COMPILER_BUILD_CONFIG
        classification_reason = f"Identified compiler or build tooling configuration ({base_name})."
        evidence.append(f"Modified build tooling and compilation rules in {base_name}.")
        risks.append("Compiler configuration changes alter typechecking strictness, target outputs, or bundler plugins.")
        validations.append("Run full TypeScript typecheck ('npx tsc --noEmit') across the entire repository.")
        validations.append("Execute production build ('npm run build') to verify bundler compatibility.")
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 7. API Route / Endpoint: pages/api, app/api, routes, controllers
    if (
        "pages/api/" in p_lower
        or "app/api/" in p_lower
        or "/routes/" in p_lower
        or p_lower.startswith("routes/")
        or "/controllers/" in p_lower
        or p_lower.startswith("controllers/")
        or ENTRY_POINT_PATTERN.search(p_norm)
    ):
        category = CATEGORY_API_ROUTE
        classification_reason = f"Identified HTTP API route or application entry point ({base_name})."
        if "mongoose" in raw_diff_text or "db" in raw_diff_text:
            evidence.append("API endpoint interacts with database connection.")
        if "res.status(" in raw_diff_text or "Response(" in raw_diff_text:
            evidence.append("Endpoint defines custom HTTP response status codes.")
        if not evidence:
            evidence.append(f"API route handler modified in {base_name}.")
        risks.append("Publicly accessible endpoint; unauthorized access or unhandled exceptions will impact consumers.")
        validations.append(f"Add automated integration tests for route handler ({p_norm}).")
        validations.append("Verify error handling returns structured error responses (e.g. HTTP 500/400).")
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 8. Shared Type Contract: models, types, interfaces, *.d.ts
    if (
        "/models/" in p_lower
        or p_lower.startswith("models/")
        or "/types/" in p_lower
        or p_lower.startswith("types/")
        or base_lower.endswith(".d.ts")
    ):
        category = CATEGORY_SHARED_TYPE
        classification_reason = f"Identified shared data model or TypeScript type definition ({base_name})."
        evidence.append(f"Shared type/contract modified in {base_name}.")
        risks.append("Changes to shared type interfaces may break downstream consumers and data deserialization.")
        validations.append("Verify TypeScript compilation and test all downstream modules importing this interface.")
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": classification_reason,
            "evidence_details": evidence,
            "operational_risks": risks,
            "recommended_validations": validations
        }

    # 9. Stylesheet & Static Assets
    if base_lower.endswith((".css", ".scss", ".sass", ".less", ".svg", ".png", ".jpg", ".jpeg", ".ico", ".webp")):
        category = CATEGORY_STYLESHEET_ASSET
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": f"Identified static styling or asset file ({base_name}).",
            "evidence_details": [f"Static presentation asset modified ({base_name})."],
            "operational_risks": [],
            "recommended_validations": ["Perform visual regression check on affected UI pages."]
        }

    # 10. Documentation
    if (
        base_lower.endswith((".md", ".txt", ".rst"))
        or base_lower in ("license", "license.md", "license.txt", "notice")
        or p_lower.startswith("docs/")
        or "/docs/" in p_lower
    ):
        category = CATEGORY_DOCUMENTATION
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": f"Identified project documentation ({base_name}).",
            "evidence_details": [f"Documentation updated in {base_name}."],
            "operational_risks": [],
            "recommended_validations": ["Check markdown syntax and documentation link integrity."]
        }

    # 11. Application Code: default for source code
    if base_lower.endswith((".ts", ".tsx", ".js", ".jsx", ".py", ".go", ".rs", ".java", ".c", ".cpp")):
        category = CATEGORY_APPLICATION_CODE
        return {
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "classification_reason": f"Identified application source code file ({base_name}).",
            "evidence_details": [f"Application source logic modified in {base_name}."],
            "operational_risks": ["Application logic changes require unit and integration testing."],
            "recommended_validations": ["Run relevant test suites exercising modified functions and classes."]
        }

    # 12. Unknown
    return {
        "category": CATEGORY_UNKNOWN,
        "category_label": CATEGORY_LABELS[CATEGORY_UNKNOWN],
        "classification_reason": f"Unrecognized file format or path pattern ({base_name}).",
        "evidence_details": [f"Change detected in unclassified file: {p_norm}."],
        "operational_risks": ["File type is not covered by automated AST or infrastructure classifiers."],
        "recommended_validations": ["Manually review change details and verify expected behavior."]
    }


def generate_verification_recommendations(
    changed_files: List[dict],
    risk_info: dict,
    suggested_tests: List[dict]
) -> List[dict]:
    """
    Produces concrete, evidence-based verification recommendations based on the actual
    files and change patterns detected in the diff.
    Clearly marks recommendations as suggested/recommended (never executed automatically).
    """
    recommendations: List[dict] = []

    # 1. Container recommendations
    container_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_CONTAINER_INFRA]
    if container_files:
        dockerfiles = [p for p in container_files if "dockerfile" in p.lower() or "containerfile" in p.lower()]
        compose_files = [p for p in container_files if "compose" in p.lower()]
        dockerignore_files = [p for p in container_files if ".dockerignore" in p.lower()]

        if dockerfiles:
            recommendations.append({
                "category": "container",
                "title": "Validate Dockerfile Build & Container Startup",
                "description": f"Execute 'docker build -t app-test -f {dockerfiles[0]} .' and verify container startup in an isolated Docker runtime.",
                "target_files": dockerfiles,
                "status": "recommended_not_executed",
                "execution_notes": "Analysis-only: Automatic execution of container builds is disabled for safety."
            })
        if compose_files:
            recommendations.append({
                "category": "compose",
                "title": "Validate Docker Compose Config & Service Health",
                "description": f"Execute 'docker compose config' on {', '.join(compose_files)} to validate syntax, port bindings, health checks, and service dependency ordering.",
                "target_files": compose_files,
                "status": "recommended_not_executed",
                "execution_notes": "Analysis-only: Automatic execution of container services is disabled for safety."
            })
        if dockerignore_files and not dockerfiles:
            recommendations.append({
                "category": "container",
                "title": "Verify Docker Build Context Filtering",
                "description": f"Check {dockerignore_files[0]} to confirm necessary source files remain included and sensitive files are excluded.",
                "target_files": dockerignore_files,
                "status": "recommended_not_executed",
                "execution_notes": "Analysis-only: Context audit recommended."
            })

    # 2. CI / Workflow recommendations
    ci_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_CI_WORKFLOW]
    if ci_files:
        recommendations.append({
            "category": "ci_workflow",
            "title": "Verify CI Workflow Syntax & Toolchain Gates",
            "description": f"Validate workflow syntax on {', '.join(ci_files)} (e.g. using actionlint) and verify that dependency installation (e.g. --omit=dev) does not break linter steps.",
            "target_files": ci_files,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Automatic workflow execution disabled."
        })

    # 3. Deployment Script recommendations
    script_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_DEPLOYMENT_SCRIPT]
    if script_files:
        recommendations.append({
            "category": "deployment_script",
            "title": "Static Shell Script Syntax & Safety Check",
            "description": f"Run 'bash -n {script_files[0]}' or 'shellcheck {script_files[0]}' in an isolated environment. Verify prerequisites check and safe key generation.",
            "target_files": script_files,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Untrusted shell scripts are never executed automatically."
        })

    # 4. Configuration Template recommendations
    config_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_CONFIG_TEMPLATE]
    if config_files:
        recommendations.append({
            "category": "configuration",
            "title": "Verify Environment Variable Schema & Consistency",
            "description": f"Audit environment keys in {', '.join(config_files)} against application configuration loaders, Dockerfile ARGs, and Compose environment blocks.",
            "target_files": config_files,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Configuration schema audit recommended."
        })

    # 5. Package Dependency recommendations
    pkg_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_PACKAGE_DEPENDENCY]
    if pkg_files:
        recommendations.append({
            "category": "package_dependency",
            "title": "Clean Dependency Installation & Lockfile Audit",
            "description": f"Verify clean dependency installation and run security vulnerability audit on {', '.join(pkg_files)}.",
            "target_files": pkg_files,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Dependency installation audit recommended."
        })

    # 6. Compiler / Build Config recommendations
    build_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_COMPILER_BUILD_CONFIG]
    if build_files:
        recommendations.append({
            "category": "type_check",
            "title": "Repository Typecheck & Build Validation",
            "description": f"Run 'npx tsc --noEmit' and production build ('npm run build') following configuration changes in {', '.join(build_files)}.",
            "target_files": build_files,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Automated compiler execution disabled."
        })

    # 7. API Route recommendations
    api_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_API_ROUTE]
    if api_files:
        recommendations.append({
            "category": "api_endpoint",
            "title": "Automated Endpoint Health & Response Validation",
            "description": f"Add automated unit/integration test coverage for {', '.join(api_files)}, verifying valid request handling and database error status codes.",
            "target_files": api_files,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Endpoint test recommended."
        })

    # 8. Shared Type Contract recommendations
    type_files = [f["path"] for f in changed_files if f.get("category") == CATEGORY_SHARED_TYPE or f.get("is_public_api_modified")]
    if type_files:
        recommendations.append({
            "category": "type_check",
            "title": "Downstream Consumer Contract Verification",
            "description": f"Verify TypeScript type check across all downstream consumers of modified interfaces in {', '.join([p.split('/')[-1] for p in type_files[:3]])}.",
            "target_files": type_files,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Downstream contract check recommended."
        })

    # 9. Identified Downstream Test Suites
    if suggested_tests:
        test_paths = [t["path"] for t in suggested_tests]
        recommendations.append({
            "category": "test_suite",
            "title": f"Execute Downstream Test Suites ({len(suggested_tests)})",
            "description": f"Run the {len(suggested_tests)} test suite(s) identified in the blast radius: {', '.join([p.split('/')[-1] for p in test_paths[:4]])}.",
            "target_files": test_paths,
            "status": "recommended_not_executed",
            "execution_notes": "Analysis-only: Test suites identified but not automatically executed."
        })

    return recommendations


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
    Separates Code Dependency Impact and Operational Infrastructure Risk dimensions,
    ensuring factor contributions mathematically reconcile with the displayed score.
    Produces: CRITICAL, HIGH, MEDIUM, or LOW with explicit scoring factors.
    """
    code_factors = []
    operational_factors = []

    # -----------------
    # DIMENSION 1: Code Dependency Impact
    # -----------------
    # Factor 1: Blast Radius Size (Direct)
    if direct_dependents_count >= 8:
        code_factors.append({
            "factor": "Blast Radius (Direct)",
            "points": 40,
            "reason": f"Broad direct blast radius ({direct_dependents_count} directly dependent files)",
            "dimension": "code"
        })
    elif direct_dependents_count >= 3:
        code_factors.append({
            "factor": "Blast Radius (Direct)",
            "points": 25,
            "reason": f"Moderate direct blast radius ({direct_dependents_count} directly dependent files)",
            "dimension": "code"
        })
    elif direct_dependents_count > 0:
        code_factors.append({
            "factor": "Blast Radius (Direct)",
            "points": 10,
            "reason": f"Narrow direct blast radius ({direct_dependents_count} directly dependent files)",
            "dimension": "code"
        })

    # Factor 2: Transitive Propagation
    if transitive_dependents_count > 0:
        trans_pts = min(20, transitive_dependents_count * 5)
        code_factors.append({
            "factor": "Transitive Propagation",
            "points": trans_pts,
            "reason": f"Propagates to {transitive_dependents_count} downstream transitive files across multiple hops",
            "dimension": "code"
        })

    # Factor 3: Exported Contract & Shared Types Modified
    deleted_files = [f for f in changed_files if f.get("change_type") == "deleted"]
    if deleted_files:
        code_factors.append({
            "factor": "File Deletion",
            "points": 35,
            "reason": f"{len(deleted_files)} file(s) deleted; existing imports are at immediate risk of breakage",
            "dimension": "code"
        })
    elif is_any_public_api_modified:
        code_factors.append({
            "factor": "Exported Contract Modified",
            "points": 25,
            "reason": "Change touches exported symbols, public APIs, or shared type definitions",
            "dimension": "code"
        })

    # Factor 4: Application Entry Points & API Routes Affected (from code blast radius)
    code_entry_points = [p for p in entry_points_affected if not any(
        f.get("path") == p and f.get("category") == CATEGORY_API_ROUTE for f in changed_files
    )]
    if code_entry_points:
        code_factors.append({
            "factor": "Entry Points / Routes Affected",
            "points": 20,
            "reason": f"Blast radius touches {len(code_entry_points)} entry points or API routes: {', '.join([p.split('/')[-1] for p in code_entry_points[:3]])}",
            "dimension": "code"
        })

    # Factor 5: Test Coverage Presence
    if total_blast_radius > 0:
        if len(suggested_tests) == 0:
            code_factors.append({
                "factor": "Test Coverage Gap",
                "points": 15,
                "reason": "No downstream test suites detected to catch regressions in the blast radius",
                "dimension": "code"
            })
        else:
            code_factors.append({
                "factor": "Test Suites Available",
                "points": -10,
                "reason": f"{len(suggested_tests)} downstream test suite(s) available to verify changes",
                "dimension": "code"
            })

    # Factor 6: Unresolved / Dynamic Dependency Uncertainty
    if has_unresolved_dependencies:
        code_factors.append({
            "factor": "Unresolved Dependency Uncertainty",
            "points": 10,
            "reason": "Dynamic or unresolvable imports detected; actual blast radius could extend beyond static graph",
            "dimension": "code"
        })

    # -----------------
    # DIMENSION 2: Operational Infrastructure Risk
    # -----------------
    categories_present = {f.get("category") for f in changed_files}

    # Operational Factor 1: Container Infrastructure Modified
    container_files = [f for f in changed_files if f.get("category") == CATEGORY_CONTAINER_INFRA]
    if container_files:
        has_runtime_or_compose = any(
            "dockerfile" in f["path"].lower() or "compose" in f["path"].lower() or "containerfile" in f["path"].lower()
            for f in container_files
        )
        if has_runtime_or_compose:
            operational_factors.append({
                "factor": "Container Infrastructure Modified",
                "points": 20,
                "reason": f"Dockerfile or Compose manifest modified ({len(container_files)} file(s)); container runtime, ports, or healthchecks altered",
                "dimension": "operational"
            })
        else:
            operational_factors.append({
                "factor": "Container Infrastructure Modified",
                "points": 10,
                "reason": f"Container build context or configuration modified ({len(container_files)} file(s))",
                "dimension": "operational"
            })

    # Operational Factor 2: CI / Build Workflow Modified
    ci_files = [f for f in changed_files if f.get("category") == CATEGORY_CI_WORKFLOW]
    if ci_files:
        operational_factors.append({
            "factor": "CI / Build Workflow Modified",
            "points": 15,
            "reason": f"GitHub Actions or CI pipeline modified ({len(ci_files)} workflow(s)); verification gates or runner environments altered",
            "dimension": "operational"
        })

    # Operational Factor 3: Deployment / Shell Script Added or Modified
    script_files = [f for f in changed_files if f.get("category") == CATEGORY_DEPLOYMENT_SCRIPT]
    if script_files:
        operational_factors.append({
            "factor": "Deployment / Shell Script Added",
            "points": 15,
            "reason": f"Executable shell script added or altered ({len(script_files)} script(s)); executes host commands and manages environment credentials",
            "dimension": "operational"
        })

    # Operational Factor 4: Environment & Configuration Template Modified
    config_files = [f for f in changed_files if f.get("category") == CATEGORY_CONFIG_TEMPLATE]
    if config_files:
        operational_factors.append({
            "factor": "Configuration Template Modified",
            "points": 10,
            "reason": f"Environment variable template altered ({len(config_files)} file(s)); configuration schemas and required environment variables modified",
            "dimension": "operational"
        })

    # Operational Factor 5: Package Dependency Manifest Modified
    pkg_files = [f for f in changed_files if f.get("category") == CATEGORY_PACKAGE_DEPENDENCY]
    if pkg_files:
        operational_factors.append({
            "factor": "Package Dependency Modified",
            "points": 15,
            "reason": f"Dependency manifest altered ({len(pkg_files)} file(s)); external package tree or lockfile modified",
            "dimension": "operational"
        })

    # Operational Factor 6: Compiler & Build Tooling Modified
    build_files = [f for f in changed_files if f.get("category") == CATEGORY_COMPILER_BUILD_CONFIG]
    if build_files:
        operational_factors.append({
            "factor": "Compiler / Build Tooling Modified",
            "points": 15,
            "reason": f"TypeScript or bundler configuration altered ({len(build_files)} file(s)); compilation options or build plugins modified",
            "dimension": "operational"
        })

    # Operational Factor 7: New Unbacked API Endpoint / Production Route
    api_files = [f for f in changed_files if f.get("category") == CATEGORY_API_ROUTE]
    if api_files:
        has_tests = any(
            any(api_f["path"] in t["reason"] or api_f["path"].split("/")[-1] in t["path"] for t in suggested_tests)
            for api_f in api_files
        )
        if not has_tests:
            operational_factors.append({
                "factor": "Unbacked API Route Added",
                "points": 15,
                "reason": f"New or modified API route ({len(api_files)} endpoint(s): {', '.join([p['path'].split('/')[-1] for p in api_files[:2]])}) without automated test suite",
                "dimension": "operational"
            })

    # -----------------
    # Compute Sub-dimension Scores
    # -----------------
    code_raw_score = sum(f["points"] for f in code_factors)
    code_impact_score = max(0, min(100, code_raw_score))

    if code_impact_score >= 70:
        code_impact_level = "CRITICAL"
    elif code_impact_score >= 45:
        code_impact_level = "HIGH"
    elif code_impact_score >= 25 or is_any_public_api_modified:
        code_impact_level = "MEDIUM"
    else:
        code_impact_level = "LOW"

    operational_raw_score = sum(f["points"] for f in operational_factors)
    operational_risk_score = max(0, min(100, operational_raw_score))

    if operational_risk_score >= 70:
        operational_risk_level = "CRITICAL"
    elif operational_risk_score >= 45:
        operational_risk_level = "HIGH"
    elif operational_risk_score >= 25:
        operational_risk_level = "MEDIUM"
    else:
        operational_risk_level = "LOW"

    # -----------------
    # Overall Reconciliation & Scaling
    # -----------------
    overall_raw_score = code_raw_score + operational_raw_score
    final_score = max(0, min(100, overall_raw_score))

    factors = []
    for f in code_factors:
        factors.append(f)
    for f in operational_factors:
        factors.append(f)

    # Scale boundary normalization to ensure displayed factors sum mathematically to final_score
    if overall_raw_score > 100:
        capping_pts = 100 - overall_raw_score
        factors.append({
            "factor": "Scale Boundary (Capped at 100)",
            "points": capping_pts,
            "reason": f"Cumulative raw risk points ({overall_raw_score} pts) exceed maximum heuristic index scale; capped at 100.",
            "dimension": "boundary"
        })
    elif overall_raw_score < 0:
        flooring_pts = -overall_raw_score
        factors.append({
            "factor": "Scale Boundary (Floored at 0)",
            "points": flooring_pts,
            "reason": f"Cumulative raw risk points ({overall_raw_score} pts) fell below 0; floored at 0.",
            "dimension": "boundary"
        })

    # Classification logic
    if final_score >= 70:
        risk_level = "CRITICAL"
        explanation = (
            f"Critical heuristic risk priority (Score: {final_score}/100): "
            f"Substantial code blast radius or high-impact operational changes detected. "
            f"[Code Impact: {code_impact_score}/100 {code_impact_level}, Operational Risk: {operational_risk_score}/100 {operational_risk_level}]."
        )
    elif final_score >= 45:
        risk_level = "HIGH"
        explanation = (
            f"High heuristic risk priority (Score: {final_score}/100): "
            f"Elevated risk affecting infrastructure, configuration, or multiple dependent code components. "
            f"[Code Impact: {code_impact_score}/100 {code_impact_level}, Operational Risk: {operational_risk_score}/100 {operational_risk_level}]."
        )
    elif final_score >= 25 or is_any_public_api_modified or has_unresolved_dependencies or operational_risk_score >= 20:
        risk_level = "MEDIUM"
        explanation = (
            f"Moderate heuristic risk priority (Score: {final_score}/100): "
            f"Changes touch public contracts, configuration templates, or isolated operational components. "
            f"[Code Impact: {code_impact_score}/100 {code_impact_level}, Operational Risk: {operational_risk_score}/100 {operational_risk_level}]."
        )
    else:
        risk_level = "LOW"
        explanation = (
            f"Low heuristic risk priority (Score: {final_score}/100): "
            f"Minimal downstream code impact and no sensitive infrastructure modifications. "
            f"[Code Impact: {code_impact_score}/100 {code_impact_level}, Operational Risk: {operational_risk_score}/100 {operational_risk_level}]."
        )

    return {
        "risk_level": risk_level,
        "score": final_score,
        "raw_score": overall_raw_score,
        "code_impact_score": code_impact_score,
        "code_impact_level": code_impact_level,
        "operational_risk_score": operational_risk_score,
        "operational_risk_level": operational_risk_level,
        "factors": factors,
        "explanation": explanation,
        "summary_headline": explanation,
        "dimensions": {
            "code_dependency": {
                "score": code_impact_score,
                "level": code_impact_level,
                "raw_score": code_raw_score,
                "factors_count": len(code_factors),
                "direct_dependents": direct_dependents_count,
                "transitive_dependents": transitive_dependents_count,
                "total_blast_radius": total_blast_radius
            },
            "operational_infrastructure": {
                "score": operational_risk_score,
                "level": operational_risk_level,
                "raw_score": operational_raw_score,
                "factors_count": len(operational_factors),
                "categories": sorted(list(categories_present))
            }
        }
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
        cat_lbl = cf.get("category_label")
        if syms:
            sym_details.append(f"{cf['path'].split('/')[-1]} ({', '.join(syms)})")
        elif cat_lbl and cat_lbl != "Application Code":
            sym_details.append(f"{cf['path'].split('/')[-1]} [{cat_lbl}]")
        else:
            sym_details.append(cf['path'].split('/')[-1])

    summary = (
        f"Proposed changes affect {len(changed_files)} file(s) [{', '.join(sym_details)}], "
        f"producing an impact blast radius across {len(merged_dependents)} downstream dependent file(s). "
        f"Overall risk is classified as {risk_info['risk_level']} (Score: {risk_info['score']}/100, "
        f"Code Impact: {risk_info.get('code_impact_score', 0)}/100, Operational Risk: {risk_info.get('operational_risk_score', 0)}/100)."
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
        for r in cf.get("operational_risks", []):
            breaking_risks.append(f"[{cf.get('category_label', 'Operational Risk')}] {r}")

    component_impacts = []
    for d in merged_dependents[:8]:
        causes = [f"`{c['changed_file'].split('/')[-1]}`" for c in d.get("caused_by", [])]
        cause_str = ", ".join(causes) or "modified modules"
        rel = d.get("relationship", "direct")
        depth = d.get("min_depth", 1)
        component_impacts.append({
            "component": d["path"],
            "risk": f"{rel.capitalize()} dependent (depth {depth}) consuming {cause_str}."
        })

    for cf in changed_files:
        if cf.get("category") in (CATEGORY_CONTAINER_INFRA, CATEGORY_CI_WORKFLOW, CATEGORY_DEPLOYMENT_SCRIPT, CATEGORY_CONFIG_TEMPLATE):
            component_impacts.append({
                "component": cf["path"],
                "risk": f"{cf.get('category_label', 'Infrastructure')}: {'; '.join(cf.get('evidence_details', ['Configuration modified']))}"
            })

    verification_checklist = []
    if suggested_tests:
        test_names = [t["path"].split("/")[-1] for t in suggested_tests]
        verification_checklist.append(f"Execute relevant repository test suite(s): {', '.join(test_names)}.")
    elif merged_dependents:
        verification_checklist.append("No automated test suite directly imports the modified modules; manual verification is recommended.")

    for cf in changed_files:
        for val in cf.get("recommended_validations", []):
            if val not in verification_checklist:
                verification_checklist.append(val)

    if merged_dependents:
        verification_checklist.append(f"Verify TypeScript type check and compilation across {len(merged_dependents)} affected downstream files.")

    val_notes = None
    if validation_errors:
        val_notes = f"AI explanation was rejected and replaced with static analysis due to evidence-alignment check: {'; '.join(validation_errors)}"

    return {
        "change_set_id": change_set_id,
        "summary": summary,
        "breaking_risks": breaking_risks or ["No immediate exported contract breaks or operational risks identified by static analysis."],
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
    all_repo_ast: Optional[Dict[str, dict]] = None,
    user_id: Optional[uuid.UUID] = None,
    repository_id: Optional[uuid.UUID] = None,
) -> Optional[dict]:
    """
    Generates an executive, evidence-backed change set explanation via Gemini-3.8-Flash.
    Validates returned explanation against static evidence and falls back safely on misalignment.
    """
    if not settings.GEMINI_API_KEY or getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
        return generate_fallback_static_explanation(
            change_set_id=change_set_id,
            changed_files=changed_files,
            merged_dependents=merged_dependents,
            risk_info=risk_info,
            suggested_tests=suggested_tests,
            validation_status="fallback_kill_switch_active" if getattr(settings, "AI_SPENDING_KILL_SWITCH", False) else "fallback_gemini_unavailable"
        )

    # Machine-readable evidence passed into prompt
    machine_changes = [
        {
            "file": f["path"],
            "category": f.get("category", "application_code"),
            "category_label": f.get("category_label", "Application Code"),
            "change_type": f["change_type"],
            "changed_symbols": f.get("changed_symbols", []),
            "is_public_api_modified": f.get("is_public_api_modified", False),
            "evidence_details": f.get("evidence_details", []),
            "operational_risks": f.get("operational_risks", [])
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
3. Every item in 'component_impacts' MUST reference either one of the changed files or one of the confirmed downstream dependents.
4. DO NOT invent unverified dependencies, external files, or fake test results.
5. If changes affect infrastructure (Docker, Compose), CI workflows, shell scripts, or environment configuration, address those operational risks and recommended validation steps alongside code dependencies.
6. DO NOT claim that recommended checks or tests were actually executed; all checks are recommendations.

PROPOSED_CHANGES:
{json.dumps(machine_changes, indent=2)}

STATIC_BLAST_RADIUS ({len(merged_dependents)} affected files):
{json.dumps(machine_dependents, indent=2)}

DETERMINISTIC_RISK:
- Overall Level: {risk_info['risk_level']} (Overall Score: {risk_info['score']}/100)
- Code Impact: {risk_info.get('code_impact_level', 'LOW')} ({risk_info.get('code_impact_score', 0)}/100)
- Operational Risk: {risk_info.get('operational_risk_level', 'LOW')} ({risk_info.get('operational_risk_score', 0)}/100)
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
                contents=p,
                user_id=user_id,
                repository_id=repository_id,
            )
            cleaned = raw.strip()
            if cleaned.startswith("```json"):
                cleaned = cleaned[7:]
            elif cleaned.startswith("```"):
                cleaned = cleaned[3:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            return json.loads(cleaned.strip())
        except QuotaExceeded:
            raise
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

        # Evidence-based classification
        file_obj = file_map_by_path.get(effective_path)
        content_snippet = file_obj.content[:2000] if file_obj and file_obj.content else None
        classification = classify_changed_file(
            file_path=effective_path,
            diff_file=cf,
            file_content=content_snippet
        )

        normalized_changed_files.append({
            "path": effective_path,
            "change_type": cf.get("change_type", "modified"),
            "changed_symbols": changed_syms,
            "modified_lines_count": len(cf.get("modified_lines", [])),
            "is_public_api_modified": is_api_mod,
            "diff_snippet": cf.get("diff_snippet"),
            "category": classification["category"],
            "category_label": classification["category_label"],
            "classification_reason": classification["classification_reason"],
            "evidence_details": classification["evidence_details"],
            "operational_risks": classification["operational_risks"],
            "recommended_validations": classification["recommended_validations"]
        })

    # 8. Compute Combined Blast Radius Across All Changed Files
    # Map: affected_file_path -> MergedDependentRecord
    merged_map: Dict[str, dict] = {}
    suggested_tests_map: Dict[str, dict] = {}
    entry_points_affected_set: Set[str] = set()

    changed_paths_set = {f["path"] for f in normalized_changed_files}

    # Detect if changed files themselves are entry points or API routes
    for cf in normalized_changed_files:
        if ENTRY_POINT_PATTERN.search(cf["path"]) or cf.get("category") == CATEGORY_API_ROUTE:
            entry_points_affected_set.add(cf["path"])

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

    # 11. Verification Recommendations Engine
    verification_recommendations = generate_verification_recommendations(
        changed_files=normalized_changed_files,
        risk_info=risk_info,
        suggested_tests=suggested_tests
    )

    # 12. AI Grounded Explanation
    ai_explanation = None
    if include_ai_explanation:
        quota_message = None
        try:
            ai_explanation = await generate_change_set_explanation(
                change_set_id=change_set_id,
                changed_files=normalized_changed_files,
                merged_dependents=merged_dependents,
                risk_info=risk_info,
                suggested_tests=suggested_tests,
                all_repo_ast=parsed_analysis,
                user_id=user_id,
                repository_id=repo.id,
            )
        except QuotaExceeded as exc:
            quota_message = exc.detail
            ai_explanation = generate_fallback_static_explanation(
                change_set_id, normalized_changed_files, merged_dependents,
                risk_info, suggested_tests, validation_status="fallback_gemini_unavailable",
            )
            ai_explanation["validation_notes"] = exc.detail

    # 13. Compile Limitations
    limitations = [
        "Static analysis is limited to repository-internal files. Third-party package side-effects are not tracked.",
        "Dynamic imports with non-literal string expressions cannot be statically resolved.",
        "Suggested tests and verification checks are recommendations; untrusted scripts/builds are NOT executed automatically.",
        "Absence of static dependency does not guarantee zero operational impact (e.g. Docker, Compose, and CI configs are assessed separately)."
    ]
    if include_ai_explanation:
        if quota_message:
            limitations.append(quota_message)
        if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
            limitations.append("AI explanation fell back to static analysis because the AI spending kill switch is active.")
        elif not settings.GEMINI_API_KEY:
            limitations.append("AI explanation was skipped because GEMINI_API_KEY is not configured.")

    max_depth_reached = max([d["min_depth"] for d in merged_dependents], default=0)

    # 14. Evaluate Configured Repository Review Policies
    from app.models.policy import RepositoryPolicy
    from app.services.policy_service import evaluate_policies_against_analysis

    policy_stmt = select(RepositoryPolicy).where(RepositoryPolicy.repository_id == repo.id)
    policies = (await db.execute(policy_stmt)).scalars().all()
    policy_evaluation_dict = None
    if policies:
        evaluation = evaluate_policies_against_analysis(
            policies=policies,
            analysis={
                "repository_id": str(repo.id),
                "risk_prioritization": risk_info,
                "changed_files": normalized_changed_files,
                "summary": {
                    "changed_files_count": len(normalized_changed_files),
                    "total_blast_radius": total_blast,
                },
                "unresolved_dependencies": unresolved_dependencies,
                "suggested_tests": suggested_tests,
                "verification_recommendations": verification_recommendations,
                "analysis_completeness": "complete"
            },
            is_authoritative=False,
            evaluation_mode="change_set_preview",
            target_commit_sha=repo.commit_sha
        )
        policy_evaluation_dict = evaluation.model_dump()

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
        "limitations": limitations,
        "verification_recommendations": verification_recommendations,
        "executed_checks": [],
        "checks_execution_policy": "analysis_only_untrusted_execution_blocked",
        "policy_evaluation": policy_evaluation_dict
    }
