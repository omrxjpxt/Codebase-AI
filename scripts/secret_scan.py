#!/usr/bin/env python3
"""
CodeBase AI — Secret Scanner Script
Scans staged Git changes or specified files for credentials, high-entropy secrets, and private keys.
Used by the local pre-commit hook and CI pipeline as a secondary or standalone defense.
Never prints raw secret values in output.
"""

import sys
import os
import re
import subprocess
import math
from typing import List, Tuple

# Suspicious key variable names assigned high-entropy or token values
SENSITIVE_VAR_RE = re.compile(
    r'(?i)(api[_-]?key|secret|password|token|encryption[_-]?key|auth|bearer)\s*[:=]\s*["\x27]([^"\x27]{16,})["\x27]'
)

SECRET_PATTERNS = [
    ("GitHub Personal Access Token", re.compile(r'\bghp_[A-Za-z0-9_]{30,}\b')),
    ("GitHub OAuth Access Token", re.compile(r'\bgho_[A-Za-z0-9_]{30,}\b')),
    ("GitHub Fine-Grained PAT", re.compile(r'\bgithub_pat_[A-Za-z0-9_]{30,}\b')),
    ("Google / Gemini API Key", re.compile(r'\bAIza[0-9A-Za-z-_]{35}\b')),
    ("AWS Access Key ID", re.compile(r'\b(AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}\b')),
    ("Private Key Header", re.compile(r'-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----')),
    ("Database URL with Password", re.compile(r'(?:postgres|postgresql)(?:\+[a-z0-9_]+)?://[^:\s]+:[^@\s]+@[^\s]+')),
    ("Slack API Token", re.compile(r'xox[baprs]-[0-9a-zA-Z-]{20,}')),
    ("Generic 32-byte Base64 Encryption Key", re.compile(r'["\x27]([A-Za-z0-9_\-=]{43}=)["\x27]')),
]

IGNORED_PATHS = [
    ".next/",
    "node_modules/",
    "backend/venv/",
    ".pytest_cache/",
    "__pycache__/",
    "backend/uploads/",
    ".gitleaksignore",
    ".gitleaks.toml",
]

def shannon_entropy(data: str) -> float:
    """Calculates the Shannon entropy of a string."""
    if not data:
        return 0.0
    entropy = 0.0
    for x in set(data):
        p_x = float(data.count(x)) / len(data)
        entropy += - p_x * math.log(p_x, 2)
    return entropy

def is_ignored(path: str) -> bool:
    for ig in IGNORED_PATHS:
        if path.startswith(ig) or f"/{ig}" in path:
            return True
    return False

def scan_diff_lines(diff_text: str) -> List[Tuple[str, int, str]]:
    """
    Parses git diff output and checks added lines (+).
    Returns list of (file_path, line_number, rule_name).
    Never returns the secret content!
    """
    findings = []
    current_file = ""
    current_line = 0

    for line in diff_text.splitlines():
        if line.startswith("diff --git"):
            parts = line.split()
            if len(parts) >= 4:
                current_file = parts[3].lstrip("b/")
            continue
        elif line.startswith("+++ b/"):
            current_file = line[6:]
            continue
        elif line.startswith("@@"):
            # @@ -1,5 +10,12 @@
            match = re.search(r'\+(\d+)', line)
            if match:
                current_line = int(match.group(1))
            continue

        if line.startswith("+") and not line.startswith("+++"):
            added_content = line[1:]
            
            if is_ignored(current_file):
                current_line += 1
                continue

            # Check explicit secret patterns
            for rule_name, pattern in SECRET_PATTERNS:
                if pattern.search(added_content):
                    findings.append((current_file, current_line, rule_name))
                    break

            # Check sensitive assignment with high entropy
            var_match = SENSITIVE_VAR_RE.search(added_content)
            if var_match:
                val = var_match.group(2)
                # Ignore obvious nonfunctional mock placeholders
                if not (val.startswith("dummy_") or val.startswith("your_") or "placeholder" in val or "test" in val):
                    if shannon_entropy(val) > 4.2 and len(val) >= 24:
                        findings.append((current_file, current_line, "High-Entropy Secret Variable Assignment"))

            current_line += 1
        elif not line.startswith("-"):
            current_line += 1

    return findings

