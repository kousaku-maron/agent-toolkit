#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for `scripts/install.sh --wrapper`: it sets up a
# wrapper's shims, AGENTS.md, hooks and playbooks, and a rerun is a no-op. Runs
# under mktemp -d with an isolated HOME, so it never touches the developer's
# real configuration.
#
#   ./overlays/pstack-out-of-tree/tests/test-install-wrapper.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd -P)"
INSTALL="$REPO_ROOT/scripts/install.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
export GIT_CONFIG_NOSYSTEM=1
unset CLAUDE_CONFIG_DIR XDG_CONFIG_HOME
mkdir -p "$HOME"
git config --global user.email "test@example.invalid"
git config --global user.name "test"
git config --global init.defaultBranch main

FAILURES=0
check() {
  # check <description> <command...>
  local name="$1"; shift
  if "$@"; then echo "ok   - $name"; else echo "FAIL - $name"; FAILURES=$((FAILURES + 1)); fi
}

# tree_state <dir>: every path under <dir> (.git directories aside) with its
# mode and checksum or link target, then the local git config.
tree_state() {
  (
    cd "$1"
    find . -name .git -prune -o -print | LC_ALL=C sort | while IFS= read -r p; do
      if [[ -L "$p" ]]; then
        echo "link $p -> $(readlink "$p")"
      elif [[ -f "$p" ]]; then
        echo "file $p $([[ -x "$p" ]] && echo x || echo -) $(cksum < "$p")"
      else
        echo "dir  $p"
      fi
    done
    git config --local --list 2>/dev/null || true
  )
}

# rerun_changes_nothing <wrapper>: install.sh --wrapper exits 0 and leaves the
# wrapper's files, links and git config exactly as they were.
rerun_changes_nothing() {
  local out="$SANDBOX/out-rerun-${1##*/}.txt"
  tree_state "$1" > "$SANDBOX/before.txt"
  "$INSTALL" --wrapper "$1" >"$out" 2>&1 || { echo "       install.sh --wrapper exited non-zero"; return 1; }
  tree_state "$1" > "$SANDBOX/after.txt"
  diff "$SANDBOX/before.txt" "$SANDBOX/after.txt" | sed 's/^/       /'
  cmp -s "$SANDBOX/before.txt" "$SANDBOX/after.txt"
}

# A wrapper with only its .pstack-wrapper, guardrails and team repository, as
# right after cloning it on another machine.
make_wrapper() {
  local w="$1"
  mkdir -p "$w/guardrails"
  printf 'target_repo=app\n' > "$w/.pstack-wrapper"
  printf 'exceptions: []\n' > "$w/guardrails/exceptions.yaml"
  git init -q "$SANDBOX/team"
  echo "app" > "$SANDBOX/team/app.ts"
  git -C "$SANDBOX/team" add -A
  git -C "$SANDBOX/team" commit -qm init
  git clone -q "$SANDBOX/team" "$w/app"
  rm -rf "$SANDBOX/team"
}

W="$SANDBOX/wrapper"
make_wrapper "$W"
git -C "$W" init -q
git -C "$W" commit -q --allow-empty -m init

# 1. install.sh --wrapper sets up the shim, AGENTS.md and playbooks.
"$INSTALL" --wrapper "$W" >"$SANDBOX/out1.txt" 2>&1 && rc=0 || rc=$?
check "install on a wrapper exits 0" test "$rc" -eq 0
check "shim scripts/guardrail-runner.sh is installed" cmp -s "$REPO_ROOT/wrapper-template/scripts/guardrail-runner.sh" "$W/scripts/guardrail-runner.sh"
check "shim is executable" test -x "$W/scripts/guardrail-runner.sh"
check "AGENTS.md starts with the managed block" sh -c "head -1 '$W/AGENTS.md' | grep -q '^<!-- pstack-out-of-tree:begin cksum=[0-9]'"
check "managed block names the target repo" grep -q 'product repository is `./app/`' "$W/AGENTS.md"
check "no template placeholder is left" sh -c "! grep -q __TARGET_REPO__ '$W/AGENTS.md'"
check "playbooks are linked" test -L "$W/.agents/playbooks/wrapper-pr.md"

