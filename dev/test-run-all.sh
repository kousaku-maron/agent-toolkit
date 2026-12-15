#!/usr/bin/env bash
set -euo pipefail

# Tests that CI runs every entry point ./dev/run-all.sh runs. CI runs one job
# per group and OS (.github/workflows/check.yml), so each OS's group list must
# equal `./dev/run-all.sh --groups`, and the groups together must hold every
# entry point exactly once.
#
#   ./dev/test-run-all.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
FAILURES=0
WF="$ROOT/.github/workflows/check.yml"

check() {
  if [[ "$2" == "$3" ]]; then
    echo "ok   - $1"
  else
    printf 'FAIL - %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3"
    FAILURES=$((FAILURES + 1))
  fi
}

# workflow_groups <check.yml>: prints one line per OS job, "<job>: <groups>",
# with the groups of its matrix sorted.
workflow_groups() {
  awk '
    /^  [a-z][a-z0-9-]*:$/ { job = substr($1, 1, length($1) - 1) }
    /^        group: \[/ {
      sub(/^ *group: \[/, ""); sub(/\] *$/, ""); gsub(/ /, "")
      n = split($0, g, ","); out = ""
      for (i = 1; i <= n; i++) for (j = i + 1; j <= n; j++) if (g[j] < g[i]) { t = g[i]; g[i] = g[j]; g[j] = t }
      for (i = 1; i <= n; i++) out = out (i > 1 ? " " : "") g[i]
      print job ": " out
    }' "$1"
}

want_groups=$("$ROOT/dev/run-all.sh" --groups | LC_ALL=C sort | tr '\n' ' ' | sed 's/ $//')
want_workflow=$(printf 'test-macos: %s\ntest-ubuntu: %s' "$want_groups" "$want_groups")
check "each OS in check.yml runs the groups of run-all.sh" "$want_workflow" "$(workflow_groups "$WF")"

sed 's/^\(        group: \[\)test-check-repo, /\1/' "$WF" > "$SANDBOX/check.yml"
check "the check catches a group missing from check.yml" "different" \
  "$([[ "$(workflow_groups "$SANDBOX/check.yml")" == "$want_workflow" ]] && echo same || echo different)"

all=$("$ROOT/dev/run-all.sh" --list | LC_ALL=C sort)
grouped=$(for g in $("$ROOT/dev/run-all.sh" --groups); do "$ROOT/dev/run-all.sh" --list --group "$g"; done | LC_ALL=C sort)
check "the groups hold every entry point exactly once" "$all" "$grouped"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-run-all: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-run-all: all passed."
