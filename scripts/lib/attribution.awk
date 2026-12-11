# The attribution lines Claude Code adds to commits and pull requests, and the
# settings that turn them off. scripts/agent-hooks/pre-tool-use puts its own awk
# code after this file's text and runs both under LC_ALL=C.

# Finds the lines of t that are Claude's attribution as a whole, outside fenced
# code, so prose that mentions Claude and other people's trailers do not count.
# Sets SIGN["attribution"] and SIGN["session"] to the first such line or "".
function claude_lines(t,   n, ln, k, l, fence, kind) {
  SIGN["attribution"] = SIGN["session"] = ""; fence = 0
  gsub(/\\n ?/, "\n", t)  # the \n of $'a\nb' and of printf
  n = split(t, ln, "\n")
  for (k = 1; k <= n; k++) {
    l = ln[k]; sub(/[ \t\r]+$/, "", l); ln[k] = l; l = tolower(l)
    if (l ~ /^ *(```|~~~)/) fence = !fence
    if (fence) continue
    kind = ""
    if (l ~ /^co-authored-by:[^<]*<noreply@anthropic\.com>$/) kind = "attribution"
    else if (ln[k] ~ /Generated/ && l ~ /^[^a-z0-9"'`(>]*generated (with|by) (claude code|\[claude code\]\(https:\/\/claude\.(com|ai)\/[^ )]*\))( \([^()]*\))?_?$/) kind = "attribution"
    else if (l ~ /^claude-session:[ \t]*https:\/\/[^ \t]+$/ || l ~ /^https:\/\/claude\.ai\/code\/(session|cse)_[^ \t]+$/) kind = "session"
    if (kind != "" && SIGN[kind] == "") SIGN[kind] = ln[k]
  }
}

# ---- settings.json -----------------------------------------------------------

function json_space() { while (index(" \t\n\r", substr(J, P, 1)) && P <= length(J)) P++ }

# Reads the JSON value at J[P] into V[path], a scalar as written. Objects get
# V[path, key] per member. Sets BAD when the text is not JSON.
function json_value(path,   c, key) {
  json_space()
  c = substr(J, P, 1)
  if (c == "{" || c == "[") {
    V[path] = c; P++; json_space()
    if (substr(J, P, 1) == (c == "{" ? "}" : "]")) { P++; return }
    while (!BAD) {
      key = "[]"
      if (c == "{") {
        json_space()
        if (substr(J, P, 1) != "\"") { BAD = 1; return }
        json_value("key"); key = V["key"]
        json_space()
        if (substr(J, P++, 1) != ":") { BAD = 1; return }
      }
      json_value(path SUBSEP key)
      json_space(); key = substr(J, P++, 1)
      if (key == (c == "{" ? "}" : "]")) return
      if (key != ",") BAD = 1
    }
  } else if (match(substr(J, P), /^("([^"\\]|\\.)*"|true|false|null|-?[0-9][0-9.eE+-]*)/)) {
    V[path] = substr(J, P, RLENGTH); P += RLENGTH
  } else BAD = 1
}

# Which of " commit pr session " the settings.json text turns off, as Claude Code
# reads it: `attribution: false` is all three, and includeCoAuthoredBy counts
# only while attribution sets neither commit nor pr. Claude Code skips a file
# that is not JSON, so that turns nothing off.
function attribution_off(text,   a, commit, pr, old, out) {
  J = text; P = 1; BAD = 0
  json_value("")
  json_space()
  if (BAD || P <= length(J)) return ""
  a = SUBSEP "\"attribution\""
  if (V[a] == "false") return " commit pr session "
  commit = V[a, "\"commit\""]; pr = V[a, "\"pr\""]
  old = (V["", "\"includeCoAuthoredBy\""] == "false" && commit == "" && pr == "")
  out = " "
  if (old || commit == "\"\"") out = out "commit "
  if (old || pr == "\"\"") out = out "pr "
  if (V[a, "\"sessionUrl\""] == "false") out = out "session "
  return out
}
