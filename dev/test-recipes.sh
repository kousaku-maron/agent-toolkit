#!/usr/bin/env bash
set -euo pipefail

# Tests the hooks under recipes/ with the JSON Claude Code sends them. They
# read stdin only, so no sandbox is needed.
#
#   ./dev/test-recipes.sh

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
GATE="$ROOT/recipes/draft-pr/draft-pr-gate.sh"
FAILURES=0

expect() {
  # expect <exit code> <description> <hook input>
  local want="$1" name="$2" got
  printf '%s' "$3" | "$GATE" >/dev/null 2>&1 && got=0 || got=$?
  if [[ "$got" == "$want" ]]; then echo "ok   - $name"; else echo "FAIL - $name (exit $got, want $want)"; FAILURES=$((FAILURES + 1)); fi
}
bash_input() { printf '{"session_id":"s","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"%s","description":"d"}}' "$1"; }

# draft-pr: gh pr create needs --draft
expect 2 "gh pr create without --draft is blocked" "$(bash_input 'gh pr create --title x --body-file b.md')"
expect 2 "gh pr create later in a chain is blocked" "$(bash_input 'cd worktrees/t && make verify && gh pr create --fill')"
expect 2 "gh with a global flag is blocked" "$(bash_input 'gh -R o/r pr create --title \"a b\"')"
expect 2 "a second, non-draft gh pr create is blocked" "$(bash_input 'gh pr create --draft -t a; gh pr create -t b')"
expect 2 "gh pr create on a new line is blocked" "$(bash_input 'make verify\ngh pr create --fill')"
expect 0 "gh pr create --draft passes" "$(bash_input 'cd w && gh pr create --draft --title \"x\"')"
expect 0 "gh pr create -d passes" "$(bash_input 'gh pr create -d -t x')"
expect 0 "other gh commands pass" "$(bash_input 'gh pr view 3; gh pr ready 3; git status')"
expect 0 "gh pr create inside a quoted string passes" "$(bash_input 'echo \"gh pr create\"')"

# draft-pr: MCP pull-request tools need "draft": true
expect 2 "MCP create without draft is blocked" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"x"}}'
expect 2 "MCP create with draft false is blocked" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"x","draft":false}}'
expect 0 "MCP create with draft true passes" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"x","draft": true}}'

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-recipes: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-recipes: all cases passed."
