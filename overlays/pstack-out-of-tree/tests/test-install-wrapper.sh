#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for `scripts/install.sh --wrapper`: rerunning it must
# bring an existing wrapper's shims up to date. Runs under mktemp -d with an
# isolated HOME, so it never touches the developer's real configuration.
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

# A wrapper created before guardrail-runner was renamed to guardrail-runner.sh
# and cleanliness-gate.sh was merged into it.
make_old_wrapper() {
  local w="$1"
  mkdir -p "$w/scripts" "$w/guardrails"
  printf 'target_repo=app\n' > "$w/.pstack-wrapper"
  cat > "$w/scripts/cleanliness-gate.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
ROOT="${PSTACK_OUT_OF_TREE_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/pstack-out-of-tree}"
if [[ ! -x "$ROOT/scripts/cleanliness-gate.sh" ]]; then
  echo "ERROR: pstack-out-of-tree not installed at $ROOT (run scripts/install.sh in pstack-out-of-tree)." >&2
  exit 2
fi
exec "$ROOT/scripts/cleanliness-gate.sh" "$@"
EOF
  cat > "$w/scripts/guardrail-runner" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
ROOT="${PSTACK_OUT_OF_TREE_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/pstack-out-of-tree}"
if [[ ! -x "$ROOT/scripts/guardrail-runner" ]]; then
  echo "ERROR: pstack-out-of-tree not installed at $ROOT (run scripts/install.sh in pstack-out-of-tree)." >&2
  exit 2
fi
exec "$ROOT/scripts/guardrail-runner" "$@"
EOF
  chmod +x "$w/scripts/"*
  printf '5. Run `./scripts/guardrail-runner` and `./scripts/cleanliness-gate.sh`.\n' > "$w/AGENTS.md"
  printf 'exceptions: []\n' > "$w/guardrails/exceptions.yaml"
  git init -q "$SANDBOX/team"
  echo "app" > "$SANDBOX/team/app.ts"
  git -C "$SANDBOX/team" add -A
  git -C "$SANDBOX/team" commit -qm init
  git clone -q "$SANDBOX/team" "$w/app"
  rm -rf "$SANDBOX/team"
}

W="$SANDBOX/wrapper"
make_old_wrapper "$W"
git -C "$W" init -q
git -C "$W" commit -q --allow-empty -m init

# 1. Rerun on an old wrapper: shims, hooks and playbooks update; its pre-managed
#    AGENTS.md is reported and left alone until --force.
cp "$W/AGENTS.md" "$SANDBOX/legacy-agents.md"
"$INSTALL" --wrapper "$W" >"$SANDBOX/out1.txt" 2>&1 && rc=0 || rc=$?
check "rerun on an old wrapper exits 1 for its legacy AGENTS.md" test "$rc" -ne 0
check "legacy AGENTS.md is reported with the --force migration" grep -q 'predates the managed block' "$SANDBOX/out1.txt"
check "legacy AGENTS.md is untouched without --force" cmp -s "$SANDBOX/legacy-agents.md" "$W/AGENTS.md"
check "new shim scripts/guardrail-runner.sh is installed" cmp -s "$REPO_ROOT/wrapper-template/scripts/guardrail-runner.sh" "$W/scripts/guardrail-runner.sh"
check "new shim is executable" test -x "$W/scripts/guardrail-runner.sh"
check "old shim scripts/guardrail-runner is removed" test ! -e "$W/scripts/guardrail-runner"
check "old shim scripts/cleanliness-gate.sh is removed" test ! -e "$W/scripts/cleanliness-gate.sh"
check "stale guardrail-runner reference is reported" grep -q 'scripts/guardrail-runner is replaced by scripts/guardrail-runner.sh' "$SANDBOX/out1.txt"
check "stale cleanliness-gate.sh reference is reported" grep -q 'scripts/cleanliness-gate.sh is replaced by scripts/guardrail-runner.sh' "$SANDBOX/out1.txt"
check "stale reference names the AGENTS.md line" grep -q 'AGENTS.md:1:' "$SANDBOX/out1.txt"
check "playbooks are linked" test -L "$W/.agents/playbooks/wrapper-pr.md"

# 1b. --force migrates the legacy AGENTS.md.
"$INSTALL" --wrapper "$W" --force >"$SANDBOX/out1b.txt" 2>&1 && rc=0 || rc=$?
check "legacy AGENTS.md migration with --force exits 0" test "$rc" -eq 0
check "migrated AGENTS.md starts with the managed block" sh -c "head -1 '$W/AGENTS.md' | grep -q '^<!-- pstack-out-of-tree:begin cksum=[0-9]'"
check "managed block names the target repo" grep -q 'product repository is `./app/`' "$W/AGENTS.md"
check "no template placeholder is left" sh -c "! grep -q __TARGET_REPO__ '$W/AGENTS.md'"
check "old text is kept under Legacy Notes" sh -c "grep -q '^## Legacy Notes' '$W/AGENTS.md' && grep -q 'scripts/cleanliness-gate.sh' '$W/AGENTS.md'"
check "old AGENTS.md is backed up" cmp -s "$SANDBOX/legacy-agents.md" "$W/AGENTS.md.bak"
rm -f "$W/AGENTS.md.bak"

