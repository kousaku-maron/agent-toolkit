#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for scripts/opencode/pre-tool-use.mjs, the OpenCode 2
# plugin that wrapper-template/.opencode/plugins/pstack-out-of-tree.js loads.
# Feeds its execute.before hook the events OpenCode 2.5.1 sends (shell, an MCP
# tool called directly, and one that Code Mode's execute calls), inside a
# wrapper made by init-wrapper.sh under mktemp -d with an isolated HOME.
#
#   ./overlays/pstack-out-of-tree/tests/test-opencode-plugin.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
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
W="$(CDPATH='' cd -- "$W" && pwd -P)"
GH=github.com
git -C "$W/app" remote set-url origin "git@$GH:o/team.git"

FAILURES=0
pass() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; FAILURES=$((FAILURES + 1)); }

# hook <plugin module> <directory> <event JSON>: runs the plugin's execute.before
# hook as OpenCode does and prints "allow" or "deny: <message>".
cat > "$SANDBOX/drive.mjs" <<'JS'
import { pathToFileURL } from "node:url";
const [module, directory, event] = process.argv.slice(2);
const plugin = (await import(pathToFileURL(module).href)).default;
let hook;
await plugin.setup({ location: { directory }, tool: { hook: async (name, fn) => { if (name === "execute.before") hook = fn; } } });
try {
  await hook(JSON.parse(event));
  console.log("allow");
} catch (error) {
  console.log(`deny: ${error.message}`);
}
JS
hook() { node "$SANDBOX/drive.mjs" "$@"; }
PLUGIN="$REPO_ROOT/scripts/opencode/pre-tool-use.mjs"

# expect <want: allow|deny> <description> <event JSON> [<directory>] [<plugin>]
expect() {
  local got
  got="$(hook "${5:-$PLUGIN}" "${4:-$W}" "$3")"
  case "$1:$got" in
    allow:allow | deny:deny:*) pass "$2" ;;
    *) fail "$2 (got '$got', want $1)" ;;
  esac
}
shell() { printf '{"tool":"shell","info":{"name":"shell","options":{"codemode":false}},"codemode":false,"sessionID":"s","agent":"build","id":"call_1","input":{"command":"%s"%s}}' "$1" "${2:+,\"workdir\":\"$2\"}"; }
mcp() { printf '{"tool":"%s_%s","info":{"name":"%s","options":{"namespace":"%s","codemode":%s}},"codemode":%s,"sessionID":"s","agent":"build","id":"call_2","input":%s}' "$1" "$2" "$2" "$1" "$3" "$3" "$4"; }
BAD='Checked with guardrail-runner'

expect deny "shell: gh pr view at the wrapper root is denied" "$(shell 'gh pr view' "$W")"
expect allow "shell: gh pr view in the team repo passes" "$(shell 'gh pr view' "$W/app")"
expect allow "shell: a relative workdir resolves against the session directory" "$(shell 'gh pr view' app)"
expect allow "shell: no workdir runs in the session directory" "$(shell 'gh pr view')" "$W/app"
expect allow "shell: git status passes" "$(shell 'git status' "$W")"
expect deny "shell: gh pr merge is denied, since OpenCode cannot ask" "$(shell 'gh pr merge 3' "$W/app")"
got="$(hook "$PLUGIN" "$W" "$(shell 'gh pr merge 3' "$W/app")")"
case "$got" in *'needs a human: OpenCode hooks cannot ask'*) pass "shell: the deny tells the agent to hand the merge to a human" ;; *) fail "shell: the deny tells the agent to hand the merge to a human (got '$got')" ;; esac
expect deny "shell: a pull request body that names the runner is denied" "$(shell "gh pr create --title x --body '$BAD'" "$W/app")"
expect deny "MCP: a merge tool is denied" "$(mcp github merge_pull_request false '{"owner":"o","repo":"team","pullNumber":3}')"
expect deny "MCP: a pull request body for the team that names the runner is denied" "$(mcp github create_pull_request false '{"owner":"o","repo":"team","title":"x","body":"'"$BAD"'"}')"
expect deny "MCP: the same call from Code Mode's execute is denied" "$(mcp github create_pull_request true '{"owner":"o","repo":"team","title":"x","body":"'"$BAD"'"}')"
expect allow "MCP: a clean pull request passes" "$(mcp github create_pull_request true '{"owner":"o","repo":"team","title":"x","body":"Tests pass"}')"
expect allow "MCP: a read passes" "$(mcp github pull_request_read false '{"owner":"o","repo":"team","pullNumber":3}')"
expect allow "MCP: another server's tool passes" "$(mcp context7 resolve_library_id true '{"libraryName":"react"}')"
expect allow "Code Mode's execute itself is not judged" '{"tool":"execute","info":{"name":"execute"},"codemode":false,"input":{"code":"return await tools.github.merge_pull_request({pullNumber:3})"}}'
expect allow "read passes" '{"tool":"read","info":{"name":"read","options":{"codemode":false}},"input":{"path":"README.md"}}'

