#!/usr/bin/env bash
set -euo pipefail

# Tests .github/scripts/start-main-tests.sh against a fake gh that keeps one
# pull request and main's check.yml runs: a merge by Auto-merge starts one run
# however often the script runs, a pull request that did not merge or that a
# person merged starts none, and a run that does not start fails the script.
# Also checks that .github/workflows/main-tests.yml runs it after every workflow
# a merge can wait for.
#
#   ./dev/test-start-main-tests.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
START="$ROOT/.github/scripts/start-main-tests.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME" "$SANDBOX/bin"
export PATH="$SANDBOX/bin:$PATH" REPO=o/r HEAD_SHA=abc123 WAIT_TRIES=3 WAIT_SECONDS=0
FAILURES=0

# The fake gh prints what the real one prints after --jq. FAKE/pulls holds the
# number of the pull request whose head was HEAD_SHA, FAKE/pr one line
# "<state> <merged by> <Auto-merge on> <merge state>" per read of it, or "down"
# for a read that fails, the last one repeating, FAKE/head its head now, and
# FAKE/runs one "<sha> <url>" line per check.yml run on main. main's head is
# "merged". A start adds a run, unless FAKE/start holds "refused" (the call
# fails) or "lost" (no run shows), and goes to FAKE/calls. With "flaky" there,
# the first read of the runs after the start fails, and with "down" every one.
# A failed read prints the error body on stdout, as gh does.
FAKE="$SANDBOX/fake"
export FAKE
cat > "$SANDBOX/bin/gh" <<'GH'
#!/usr/bin/env bash
set -euo pipefail
case "$*" in
  "api repos/o/r/commits/abc123/pulls --jq "*)
    [[ ! -f "$FAKE/api-down" ]] || { echo '{"message":"HTTP 502"}'; exit 1; }
    cat "$FAKE/pulls" ;;
  "api repos/o/r/pulls/7 --jq "*)
    line="$(head -n 1 "$FAKE/pr")"
    if [[ "$(grep -c . "$FAKE/pr")" -gt 1 ]]; then
      sed 1d "$FAKE/pr" > "$FAKE/pr.new"
      mv "$FAKE/pr.new" "$FAKE/pr"
    fi
    [[ "$line" != down ]] || { echo '{"message":"HTTP 502"}'; exit 1; }
    echo "$line $(cat "$FAKE/head")" | tr ' ' '\t'
    ;;
  "api repos/o/r/commits/main --jq .sha") echo merged ;;
  "api repos/o/r/actions/workflows/check.yml/runs?branch=main&head_sha=merged&per_page=1 --jq "*)
    how="$(cat "$FAKE/start" 2>/dev/null || true)"
    if [[ -s "$FAKE/calls" && ( "$how" == flaky || "$how" == down ) ]]; then
      [[ "$how" == down ]] || rm "$FAKE/start"
      echo '{"message":"HTTP 502"}'
      exit 1
    fi
    sed -n 's/^merged //p' "$FAKE/runs" | head -n 1 ;;
  "api --method POST repos/o/r/actions/workflows/check.yml/dispatches -f ref=main --silent")
    echo start >> "$FAKE/calls"
    case "$(cat "$FAKE/start" 2>/dev/null || true)" in
      refused) echo "fake gh: HTTP 403" >&2; exit 1 ;;
      lost) ;;
      *) echo "merged https://example.invalid/run/1" >> "$FAKE/runs" ;;
    esac
    ;;
  *) echo "fake gh: unexpected: $*" >&2; exit 2 ;;
esac
GH
chmod +x "$SANDBOX/bin/gh"

check() {
  if [[ "$2" == "$3" ]]; then
    echo "ok   - $1"
  else
    printf 'FAIL - %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3"
    FAILURES=$((FAILURES + 1))
  fi
}

# fresh <pull request line>...: a new fake whose main has a run only of an older
# commit.
fresh() {
  rm -rf "$FAKE"
  mkdir -p "$FAKE"
  echo 7 > "$FAKE/pulls"
  echo "$HEAD_SHA" > "$FAKE/head"
  printf '%s\n' "$@" > "$FAKE/pr"
  echo "older https://example.invalid/run/0" > "$FAKE/runs"
  : > "$FAKE/calls"
}

# start: runs the script once and prints its exit code and the number of runs
# it has started on this fake so far. Its output goes to OUT.
OUT="$SANDBOX/out"
start() {
  local rc=0
  "$START" > "$OUT" 2>&1 || rc=$?
  echo "exit $rc, started $(grep -c . "$FAKE/calls" || true)"
}
says() { if grep -q "$1" "$OUT"; then echo yes; else echo no; fi; }