# 2. The renamed shim reaches the engine.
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

# 5. A non-shim file at the old name is left alone.
printf '#!/usr/bin/env bash\necho custom\n' > "$W/scripts/guardrail-runner"
"$INSTALL" --wrapper "$W" >"$SANDBOX/out6.txt" 2>&1 && rc=0 || rc=$?
check "custom file at the old name is kept" grep -q 'echo custom' "$W/scripts/guardrail-runner"
check "custom file at the old name is reported" grep -q 'is not a pstack-out-of-tree shim' "$SANDBOX/out6.txt"

# 6. Git hooks: the wrapper repository cannot host worktrees, the team repo can.
rm -f "$W/scripts/guardrail-runner"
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

# 7b. Links to a place this folder used to be, the checkout root and then
# pstack-out-of-tree/ in it, are repaired without --force.
CHECKOUT="${REPO_ROOT%/overlays/pstack-out-of-tree}"
mkdir -p "$HOME/.config" "$HOME/.agents/playbooks"
n=0
for OLD_ROOT in "$CHECKOUT" "$CHECKOUT/pstack-out-of-tree"; do
  n=$((n + 1))
  at="the checkout root"; [[ "$OLD_ROOT" == "$CHECKOUT" ]] || at="pstack-out-of-tree/ in the checkout"
  ln -sfn "$OLD_ROOT" "$HOME/.config/pstack-out-of-tree"
  ln -sfn "$OLD_ROOT/playbooks/wrapper-pr.md" "$HOME/.agents/playbooks/wrapper-pr.md"
  "$INSTALL" >"$SANDBOX/out12b-$n.txt" 2>&1 && rc=0 || rc=$?
  check "install.sh repairs a link to $at" test "$rc" -eq 0 -a "$(readlink "$HOME/.config/pstack-out-of-tree")" = "$REPO_ROOT"
  check "install.sh names the step for wrappers that link to $at too" grep -q 'install.sh --wrapper <wrapper-dir>' "$SANDBOX/out12b-$n.txt"
  check "install.sh removes an old global playbook link to $at" test ! -L "$HOME/.agents/playbooks/wrapper-pr.md"
  "$INSTALL" >"$SANDBOX/out12c-$n.txt" 2>&1 && rc=0 || rc=$?
  check "a second install.sh after $at changes nothing and gives no note" sh -c "test $rc -eq 0 && ! grep -q 'moved to' '$SANDBOX/out12c-$n.txt'"
  git -C "$W" config --local core.hooksPath "$OLD_ROOT/scripts/git-hooks"
  ln -sfn "$OLD_ROOT/playbooks/wrapper-pr.md" "$W/.agents/playbooks/wrapper-pr.md"
  "$INSTALL" --wrapper "$W" >"$SANDBOX/out12d-$n.txt" 2>&1 && rc=0 || rc=$?
  check "--wrapper repairs a core.hooksPath in $at" test "$rc" -eq 0 -a "$(git -C "$W" config --local --get core.hooksPath)" = "$REPO_ROOT/scripts/git-hooks"
  check "--wrapper repairs a playbook link to $at" test -f "$W/.agents/playbooks/wrapper-pr.md"
done

# 7c. install.sh run through ~/.config/pstack-out-of-tree gives the same result
# as run from the checkout.
TOOL_LINK="$HOME/.config/pstack-out-of-tree"
# runs_through <root> <description>: <root> is the framework folder, reached
# through TOOL_LINK.
runs_through() {
  ln -s "$REPO_ROOT/playbooks/wrapper-pr.md" "$HOME/.agents/playbooks/wrapper-pr.md"
  "$1/scripts/install.sh" >>"$SANDBOX/out12e.txt" 2>&1 && rc=0 || rc=$?
  check "$2 exits 0" test "$rc" -eq 0
  check "$2 leaves the link on the checkout" test "$(readlink "$TOOL_LINK")" = "$REPO_ROOT"
  check "$2 leaves the wrapper hook reachable" test -x "$TOOL_LINK/scripts/agent-hooks/pre-tool-use"
  check "$2 removes an old global playbook link" test ! -L "$HOME/.agents/playbooks/wrapper-pr.md"
  rm -f "$HOME/.agents/playbooks/wrapper-pr.md"
}
runs_through "$TOOL_LINK" "install.sh through its own link"
ln -sfn "$CHECKOUT" "$TOOL_LINK"
runs_through "$TOOL_LINK/overlays/pstack-out-of-tree" "install.sh through a link to the checkout root"

