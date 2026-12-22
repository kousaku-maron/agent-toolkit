#!/usr/bin/env bash
set -euo pipefail

# Tests .github/scripts/main-alert.sh against a fake gh that keeps the open
# issues: a failed or unfinished test job on main, on Linux or macOS, opens one
# issue that names it, a failure while it is open comments on it instead of
# opening another, and a pass closes it. macOS shards that only got no runner
# open it once every shard last ran more than 3 days ago, and never close it. Also checks that check.yml runs the
# alert on main only, with the result of every test job main runs.
#
#   ./dev/test-main-alert.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
ALERT="$ROOT/.github/scripts/main-alert.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME" "$SANDBOX/bin"
export PATH="$SANDBOX/bin:$PATH" REPO=o/r RUN_URL=https://example.invalid/run/1 SHA=abc123
FAILURES=0

# The fake gh keeps FAKE/open, one "<number> <title>" line per open issue the
# bot opened, FAKE/next, the next issue number, and FAKE/head, main's head.
# FAKE/api-down makes the issue list fail. It answers the issue list
# as gh does after --jq (the numbers whose title matches), appends every write to
# FAKE/calls, and puts the last text written in FAKE/text. FAKE/jobs-<run id>
# holds one "<conclusion> <runner id> <end in epoch seconds> <end>" line per
# macOS shard of that run, and FAKE/runs one "<run id> <url>" line per run on
# main, the newest first. A read of a file that is missing fails.
FAKE="$SANDBOX/fake"
export FAKE
cat > "$SANDBOX/bin/gh" <<'GH'
#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "api repos/o/r/commits/main") cat "$FAKE/head" ;;
  "api repos/o/r/actions/runs/"*"/jobs?per_page=100")
    id="${2#repos/o/r/actions/runs/}"
    tr ' ' '\t' < "$FAKE/jobs-${id%%/*}" ;;
  "api repos/o/r/actions/workflows/check.yml/runs?branch=main&per_page=100") tr ' ' '\t' < "$FAKE/runs" ;;
  "api --paginate")
    [[ ! -f "$FAKE/api-down" ]] || { echo "fake gh: HTTP 502" >&2; exit 1; }
    [[ "$3" == "repos/o/r/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100" ]] || { echo "fake gh: unexpected $3" >&2; exit 1; }
    title="$(sed -n 's/.*\.title == "\([^"]*\)".*/\1/p' <<<"$5")"
    while read -r n t; do [[ "$t" != "$title" ]] || echo "$n"; done < "$FAKE/open"
    ;;
  "issue create")
    n="$(cat "$FAKE/next")"
    echo "$((n + 1))" > "$FAKE/next"
    [[ "$5" == --title ]] || { echo "fake gh: no --title" >&2; exit 1; }
    echo "$n $6" >> "$FAKE/open"
    echo "create $n" >> "$FAKE/calls"
    echo "$8" > "$FAKE/text"
    ;;
  "issue comment")
    echo "comment $3" >> "$FAKE/calls"
    echo "$7" > "$FAKE/text"
    ;;
  "issue close")
    grep -v "^$3 " "$FAKE/open" > "$FAKE/open.new" || true
    mv "$FAKE/open.new" "$FAKE/open"
    echo "close $3" >> "$FAKE/calls"
    ;;
  *) echo "fake gh: unexpected $*" >&2; exit 1 ;;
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

# results <select> <test-ubuntu> <test-macos>: RESULTS as check.yml passes it.
results() { echo "select=$1 test-ubuntu=$2 test-macos=$3"; }
PASS="$(results success success success)"
LINUX="$(results success failure success)"
MACOS="$(results success success failure)"

DAY=86400
NOW="$(date +%s)"
# shard <conclusion> <runner id> [<seconds ago it ended>]
shard() { echo "$1 $2 $((NOW - ${3:-0})) ended-${3:-0}-ago"; }

# shards: the macOS shards of the run, for the test-macos result in $1. In a run
# that GitHub reports as abandoned, one shard passed and one got no runner.
shards() {
  case "$1" in
    *test-macos=failure) shard failure 11; shard success 12 ;;
    *test-macos=cancelled) shard cancelled 11; shard success 12 ;;
    *test-macos=abandoned) shard cancelled 0; shard success 12 ;;
    *test-macos=skipped) shard skipped 0 ;;
  esac
}

# history: the runs before this one. The newer has a shard that got no runner,
# so the older, which ended LAST seconds ago, is the last one that ran them all.
# Without LAST no run did.
history() {
  printf '%s\n' "1 $RUN_URL" "6 https://example.invalid/run/6" "5 https://example.invalid/run/5" > "$FAKE/runs"
  { shard cancelled 0 60; shard success 12 60; } > "$FAKE/jobs-6"
  { shard failure 11 "${LAST:-0}"; shard success 12 "$((${LAST:-0} + 60))"; } > "$FAKE/jobs-5"
  [[ -n "${LAST:-}" ]] || shard cancelled 11 60 > "$FAKE/jobs-5"
}

