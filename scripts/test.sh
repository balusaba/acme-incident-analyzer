#!/usr/bin/env bash
# test.sh — run the test suite (unit, integration, or both) from the repo root.
#
# Purpose
#   Run tests with sane defaults and ergonomic flags. Falls back to `python -m pytest` if needed.
#
# Usage
#   ./scripts/test.sh                # run ALL tests (unit then integration), quiet by default
#   ./scripts/test.sh --unit         # only unit tests
#   ./scripts/test.sh --integration  # only integration tests
#   ./scripts/test.sh -- -k end_to_end -q    # pass raw args to pytest after `--`
#
# Notes
#   - Defaults to quiet output (-q) unless you pass your own pytest args.
#   - Integration step can be made strict with INTEG_STRICT=1 (default tolerant locally).
#   - Non-destructively appends repo root to PYTHONPATH.
#
# Env
#   INTEG_STRICT=1  # fail the integration step on errors (default: 0 -> tolerate failures)
#   PYTEST_COLOR=yes|no|auto  # forwarded to pytest via env if set

set -euo pipefail

# --- resolve repo root -------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# Ensure repo root is on PYTHONPATH (append, don't clobber)
export PYTHONPATH="${PYTHONPATH:+${PYTHONPATH}:}${REPO_ROOT}"

# --- choose pytest -----------------------------------------------------------
if command -v pytest >/dev/null 2>&1; then
    PYTEST_BIN="pytest"
else
    PYTEST_BIN="python -m pytest"
fi

# --- parse script flags vs pytest args ---------------------------------------
MODE="all"
PYTEST_ARGS=()

# allow passing raw pytest args after a literal `--`
RAW=0
for arg in "$@"; do
    if [[ "${RAW}" == "1" ]]; then
        PYTEST_ARGS+=("$arg")
        continue
    fi
    case "$arg" in
    --unit) MODE="unit" ;;
    --integration) MODE="integration" ;;
    --all) MODE="all" ;;
    -h | --help)
        sed -n '1,80p' "${BASH_SOURCE[0]}"
        exit 0
        ;;
    --)
        RAW=1
        ;;
    *)
        # Treat unknown flags/args as pytest args (e.g., -q, -k, -x)
        PYTEST_ARGS+=("$arg")
        ;;
    esac
done

# Default to quiet unless caller supplied any pytest flags/args
if [[ ${#PYTEST_ARGS[@]} -eq 0 ]]; then
    PYTEST_ARGS=(-q)
fi

# --- small helpers -----------------------------------------------------------
run_unit() {
    # Unit tests should be fast and deterministic
    ${PYTEST_BIN} "${PYTEST_ARGS[@]}" tests/unit
}

run_integration() {
    # Offline E2E; strictness controlled by INTEG_STRICT (default 0)
    if [[ "${INTEG_STRICT:-0}" == "1" ]]; then
        ${PYTEST_BIN} "${PYTEST_ARGS[@]}" tests/integration -k end_to_end
    else
        ${PYTEST_BIN} "${PYTEST_ARGS[@]}" tests/integration -k end_to_end || true
    fi
}

# --- execute per mode --------------------------------------------------------
case "${MODE}" in
unit)
    run_unit
    ;;
integration)
    run_integration
    ;;
all)
    run_unit
    run_integration
    ;;
*)
    echo "error: unknown MODE='${MODE}'" >&2
    exit 2
    ;;
esac
