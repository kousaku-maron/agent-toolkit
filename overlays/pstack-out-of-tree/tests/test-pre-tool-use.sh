#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for scripts/agent-hooks/pre-tool-use, the PreToolUse
# gate that wrapper-template/.claude/settings.json, .codex/hooks.json and
# .agents/hooks.json register. Feeds it the JSON each harness sends, inside a
# wrapper made by init-wrapper.sh under mktemp -d with an isolated HOME.
#
#   ./overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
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

# A fake gh: "gh pr view" prints the base in gh-pr-base, as for an open pull
# request, fails like gh with no pull request when the file is empty, and
# fails like a network error while GH_FAIL exists. It logs every call.
mkdir -p "$SANDBOX/bin"
cat > "$SANDBOX/bin/gh" <<EOF
#!/bin/sh
echo "\$*" >> "$SANDBOX/gh-calls.txt"
[ "\$1 \$2" = "pr view" ] || exit 1
if [ -e "$SANDBOX/GH_FAIL" ]; then echo "error connecting to api.github.com" >&2; exit 1; fi
if [ ! -s "$SANDBOX/gh-pr-base" ]; then echo "no pull requests found for branch \"\$3\"" >&2; exit 1; fi
cat "$SANDBOX/gh-pr-base"
EOF
chmod +x "$SANDBOX/bin/gh"
export PATH="$SANDBOX/bin:$PATH"

git init -q "$SANDBOX/team"
echo "app" > "$SANDBOX/team/app.ts"
git -C "$SANDBOX/team" add -A
git -C "$SANDBOX/team" commit -qm init
# A release branch with a teammate's change that main does not have.
git -C "$SANDBOX/team" switch -q -c release
echo "release" > "$SANDBOX/team/release-only.txt"
git -C "$SANDBOX/team" add -A
git -C "$SANDBOX/team" commit -qm release
git -C "$SANDBOX/team" switch -q main
W="$SANDBOX/w"
"$REPO_ROOT/scripts/init-wrapper.sh" "$W" app >/dev/null 2>&1
git clone -q "$SANDBOX/team" "$W/app"
git -C "$W/app" worktree add -q ../worktrees/task -b task
W="$(CDPATH='' cd -- "$W" && pwd -P)"
LOG="$SANDBOX/runner-targets.txt"
# A wrapper check that records where the runner ran and fails while FAIL exists.
cat > "$W/guardrails/scope1-diff/record.sh" <<EOF
#!/bin/sh
echo "\$TARGET_DIR" >> "$LOG"
if [ -e "$SANDBOX/FAIL" ]; then echo "no debug prints"; exit 1; fi
EOF
chmod +x "$W/guardrails/scope1-diff/record.sh"
BASES="$SANDBOX/runner-bases.txt"
# A wrapper check that records the base the runner used and fails when the
# diff from it holds the release branch's change, as a rule unrelated to the
# branch would when the runner compares a branch cut from release with main.
cat > "$W/guardrails/scope1-diff/base.sh" <<EOF
#!/bin/sh
echo "\$TARGET_DIR \$BASE_REF" >> "$BASES"
if grep -qx release-only.txt "\$CHANGED_FILES_FILE"; then echo "release-only.txt is not this branch's change"; exit 1; fi
EOF
chmod +x "$W/guardrails/scope1-diff/base.sh"

# TEST_PART=<k>/<n> splits the decisions across n parts, so CI can split this
# test across jobs: each part asks the gate for every n-th decision, counted in
# the order the test makes them, which is the same in every part. Every part
# still builds the same wrappers and settings in the same order. A check that
# reads what the runner recorded for a decision runs in a block (block <name>):
# the block counts as one decision, and its decisions and checks all run in
# the part it falls to.
PART="${TEST_PART:-1/1}"
PART_K="${PART%/*}" PART_N="${PART#*/}"
SEQ=0 BLOCK=""
# mine: counts one decision, or one block, and is true when it is this part's.
mine() {
  SEQ=$((SEQ + 1))
  [[ $(((SEQ - 1) % PART_N)) -eq $((PART_K - 1)) ]]
}
# block <name>: the checks from here to the next block or end_block belong to
# one part.
block() { if mine; then BLOCK=mine; else BLOCK=other; fi; }
end_block() { BLOCK=""; }
# mine_check: true when the next decision is this part's, inside or outside a
# block.
mine_check() {
  case "$BLOCK" in
    mine) return 0 ;;
    other) return 1 ;;
    *) mine ;;
  esac
}

FAILURES=0
# A check in another part's block reports nothing here.
pass() { [[ "$BLOCK" == other ]] || echo "ok   - $1"; }
fail() {
  [[ "$BLOCK" != other ]] || return 0
  echo "FAIL - $1"
  FAILURES=$((FAILURES + 1))
}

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
# decide <want> <description> <harness> <hook input>: checks one decision, if
# it is this part's.
decide() {
  local got
  mine_check || return 0
  got="$(decision "$3" "$4")"
  if [[ "$got" == "$1" ]]; then pass "$2"; else fail "$2 (got $got, want $1)"; fi
}
bash_input() { printf '{"session_id":"s","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"%s","description":"d"},"cwd":"%s"}' "$1" "$2"; }
agy_input() { printf '{"toolCall":{"name":"run_command","args":{"CommandLine":"%s","Cwd":"%s","WaitMsBeforeAsync":5000}},"stepIdx":3,"workspacePaths":["%s"]}' "$1" "$2" "$W"; }
json() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' | awk 'NR > 1 { printf "\\n" } { printf "%s", $0 }'; }
# agy_mcp <form> <tool mcp__<server>__<name>> <arguments JSON> <cwd>: the call
# Antigravity sends for an MCP tool (https://antigravity.google/docs/mcp):
# lazy (call_mcp_tool with an Arguments object), lazy-string (Arguments as JSON
# in a string) or eager (mcp_<server>_<name> with the tool's own args).
agy_mcp() {
  local server="${2#mcp__}" name="${2##*__}"
  server="${server%%__*}"
  case "$1" in
    lazy) printf '{"toolCall":{"id":"t1","name":"call_mcp_tool","args":{"ServerName":"%s","ToolName":"%s","Arguments":%s}},"stepIdx":3,"cwd":"%s"}' "$server" "$name" "$3" "$4" ;;
    lazy-string) printf '{"toolCall":{"id":"t1","name":"call_mcp_tool","args":{"ServerName":"%s","ToolName":"%s","Arguments":"%s"}},"stepIdx":3,"cwd":"%s"}' "$server" "$name" "$(json "$3")" "$4" ;;
    eager) printf '{"toolCall":{"id":"t1","name":"mcp_%s_%s","args":%s},"stepIdx":3,"cwd":"%s"}' "$server" "$name" "$3" "$4" ;;
  esac
}