# 2. The shim reaches the engine.
(cd "$W" && PSTACK_OUT_OF_TREE_DIR="$REPO_ROOT" ./scripts/guardrail-runner.sh >"$SANDBOX/out2.txt" 2>&1) && rc=0 || rc=$?
check "scripts/guardrail-runner.sh runs the engine" test "$rc" -eq 0
check "engine reports PASS" grep -q '^PASS: guardrail-runner' "$SANDBOX/out2.txt"
check "engine ran the built-in cleanliness check" grep -q '^\[cleanliness\] PASS' "$SANDBOX/out2.txt"
rm -rf "$W/artifacts"

# 3. A second rerun changes nothing.
check "second rerun changes nothing" rerun_changes_nothing "$W"

# 4. A locally modified shim is kept unless --force.
echo "# local edit" >> "$W/scripts/guardrail-runner.sh"
"$INSTALL" --wrapper "$W" >"$SANDBOX/out4.txt" 2>&1 && rc=0 || rc=$?
check "modified shim without --force fails" test "$rc" -ne 0
check "modified shim without --force is kept" grep -q '# local edit' "$W/scripts/guardrail-runner.sh"
"$INSTALL" --wrapper "$W" --force >"$SANDBOX/out5.txt" 2>&1 && rc=0 || rc=$?
check "modified shim with --force exits 0" test "$rc" -eq 0
check "modified shim with --force is replaced" cmp -s "$REPO_ROOT/wrapper-template/scripts/guardrail-runner.sh" "$W/scripts/guardrail-runner.sh"
check "modified shim with --force is backed up" grep -q '# local edit' "$W/scripts/guardrail-runner.sh.bak"

# 6. Git hooks: the wrapper repository cannot host worktrees, the team repo can.
"$INSTALL" --wrapper "$W" >"$SANDBOX/out7.txt" 2>&1 && rc=0 || rc=$?
check "rerun with hooks exits 0" test "$rc" -eq 0
check "core.hooksPath points at scripts/git-hooks" test "$(git -C "$W" config --local --get core.hooksPath)" = "$REPO_ROOT/scripts/git-hooks"
git -C "$W" worktree add -q "$SANDBOX/wrapper-wt" -b stray >"$SANDBOX/out8.txt" 2>&1 && rc=0 || rc=$?
check "git worktree add on the wrapper fails" test "$rc" -ne 0
check "the blocked wrapper worktree is removed" test ! -e "$SANDBOX/wrapper-wt"
check "the block message names the team-repo command" grep -q 'git -C ./app worktree add' "$SANDBOX/out8.txt"
check "the wrapper lists no linked worktree" test "$(git -C "$W" worktree list | wc -l | tr -d ' ')" -eq 1
git -C "$W/app" worktree add -q "$W/worktrees/task" -b task >"$SANDBOX/out9.txt" 2>&1 && rc=0 || rc=$?
check "git worktree add on the team repo still works" test "$rc" -eq 0
git -C "$W" checkout -q -b other >"$SANDBOX/out10.txt" 2>&1 && rc=0 || rc=$?
check "an ordinary checkout in the wrapper still works" test "$rc" -eq 0
git -C "$W" worktree add -q --no-checkout "$SANDBOX/old-wt" -b old-wt >/dev/null 2>&1
git -C "$SANDBOX/old-wt" reset -q --hard
echo "uncommitted work" > "$SANDBOX/old-wt/work.txt"
git -C "$SANDBOX/old-wt" checkout -q -b old-wt-2 >"$SANDBOX/out10b.txt" 2>&1 && rc=0 || rc=$?
check "a checkout in an existing wrapper worktree is reported" test "$rc" -ne 0
check "an existing wrapper worktree keeps its uncommitted work" test -f "$SANDBOX/old-wt/work.txt"
check "the report says how to move the work" grep -q 'It was kept because it may hold work' "$SANDBOX/out10b.txt"
git -C "$W" worktree remove --force "$SANDBOX/old-wt"

