#!/usr/bin/env bash
set -euo pipefail

# Starts check.yml on main after GitHub's Auto-merge merges a pull request, for
# .github/workflows/main-tests.yml. The gate turns Auto-merge on with
# GITHUB_TOKEN, and GitHub starts no push workflow for a merge made with it.
# workflow_dispatch is an event that token may start.
#
# It runs each time a workflow of the pull request at HEAD_SHA completes. The
# merge comes seconds after the last required check, so it waits WAIT_TRIES
# times WAIT_SECONDS for it. It starts nothing for a pull request that did not
# merge or that a person merged, whose push starts check.yml. When main's head
# has a run already, it starts no second one, so running it again is safe.
#
# It fails when it cannot start the run, when no run shows on main after it
# asked for one, and when GitHub could merge but did not while it waited.
#
#   REPO=o/r HEAD_SHA=<sha> .github/scripts/start-main-tests.sh

: "${REPO:?}" "${HEAD_SHA:?}"
WAIT_TRIES="${WAIT_TRIES:-36}"
WAIT_SECONDS="${WAIT_SECONDS:-5}"
BOT="github-actions[bot]"

main_run() {
  local head
  head="$(gh api "repos/$REPO/commits/main" --jq .sha)" || return 1
  gh api "repos/$REPO/actions/workflows/check.yml/runs?branch=main&head_sha=$head&per_page=1" \
    --jq '.workflow_runs[].html_url'
}

pr="$(gh api "repos/$REPO/commits/$HEAD_SHA/pulls" \
  --jq "[.[] | select(.base.ref == \"main\" and .head.sha == \"$HEAD_SHA\") | .number][0] // empty")"
if [[ -z "$pr" ]]; then
  echo "::notice::No pull request to main has the head $HEAD_SHA."
  exit 0
fi

tries=0
while :; do
  # A failed read counts as not merged yet.
  state="$(gh api "repos/$REPO/pulls/$pr" \
    --jq '[.state, .merged_by.login // "-", .auto_merge != null, .mergeable_state, .head.sha] | @tsv')" \
    || state=$'open\t-\ttrue\tunread\t'"$HEAD_SHA"
  IFS=$'\t' read -r open merged_by auto mergeable head_sha <<<"$state"
  if [[ "$head_sha" != "$HEAD_SHA" ]]; then
    echo "::notice::The head of #$pr moved to $head_sha, whose own workflows look for the merge."
    exit 0
  fi
  [[ "$merged_by" != "$BOT" ]] || break
  if [[ "$open" != open || "$auto" != true ]]; then
    echo "::notice::Auto-merge did not merge #$pr (state $open, merged by $merged_by, Auto-merge on: $auto)."
    exit 0
  fi
  tries=$((tries + 1))
  if [[ "$tries" -ge "$WAIT_TRIES" ]]; then
    case "$mergeable" in
      blocked | behind | dirty)
        echo "::notice::#$pr is not ready to merge ($mergeable). The next workflow of #$pr that completes looks again."
        exit 0
        ;;
    esac
    echo "::error::GitHub has not merged #$pr, whose merge state is $mergeable. If it merges later, start the tests with: gh workflow run check.yml --ref main"
    exit 1
  fi
  sleep "$WAIT_SECONDS"
done

run="$(main_run)"
if [[ -n "$run" ]]; then
  echo "::notice::#$pr is merged, and main's head has a run already: $run"
  exit 0
fi

if ! gh api --method POST "repos/$REPO/actions/workflows/check.yml/dispatches" -f ref=main --silent; then
  echo "::error::#$pr is merged, but check.yml did not start on main. Run this job again, or: gh workflow run check.yml --ref main"
  exit 1
fi

# The run shows in the list a moment later. The next run of this script must
# see it, or it would start a second one.
tries=0
until run="$(main_run)" && [[ -n "$run" ]]; do
  tries=$((tries + 1))
  if [[ "$tries" -ge "$WAIT_TRIES" ]]; then
    echo "::error::#$pr is merged and GitHub took the request, but no check.yml run shows on main."
    exit 1
  fi
  sleep "$WAIT_SECONDS"
done
echo "::notice::#$pr is merged. Every test runs on main: $run"