# grok_input <command> <working_directory or ""> <cwd>: the PreToolUse input
# Grok Build 2.0.21 sends for its shell tool, recorded live; it holds both the
# camelCase and the snake_case fields. grok_mcp <tool mcp__<server>__<name>>
# <arguments JSON> <cwd>: the same for an MCP tool, named <server>__<name>.
grok_input() {
  local ti
  ti='{"command":"'"$1"'"'"${2:+,\"working_directory\":\"$2\"}"',"description":"d"}'
  printf '{"hookEventName":"pre_tool_use","sessionId":"s","cwd":"%s","workspaceRoot":"%s","permissionMode":"default","toolName":"run_terminal_command","toolUseId":"call_1","toolInput":%s,"toolInputTruncated":false,"hook_event_name":"PreToolUse","session_id":"s","permission_mode":"default","tool_name":"run_terminal_command","tool_input":%s,"tool_use_id":"call_1"}' "$3" "$3" "$ti" "$ti"
}
grok_mcp() {
  local name="${1#mcp__}" ti
  ti='{"tool_name":"'"$name"'","tool_input":'"$2"'}'
  printf '{"hookEventName":"pre_tool_use","sessionId":"s","cwd":"%s","workspaceRoot":"%s","permissionMode":"default","toolName":"%s","toolUseId":"call_1","toolInput":%s,"toolInputTruncated":false,"hook_event_name":"PreToolUse","session_id":"s","permission_mode":"default","tool_name":"%s","tool_input":%s,"tool_use_id":"call_1"}' "$3" "$3" "$name" "$ti" "$name" "$ti"
}
expect() {
  # expect <want> <harness> <description> <command> <cwd>
  mine_check || return 0
  ask "$@"
}
# ask: what expect checks, in whichever part runs it.
ask() {
  local input
  if [[ "$2" == antigravity ]]; then input="$(agy_input "$4" "$5")"; else input="$(bash_input "$4" "$5")"; fi
  BLOCK=mine decide "$1" "$3" "$2" "$input"
}

# Rule 1: Antigravity invoke_subagent must not use Workspace "share" or
# "branch" from the wrapper repository (same boundary as WorktreeCreate).
agy_subagent() { printf '{"toolCall":{"id":"t1","name":"invoke_subagent","args":%s},"stepIdx":3,"cwd":"%s"}' "$1" "$2"; }
decide deny "Antigravity: invoke_subagent Workspace share at the wrapper root is denied" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"share"}' "$W")"
decide deny "Antigravity: invoke_subagent Workspace branch at the wrapper root is denied" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"branch"}' "$W")"
decide deny "Antigravity: invoke_subagent Workspace share from a wrapper subdirectory is denied" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"share"}' "$W/guardrails")"
out="$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"share"}' "$W" | "$GATE" antigravity)"
case "$out" in *'git -C ./app worktree add'*) pass "Antigravity: invoke_subagent deny reason names the team-repo worktree command" ;; *) fail "Antigravity: invoke_subagent deny reason names the team-repo worktree command (got $out)" ;; esac
decide allow "Antigravity: invoke_subagent Workspace inherit at the wrapper root passes" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"inherit"}' "$W")"
decide allow "Antigravity: invoke_subagent without Workspace at the wrapper root passes" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x"}' "$W")"
decide allow "Antigravity: invoke_subagent mentioning Workspace share in Prompt passes" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"Avoid \"Workspace\": \"share\" and guardrail-runner and gh pr create"}' "$W")"
decide allow "Antigravity: invoke_subagent Workspace share inside the team repo passes" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"share"}' "$W/app")"
decide allow "Antigravity: invoke_subagent Workspace share in a task worktree passes" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"share"}' "$W/worktrees/task")"
decide allow "Antigravity: invoke_subagent Workspace share outside a wrapper passes" antigravity "$(agy_subagent '{"TypeName":"self","Role":"Worker","Prompt":"do x","Workspace":"share"}' "$SANDBOX/elsewhere")"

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
block "runner: team repo"
: > "$LOG"
expect allow claude "git -C app push passes when the runner passes" 'git -C app push -u origin HEAD' "$W"
if grep -qx "$W/app" "$LOG"; then pass "the runner checked the team repo"; else fail "the runner checked the team repo (log: $(cat "$LOG"))"; fi
block "runner: task worktree"
: > "$LOG"
expect allow claude "gh pr create in a task worktree passes when the runner passes" 'make verify && gh pr create --fill' "$W/worktrees/task"
if grep -qx "$W/worktrees/task" "$LOG"; then pass "the runner checked the task worktree"; else fail "the runner checked the task worktree (log: $(cat "$LOG"))"; fi
block "runner: once"
: > "$LOG"
expect allow claude "git push and gh pr create in one command run the runner once" 'git push && gh pr create --fill' "$W/app"
if [[ "$(wc -l < "$LOG" | tr -d ' ')" == 1 ]]; then pass "one runner run per repository"; else fail "one runner run per repository (log: $(cat "$LOG"))"; fi
block "runner: fails"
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