# 7. Someone else's core.hooksPath is kept unless --force.
git -C "$W" config --local core.hooksPath "$SANDBOX/my-hooks"
"$INSTALL" --wrapper "$W" >"$SANDBOX/out11.txt" 2>&1 && rc=0 || rc=$?
check "foreign core.hooksPath without --force fails" test "$rc" -ne 0
check "foreign core.hooksPath without --force is kept" test "$(git -C "$W" config --local --get core.hooksPath)" = "$SANDBOX/my-hooks"
"$INSTALL" --wrapper "$W" --force >"$SANDBOX/out12.txt" 2>&1 && rc=0 || rc=$?
check "foreign core.hooksPath with --force is replaced" test "$(git -C "$W" config --local --get core.hooksPath)" = "$REPO_ROOT/scripts/git-hooks"

# 7c. install.sh run through ~/.config/pstack-out-of-tree gives the same result
# as run from the checkout.
TOOL_LINK="$HOME/.config/pstack-out-of-tree"
mkdir -p "$HOME/.config"
ln -s "$REPO_ROOT" "$TOOL_LINK"
"$TOOL_LINK/scripts/install.sh" >"$SANDBOX/out12e.txt" 2>&1 && rc=0 || rc=$?
check "install.sh through its own link exits 0" test "$rc" -eq 0
check "install.sh through its own link leaves the link on the checkout" test "$(readlink "$TOOL_LINK")" = "$REPO_ROOT"
check "install.sh through its own link leaves the wrapper hook reachable" test -x "$TOOL_LINK/scripts/agent-hooks/pre-tool-use"

# A wrapper set up through the link keeps going through it.
"$TOOL_LINK/scripts/init-wrapper.sh" "$SANDBOX/linked" app >"$SANDBOX/out12f.txt" 2>&1 && rc=0 || rc=$?
check "init-wrapper.sh through the link exits 0" test "$rc" -eq 0
"$TOOL_LINK/scripts/install.sh" --wrapper "$SANDBOX/linked" >"$SANDBOX/out12g.txt" 2>&1 && rc=0 || rc=$?
check "install.sh --wrapper through the link exits 0" test "$rc" -eq 0
check "core.hooksPath goes through the link" test "$(git -C "$SANDBOX/linked" config --local --get core.hooksPath)" = "$TOOL_LINK/scripts/git-hooks"
check "wrapper playbooks go through the link" test "$(readlink "$SANDBOX/linked/.agents/playbooks/wrapper-pr.md")" = "$TOOL_LINK/playbooks/wrapper-pr.md"

# 8. The managed AGENTS.md block follows the template; Project Notes stay yours.
echo "- Run pnpm test in ./app before pushing." >> "$W/AGENTS.md"
printf 'An older managed block.\n' > "$SANDBOX/old-body.txt"
old_sum="$(cksum < "$SANDBOX/old-body.txt" | awk '{ print $1 }')"
awk -v sum="$old_sum" -v body="$SANDBOX/old-body.txt" '
  /^<!-- pstack-out-of-tree:begin/ { print "<!-- pstack-out-of-tree:begin cksum=" sum " (old) -->"; while ((getline l < body) > 0) print l; skip = 1; next }
  /^<!-- pstack-out-of-tree:end -->/ { skip = 0 }
  !skip { print }' "$W/AGENTS.md" > "$SANDBOX/agents.tmp" && mv "$SANDBOX/agents.tmp" "$W/AGENTS.md"
"$INSTALL" --wrapper "$W" >"$SANDBOX/out13.txt" 2>&1 && rc=0 || rc=$?
check "an unedited older block is updated without --force" test "$rc" -eq 0
check "the older block text is gone" sh -c "! grep -q 'An older managed block' '$W/AGENTS.md'"
check "the block matches the template again" grep -q 'Ask a human first' "$W/AGENTS.md"
check "Project Notes survive the sync" grep -q 'Run pnpm test in ./app before pushing' "$W/AGENTS.md"

sed 's/Ask a human first/Ask the operator first/' "$W/AGENTS.md" > "$SANDBOX/agents.tmp" && mv "$SANDBOX/agents.tmp" "$W/AGENTS.md"
"$INSTALL" --wrapper "$W" >"$SANDBOX/out14.txt" 2>&1 && rc=0 || rc=$?
check "a locally edited block without --force fails" test "$rc" -ne 0
check "a locally edited block is reported" grep -q 'was edited locally' "$SANDBOX/out14.txt"
check "a locally edited block is kept without --force" grep -q 'Ask the operator first' "$W/AGENTS.md"
"$INSTALL" --wrapper "$W" --force >"$SANDBOX/out15.txt" 2>&1 && rc=0 || rc=$?
check "a locally edited block with --force is replaced" sh -c "test $rc -eq 0 && grep -q 'Ask a human first' '$W/AGENTS.md'"
check "a locally edited block with --force is backed up" grep -q 'Ask the operator first' "$W/AGENTS.md.bak"

