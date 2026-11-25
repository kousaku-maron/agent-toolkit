#!/usr/bin/env bash
set -euo pipefail

# Development-only static checks that enforce the AGENTS.md Non-Negotiables
# for this repository. Lives in dev/, not scripts/: scripts/ is what installed
# machines and wrappers run through ~/.config/pstack-out-of-tree.
# Reads files only: it never runs install.sh or init-wrapper.sh and never
# touches $HOME. Run it locally and in CI with the same command:
#
#   ./dev/check-repo.sh [<repo-root>]
#
# <repo-root> defaults to this repository; pass another checkout (for example
# an extracted old commit) to check that tree instead.

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
ROOT="$(CDPATH='' cd -- "${1:-$SCRIPT_DIR/..}" && pwd)"
BASH_BIN="/bin/bash"
[[ -x "$BASH_BIN" ]] || BASH_BIN="$(command -v bash)"

FAILURES=0
fail() {
  echo "FAIL: $*" >&2
  FAILURES=$((FAILURES + 1))
}

# Rule 4: every shell script parses under the system bash (3.2 on macOS).
for s in "$ROOT"/scripts/* "$ROOT"/scripts/lib/* "$ROOT"/scripts/git-hooks/* "$ROOT"/scripts/claude-hooks/* "$ROOT"/scripts/agent-hooks/* "$ROOT"/wrapper-template/scripts/* "$ROOT"/wrapper-template/guardrails/*/*.sh "$ROOT"/recipes/*/*.sh; do
  [[ -f "$s" ]] || continue
  if ! "$BASH_BIN" -n "$s" 2>/dev/null; then
    fail "${s#"$ROOT"/} does not parse with $BASH_BIN -n. Keep scripts Bash 3.2 compatible (AGENTS.md rule 4)."
  fi
done

# Rule 2: CLAUDE.md files are exactly the @AGENTS.md bridge.
for f in CLAUDE.md wrapper-template/CLAUDE.md; do
  if [[ ! -f "$ROOT/$f" ]]; then
    fail "$f is missing. It must contain exactly '@AGENTS.md' (AGENTS.md rule 2)."
  elif [[ "$(cat "$ROOT/$f")" != "@AGENTS.md" ]]; then
    fail "$f must contain exactly '@AGENTS.md'. Move its rules into the sibling AGENTS.md (AGENTS.md rule 2)."
  fi
done

# Rule 3: pstack-claude owns every pstack-models.md sheet. Ship none except
# this repository's own project sheet, ./.claude/pstack-models.md, which the
# owner commits so poteto-mode is always on here. Keep scripts and the wrapper
# template from referencing one. A line that only
# blocks or reads a sheet is an exception and, as pstack's /correct requires,
# carries a reason, an expiry date, and a human's approval on that line:
#   # check-repo: allow-sheet-ref (reason: <why>; approved: PR #<n>; expires: YYYY-MM-DD)
SHEET_FIX="Leave the sheet to /pstack:setup-pstack, or, for a line that only blocks or reads a sheet, end it with '# check-repo: allow-sheet-ref (reason: <why>; approved: PR #<n>; expires: YYYY-MM-DD)' (AGENTS.md rule 3)."
TODAY="$(date +%Y-%m-%d)"
MARKER_RE='check-repo: allow-sheet-ref \((.*)\)[[:space:]]*$'
REASON_RE='(^|;)[[:space:]]*reason:[[:space:]]*[^;[:space:]]'
APPROVED_RE='(^|;)[[:space:]]*approved:[[:space:]]*[^;[:space:]]'
EXPIRES_RE='(^|;)[[:space:]]*expires:[[:space:]]*([0-9]{4}-[0-9]{2}-[0-9]{2})'

sheet_ref_problem() {
  local body
  if [[ ! "$1" =~ $MARKER_RE ]]; then
    echo "references pstack-models.md"
    return
  fi
  body="${BASH_REMATCH[1]}"
  if [[ ! "$body" =~ $REASON_RE ]]; then
    echo "has an allow-sheet-ref exception without 'reason:'"
  elif [[ ! "$body" =~ $APPROVED_RE ]]; then
    echo "has an allow-sheet-ref exception without 'approved:'"
  elif [[ ! "$body" =~ $EXPIRES_RE ]]; then
    echo "has an allow-sheet-ref exception without 'expires: YYYY-MM-DD'"
  elif [[ "${BASH_REMATCH[2]}" < "$TODAY" ]]; then
    echo "has an allow-sheet-ref exception that expired on ${BASH_REMATCH[2]}"
  fi
}

while IFS= read -r sheet; do
  [[ "$sheet" != "$ROOT/.claude/pstack-models.md" ]] || continue
  fail "${sheet#"$ROOT"/} must not exist. Configure models and the session hook with pstack-claude's /pstack:setup-pstack (AGENTS.md rule 3)."
done < <(find "$ROOT" -name .git -prune -o -name pstack-models.md -print)

while IFS= read -r hit; do
  file="${hit%%:*}"
  rest="${hit#*:}"
  problem="$(sheet_ref_problem "${rest#*:}")"
  if [[ -n "$problem" ]]; then
    fail "${file#"$ROOT"/}:${rest%%:*} $problem. $SHEET_FIX"
  fi
done < <(grep -rn 'pstack-models' "$ROOT/scripts" "$ROOT/wrapper-template" 2>/dev/null || true)

if [[ "$FAILURES" -gt 0 ]]; then
  echo "check-repo: $FAILURES failure(s)." >&2
  exit 1
fi
echo "check-repo: all checks passed."
