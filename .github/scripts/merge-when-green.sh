#!/usr/bin/env bash
set -euo pipefail

# Merges pull request $PR_NUMBER of $REPO once every check run on $HEAD_SHA
# succeeded, for the jobs in .github/workflows/auto-merge.yml. The repository
# has no branch protection, so this is the gate: it waits until every required
# check exists and every check has completed, refuses to merge when any of them
# did not succeed (skipped counts as not succeeded), and --match-head-commit
# refuses the merge when a newer commit arrived meanwhile.
#
#   REPO=o/r PR_NUMBER=7 HEAD_SHA=<sha> .github/scripts/merge-when-green.sh
#
# POLL_SECONDS (default 20) sets the wait between polls.

: "${REPO:?}" "${PR_NUMBER:?}" "${HEAD_SHA:?}"
POLL_SECONDS="${POLL_SECONDS:-20}"
REQUIRED='check-repo (macos-latest)
check-repo (ubuntu-latest)
Workflow audit (zizmor)
Secret scan (gitleaks)'
# orca-build.yml runs only when one of its paths changes, so its check is
# required exactly then. Without this, a run that never started would look the
# same as one that was not needed. Keep it equal to the paths in orca-build.yml.
ORCA_BUILD_PATHS='^(orca-build/|\.github/workflows/orca-build\.yml$)'
ORCA_BUILD_CHECK='Extension (orca-build)'
# The auto-merge jobs themselves: the running one, and the one skipped for this
# kind of pull request.
SELF_PREFIX='Auto-merge ('

files=$(gh api --paginate "repos/$REPO/pulls/$PR_NUMBER/files?per_page=100" --jq '.[].filename')
if [ -z "$files" ]; then
  echo "::error::Not merging. GitHub listed no changed files."
  exit 1
fi
if printf '%s\n' "$files" | grep -qE "$ORCA_BUILD_PATHS"; then
  REQUIRED=$(printf '%s\n%s' "$REQUIRED" "$ORCA_BUILD_CHECK")
fi

while :; do
  runs=$(gh api --paginate "repos/$REPO/commits/$HEAD_SHA/check-runs?per_page=100" \
    --jq '.check_runs[] | [.name, .status, .conclusion // ""] | @tsv' \
    | awk -F'\t' -v self="$SELF_PREFIX" 'NF && index($1, self) != 1')
  missing=$(printf '%s\n' "$REQUIRED" | while IFS= read -r name; do
    printf '%s\n' "$runs" | cut -f1 | grep -qxF "$name" || printf '%s\n' "$name"
  done)
  pending=$(printf '%s\n' "$runs" | awk -F'\t' 'NF && $2 != "completed"')
  [ -z "$missing" ] && [ -z "$pending" ] && break
  sleep "$POLL_SECONDS"
done

failed=$(printf '%s\n' "$runs" | awk -F'\t' 'NF && $3 != "success"')
if [ -n "$failed" ]; then
  printf '::error::Not merging. These checks did not succeed:\n%s\n' "$failed"
  exit 1
fi
gh pr merge "$PR_NUMBER" --repo "$REPO" --merge --match-head-commit "$HEAD_SHA"
