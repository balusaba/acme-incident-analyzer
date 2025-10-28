#!/usr/bin/env bash
# run_integration.sh — offline end-to-end run for the incident analyzer.
#
# Purpose
#   Exercise the full CLI path using deterministic inputs and the Mock provider.
#   This is ideal for CI and local smoke checks without network/API keys.
#
# Usage
#   ./tests/integration/run_integration.sh [extra analyzer args...]
#     e.g., ./tests/integration/run_integration.sh --window-minutes 30
#
# Env (optional)
#   PROVIDER   Provider selection; defaults to "mock" here to keep runs offline.
#              Override to "auto" or "both" to test live providers locally.
#
# Notes
#   - Exits on first error.
#   - Creates ./out if missing.
#   - Runs from the repo root so relative paths (data/, out/, src/) are stable.

set -euo pipefail

# Always operate from the repo root.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

mkdir -p out

python -m src.main analyze \
  --inputs data \
  --outdir out \
  --provider "${PROVIDER:-mock}" \
  "$@"
