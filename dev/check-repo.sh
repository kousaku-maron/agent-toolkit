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
for s in "$ROOT"/scripts/* "$ROOT"/wrapper-template/scripts/*; do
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

# Rule 3: pstack-claude owns every pstack-models.md sheet. Ship none, and keep
# scripts and the wrapper template from referencing one. A line that only
# blocks or reads a sheet may opt out with the marker
# 'check-repo: allow-sheet-ref (<reason>)'.
while IFS= read -r sheet; do
  fail "${sheet#"$ROOT"/} must not exist. Configure models and the session hook with pstack-claude's /pstack:setup-pstack (AGENTS.md rule 3)."
done < <(find "$ROOT" -name .git -prune -o -name pstack-models.md -print)

while IFS= read -r hit; do
  fail "${hit#"$ROOT"/} references pstack-models.md. Leave the sheet to /pstack:setup-pstack (AGENTS.md rule 3)."
done < <(grep -rn 'pstack-models' "$ROOT/scripts" "$ROOT/wrapper-template" 2>/dev/null | grep -v 'check-repo: allow-sheet-ref (' || true)

if [[ "$FAILURES" -gt 0 ]]; then
  echo "check-repo: $FAILURES failure(s)." >&2
  exit 1
fi
echo "check-repo: all checks passed."
