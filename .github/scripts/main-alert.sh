#!/usr/bin/env bash
set -euo pipefail

# Keeps one open issue while the tests fail on main, for the main-alert job in
# .github/workflows/check.yml.
#
# RESULTS holds one "<job>=<result>" word per job main-alert needs.
# - Every result is success: closes the open issue with a comment.
# - Any other result: opens the issue, or comments on the one already open.
# - Only test-macos is not success, and each of its shards that did not pass
#   never got a runner: does nothing, because GitHub often has no macOS runner
#   free. It leaves an open issue open, since nothing showed that it is fixed.
#   Once every macOS shard last ran to its end more than MACOS_DAYS ago, passed
#   or failed, it opens the issue or comments as above.
# Only a run of main's current head counts: pushes run side by side, and an
# older run that finishes later must not close the issue a newer failure
# opened, or reopen one a newer pass closed.
#
# The shards come from the jobs of RUN_URL's run and of main's earlier runs. A
# read that fails fails the script.
#
#   REPO=o/r RESULTS="test-ubuntu=failure test-macos=success" RUN_URL=<url>/<run id> SHA=<sha> .github/scripts/main-alert.sh

: "${REPO:?}" "${RESULTS:?}" "${RUN_URL:?}" "${SHA:?}"
TITLE="Tests fail on main"
MACOS_DAYS=3
HISTORY=100

# The REST list, unlike search, includes an issue opened a moment ago.
open_issue() {
  local found
  found="$(gh api --paginate "repos/$REPO/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100" \
    --jq ".[] | select(.pull_request == null and .title == \"$TITLE\") | .number")" || return 1
  echo "${found%%$'\n'*}"
}

# read_macos <run id>: counts the macOS shards of the run: passed, failed,
# no_runner (never got one, whose runner_id is 0), and other (such as one that
# hit its time limit after it started). Sets ended and ended_at to when the last
# one ended, in epoch seconds and as GitHub writes it.
read_macos() {
  local shards conclusion runner epoch at
  passed=0 failed=0 no_runner=0 other=0 ended=0 ended_at=""
  shards="$(gh api "repos/$REPO/actions/runs/$1/jobs?per_page=100" \
    --jq '.jobs[] | select(.name | startswith("test (macos-latest,")) | [.conclusion // "none", .runner_id // 0, (.completed_at // "1970-01-01T00:00:00Z" | fromdate, .)] | @tsv')" || return 1
  while IFS=$'\t' read -r conclusion runner epoch at; do
    case "$conclusion/$runner" in
      /) continue ;;
      skipped/*) other=$((other + 1)) ;;
      */0) no_runner=$((no_runner + 1)) ;;
      success/*) passed=$((passed + 1)) ;;
      failure/*) failed=$((failed + 1)) ;;
      *) other=$((other + 1)) ;;
    esac
    if [[ "$epoch" -gt "$ended" ]]; then ended="$epoch" ended_at="$at"; fi
  done <<<"$shards"
}

# last_macos_run: finds main's newest run whose macOS shards all ran to their
# end, and sets last_url, ended and ended_at, or an empty last_url when none of
# the newest HISTORY runs did.
last_macos_run() {
  local runs id url
  last_url=""
  runs="$(gh api "repos/$REPO/actions/workflows/check.yml/runs?branch=main&per_page=$HISTORY" \
    --jq '.workflow_runs[] | select(.event != "pull_request") | [.id, .html_url] | @tsv')" || return 1
  while IFS=$'\t' read -r id url; do
    [[ -n "$id" ]] || continue
    read_macos "$id" || return 1
    if [[ $((passed + failed)) -gt 0 && $((no_runner + other)) -eq 0 ]]; then
      last_url="$url"
      return
    fi
  done <<<"$runs"
}

unpassed="" macos_only=yes
for result in $RESULTS; do
  [[ "$result" != *=success ]] || continue
  unpassed="${unpassed:+$unpassed, }${result%%=*} (${result#*=})"
  [[ "$result" == test-macos=* ]] || macos_only=no
done

head="$(gh api "repos/$REPO/commits/main" --jq .sha)"
if [[ "$head" != "$SHA" ]]; then
  echo "main has moved on from $SHA to $head; its own run reports."
  exit 0
fi

issue="$(open_issue)"
if [[ -z "$unpassed" ]]; then
  if [[ -n "$issue" ]]; then
    gh issue close "$issue" --repo "$REPO" --comment "The tests pass again at $SHA: $RUN_URL"
  fi
  exit 0
fi

what="These jobs did not pass on main at $SHA: $unpassed. Run: $RUN_URL."
if [[ "$macos_only" == yes ]]; then
  read_macos "${RUN_URL##*/}"
  if [[ "$no_runner" -gt 0 && $((failed + other)) -eq 0 ]]; then
    idle="$no_runner"
    last_macos_run
    if [[ -n "$last_url" && $(($(date +%s) - ended)) -le $((MACOS_DAYS * 86400)) ]]; then
      echo "::notice::GitHub had no runner for $idle macOS shard(s). Every macOS shard last ran at $ended_at: $last_url"
      exit 0
    fi
    # No run found counts as too long ago: nothing shows that macOS ran.
    last="None of the newest $HISTORY runs on main ran every macOS shard."
    if [[ -n "$last_url" ]]; then last="Every macOS shard last ran at $ended_at: $last_url."; fi
    what="The macOS tests have not fully run on main for more than $MACOS_DAYS days, because GitHub had no runner for them. $last The run at $SHA had no runner for $idle macOS shard(s) either: $RUN_URL."
  fi
fi

if [[ -z "$issue" ]]; then
  gh issue create --repo "$REPO" --title "$TITLE" \
    --body "$what A pull request runs only the tests it needs, and never macOS, so a failure can show here first. This issue closes when every job passes again."
else
  gh issue comment "$issue" --repo "$REPO" --body "Still open. $what"
fi