# A wrapper set up through the link keeps going through it, so moving the
# checkout takes one install.sh, not one per wrapper.
ln -sfn "$REPO_ROOT" "$TOOL_LINK"
"$TOOL_LINK/scripts/init-wrapper.sh" "$SANDBOX/linked" app >"$SANDBOX/out12f.txt" 2>&1 && rc=0 || rc=$?
check "init-wrapper.sh through the link exits 0" test "$rc" -eq 0
"$TOOL_LINK/scripts/install.sh" --wrapper "$SANDBOX/linked" >"$SANDBOX/out12g.txt" 2>&1 && rc=0 || rc=$?
check "install.sh --wrapper through the link exits 0" test "$rc" -eq 0
check "core.hooksPath goes through the link" test "$(git -C "$SANDBOX/linked" config --local --get core.hooksPath)" = "$TOOL_LINK/scripts/git-hooks"
check "wrapper playbooks go through the link" test "$(readlink "$SANDBOX/linked/.agents/playbooks/wrapper-pr.md")" = "$TOOL_LINK/playbooks/wrapper-pr.md"

# 8. The managed AGENTS.md block follows the template; Project Notes stay yours.
git -C "$W" config --local core.hooksPath "$REPO_ROOT/scripts/git-hooks"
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

# 10. CLAUDE.md must import @AGENTS.md: Claude Code reads only CLAUDE.md.
check "a missing CLAUDE.md is created as the @AGENTS.md bridge" grep -qx '@AGENTS.md' "$W/CLAUDE.md"
C="$SANDBOX/claude-wrapper"
cp -R "$SANDBOX/fresh" "$C"
printf '# Wrapper Repository Rules\n\n@.claude/pstack-models.md\n\n1. Run `./scripts/guardrail-runner` before a PR.\n' > "$C/CLAUDE.md"
"$INSTALL" --wrapper "$C" >"$SANDBOX/out18.txt" 2>&1 && rc=0 || rc=$?
check "a CLAUDE.md without @AGENTS.md fails without --force" test "$rc" -ne 0
check "a CLAUDE.md without @AGENTS.md is reported" grep -q 'does not import @AGENTS.md' "$SANDBOX/out18.txt"
check "a CLAUDE.md without @AGENTS.md is kept without --force" grep -q 'Wrapper Repository Rules' "$C/CLAUDE.md"
"$INSTALL" --wrapper "$C" --force >"$SANDBOX/out19.txt" 2>&1 && rc=0 || rc=$?
check "--force migrates CLAUDE.md" test "$rc" -eq 0
check "the migrated CLAUDE.md starts with @AGENTS.md" sh -c "head -1 '$C/CLAUDE.md' | grep -qx '@AGENTS.md'"
check "the migrated CLAUDE.md keeps its other @ imports" grep -qx '@.claude/pstack-models.md' "$C/CLAUDE.md"
check "the migrated CLAUDE.md drops its old rules" sh -c "! grep -q 'Wrapper Repository Rules' '$C/CLAUDE.md'"
check "the old CLAUDE.md rules move to Legacy Notes in AGENTS.md" sh -c "grep -q '## Legacy Notes (from CLAUDE.md)' '$C/AGENTS.md' && grep -q 'Run .*guardrail-runner. before a PR' '$C/AGENTS.md'"
check "the old CLAUDE.md is backed up" grep -q 'Wrapper Repository Rules' "$C/CLAUDE.md.bak"
check "rerun after the CLAUDE.md migration changes nothing" rerun_changes_nothing "$C"
rm "$C/CLAUDE.md" && ln -s AGENTS.md "$C/CLAUDE.md"
"$INSTALL" --wrapper "$C" >"$SANDBOX/out21.txt" 2>&1 && rc=0 || rc=$?
check "a CLAUDE.md symlink to AGENTS.md is accepted" sh -c "test $rc -eq 0 && test -L '$C/CLAUDE.md'"

# 11. Rules live in the AGENTS.md rule table, which every harness loads.
check "a new wrapper has the rule table in Project Notes" grep -q '^### Rules this wrapper added' "$SANDBOX/fresh/AGENTS.md"

# 12. Agent worktree isolation: Claude Code runs `git worktree add` with git
#     hooks disabled, so the wrapper registers a WorktreeCreate hook.
hook_command() { sed -n 's/^ *"command": "\(.*worktree-create.*\)",\{0,1\}$/\1/p' "$1/.claude/settings.json" | sed 's/\\"/"/g'; }
check "a new wrapper registers the WorktreeCreate hook" grep -q '"WorktreeCreate"' "$SANDBOX/fresh/.claude/settings.json"
check "rerun on an old wrapper creates .claude/settings.json" cmp -s "$REPO_ROOT/wrapper-template/.claude/settings.json" "$W/.claude/settings.json"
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
  check "rerun on an old wrapper creates $f" cmp -s "$REPO_ROOT/wrapper-template/$f" "$W/$f"
  check "$f registers the pre-tool-use gate" grep -Eq 'scripts/(agent-hooks/pre-tool-use|opencode/pre-tool-use.mjs)' "$SANDBOX/fresh/$f"