# 9. A new wrapper from init-wrapper.sh gets a synced block.
"$REPO_ROOT/scripts/init-wrapper.sh" "$SANDBOX/fresh" myapp >"$SANDBOX/out16.txt" 2>&1 && rc=0 || rc=$?
check "init-wrapper.sh exits 0" test "$rc" -eq 0
check "new wrapper AGENTS.md has a cksum marker" sh -c "head -1 '$SANDBOX/fresh/AGENTS.md' | grep -q 'cksum=[0-9]'"
check "new wrapper AGENTS.md names its target repo" grep -q 'git -C ./myapp worktree add' "$SANDBOX/fresh/AGENTS.md"
check "rerun on the new wrapper changes nothing" rerun_changes_nothing "$SANDBOX/fresh"
X="$SANDBOX/no-markers-wrapper"
cp -R "$SANDBOX/fresh" "$X"
printf '# My notes\n' > "$X/AGENTS.md"
"$INSTALL" --wrapper "$X" --force >"$SANDBOX/out17.txt" 2>&1 && rc=0 || rc=$?
check "an AGENTS.md without markers fails, also with --force" test "$rc" -ne 0
check "an AGENTS.md without markers is reported with the fix" grep -q 'Fix the markers by hand' "$SANDBOX/out17.txt"
check "an AGENTS.md without markers is kept" grep -qx '# My notes' "$X/AGENTS.md"

# 10. CLAUDE.md must import @AGENTS.md: Claude Code reads only CLAUDE.md.
check "a missing CLAUDE.md is created as the @AGENTS.md bridge" grep -qx '@AGENTS.md' "$W/CLAUDE.md"
C="$SANDBOX/claude-wrapper"
cp -R "$SANDBOX/fresh" "$C"
printf '# Wrapper Repository Rules\n\n@.claude/pstack-models.md\n\n1. Run `./scripts/guardrail-runner.sh` before a PR.\n' > "$C/CLAUDE.md"
"$INSTALL" --wrapper "$C" >"$SANDBOX/out18.txt" 2>&1 && rc=0 || rc=$?
check "a CLAUDE.md without @AGENTS.md fails" test "$rc" -ne 0
check "a CLAUDE.md without @AGENTS.md is reported" grep -q 'does not import @AGENTS.md' "$SANDBOX/out18.txt"
check "a CLAUDE.md without @AGENTS.md is kept" grep -q 'Wrapper Repository Rules' "$C/CLAUDE.md"
rm "$C/CLAUDE.md" && ln -s AGENTS.md "$C/CLAUDE.md"
"$INSTALL" --wrapper "$C" >"$SANDBOX/out21.txt" 2>&1 && rc=0 || rc=$?
check "a CLAUDE.md symlink to AGENTS.md is accepted" sh -c "test $rc -eq 0 && test -L '$C/CLAUDE.md'"

# 11. Rules live in the AGENTS.md rule table, which every harness loads.
check "a new wrapper has the rule table in Project Notes" grep -q '^### Rules this wrapper added' "$SANDBOX/fresh/AGENTS.md"

