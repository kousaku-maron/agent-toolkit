#!/usr/bin/env bash
set -euo pipefail

# Runs dev/check-repo.sh and every test entry point, locally and in CI, and
# fails when any of them fails: dev/test-*.sh for the whole repository and
# <component>/tests/test-*.sh for each component. A new test-*.sh in either
# place runs here without an edit.
#
#   ./dev/run-all.sh                    # every entry point, one at a time
#   ./dev/run-all.sh --parallel         # every entry point, all at once
#   ./dev/run-all.sh --shard <k>/<n>    # the k-th of n shards, its parts at once
#   ./dev/run-all.sh --plan <k>/<n>     # prints the parts of that shard, runs none
#   ./dev/run-all.sh --cost             # prints the cost and the parts, runs none
#   ./dev/run-all.sh --list             # prints entry points, runs none
#   ./dev/run-all.sh [<mode>] <entry point>...  # only the entry points named
#
# CI splits the entry points dev/select-tests.sh picks into shards, one job
# each, and runs --shard in every job. An entry point that cost_of splits into
# parts runs once per part with TEST_PART=<i>/<parts>, and each part goes to
# a shard on its own. Each test works in its own mktemp -d, so the parts share
# no files.

# cost_of <entry point>: prints the CPU seconds the entry point takes, measured
# with /usr/bin/time on a six-CPU Linux machine, and the number of parts it
# splits into. Only an entry point that reads TEST_PART splits. Name an entry
# point here when it costs more than the default; shards are balanced by
# these numbers.
cost_of() {
  case "$1" in
    orca/automations/harvest/tests/test-harvest.sh) echo 780 16 ;;
    dev/test-check-repo.sh) echo 180 4 ;;
    # Each part also builds the wrapper and runs the runner checks: 8s.
    overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh) echo 150 6 ;;
    orca/automations/aerosmith/tests/test-aerosmith.sh) echo 96 2 ;;
    orca/automations/crazy-diamond/tests/test-crazy-diamond.sh) echo 30 1 ;;
    orca/automations/hierophant-green/tests/test-hierophant-green.sh) echo 26 1 ;;
    # These wait more than they compute, so the cost is the time they take.
    plugins/mstack/tests/test-image-skills.sh) echo 18 1 ;;
    overlays/pstack-out-of-tree/tests/test-guardrail-runner.sh) echo 14 1 ;;
    overlays/pstack-out-of-tree/tests/test-opencode-plugin.sh) echo 12 1 ;;
    dev/check-repo.sh) echo 12 1 ;;
    plugins/mstack/tests/test-add-pr-supplements.sh) echo 10 1 ;;
    *) echo 5 1 ;;
  esac
}

usage() {
  echo "usage: $0 [--parallel | --shard <k>/<n> | --plan <k>/<n> | --cost | --list] [<entry point>...]" >&2
  exit 2
}

mode="" shard="" only=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --parallel | --cost | --list)
      [[ -z "$mode" ]] || usage
      mode="${1#--}"
      shift
      ;;
    --shard | --plan)
      [[ -z "$mode" && $# -ge 2 && "$2" =~ ^[1-9][0-9]*/[1-9][0-9]*$ ]] || usage
      mode="${1#--}" shard="$2"
      shift 2
      [[ "${shard%/*}" -le "${shard#*/}" ]] || usage
      ;;
    -*) usage ;;
    *)
      only="$only $1 "
      shift
      ;;
  esac
done

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"

. dev/lib/repo-files.sh
ALL=$(echo dev/check-repo.sh; repo_files | grep -E "$TEST_ENTRY_RE")
for t in $only; do
  if ! printf '%s\n' "$ALL" | grep -qxF "$t"; then
    echo "run-all: '$t' is not a test entry point. ./dev/run-all.sh --list prints them." >&2
    exit 2
  fi
done
ENTRIES=()
while IFS= read -r t; do
  if [[ -z "$only" || "$only" == *" $t "* ]]; then ENTRIES+=("$t"); fi
done <<EOF
$ALL
EOF

if [[ "$mode" == list ]]; then
  printf '%s\n' "${ENTRIES[@]}"
  exit 0
fi

