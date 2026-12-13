#!/usr/bin/env bash
# Recipe ja-pr (pstack-out-of-tree recipes/ja-pr/), copied into a wrapper as
# guardrails/hooks/ja-pr-gate.sh. PreToolUse hook for Claude Code, Codex and
# Antigravity: blocks a pull request title, description or comment that is not
# written in Japanese, because this wrapper's team reviews in Japanese.
#   Shell: `gh pr create|edit|comment|review`, and `gh api` writes to a pull
#          request, its comments and its reviews.
#   MCP:   pull-request create/update tools (title, body) and PR comment tools
#          (body).
# Text counts as Japanese when it holds hiragana, katakana, 々 or a kanji.
# Fenced code, Markdown headings (`## Why` stays English), inline code and URLs
# do not count. A comment with no Japanese passes only when it has no English
# sentence (3 or more English words on a line) and no `$`, so LGTM passes.
# Claude Code and Codex send {"tool_name", "tool_input", "cwd"} and take
# hookSpecificOutput.permissionDecision. Antigravity sends {"toolCall": {"name",
# "args"}} (run_command, call_mcp_tool or mcp_<server>_<tool>) and takes
# {"decision"}. The call is read by scripts/lib/gh-text.awk of the installed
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
  *gh[!A-Za-z0-9_-]* | *mcp_* | *pull_request* | *issue_comment* | *pending_review*) ;;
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

# "" when write w is fine, else the name of the reason below. A plain issue is
# not a pull request. The common pre-tool-use hook reports atfile.
function write_verdict(w,   k, v, op, via) {
  op = W[w, "op"]; via = W[w, "via"]
  if (W[w, "on"] == "issue" || W[w, "atfile"] != "") return ""
  if (op == "create" && via == "gh" && (!W[w, "has_title"] || !(W[w, "nb"] || W[w, "unread"]))) return "create"
  if (op == "create" && via == "mcp" && !W[w, "has_title"]) return "title"
  if (W[w, "has_title"] && (v = title_verdict(W[w, "title"])) != "") return v
  if (W[w, "unread"]) return "file"
  for (k = 1; k <= W[w, "nb"]; k++) {
    v = op == "comment" ? comment_verdict(W[w, "body", k]) : body_verdict(W[w, "body", k])
    if (v != "") return v
  }
  return ""
}

{ s = s $0 "\n" }
END {
  n = collect_writes(s, harness)
  v = ""
  for (w = 1; w <= n && v == ""; w++) v = write_verdict(w)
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
  file) reason="PR の文を渡すファイルか標準入力を読めませんでした。ファイルは前の別のコマンドで書いておき、そのあとで --body-file、-F body=@、--input に、変数を使わないパスで渡してください。" ;;
  ok) reason="" ;;
  *) reason="ja-pr-gate.sh が判定できませんでした。この hook と pstack-out-of-tree の版が合っていない可能性があります。pstack-out-of-tree を最新にし、recipes/ja-pr/ja-pr-gate.sh をこの wrapper にコピーし直してください。" ;;
esac
decide "$reason"
