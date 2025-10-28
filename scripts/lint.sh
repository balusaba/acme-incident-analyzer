#!/usr/bin/env bash
# lint.sh — fast syntax check via byte-compilation.
#
# This catches obvious syntax errors without pulling in linters.
#
# USAGE
#   ./scripts/lint.sh
#
# NOTES
#   - I deliberately run from the repo root so relative paths are stable.
#   - Exit status is non-zero on failure; CI can rely on that.

set -euo pipefail

# Move to repo root regardless of caller CWD.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# Quick sanity: ensure src/ exists.
if [[ ! -d "src" ]]; then
  echo "error: src/ directory not found in ${REPO_ROOT}" >&2
  exit 1
fi

# Byte-compile all modules under src/ (quiet mode).
python -m compileall -q src

echo "syntax ok"
