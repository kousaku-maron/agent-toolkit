#!/usr/bin/env bash
set -euo pipefail

# Runs dev/check-repo.sh and every test entry point, locally and in CI, and
# fails when any of them fails: dev/test-*.sh for the whole repository and
# <component>/tests/test-*.sh for each component. A new test-*.sh in either
# place runs here without an edit.
#
#   ./dev/run-all.sh                 # every entry point
#   ./dev/run-all.sh --group <name>  # only the entry points of one group
#   ./dev/run-all.sh --groups        # prints the group names
#   ./dev/run-all.sh --list [--group <name>]  # prints entry points, runs none
#
# CI runs each group as a job of its own (.github/workflows/check.yml), so the
# slowest group, not the sum, sets how long a run takes. dev/test-run-all.sh
# fails when the workflow's groups differ from TEST_GROUPS.

TEST_GROUPS=(test-check-repo aerosmith-pre-tool-use other)

# group_of <entry point>: prints the group the entry point runs in. Every entry
# point not named here is in "other", so a new test runs in CI without an edit.
group_of() {
  case "$1" in
    dev/test-check-repo.sh) echo test-check-repo ;;
    orca/automations/aerosmith/tests/test-aerosmith.sh | overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh)
      echo aerosmith-pre-tool-use ;;
    *) echo other ;;
  esac
}

usage() {
  echo "usage: $0 [--list] [--group <$(IFS='|'; echo "${TEST_GROUPS[*]}")>] | --groups" >&2
  exit 2
}

group="" list=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --group)
      [[ $# -ge 2 ]] || usage
      group="$2"
      shift 2
      ;;
    --groups)
      printf '%s\n' "${TEST_GROUPS[@]}"
      exit 0
      ;;
    --list)
      list=1
      shift
      ;;
    *) usage ;;
  esac
done
if [[ -n "$group" && " ${TEST_GROUPS[*]} " != *" $group "* ]]; then
  echo "run-all: no group '$group'." >&2
  usage
fi

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
. dev/lib/repo-files.sh
ENTRIES=()
while IFS= read -r t; do
  if [[ -z "$group" || "$(group_of "$t")" == "$group" ]]; then ENTRIES+=("$t"); fi
done < <(echo dev/check-repo.sh; repo_files | grep -E "$TEST_ENTRY_RE")
if [[ ${#ENTRIES[@]} -eq 0 ]]; then
  echo "run-all: group '$group' has no entry points. Remove it from TEST_GROUPS and group_of in dev/run-all.sh, and from .github/workflows/check.yml." >&2
  exit 1
fi
if [[ -n "$list" ]]; then
  printf '%s\n' "${ENTRIES[@]}"
  exit 0
fi
failed=""
for t in "${ENTRIES[@]}"; do
  echo "== $t"
  "./$t" || failed="$failed $t"
done
if [[ -n "$failed" ]]; then
  echo "run-all: failed:$failed" >&2
  exit 1
fi
echo "run-all: all ${#ENTRIES[@]} passed."
