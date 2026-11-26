#!/usr/bin/env bash
set -euo pipefail

# Tests the hooks under recipes/ with the JSON each harness sends them. They
# read stdin only, so no sandbox is needed.
#
#   ./dev/test-recipes.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
GATE="$ROOT/recipes/draft-pr/draft-pr-gate.sh"
FAILURES=0

expect() {
  # expect <deny|allow> <description> <hook input>
  local want="$1" name="$2" out rc got
  out="$(printf '%s' "$3" | "$GATE" 2>/dev/null)" && rc=0 || rc=$?
  case "$out" in
    *'"permissionDecision":"deny"'* | *'"decision":"deny"'*) got="deny" ;;
    '' | '{"decision":"allow"}') got="allow" ;;
    *) got="unknown output: $out" ;;
  esac
  if [[ "$rc" -eq 0 && "$got" == "$want" ]]; then
    echo "ok   - $name"
  else
    echo "FAIL - $name (exit $rc, got $got, want $want)"
    FAILURES=$((FAILURES + 1))
  fi
}
# Claude Code and Codex send the same PreToolUse shape for shell commands.
shell_input() { printf '{"session_id":"s","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"%s","description":"d"}}' "$1"; }
agy_input() { printf '{"toolCall":{"name":"run_command","args":{"CommandLine":"%s","Cwd":"/w","WaitMsBeforeAsync":5000}},"stepIdx":3,"workspacePaths":["/w"]}' "$1"; }

# Claude Code / Codex: gh pr create needs --draft
expect deny "gh pr create without --draft is blocked" "$(shell_input 'gh pr create --title x --body-file b.md')"
expect deny "gh pr create later in a chain is blocked" "$(shell_input 'cd worktrees/t && make verify && gh pr create --fill')"
expect deny "gh with a global flag is blocked" "$(shell_input 'gh -R o/r pr create --title \"a b\"')"
expect deny "a second, non-draft gh pr create is blocked" "$(shell_input 'gh pr create --draft -t a; gh pr create -t b')"
expect deny "gh pr create on a new line is blocked" "$(shell_input 'make verify\ngh pr create --fill')"
expect allow "gh pr create --draft passes" "$(shell_input 'cd w && gh pr create --draft --title \"x\"')"
expect allow "gh pr create -d passes" "$(shell_input 'gh pr create -d -t x')"
expect allow "other gh commands pass" "$(shell_input 'gh pr view 3; gh pr ready 3; git status')"
expect allow "gh pr create inside a quoted string passes" "$(shell_input 'echo \"gh pr create\"')"

# Claude Code / Codex: MCP pull-request tools need "draft": true
expect deny "MCP create without draft is blocked" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"x"}}'
expect deny "MCP create with draft false is blocked" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"x","draft":false}}'
expect allow "MCP create with draft true passes" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"x","draft": true}}'

# Antigravity: run_command with CommandLine, decision on stdout
expect deny "Antigravity: gh pr create without --draft is blocked" "$(agy_input 'make verify && gh pr create --fill')"
expect allow "Antigravity: gh pr create --draft passes" "$(agy_input 'gh pr create --draft --fill')"
expect allow "Antigravity: other commands pass" "$(agy_input 'git status')"
out="$(agy_input 'git status' | "$GATE")"
if [[ "$out" == '{"decision":"allow"}' ]]; then echo "ok   - Antigravity: an allowed call prints an explicit allow"; else echo "FAIL - Antigravity: an allowed call prints an explicit allow (got '$out')"; FAILURES=$((FAILURES + 1)); fi

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-recipes: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-recipes: all cases passed."