# run <RESULTS>...: runs the alert once per RESULTS from no open issue, and
# prints the writes it made, then the issues left open. SHARDS replaces the
# macOS shards of every one of them.
run() {
  rm -rf "$FAKE"
  mkdir -p "$FAKE"
  : > "$FAKE/open"
  : > "$FAKE/calls"
  echo 7 > "$FAKE/next"
  echo "$SHA" > "$FAKE/head"
  # Another issue of the bot with another title stays out of it.
  echo "3 Something else" >> "$FAKE/open"
  local r
  history
  for r in "$@"; do
    printf '%s\n' "${SHARDS:-$(shards "$r")}" > "$FAKE/jobs-1"
    RESULTS="$r" "$ALERT" > /dev/null
  done
  tr '\n' ';' < "$FAKE/calls"
  echo "| open: $(grep -v '^3 ' "$FAKE/open" | cut -d' ' -f1 | tr '\n' ' ')"
}
text_has() { if grep -qF -- "$1" "$FAKE/text"; then echo yes; else echo no; fi; }

check "a Linux failure opens an issue" "create 7;| open: 7 " "$(run "$LINUX")"
check "the issue names the failed job, and only that one" yes "$(text_has "abc123: test-ubuntu (failure). Run: ")"
check "the issue links the run" yes "$(text_has "$RUN_URL")"
check "a macOS failure opens an issue" "create 7;| open: 7 " "$(run "$MACOS")"
check "a failure on both opens one issue" "create 7;| open: 7 " "$(run "$(results success failure failure)")"
check "the issue names both" yes "$(text_has "abc123: test-ubuntu (failure), test-macos (failure). Run: ")"
check "a macOS shard cut off after it started opens an issue" "create 7;| open: 7 " "$(run "$(results success success cancelled)")"
check "the issue says cancelled" yes "$(text_has "test-macos (cancelled)")"
for result in cancelled abandoned; do
  check "a Linux job GitHub reports as $result opens an issue" "create 7;| open: 7 " "$(run "$(results success "$result" success)")"
done
check "a failed selection, which skips macOS, opens an issue" "create 7;| open: 7 " "$(run "$(results failure failure skipped)")"
check "a failure while the issue is open comments on it" "create 7;comment 7;comment 7;| open: 7 " \
  "$(run "$LINUX" "$MACOS" "$LINUX")"
check "the comment names the failed job and links the run" yes "$(text_has "abc123: test-ubuntu (failure). Run: $RUN_URL")"

# macOS shards that got no runner.
NO_RUNNER="$(results success success abandoned)"
NONE="$(shard cancelled 0; shard cancelled 0)"
LAST=$((2 * DAY))
check "one macOS shard with no runner opens nothing" "| open: " "$(run "$NO_RUNNER")"
check "no macOS shard with a runner opens nothing" "| open: " "$(SHARDS="$NONE" run "$NO_RUNNER")"
check "nor when GitHub reports the job as cancelled" "| open: " "$(SHARDS="$NONE" run "$(results success success cancelled)")"
LAST=$((3 * DAY - 600))
check "nor just under 3 days after every shard last ran" "| open: " "$(run "$NO_RUNNER")"
check "a run with no runner leaves an open issue open and silent" "create 7;| open: 7 " "$(run "$LINUX" "$NO_RUNNER")"
check "the next full pass closes it" "create 7;close 7;| open: " "$(run "$LINUX" "$NO_RUNNER" "$PASS")"
check "a Linux failure with no macOS runner opens an issue" "create 7;| open: 7 " "$(run "$(results success failure abandoned)")"
check "the issue names both" yes "$(text_has "test-ubuntu (failure), test-macos (abandoned)")"
check "a macOS shard that failed beside one with no runner opens an issue" "create 7;| open: 7 " \
  "$(SHARDS="$(shard failure 11; shard cancelled 0)" run "$NO_RUNNER")"
check "a macOS shard cut off beside one with no runner opens an issue" "create 7;| open: 7 " \
  "$(SHARDS="$(shard cancelled 11; shard cancelled 0)" run "$NO_RUNNER")"
LAST=$((3 * DAY + 600))
check "more than 3 days after every shard last ran, it opens one issue" "create 7;comment 7;| open: 7 " "$(run "$NO_RUNNER" "$NO_RUNNER")"
check "the text says when they last ran and links that run" yes \
  "$(text_has "Every macOS shard last ran at ended-$LAST-ago: https://example.invalid/run/5.")"
