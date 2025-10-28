#!/usr/bin/env bash
# lint.sh — fast syntax check via byte-compilation, plus optional ruff/mypy.
#
# USAGE
#   ./scripts/lint.sh            # compileall + ruff (if installed)
#   ./scripts/lint.sh --fix      # same, but ruff --fix (if installed)
#   ./scripts/lint.sh --mypy     # also run mypy (if installed)
#
# NOTES
#   - Runs from repo root so relative paths are stable.
#   - Exits non-zero on failure; suitable for CI.

set -euo pipefail

# --- resolve repo root -------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

# --- args --------------------------------------------------------------------
DO_FIX=0
DO_MYPY=0
for arg in "$@"; do
    case "$arg" in
    --fix) DO_FIX=1 ;;
    --mypy) DO_MYPY=1 ;;
    -h | --help)
        sed -n '1,40p' "${BASH_SOURCE[0]}"
        exit 0
        ;;
    *)
        echo "error: unknown flag: ${arg} (use --help)" >&2
        exit 2
        ;;
    esac
done

# --- sanity checks -----------------------------------------------------------
if [[ ! -d "src" ]]; then
    echo "error: src/ directory not found in ${REPO_ROOT}" >&2
    exit 1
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

# --- compile (syntax lint) ---------------------------------------------------
# Byte-compile all modules under src/ and tests/ (quiet mode).
# This catches syntax errors without extra deps.
echo "[lint] compileall: src/ tests/"
$PYBIN -m compileall -q src
if [[ -d "tests" ]]; then
    $PYBIN -m compileall -q tests
fi

# --- ruff (style/static checks) ---------------------------------------------
if command -v ruff >/dev/null 2>&1; then
    if [[ "${DO_FIX}" == "1" ]]; then
        echo "[lint] ruff --fix"
        ruff check --fix src tests
    else
        echo "[lint] ruff check"
        ruff check src tests
    fi
else
    echo "[lint] ruff not installed; skipping style checks"
fi

# --- mypy (optional type checks) --------------------------------------------
if [[ "${DO_MYPY}" == "1" ]]; then
    if command -v mypy >/dev/null 2>&1; then
        echo "[lint] mypy (best-effort; no config present)"
        # Keep forgiving defaults to avoid false positives when types/ stubs are missing
        mypy --ignore-missing-imports src || (
            echo "[lint] mypy reported issues" >&2
            exit 1
        )
    else
        echo "[lint] --mypy requested but mypy not installed; skipping"
    fi
fi

echo "syntax ok"