# The wrapper's loader: it loads the plugin from PSTACK_OUT_OF_TREE_DIR, and
# blocks shell commands and MCP tools when it cannot.
cp "$W/.opencode/plugins/pstack-out-of-tree.js" "$SANDBOX/loader.mjs"
expect deny "loader: the plugin it loads denies a merge" "$(shell 'gh pr merge 3' "$W/app")" "$W" "$SANDBOX/loader.mjs"
expect allow "loader: the plugin it loads passes git status" "$(shell 'git status' "$W")" "$W" "$SANDBOX/loader.mjs"
PSTACK_OUT_OF_TREE_DIR="$SANDBOX/missing" expect deny "loader: without pstack-out-of-tree a shell command is blocked" "$(shell 'git status' "$W")" "$W" "$SANDBOX/loader.mjs"
got="$(PSTACK_OUT_OF_TREE_DIR="$SANDBOX/missing" hook "$SANDBOX/loader.mjs" "$W" "$(shell 'git status' "$W")")"
case "$got" in *'gate did not run'*'reinstall pstack-out-of-tree'*) pass "loader: the block says to reinstall" ;; *) fail "loader: the block says to reinstall (got '$got')" ;; esac
PSTACK_OUT_OF_TREE_DIR="$SANDBOX/missing" expect deny "loader: without pstack-out-of-tree an MCP tool is blocked" "$(mcp github pull_request_read false '{}')" "$W" "$SANDBOX/loader.mjs"
PSTACK_OUT_OF_TREE_DIR="$SANDBOX/missing" expect allow "loader: without pstack-out-of-tree read still passes" '{"tool":"read","info":{"name":"read"},"input":{"path":"a"}}' "$W" "$SANDBOX/loader.mjs"

# A gate that fails to run blocks instead of passing.
mkdir -p "$SANDBOX/broken/scripts/opencode" "$SANDBOX/broken/scripts/agent-hooks"
cp "$PLUGIN" "$SANDBOX/broken/scripts/opencode/"
printf '#!/bin/sh\necho oops >&2\nexit 3\n' > "$SANDBOX/broken/scripts/agent-hooks/pre-tool-use"
chmod +x "$SANDBOX/broken/scripts/agent-hooks/pre-tool-use"
expect deny "a gate that exits non-zero blocks" "$(shell 'git status' "$W")" "$W" "$SANDBOX/broken/scripts/opencode/pre-tool-use.mjs"
printf '#!/bin/sh\nsleep 5\n' > "$SANDBOX/broken/scripts/agent-hooks/pre-tool-use"
got="$(PSTACK_OUT_OF_TREE_GATE_TIMEOUT_MS=300 hook "$SANDBOX/broken/scripts/opencode/pre-tool-use.mjs" "$W" "$(shell 'git status' "$W")")"
case "$got" in deny:*'timed out'*) pass "a gate that does not finish in time blocks" ;; *) fail "a gate that does not finish in time blocks (got '$got')" ;; esac

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-opencode-plugin: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-opencode-plugin: all cases passed."