# 12. Agent worktree isolation: Claude Code runs `git worktree add` with git
#     hooks disabled, so the wrapper registers a WorktreeCreate hook.
hook_command() { sed -n 's/^ *"command": "\(.*worktree-create.*\)",\{0,1\}$/\1/p' "$1/.claude/settings.json" | sed 's/\\"/"/g'; }
check "a new wrapper registers the WorktreeCreate hook" grep -q '"WorktreeCreate"' "$SANDBOX/fresh/.claude/settings.json"
check "install on a wrapper without it creates .claude/settings.json" cmp -s "$REPO_ROOT/wrapper-template/.claude/settings.json" "$W/.claude/settings.json"
cmd="$(hook_command "$SANDBOX/fresh" || true)"
(cd "$SANDBOX/fresh" && echo '{"hook_event_name":"WorktreeCreate","name":"agent-1"}' | CLAUDE_PROJECT_DIR="$SANDBOX/fresh" PSTACK_OUT_OF_TREE_DIR="$REPO_ROOT" sh -c "$cmd" >"$SANDBOX/out23.txt" 2>&1) && rc=0 || rc=$?
check "the registered hook fails the worktree creation" test "$rc" -eq 2
check "the hook names the team-repo worktree command" grep -q 'git -C ./myapp worktree add ../worktrees/<task>' "$SANDBOX/out23.txt"
(cd "$SANDBOX/fresh" && echo '{}' | PSTACK_OUT_OF_TREE_DIR="$SANDBOX/missing" sh -c "$cmd" >/dev/null 2>&1) && rc=0 || rc=$?
check "the hook fails closed when pstack-out-of-tree is not installed" test "$rc" -ne 0
check "the hook leaves no worktree behind" sh -c "test \$(git -C '$SANDBOX/fresh' worktree list | wc -l) -eq 1"
printf '{\n  "hooks": { "PreToolUse": [] }\n}\n' > "$C/.claude/settings.json"
cp "$C/.claude/settings.json" "$SANDBOX/own-settings.json"
"$INSTALL" --wrapper "$C" >"$SANDBOX/out24.txt" 2>&1 && rc=0 || rc=$?
check "a settings.json without the hook fails the run" test "$rc" -ne 0
check "a settings.json without the hook is reported" grep -q 'settings.json does not register scripts/claude-hooks/worktree-create scripts/agent-hooks/pre-tool-use' "$SANDBOX/out24.txt"
check "a settings.json without the hook is not rewritten" cmp -s "$SANDBOX/own-settings.json" "$C/.claude/settings.json"

# 13. The PreToolUse gate is registered for Claude Code, Codex, Antigravity and
# OpenCode.
for f in .claude/settings.json .codex/hooks.json .agents/hooks.json .opencode/plugins/pstack-out-of-tree.js; do
  check "a new wrapper gets $f from the template" cmp -s "$REPO_ROOT/wrapper-template/$f" "$SANDBOX/fresh/$f"
  check "install on a wrapper without it creates $f" cmp -s "$REPO_ROOT/wrapper-template/$f" "$W/$f"
  check "$f registers the pre-tool-use gate" grep -Eq 'scripts/(agent-hooks/pre-tool-use|opencode/pre-tool-use.mjs)' "$SANDBOX/fresh/$f"
done
U="$SANDBOX/hooks-wrapper"
cp -R "$SANDBOX/fresh" "$U"
rm "$U/.codex/hooks.json"
"$INSTALL" --wrapper "$U" >"$SANDBOX/out25.txt" 2>&1 && rc=0 || rc=$?
check "rerun on a wrapper without .codex/hooks.json exits 0" test "$rc" -eq 0
check "a deleted .codex/hooks.json is recreated" cmp -s "$REPO_ROOT/wrapper-template/.codex/hooks.json" "$U/.codex/hooks.json"
printf '{\n  "draft-pr": { "PreToolUse": [] }\n}\n' > "$U/.agents/hooks.json"
cp "$U/.agents/hooks.json" "$SANDBOX/own-agy-hooks.json"
"$INSTALL" --wrapper "$U" >"$SANDBOX/out26.txt" 2>&1 && rc=0 || rc=$?
check "an .agents/hooks.json without the gate fails the run" test "$rc" -ne 0
check "an .agents/hooks.json without the gate is reported" grep -q 'hooks.json does not register scripts/agent-hooks/pre-tool-use' "$SANDBOX/out26.txt"
check "an .agents/hooks.json without the gate is not rewritten" cmp -s "$SANDBOX/own-agy-hooks.json" "$U/.agents/hooks.json"
printf '{\n  "mine": {},\n  "pstack-out-of-tree": { "command": "scripts/agent-hooks/pre-tool-use antigravity" }\n}\n' > "$U/.agents/hooks.json"
"$INSTALL" --wrapper "$U" >"$SANDBOX/out27.txt" 2>&1 && rc=0 || rc=$?
check "an .agents/hooks.json that merged the gate by hand is accepted" sh -c "test $rc -eq 0 && grep -q mine '$U/.agents/hooks.json'"