check "the text counts the shards of this run with no runner" yes "$(text_has "had no runner for 1 macOS shard(s) either: $RUN_URL.")"
LAST=""
check "with no run that ran every shard, it opens an issue" "create 7;| open: 7 " "$(run "$NO_RUNNER")"
check "the issue says that it found none" yes "$(text_has "None of the newest 100 runs on main ran every macOS shard.")"
check "a macOS job that is skipped opens an issue" "create 7;| open: 7 " "$(run "$(results success success skipped)")"

check "a pass closes the open issue" "create 7;close 7;| open: " "$(run "$LINUX" "$PASS")"
check "a failure after the pass opens a new issue" "create 7;close 7;create 8;| open: 8 " "$(run "$LINUX" "$PASS" "$MACOS")"
check "a pass with no open issue does nothing" "| open: " "$(run "$PASS")"
check "the other issue of the bot is left alone" "3 Something else" "$(grep '^3 ' "$FAKE/open")"

# A run of a commit main has moved on from changes nothing: a newer run
# reports for main.
superseded() {
  rm -rf "$FAKE"
  mkdir -p "$FAKE"
  echo "7 Tests fail on main" > "$FAKE/open"
  : > "$FAKE/calls"
  echo 8 > "$FAKE/next"
  echo def456 > "$FAKE/head"
  RESULTS="$1" "$ALERT" > /dev/null
  tr '\n' ';' < "$FAKE/calls"
  echo "| open: $(cut -d' ' -f1 "$FAKE/open" | tr '\n' ' ')"
}
check "an older run's pass leaves the issue a newer failure opened" "| open: 7 " "$(superseded "$PASS")"
check "an older run's failure adds nothing" "| open: 7 " "$(superseded "$LINUX")"

# A failed issue lookup fails the job instead of opening a second issue or
# leaving the issue open with a green job.
for r in "$LINUX" "$PASS"; do
  rm -rf "$FAKE"; mkdir -p "$FAKE"; : > "$FAKE/open"; : > "$FAKE/calls"; echo 7 > "$FAKE/next"; echo "$SHA" > "$FAKE/head"
  touch "$FAKE/api-down"
  rc=0; RESULTS="$r" "$ALERT" > /dev/null 2>&1 || rc=$?
  check "a failed issue lookup fails the alert ($r)" "1 " "$rc $(tr '\n' ';' < "$FAKE/calls")"
done

# A failed read of the shards or of the history fails the job too.
for gone in jobs-1 runs jobs-6; do
  rm -rf "$FAKE"; mkdir -p "$FAKE"; : > "$FAKE/open"; : > "$FAKE/calls"; echo 7 > "$FAKE/next"; echo "$SHA" > "$FAKE/head"
  history
  shards "$NO_RUNNER" > "$FAKE/jobs-1"
  rm "$FAKE/$gone"
  rc=0; RESULTS="$NO_RUNNER" "$ALERT" > /dev/null 2>&1 || rc=$?
  check "a failed read of $gone fails the alert" "1 " "$rc $(tr '\n' ';' < "$FAKE/calls")"
done

# The Bash 3.2 jobs run only in a pull request.
WF="$ROOT/.github/workflows/check.yml"
job="$(awk '/^  main-alert:/ { on = 1; print; next } on && /^  [a-z]/ { exit } on' "$WF")"
has() { if grep -qxF -- "$1" <<<"$job"; then echo yes; else echo no; fi; }
jobs="select $(sed -n 's/^  \(test-[a-z0-9-]*\):$/\1/p' "$WF" | grep -vx test-bash32 | tr '\n' ' ' | sed 's/ $//')"
want=""
for j in $jobs; do want="$want $j=\${{ needs.$j.result }}"; done
check "the alert waits for every test job main runs" yes "$(has "    needs: [${jobs// /, }]")"
check "the alert gets the result of each" yes "$(has "          RESULTS:$want")"
check "the alert runs whatever they did, on main only, so never for a pull request" yes \
  "$(has "    if: always() && github.ref == 'refs/heads/main'")"
check "the alert runs this script" yes "$(has '        run: .github/scripts/main-alert.sh')"
prefix="$(sed -n 's/.*startswith("\([^"]*\)").*/\1/p' "$ALERT")"
check "the alert finds the macOS shards by the name check.yml gives them" yes \
  "$(grep -qF "    name: $prefix \${{ matrix.shard }})" "$WF" && echo yes || echo no)"
check "the alert may read the runs" yes "$(grep -q '^      actions: read' <<<"$job" && echo yes || echo no)"
check "only the alert job may write issues" "1" "$(grep -c 'issues: write' "$WF" | tr -d ' ')"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-main-alert: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-main-alert: all passed."
