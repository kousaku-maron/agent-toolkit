#!/usr/bin/env bash
set -euo pipefail

# Tests that ./dev/run-all.sh, which CI runs, runs every entry point once and
# fails when one fails: --parallel runs each entry point once, the shards of
# --shard together run each part once, with TEST_PART set for an entry point
# that splits, and a failure fails the run or the shard and names it. --changed
# runs what dev/select-tests.sh --branch picks. --changed and --parallel run at
# most one entry point per two CPUs at once.
#
#   ./dev/test-run-all.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com \
  GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
FAILURES=0

check() {
  if [[ "$2" == "$3" ]]; then
    echo "ok   - $1"
  else
    printf 'FAIL - %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3"
    FAILURES=$((FAILURES + 1))
  fi
}

# The shards of this repository's entry points hold every part exactly once,
# whatever the number of shards.
parts="$("$ROOT/dev/run-all.sh" --cost | cut -d' ' -f2)"
for n in 1 3 8; do
  planned=""
  k=1
  while [[ "$k" -le "$n" ]]; do
    planned="$planned$("$ROOT/dev/run-all.sh" --plan "$k/$n")"$'\n'
    k=$((k + 1))
  done
  check "$n shards hold every part once" "$parts $parts" \
    "$(printf '%s' "$planned" | grep -c . | tr -d ' ') $(printf '%s' "$planned" | LC_ALL=C sort -u | grep -c . | tr -d ' ')"
done

# A sandbox repository whose entry points stand in for the real ones: each
# reads all of its stdin, which must not be run-all.sh's list, appends its own
# path to $RAN and the number of stand-ins running to $PEAK, and exits with the
# code in $FAILS/<name>, or 0.
REPO="$SANDBOX/repo"
mkdir -p "$REPO/dev/lib"
cp "$ROOT/dev/run-all.sh" "$ROOT/dev/select-tests.sh" "$REPO/dev/"
cp "$ROOT/dev/lib/repo-files.sh" "$ROOT/dev/lib/orca-users.awk" "$REPO/dev/lib/"
STANDINS="dev/check-repo.sh
dev/test-check-repo.sh
dev/test-a.sh
orca/automations/aerosmith/tests/test-aerosmith.sh
overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh
orca/automations/harvest/tests/test-harvest.sh
some/component/tests/test-b.sh"
for t in $STANDINS; do
  mkdir -p "$REPO/$(dirname "$t")"
  cat > "$REPO/$t" <<'STANDIN'
#!/usr/bin/env bash
cat > /dev/null
echo "${0#./}${TEST_PART:+ $TEST_PART}" >> "$RAN"
mkdir "$RUNNING/$$"
ls "$RUNNING" | wc -l | tr -d ' ' >> "$PEAK"
sleep "${HOLD:-0}"
rmdir "$RUNNING/$$"
exit "$(cat "$FAILS/$(basename "$0")" 2>/dev/null || echo 0)"
STANDIN
  chmod +x "$REPO/$t"
done
export RAN="$SANDBOX/ran.txt" FAILS="$SANDBOX/fail" RUNNING="$SANDBOX/running" PEAK="$SANDBOX/peak"
mkdir -p "$FAILS" "$RUNNING" "$SANDBOX/bin"
cat > "$SANDBOX/bin/getconf" <<'GETCONF'
#!/bin/sh
echo "$CPUS"
GETCONF
chmod +x "$SANDBOX/bin/getconf"
export PATH="$SANDBOX/bin:$PATH" CPUS=4

: > "$RAN"
rc=0; "$REPO/dev/run-all.sh" --parallel > "$SANDBOX/out" 2>&1 || rc=$?
check "--parallel passes when every entry point passes" 0 "$rc"
check "--parallel runs every entry point once" "$(printf '%s\n' "$STANDINS" | LC_ALL=C sort)" "$(LC_ALL=C sort "$RAN")"

for t in test-check-repo.sh test-b.sh; do
  rm -f "$FAILS"/*
  echo 1 > "$FAILS/$t"
  rc=0; "$REPO/dev/run-all.sh" --parallel > "$SANDBOX/out" 2>&1 || rc=$?
  check "--parallel fails when $t fails" 1 "$rc"
  check "--parallel names the failed entry point $t" yes "$(grep -q "run-all: failed:.*$t" "$SANDBOX/out" && echo yes || echo no)"
done

rm -f "$FAILS"/*
: > "$PEAK"
HOLD=0.3 "$REPO/dev/run-all.sh" --parallel > /dev/null 2>&1 || true
check "--parallel on 4 CPUs runs 2 entry points at once" 2 "$(sort -n "$PEAK" | tail -n 1)"
for cpus in 1 3; do
  : > "$RAN"
  : > "$PEAK"
  CPUS="$cpus" "$REPO/dev/run-all.sh" --parallel > /dev/null 2>&1 || true
  check "--parallel on $cpus CPUs runs one entry point at a time" 1 "$(sort -n "$PEAK" | tail -n 1)"
  check "--parallel on $cpus CPUs runs the costliest first" "orca/automations/harvest/tests/test-harvest.sh
dev/test-check-repo.sh
overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh
orca/automations/aerosmith/tests/test-aerosmith.sh
dev/check-repo.sh
dev/test-a.sh
some/component/tests/test-b.sh" "$(cat "$RAN")"
done

: > "$RAN"
rc=0; "$REPO/dev/run-all.sh" --parallel dev/test-a.sh some/component/tests/test-b.sh > "$SANDBOX/out" 2>&1 || rc=$?
check "--parallel with entry points passes when they pass" 0 "$rc"
check "--parallel with entry points runs only those" "dev/test-a.sh
some/component/tests/test-b.sh" "$(LC_ALL=C sort "$RAN")"
rc=0; "$REPO/dev/run-all.sh" --parallel dev/test-missing.sh > "$SANDBOX/out" 2>&1 || rc=$?
check "an entry point that does not exist stops the run" 2 "$rc"

# Three shards run every entry point once, and the ones run-all.sh splits once
# per part: dev/test-check-repo.sh in 4, test-aerosmith.sh in 2,
# test-pre-tool-use.sh in 8, and test-harvest.sh in 16.
rm -f "$FAILS"/*
: > "$RAN"
for k in 1 2 3; do
  rc=0; "$REPO/dev/run-all.sh" --shard "$k/3" > "$SANDBOX/out" 2>&1 || rc=$?
  check "--shard $k/3 passes when its parts pass" 0 "$rc"
done
parts_of() {
  case "$1" in
    dev/test-check-repo.sh) echo 4 ;;
    */test-aerosmith.sh) echo 2 ;;
    */test-harvest.sh) echo 16 ;;
    */test-pre-tool-use.sh) echo 8 ;;
    *) echo 1 ;;
  esac
}
want=""
for t in $STANDINS; do
  n="$(parts_of "$t")"
  if [[ "$n" -eq 1 ]]; then want="$want$t"$'\n'; else for i in $(seq 1 "$n"); do want="$want$t $i/$n"$'\n'; done; fi