# Rule 5: the runner compares a branch with its pull request's base.
git -C "$W/app" worktree add -q ../worktrees/rel -b rel-task origin/release
echo "feature" > "$W/worktrees/rel/feature.txt"
git -C "$W/worktrees/rel" add -A
git -C "$W/worktrees/rel" commit -qm feature
# base_case <want> <description> <command> <cwd> <base the runner used> [<gh call>]
# The checks after a base_case that read what it recorded belong to its block.
base_case() {
  block "base: $2"
  : > "$BASES"; : > "$SANDBOX/gh-calls.txt"
  expect "$1" claude "$2" "$3" "$4"
  if grep -qx "$(CDPATH='' cd -- "$4" && pwd -P) $5" "$BASES"; then pass "$2: the runner compared with $5"; else fail "$2: the runner compared with $5 (bases: $(cat "$BASES"))"; fi
  [[ -z "${6:-}" ]] || if grep -qx -- "$6" "$SANDBOX/gh-calls.txt"; then pass "$2: gh $6"; else fail "$2: gh $6 (calls: $(cat "$SANDBOX/gh-calls.txt"))"; fi
}
VIEW='pr view rel-task --json baseRefName,state --jq select(.state == "OPEN") | .baseRefName'
echo release > "$SANDBOX/gh-pr-base"
base_case allow "a push of a branch whose pull request targets release" 'git push' "$W/worktrees/rel" origin/release "$VIEW"
base_case allow "gh pr create for a branch whose pull request targets release" 'gh pr create --fill' "$W/worktrees/rel" origin/release "$VIEW"
base_case allow "a push that names the branch looks up that branch" 'git push -u origin rel-task' "$W/app" origin/release "$VIEW"
base_case allow "a push of src:dst looks up dst" 'git push 2>&1 origin HEAD:refs/heads/rel-task' "$W/app" origin/release "$VIEW"
base_case allow "gh pr create --head owner:branch looks up the branch" 'gh pr create --head someone:rel-task --fill' "$W/app" origin/release "$VIEW"
: > "$SANDBOX/gh-pr-base"
base_case deny "a push with no pull request keeps the runner's default base" 'git push' "$W/worktrees/rel" origin/HEAD "$VIEW"
base_case allow "gh pr create --base release" 'gh pr create --base release --fill' "$W/worktrees/rel" origin/release
if [[ ! -s "$SANDBOX/gh-calls.txt" ]]; then pass "gh pr create --base asks gh nothing"; else fail "gh pr create --base asks gh nothing (calls: $(cat "$SANDBOX/gh-calls.txt"))"; fi
base_case allow "gh pr create -B release" 'gh pr create -B release --fill' "$W/worktrees/rel" origin/release
base_case allow "a push and gh pr create --base in one command use that base" 'git push -u origin HEAD && gh pr create --base=release --fill' "$W/worktrees/rel" origin/release
if [[ "$(wc -l < "$BASES" | tr -d ' ')" == 1 ]]; then pass "one runner run for the push and the pull request"; else fail "one runner run for the push and the pull request (bases: $(cat "$BASES"))"; fi
echo release > "$SANDBOX/gh-pr-base"
touch "$SANDBOX/GH_FAIL"
base_case deny "a push keeps the runner's default base when gh fails" 'git push' "$W/worktrees/rel" origin/HEAD "$VIEW"
out="$(bash_input 'git push' "$W/worktrees/rel" | "$GATE" claude)"
case "$out" in *"release-only.txt is not this branch's change"*) pass "the deny reason carries the runner's output" ;; *) fail "the deny reason carries the runner's output (got $out)" ;; esac
rm -f "$SANDBOX/GH_FAIL"
# A base the clone has not fetched yet: the gate fetches it.
git -C "$SANDBOX/team" branch stack release
echo stack > "$SANDBOX/gh-pr-base"
base_case allow "a pull request base that origin/ lacks is fetched" 'git push' "$W/worktrees/rel" origin/stack "$VIEW"
echo gone > "$SANDBOX/gh-pr-base"
base_case deny "a base that the remote lacks too keeps the runner's default" 'git push' "$W/worktrees/rel" origin/HEAD "$VIEW"
: > "$SANDBOX/gh-pr-base"
end_block

# Rule 6: merges and force pushes need a human.
expect ask claude "gh pr merge asks" 'gh pr merge 3 --squash' "$W/app"
expect ask claude "gh -R ... pr merge at the root asks" 'gh -R o/r pr merge 3' "$W"
expect ask claude "git push --force asks" 'git push --force origin task' "$W/app"
expect ask claude "git push -f asks" 'git push -f' "$W/app"
expect ask claude "git push -uf asks" 'git push -uf origin task' "$W/app"
expect ask claude "git push --force-with-lease asks" 'git push --force-with-lease=task' "$W/app"
expect ask claude "git push of a +refspec asks" 'git push origin +task' "$W/app"
decide ask "an MCP merge tool asks" claude '{"tool_name":"mcp__github__merge_pull_request","tool_input":{"pullNumber":3},"cwd":"'"$W"'"}'
decide deny "Codex: an MCP merge tool is denied" codex '{"tool_name":"mcp__github__merge_pull_request","tool_input":{"pullNumber":3},"cwd":"'"$W"'"}'
expect deny codex "Codex: gh pr merge is denied, since Codex cannot ask" 'gh pr merge 3' "$W/app"
out="$(bash_input 'gh pr merge 3' "$W/app" | "$GATE" codex)"
case "$out" in *'ask the user to run it'*) pass "Codex: the deny tells the agent to hand it to a human" ;; *) fail "Codex: the deny tells the agent to hand it to a human (got $out)" ;; esac
expect ask antigravity "Antigravity: gh pr merge force-asks" 'gh pr merge 3' "$W/app"
for form in lazy lazy-string eager; do
  decide ask "Antigravity $form: an MCP merge tool force-asks" antigravity "$(agy_mcp "$form" mcp__github__merge_pull_request '{"owner":"o","repo":"team","pullNumber":3}' "$W")"
  decide allow "Antigravity $form: an MCP read passes" antigravity "$(agy_mcp "$form" mcp__github__pull_request_read '{"owner":"o","repo":"team","pullNumber":3}' "$W")"
  decide allow "Antigravity $form: another MCP tool passes" antigravity "$(agy_mcp "$form" mcp__context7__resolve_library_id '{"libraryName":"react"}' "$W")"
done
# Grok Build runs the .claude/settings.json entry (harness claude) with its own
# tool names, and honors the Claude Code decision, ask included.
grok() {
  # grok <want> <description> <input>
  local got
  decide "$1" "Grok: $2" claude "$3"
}
grok deny "gh pr view at the wrapper root is denied" "$(grok_input 'gh pr view' '' "$W")"
grok deny "gh pr view with working_directory at the wrapper root is denied" "$(grok_input 'gh pr view' "$W" "$W/app")"
grok allow "gh pr view with working_directory in the team repo passes" "$(grok_input 'gh pr view' "$W/app" "$W")"
grok ask "gh pr merge asks" "$(grok_input 'gh pr merge 3' "$W/app" "$W")"
if mine_check; then
  got="$(cd / && decision claude "$(grok_input 'gh pr view' . "$W")")"
  if [[ "$got" == deny ]]; then pass "Grok: a relative working_directory resolves against cwd"; else fail "Grok: a relative working_directory resolves against cwd (got $got)"; fi
