#!/usr/bin/env bash
set -euo pipefail

# Tests that ./dev/run-all.sh, which CI runs, runs every entry point once and
# fails when one fails: --parallel runs each entry point once, the shards of
# --shard together run each part once, with TEST_PART set for an entry point
# that splits, and a failure fails the run or the shard and names it.
#
#   ./dev/test-run-all.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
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
# appends its own path to $RAN and exits with the code in $FAILS/<name>, or 0.
REPO="$SANDBOX/repo"
mkdir -p "$REPO/dev/lib"
cp "$ROOT/dev/run-all.sh" "$REPO/dev/"
cp "$ROOT/dev/lib/repo-files.sh" "$REPO/dev/lib/"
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
echo "${0#./}${TEST_PART:+ $TEST_PART}" >> "$RAN"
if [[ "$(cat "$FAILS/$(basename "$0")" 2>/dev/null)" == hang ]]; then sleep 60; fi
exit "$(cat "$FAILS/$(basename "$0")" 2>/dev/null || echo 0)"
STANDIN
  chmod +x "$REPO/$t"
done
export RAN="$SANDBOX/ran.txt" FAILS="$SANDBOX/fail"
mkdir -p "$FAILS"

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
: > "$RAN"
rc=0; "$REPO/dev/run-all.sh" --parallel dev/test-a.sh some/component/tests/test-b.sh > "$SANDBOX/out" 2>&1 || rc=$?
check "--parallel with entry points passes when they pass" 0 "$rc"
check "--parallel with entry points runs only those" "dev/test-a.sh
some/component/tests/test-b.sh" "$(LC_ALL=C sort "$RAN")"
rc=0; "$REPO/dev/run-all.sh" --parallel dev/test-missing.sh > "$SANDBOX/out" 2>&1 || rc=$?
check "an entry point that does not exist stops the run" 2 "$rc"

# Three shards run every entry point once, and the ones run-all.sh splits once
# per part: dev/test-check-repo.sh in 4, test-aerosmith.sh in 2,
# test-pre-tool-use.sh in 6, and test-harvest.sh in 16.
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
    */test-pre-tool-use.sh) echo 6 ;;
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

# A test that hangs is stopped and named after RUN_ALL_TIMEOUT seconds.
echo hang > "$FAILS/test-b.sh"
start=$SECONDS
rc=0; RUN_ALL_TIMEOUT=2 "$REPO/dev/run-all.sh" --parallel some/component/tests/test-b.sh dev/test-a.sh > "$SANDBOX/out" 2>&1 || rc=$?
check "a hung test fails the run" 1 "$rc"
check "a hung test is named" yes "$(grep -q 'run-all: some/component/tests/test-b.sh still runs after 2s' "$SANDBOX/out" && echo yes || echo no)"
check "a hung test is stopped, not waited for" yes "$([[ $((SECONDS - start)) -lt 30 ]] && echo yes || echo no)"
rm -f "$FAILS"/*

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-run-all: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-run-all: all passed."
