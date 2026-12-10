#!/usr/bin/env bash
set -euo pipefail

# Tests the hooks under recipes/ with the JSON each harness sends them. They
# read stdin and files under a mktemp -d dir, with an isolated HOME.
#
#   ./dev/test-recipes.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
FAILURES=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP/home"
mkdir -p "$HOME"
unset PSTACK_OUT_OF_TREE_DIR XDG_CONFIG_HOME

expect() {
  # expect <deny|allow> <description> <hook input>, run through $GATE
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
expect_reason() {
  # expect_reason <text in the deny reason> <description> <hook input>, run through $GATE
  local out
  out="$(printf '%s' "$3" | "$GATE" 2>/dev/null)" || true
  case "$out" in
    *"$1"*) echo "ok   - $2" ;;
    *) echo "FAIL - $2 (got '$out')"; FAILURES=$((FAILURES + 1)) ;;
  esac
}
# Claude Code and Codex send the same PreToolUse shape for shell commands.
# shell_input <command> [cwd], agy_input <command> [Cwd]
shell_input() { printf '{"session_id":"s","cwd":"%s","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"%s","description":"d"}}' "${2:-/w}" "$1"; }
agy_input() { printf '{"toolCall":{"name":"run_command","args":{"CommandLine":"%s","Cwd":"%s","WaitMsBeforeAsync":5000}},"stepIdx":3,"workspacePaths":["/w"]}' "$1" "${2:-/w}"; }

GATE="$ROOT/recipes/draft-pr/draft-pr-gate.sh"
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
expect deny "MCP pull_request_create without draft is blocked" '{"tool_name":"mcp__git__pull_request_create","tool_input":{"title":"x"}}'
expect allow "MCP pull_request_create with draft true passes" '{"tool_name":"mcp__git__pull_request_create","tool_input":{"title":"x","draft":true}}'

# Claude Code / Codex: tools that open no pull request pass
expect allow "TaskStop passes" '{"tool_name":"TaskStop","tool_input":{"task_id":"x"}}'
expect allow "Read passes" '{"tool_name":"Read","tool_input":{"file_path":"/w/a.md"}}'
expect allow "MCP list_issues passes" '{"tool_name":"mcp__github__list_issues","tool_input":{"owner":"o","repo":"r"}}'
expect allow "MCP create_pull_request_review passes" '{"tool_name":"mcp__github__create_pull_request_review","tool_input":{"event":"APPROVE"}}'
expect allow "a payload with no tool_name passes" '{"tool_input":{"task_id":"x"}}'

# Antigravity: run_command with CommandLine, decision on stdout
expect deny "Antigravity: gh pr create without --draft is blocked" "$(agy_input 'make verify && gh pr create --fill')"
expect allow "Antigravity: gh pr create --draft passes" "$(agy_input 'gh pr create --draft --fill')"
expect allow "Antigravity: other commands pass" "$(agy_input 'git status')"
out="$(agy_input 'git status' | "$GATE")"
if [[ "$out" == '{"decision":"allow"}' ]]; then echo "ok   - Antigravity: an allowed call prints an explicit allow"; else echo "FAIL - Antigravity: an allowed call prints an explicit allow (got '$out')"; FAILURES=$((FAILURES + 1)); fi

GATE="$ROOT/recipes/ja-pr/ja-pr-gate.sh"
mkdir -p "$TMP/sub"
printf '## Why\nログインに失敗する。\n' >"$TMP/ja.md"
printf '## Why\nThis fixes login.\n' >"$TMP/en.md"
printf '## Why\nサブディレクトリの本文。\n' >"$TMP/sub/body.md"
JA_BODY='## Why\nログインに失敗する。\n\n## What changed\nトークンを更新する。'