fi
grok ask "git push --force asks" "$(grok_input 'git push --force' '' "$W/app")"
grok allow "git status passes" "$(grok_input 'git status' '' "$W")"
grok ask "an MCP merge tool asks" "$(grok_mcp mcp__gh__merge_pull_request '{"owner":"o","repo":"team","pullNumber":3}' "$W")"
grok allow "an MCP read passes" "$(grok_mcp mcp__gh__pull_request_read '{"owner":"o","repo":"team","pullNumber":3}' "$W")"
grok allow "another tool passes" '{"hookEventName":"pre_tool_use","cwd":"'"$W"'","toolName":"read_file","toolInput":{"path":"a"},"tool_name":"read_file","tool_input":{"path":"a"}}'
grok deny "the desktop app's Shell tool is read too" '{"conversation_id":"c","hook_event_name":"preToolUse","workspace_roots":["'"$W"'"],"tool_name":"Shell","tool_input":{"command":"gh pr view","working_directory":"'"$W"'"},"tool_use_id":"t","cwd":"'"$W"'"}'
# The working directory is the top-level cwd: an MCP argument named cwd or Cwd
# does not move it out of the wrapper.
decide ask "Antigravity: an MCP argument named cwd does not replace the cwd" antigravity '{"toolCall":{"id":"t1","name":"mcp_github_merge_pull_request","args":{"owner":"o","repo":"r","pullNumber":3,"cwd":"/tmp"}},"stepIdx":3,"cwd":"'"$W"'"}'
decide ask "Antigravity: an MCP argument named Cwd does not replace the cwd" antigravity '{"toolCall":{"id":"t1","name":"call_mcp_tool","args":{"ServerName":"github","ToolName":"merge_pull_request","Arguments":{"pullNumber":3,"Cwd":"/tmp"}}},"cwd":"'"$W"'"}'
decide ask "Antigravity: an argument named name does not replace the tool name" antigravity '{"cwd":"'"$W"'","toolCall":{"args":{"name":"x","ServerName":"github","ToolName":"merge_pull_request","Arguments":{}},"name":"call_mcp_tool"}}'
expect ask antigravity "Antigravity: git push of the wrapper force-asks" 'git push' "$W"
expect deny antigravity "Antigravity: gh pr view at the wrapper root is denied" 'gh pr view' "$W"

# Rule 3: text for the team's repository leaves out what only the wrapper holds.
GH=github.com
git -C "$W/app" remote set-url origin "git@$GH:o/team.git"
git -C "$W" remote add origin "https://$GH/o/wrapper.git"
git init -q "$SANDBOX/fork"
git -C "$SANDBOX/fork" remote add upstream "https://$GH/O/Team"
git init -q "$SANDBOX/other"
git -C "$SANDBOX/other" remote add origin "https://$GH/o/other.git"
mkdir -p "$W/artifacts/ログイン修正" "$W/artifacts/login-fix" "$W/artifacts/shared" "$W/app/artifacts/shared" "$SANDBOX/notes"
printf 'guardrail-runner passed\n' > "$SANDBOX/notes/bad.md"
printf 'Tests pass\n' > "$SANDBOX/notes/good.md"
printf '{"event":"COMMENT","comments":[{"path":"a","body":"see artifacts/login-fix/"}]}\n' > "$SANDBOX/notes/bad.json"
BAD='Checked with guardrail-runner'
text() {
  # text <want> <description> <command> [<cwd>]: the same decision in each harness
  local h command=""
  for h in claude codex antigravity; do
    mine_check || continue
    [[ -n "$command" ]] || command="$(json "$3")"
    ask "$1" "$h" "text: $h: $2" "$command" "${4:-$W/app}"
  done
}
mcp() {
  # mcp <want> <description> <tool> <tool_input>
  local got h form
  for h in claude codex; do
    decide "$1" "text: $h: $2" "$h" '{"tool_name":"'"$3"'","tool_input":'"$4"',"cwd":"'"$W"'"}'
  done
  for form in lazy lazy-string eager; do
    decide "$1" "text: antigravity $form: $2" antigravity "$(agy_mcp "$form" "$3" "$4" "$W")"
  done
  decide "$1" "text: grok: $2" claude "$(grok_mcp "$3" "$4" "$W")"
}

