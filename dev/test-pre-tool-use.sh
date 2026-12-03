#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for scripts/agent-hooks/pre-tool-use, the PreToolUse
# gate that wrapper-template/.claude/settings.json, .codex/hooks.json and
# .agents/hooks.json register. Feeds it the JSON each harness sends, inside a
# wrapper made by init-wrapper.sh under mktemp -d with an isolated HOME.
#
#   ./dev/test-pre-tool-use.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
GATE="$REPO_ROOT/scripts/agent-hooks/pre-tool-use"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
export GIT_CONFIG_NOSYSTEM=1
export PSTACK_OUT_OF_TREE_DIR="$REPO_ROOT"
unset CLAUDE_CONFIG_DIR XDG_CONFIG_HOME CLAUDE_PROJECT_DIR
mkdir -p "$HOME"
git config --global user.email "test@example.invalid"
git config --global user.name "test"
git config --global init.defaultBranch main

git init -q "$SANDBOX/team"
echo "app" > "$SANDBOX/team/app.ts"
git -C "$SANDBOX/team" add -A
git -C "$SANDBOX/team" commit -qm init
W="$SANDBOX/w"
"$REPO_ROOT/scripts/init-wrapper.sh" "$W" app >/dev/null 2>&1
git clone -q "$SANDBOX/team" "$W/app"
git -C "$W/app" worktree add -q ../worktrees/task -b task
W="$(CDPATH='' cd -- "$W" && pwd -P)"
LOG="$SANDBOX/runner-targets.txt"
# A wrapper check that records where the runner ran and fails while FAIL exists.
cat > "$W/guardrails/scope1-diff/record.sh" <<EOF
#!/bin/sh
# team-proposal: personal: test check
echo "\$TARGET_DIR" >> "$LOG"
if [ -e "$SANDBOX/FAIL" ]; then echo "no debug prints"; exit 1; fi
EOF
chmod +x "$W/guardrails/scope1-diff/record.sh"

FAILURES=0
pass() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; FAILURES=$((FAILURES + 1)); }

decision() {
  # decision <harness> <hook input>: prints allow, ask or deny
  local out
  out="$(printf '%s' "$2" | "$GATE" "$1" 2>/dev/null)" || { echo "exit $?"; return; }
  case "$out" in
    '' | '{"decision":"allow"}') echo allow ;;
    *'"permissionDecision":"deny"'* | *'"decision":"deny"'*) echo deny ;;
    *'"permissionDecision":"ask"'* | *'"decision":"force_ask"'*) echo ask ;;
    *) echo "unknown output: $out" ;;
  esac
}
bash_input() { printf '{"session_id":"s","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"%s","description":"d"},"cwd":"%s"}' "$1" "$2"; }
agy_input() { printf '{"toolCall":{"name":"run_command","args":{"CommandLine":"%s","Cwd":"%s","WaitMsBeforeAsync":5000}},"stepIdx":3,"workspacePaths":["%s"]}' "$1" "$2" "$W"; }

expect() {
  # expect <want> <harness> <description> <command> <cwd>
  local input got
  if [[ "$2" == antigravity ]]; then input="$(agy_input "$4" "$5")"; else input="$(bash_input "$4" "$5")"; fi
  got="$(decision "$2" "$input")"
  if [[ "$got" == "$1" ]]; then pass "$3"; else fail "$3 (got $got, want $1)"; fi
}

# Rule 2: gh and git at the wrapper root mean the wrapper repository.
expect deny claude "gh pr view at the wrapper root is denied" 'gh pr view' "$W"
expect deny claude "gh pr checks at the root after a cd into the root is denied" 'cd app && cd .. && gh pr checks' "$W"
expect allow claude "gh pr view -R at the wrapper root passes" 'gh pr view -R o/r 3' "$W"
expect allow claude "GH_REPO=... gh pr view at the wrapper root passes" 'GH_REPO=o/r gh pr view 3' "$W"
expect allow claude "gh pr view after cd into the team repo passes" 'cd app && gh pr view' "$W"
expect allow claude "gh pr view inside the team repo passes" 'gh pr view' "$W/app"
expect allow claude "gh api at the wrapper root passes" 'gh api repos/o/r/pulls' "$W"
expect ask claude "git push of the wrapper repository asks" 'git push origin main' "$W"
expect ask claude "git push from a wrapper subdirectory asks" 'git push' "$W/guardrails"

# Rule 5: the runner passes before every push and PR, on the repository pushed.
: > "$LOG"
expect allow claude "git -C app push passes when the runner passes" 'git -C app push -u origin HEAD' "$W"
if grep -qx "$W/app" "$LOG"; then pass "the runner checked the team repo"; else fail "the runner checked the team repo (log: $(cat "$LOG"))"; fi
: > "$LOG"
expect allow claude "gh pr create in a task worktree passes when the runner passes" 'make verify && gh pr create --fill' "$W/worktrees/task"
if grep -qx "$W/worktrees/task" "$LOG"; then pass "the runner checked the task worktree"; else fail "the runner checked the task worktree (log: $(cat "$LOG"))"; fi
: > "$LOG"
expect allow claude "git push and gh pr create in one command run the runner once" 'git push && gh pr create --fill' "$W/app"
if [[ "$(wc -l < "$LOG" | tr -d ' ')" == 1 ]]; then pass "one runner run per repository"; else fail "one runner run per repository (log: $(cat "$LOG"))"; fi
touch "$SANDBOX/FAIL"
expect deny claude "git push is denied when the runner fails" 'git push' "$W/app"
expect deny claude "gh pr create is denied when the runner fails" 'cd worktrees/task && gh pr create --fill' "$W"
expect deny codex "Codex: git push is denied when the runner fails" 'git push' "$W/app"
expect deny antigravity "Antigravity: gh pr create is denied when the runner fails" 'gh pr create --fill' "$W/app"
out="$(bash_input 'git push' "$W/app" | "$GATE" claude)"
case "$out" in *'no debug prints'*'guardrail-runner finished'*) pass "the deny reason carries the runner's output" ;; *) fail "the deny reason carries the runner's output (got $out)" ;; esac
expect deny claude "a force push is denied, not asked, when the runner fails" 'git push --force' "$W/app"
expect allow claude "git commit is not gated" 'git commit -m x' "$W/app"
rm -f "$SANDBOX/FAIL"

