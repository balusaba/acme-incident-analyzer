#!/usr/bin/env bash
# clean.sh — remove run artifacts; with --all, also nuke venv and Terraform state.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

ALL=false
if [[ "${1:-}" == "--all" ]]; then ALL=true; fi

echo "[clean] removing analysis outputs and caches..."
rm -rf out/
find . -type d -name '__pycache__' -prune -exec rm -rf {} +
rm -rf .pytest_cache htmlcov/ .coverage .coverage.* coverage.xml
find . -name '*.py[cod]' -delete

if $ALL; then
  echo "[clean] tearing down Terraform (if present)..."
  if command -v terraform >/dev/null 2>&1; then
    ( cd infra/terraform && terraform destroy -auto-approve || true )
  fi
  rm -rf infra/terraform/.terraform
  rm -f infra/terraform/terraform.tfstate infra/terraform/terraform.tfstate.* infra/terraform/crash.log

  echo "[clean] removing virtualenv..."
  deactivate 2>/dev/null || true
  rm -rf .venv
fi

echo "[clean] done."