# 14. The gate also reads pull request and issue text sent through MCP tools.
M="$SANDBOX/matcher-wrapper"
cp -R "$SANDBOX/fresh" "$M"
CLAUDE_MATCHER='Bash|mcp__.*(pull_request|issue|pending_review)'
CODEX_MATCHER='^Bash$|^mcp__.*(pull_request|issue|pending_review)'
# with_matcher <file> <matcher>: the template's <file> with the gate's matcher set
# to <matcher>, or removed for "".
with_matcher() {
  awk -v m="$2" '/"matcher":/ { if (m != "") print "        \"matcher\": \"" m "\","; next } { print }' "$REPO_ROOT/wrapper-template/$1"
}
check "the templates match an MCP pull request" sh -c "grep -Fq '$CLAUDE_MATCHER' '$M/.claude/settings.json' && grep -Fq '$CODEX_MATCHER' '$M/.codex/hooks.json'"
AGY_MATCHER='run_command|call_mcp_tool|mcp_.*(pull_request|issue|pending_review).*|invoke_subagent'
check "the Antigravity template matches MCP and invoke_subagent calls" grep -Fq "$AGY_MATCHER" "$M/.agents/hooks.json"

# matcher_case <exit code> <description> <file> <matcher>: installs over a <file>
# edited by hand, which holds a recipe's entry with its own matcher first.
matcher_case() {
  with_matcher "$3" "$4" | awk '{ print } /"PreToolUse": \[/ { print "      { \"matcher\": \"Bash|mcp__.*(create_pull_request|add_issue_comment)\", \"hooks\": [{ \"type\": \"command\", \"command\": \"ja-pr-gate.sh\" }] }," }' > "$M/$3"
  cp "$M/$3" "$SANDBOX/own-hooks.json"
  "$INSTALL" --wrapper "$M" >"$SANDBOX/out29.txt" 2>&1 && rc=0 || rc=$?
  check "$2" test "$rc" -eq "$1"
  check "$2: the file is kept" cmp -s "$SANDBOX/own-hooks.json" "$M/$3"
  cp "$REPO_ROOT/wrapper-template/$3" "$M/$3"
}
matcher_case 1 "a hand-edited settings.json whose gate sees only merges fails" .claude/settings.json 'Bash|mcp__.*merge_pull_request'
check "the report names the file, its matcher and the one to set" sh -c "grep 'SKIP: $M/.claude/settings.json' '$SANDBOX/out29.txt' | grep -F '\"Bash|mcp__.*merge_pull_request\"' | grep -Fq '\"$CLAUDE_MATCHER\"'"
matcher_case 1 "a hand-edited hooks.json whose gate sees only merges fails" .codex/hooks.json '^Bash$|^mcp__.*merge_pull_request$'
matcher_case 1 "a gate that sees pull requests but no issue comments fails" .claude/settings.json 'Bash|mcp__.*pull_request'
matcher_case 1 "a gate that sees only some of the tools fails" .claude/settings.json 'Bash|mcp__.*(create_pull_request|add_issue_comment)'
matcher_case 1 "a matcher that names only a server fails" .claude/settings.json 'Bash|mcp__github'
matcher_case 0 "a hand-edited settings.json with the template's matcher passes" .claude/settings.json "$CLAUDE_MATCHER"
matcher_case 0 "a hand-edited hooks.json with the template's matcher passes" .codex/hooks.json "$CODEX_MATCHER"
matcher_case 0 "a gate with no matcher passes" .claude/settings.json ''
matcher_case 1 "a hand-edited .agents/hooks.json whose gate sees only run_command fails" .agents/hooks.json 'run_command'
check "the report names the Antigravity matcher to set" grep -Fq "\"$AGY_MATCHER\"" "$SANDBOX/out29.txt"
matcher_case 1 "an .agents/hooks.json gate that misses call_mcp_tool fails" .agents/hooks.json 'run_command|mcp_.*|invoke_subagent'
matcher_case 1 "an .agents/hooks.json gate that misses eager MCP tools fails" .agents/hooks.json 'run_command|call_mcp_tool|invoke_subagent'
matcher_case 1 "an .agents/hooks.json gate that misses invoke_subagent fails" .agents/hooks.json 'run_command|call_mcp_tool|mcp_.*(pull_request|issue|pending_review).*'
check "the report names invoke_subagent and the Antigravity matcher to set" sh -c "grep 'invoke_subagent Workspace modes' '$SANDBOX/out29.txt' | grep -Fq '\"$AGY_MATCHER\"'"
matcher_case 0 "a hand-edited .agents/hooks.json with the template's matcher passes" .agents/hooks.json "$AGY_MATCHER"
matcher_case 0 "an .agents/hooks.json gate with the documented MCP and invoke_subagent matcher passes" .agents/hooks.json 'run_command|call_mcp_tool|mcp_.*|invoke_subagent'
matcher_case 0 "an .agents/hooks.json gate that names call_mcp_tool and invoke_subagent with \\w passes" .agents/hooks.json 'run_command|call_mcp_tool|invoke_subagent|mcp_\\\\w+'
matcher_case 0 "a gate with the matcher * passes" .claude/settings.json '*'
matcher_case 0 "a gate that lists the MCP tools by name passes" .claude/settings.json 'Bash|mcp__github__create_pull_request|mcp__github__update_pull_request|mcp__github__pull_request_review_write|mcp__github__issue_write|mcp__github__add_issue_comment|mcp__github__add_comment_to_pending_review'
matcher_case 0 "a comma-separated list of the MCP tools passes" .claude/settings.json 'Bash, mcp__github__create_pull_request, mcp__github__update_pull_request, mcp__github__pull_request_review_write, mcp__github__issue_write, mcp__github__add_issue_comment, mcp__github__add_comment_to_pending_review'
matcher_case 0 "a matcher with JavaScript-only syntax passes" .claude/settings.json 'Bash|mcp__[\\\\w-]+__.*(?:pull_request|issue|pending_review)'

