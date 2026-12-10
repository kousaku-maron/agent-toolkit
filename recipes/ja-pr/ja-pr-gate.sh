#!/usr/bin/env bash
# Recipe ja-pr (pstack-out-of-tree recipes/ja-pr/), copied into a wrapper as
# guardrails/hooks/ja-pr-gate.sh. PreToolUse hook for Claude Code, Codex and
# Antigravity: blocks a pull request title, description or comment that is not
# written in Japanese, because this wrapper's team reviews in Japanese.
#   Shell: `gh ... pr create|edit|comment|review` and its --title, --body and
#          --body-file (a file, or `-` with a here-doc).
#   MCP:   pull-request create/update tools (title, body) and PR comment tools
#          (body).
# Text counts as Japanese when it holds hiragana, katakana, 々 or a kanji.
# Fenced code, Markdown headings (`## Why` stays English), inline code and URLs
# do not count. A comment with no Japanese passes only when it has no English
# sentence (3 or more English words on a line) and no `$`, so LGTM passes.
# Claude Code and Codex send {"tool_name", "tool_input", "cwd"} and take
# hookSpecificOutput.permissionDecision. Antigravity sends
# {"toolCall": {"name", "args": {"CommandLine", "Cwd"}}} and takes {"decision"}.
# The command is read by scripts/lib/gh-text.awk of the installed
# pstack-out-of-tree, so fixes to the reader reach this copy. The rules below
# are this wrapper's own.
# Needs only bash and awk. Every path exits 0: the decision travels on stdout.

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
  *gh* | *mcp__*) ;;
  *) decide ;;
esac

reader="$(dirname -- "$0")/../../scripts/lib/gh-text.awk"
[[ -f "$reader" ]] || reader="${PSTACK_OUT_OF_TREE_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/pstack-out-of-tree}/scripts/lib/gh-text.awk"
[[ -r "$reader" ]] || decide "ja-pr-gate.sh が使う pstack-out-of-tree の scripts/lib/gh-text.awk が見つからず、PR の文を調べられません。pstack-out-of-tree を最新にし（git -C ~/.config/pstack-out-of-tree pull）、その scripts/install.sh を実行してください。"

read -r -d '' program <<'AWK'
# Japanese is detected on bytes (LC_ALL=C): E3 81, E3 82, E3 83 (hiragana and
# katakana), E3 80 85 (々), or a lead byte E4-E9 (kanji).
function has_ja(t,   k) {
  if (index(t, JH1) || index(t, JH2) || index(t, JH3) || index(t, JNOMA)) return 1
  for (k = 1; k <= 6; k++) if (index(t, substr(JKANJI, k, 1))) return 1
  return 0
}

# ---- judgment ----------------------------------------------------------------

function is_heading(l,   k, h, c) {
  k = 0
  while (k < 3 && substr(l, k + 1, 1) == " ") k++
  h = 0
  while (substr(l, k + h + 1, 1) == "#") h++
  if (h < 1 || h > 6) return 0
  c = substr(l, k + h + 1, 1)
  return c == "" || c == " "
}

