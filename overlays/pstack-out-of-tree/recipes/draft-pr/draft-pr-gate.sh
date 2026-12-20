#!/usr/bin/env bash
# Recipe draft-pr (pstack-out-of-tree recipes/draft-pr/), copied into a wrapper
# as guardrails/hooks/draft-pr-gate.sh. PreToolUse hook for Claude Code, Codex
# and Antigravity: blocks a pull request that would open ready for review,
# because this wrapper's team opens pull requests as drafts.
#   Shell: every `gh ... pr create` in the command needs --draft (or -d).
#   MCP:   a pull-request create tool needs "draft": true.
# Claude Code and Codex send {"tool_name", "tool_input", "cwd"} and take
# hookSpecificOutput.permissionDecision. Antigravity sends
# {"toolCall": {"name", "args"}, "cwd"} (run_command, call_mcp_tool or
# mcp_<server>_<tool>) and takes {"decision"}. The call is read by
# scripts/lib/gh-text.awk of the installed pstack-out-of-tree, so fixes to the
# reader reach this copy.
# Every path exits 0: the decision travels on stdout.

payload="$(cat)"
case "$payload" in
  *'"toolCall"'*) harness="antigravity" ;;
  *) harness="claude-codex" ;;
esac

decide() {
  # decide [<reason>]: denies with <reason>, or allows
  if [[ "$harness" == "antigravity" ]]; then
    if [[ -n "${1:-}" ]]; then
      printf '{"decision":"deny","reason":"BLOCKED: %s"}\n' "$1"
    else
      printf '{"decision":"allow"}\n'
    fi
  elif [[ -n "${1:-}" ]]; then
    printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"BLOCKED: %s"}}\n' "$1"
  fi
  exit 0
}

case "$payload" in
  *gh[!A-Za-z0-9_-]* | *mcp_* | *create_pull_request* | *pull_request_create*) ;;
  *) decide ;;
esac

reader="$(dirname -- "$0")/../../scripts/lib/gh-text.awk"
[[ -f "$reader" ]] || reader="${PSTACK_OUT_OF_TREE_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/pstack-out-of-tree}/scripts/lib/gh-text.awk"
[[ -r "$reader" ]] || decide "draft-pr-gate.sh could not find scripts/lib/gh-text.awk in pstack-out-of-tree. Update pstack-out-of-tree (git -C ~/.config/pstack-out-of-tree pull) and run its scripts/install.sh."

# One printf format: the bytes 0x80 to 0xF4, which scripts/lib/gh-text.awk
# needs to decode \u escapes.
U8="$(printf '\200\201\202\203\204\205\206\207\210\211\212\213\214\215\216\217\220\221\222\223\224\225\226\227\230\231\232\233\234\235\236\237\240\241\242\243'\
'\244\245\246\247\250\251\252\253\254\255\256\257\260\261\262\263\264\265\266\267\270\271\272\273\274\275\276\277\300\301\302\303\304\305\306\307'\
'\310\311\312\313\314\315\316\317\320\321\322\323\324\325\326\327\330\331\332\333\334\335\336\337\340\341\342\343\344\345\346\347\350\351\352\353'\
'\354\355\356\357\360\361\362\363\364')"

verdict="$(printf '%s' "$payload" | LC_ALL=C awk -v harness="$harness" -v U8="$U8" "$(cat "$reader")"'
  { s = s $0 "\n" }
  END {
    read_call(s, harness)
    if (CALL_TOOL != "shell") {
      if (CALL_TOOL ~ /(create_pull_request|pull_request_create)$/ && jtop(CALL_INPUT, "draft") != "true") print "mcp"
      else print "ok"
      exit
    }
    cmd = CALL_CMD
    gsub(/&&|\|\||;|\|/, "\n", cmd)
    nseg = split(cmd, segs, "\n")
    for (x = 1; x <= nseg; x++) {
      ntok = split(segs[x], tk, /[[:space:]]+/)
      gh = 0; create = 0; draft = 0
      for (y = 1; y <= ntok; y++) {
        if (tk[y] ~ /^([^"'\'']*\/)?gh$/ && !gh) gh = y
        if (gh && y > gh && tk[y] == "pr" && tk[y + 1] == "create") create = 1
        if (tk[y] == "--draft" || tk[y] == "-d" || tk[y] == "--draft=true") draft = 1
      }
      if (gh && create && !draft) { print "shell"; exit }
    }
    print "ok"
  }
')"

case "$verdict" in
  shell) reason="This wrapper's team opens pull requests as drafts. Add --draft to gh pr create, and mark it ready later with gh pr ready." ;;
  mcp) reason="This wrapper's team opens pull requests as drafts. Call this pull request tool with draft set to true, or use gh pr create --draft." ;;
  ok) reason="" ;;
  *) reason="draft-pr-gate.sh could not check this call. Update pstack-out-of-tree and copy recipes/draft-pr/draft-pr-gate.sh into this wrapper again." ;;
esac
decide "$reason"
