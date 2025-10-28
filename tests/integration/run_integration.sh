#!/usr/bin/env bash
# run_integration.sh — offline end-to-end run for the incident analyzer.
#
# Purpose
#   Exercise the full CLI path using deterministic inputs and the Mock provider.
#   Ideal for CI and local smoke checks without network/API keys.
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

set -Eeuo pipefail

trap 'echo "[run_integration] error on line ${LINENO}" >&2' ERR

# Always operate from the repo root.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

# Prefer python3, fall back to python.
if command -v python3 >/dev/null 2>&1; then
    PY_BIN="python3"
else
    PY_BIN="python"
fi

# Ensure src is importable and out exists.
export PYTHONPATH="${PYTHONPATH:-.}"
mkdir -p out

# Allow a quick help flag.
if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    sed -n '1,40p' "$0"
    exit 0
fi

# Run the analyzer end-to-end (offline by default).
"${PY_BIN}" -m src.main analyze \
    --inputs data \
    --outdir out \
    --provider "${PROVIDER:-mock}" \
    "$@"

# Minimal verification of produced artifacts.
if [[ ! -s "out/report.md" ]]; then
    echo "[run_integration] out/report.md missing or empty" >&2
    exit 1
fi

if [[ ! -s "out/report.json" || ! -s "out/audit.json" ]]; then
    echo "[run_integration] expected JSON artifacts not found" >&2
    exit 1
fi

# Schema sanity check (no third-party tools required).
"${PY_BIN}" - <<'PYCHECK'
import json, sys
from pathlib import Path

def must_load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[run_integration] failed to read/parse {p}: {e}", file=sys.stderr)
        sys.exit(2)

r = must_load("out/report.json")
a = must_load("out/audit.json")

required = {"summary", "incidents", "impacted_services", "next_steps"}
missing = required - set(r.keys())
if missing:
    print(f"[run_integration] report.json missing keys: {sorted(missing)}", file=sys.stderr)
    sys.exit(3)

if not isinstance(r.get("incidents", []), list):
    print("[run_integration] report.json 'incidents' must be a list", file=sys.stderr)
    sys.exit(4)

# Basic audit presence checks
if "at" not in a or "provider" not in a:
    print("[run_integration] audit.json missing 'at' or 'provider'", file=sys.stderr)
    sys.exit(5)

print("[run_integration] artifacts look good")
PYCHECK

echo "[run_integration] OK"