done
want="$(printf '%s' "$want" | LC_ALL=C sort)"
check "the shards run every part once" "$want" "$(LC_ALL=C sort "$RAN")"
echo 1 > "$FAILS/test-check-repo.sh"
failed=0
for k in 1 2 3; do
  rc=0; "$REPO/dev/run-all.sh" --shard "$k/3" > "$SANDBOX/out" 2>&1 || rc=$?
  if [[ "$rc" -ne 0 ]] && grep -q "run-all: failed: .*dev/test-check-repo.sh [1-4]/4" "$SANDBOX/out"; then failed=$((failed + 1)); fi
done
check "every shard with a failing part fails and names it" yes "$([[ "$failed" -ge 1 ]] && echo yes || echo no)"
rm -f "$FAILS"/*
rc=0; "$REPO/dev/run-all.sh" --shard 9/9 dev/test-a.sh > "$SANDBOX/out" 2>&1 || rc=$?
check "a shard with nothing to run passes" 0 "$rc"
rc=0; "$REPO/dev/run-all.sh" --shard 4/3 > "$SANDBOX/out" 2>&1 || rc=$?
check "a shard past the last stops the run" 2 "$rc"

git -C "$REPO" init -q -b main
git -C "$REPO" add -A
git -C "$REPO" commit -qm base
git -C "$REPO" update-ref refs/remotes/origin/main HEAD
echo "X = 1" > "$REPO/orca/automations/aerosmith/new.py"
: > "$RAN"
: > "$PEAK"
rc=0; HOLD=0.3 "$REPO/dev/run-all.sh" --changed > "$SANDBOX/out" 2>&1 || rc=$?
check "--changed passes when what it picks passes" 0 "$rc"
check "--changed runs what the branch needs, whole" "dev/check-repo.sh
orca/automations/aerosmith/tests/test-aerosmith.sh" "$(LC_ALL=C sort "$RAN")"
check "--changed prints why it picks an entry point" yes \
  "$(grep -qF "orca/automations/aerosmith/tests/test-aerosmith.sh: changed orca/automations/aerosmith/new.py" "$SANDBOX/out" && echo yes || echo no)"
echo 1 > "$FAILS/test-aerosmith.sh"
rc=0; "$REPO/dev/run-all.sh" --changed > "$SANDBOX/out" 2>&1 || rc=$?
check "--changed fails when an entry point fails" 1 "$rc"
check "--changed names the failed entry point" yes "$(grep -q "run-all: failed: orca/automations/aerosmith/tests/test-aerosmith.sh (" "$SANDBOX/out" && echo yes || echo no)"
rm -f "$FAILS"/*

: > "$RAN"
CPUS=2 HOLD=1 "$REPO/dev/run-all.sh" --parallel > /dev/null 2>&1 &
run=$!
while [[ ! -s "$RAN" ]]; do sleep 0.1; done
kill -TERM "$run"
rc=0; wait "$run" || rc=$?
sleep 2
check "an interrupted run starts no more entry points" "130 1" "$rc $(grep -c . "$RAN")"

git -C "$REPO" update-ref -d refs/remotes/origin/main
: > "$RAN"
: > "$PEAK"
rc=0; HOLD=0.3 "$REPO/dev/run-all.sh" --changed > "$SANDBOX/out" 2>&1 || rc=$?
check "--changed without origin/main runs every entry point" "0 $(printf '%s\n' "$STANDINS" | LC_ALL=C sort)" "$rc $(LC_ALL=C sort "$RAN")"
check "--changed on 4 CPUs runs 2 entry points at once" 2 "$(sort -n "$PEAK" | tail -n 1)"
: > "$RAN"
rm "$REPO/dev/lib/orca-users.awk"
git -C "$REPO" update-ref refs/remotes/origin/main HEAD
rc=0; "$REPO/dev/run-all.sh" --changed > "$SANDBOX/out" 2>&1 || rc=$?
check "--changed runs nothing and fails when the selection fails" "yes " "$([[ "$rc" -ne 0 ]] && echo yes || echo no) $(cat "$RAN")"
rc=0; "$REPO/dev/run-all.sh" --changed dev/test-a.sh > "$SANDBOX/out" 2>&1 || rc=$?
check "--changed with an entry point is a usage error" 2 "$rc"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-run-all: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-run-all: all passed."