text deny "a gh pr create body that names the runner" "gh pr create --title x --body '$BAD'"
text deny "gh pr new, the alias of create" "gh pr new --title x --body '$BAD'"
text deny "a gh pr edit title" "gh pr edit 3 --title 'Fix guardrail-runner finding'"
text deny "an attached -b" "gh pr comment 3 -b'$BAD'"
text deny "a gh pr review body" "gh pr review 3 --comment -b '$BAD'"
text deny "a gh issue comment" "gh issue comment 3 --body '$BAD'"
text deny "the wrapper in Japanese prose" "gh pr comment 3 --body 'wrapper の検査は通過'"
text deny "the wrapper after a wide space and a backtick" 'gh pr comment 3 --body "Wrapper　\`artifacts/ を参照"'
text deny "a path that only the wrapper's artifacts/ has" "gh pr comment 3 --body 'See \`artifacts/login-fix/report.md\`.'"
text deny "a here-doc body" "gh pr create --title x --body \"\$(cat <<'EOF'
## Why
It's checked by guardrail-runner.
EOF
)\""
text deny "a --body-file" "cd $SANDBOX/notes && gh pr create -R o/team --title x --body-file ./bad.md"
text deny "--body-file - with a here-doc" "gh pr comment 3 --body-file - <<'EOF'
$BAD
EOF"
text deny "a body file through cat in a pipe" "cat $SANDBOX/notes/bad.md | gh pr comment 3 -F -"
text deny "a body that is \$(cat FILE)" "gh pr comment 3 --body \"\$(cat $SANDBOX/notes/bad.md)\""
text deny "a body file whose path holds a variable set before" "S=$SANDBOX F=\$S/notes; gh pr comment 3 --body-file \"\${F}/bad.md\""
text deny "such a variable inside \$( ... )" "S=$SANDBOX/notes; url=\$(gh pr comment 3 --body-file \$S/bad.md)"
text allow "a repository in a variable set to another one" "R=o/other; gh api repos/\$R/issues/3/comments -f body='$BAD'"
text deny "a variable a loop may change stays unknown" "R=o/other; for R in \$LIST; do gh pr comment 3 -R \$R --body '$BAD'; done"
text deny "a variable a branch may change stays unknown" "R=o/other; if true; then R=\$X; fi; gh pr comment 3 -R \$R --body '$BAD'"
text deny "a path with a non-ASCII name" "gh pr comment 3 --body '詳細は artifacts/ログイン修正/report.md を参照'"
text deny "a path right before Japanese text" "gh pr comment 3 --body '詳細はartifacts/login-fixを参照'"
text deny "a body in a variable" "BODY=\$(cat <<'EOF'
It's checked by guardrail-runner.
EOF
)
gh pr comment 3 --body \"\$BODY\""
text deny "a body in a variable through printf" "b='$BAD'; printf '%s' \"\$b\" | gh pr comment 3 -F -"
text deny "\$(cat FILE) with a variable path" "d=$SANDBOX/notes; gh api repos/o/team/pulls/3 -X PATCH -f body=\"\$(cat \$d/bad.md)\""
text deny "\$(cat FILE) inside other text" "gh pr comment 3 --body \"Result: \$(cat $SANDBOX/notes/bad.md)\""
text allow "a path read by a command in the body is not text" "gh pr comment 3 --body \"\$(sed -n 1,5p $W/artifacts/login-fix/body.md)\""
text deny "a cd in ( ... ) ends with it: team" "(cd $W && ls) && gh issue comment 3 --body '$BAD'"
text allow "a cd in ( ... ) ends with it: wrapper" "(cd app && git log -1); gh issue create --title x --body '$BAD'" "$W"
text allow "a body file the same command edits in place" "perl -i.bak -ne 'print unless /runner/' $SANDBOX/notes/bad.md && gh pr edit 3 --body-file $SANDBOX/notes/bad.md"
text allow "a body file the same command overwrites" "printf 'Tests pass' > $SANDBOX/notes/bad.md && gh pr edit 3 --body-file $SANDBOX/notes/bad.md"
text allow "a body file a script in the same command edits" "python3 - <<'EOF'
open('$SANDBOX/notes/bad.md', 'w').write('Tests pass')
EOF
gh pr edit 3 --body-file $SANDBOX/notes/bad.md"
text deny "a body file the same command only reads" "cat $SANDBOX/notes/bad.md && sed -n 1p $SANDBOX/notes/bad.md && gh pr edit 3 --body-file $SANDBOX/notes/bad.md"
text deny "echo into a body file" "echo '$BAD' > $SANDBOX/new.md; gh pr edit 3 --body-file $SANDBOX/new.md"
text allow "gh api: Japanese right after a mention is text" 'gh api repos/o/team/issues/3/comments -f body=@aliceさん、v1.2で直しました'
text deny "a body file that the same command writes" "S=$SANDBOX/new; cat > \"\$S/body.md\" <<'EOF'
$BAD
EOF
gh pr create --title x --body-file \$S/body.md"
text allow "a body file that the same command rewrites without the words" "cat > $SANDBOX/notes/bad.md <<'EOF'
Tests pass
EOF
gh pr edit 3 --body-file $SANDBOX/notes/bad.md"
text deny "a gh pr create inside \$( ... )" "url=\$(gh pr create --title x --body '$BAD')"
text deny "gh api: a PATCH of the body from a file" "gh api -X PATCH repos/o/team/pulls/3 -F body=@$SANDBOX/notes/bad.md" "$W"
text deny "gh api: {owner}/{repo} and -f" "gh api repos/{owner}/{repo}/issues/3/comments -f body='$BAD'"
text deny "gh api: a full URL and --method=" "gh api https://api.$GH/repos/o/team/issues/comments/9?x=1 --method=PATCH --raw-field 'body=$BAD'"
text deny "gh api: a review reply" "gh api repos/o/team/pulls/3/comments/5/replies -f body='$BAD'"
text deny "gh api: --input with nested comments" "gh api repos/o/team/pulls/3/reviews --input $SANDBOX/notes/bad.json"
text deny "gh api: --input - with a here-doc" "gh api repos/o/team/pulls/3 -XPATCH --input - <<'EOF'
{\"body\": \"$BAD\"}
EOF"
text deny "gh api: PR number and id in variables" "gh api \"repos/o/team/pulls/\$PR\" -iXPATCH -f body='$BAD'"
text deny "gh api inside \$( ... )" "x=\$(gh api repos/o/team/pulls/3 -X PATCH -f body='$BAD' --jq .html_url)"
text deny "-R with the team's repository" "gh pr comment 3 -R O/Team --body '$BAD'" "$W"
text deny "a pull request URL of the team's repository" "cd $SANDBOX/other && gh pr comment https://$GH/o/team/pull/3 --body '$BAD'"
text deny "GH_REPO with the team's repository" "cd $SANDBOX/other; export GH_REPO=o/team; gh api repos/{owner}/{repo}/issues -f title=x -f body='$BAD'"
text deny "the task worktree" "gh pr comment 3 --body '$BAD'" "$W/worktrees/task"
text deny "another clone with a remote in common" "cd $SANDBOX/fork && gh pr comment 3 --body '$BAD'" "$W"
mcp deny "an MCP pull request" mcp__github__create_pull_request '{"owner":"o","repo":"team","title":"x","body":"'"$BAD"'"}'
mcp deny "an MCP comment with \\u escapes" mcp__github__add_issue_comment '{"owner":"o","repo":"team","body":"wrapper \u306e\u691c\u67fb"}'
mcp deny "an MCP review comment" mcp__github__add_comment_to_pending_review '{"owner":"o","repo":"team","body":"see artifacts/login-fix/"}'
mcp deny "an MCP tool that takes repository_full_name" mcp__github__update_pull_request '{"repository_full_name":"o/team","body":"'"$BAD"'"}'
reason() {
  # reason <description> <text in the deny reason> <command> [<cwd>]
  local out
  out="$(bash_input "$(json "$3")" "${4:-$W/app}" | "$GATE" claude)"
  case "$out" in *"$2"*) pass "text: $1" ;; *) fail "text: $1 (got $out)" ;; esac
}
reason "the reason quotes each match once" 'mentions \"guardrail-runner\", \"artifacts/login-fix\", which teammates cannot open' "gh pr comment 3 --body 'guardrail-runner, guardrail-runner, artifacts/login-fix'"
text deny "a repository in a shell variable" "gh pr comment 3 -R \"\$REPO\" --body '$BAD'"
text deny "gh api: owner and repo in one variable" "gh api repos/\$REPO/pulls/3 -X PATCH -f body='$BAD'"
reason "a repository in a shell variable says how to name another one" 'write its owner/name literally' "gh pr comment 3 -R \"\$REPO\" --body '$BAD'"
text deny "gh api: -f body=@file posts the file name" 'gh api repos/o/other/issues/3/comments -f body=@notes.md'
text deny "gh api: -f body=@ with a variable" 'gh api repos/o/team/pulls/3 -X PATCH -f "body=@$F"'
reason "-f body=@file names -F" 'Use -F body=@notes.md to send' 'gh api repos/o/team/pulls/3 -X PATCH -f body=@notes.md'

