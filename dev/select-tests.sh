#!/usr/bin/env bash
set -euo pipefail

# Decides what the check-repo jobs in .github/workflows/check.yml run, and
# prints it as GitHub step outputs:
#
#   runners={"ubuntu-latest":"ubuntu-latest","macos-latest":"<runner>"}
#   tests={"ubuntu-latest":"<entry points>","macos-latest":"<entry points>"}
#
#   ./dev/select-tests.sh --event <event>  # CI: pull_request reads the diff
#   ./dev/select-tests.sh --changed        # reads changed paths on stdin
#
# A pull_request run checks out the merge commit, so HEAD^1..HEAD is what the
# pull request changes. Any other event, such as a push to main or the daily
# schedule, runs every entry point on both systems, and so does a diff that
# cannot be read.
#
# A pull request runs dev/check-repo.sh and the tests of the components its
# files belong to (scope_of). macOS runs the same entry points unless every
# changed file is under orca/, whose bots run only on Linux. A skipped macOS
# job runs on ubuntu-latest and runs nothing, so it reports its required check
# without waiting for a macOS runner.

# scope_of <path>: prints the prefixes of the entry points a change to <path>
# runs, or "all" for a file this table does not place.
scope_of() {
  case "$1" in
    # The bots import orca/lib.
    orca/lib/*) echo orca/lib/tests/ orca/automations/ ;;
    # orca/automations/tests/ checks every bot's automation.json and skill.
    orca/automations/*/*) echo "orca/automations/$(echo "$1" | cut -d/ -f3)/tests/" orca/automations/tests/ ;;
    orca/*) echo orca/ ;;
    overlays/pstack-out-of-tree/*) echo overlays/pstack-out-of-tree/tests/ ;;
    # dev/test-marketplace.sh checks how every plugin and skill is listed.
    plugins/mstack/*) echo plugins/mstack/tests/ dev/test-marketplace.sh ;;
    # .github/workflows/orca-build.yml builds and tests it.
    vscode-extensions/orca-build/*) echo ;;
    *) echo all ;;
  esac
}

usage() {
  echo "usage: $0 --event <event> | --changed" >&2
  exit 2
}

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"

changed="" prefixes="" macos=""
case "${1:-}" in
  --event)
    [[ $# -eq 2 ]] || usage
    if [[ "$2" != pull_request ]] || ! changed=$(git -c core.quotePath=false diff --name-only HEAD^1 HEAD); then
      prefixes=all macos=1
    fi
    ;;
  --changed)
    [[ $# -eq 1 ]] || usage
    changed=$(cat)
    ;;
  *) usage ;;
esac

while IFS= read -r path; do
  [[ -n "$path" ]] || continue
  prefixes="$prefixes $(scope_of "$path")"
  [[ "$path" == orca/* ]] || macos=1
done <<EOF
$changed
EOF

tests=""
while IFS= read -r t; do
  keep=""
  if [[ "$t" == dev/check-repo.sh || " $prefixes " == *" all "* ]]; then keep=1; fi
  for p in $prefixes; do
    if [[ "$t" == "$p"* ]]; then keep=1; fi
  done
  if [[ -n "$keep" ]]; then tests="${tests:+$tests }$t"; fi
done <<EOF
$(./dev/run-all.sh --list)
EOF

# macOS runs on a pinned image: macos-latest jobs were left without a runner and cancelled.
if [[ -n "$macos" ]]; then
  echo "runners={\"ubuntu-latest\":\"ubuntu-latest\",\"macos-latest\":\"macos-14\"}"
  echo "tests={\"ubuntu-latest\":\"$tests\",\"macos-latest\":\"$tests\"}"
else
  echo "runners={\"ubuntu-latest\":\"ubuntu-latest\",\"macos-latest\":\"ubuntu-latest\"}"
  echo "tests={\"ubuntu-latest\":\"$tests\",\"macos-latest\":\"\"}"
fi
