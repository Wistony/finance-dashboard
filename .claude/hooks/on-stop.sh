#!/usr/bin/env bash
# Stop hook: Claude may finish only when scripts/check.sh passes.
#
# Exit 0 - checks passed (or nothing changed since the last green run),
# exit 2 - a check failed: Claude reads stderr and keeps working,
# exit 1 - broken setup or three failed tries in a row: Claude stops and the
#          person sees the message. The checks still run in CI before merge.

cat >/dev/null  # hook input (JSON) is not needed
cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" || { echo "on-stop: no project dir" >&2; exit 1; }

state_dir=$(git rev-parse --git-dir 2>/dev/null) || { echo "on-stop: not a git repo" >&2; exit 1; }
ok_file="$state_dir/claude-checks-ok"
tries_file="$state_dir/claude-checks-tries"

# Fingerprint of the code: commit + uncommitted diff + untracked files and their content.
fingerprint=$( {
    git rev-parse HEAD
    git diff HEAD
    git status --porcelain
    git ls-files --others --exclude-standard | git hash-object --stdin-paths
} | git hash-object --stdin)
if [ -f "$ok_file" ] && [ "$(cat "$ok_file")" = "$fingerprint" ]; then
    exit 0
fi

output=$(bash scripts/check.sh 2>&1)
status=$?

if [ $status -eq 0 ]; then
    echo "$fingerprint" >"$ok_file"
    rm -f "$tries_file"
    exit 0
fi

if [ $status -eq 3 ]; then
    echo "$output" | tail -n 5 >&2
    echo "on-stop: checks could not run (setup problem), not blocking" >&2
    exit 1
fi

tries=$(( $(cat "$tries_file" 2>/dev/null || echo 0) + 1 ))
if [ "$tries" -ge 3 ]; then
    rm -f "$tries_file"
    echo "$output" | tail -n 20 >&2
    echo "on-stop: checks still fail after 3 tries - run 'bash scripts/check.sh' before merging" >&2
    exit 1
fi
echo "$tries" >"$tries_file"
echo "$output" | tail -n 60 >&2
echo "Checks failed (try $tries of 3): fix them, then finish" >&2
exit 2