text allow "ordinary text passes" "gh pr comment 3 --body 'Tests pass. The wrapper class and src/wrapper/index.ts stay.'"
text allow "an artifacts/ path the wrapper lacks" "gh pr comment 3 --body 'CI uploads artifacts/coverage/'"
text allow "an artifacts/ path the team's repository has" "gh pr comment 3 --body 'see artifacts/shared/'"
text allow "a good --body-file" "cd $SANDBOX/notes && gh pr comment 3 -R o/team --body-file good.md"
text allow "a body file that cannot be read" "gh pr comment 3 --body-file missing.md"
text allow "a pull request of the wrapper itself" "gh pr comment 3 -R o/wrapper --body '$BAD'" "$W"
text allow "gh api on the wrapper's repository" "gh api repos/{owner}/{repo}/issues/3/comments -f body='$BAD'" "$W"
text allow "another repository by name" "gh issue create -R o/other --title x --body '$BAD'"
text allow "another repository by directory" "cd $SANDBOX/other && gh pr comment 3 --body '$BAD'"
text allow "gh api: a read" "gh api repos/o/team/pulls/3 --jq .body"
text allow "gh api: a read with -X GET and -f" "gh api -X GET repos/o/team/issues -f title='$BAD' -f per_page=1"
text allow "gh api: labels" "gh api repos/o/team/issues/3/labels -f 'labels[]=guardrail-runner'"
text allow "gh api: a state change" "gh api repos/o/team/pulls/3 -X PATCH -f state=closed"
text allow "a label" "gh pr edit 3 --add-label guardrail-runner"
text allow "gh api: a mention is text" 'gh api repos/o/team/issues/3/comments -f body="@alice please look"'
text allow "gh api: a team mention is text" 'gh api repos/o/team/issues/3/comments -f body=@o/reviewers'
text allow "a here-doc that only quotes a gh command" "cat > notes.md <<'EOF'
gh pr comment 3 --body '$BAD'
EOF"
text allow "outside a wrapper" "gh pr comment 3 --body '$BAD'; gh api repos/o/team/pulls/3 -X PATCH -f body=@x.md" "$SANDBOX/other"
mcp allow "an MCP issue tool of another service" mcp__tracker__create_issue '{"title":"'"$BAD"'"}'
mcp allow "an MCP read" mcp__github__pull_request_read '{"owner":"o","repo":"team","pullNumber":3}'
mcp allow "an MCP comment on another repository" mcp__github__add_issue_comment '{"owner":"o","repo":"other","body":"'"$BAD"'"}'
git -C "$W/app" remote remove origin
text deny "a team repository with no remote: any name but the wrapper's" "gh pr comment 3 -R o/team --body '$BAD'"
text allow "a team repository with no remote: the wrapper's own name" "gh pr comment 3 -R o/wrapper --body '$BAD'"

# The team's attribution settings. Claude Code reads only the project settings of
# the folder it starts in, the wrapper, so the gate applies the team's.
git -C "$W/app" remote add origin "git@$GH:o/team.git"
TRAILER='Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'
PRLINE='🤖 Generated with [Claude Code](https://claude.com/claude-code)'
LINK='https://claude.ai/code/session_01AbCdEf'
OFF='{"attribution":{"commit":"","pr":"","sessionUrl":false}}'
settings() {
  # settings <json> [<root>]: writes the settings file of a repository or worktree
  mkdir -p "${2:-$W/app}/.claude"
  printf '%s\n' "$1" > "${2:-$W/app}/.claude/settings.json"
}
SIGNED="git commit -m \"\$(cat <<'EOF'
Fix login

$TRAILER
EOF
)\""
SIGNED_PR="gh pr create --title x --body \"\$(cat <<'EOF'
## Why
Login fails.

$PRLINE
EOF
)\""
LINKED="git commit -m 'Fix login' -m 'Claude-Session: $LINK'"
LINKED_PR="gh pr create --title x --body 'Fix login

$LINK'"
matrix() {
  # matrix <settings> <commit> <pr> <link in a commit> <link in a pr>
  settings "$1"
  text "$2" "attribution: a signed commit under $1" "$SIGNED"
  text "$3" "attribution: a signed pull request under $1" "$SIGNED_PR"
  text "$4" "attribution: a session link in a commit under $1" "$LINKED"
  text "$5" "attribution: a session link in a pull request under $1" "$LINKED_PR"
}
rm -rf "$W/app/.claude"
text allow "attribution: a signed commit without a settings file" "$SIGNED"
text allow "attribution: a signed pull request without a settings file" "$SIGNED_PR"
matrix "$OFF" deny deny deny deny
matrix '{"attribution":false}' deny deny deny deny
matrix '{"attribution":true}' allow allow allow allow
matrix '{"permissions":{"allow":["Bash(ls)"]},"model":"x"}' allow allow allow allow
matrix '{"attribution":{"commit":""}}' deny allow allow allow
matrix '{"attribution":{"pr":""}}' allow deny allow allow
matrix '{"attribution":{"sessionUrl":false}}' allow allow deny deny
matrix '{"attribution":{"commit":"Made with AI\n\nCo-Authored-By: AI <ai@example.com>","pr":"","sessionUrl":true}}' allow deny allow allow
matrix '{"includeCoAuthoredBy":false}' deny deny allow allow
matrix '{"includeCoAuthoredBy":true}' allow allow allow allow
matrix '{"includeCoAuthoredBy":false,"attribution":{"pr":""}}' allow deny allow allow
matrix '{"includeCoAuthoredBy":false,"attribution":{"sessionUrl":false}}' deny deny deny deny
matrix '{"env":{"attribution":false,"includeCoAuthoredBy":false},"x":[{"attribution":false}]}' allow allow allow allow
matrix '{"attribution":{"commit":"","pr":"","sessionUrl":false},}' allow allow allow allow
matrix '{"attribution":{"commit":"","pr":""' allow allow allow allow
matrix '' allow allow allow allow
matrix '{
  "env": { "A": "a \"quoted\" } , \\" },
  "n": [1, -2.5e3, null, [], {}],
  "attribution" : {
    "commit" : "" ,
    "pr" : ""
  }
}' deny deny allow allow

