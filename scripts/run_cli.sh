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
#   OPENAI_API_KEY      Enables OpenAI provider when set
#   ANTHROPIC_API_KEY   Enables Anthropic provider when set
#   TIMEOUT_SECONDS     HTTP timeout for providers (default: 20)
#   TEMPERATURE         Model temperature (default: 0.2)
#   MAX_TOKENS          Output token budget (default: 800)
#
# Notes
#   - Exits on first error; suitable for local use or simple CI steps.
#   - Creates ./out if missing.
#   - For richer flows (unit/integ/all), use ./ops/tasks.sh.

set -euo pipefail

# Always operate from the repo root so relative paths are stable.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

mkdir -p out

python -m src.main analyze \
  --inputs data \
  --outdir out \
  --provider "${PROVIDER:-auto}" \
  "$@"