# Claude Code / Codex: titles, descriptions and comments in Japanese
expect deny "ja-pr: an English title is blocked" "$(shell_input 'gh pr create --title \"Fix login\" --body \"ログインを直す\"')"
expect deny "ja-pr: a Japanese title with feat(scope): is blocked" "$(shell_input 'gh pr create --title \"feat(auth): ログインを直す\" --body \"本文\"')"
expect deny "ja-pr: a Japanese title with fix: is blocked" "$(shell_input 'gh pr create -t \"fix: ログインを直す\" -b \"本文\"')"
expect deny "ja-pr: an English body is blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body \"Fixes the login bug\"')"
expect deny "ja-pr: English headings with English prose are blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body \"## Why\nThis fixes login.\"')"
expect deny "ja-pr: a body of English headings only is blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body \"## Why\n## Verification\"')"
expect deny "ja-pr: a Japanese heading over English prose is blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body \"## 概要\nThis fixes login.\"')"
expect deny "ja-pr: an English comment after a here-doc body with an apostrophe is blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body \"$(cat <<'"'EOF'"'\n日本語の説明 (it'"'"'s fine)\nEOF\n)\"; gh pr comment 3 -b \"Thanks, this looks good\"')"
expect deny "ja-pr: --fill is blocked" "$(shell_input 'gh pr create --fill')"
expect deny "ja-pr: --body-file with an English file is blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body-file en.md' "$TMP")"
expect deny "ja-pr: --body-file with a missing file is blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body-file missing.md' "$TMP")"
expect deny "ja-pr: --body-file - with no here-doc is blocked" "$(shell_input 'gh pr create --title \"ログインを直す\" --body-file -')"
expect deny "ja-pr: an English gh pr comment is blocked" "$(shell_input 'gh pr comment 3 -b \"Thanks, this looks good\"')"
expect deny "ja-pr: a comment hidden behind \$ is blocked" "$(shell_input 'gh pr comment 3 -b \"$NOTE\"')"
expect deny "ja-pr: an English gh pr review body is blocked" "$(shell_input 'gh pr review 3 --request-changes -b \"Please add a test\"')"
expect deny "ja-pr: gh pr edit with an English title is blocked" "$(shell_input 'gh pr edit 3 --title \"Fix login\"')"
expect deny "ja-pr: gh pr create later in a chain is blocked" "$(shell_input 'git push -u origin HEAD && gh pr create --title \"Fix login\" --body \"本文\"')"
expect deny "ja-pr: a \\u-escaped English title is blocked" "$(shell_input 'gh pr create --title \"\u0046ix login\" --body \"本文\"')"
expect_reason "タイトルに日本語がありません" "ja-pr: an English title gets the no-Japanese reason" "$(shell_input 'gh pr edit 3 --title \"Fix login\"')"
expect_reason "英語の接頭辞" "ja-pr: a prefixed title gets the prefix reason" "$(shell_input 'gh pr edit 3 --title \"FIX(auth)!: ログインを直す\"')"
expect_reason "--body-file の本文を読めませんでした" "ja-pr: a missing --body-file gets the unreadable reason" "$(shell_input 'gh pr create --title \"ログインを直す\" --body-file missing.md' "$TMP")"
expect allow "ja-pr: a Japanese title and body under English headings pass" "$(shell_input "gh pr create --title \\\"ログインを直す\\\" --body \\\"$JA_BODY\\\"")"
expect allow "ja-pr: the Claude Code here-doc body form passes" "$(shell_input 'gh pr create --title \"ログインを直す\" --body \"$(cat <<'"'EOF'"'\n## Why\n日本語の説明 (it'"'"'s fine)\nEOF\n)\"')"
expect allow "ja-pr: --body-file - with a Japanese here-doc passes" "$(shell_input 'gh pr create --title \"ログインを直す\" --body-file - <<'"'EOF'"'\n## Why\n日本語の説明\nEOF')"
expect allow "ja-pr: --body-file resolved through the payload cwd passes" "$(shell_input 'gh pr create --title \"ログインを直す\" --body-file ja.md' "$TMP")"
expect allow "ja-pr: --body-file resolved through cd passes" "$(shell_input 'cd sub && gh pr create --title \"ログインを直す\" -F body.md' "$TMP")"
expect allow "ja-pr: gh pr comment LGTM passes" "$(shell_input 'gh pr comment 3 -b \"LGTM\"')"
expect allow "ja-pr: gh pr comment /retest passes" "$(shell_input 'gh pr comment 3 --body /retest')"
expect allow "ja-pr: a Japanese gh pr comment passes" "$(shell_input 'gh pr comment 3 --body \"確認しました。ありがとうございます\"')"
expect allow "ja-pr: a comment of only fenced code passes" "$(shell_input 'gh pr comment 3 --body-file - <<'"'EOF'"'\n```\nrun the tests again please\n```\nEOF')"
expect allow "ja-pr: gh pr review --approve passes" "$(shell_input 'gh pr review 3 --approve')"
expect allow "ja-pr: gh pr edit --add-label passes" "$(shell_input 'gh pr edit 3 --add-label x')"
expect allow "ja-pr: a \\u-escaped Japanese title passes" "$(shell_input 'gh pr create --title \"\u30ed\u30b0\u30a4\u30f3\u4fee\u6b63\" --body \"\u3042\"')"
expect allow "ja-pr: non-PR commands pass" "$(shell_input 'git status; gh pr view 3; echo \"gh pr create --title x\"')"

# Claude Code / Codex: MCP pull-request and comment tools
expect deny "ja-pr: MCP create with an English title is blocked" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"Fix login","body":"本文"}}'
expect deny "ja-pr: MCP create with a prefixed title is blocked" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"feat: ログインを直す","body":"本文"}}'
expect deny "ja-pr: MCP create with no title is blocked" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"body":"本文"}}'
expect deny "ja-pr: MCP update with an English body is blocked" '{"tool_name":"mcp__github__update_pull_request","tool_input":{"pullNumber":3,"body":"## Why\nThis fixes login."}}'
expect deny "ja-pr: MCP add_issue_comment in English is blocked" '{"tool_name":"mcp__github__add_issue_comment","tool_input":{"issue_number":3,"body":"Thanks, this looks good"}}'
expect deny "ja-pr: MCP \\u-escaped English comment is blocked" '{"tool_name":"mcp__github__add_issue_comment","tool_input":{"body":"\u0054hanks, this looks good"}}'
expect deny "ja-pr: MCP Japanese inside a URL does not count" '{"tool_name":"mcp__github__update_pull_request","tool_input":{"body":"## Why\nhttps://ja.wikipedia.org/wiki/日本"}}'
expect allow "ja-pr: MCP comment of only inline code passes" '{"tool_name":"mcp__github__add_issue_comment","tool_input":{"body":"`run the full test suite`"}}'
expect allow "ja-pr: MCP create with a Japanese title and body passes" '{"tool_name":"mcp__github__create_pull_request","tool_input":{"title":"ログインを直す","body":"## Why\nログインに失敗する。"}}'
expect allow "ja-pr: MCP update without title or body passes" '{"tool_name":"mcp__github__update_pull_request","tool_input":{"pullNumber":3,"state":"closed"}}'
expect allow "ja-pr: MCP \\u-escaped Japanese comment passes" '{"tool_name":"mcp__github__add_issue_comment","tool_input":{"body":"\u3042\u308a\u304c\u3068\u3046"}}'
expect allow "ja-pr: MCP get_me passes" '{"tool_name":"mcp__github__get_me","tool_input":{}}'

