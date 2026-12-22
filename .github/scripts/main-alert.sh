#!/usr/bin/env bash
set -euo pipefail

# Keeps one open issue while the tests fail on main, for the main-alert job in
# .github/workflows/check.yml. Nothing on main waits for these tests, so this
# issue is how the owner hears of a failure.
#
# RESULTS holds one "<job>=<result>" word per test job of the run.
# - Every result is success: closes the open issue with a comment.
# - Any other result: opens the issue, or comments on the one already open, so
#   a failure that lasts opens one issue. That covers tests that did not finish
#   or did not start: GitHub reports cancelled for a job that hit its time
#   limit, and abandoned for one that never got a runner.
# Only a run of main's current head counts: pushes run side by side, and an
# older run that finishes later must not close the issue a newer failure
# opened, or reopen one a newer pass closed. A newer push cancels no run on
# main, so a cancelled result never means that.
#
#   REPO=o/r RESULTS="test-ubuntu=failure test-macos=success" RUN_URL=<url> SHA=<sha> .github/scripts/main-alert.sh

: "${REPO:?}" "${RESULTS:?}" "${RUN_URL:?}" "${SHA:?}"
TITLE="Tests fail on main"

# The open issue this script opened, found by its title among the issues the
# workflow's bot opened. The REST list, unlike search, includes an issue opened
# a moment ago.
open_issue() {
  local found
  found="$(gh api --paginate "repos/$REPO/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100" \
    --jq ".[] | select(.pull_request == null and .title == \"$TITLE\") | .number")" || return 1
  echo "${found%%$'\n'*}"
}

failed=""
for result in $RESULTS; do
  [[ "$result" == *=success ]] || failed="${failed:+$failed, }${result%%=*} (${result#*=})"
done

head="$(gh api "repos/$REPO/commits/main" --jq .sha)"
if [[ "$head" != "$SHA" ]]; then
  echo "main has moved on from $SHA to $head; its own run reports."
  exit 0
fi

issue="$(open_issue)"
if [[ -z "$failed" ]]; then
  if [[ -n "$issue" ]]; then
    gh issue close "$issue" --repo "$REPO" --comment "The tests pass again at $SHA: $RUN_URL"
  fi
elif [[ -z "$issue" ]]; then
  gh issue create --repo "$REPO" --title "$TITLE" \
    --body "These jobs did not pass on main at $SHA: $failed. Run: $RUN_URL. A pull request runs only the tests it needs, and never macOS, so a failure can show here first. This issue closes when every job passes again."
else
  gh issue comment "$issue" --repo "$REPO" --body "Still failing at $SHA: $failed. Run: $RUN_URL"
fi
