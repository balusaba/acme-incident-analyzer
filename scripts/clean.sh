#!/usr/bin/env bash
# clean.sh — remove run artifacts; with --all, optionally nuke venv and Terraform state (safeguarded).
# Usage:
#   ./scripts/clean.sh               # fast local clean
#   ./scripts/clean.sh --dry-run     # show what would be removed
#   ./scripts/clean.sh --all         # plus venv + Terraform dirs/files (non-destructive by default)
#   TF_DESTROY_OK=1 ./scripts/clean.sh --all  # also run 'terraform destroy' (guarded)
#
# Notes:
# - Safe by design: refuses to run if ROOT resolves to '/'.
# - macOS/BSD-friendly: uses find ... -print0 | xargs -0 rm -rf --
# - Avoids interactive prompts; honors TF_DESTROY_OK for destructive infra teardown.

set -euo pipefail

# --- helpers -----------------------------------------------------------------

die() {
    echo "error: $*" >&2
    exit 1
}

RUN() {
    if [[ "${DRY_RUN:-0}" == "1" ]]; then
        echo "[dry-run] $*"
    else
        eval "$@"
    fi
}

# --- resolve repo root -------------------------------------------------------

# This script lives under ./scripts/, so repo root is one level up.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

[[ -n "${ROOT}" && "${ROOT}" != "/" ]] || die "refusing to operate at filesystem root"
cd "${ROOT}"

# --- flags -------------------------------------------------------------------

ALL=0
DRY_RUN=0

for arg in "$@"; do
    case "$arg" in
    --all) ALL=1 ;;
    --dry-run) DRY_RUN=1 ;;
    -h | --help)
        cat <<'USAGE'
clean.sh — remove run artifacts; with --all, also nuke venv and Terraform state (guarded).

Usage:
  ./scripts/clean.sh
  ./scripts/clean.sh --dry-run
  ./scripts/clean.sh --all
  TF_DESTROY_OK=1 ./scripts/clean.sh --all

Removes:
  out/, __pycache__, .pytest_cache, coverage files, *.pyc/pyo, .ruff_cache, .mypy_cache, htmlcov
With --all:
  - Optionally runs 'terraform destroy -auto-approve' under infra/terraform if TF_DESTROY_OK=1
  - Removes Terraform state/cache files and .terraform/ dirs
  - Removes local virtualenv .venv (after best-effort 'deactivate')
USAGE
        exit 0
        ;;
    *)
        die "unknown flag: ${arg} (use --help)"
        ;;
    esac
done

echo "[clean] repo root: ${ROOT}"
[[ "${DRY_RUN}" == "1" ]] && echo "[clean] DRY RUN ENABLED"

# --- base cleanup ------------------------------------------------------------

echo "[clean] removing analysis outputs and caches..."

RUN "rm -rf out/"

# __pycache__ directories
RUN "find . -type d -name '__pycache__' -print0 | xargs -0 rm -rf -- 2>/dev/null || true"

# Common caches
RUN "rm -rf .pytest_cache htmlcov/ .coverage .coverage.* coverage.xml .ruff_cache .mypy_cache"

# Compiled python artifacts (fixed quoting here)
RUN "find . -type f \( -name '*.pyc' -o -name '*.pyo' -o -name '*.pyd' \) -print0 | xargs -0 rm -f -- 2>/dev/null || true"

# Build/packaging leftovers (defensive; none present today)
RUN "rm -rf build/ dist/ *.egg-info .tox .benchmarks 2>/dev/null || true"

# --- optional: deep clean ----------------------------------------------------

if [[ "${ALL}" == "1" ]]; then
    echo "[clean] --all: extended cleanup enabled"

    # Terraform destroy (guarded)
    if command -v terraform >/dev/null 2>&1; then
        if [[ "${TF_DESTROY_OK:-0}" == "1" ]]; then
            echo "[clean] terraform destroy (guarded) in infra/terraform ..."
            RUN "( cd infra/terraform && terraform destroy -auto-approve ) || true"
        else
            echo "[clean] skipping 'terraform destroy' (set TF_DESTROY_OK=1 to enable)"
        fi
    else
        echo "[clean] terraform not found; skipping destroy"
    fi

    # Remove Terraform state/cache across repo
    RUN "find . -type d -name '.terraform' -print0 | xargs -0 rm -rf -- 2>/dev/null || true"
    RUN "find infra -name 'terraform.tfstate*' -print0 2>/dev/null | xargs -0 rm -f -- 2>/dev/null || true"
    RUN "rm -f infra/terraform/crash.log 2>/dev/null || true"

    # Remove virtualenv
    echo "[clean] removing virtualenv (.venv) if present..."
    (deactivate >/dev/null 2>&1 || true)
    RUN "rm -rf .venv"
fi

echo "[clean] done."
