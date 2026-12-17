#!/usr/bin/env bash
set -euo pipefail

# Tests .github/scripts/macos-alert.sh against a fake gh that keeps the open
# issues: a macOS failure on main opens one issue, a failure while it is open
# comments on it instead of opening another, a pass closes it, and a skipped
# run does nothing. Also checks that check.yml runs the alert where the macOS
# jobs run.
#
#   ./dev/test-macos-alert.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
ALERT="$ROOT/.github/scripts/macos-alert.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME" "$SANDBOX/bin"
export PATH="$SANDBOX/bin:$PATH" REPO=o/r RUN_URL=https://example.invalid/run/1 SHA=abc123
FAILURES=0

# The fake gh keeps FAKE/open, one "<number> <title>" line per open issue the
# bot opened, FAKE/next, the next issue number, and FAKE/head, main's head.
# FAKE/api-down makes the issue list fail. It answers the issue list
# as gh does after --jq (the numbers whose title matches), and appends every
# write to FAKE/calls.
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
    ;;
  "issue comment") echo "comment $3" >> "$FAKE/calls" ;;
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

# run <result>...: runs the alert once per result from no open issue, and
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
  for r in "$@"; do RESULT="$r" "$ALERT" > /dev/null; done
  tr '\n' ';' < "$FAKE/calls"
  echo "| open: $(grep -v '^3 ' "$FAKE/open" | cut -d' ' -f1 | tr '\n' ' ')"
}

check "a failure opens an issue" "create 7;| open: 7 " "$(run failure)"
check "a cancelled run, such as one past its time limit, opens one too" "create 7;| open: 7 " "$(run cancelled)"
check "a failure while the issue is open comments on it" "create 7;comment 7;comment 7;| open: 7 " \
  "$(run failure failure cancelled)"
check "a pass closes the open issue" "create 7;close 7;| open: " "$(run failure success)"
check "a failure after the pass opens a new issue" "create 7;close 7;create 8;| open: 8 " "$(run failure success failure)"
check "a pass with no open issue does nothing" "| open: " "$(run success)"
check "a skipped run does nothing" "create 7;| open: 7 " "$(run failure skipped)"
check "the other issue of the bot is left alone" "3 Something else" "$(grep '^3 ' "$FAKE/open")"

# A run of a commit main has moved on from changes nothing: a newer run
# reports for main.
superseded() {
  rm -rf "$FAKE"
  mkdir -p "$FAKE"
  echo "7 macOS tests fail on main" > "$FAKE/open"
  : > "$FAKE/calls"
  echo 8 > "$FAKE/next"
  echo def456 > "$FAKE/head"
  RESULT="$1" "$ALERT" > /dev/null
  tr '\n' ';' < "$FAKE/calls"
  echo "| open: $(cut -d' ' -f1 "$FAKE/open" | tr '\n' ' ')"
}
check "an older run's pass leaves the issue a newer failure opened" "| open: 7 " "$(superseded success)"
check "an older run's failure adds nothing" "| open: 7 " "$(superseded failure)"

# A failed issue lookup fails the job instead of opening a second issue or
# leaving the issue open with a green job.
for r in failure success; do
  rm -rf "$FAKE"; mkdir -p "$FAKE"; : > "$FAKE/open"; : > "$FAKE/calls"; echo 7 > "$FAKE/next"; echo "$SHA" > "$FAKE/head"
  touch "$FAKE/api-down"
  rc=0; RESULT="$r" "$ALERT" > /dev/null 2>&1 || rc=$?
  check "a failed issue lookup on a $r fails the alert" "1 " "$rc $(tr '\n' ';' < "$FAKE/calls")"
done

# check.yml runs the alert on the macOS test jobs' result, never for a pull
# request, and only this job may write issues.
WF="$ROOT/.github/workflows/check.yml"
job="$(awk '/^  macos-alert:/ { on = 1; print; next } on && /^  [a-z]/ { exit } on' "$WF")"
check "check.yml has a macos-alert job" yes "$([[ -n "$job" ]] && echo yes || echo no)"
check "the alert waits for the macOS test jobs" yes "$(grep -q '^    needs: test-macos$' <<<"$job" && echo yes || echo no)"
check "the alert runs whatever they did, but not for a pull request" yes \
  "$(grep -qF "if: always() && github.event_name != 'pull_request'" <<<"$job" && echo yes || echo no)"
check "the alert runs this script with their result" yes \
  "$(grep -qF 'RESULT: ${{ needs.test-macos.result }}' <<<"$job" && grep -qF '.github/scripts/macos-alert.sh' <<<"$job" && echo yes || echo no)"
check "only the alert job may write issues" "1" "$(grep -c 'issues: write' "$WF" | tr -d ' ')"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-macos-alert: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-macos-alert: all passed."
