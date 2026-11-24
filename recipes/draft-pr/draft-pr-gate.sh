#!/usr/bin/env bash
# Recipe draft-pr (pstack-out-of-tree recipes/draft-pr/), copied into a wrapper
# as guardrails/hooks/draft-pr-gate.sh. Claude Code PreToolUse hook: blocks a
# pull request that would open ready for review, because this wrapper's team
# opens pull requests as drafts.
#   Bash:  every `gh ... pr create` in the command needs --draft (or -d).
#   MCP:   a pull-request create tool needs "draft": true.
# Exit 2 blocks the tool call and shows stderr to the agent.

verdict="$(awk '
  { s = s $0 "\n" }
  END {
    tool = ""
    if (match(s, /"tool_name"[[:space:]]*:[[:space:]]*"[^"]*"/)) {
      tool = substr(s, RSTART, RLENGTH)
      sub(/^"tool_name"[[:space:]]*:[[:space:]]*"/, "", tool)
      sub(/"$/, "", tool)
    }
    if (tool != "Bash") {
      if (s ~ /"draft"[[:space:]]*:[[:space:]]*true/) print "ok"; else print "mcp"
      exit
    }
    i = index(s, "\"command\"")
    if (i == 0) { print "ok"; exit }
    rest = substr(s, i + 9)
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
      if (gh && create && !draft) { print "bash"; exit }
    }
    print "ok"
  }
')"

case "$verdict" in
  bash)
    echo "BLOCKED: this wrapper's team opens pull requests as drafts. Add --draft to gh pr create, and mark it ready later with gh pr ready." >&2
    exit 2 ;;
  mcp)
    echo "BLOCKED: this wrapper's team opens pull requests as drafts. Call this pull request tool with \"draft\": true, or use gh pr create --draft." >&2
    exit 2 ;;
esac
exit 0