# Antigravity: run_command with CommandLine and Cwd
expect deny "ja-pr: Antigravity: an English title is blocked" "$(agy_input 'gh pr create --title \"Fix login\" --body \"本文\"')"
expect deny "ja-pr: Antigravity: --fill is blocked" "$(agy_input 'make verify && gh pr create --fill')"
expect deny "ja-pr: Antigravity: an English comment is blocked" "$(agy_input 'gh pr comment 3 -b \"Thanks, this looks good\"')"
expect allow "ja-pr: Antigravity: a Japanese title and body pass" "$(agy_input "gh pr create --title \\\"ログインを直す\\\" --body \\\"$JA_BODY\\\"")"
expect allow "ja-pr: Antigravity: --body-file resolved through Cwd passes" "$(agy_input 'gh pr create --title \"ログインを直す\" --body-file ja.md' "$TMP")"
expect allow "ja-pr: Antigravity: other tools pass" '{"toolCall":{"name":"view_file","args":{"AbsolutePath":"/w/a.md"}}}'
# The check examples in the READMEs, read from the files, give what their comments say.
for readme in "$ROOT/recipes/ja-pr/README.md" "$ROOT/recipes/ja-pr/README.ja.md"; do
  n=0
  while IFS= read -r line; do
    note="${line#*| \$g   # }"
    case "$note" in *deny*) want="deny" ;; *) want="allow" ;; esac
    expect "$want" "ja-pr: ${readme##*/} example: $note" "$(eval "${line%%| \$g   #*}")"
    n=$((n + 1))
  done < <(grep '| \$g   # ' "$readme")
  if [[ "$n" -eq 0 ]]; then echo "FAIL - ja-pr: ${readme##*/} has no check examples"; FAILURES=$((FAILURES + 1)); fi
done
out="$(agy_input 'gh pr view 3' | "$GATE")"
if [[ "$out" == '{"decision":"allow"}' ]]; then echo "ok   - ja-pr: Antigravity: an allowed call prints an explicit allow"; else echo "FAIL - ja-pr: Antigravity: an allowed call prints an explicit allow (got '$out')"; FAILURES=$((FAILURES + 1)); fi

# A copy in a wrapper reads commands with the installed pstack-out-of-tree.
GATE="$TMP/wrapper/guardrails/hooks/ja-pr-gate.sh"
mkdir -p "${GATE%/*}" "$TMP/old-install/scripts/lib"
cp "$ROOT/recipes/ja-pr/ja-pr-gate.sh" "$GATE"
EN_PR="$(shell_input 'gh pr create --title \"Fix login\" --body \"本文\"')"
JA_PR="$(shell_input 'gh pr create --title \"ログインを直す\" --body \"本文\"')"
expect_reason "gh-text.awk" "ja-pr: a copy without pstack-out-of-tree blocks and names the missing file" "$JA_PR"
expect deny "ja-pr: Antigravity: a copy without pstack-out-of-tree blocks" "$(agy_input 'gh pr view 3')"
expect allow "ja-pr: a copy without pstack-out-of-tree still passes commands without gh" "$(shell_input 'git status')"
: >"$TMP/old-install/scripts/lib/gh-text.awk"
export PSTACK_OUT_OF_TREE_DIR="$TMP/old-install"
expect_reason "判定できませんでした" "ja-pr: a copy that does not match pstack-out-of-tree blocks" "$JA_PR"
export PSTACK_OUT_OF_TREE_DIR="$ROOT"
expect_reason "タイトルに日本語がありません" "ja-pr: a copy finds pstack-out-of-tree through PSTACK_OUT_OF_TREE_DIR" "$EN_PR"
expect allow "ja-pr: a copy passes a Japanese pull request" "$JA_PR"
unset PSTACK_OUT_OF_TREE_DIR
mkdir -p "$HOME/.config"
ln -s "$ROOT" "$HOME/.config/pstack-out-of-tree"
expect_reason "タイトルに日本語がありません" "ja-pr: a copy finds pstack-out-of-tree under ~/.config" "$EN_PR"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-recipes: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-recipes: all cases passed."