MERGED="closed github-actions[bot] true unknown"
WAITING="open - true"

fresh "$MERGED"
check "a merge by Auto-merge starts one run" "exit 0, started 1" "$(start)"
check "the workflows of the same pull request that complete later start no second run" "exit 0, started 1" "$(start > /dev/null; start)"
fresh "$WAITING blocked" "$WAITING clean" "$MERGED"
check "a merge that comes while it waits starts one run" "exit 0, started 1" "$(start)"
fresh down "$WAITING clean" "$MERGED"
check "a failed read of the pull request while it waits is tried again" "exit 0, started 1" "$(start)"
fresh "$MERGED"
echo flaky > "$FAKE/start"
check "a failed read of the runs after the start is tried again" "exit 0, started 1" "$(start)"
fresh "$MERGED"
echo def456 > "$FAKE/head"
check "a merge of a later head starts none: that head's workflows start it" "exit 0, started 0" "$(start)"
fresh "$MERGED"
echo "merged https://example.invalid/run/9" >> "$FAKE/runs"
check "a merge whose commit has a run already starts none" "exit 0, started 0" "$(start)"

fresh "closed o false unknown"
check "a merge by a person starts none: the push starts it" "exit 0, started 0" "$(start)"
fresh "closed o true unknown"
check "a merge by a person's Auto-merge starts none either" "exit 0, started 0" "$(start)"
fresh "closed - false unknown"
check "a closed pull request that did not merge starts none" "exit 0, started 0" "$(start)"
fresh "open - false clean"
check "a pull request held for the owner starts none" "exit 0, started 0" "$(start)"
for state in blocked behind dirty; do
  fresh "$WAITING $state"
  check "a pull request that stays $state starts none" "exit 0, started 0" "$(start)"
done
fresh "$MERGED"
: > "$FAKE/pulls"
check "a head with no pull request to main starts none" "exit 0, started 0" "$(start)"

fresh "$MERGED"
echo refused > "$FAKE/start"
check "a start GitHub refuses fails" "exit 1, started 1" "$(start)"
check "and says so in an error annotation" yes "$(says '^::error::#7 is merged, but check.yml did not start')"
rm "$FAKE/start"
check "running it again after that starts the run" "exit 0, started 2" "$(start)"
fresh "$MERGED"
echo lost > "$FAKE/start"
check "a start after which no run shows fails" "exit 1, started 1" "$(start)"
check "and says so in an error annotation" yes "$(says '^::error::.*no check.yml run shows on main')"
fresh "$MERGED"
echo down > "$FAKE/start"
check "a start whose run can never be read fails" "exit 1, started 1" "$(start)"
fresh "$WAITING clean"
check "a merge GitHub does not make although it could fails" "exit 1, started 0" "$(start)"
fresh "$MERGED"
touch "$FAKE/api-down"
check "no answer from GitHub fails" "exit 1, started 0" "$(start)"
fresh down
check "a pull request that can never be read fails" "exit 1, started 0" "$(start)"

# main-tests.yml runs the script after each workflow with a check that the main
# ruleset requires: whichever completes last, the merge comes after it.
WORKFLOWS="$ROOT/.github/workflows"
WF="$WORKFLOWS/main-tests.yml"
listed="$(sed -n 's/^    workflows: \[\(.*\)\]$/\1/p' "$WF" | tr -d ' ' | tr ',' '\n' | LC_ALL=C sort)"
required="$(grep -o '"context": "[^"]*"' "$ROOT/.github/rulesets/main.json" | sed 's/^"context": "//; s/"$//' \
  | while IFS= read -r name; do grep -lxF "    name: $name" "$WORKFLOWS"/*.yml; done \
  | while IFS= read -r file; do sed -n 's/^name: //p' "$file"; done | LC_ALL=C sort -u)"
check "main-tests.yml follows every workflow with a required check" "$required" "$listed"
check "main-tests.yml runs only for this repository's pull requests" 1 \
  "$(grep -cxF "    if: github.event.workflow_run.event == 'pull_request' && github.event.workflow_run.head_repository.full_name == github.repository" "$WF")"
check "main-tests.yml checks out main, never the pull request" "1 0" \
  "$(grep -c 'uses: actions/checkout@' "$WF") $(grep -c '^ *ref:' "$WF" || true)"
check "main-tests.yml runs the script" 1 "$(grep -cxF '        run: .github/scripts/start-main-tests.sh' "$WF")"
check "check.yml takes the start" 1 "$(grep -cx '  workflow_dispatch:' "$WORKFLOWS/check.yml")"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-start-main-tests: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-start-main-tests: all passed."
