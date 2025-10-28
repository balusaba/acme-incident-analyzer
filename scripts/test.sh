#!/usr/bin/env bash
# test.sh — run the test suite.
#
# Purpose
#   Run all tests (unit + integration) from the repo root with sane defaults.
#
# Usage
#   ./scripts/test.sh [extra pytest args...]
#     e.g., ./scripts/test.sh -q -k end_to_end
#
# Notes
#   - I default to quiet mode (-q) and let callers override by passing flags.
#   - I detect pytest and fall back to `python -m pytest` if needed.
#   - I fail fast on any error.

set -euo pipefail

# Always operate from the repo root so relative paths are stable.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"
export PYTHONPATH="${PYTHONPATH:-.}"

# Detect pytest binary or fall back.
if command -v pytest >/dev/null 2>&1; then
  PYTEST_BIN="pytest"
else
  PYTEST_BIN="python -m pytest"
fi

# Default to quiet output unless user supplied flags.
if [[ $# -eq 0 ]]; then
  set -- -q
fi

# Run tests.
${PYTEST_BIN} "$@"
