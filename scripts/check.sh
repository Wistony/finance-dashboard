#!/usr/bin/env bash
# The required CI checks, run locally: lint, format, repo-clean, pytest with
# coverage and, when the branch has commits ahead of origin/main, check_pr.py.
#
#   bash scripts/check.sh
#
# Exit codes: 0 - all passed, 1 - a check failed, 3 - a tool is missing
# (dependencies not installed), so the caller can tell a red check from a
# broken setup. Works in Git Bash on Windows (uses .venv\Scripts\python.exe).

set -u
cd "$(dirname "$0")/.." || exit 3

if [ -x .venv/Scripts/python.exe ]; then
    PY=.venv/Scripts/python.exe
elif [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
elif command -v python >/dev/null 2>&1; then
    PY=python
elif command -v python3 >/dev/null 2>&1; then
    PY=python3
else
    echo "check.sh: python not found" >&2
    exit 3
fi

for module in ruff pytest pytest_cov; do
    if ! "$PY" -c "import $module" >/dev/null 2>&1; then
        echo "check.sh: $module is not installed - run: pip install -r requirements.txt" >&2
        exit 3
    fi
done

failed=()
run() {
    local name=$1
    shift
    echo "== $name"
    if ! "$@"; then
        failed+=("$name")
    fi
}

run "ruff check" "$PY" -m ruff check .
run "ruff format" "$PY" -m ruff format --check .
run "repo clean" "$PY" tools/check_repo_clean.py
run "pytest" "$PY" -m pytest -q --cov --cov-report=term:skip-covered --no-header -p no:cacheprovider

# check_pr.py needs commits to check: compare the branch with origin/main.
# The PR title is not known locally: the latest non-merge commit subject stands in for it.
branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "")
base=$(git merge-base origin/main HEAD 2>/dev/null || echo "")
if [ -n "$base" ] && [ "$branch" != "main" ] && [ "$base" != "$(git rev-parse HEAD)" ]; then
    run "check_pr" "$PY" tools/check_pr.py --base "$base" --head HEAD \
        --title "$(git log --no-merges -1 --format=%s "$base..HEAD")" --branch "$branch"
else
    echo "== check_pr: skipped (no commits ahead of origin/main)"
fi

if [ ${#failed[@]} -gt 0 ]; then
    echo "FAILED: ${failed[*]}"
    exit 1
fi
echo "All checks passed"
