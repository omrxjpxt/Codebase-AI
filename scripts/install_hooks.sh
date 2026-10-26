#!/usr/bin/env bash
# ==============================================================================
# CodeBase AI — Hook Installation Script
# Configures the local repository to use tracked pre-commit hooks in .githooks/
# ==============================================================================

set -e

PROJECT_ROOT="$(git rev-parse --show-toplevel)"
cd "$PROJECT_ROOT"

echo "Configuring Git hooks path..."
git config core.hooksPath .githooks
chmod +x .githooks/pre-commit
chmod +x scripts/secret_scan.py

echo "Verifying scanner availability..."
if command -v gitleaks >/dev/null 2>&1; then
    echo "✔ Gitleaks binary detected: $(gitleaks version)"
else
    echo "ℹ Gitleaks binary not found on PATH. (Can be installed with: brew install gitleaks)"
    echo "  Python-based scanner fallback is active."
fi

if command -v python3 >/dev/null 2>&1; then
    echo "✔ Python3 detected: $(python3 --version)"
fi

echo "✅ Git pre-commit hooks installed successfully."