settings "$OFF"
text deny "attribution: -am with a text of several lines" "git commit -am 'Fix login

$TRAILER'"
text deny "attribution: --message= and a lowercase trailer" "git commit --message='Fix login' --message='co-authored-by: Claude <noreply@anthropic.com>'"
text deny "attribution: \$'...' with \\n" "git commit -m \$'Fix login\\n\\n$TRAILER'"
text deny "attribution: --trailer" "git commit -m 'Fix login' --trailer '$TRAILER'"
text deny "attribution: --trailer with =" "git commit -m 'Fix login' --trailer 'Co-Authored-By=Claude <noreply@anthropic.com>'"
text deny "attribution: the Generated line in a commit" "git commit -m 'Fix login

$PRLINE'"
text deny "attribution: -F - with a here-doc" "git commit -F - <<'EOF'
Fix login

$TRAILER
EOF"
text deny "attribution: -F with a file the same command writes" "cat > $SANDBOX/msg <<'EOF'
Fix login

$TRAILER
EOF
git commit -F $SANDBOX/msg && git push"
text deny "attribution: git -C from the wrapper root" "git -C app commit -m 'x

$TRAILER'" "$W"
text deny "attribution: cd from the wrapper root, after other commands" "cd app && git add -A && $SIGNED" "$W"
text deny "attribution: a directory in an unknown variable counts as the team's" "cd \"\$REPO\" && $SIGNED" "$W"
text deny "attribution: a worktree the same command creates" "git -C app worktree add ../worktrees/new && cd worktrees/new && $SIGNED" "$W"
text deny "attribution: --amend" "git commit --amend -m 'x' -m '$TRAILER'"
text allow "attribution: a person's Co-Authored-By" "git commit -m 'Fix login

Co-Authored-By: Claude Monet <claude@example.com>
Co-Authored-By: Someone <someone@anthropic.com>'"
text allow "attribution: a commit that only mentions Claude" "git commit -m 'Drop the Co-Authored-By: Claude <noreply@anthropic.com> trailer

Generated with Claude Code and then edited by hand. Claude-Session: links go too.
See $LINK for the discussion.'"
text allow "attribution: a fenced example of the trailer" "git commit -m 'Document the trailer

