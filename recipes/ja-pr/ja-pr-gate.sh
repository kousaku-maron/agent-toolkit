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
# Needs only bash and awk. Every path exits 0: the decision travels on stdout.

payload="$(cat)"
case "$payload" in
  *'"toolCall"'*) harness="antigravity" ;;
  *) harness="claude-codex" ;;
esac

read -r -d '' program <<'AWK'
# Japanese is detected on bytes (LC_ALL=C): E3 81, E3 82, E3 83 (hiragana and
# katakana), E3 80 85 (々), or a lead byte E4-E9 (kanji).
function has_ja(t,   k) {
  if (index(t, JH1) || index(t, JH2) || index(t, JH3) || index(t, JNOMA)) return 1
  for (k = 1; k <= 6; k++) if (index(t, substr(JKANJI, k, 1))) return 1
  return 0
}

function hexval(h,   k, v, d) {
  v = 0
  for (k = 1; k <= length(h); k++) {
    d = index("0123456789abcdef", tolower(substr(h, k, 1)))
    if (d == 0) return -1
    v = v * 16 + d - 1
  }
  return v
}

# Decoded value of the first "key": "..." in t. FOUND says whether there was one.
function jstr(t, key,   k, c, n, out, cp, rest) {
  FOUND = 0
  if (!match(t, "\"" key "\"[[:space:]]*:[[:space:]]*\"")) return ""
  FOUND = 1
  rest = substr(t, RSTART + RLENGTH)
  out = ""
  while (match(rest, /["\\]/)) {
    out = out substr(rest, 1, RSTART - 1)
    c = substr(rest, RSTART, 1)
    if (c == "\"") return out
    n = substr(rest, RSTART + 1, 1)
    k = RSTART + 2
    if (n == "n") out = out "\n"
    else if (n == "t") out = out "\t"
    else if (n == "r") ;
    else if (n == "b" || n == "f") out = out " "
    else if (n == "u") {
      cp = hexval(substr(rest, RSTART + 2, 4))
      if ((cp >= 12352 && cp <= 12543) || (cp >= 13312 && cp <= 40959) || cp == 12293) out = out JA
      else out = out "?"
      k = RSTART + 6
    } else out = out n
    rest = substr(rest, k)
  }
  return out rest
}

# ---- shell tokenizer ---------------------------------------------------------
# Splits CMD into segments S[1..NSEG] of tokens T[s, 1..NT[s]], with quotes and
# escapes removed, and here-doc text in HD[s].

function end_tok() {
  if (INTOK) { NT[NSEG]++; T[NSEG, NT[NSEG]] = TOK }
  TOK = ""; INTOK = 0
}

function new_seg() {
  end_tok()
  if (NT[NSEG] > 0) { NSEG++; NT[NSEG] = 0; HD[NSEG] = "" }
}

# Reads a here-doc word after `<<`. Sets DW (the word, quotes removed) and DS
# (1 for `<<-`); returns the index after the word.
function heredoc_word(i,   c, j) {
  DS = 0; DW = ""
  if (substr(CMD, i, 1) == "-") { DS = 1; i++ }
  while (substr(CMD, i, 1) == " " || substr(CMD, i, 1) == "\t") i++
  while (i <= CLEN) {
    c = substr(CMD, i, 1)
    if (c == SQ || c == "\"") {
      j = index(substr(CMD, i + 1), c)
      if (j == 0) { DW = DW substr(CMD, i + 1); return CLEN + 1 }
      DW = DW substr(CMD, i + 1, j - 1); i += j + 1
    } else if (c == "\\") { DW = DW substr(CMD, i + 1, 1); i += 2 }
    else if (index(" \t\n;&|()<>", c)) break
    else { DW = DW c; i++ }
  }
  return i
}

# Skips the here-doc lines from i up to the line equal to word. Sets HDTEXT to
# the lines before it; returns the index after the closing line.
function heredoc_body(i, word, strip,   e, line) {
  HDTEXT = ""
  while (i <= CLEN) {
    e = index(substr(CMD, i), "\n")
    line = e ? substr(CMD, i, e - 1) : substr(CMD, i)
    i = e ? i + e : CLEN + 1
    if (strip) sub(/^\t+/, "", line)
    if (line == word) return i
    HDTEXT = HDTEXT line "\n"
  }
  return i
}

# From just after `"`, returns the index of the closing `"`, stepping over
# escapes and $( ... ).
function dquote_end(i,   c) {
  while (i <= CLEN) {
    c = substr(CMD, i, 1)
    if (c == "\"") return i
    if (c == "\\") i += 2
    else if (c == "$" && substr(CMD, i + 1, 1) == "(") i = subst_end(i + 2) + 1
    else i++
  }
  return CLEN
}

# From just after `$(`, returns the index of the matching `)`, stepping over
# quotes, nested parentheses and here-docs.
function subst_end(i,   c, depth, words, strips, np, k, wl, sl) {
  depth = 1; np = 0; words = ""; strips = ""
  while (i <= CLEN) {
    c = substr(CMD, i, 1)
    if (c == SQ) {
      k = index(substr(CMD, i + 1), SQ)
      if (k == 0) return CLEN
      i += k + 1
    } else if (c == "\"") i = dquote_end(i + 1) + 1
    else if (c == "\\") i += 2
    else if (c == "(") { depth++; i++ }
    else if (c == ")") { if (--depth == 0) return i; i++ }
    else if (substr(CMD, i, 3) == "<<<") i += 3
    else if (substr(CMD, i, 2) == "<<") {
      i = heredoc_word(i + 2)
      words = words DW "\n"; strips = strips DS; np++
    } else if (c == "\n" && np > 0) {
      i++
      split(words, wl, "\n")
      for (k = 1; k <= np; k++) i = heredoc_body(i, wl[k], substr(strips, k, 1) == "1")
      np = 0; words = ""; strips = ""
    } else i++
  }
  return CLEN
}

function tokenize(cmd,   i, c, n, j, e, k, np) {
  CMD = cmd; CLEN = length(cmd)
  NSEG = 1; NT[1] = 0; HD[1] = ""; TOK = ""; INTOK = 0; np = 0
  i = 1
  while (i <= CLEN) {
    c = substr(CMD, i, 1)
    if (c == SQ) {
      j = index(substr(CMD, i + 1), SQ)
      if (j == 0) { TOK = TOK substr(CMD, i + 1); i = CLEN + 1 }
      else { TOK = TOK substr(CMD, i + 1, j - 1); i += j + 1 }
      INTOK = 1
    } else if (c == "\"") {
      i++
      while (i <= CLEN && (c = substr(CMD, i, 1)) != "\"") {
        if (c == "\\") {
          n = substr(CMD, i + 1, 1)
          if (n == "\"" || n == "\\" || n == "$" || n == "`") TOK = TOK n
          else if (n != "\n") TOK = TOK c n
          i += 2
        } else if (c == "$" && substr(CMD, i + 1, 1) == "(") {
          e = subst_end(i + 2)
          TOK = TOK substr(CMD, i, e - i + 1); i = e + 1
        } else { TOK = TOK c; i++ }
      }
      i++; INTOK = 1
    } else if (c == "\\") {
      n = substr(CMD, i + 1, 1)
      if (n != "\n") { TOK = TOK n; INTOK = 1 }
      i += 2
    } else if (c == "$" && substr(CMD, i + 1, 1) == "(") {
      e = subst_end(i + 2)
      TOK = TOK substr(CMD, i, e - i + 1); i = e + 1; INTOK = 1
    } else if (c == " " || c == "\t") { end_tok(); i++ }
    else if (c == "#" && !INTOK) {
      e = index(substr(CMD, i), "\n")
      i = e ? i + e - 1 : CLEN + 1
    } else if (substr(CMD, i, 3) == "<<<") { TOK = TOK "<<<"; INTOK = 1; i += 3 }
    else if (substr(CMD, i, 2) == "<<") {
      end_tok()
      i = heredoc_word(i + 2)
      np++; PW[np] = DW; PS[np] = DS; PG[np] = NSEG
    } else if (c == "\n") {
      new_seg(); i++
      for (k = 1; k <= np; k++) {
        i = heredoc_body(i, PW[k], PS[k])
        HD[PG[k]] = HD[PG[k]] HDTEXT
      }
      np = 0
    } else if (c == ";" || c == "|" || c == "(" || c == ")") { new_seg(); i++ }
    else if (c == "&") {
      if (TOK ~ /[<>]$/ || substr(CMD, i + 1, 1) == ">") { TOK = TOK c; INTOK = 1 }
      else new_seg()
      i++
    } else { TOK = TOK c; INTOK = 1; i++ }
  }
  end_tok()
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

function resolve(base, p) {
  if (p == "~") return HOME
  if (substr(p, 1, 2) == "~/") return HOME substr(p, 2)
  if (substr(p, 1, 1) == "/") return p
  return base "/" p
}

# Contents of file p. READ_OK says whether it could be read.
function read_file(p,   r, line, out) {
  out = ""
  while ((r = (getline line < p)) > 0) out = out line "\n"
  READ_OK = (r == 0)
  close(p)
  return out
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
  SQ = "'"
  GH = "^([^\"" SQ "]*/)?gh$"
  HOME = ENVIRON["HOME"]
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

verdict="$(printf '%s' "$payload" | LC_ALL=C awk -v harness="$harness" \
  -v JA="$(printf '\343\201\202')" \
  -v JH1="$(printf '\343\201')" -v JH2="$(printf '\343\202')" -v JH3="$(printf '\343\203')" \
  -v JNOMA="$(printf '\343\200\205')" \
  -v JKANJI="$(printf '\344\345\346\347\350\351')" \
  "$program")"

case "$verdict" in
  title) reason="タイトルに日本語がありません。タイトルを日本語で書いてください（例: ログイン失敗時のエラー表示を直す）。" ;;
  title-prefix) reason="タイトルが英語の接頭辞（feat(scope): など）で始まっています。接頭辞を外し、日本語だけのタイトルにしてください。" ;;
  create) reason="gh pr create には日本語の --title と、日本語の --body または --body-file を渡してください。--fill は英語のコミットメッセージをそのまま使うので使えません。" ;;
  body) reason="PR の説明に日本語がありません。## Why から ## Verification までの見出しは英語のまま残し、各見出しの下の本文を日本語で書いてください。" ;;
  comment) reason="PR コメントに日本語がありません。コメントは日本語で書いてください。" ;;
  file) reason="--body-file の本文を読めませんでした。本文のファイルは前の別のコマンドで書いておき、そのあとで --body-file にそのファイルを渡してください。" ;;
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
