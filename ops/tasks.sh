#!/usr/bin/env bash
# tasks.sh — convenience commands for developing and exercising the incident analyzer.
#
# USAGE
#   ./ops/tasks.sh analyze [--inputs data/] [--outdir out/] [--provider auto|mock|openai|anthropic|both] [--window-minutes 30] [extra args...]
#   ./ops/tasks.sh unit
#   ./ops/tasks.sh integ
#   ./ops/tasks.sh all
#   (optional) ./ops/tasks.sh lint   # syntax + ruff
#   (optional) ./ops/tasks.sh clean  # remove out/ + caches (local only)
#
# ENV (optional)
#   PROVIDER            Provider selection (default: auto)
#   OPENAI_API_KEY      When set, enables OpenAI provider
#   ANTHROPIC_API_KEY   When set, enables Anthropic provider
#   TIMEOUT_SECONDS     HTTP timeout for providers (default: 20)
#   TEMPERATURE         Model temperature (default: 0.2)
#   MAX_TOKENS          Output token budget (default: 800)
#   INPUTS_PATH         Default inputs path for analyze (fallback: data/)
#   OUTDIR_PATH         Default outdir for analyze (fallback: out/)
#   INTEG_STRICT        If "1", fail integ on errors (default: 0 -> tolerate failures locally)
#
# EXIT CODES
#   0 on success; non-zero on failure (integration step in 'all' is tolerant unless INTEG_STRICT=1)

set -euo pipefail

# Always operate from repo root so relative paths (data/, out/, src/) work regardless of caller CWD.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# Make 'src' importable when running tests/CLI directly (append rather than overwrite).
export PYTHONPATH="${PYTHONPATH:+${PYTHONPATH}:}."

# Basic tool detection with graceful fallback for pytest/ruff.
if command -v pytest >/dev/null 2>&1; then
    PYTEST_BIN="pytest"
else
    PYTEST_BIN="python -m pytest"
fi
if command -v ruff >/dev/null 2>&1; then
    RUFF_BIN="ruff"
else
    RUFF_BIN=":"
fi

cmd="${1:-help}"
shift || true # pass any remaining args through to subcommands

usage() {
    cat <<'USAGE'
Usage: ./ops/tasks.sh {analyze|unit|integ|all|lint|clean}

Commands:
  analyze   Run the analyzer (offline by default; online if keys are set).
            Defaults: --inputs ${INPUTS_PATH:-data/} --outdir ${OUTDIR_PATH:-out/} --provider ${PROVIDER:-auto}
            You can override by passing flags (e.g., --inputs custom/, --outdir tmp/, --provider both).
  unit      Run unit tests.
  integ     Run offline integration test (end-to-end with Mock provider).
           Set INTEG_STRICT=1 to make failures fatal.
  all       Run unit, integration, and an offline analyze.
  lint      Byte-compile sources + run ruff if available.
  clean     Remove out/ and local caches.

Examples:
  ./ops/tasks.sh analyze --window-minutes 30
  ./ops/tasks.sh analyze --inputs data/ --outdir out/ --provider "${PROVIDER:-auto}"
  OPENAI_API_KEY=... ANTHROPIC_API_KEY=... ./ops/tasks.sh analyze --provider both
  INTEG_STRICT=1 ./ops/tasks.sh integ
USAGE
}

# Detect if a flag is present in the remaining args (space-safe).
has_flag() {
    local flag="$1"
    shift || true
    for a in "$@"; do
        if [[ "$a" == "$flag" ]]; then return 0; fi
    done
    return 1
}

# Extract the value following a flag (e.g., --outdir <val>); returns empty if not found.
flag_value() {
    local flag="$1"
    shift || true
    local next=false
    for a in "$@"; do
        if $next; then
            echo "$a"
            return 0
        fi
        if [[ "$a" == "$flag" ]]; then
            next=true
        fi
    done
    echo ""
}

case "${cmd}" in
analyze)
    # Build an args array with sensible defaults that callers can override by passing flags.
    # Defaults (env-overridable):
    DEFAULT_INPUTS="${INPUTS_PATH:-data/}"
    DEFAULT_OUTDIR="${OUTDIR_PATH:-out/}"
    DEFAULT_PROVIDER="${PROVIDER:-auto}"

    # Start from user-supplied args.
    ARGS=("$@")

    # If caller didn't pass --inputs/--outdir/--provider, append defaults.
    if ! has_flag --inputs "${ARGS[@]}"; then
        ARGS+=(--inputs "${DEFAULT_INPUTS}")
    fi
    if ! has_flag --outdir "${ARGS[@]}"; then
        ARGS+=(--outdir "${DEFAULT_OUTDIR}")
    fi
    if ! has_flag --provider "${ARGS[@]}"; then
        ARGS+=(--provider "${DEFAULT_PROVIDER}")
    fi

    # Ensure output directory exists (determine effective outdir).
    OUTDIR_EFF="$(flag_value --outdir "${ARGS[@]}")"
    mkdir -p "${OUTDIR_EFF:-out}"

    # Run analyzer.
    python -m src.main analyze "${ARGS[@]}"
    ;;

unit)
    # Fast feedback on core logic
    ${PYTEST_BIN} -q tests/unit
    ;;

integ)
    # Offline E2E; optionally fail hard when INTEG_STRICT=1
    if [[ "${INTEG_STRICT:-0}" == "1" ]]; then
        ${PYTEST_BIN} -q tests/integration -k end_to_end
    else
        ${PYTEST_BIN} -q tests/integration -k end_to_end || true
    fi
    ;;

all)
    # Run unit, then integration, then produce a sample offline analysis artifact.
    ./ops/tasks.sh unit
    ./ops/tasks.sh integ
    ./ops/tasks.sh analyze
    ;;

lint)
    # Byte-compile + ruff (if installed)
    python -m compileall -q src
    ${RUFF_BIN} check src tests || true
    ;;

clean)
    echo "[clean] removing analysis outputs and caches..."
    rm -rf out/
    find . -type d -name '__pycache__' -prune -exec rm -rf {} +
    rm -rf .pytest_cache htmlcov/ .coverage .coverage.* coverage.xml
    find . -name '*.py[cod]' -delete
    echo "[clean] done."
    ;;

help | -h | --help)
    usage
    ;;

*)
    echo "Unknown command: ${cmd}"
    usage
    exit 2
    ;;
esac