\`\`\`
$TRAILER
\`\`\`'"
text allow "attribution: an unsigned commit" "git commit -m 'Fix login'"
text allow "attribution: the wrapper's own commit" "$SIGNED" "$W"
text allow "attribution: another repository's commit" "$SIGNED" "$SANDBOX/other"
text allow "attribution: a repository the command creates elsewhere" "git init $SANDBOX/fresh-repo && cd $SANDBOX/fresh-repo && $SIGNED"
text allow "attribution: a here-doc that only quotes git commit" "cat > notes.md <<'END'
$SIGNED
END"

# The settings of the repository or worktree the command works on count.
text allow "attribution: a worktree without the setting" "$SIGNED" "$W/worktrees/task"
text allow "attribution: a pull request from a worktree without the setting" "$SIGNED_PR" "$W/worktrees/task"
settings "$OFF" "$W/worktrees/task"
settings '{}'
text deny "attribution: a worktree with the setting" "$SIGNED" "$W/worktrees/task"
text deny "attribution: a pull request from a worktree with the setting" "gh pr edit 3 -R o/team --body '$PRLINE'" "$W/worktrees/task"
text allow "attribution: the main checkout without the setting" "$SIGNED"
rm -rf "$W/worktrees/task/.claude"
settings "$OFF"
text deny "attribution: gh pr edit -R from the wrapper root" "gh pr edit 3 -R o/team --body '$PRLINE'" "$W"
text deny "attribution: a --body-file" "printf '%s\n' '$PRLINE' > $SANDBOX/body.md; gh pr edit 3 --body-file $SANDBOX/body.md"
text deny "attribution: gh api on a pull request" "gh api -X PATCH repos/o/team/pulls/3 -f body='x

$PRLINE'" "$W"
text deny "attribution: the footer a cloud session adds" "gh pr edit 3 --body '_Generated by [Claude Code](https://claude.ai/code)_'"
mcp deny "attribution: an MCP pull request" mcp__github__create_pull_request '{"owner":"o","repo":"team","title":"x","body":"Why\n\n'"$PRLINE"'"}'
mcp deny "attribution: an MCP pull request with \\u escapes" mcp__github__update_pull_request '{"owner":"o","repo":"team","body":"Why\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)"}'
mcp allow "attribution: an MCP pull request of another repository" mcp__github__create_pull_request '{"owner":"o","repo":"other","title":"x","body":"'"$PRLINE"'"}'
text allow "attribution: a pull request of another repository" "gh pr edit 3 -R o/other --body '$PRLINE'"
text allow "attribution: a pull request body that mentions Claude Code" "gh pr edit 3 --body 'Turns off the \"$PRLINE\" line and Claude Code trailers.'"
text allow "attribution: an issue is no pull request" "gh issue create --title x --body '$PRLINE'"
text allow "attribution: a pull request comment is no description" "gh pr comment 3 --body '$PRLINE'"
reason "attribution: the commit reason names the line, the file and the fix" "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\\\", but app/.claude/settings.json turns commit attribution off. Remove that line and commit again" "$SIGNED"
reason "attribution: the pull request reason names the fix" 'turns pull request attribution off. Remove that line and send the text again' "$SIGNED_PR"

text allow "attribution: the top of another repository" "cd \"\$(git rev-parse --show-toplevel)\" && $SIGNED" "$SANDBOX/other"
text allow "attribution: the top of the wrapper" "cd \"\$(git rev-parse --show-toplevel)\" && $SIGNED" "$W"
text deny "attribution: the top of the team's repository" "cd \"\$(git rev-parse --show-toplevel)\" && $SIGNED"
git init -q "$HOME/mine"
text allow "attribution: a repository under \$HOME" "cd \"\$HOME/mine\" && $SIGNED" "$W"
text allow "attribution: a repository under \${HOME}" "cd \${HOME}/mine && $SIGNED" "$W"
text allow "attribution: prose that wraps before the words" "git commit -m 'Skip lint for the fixtures that were
generated by Claude Code
because they are snapshots'"

# A push checks the commits that no remote has yet. No test reaches the network.
export GIT_ALLOW_PROTOCOL=file
commit_app() { git -C "$W/app" commit -q --allow-empty -F -; }
on_remote() { git -C "$W/app" update-ref refs/remotes/origin/main HEAD; }
push_under() {
  # push_under <settings> <want> <description>
  settings "$1"
  text "$2" "attribution: push: $3" 'git push -u origin HEAD'
}
printf 'Old fix\n\n%s\nClaude-Session: %s\n' "$TRAILER" "$LINK" | commit_app
on_remote
push_under "$OFF" allow "a signed commit the remote has"
printf 'New fix\n\nCo-Authored-By: A Person <person@example.com>\n' | commit_app
push_under "$OFF" allow "a person's Co-Authored-By on top of it"
printf 'Signed fix\n\n%s\n' "$TRAILER" > "$SANDBOX/msg"
git -C "$W/app" commit -q --allow-empty -F "$SANDBOX/msg"
printf 'Last fix\n' | commit_app
push_under "$OFF" deny "a signed commit made with -F, below the last one"
push_under '{"includeCoAuthoredBy":false}' deny "includeCoAuthoredBy false"
push_under '{"attribution":{"commit":"x","pr":""}}' allow "the team's own commit line"
push_under '{"attribution":{"sessionUrl":false}}' allow "only the session link off"
push_under '{}' allow "no setting"
push_under '{"attribution":false' allow "a broken settings file"
settings "$OFF"
reason "attribution: push: the reason lists that commit only" "turns off:\\n $(git -C "$W/app" rev-parse --short HEAD~1) Signed fix\\nRewrite" 'git push'
text deny "attribution: push: from the wrapper root" 'git -C app push origin HEAD:refs/heads/x 2>&1' "$W"
text deny "attribution: push: a branch by name" 'git push origin main'
text deny "attribution: push: --all" 'git push --all origin'
text deny "attribution: push: a branch in a variable" 'git push origin "$BRANCH"'
text allow "attribution: push: another branch without the commit" 'git push origin task'
text allow "attribution: push: a deleted branch" 'git push origin :old && git push origin --delete older'
reason "attribution: push: the reason says to push alone" 'Then run git push as a command of its own' "git commit --amend -m 'Signed fix' && git push"
text deny "attribution: push: a remote and a branch set in the command" 'R=origin B=main; git push $R $B'
text allow "attribution: push: a clean branch set in the command" 'R=origin; B=task; git push $R $B'
text deny "attribution: push: a directory set in the command" "D=$W/app; cd \"\$D\" && git push" "$W/worktrees/task"
text allow "attribution: push: words in a here-doc" "cat > notes.md <<'EOF'
Run git push after the deploy.
EOF"
# The remote has the commit under a tag or a branch that no tracking ref shows.
git init -q --bare "$SANDBOX/fork.git"
git -C "$W/app" push -q "$SANDBOX/fork.git" HEAD:refs/heads/feat
text allow "attribution: push: a commit the remote has without a tracking branch" "git push $SANDBOX/fork.git HEAD"
git -C "$W/app" remote add fork "$SANDBOX/fork.git"
text allow "attribution: push: the same through a remote never fetched" 'git push fork HEAD'
git -C "$W/app" config branch.main.remote fork
text allow "attribution: push: the same through the branch's remote" 'git push'
git -C "$W/app" config --unset branch.main.remote
git -C "$W/app" remote remove fork
text allow "attribution: push: a worktree without the setting" 'git push' "$W/worktrees/task"
on_remote
push_under "$OFF" allow "the same commits once the remote has them"
printf 'Linked\n\nClaude-Session: %s\n' "$LINK" | commit_app
push_under '{"attribution":{"sessionUrl":false}}' deny "a session link"
push_under '{"attribution":{"commit":""}}' allow "a session link with only the commit line off"
on_remote
rm -rf "$W/app/.claude"
if [[ -z "$(git -C "$W/app" status --porcelain)" ]]; then pass "attribution: the gate writes nothing to the team's repository"; else fail "attribution: the gate writes nothing to the team's repository"; fi

# Everything else passes.
expect allow claude "git status passes" 'git status && git log -1' "$W"
expect allow claude "git push in a quoted string passes" 'echo \"git push --force\"' "$W/app"
expect allow codex "Codex: gh pr view in the team repo passes" 'gh pr view' "$W/app"
expect allow antigravity "Antigravity: git status passes" 'git status' "$W"
decide allow "other tools pass" claude '{"tool_name":"Edit","tool_input":{"file_path":"x"},"cwd":"'"$W"'"}'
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
  # A here-string, not a pipe: a command that exits without reading its input
  # would leave a writer to die of SIGPIPE under pipefail.
  out="$(cd "$W" && CLAUDE_PROJECT_DIR="$W" sh -c "$cmd" 2>/dev/null <<<"$input")" && rc=0 || rc=$?
  case "$h:$rc:$out" in
    claude:0:*'"ask"'* | codex:0:*'"deny"'* | antigravity:0:*'"force_ask"'*) pass "$file registers the gate" ;;
    *) fail "$file registers the gate (exit $rc, got $out)" ;;
  esac
  out="$(cd "$W" && PSTACK_OUT_OF_TREE_DIR="$SANDBOX/missing" sh -c "$cmd" 2>/dev/null <<<"$input")" && rc=0 || rc=$?
  case "$h:$rc:$out" in
    claude:2:* | codex:2:* | antigravity:0:*'"decision":"deny"'*) pass "$file fails closed without pstack-out-of-tree" ;;
    *) fail "$file fails closed without pstack-out-of-tree (exit $rc, got $out)" ;;
  esac
done
if grep -Fq 'invoke_subagent' "$W/.agents/hooks.json"; then
  pass ".agents/hooks.json matcher includes invoke_subagent"
else
  fail ".agents/hooks.json matcher includes invoke_subagent"
fi

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-pre-tool-use: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-pre-tool-use: all cases passed."