done
U="$SANDBOX/upgrade-wrapper"
cp -R "$SANDBOX/fresh" "$U"
cat > "$U/.claude/settings.json" <<'EOF'
{
  "hooks": {
    "WorktreeCreate": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "\"${PSTACK_OUT_OF_TREE_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/pstack-out-of-tree}/scripts/claude-hooks/worktree-create\""
          }
        ]
      }
    ]
  }
}
EOF
rm "$U/.codex/hooks.json"
"$INSTALL" --wrapper "$U" >"$SANDBOX/out25.txt" 2>&1 && rc=0 || rc=$?
check "rerun on a wrapper with the previous settings.json template exits 0" test "$rc" -eq 0
check "the previous settings.json template is updated in place" cmp -s "$REPO_ROOT/wrapper-template/.claude/settings.json" "$U/.claude/settings.json"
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
with_matcher .claude/settings.json 'Bash|mcp__.*merge_pull_request' > "$M/.claude/settings.json"
with_matcher .codex/hooks.json '^Bash$|^mcp__.*merge_pull_request$' > "$M/.codex/hooks.json"
"$INSTALL" --wrapper "$M" >"$SANDBOX/out28.txt" 2>&1 && rc=0 || rc=$?
check "rerun on a wrapper with the merge-only templates exits 0" test "$rc" -eq 0
for f in .claude/settings.json .codex/hooks.json; do
  check "the merge-only $f template is updated in place" cmp -s "$REPO_ROOT/wrapper-template/$f" "$M/$f"
done
check "the templates match an MCP pull request" sh -c "grep -Fq '$CLAUDE_MATCHER' '$M/.claude/settings.json' && grep -Fq '$CODEX_MATCHER' '$M/.codex/hooks.json'"
AGY_MATCHER='run_command|call_mcp_tool|mcp_.*(pull_request|issue|pending_review).*'
with_matcher .agents/hooks.json 'run_command' > "$M/.agents/hooks.json"
"$INSTALL" --wrapper "$M" >"$SANDBOX/out28b.txt" 2>&1 && rc=0 || rc=$?
check "rerun on a wrapper with the shell-only Antigravity template exits 0" test "$rc" -eq 0
check "the shell-only .agents/hooks.json template is updated in place" cmp -s "$REPO_ROOT/wrapper-template/.agents/hooks.json" "$M/.agents/hooks.json"
check "the Antigravity template matches MCP calls" grep -Fq "$AGY_MATCHER" "$M/.agents/hooks.json"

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
matcher_case 1 "an .agents/hooks.json gate that misses call_mcp_tool fails" .agents/hooks.json 'run_command|mcp_.*'
matcher_case 1 "an .agents/hooks.json gate that misses eager MCP tools fails" .agents/hooks.json 'run_command|call_mcp_tool'
matcher_case 0 "a hand-edited .agents/hooks.json with the template's matcher passes" .agents/hooks.json "$AGY_MATCHER"
matcher_case 0 "an .agents/hooks.json gate with the documented MCP matcher passes" .agents/hooks.json 'run_command|call_mcp_tool|mcp_.*'
matcher_case 0 "an .agents/hooks.json gate that names call_mcp_tool with \\w passes" .agents/hooks.json 'run_command|call_mcp_tool|mcp_\\\\w+'
matcher_case 0 "a gate with the matcher * passes" .claude/settings.json '*'
matcher_case 0 "a gate that lists the MCP tools by name passes" .claude/settings.json 'Bash|mcp__github__create_pull_request|mcp__github__update_pull_request|mcp__github__pull_request_review_write|mcp__github__issue_write|mcp__github__add_issue_comment|mcp__github__add_comment_to_pending_review'
matcher_case 0 "a comma-separated list of the MCP tools passes" .claude/settings.json 'Bash, mcp__github__create_pull_request, mcp__github__update_pull_request, mcp__github__pull_request_review_write, mcp__github__issue_write, mcp__github__add_issue_comment, mcp__github__add_comment_to_pending_review'
matcher_case 0 "a matcher with JavaScript-only syntax passes" .claude/settings.json 'Bash|mcp__[\\\\w-]+__.*(?:pull_request|issue|pending_review)'

if [[ "$FAILURES" -gt 0 ]]; then
  for f in "$SANDBOX"/out*.txt; do echo "--- ${f##*/}"; cat "$f"; done
  echo "test-install-wrapper: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-install-wrapper: all cases passed."
