#!/usr/bin/env bash
set -euo pipefail

# Tests .github/scripts/main-alert.sh against a fake gh that keeps the open
# issues: a failed or unfinished test job on main, on Linux or macOS, opens one
# issue that names it, a failure while it is open comments on it instead of
# opening another, and a pass closes it. Also checks that check.yml runs the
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
# FAKE/calls, and puts the last text written in FAKE/text.
FAKE="$SANDBOX/fake"
export FAKE
cat > "$SANDBOX/bin/gh" <<'GH'
#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "api repos/o/r/commits/main") cat "$FAKE/head" ;;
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

# run <RESULTS>...: runs the alert once per RESULTS from no open issue, and
# prints the writes it made, then the issues left open.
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
  for r in "$@"; do RESULTS="$r" "$ALERT" > /dev/null; done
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
# cancelled: past the time limit. abandoned: no runner took the job.
for result in cancelled abandoned; do
  check "a macOS job GitHub reports as $result opens an issue" "create 7;| open: 7 " "$(run "$(results success success "$result")")"
  check "the issue says $result" yes "$(text_has "test-macos ($result)")"
done
check "a failed selection, which skips macOS, opens an issue" "create 7;| open: 7 " "$(run "$(results failure failure skipped)")"
check "a failure while the issue is open comments on it" "create 7;comment 7;comment 7;| open: 7 " \
  "$(run "$LINUX" "$MACOS" "$LINUX")"
check "the comment names the failed job and links the run" yes "$(text_has "abc123: test-ubuntu (failure). Run: $RUN_URL")"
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

# check.yml runs the alert on main, with the result of every test job that runs
# there. The Bash 3.2 jobs run only in a pull request, whose ref is
# refs/pull/<number>/merge.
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
check "only the alert job may write issues" "1" "$(grep -c 'issues: write' "$WF" | tr -d ' ')"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-main-alert: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-main-alert: all passed."
