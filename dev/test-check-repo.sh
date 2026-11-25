#!/usr/bin/env bash
set -euo pipefail

# Regression test for dev/check-repo.sh: an allow-sheet-ref exception passes
# only with a reason, an approval, and an unexpired expiry date, and the only
# pstack-models.md allowed is the repository's own ./.claude/pstack-models.md.
# Works on a copy of the repository under mktemp -d.
#
#   ./dev/test-check-repo.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT

GATE_REL="scripts/lib/cleanliness.sh"
FAILURES=0
# A path, relative to the tree, where expect plants an extra pstack-models.md.
PLANT=""

expect() {
  # expect <pass|fail> <case name> [marker body]
  local want="$1" name="$2" tree="$SANDBOX/tree" got
  rm -rf "$tree"
  mkdir -p "$tree"
  cp -R "$REPO_ROOT/scripts" "$REPO_ROOT/wrapper-template" "$REPO_ROOT/CLAUDE.md" "$REPO_ROOT/.claude" "$tree/"
  if [[ -n "$PLANT" ]]; then
    mkdir -p "$(dirname "$tree/$PLANT")"
    echo "session hook: on" > "$tree/$PLANT"
  fi
  if [[ $# -ge 3 ]]; then
    awk -v body="$3" '
      /check-repo: allow-sheet-ref \(/ {
        sub(/[[:space:]]*# check-repo: allow-sheet-ref \(.*\)[[:space:]]*$/, "")
        if (body != "") { $0 = $0 "  # check-repo: allow-sheet-ref (" body ")" }
      }
      { print }' "$tree/$GATE_REL" > "$SANDBOX/gate.tmp"
    mv "$SANDBOX/gate.tmp" "$tree/$GATE_REL"
  fi
  if "$REPO_ROOT/dev/check-repo.sh" "$tree" >"$SANDBOX/out.txt" 2>&1; then got="pass"; else got="fail"; fi
  if [[ "$got" == "$want" ]]; then
    echo "ok   - $name"
  else
    echo "FAIL - $name (want $want, got $got)"
    sed 's/^/       /' "$SANDBOX/out.txt"
    FAILURES=$((FAILURES + 1))
  fi
}

[[ -f "$REPO_ROOT/.claude/pstack-models.md" ]] || { echo "FAIL - ./.claude/pstack-models.md is missing" >&2; exit 1; }
expect pass "current repository, with its ./.claude/pstack-models.md"
expect pass "complete exception" "reason: blocks only; approved: PR #1; expires: 2999-12-31"
expect fail "no exception marker" ""
expect fail "reason only" "blocks the sheet from entering the team repo"
expect fail "missing approved" "reason: blocks only; expires: 2999-12-31"
expect fail "missing expires" "reason: blocks only; approved: PR #1"
expect fail "missing reason" "approved: PR #1; expires: 2999-12-31"
expect fail "expired exception" "reason: blocks only; approved: PR #1; expires: 2000-01-01"

PLANT="wrapper-template/.claude/pstack-models.md"
expect fail "sheet in the wrapper template"
PLANT="docs/.claude/pstack-models.md"
expect fail "nested .claude sheet"
PLANT="pstack-models.md"
expect fail "sheet at the repository root"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-check-repo: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-check-repo: all cases passed."