# Text with fenced code, headings, inline code and URLs removed.
function prepare(text,   n, ln, k, l, t, fence, out) {
  n = split(text, ln, "\n")
  fence = ""; out = ""
  for (k = 1; k <= n; k++) {
    l = ln[k]
    sub(/\r$/, "", l)
    t = l
    sub(/^[ \t]+/, "", t)
    if (fence != "") { if (substr(t, 1, 3) == fence) fence = ""; continue }
    if (substr(t, 1, 3) == "```" || substr(t, 1, 3) == "~~~") { fence = substr(t, 1, 3); continue }
    if (is_heading(l)) continue
    gsub(/`[^`]*`/, "", l)
    gsub(/https?:\/\/[^ \t]*/, "", l)
    out = out l "\n"
  }
  return out
}

# A line with 3 or more English words.
function prose_line(l,   n, w, k, t, cnt) {
  n = split(l, w, /[ \t]+/)
  cnt = 0
  for (k = 1; k <= n; k++) {
    t = w[k]
    sub(/^[(["']+/, "", t)
    sub(/[])"',.;:!?]+$/, "", t)
    if (t ~ /^[A-Za-z]+(['-][A-Za-z]+)*$/) cnt++
  }
  return cnt >= 3
}

function title_verdict(t,   u) {
  u = t
  sub(/^[ \t]+/, "", u)
  u = tolower(u)
  if (u ~ /^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([^)]*\))?!?:/) return "title-prefix"
  if (!has_ja(t)) return "title"
  return ""
}

function body_verdict(b) {
  return has_ja(prepare(b)) ? "" : "body"
}

function comment_verdict(b,   p, n, ln, k) {
  p = prepare(b)
  if (has_ja(p)) return ""
  if (index(p, "$")) return "comment"
  n = split(p, ln, "\n")
  for (k = 1; k <= n; k++) if (prose_line(ln[k])) return "comment"
  return ""
}

function check_segment(s, cwd,   g, y, sc, t, title, body, bf, hast, hasb, hasf, v) {
  g = 0
  for (y = 1; y <= NT[s]; y++) if (T[s, y] ~ GH) { g = y; break }
  if (!g) return ""
  for (y = g + 1; y <= NT[s] && T[s, y] != "pr"; y++) ;
  sc = T[s, y + 1]
  if (y > NT[s] || (sc != "create" && sc != "edit" && sc != "comment" && sc != "review")) return ""
  hast = hasb = hasf = 0
  for (y += 2; y <= NT[s]; y++) {
    t = T[s, y]
    if (t == "--title" || t == "-t") { title = T[s, ++y]; hast = 1 }
    else if (substr(t, 1, 8) == "--title=") { title = substr(t, 9); hast = 1 }
    else if (t == "--body" || t == "-b") { body = T[s, ++y]; hasb = 1; hasf = 0 }
    else if (substr(t, 1, 7) == "--body=") { body = substr(t, 8); hasb = 1; hasf = 0 }
    else if (t == "--body-file" || t == "-F") { bf = T[s, ++y]; hasf = 1; hasb = 0 }
    else if (substr(t, 1, 12) == "--body-file=") { bf = substr(t, 13); hasf = 1; hasb = 0 }
  }
  if (sc == "create" && (!hast || !(hasb || hasf))) return "create"
  if (hast && (v = title_verdict(title)) != "") return v
  if (hasf) {
    if (bf == "-") {
      if (HD[s] == "") return "file"
      body = HD[s]
    } else {
      body = read_file(resolve(cwd, bf))
      if (!READ_OK) return "file"
    }
    hasb = 1
  }
  if (!hasb) return ""
  if (sc == "create" || sc == "edit") return body_verdict(body)
  return comment_verdict(body)
}

function check_command(cmd, cwd,   s, d, v) {
  tokenize(cmd)
  for (s = 1; s <= NSEG; s++) {
    if (T[s, 1] == "cd") {
      d = NT[s] >= 2 ? T[s, 2] : "~"
      if (d != "-") cwd = resolve(cwd, d)
      continue
    }
    if ((v = check_segment(s, cwd)) != "") return v
  }
  return ""
}

function check_mcp(tool, input,   name, title, body, hast, v) {
  name = tool
  sub(/.*__/, "", name)
  if (name == "create_pull_request" || name == "update_pull_request" || name == "pull_request_create" || name == "pull_request_update") {
    title = jstr(input, "title"); hast = FOUND
    if (!hast && index(name, "create")) return "title"
    if (hast && (v = title_verdict(title)) != "") return v
    body = jstr(input, "body")
    return FOUND ? body_verdict(body) : ""
  }
  if (name == "add_issue_comment" || name == "update_issue_comment" || name == "add_comment_to_pending_review" || name == "add_reply_to_pull_request_comment" || name == "pull_request_review_write") {
    body = jstr(input, "body")
    return FOUND ? comment_verdict(body) : ""
  }
  return ""
}

BEGIN {
  GH = "^([^\"" SQ "]*/)?gh$"
}
{ s = s $0 "\n" }
END {
  if (harness == "antigravity") {
    if (jstr(s, "name") != "run_command") { print "ok"; exit }
    cmd = jstr(s, "CommandLine")
    if (!FOUND) { print "ok"; exit }
    cwd = jstr(s, "Cwd")
  } else {
    tool = jstr(s, "tool_name")
    input = substr(s, index(s, "\"tool_input\""))
    if (tool != "Bash") { v = check_mcp(tool, input); print (v == "" ? "ok" : v); exit }
    cmd = jstr(input, "command")
    if (!FOUND) { print "ok"; exit }
    cwd = jstr(s, "cwd")
  }
  if (cwd == "") cwd = ENVIRON["PWD"]
  v = check_command(cmd, cwd)
  print (v == "" ? "ok" : v)
}
AWK

# One printf format: the bytes 0x80 to 0xF4.
U8="$(printf '\200\201\202\203\204\205\206\207\210\211\212\213\214\215\216\217\220\221\222\223\224\225\226\227\230\231\232\233\234\235\236\237\240\241\242\243'\
'\244\245\246\247\250\251\252\253\254\255\256\257\260\261\262\263\264\265\266\267\270\271\272\273\274\275\276\277\300\301\302\303\304\305\306\307'\
'\310\311\312\313\314\315\316\317\320\321\322\323\324\325\326\327\330\331\332\333\334\335\336\337\340\341\342\343\344\345\346\347\350\351\352\353'\
'\354\355\356\357\360\361\362\363\364')"

verdict="$(printf '%s' "$payload" | LC_ALL=C awk -v harness="$harness" \
  -v U8="$U8" \
  -v JH1="$(printf '\343\201')" -v JH2="$(printf '\343\202')" -v JH3="$(printf '\343\203')" \
  -v JNOMA="$(printf '\343\200\205')" \
  -v JKANJI="$(printf '\344\345\346\347\350\351')" \
  "$(cat "$reader")
$program")"

case "$verdict" in
  title) reason="タイトルに日本語がありません。タイトルを日本語で書いてください（例: ログイン失敗時のエラー表示を直す）。" ;;
  title-prefix) reason="タイトルが英語の接頭辞（feat(scope): など）で始まっています。接頭辞を外し、日本語だけのタイトルにしてください。" ;;
  create) reason="gh pr create には日本語の --title と、日本語の --body または --body-file を渡してください。--fill は英語のコミットメッセージをそのまま使うので使えません。" ;;
  body) reason="PR の説明に日本語がありません。## Why から ## Verification までの見出しは英語のまま残し、各見出しの下の本文を日本語で書いてください。" ;;
  comment) reason="PR コメントに日本語がありません。コメントは日本語で書いてください。" ;;
  file) reason="--body-file の本文を読めませんでした。本文のファイルは前の別のコマンドで書いておき、そのあとで --body-file にそのファイルを渡してください。" ;;
  ok) reason="" ;;
  *) reason="ja-pr-gate.sh が判定できませんでした。この hook と pstack-out-of-tree の版が合っていない可能性があります。pstack-out-of-tree を最新にし、recipes/ja-pr/ja-pr-gate.sh をこの wrapper にコピーし直してください。" ;;
esac
decide "$reason"