# 15. Files install.sh leaves alone never stop it: the rest is linked, the
# playbooks are verified, and one list at the end names every file left alone.
CHECKER="$HOME/.claude/plugins/marketplaces/pstack-claude/plugins/pstack/skills/poteto-mode/scripts/check-playbooks.mjs"
mkdir -p "$(dirname "$CHECKER")"
printf 'console.log("ran checker");\nprocess.exitCode = Number(process.env.CHECKER_RC || 0);\n' > "$CHECKER"

# others_linked <wrapper> <playbook>...: every playbook but the named ones is a
# link, and the named ones still hold what blocked_case wrote.
others_linked() {
  local w="$1" pb name
  shift
  for pb in "$REPO_ROOT"/playbooks/*.md; do
    name="${pb##*/}"
    case " $* " in
      *" $name "*) [[ ! -L "$w/.agents/playbooks/$name" ]] && grep -qx 'my own playbook' "$w/.agents/playbooks/$name" || return 1 ;;
      *) [[ "$(readlink "$w/.agents/playbooks/$name")" == "$pb" ]] || return 1 ;;
    esac
  done
}

# summary_names <output> <path>...: the lines after the checker's name exactly
# these paths as skipped, once each, and the output names no other.
summary_names() {
  local out="$1" p
  shift
  [[ "$(grep -c '^SKIP: ' "$out")" -eq $# ]] || return 1
  for p in "$@"; do
    sed -n '/^ran checker$/,$p' "$out" | grep -Fq "SKIP: $p " || return 1
  done
  tail -n 1 "$out" | grep -q '^FAIL: '
}

# blocked_case <wrapper name> <playbook>...: installs into a new wrapper where
# each <playbook> is already a regular file. Sets B, BLOCKED, OUT and rc.
blocked_case() {
  local name
  B="$SANDBOX/$1"
  OUT="$SANDBOX/out-$1.txt"
  shift
  BLOCKED=()
  mkdir -p "$B/.agents/playbooks"
  printf 'target_repo=app\n' > "$B/.pstack-wrapper"
  git -C "$B" init -q
  for name in "$@"; do
    echo 'my own playbook' > "$B/.agents/playbooks/$name"
    BLOCKED+=("$B/.agents/playbooks/$name")
  done
  "$INSTALL" --wrapper "$B" >"$OUT" 2>&1 && rc=0 || rc=$?
}

blocked_case blocked-one wrapper-pr.md
check "one regular file fails the run" test "$rc" -eq 1
check "one regular file is kept and every other playbook is linked" others_linked "$B" wrapper-pr.md
check "one regular file is listed after the verification" summary_names "$OUT" "${BLOCKED[@]}"

blocked_case blocked-many wrapper-autopilot.md wrapper-pr.md wrapper-shipping.md
check "several regular files fail the run" test "$rc" -eq 1
check "several regular files are kept and every other playbook is linked" others_linked "$B" wrapper-autopilot.md wrapper-pr.md wrapper-shipping.md
check "several regular files are all listed after the verification" summary_names "$OUT" "${BLOCKED[@]}"

echo "# local edit" >> "$B/scripts/guardrail-runner.sh"
"$INSTALL" --wrapper "$B" >"$OUT" 2>&1 && rc=0 || rc=$?
check "a modified shim is in the same list as the regular files" summary_names "$OUT" "$B/scripts/guardrail-runner.sh" "${BLOCKED[@]}"

check "a run that only skipped files names no other error" sh -c "! grep -q 'also failed on the error above' '$OUT'"

CHECKER_RC=3 "$INSTALL" --wrapper "$B" >"$OUT" 2>&1 && rc=0 || rc=$?
check "a failed verification with regular files keeps its exit code" test "$rc" -eq 3
check "a failed verification with regular files is named too" grep -q '^FAIL: .*also failed on the error above' "$OUT"
check "a failed verification still lists every file left alone" summary_names "$OUT" "$B/scripts/guardrail-runner.sh" "${BLOCKED[@]}"

"$INSTALL" --wrapper "$B" --force >"$OUT" 2>&1 && rc=0 || rc=$?
check "regular files with --force exit 0" test "$rc" -eq 0
check "regular files with --force are all replaced by links" others_linked "$B"
check "regular files with --force are backed up" grep -qx 'my own playbook' "$B/.agents/playbooks/wrapper-shipping.md.bak"
check "a run that skips nothing prints no SKIP or FAIL line" sh -c "! grep -Eq '^(SKIP|FAIL): ' '$OUT'"

CHECKER_RC=1 "$INSTALL" --wrapper "$B" >"$OUT" 2>&1 && rc=0 || rc=$?
check "a failed verification with nothing skipped fails the run" test "$rc" -eq 1

# Every other kind of file or setting it leaves alone, at once.
printf '# My notes\n' | tee "$B/AGENTS.md" > "$B/CLAUDE.md"
printf '{}\n' > "$B/.claude/settings.json"
with_matcher .codex/hooks.json '^Bash$' > "$B/.codex/hooks.json"
git -C "$B" config --local core.hooksPath "$SANDBOX/my-hooks"
rm -r "$B/.agents/playbooks"
"$INSTALL" --wrapper "$B" >"$OUT" 2>&1 && rc=0 || rc=$?
check "files and settings only a person can fix fail the run" test "$rc" -eq 1
check "files and settings only a person can fix leave every playbook linked" others_linked "$B"
check "files and settings only a person can fix are all listed" summary_names "$OUT" "$B/AGENTS.md" "$B/CLAUDE.md" "$B/.claude/settings.json" "$B/.codex/hooks.json" "$B"

mkdir -p "$SANDBOX/xdg"
echo mine > "$SANDBOX/xdg/pstack-out-of-tree"
XDG_CONFIG_HOME="$SANDBOX/xdg" "$INSTALL" >"$SANDBOX/out-tool-link.txt" 2>&1 && rc=0 || rc=$?
check "a regular file where the tool link goes fails the install" test "$rc" -eq 1
check "a regular file where the tool link goes is listed" summary_names "$SANDBOX/out-tool-link.txt" "$SANDBOX/xdg/pstack-out-of-tree"
check "a regular file where the tool link goes is kept" grep -qx mine "$SANDBOX/xdg/pstack-out-of-tree"

if [[ "$FAILURES" -gt 0 ]]; then
  for f in "$SANDBOX"/out*.txt; do echo "--- ${f##*/}"; cat "$f"; done
  echo "test-install-wrapper: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-install-wrapper: all cases passed."
