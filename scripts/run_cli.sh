#!/usr/bin/env bash
# run_cli.sh — convenience runner for the incident analyzer CLI.
#
# Purpose
#   Quick way to execute the analyzer from the repo root with sane defaults.
#
# Usage
#   ./scripts/run_cli.sh [extra analyzer args...]
#     e.g., ./scripts/run_cli.sh --inputs data --outdir out --provider both --window-minutes 30
#
# Env (optional)
#   PROVIDER            Provider selection (default: auto)
#   INPUTS_PATH         Default inputs path if --inputs not provided (default: data)
#   OUTDIR_PATH         Default outdir if --outdir not provided (default: out)
#   OPENAI_API_KEY      Enables OpenAI provider when set
#   ANTHROPIC_API_KEY   Enables Anthropic provider when set
#   TIMEOUT_SECONDS     HTTP timeout for providers (default: 20)
#   TEMPERATURE         Model temperature (default: 0.2)
#   MAX_TOKENS          Output token budget (default: 800)
#   AUTO_DOTENV=1       If set and .env exists, auto-source it (exporting keys) before running
#
# Notes
#   - Exits on first error; suitable for local use or simple CI steps.
#   - Creates the effective --outdir if missing.
#   - For richer flows (unit/integ/all), use ./ops/tasks.sh.

set -euo pipefail

# --- resolve repo root -------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# --- optional dotenv ---------------------------------------------------------
if [[ "${AUTO_DOTENV:-0}" == "1" && -f ".env" ]]; then
    # shellcheck disable=SC1091
    set -a
    source .env
    set +a
fi

# --- choose python -----------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    PYBIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYBIN="python"
else
    echo "error: could not find python interpreter" >&2
    exit 1
fi

# --- helper funcs ------------------------------------------------------------
has_flag() {
    local flag="$1"
    shift || true
    for a in "$@"; do
        if [[ "$a" == "$flag" ]]; then return 0; fi
    done
    return 1
}

flag_value() {
    local flag="$1"
    shift || true
    local next=false
    for a in "$@"; do
        if $next; then
            echo "$a"
            return 0
        fi
        if [[ "$a" == "$flag" ]]; then next=true; fi
    done
    echo ""
}

# --- defaults + args ---------------------------------------------------------
DEFAULT_INPUTS="${INPUTS_PATH:-data}"
DEFAULT_OUTDIR="${OUTDIR_PATH:-out}"
DEFAULT_PROVIDER="${PROVIDER:-auto}"

ARGS=("$@")

# Append defaults only if caller didn't pass explicit flags
if ! has_flag --inputs "${ARGS[@]}"; then ARGS+=(--inputs "${DEFAULT_INPUTS}"); fi
if ! has_flag --outdir "${ARGS[@]}"; then ARGS+=(--outdir "${DEFAULT_OUTDIR}"); fi
if ! has_flag --provider "${ARGS[@]}"; then ARGS+=(--provider "${DEFAULT_PROVIDER}"); fi

# Ensure effective outdir exists
OUTDIR_EFF="$(flag_value --outdir "${ARGS[@]}")"
mkdir -p "${OUTDIR_EFF:-out}"

# Ensure repo root is on PYTHONPATH (append, don't clobber)
export PYTHONPATH="${PYTHONPATH:+${PYTHONPATH}:}${REPO_ROOT}"

# --- run analyzer ------------------------------------------------------------
exec "${PYBIN}" -m src.main analyze "${ARGS[@]}"
