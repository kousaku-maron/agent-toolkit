#!/usr/bin/env bash
set -euo pipefail

# Runs dev/check-repo.sh and every test entry point, locally and in CI, and
# fails when any of them fails: dev/test-*.sh for the whole repository and
# <component>/tests/test-*.sh for each component. A new test-*.sh in either
# place runs here without an edit.
#
#   ./dev/run-all.sh                 # every entry point, one at a time
#   ./dev/run-all.sh --parallel      # every entry point, the groups at once
#   ./dev/run-all.sh --group <name>  # only the entry points of one group
#   ./dev/run-all.sh --groups        # prints the group names
#   ./dev/run-all.sh --list [--group <name>]  # prints entry points, runs none
#   ./dev/run-all.sh [--parallel] <entry point>...  # only the entry points named
#
# CI runs --parallel with the entry points dev/select-tests.sh picks, so the
# slowest group, not the sum, sets how long a run takes. Each test works in its
# own mktemp -d, so the groups share no files.

TEST_GROUPS=(test-check-repo aerosmith-pre-tool-use harvest other)

# group_of <entry point>: prints the group the entry point runs in. Every entry
# point not named here is in "other", so a new test runs without an edit. Name
# a test here when "other" grows slower than the slowest group.
group_of() {
  case "$1" in
    dev/test-check-repo.sh) echo test-check-repo ;;
    orca/automations/aerosmith/tests/test-aerosmith.sh | overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh)
      echo aerosmith-pre-tool-use ;;
    orca/automations/harvest/tests/test-harvest.sh) echo harvest ;;
    *) echo other ;;
  esac
}

usage() {
  echo "usage: $0 [--parallel | --list | --group <$(IFS='|'; echo "${TEST_GROUPS[*]}")> | --list --group <name> | --groups] [<entry point>...]" >&2
  exit 2
}

group="" list="" parallel="" only=""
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
    --parallel)
      parallel=1
      shift
      ;;
    -*) usage ;;
    *)
      only="$only $1 "
      shift
      ;;
  esac
done
if [[ -n "$parallel" && -n "$group$list" ]]; then usage; fi
if [[ -n "$group" && " ${TEST_GROUPS[*]} " != *" $group "* ]]; then
  echo "run-all: no group '$group'." >&2
  usage
fi

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"

. dev/lib/repo-files.sh
ALL=$(echo dev/check-repo.sh; repo_files | grep -E "$TEST_ENTRY_RE")
for t in $only; do
  if ! printf '%s\n' "$ALL" | grep -qxF "$t"; then
    echo "run-all: '$t' is not a test entry point. ./dev/run-all.sh --list prints them." >&2
    exit 2
  fi
done

if [[ -n "$parallel" ]]; then
  # Each group's lines print as they come, prefixed with [<group>], so a run
  # cut off by a timeout still shows how far each group got. A group passed
  # only if it wrote 0 to its status file.
  STATUS="$(mktemp -d)"
  trap 'rm -rf "$STATUS"' EXIT
  for g in "${TEST_GROUPS[@]}"; do
    # shellcheck disable=SC2086 # entry points hold no spaces
    { ./dev/run-all.sh --group "$g" $only 2>&1; echo "$?" > "$STATUS/$g"; } |
      awk -v p="[$g] " '{ print p $0; fflush() }' &
  done
  wait
  failed=""
  for g in "${TEST_GROUPS[@]}"; do
    [[ "$(cat "$STATUS/$g" 2>/dev/null)" == 0 ]] || failed="$failed $g"
  done
  if [[ -n "$failed" ]]; then
    echo "run-all: failed groups:$failed (${SECONDS}s)" >&2
    exit 1
  fi
  echo "run-all: all ${#TEST_GROUPS[@]} groups passed in ${SECONDS}s."
  exit 0
fi

ENTRIES=()
while IFS= read -r t; do
  if [[ -n "$only" && "$only" != *" $t "* ]]; then continue; fi
  if [[ -z "$group" || "$(group_of "$t")" == "$group" ]]; then ENTRIES+=("$t"); fi
done <<EOF
$ALL
EOF
if [[ ${#ENTRIES[@]} -eq 0 && -n "$only" ]]; then
  echo "run-all: no entry point named is in this group."
  exit 0
fi
if [[ ${#ENTRIES[@]} -eq 0 ]]; then
  echo "run-all: group '$group' has no entry points. Remove it from TEST_GROUPS and group_of in dev/run-all.sh." >&2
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
  echo "run-all: failed:$failed (${SECONDS}s)" >&2
  exit 1
fi
echo "run-all: all ${#ENTRIES[@]} passed in ${SECONDS}s."
