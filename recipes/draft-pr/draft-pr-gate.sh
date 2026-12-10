#!/usr/bin/env bash
# Recipe draft-pr (pstack-out-of-tree recipes/draft-pr/), copied into a wrapper
# as guardrails/hooks/draft-pr-gate.sh. PreToolUse hook for Claude Code, Codex
# and Antigravity: blocks a pull request that would open ready for review,
# because this wrapper's team opens pull requests as drafts.
#   Shell: every `gh ... pr create` in the command needs --draft (or -d).
#   MCP:   a pull-request create tool needs "draft": true.
# Claude Code and Codex send {"tool_name", "tool_input": {"command"}} and take
# hookSpecificOutput.permissionDecision. Antigravity sends
# {"toolCall": {"name", "args": {"CommandLine"}}} and takes {"decision"}.
# Every path exits 0: the decision travels on stdout.

payload="$(cat)"
case "$payload" in
  *'"toolCall"'*) harness="antigravity" ;;
  *) harness="claude-codex" ;;
esac

verdict="$(printf '%s' "$payload" | awk -v harness="$harness" '
  { s = s $0 "\n" }
  END {
    key = "command"
    if (harness == "antigravity") {
      key = "CommandLine"
    } else {
      tool = ""
      if (match(s, /"tool_name"[[:space:]]*:[[:space:]]*"[^"]*"/)) {
        tool = substr(s, RSTART, RLENGTH)
        sub(/^"tool_name"[[:space:]]*:[[:space:]]*"/, "", tool)
        sub(/"$/, "", tool)
      }
      if (tool != "Bash") {
        if (tool ~ /(create_pull_request|pull_request_create)$/ && s !~ /"draft"[[:space:]]*:[[:space:]]*true/) print "mcp"; else print "ok"
        exit
      }
    }
    i = index(s, "\"" key "\"")
    if (i == 0) { print "ok"; exit }
    rest = substr(s, i + length(key) + 2)
    j = index(rest, "\"")
    cmd = ""
    k = j + 1
    while (k <= length(rest)) {
      c = substr(rest, k, 1)
      if (c == "\\") {
        n = substr(rest, k + 1, 1)
        if (n == "n") cmd = cmd "\n"; else if (n == "t") cmd = cmd " "; else cmd = cmd n
        k += 2
        continue
      }
      if (c == "\"") break
      cmd = cmd c
      k++
    }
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
  *) reason="" ;;
esac

if [[ "$harness" == "antigravity" ]]; then
  if [[ -n "$reason" ]]; then
    printf '{"decision":"deny","reason":"BLOCKED: %s"}\n' "$reason"
  else
    printf '{"decision":"allow"}\n'
  fi
elif [[ -n "$reason" ]]; then
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"BLOCKED: %s"}}\n' "$reason"
fi
exit 0
