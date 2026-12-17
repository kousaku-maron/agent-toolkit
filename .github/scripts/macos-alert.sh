#!/usr/bin/env bash
set -euo pipefail

# Keeps one open issue while the macOS tests fail on main, for the macos-alert
# job in .github/workflows/check.yml. Pull requests never run macOS, so a push
# to main and the daily run are where a macOS failure shows, and this issue is
# how the owner hears of it.
#
# RESULT is the result of the macOS test jobs:
# - failure or cancelled (a job that hit its time limit): opens the issue, or
#   comments on the one already open, so a failure that lasts opens one issue.
# - success: closes the open issue with a comment.
# - skipped or anything else: does nothing.
# Only a run of main's current head counts: pushes run side by side, and an
# older run that finishes later must not close the issue a newer failure
# opened, or reopen one a newer pass closed.
#
#   REPO=o/r RESULT=failure RUN_URL=<url> SHA=<sha> .github/scripts/macos-alert.sh

: "${REPO:?}" "${RESULT:?}" "${RUN_URL:?}" "${SHA:?}"
TITLE="macOS tests fail on main"

# The open issue this script opened, found by its title among the issues the
# workflow's bot opened. The REST list, unlike search, includes an issue opened
# a moment ago.
open_issue() {
  local found
  found="$(gh api --paginate "repos/$REPO/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100" \
    --jq ".[] | select(.pull_request == null and .title == \"$TITLE\") | .number")" || return 1
  echo "${found%%$'\n'*}"
}

case "$RESULT" in
  failure | cancelled | success)
    head="$(gh api "repos/$REPO/commits/main" --jq .sha)"
    if [[ "$head" != "$SHA" ]]; then
      echo "main has moved on from $SHA to $head; its own run reports."
      exit 0
    fi
    ;;
esac

case "$RESULT" in
  failure | cancelled)
    issue="$(open_issue)" || exit 1
    if [[ -z "$issue" ]]; then
      gh issue create --repo "$REPO" --title "$TITLE" \
        --body "The macOS tests ($RESULT) on main at $SHA: $RUN_URL. Pull requests do not run macOS, so this is where a macOS-only failure shows. This issue closes when they pass again."
    else
      gh issue comment "$issue" --repo "$REPO" --body "Still failing ($RESULT) at $SHA: $RUN_URL"
    fi
    ;;
  success)
    issue="$(open_issue)" || exit 1
    if [[ -n "$issue" ]]; then
      gh issue close "$issue" --repo "$REPO" --comment "The macOS tests pass again at $SHA: $RUN_URL"
    fi
    ;;
  *) echo "macOS tests $RESULT: nothing to report." ;;
esac