# UNITS: one line "<cost> <entry point> <part>" per part, the costliest first,
# where <part> is <i>/<parts>, or "-" for an entry point that does not split.
UNITS="$(for t in "${ENTRIES[@]}"; do
  read -r cost parts <<<"$(cost_of "$t")"
  if [[ "$parts" -eq 1 ]]; then
    echo "$cost $t -"
  else
    i=1
    while [[ "$i" -le "$parts" ]]; do
      echo "$(((cost + parts - 1) / parts)) $t $i/$parts"
      i=$((i + 1))
    done
  fi
done | LC_ALL=C sort -k1,1nr -k2,2 -k3,3)"

if [[ "$mode" == cost ]]; then
  echo "$UNITS" | awk '{ cost += $1; n++ } END { print cost + 0, n + 0 }'
  exit 0
fi

# kill_tree <pid>: stops the process and every process under it.
kill_tree() {
  local child
  for child in $(pgrep -P "$1" 2>/dev/null); do kill_tree "$child"; done
  kill -TERM "$1" 2>/dev/null || true
}

# run_units <unit lines>: runs every unit at once, each line of its output
# prefixed with [<entry point> <part>] as it comes, and fails if any failed.
# After RUN_ALL_TIMEOUT seconds (600) it names the units still running and
# stops them, so a hung test fails with its output instead of running into
# the CI job's time limit, which keeps no log.
run_units() {
  local status cost t part label failed="" i=0 pids="" watchdog
  status="$(mktemp -d)"
  while read -r cost t part; do
    [[ -n "$t" ]] || continue
    i=$((i + 1))
    label="$t"
    [[ "$part" == - ]] || label="$t $part"
    echo "$label" > "$status/$i.label"
    (
      rc=0
      if [[ "$part" == - ]]; then "./$t" 2>&1 || rc=$?; else TEST_PART="$part" "./$t" 2>&1 || rc=$?; fi
      echo "$rc" > "$status/$i"
    ) > >(awk -v p="[$label] " '{ print p $0; fflush() }') 2>&1 &
    pids="$pids $!"
  done <<EOF
$1
EOF
  (
    sleep "${RUN_ALL_TIMEOUT:-600}"
    for f in "$status"/*.label; do
      [[ -f "${f%.label}" ]] || echo "run-all: $(cat "$f") still runs after ${RUN_ALL_TIMEOUT:-600}s; stopping it." >&2
    done
    # shellcheck disable=SC2086 # process IDs
    for pid in $pids; do kill_tree "$pid"; done
  ) &
  watchdog=$!
  # shellcheck disable=SC2086 # process IDs
  wait $pids || true
  kill "$watchdog" 2>/dev/null || true
  while [[ "$i" -gt 0 ]]; do
    [[ "$(cat "$status/$i" 2>/dev/null)" == 0 ]] || failed="$(cat "$status/$i.label"), $failed"
    i=$((i - 1))
  done
  rm -rf "$status"
  if [[ -n "$failed" ]]; then
    echo "run-all: failed: ${failed%, } (${SECONDS}s)" >&2
    return 1
  fi
}

if [[ "$mode" == parallel ]]; then
  run_units "$(for t in "${ENTRIES[@]}"; do echo "0 $t -"; done)"
  echo "run-all: all ${#ENTRIES[@]} passed in ${SECONDS}s."
  exit 0
fi

if [[ "$mode" == shard || "$mode" == plan ]]; then
  # Longest processing time first: each unit, costliest first, goes to the
  # shard with the least cost so far, the lowest numbered on a tie.
  k="${shard%/*}" n="${shard#*/}"
  LOAD=()
  j=1
  while [[ "$j" -le "$n" ]]; do LOAD[j]=0; j=$((j + 1)); done
  MINE=""
  while read -r cost t part; do
    [[ -n "$t" ]] || continue
    best=1 j=2
    while [[ "$j" -le "$n" ]]; do
      if [[ "${LOAD[j]}" -lt "${LOAD[best]}" ]]; then best="$j"; fi
      j=$((j + 1))
    done
    LOAD[best]=$((LOAD[best] + cost))
    if [[ "$best" -eq "$k" ]]; then MINE="$MINE$cost $t $part"$'\n'; fi
  done <<EOF
$UNITS
EOF
  if [[ "$mode" == plan ]]; then
    printf '%s' "$MINE" | cut -d' ' -f2-
    exit 0
  fi
  if [[ -z "$MINE" ]]; then
    echo "run-all: shard $shard has nothing to run."
    exit 0
  fi
  run_units "${MINE%$'\n'}"
  echo "run-all: shard $shard passed in ${SECONDS}s."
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
