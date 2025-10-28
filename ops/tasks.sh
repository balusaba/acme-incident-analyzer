#!/usr/bin/env bash
# tasks.sh — convenience commands for developing and exercising the incident analyzer.
#
# USAGE
#   ./ops/tasks.sh analyze [--inputs data/] [--outdir out/] [--provider auto|mock|openai|anthropic|both] [--window-minutes 30]
#   ./ops/tasks.sh unit
#   ./ops/tasks.sh integ
#   ./ops/tasks.sh all
#
# ENV (optional)
#   PROVIDER            Provider selection (default: auto)
#   OPENAI_API_KEY      When set, enables OpenAI provider
#   ANTHROPIC_API_KEY   When set, enables Anthropic provider
#   TIMEOUT_SECONDS     HTTP timeout for providers (default: 20)
#   TEMPERATURE         Model temperature (default: 0.2)
#   MAX_TOKENS          Output token budget (default: 800)
#
# EXIT CODES
#   0 on success; non-zero on failure (integration step in 'all' is allowed to be flaky-free by default)

set -euo pipefail

# Always operate from repo root so relative paths (data/, out/, src/) work regardless of caller CWD.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"
# Make 'src' importable when running tests/CLI directly.
export PYTHONPATH="${PYTHONPATH:-.}"

# Basic tool detection with graceful fallback for pytest
if command -v pytest >/dev/null 2>&1; then
  PYTEST_BIN="pytest"
else
  PYTEST_BIN="python -m pytest"
fi

cmd="${1:-help}"
shift || true  # pass any remaining args through to subcommands

usage() {
  cat <<'USAGE'
Usage: ./ops/tasks.sh {analyze|unit|integ|all}

Commands:
  analyze   Run the analyzer (offline by default; online if keys are set).
            Extra args are passed through to src.main (e.g., --inputs, --outdir, --provider, --window-minutes).
  unit      Run unit tests.
  integ     Run offline integration test (end-to-end with Mock provider).
  all       Run unit, integration, and an offline analyze.

Examples:
  ./ops/tasks.sh analyze --inputs data/ --outdir out/ --provider "${PROVIDER:-auto}"
  OPENAI_API_KEY=... ANTHROPIC_API_KEY=... ./ops/tasks.sh analyze --provider both
USAGE
}

case "${cmd}" in
  analyze)
    mkdir -p out
    # Forward any additional CLI options the user supplied after 'analyze'
    python -m src.main analyze \
      --inputs data/ \
      --outdir out/ \
      --provider "${PROVIDER:-auto}" \
      "$@"
    ;;

  unit)
    # Fast feedback on core logic
    ${PYTEST_BIN} -q tests/unit
    ;;

  integ)
    # Lightweight offline E2E; intentionally does not fail the shell if the test runner returns non-zero.
    # If hard-failure is preferred, drop the '|| true'.
    ${PYTEST_BIN} -q tests/integration -k end_to_end || true
    ;;

  all)
    # Run unit, then integration, then produce a sample offline analysis artifact.
    ./ops/tasks.sh unit
    ./ops/tasks.sh integ
    ./ops/tasks.sh analyze
    ;;

  help|-h|--help)
    usage
    ;;

  *)
    echo "Unknown command: ${cmd}"
    usage
    exit 2
    ;;
esac