# Rule 6: merges and force pushes need a human.
expect ask claude "gh pr merge asks" 'gh pr merge 3 --squash' "$W/app"
expect ask claude "gh -R ... pr merge at the root asks" 'gh -R o/r pr merge 3' "$W"
expect ask claude "git push --force asks" 'git push --force origin task' "$W/app"
expect ask claude "git push -f asks" 'git push -f' "$W/app"
expect ask claude "git push -uf asks" 'git push -uf origin task' "$W/app"
expect ask claude "git push --force-with-lease asks" 'git push --force-with-lease=task' "$W/app"
expect ask claude "git push of a +refspec asks" 'git push origin +task' "$W/app"
got="$(decision claude '{"tool_name":"mcp__github__merge_pull_request","tool_input":{"pullNumber":3},"cwd":"'"$W"'"}')"
if [[ "$got" == ask ]]; then pass "an MCP merge tool asks"; else fail "an MCP merge tool asks (got $got)"; fi
got="$(decision codex '{"tool_name":"mcp__github__merge_pull_request","tool_input":{"pullNumber":3},"cwd":"'"$W"'"}')"
if [[ "$got" == deny ]]; then pass "Codex: an MCP merge tool is denied"; else fail "Codex: an MCP merge tool is denied (got $got)"; fi
expect deny codex "Codex: gh pr merge is denied, since Codex cannot ask" 'gh pr merge 3' "$W/app"
out="$(bash_input 'gh pr merge 3' "$W/app" | "$GATE" codex)"
case "$out" in *'ask the user to run it'*) pass "Codex: the deny tells the agent to hand it to a human" ;; *) fail "Codex: the deny tells the agent to hand it to a human (got $out)" ;; esac
expect ask antigravity "Antigravity: gh pr merge force-asks" 'gh pr merge 3' "$W/app"
expect ask antigravity "Antigravity: git push of the wrapper force-asks" 'git push' "$W"
expect deny antigravity "Antigravity: gh pr view at the wrapper root is denied" 'gh pr view' "$W"

# Everything else passes.
expect allow claude "git status passes" 'git status && git log -1' "$W"
expect allow claude "git push in a quoted string passes" 'echo \"git push --force\"' "$W/app"
expect allow codex "Codex: gh pr view in the team repo passes" 'gh pr view' "$W/app"
expect allow antigravity "Antigravity: git status passes" 'git status' "$W"
got="$(decision claude '{"tool_name":"Edit","tool_input":{"file_path":"x"},"cwd":"'"$W"'"}')"
if [[ "$got" == allow ]]; then pass "other tools pass"; else fail "other tools pass (got $got)"; fi
mkdir -p "$SANDBOX/elsewhere"
expect allow claude "outside a wrapper nothing is gated" 'gh pr merge 3 && git push --force' "$SANDBOX/elsewhere"
out="$(agy_input 'git status' "$W" | "$GATE" antigravity)"
if [[ "$out" == '{"decision":"allow"}' ]]; then pass "Antigravity: an allowed call prints an explicit allow"; else fail "Antigravity: an allowed call prints an explicit allow (got '$out')"; fi

# The commands the wrapper's hook files register reach the gate, and fail
# closed when pstack-out-of-tree is not installed.
registered() { sed -n 's/^ *"command": "\(.*pre-tool-use.*\)",\{0,1\}$/\1/p' "$W/$1" | sed 's/\\"/"/g'; }
for spec in ".claude/settings.json:claude" ".codex/hooks.json:codex" ".agents/hooks.json:antigravity"; do
  file="${spec%%:*}"; h="${spec#*:}"
  cmd="$(registered "$file")"
  if [[ "$h" == antigravity ]]; then input="$(agy_input 'gh pr merge 3' "$W/app")"; else input="$(bash_input 'gh pr merge 3' "$W/app")"; fi
  out="$(cd "$W" && printf '%s' "$input" | CLAUDE_PROJECT_DIR="$W" sh -c "$cmd" 2>/dev/null)" && rc=0 || rc=$?
  case "$h:$rc:$out" in
    claude:0:*'"ask"'* | codex:0:*'"deny"'* | antigravity:0:*'"force_ask"'*) pass "$file registers the gate" ;;
    *) fail "$file registers the gate (exit $rc, got $out)" ;;
  esac
  out="$(cd "$W" && printf '%s' "$input" | PSTACK_OUT_OF_TREE_DIR="$SANDBOX/missing" sh -c "$cmd" 2>/dev/null)" && rc=0 || rc=$?
  case "$h:$rc:$out" in
    claude:2:* | codex:2:* | antigravity:0:*'"decision":"deny"'*) pass "$file fails closed without pstack-out-of-tree" ;;
    *) fail "$file fails closed without pstack-out-of-tree (exit $rc, got $out)" ;;
  esac
done

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-pre-tool-use: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-pre-tool-use: all cases passed."