def check_forbidden_files(files: List[str], context: str = "staged changes") -> int:
    forbidden_files = []
    for f in files:
        basename = os.path.basename(f)
        if basename in (".env", ".env.local", "backend.env") or f.endswith(".dump") or f.endswith(".pem"):
            if not f.endswith(".example"):
                forbidden_files.append(f)

    if forbidden_files:
        print(f"\n[!] SECURITY VIOLATION: The following sensitive files must not be committed to Git ({context}):")
        for f in forbidden_files:
            print(f"    - {f}")
        print("Please unstage or remove them and ensure they are added to .gitignore.\n")
        return 1
    return 0

def scan_staged() -> int:
    """Scans currently staged git changes."""
    cmd_files = ["git", "diff", "--cached", "--name-only"]
    res_files = subprocess.run(cmd_files, capture_output=True, text=True)
    if res_files.returncode != 0:
        print("[!] ERROR: Failed to query staged files from git.", file=sys.stderr)
        return 1

    if check_forbidden_files(res_files.stdout.splitlines(), context="staged changes") != 0:
        return 1

    cmd_diff = ["git", "diff", "--cached", "-U0"]
    res_diff = subprocess.run(cmd_diff, capture_output=True, text=True)
    if res_diff.returncode != 0:
        print("[!] ERROR: Failed to get staged diff from git.", file=sys.stderr)
        return 1

    findings = scan_diff_lines(res_diff.stdout)
    if findings:
        print("\n[!] SECURITY VIOLATION: Potential secret(s) detected in staged changes:")
        for file_path, line_no, rule in findings:
            print(f"    - {file_path}:{line_no} [{rule}]")
        print("\nCommit blocked. Please remove the secret or use dynamic test-key generation.\n")
        return 1

    return 0

def scan_range(rev_range: str) -> int:
    """Scans a git revision range (e.g. origin/main...HEAD)."""
    cmd_files = ["git", "diff", "--name-only", rev_range]
    res_files = subprocess.run(cmd_files, capture_output=True, text=True)
    if res_files.returncode != 0:
        print(f"[!] ERROR: Failed to query changed files for range {rev_range}.", file=sys.stderr)
        return 1

    if check_forbidden_files(res_files.stdout.splitlines(), context=f"range {rev_range}") != 0:
        return 1

    cmd_diff = ["git", "diff", "-U0", rev_range]
    res_diff = subprocess.run(cmd_diff, capture_output=True, text=True)
    if res_diff.returncode != 0:
        print(f"[!] ERROR: Failed to get diff for range {rev_range}.", file=sys.stderr)
        return 1

    findings = scan_diff_lines(res_diff.stdout)
    if findings:
        print(f"\n[!] SECURITY VIOLATION: Potential secret(s) detected in range {rev_range}:")
        for file_path, line_no, rule in findings:
            print(f"    - {file_path}:{line_no} [{rule}]")
        print("\nValidation failed. Please remove the secret from commits.\n")
        return 1

    return 0

def check_repo() -> int:
    """Checks tracked files in the entire repo for forbidden patterns."""
    cmd = ["git", "ls-files"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("[!] ERROR: Failed to list tracked files.", file=sys.stderr)
        return 1
    return check_forbidden_files(res.stdout.splitlines(), context="tracked repository files")

def main():
    if "--range" in sys.argv:
        idx = sys.argv.index("--range")
        if idx + 1 < len(sys.argv):
            sys.exit(scan_range(sys.argv[idx + 1]))
        else:
            print("[!] ERROR: Missing revision range argument after --range", file=sys.stderr)
            sys.exit(1)
    elif "--check-repo" in sys.argv:
        sys.exit(check_repo())
    else:
        # Default staged scan
        sys.exit(scan_staged())

if __name__ == "__main__":
    main()
