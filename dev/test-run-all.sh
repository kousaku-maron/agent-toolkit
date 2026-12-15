#!/usr/bin/env bash
set -euo pipefail

# Tests that ./dev/run-all.sh --parallel, which CI runs, runs every entry point
# once and fails when one fails: the groups together hold every entry point of
# this repository exactly once, and in a sandbox of stand-in tests --parallel
# passes only when every group passes.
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

all=$("$ROOT/dev/run-all.sh" --list | LC_ALL=C sort)
grouped="" empty=""
for g in $("$ROOT/dev/run-all.sh" --groups); do
  if entries=$("$ROOT/dev/run-all.sh" --list --group "$g" 2>/dev/null); then
    grouped="$grouped$entries"$'\n'
  else
    empty="$empty $g"
  fi
done
check "every group has an entry point" "" "$empty"
check "the groups hold every entry point exactly once" "$all" "$(printf '%s' "$grouped" | LC_ALL=C sort)"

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
echo "${0#./}" >> "$RAN"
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

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-run-all: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-run-all: all passed."
