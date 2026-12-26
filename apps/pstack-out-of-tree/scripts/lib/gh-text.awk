# Reads the pull request and issue text a PreToolUse tool call would send to
# GitHub: `gh pr|issue`, `gh api repos/...` and MCP tools. It judges nothing.
# Not run by itself: a hook puts its own awk code after this file's text and
# runs both under LC_ALL=C, so that text is bytes in gawk, mawk and macOS awk
# alike. The hook passes -v U8=<the bytes 0x80 to 0xF4 in order>, which decodes
# \u escapes. recipes/draft-pr/draft-pr-gate.sh and recipes/ja-pr/ja-pr-gate.sh
# also run as copies in wrappers, so keep the names below.
#
# collect_writes(payload, harness) reads the call with read_call (below),
# returns the number of writes w and sets CWD (the directory the call runs in)
# and, for each w:
#   W[w,"via"]     gh | api | mcp
#   W[w,"on"]      pr | issue | either (GitHub serves pull requests as issues too)
#   W[w,"op"]      create | edit | comment
#   W[w,"repo"]    owner/repo, "." (the repository of the directory), "?" (hidden
#                  in a shell variable), or "" (an MCP tool that names no repository)
#   W[w,"dir"]     the directory the command runs in
#   W[w,"title"], W[w,"has_title"]
#   W[w,"nb"], W[w,"body",1..nb]
#   W[w,"unread"]  1 when a file or stdin that holds the text cannot be read
#   W[w,"atfile"]  "body=@notes.md" when -f posts a file reference as the text
# A call that only reads, or changes neither title nor body, is no write.
# -v READ_WRITTEN=1 also reads a file that a here-doc in the same command writes,
# which does not exist, or is out of date, when the hook runs.
# -v READ_GIT=1 also returns each `git commit` and `git push`, with via "git", on
# "commit" | "push" and, for a push that does not only delete:
#   W[w,"remote"]  the remote, or "-" when the command names none
#   W[w,"refs"]    what it sends, as git log arguments

BEGIN {
  SQ = "'"
  GH = "^([^\"" SQ "]*/)?gh$"
  GIT = "^([^\"" SQ "]*/)?git$"
  HOME = ENVIRON["HOME"]
  # Flags that take a value, as " <short>:<long> ".
  TEXT_FLAGS = " t:title b:body F:body-file R:repo a:assignee B:base H:head l:label m:milestone p:project r:reviewer T:template "
  REVIEW_FLAGS = " b:body F:body-file R:repo "
  GIT_FLAGS = " C:cd c:config -:git-dir -:work-tree -:namespace "
  COMMIT_FLAGS = " m:message F:file -:trailer "
  PUSH_FLAGS = " o:push-option -:receive-pack -:exec -:repo "
  API_FLAGS = " X:method f:raw-field F:field H:header q:jq t:template p:preview -:input -:cache -:hostname "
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

function byte(n) { return substr(U8, n - 127, 1) }

function utf8(cp) {
  if (cp == 9 || cp == 10) return cp == 9 ? "\t" : "\n"
  if (cp < 32) return " "
  if (cp < 128) return sprintf("%c", cp)
  if (cp < 2048) return byte(192 + int(cp / 64)) byte(128 + cp % 64)
  if (cp < 65536) return byte(224 + int(cp / 4096)) byte(128 + int(cp / 64) % 64) byte(128 + cp % 64)
  return byte(240 + int(cp / 262144)) byte(128 + int(cp / 4096) % 64) byte(128 + int(cp / 64) % 64) byte(128 + cp % 64)
}

# Decoded value of the first "key": "..." in t. FOUND says whether there was
# one, AFTER is the index in t where the value starts.
function jstr(t, key,   k, c, n, out, cp, rest) {
  FOUND = 0
  if (!match(t, "\"" key "\"[[:space:]]*:[[:space:]]*\"")) return ""
  FOUND = 1; AFTER = RSTART + RLENGTH
  rest = substr(t, AFTER)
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
      k = RSTART + 6
      if (cp >= 55296 && cp < 56320 && substr(rest, k, 2) == "\\u") {
        cp = 65536 + (cp - 55296) * 1024 + hexval(substr(rest, k + 2, 4)) - 56320
        k += 6
      }
      out = out utf8(cp)
    } else out = out n
    rest = substr(rest, k)
  }
  return out rest
}

# jkey(t, key): the index in t where the value of key starts, when key is at the
# top level of the object t starts with, or 0. A key of the same name inside a
# nested value does not count. KEYAT is where the key starts.
function jkey(t, key,   i, n, c, depth, start) {
  n = length(t); depth = 0
  for (i = 1; i <= n; i++) {
    c = substr(t, i, 1)
    if (c == "\"") {
      start = i
      for (i++; i <= n && (c = substr(t, i, 1)) != "\""; i++) if (c == "\\") i++
      if (depth == 1 && substr(t, start, i - start + 1) == "\"" key "\"" && match(substr(t, i + 1), /^[ \t\r\n]*:[ \t\r\n]*/)) {
        KEYAT = start
        return i + 1 + RLENGTH
      }
    } else if (c == "{" || c == "[") depth++
    else if (c == "}" || c == "]") { if (--depth <= 0) return 0 }
  }
  return 0
}

# jvalue(t, i): the JSON value that starts at index i of t, as text.
function jvalue(t, i,   n, c, depth, j) {
  n = length(t); depth = 0
  for (j = i; j <= n; j++) {
    c = substr(t, j, 1)
    if (c == "\"") {
      for (j++; j <= n && (c = substr(t, j, 1)) != "\""; j++) if (c == "\\") j++
      if (depth == 0) return substr(t, i, j - i + 1)
    } else if (c == "{" || c == "[") depth++
    else if (c == "}" || c == "]") {
      if (depth == 0) return substr(t, i, j - i)
      if (--depth == 0) return substr(t, i, j - i + 1)
    } else if (depth == 0 && (c == "," || c ~ /[ \t\r\n]/)) return substr(t, i, j - i)
  }
  return substr(t, i)
}

# jtop(t, key): the text of key's value at the top level of t, or "".
function jtop(t, key,   i) { i = jkey(t, key); return i ? jvalue(t, i) : "" }

# jtopstr(t, key): the decoded string value of key at the top level of t, or "".
function jtopstr(t, key,   i) {
  i = jkey(t, key)
  if (!i || substr(t, i, 1) != "\"") { FOUND = 0; return "" }
  return jstr(substr(t, KEYAT), key)
}

# ---- shell tokenizer ---------------------------------------------------------
# Splits CMD into segments 1..NSEG with tokens T[s, 1..NT[s]], quotes and
# escapes removed, here-doc text in HD[s], and the commands inside its $( ... )
# in SUB[s, 1..NS[s]]. PIPE[s] is 1 when segment s reads the output of s-1, and
# PAREN[s] when a ")" ended s-1. DEPTH[s] counts the ( ... ) around s, and
# LOW[s] is the least depth between s-1 and s.

function end_tok() {
  if (INTOK) { NT[NSEG]++; T[NSEG, NT[NSEG]] = TOK }
  TOK = ""; INTOK = 0
}

function new_seg() {
  end_tok()
  if (NT[NSEG] > 0) start_seg(NSEG + 1)
}

function start_seg(s) {
  NSEG = s; NT[s] = NS[s] = PIPE[s] = PAREN[s] = 0; HD[s] = ""
  DEPTH[s] = LOW[s] = NPAREN
}

function tok(s, y) { return y <= NT[s] ? T[s, y] : "" }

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
  CMD = cmd; CLEN = length(cmd); NPAREN = 0
  start_seg(1); TOK = ""; INTOK = 0; np = 0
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
          e = subst_end(i + 2); SUB[NSEG, ++NS[NSEG]] = substr(CMD, i + 2, e - i - 2)
          TOK = TOK substr(CMD, i, e - i + 1); i = e + 1
        } else { TOK = TOK c; i++ }
      }
      i++; INTOK = 1
    } else if (c == "\\") {
      n = substr(CMD, i + 1, 1)
      if (n != "\n") { TOK = TOK n; INTOK = 1 }
      i += 2
    } else if (c == "$" && substr(CMD, i + 1, 1) == "(") {
      e = subst_end(i + 2); SUB[NSEG, ++NS[NSEG]] = substr(CMD, i + 2, e - i - 2)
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
    } else if (c == "|") {
      new_seg()
      if (substr(CMD, i + 1, 1) == "|") i++
      else PIPE[NSEG] = 1
      i++
    } else if (c == ";" || c == "(" || c == ")") {
      new_seg(); i++
      if (c == ")") PAREN[NSEG] = 1
      if (c == "(") NPAREN++
      else if (c == ")" && NPAREN > 0 && --NPAREN < LOW[NSEG]) LOW[NSEG] = NPAREN
      DEPTH[NSEG] = NPAREN
    }
    else if (c == "&") {
      if (TOK ~ /[<>]$/ || substr(CMD, i + 1, 1) == ">") { TOK = TOK c; INTOK = 1 }
      else new_seg()
      i++
    } else { TOK = TOK c; INTOK = 1; i++ }
  }
  end_tok()
}

# ---- shell variables ---------------------------------------------------------
# VARS holds the variables this command set, so that
# `d=/tmp/x; gh pr edit 3 --body-file $d/body.md` names a file that can be read.

# v with its known variables replaced: those that hold one plain word, or with
# any set, all of them.
function expand(v, any,   out, name) {
  out = ""
  while (match(v, /\$([A-Za-z_][A-Za-z0-9_]*|\{[A-Za-z_][A-Za-z0-9_]*\})/)) {
    name = substr(v, RSTART + 1, RLENGTH - 1); gsub(/[{}]/, "", name)
    if (!(name in VARS) || (!any && VARS[name] !~ /^[A-Za-z0-9_.\/:@~+-]+$/)) name = substr(v, RSTART, RLENGTH)
    else name = VARS[name]
    out = out substr(v, 1, RSTART - 1) name
    v = substr(v, RSTART + RLENGTH)
  }
  return out v
}

# Keeps VARS current after segment s. A variable set in a branch, a loop or by
# `read` is dropped, because its value cannot be known.
function note_vars(s,   y, first, plain, k, name, val) {
  if (T[s, 1] == "for") { delete VARS[tok(s, 2)]; return }
  for (y = 1; y <= NT[s] && y <= 3 && T[s, y] != "read"; y++) ;
  if (tok(s, y) == "read") { for (; y <= NT[s]; y++) delete VARS[T[s, y]]; return }
  first = T[s, 1] ~ /^(export|readonly|local|declare|do|then|else)$/ ? 2 : 1
  for (y = first; tok(s, y) ~ /^[A-Za-z_][A-Za-z0-9_]*=/; y++) ;
  plain = (y > NT[s] && T[s, 1] !~ /^(do|then|else)$/)
  for (k = first; k < y; k++) {
    name = val = T[s, k]
    sub(/=.*/, "", name); sub(/^[^=]*=/, "", val)
    if (plain) VARS[name] = expand(val, 1)
    else delete VARS[name]
  }
}

# The text that argument t becomes: its variables and each $(cat FILE) replaced,
# and here-docs kept. Any other $( ... ) becomes "$()": its output is unknown,
# and the paths in it are not part of the text.
function text_of(t, cwd,   out, i, e, inner, p) {
  CMD = expand(t, 1); CLEN = length(CMD); out = ""
  while ((i = index(CMD, "$("))) {
    e = subst_end(i + 2); inner = substr(CMD, i + 2, e - i - 2)
    out = out substr(CMD, 1, i - 1)
    if (inner ~ /^[ \t\n]*(cat[ \t]+|<[ \t]*)[^ \t\n;|&<>()]+[ \t\n]*$/) {
      p = inner; sub(/^[ \t\n]*(cat|<)[ \t]*/, "", p); sub(/[ \t\n]+$/, "", p); gsub("[\"" SQ "]", "", p)
      p = slurp(resolve(cwd, p))
      out = out (READ_OK ? p : "$()")
    } else out = out (inner ~ /<</ ? "$(" inner ")" : "$()")
    CMD = substr(CMD, e + 1); CLEN = length(CMD)
  }
  return out CMD
}

# ---- files and stdin ---------------------------------------------------------

function resolve(base, p) {
  p = expand(p)
  sub(/^(\.\/)+/, "", p)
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

# Contents of file p, or with READ_WRITTEN the text this command wrote to it.
function slurp(p) {
  if (READ_WRITTEN && (p in WROTE)) { READ_OK = 1; return WROTE[p] }
  if (READ_WRITTEN && changed_before(p)) { READ_OK = 0; return "" }
  return read_file(p)
}

# Whether an earlier segment of this command changes file p in a way that cannot
# be read: an edit in place, a copy, a script. The file on disk is then out of date.
function changed_before(p,   s, y, c, t) {
  sub(/.*\//, "", p)
  if (p == "") return 0
  for (s = 1; s < SEG; s++) {
    if (T[s, 1] !~ /^(cat|tee)$/ && index(HD[s], p)) return 1
    c = ""
    for (y = 1; y <= NT[s]; y++) {
      t = T[s, y]
      if (t ~ /^([^ ]*\/)?(sed|perl|mv|cp|python3?|node|ruby)$/) { c = t; sub(/.*\//, "", c) }
      if (!index(t, p)) continue
      if (t ~ /^[0-9]*>/ || (y > 1 && T[s, y - 1] ~ /^[0-9]*>+$/)) return 1
      if (c == "mv" || (c == "cp" && y == NT[s])) return 1
      if ((c == "sed" || c == "perl") && in_place(s)) return 1
      if (c ~ /^(python|node|ruby)/ && t ~ /[(;]/) return 1
    }
  }
  return 0
}

function in_place(s,   y) {
  for (y = 1; y <= NT[s]; y++) if (T[s, y] ~ /^(-[a-zA-Z]*i|--in-place)/) return 1
  return 0
}

# Remembers the text segment s writes to a file: `cat > f <<EOF`, `tee f <<EOF`,
# `cat <<EOF | tee f`, `echo text > f`.
function note_written(s, cwd,   c, t, y, text, app) {
  c = tok(s, 1)
  if (c != "cat" && c != "tee" && c != "echo" && c != "printf") return
  text = HD[s]
  if (c == "echo" || c == "printf")
    for (y = 2; y <= NT[s] && T[s, y] !~ /^[0-9]*>/; y++) text = text text_of(T[s, y], cwd) " "
  if (text == "" && c == "tee" && PIPE[s]) text = HD[s - 1]
  if (text == "") return
  for (y = 2; y <= NT[s]; y++) {
    t = T[s, y]
    if (t ~ /^1?>/) {
      app = (t ~ /^1?>>/)
      sub(/^1?>+/, "", t)
      if (t == "") t = tok(s, ++y)
      if (c != "tee" && t != "&1" && t != "&2") wrote(resolve(cwd, t), text, app)
    } else if (t == "-a" || t == "--append") app = 1
    else if (c == "tee" && t !~ /^[-<0-9]/) wrote(resolve(cwd, t), text, app)
  }
}

function wrote(p, text, app) { WROTE[p] = app ? slurp(p) text : text }

# When token y of segment s is a redirection, returns how many tokens it takes
# and keeps where stdin comes from in SIN (file | word) and SVAL. Else returns 0.
function redirection(s, y,   t, op, n) {
  t = T[s, y]
  if (!match(t, /^([0-9]*|&)(<<<|[<>]+&?)/)) return 0
  op = substr(t, 1, RLENGTH); t = substr(t, RLENGTH + 1); n = 1
  if (t == "") { t = tok(s, y + 1); n = 2 }
  if (op == "<<<") { SIN = "word"; SVAL = t }
  else if (op == "<") { SIN = "file"; SVAL = t }
  return n
}

# What segment s reads on stdin. READ_OK says whether that can be known.
function stdin_text(s, cwd,   p, c, y, n, out) {
  READ_OK = 1
  if (HD[s] != "") return HD[s]
  if (SIN == "word") return text_of(SVAL, cwd) "\n"
  if (SIN == "file") return slurp(resolve(cwd, SVAL))
  READ_OK = 0
  if (!PIPE[s] || PAREN[s]) return ""
  p = s - 1; c = tok(p, 1); out = ""
  if (c == "cat" && HD[p] != "") { READ_OK = 1; return HD[p] }
  if (c != "cat" && c != "echo" && c != "printf") return ""
  READ_OK = (NT[p] > 1)
  for (y = 2; y <= NT[p] && READ_OK; y += n) {
    if ((n = redirection(p, y))) continue
    n = 1
    out = c == "cat" ? out slurp(resolve(cwd, T[p, y])) : out text_of(T[p, y], cwd) " "
  }
  return out
}

# Whether segment s reads JSON from a jq program that builds one object, as in
# `jq -n '{state: "closed"}'`, whose keys show that it holds no title or body.
function piped_without_text(s,   p, y) {
  p = s - 1
  if (!PIPE[s] || PAREN[s] || tok(p, 1) != "jq") return 0
  for (y = 2; y <= NT[p]; y++)
    if (T[p, y] ~ /^[ \t\n]*\{[^(+*|]*\}[ \t\n]*$/) return T[p, y] !~ /title|body/
  return 0
}

# ---- gh ----------------------------------------------------------------------

# Parses the flag at token y as gh does (`--x v`, `--x=v`, `-x v`, `-xv`, `-x=v`,
# `-ixv`). Sets OPT to the long name and OVAL to the value; returns how many
# tokens it takes. flags lists the flags that take a value.
function flag(s, y, flags,   t, k, j) {
  t = T[s, y]; OPT = OVAL = ""
  if (substr(t, 1, 2) == "--") {
    if ((k = index(t, "="))) { OPT = substr(t, 3, k - 3); OVAL = substr(t, k + 1); return 1 }
    OPT = substr(t, 3)
    if (!index(flags, ":" OPT " ")) return 1
    OVAL = tok(s, y + 1)
    return 2
  }
  for (k = 2; k <= length(t); k++) {
    if (!(j = index(flags, " " substr(t, k, 1) ":"))) continue
    OPT = substr(flags, j + 3); OPT = substr(OPT, 1, index(OPT, " ") - 1)
    if (k == length(t)) { OVAL = tok(s, y + 1); return 2 }
    OVAL = substr(t, k + 1); sub(/^=/, "", OVAL)
    return 1
  }
  return 1
}

# owner/repo from `[HOST/]owner/repo` or a URL.
function slug(v,   n, p) {
  v = expand(v)
  if (v ~ /[$`]/) return "?"
  sub(/^[a-z]+:\/\//, "", v); sub(/\/+$/, "", v); sub(/\.git$/, "", v)
  n = split(v, p, "/")
  return n < 2 ? "" : p[n - 1] "/" p[n]
}

function add_write(via, on, op, repo, dir) {
  NW++
  W[NW, "via"] = via; W[NW, "on"] = on; W[NW, "op"] = op
  W[NW, "repo"] = repo; W[NW, "dir"] = dir
  W[NW, "title"] = W[NW, "atfile"] = ""
  W[NW, "has_title"] = W[NW, "nb"] = W[NW, "unread"] = 0
}

function add_title(t) { W[NW, "title"] = t; W[NW, "has_title"] = 1 }
function add_body(t) { W[NW, "body", ++W[NW, "nb"]] = t }

function add_json_bodies(t,   v) {
  for (v = jstr(t, "body"); FOUND; v = jstr(t, "body")) { t = substr(t, AFTER); add_body(v) }
}

# `gh pr|issue create|edit|comment` and `gh pr review`, from the subcommand at y.
function read_text_command(s, y, on, cwd, repo, flagged,   op, flags, t, n, url, title, hast, body, src) {
  for (; tok(s, y) ~ /^-/; y += n) {
    n = flag(s, y, TEXT_FLAGS)
    if (OPT == "repo") flagged = slug(OVAL)
  }
  op = tok(s, y) == "new" ? "create" : tok(s, y)
  if (op != "create" && op != "edit" && op != "comment" && (op != "review" || on != "pr")) return
  flags = op == "review" ? REVIEW_FLAGS : TEXT_FLAGS
  SIN = src = url = ""; hast = 0
  for (y++; y <= NT[s]; y += n) {
    if ((n = redirection(s, y))) continue
    t = T[s, y]; n = 1
    if (t ~ /^-./) {
      n = flag(s, y, flags)
      if (OPT == "title") { title = OVAL; hast = 1 }
      else if (OPT == "body" || OPT == "body-file") { src = OPT; body = OVAL }
      else if (OPT == "repo") flagged = slug(OVAL)
    } else if (t ~ /^https?:\/\/github\.com\/[^\/]+\/[^\/]+\/(pull|issues)\/./) {
      sub(/\/(pull|issues)\/.*/, "", t); url = slug(t)
    }
  }
  if (op != "create" && !hast && src == "") return
  if (flagged == "") flagged = url != "" ? url : repo
  add_write("gh", on, op == "review" ? "comment" : op, flagged == "" ? "." : flagged, cwd)
  if (hast) add_title(text_of(title, cwd))
  if (src == "body-file") {
    body = body == "-" ? stdin_text(s, cwd) : slurp(resolve(cwd, body))
    if (!READ_OK) { W[NW, "unread"] = 1; return }
  } else body = text_of(body, cwd)
  if (src != "") add_body(body)
}

# An endpoint with each $( ... ) and ${ ... } replaced by "$", so that a "/"
# inside one does not split it.
function plain_endpoint(e,   k, c, open, close_, depth, out) {
  out = ""
  for (k = 1; k <= length(e); k++) {
    c = substr(e, k, 1); out = out c
    open = substr(e, k + 1, 1)
    if (c != "$" || (open != "(" && open != "{")) continue
    close_ = open == "(" ? ")" : "}"; depth = 0
    for (k++; k <= length(e); k++) {
      c = substr(e, k, 1)
      if (c == open) depth++
      else if (c == close_ && --depth == 0) break
    }
  }
  return out
}

# Which text a write to endpoint e changes. Sets ON, OP and REPO; returns 0 for
# an endpoint that holds no title or body.
function endpoint(e, method, repo,   p, n, b, m, x) {
  e = plain_endpoint(expand(e))
  sub(/^https?:\/\/[^\/]+\//, "", e); sub(/^\/+/, "", e); sub(/[?#].*/, "", e); sub(/\/+$/, "", e)
  n = split(e, p, "/")
  if (p[1] != "repos") return 0
  if (p[2] ~ /[$`]/ && (p[3] == "pulls" || p[3] == "issues")) { REPO = "?"; b = 3 }
  else {
    b = 4; x = p[2] "/" p[3]
    if (x == "{owner}/{repo}" || x == ":owner/:repo") REPO = repo == "" ? "." : repo
    else REPO = x ~ /[$`{:]/ ? "?" : x
  }
  if (p[b] != "pulls" && p[b] != "issues") return 0
  ON = p[b] == "pulls" ? "pr" : "either"
  m = n - b; OP = "comment"
  if (m == 0) { OP = "create"; if (ON == "either") ON = "issue"; return method == "POST" }
  if (m == 1) { OP = "edit"; return p[b + 1] != "comments" }
  x = p[b + 2]
  if (m == 2) return p[b + 1] == "comments" || x == "comments" || (x == "reviews" && ON == "pr")
  if (ON != "pr") return 0
  if (x == "reviews") return m == 3 || (m == 4 && p[b + 4] == "events")
  return x == "comments" && m == 4 && p[b + 4] == "replies"
}

# Whether v, given to -f, is a file reference meant for -F and not a mention
# such as `@alice please look` or `@org/team`.
function file_reference(v, cwd) {
  if (v !~ /^@[^ \t\n]+$/) return 0
  if (v ~ /^@[!-~]*\.[!-~]*$/ || v ~ /^@[-\/~$]/) return 1
  slurp(resolve(cwd, substr(v, 2)))
  return READ_OK
}

# `gh api`, from its first argument at y.
function read_api(s, y, cwd, repo,   n, t, e, method, input, nf, key, val, raw, k, text) {
  SIN = e = method = input = ""; nf = 0
  for (; y <= NT[s]; y += n) {
    if ((n = redirection(s, y))) continue
    t = T[s, y]; n = 1
    if (t !~ /^-./) { if (e == "") e = t; continue }
    n = flag(s, y, API_FLAGS)
    if (OPT == "method") method = toupper(OVAL)
    else if (OPT == "input") input = OVAL
    else if (OPT == "field" || OPT == "raw-field") {
      k = index(OVAL, "="); nf++
      key[nf] = substr(OVAL, 1, k - 1); val[nf] = substr(OVAL, k + 1); raw[nf] = (OPT == "raw-field")
    }
  }
  if (method == "") method = (nf || input != "") ? "POST" : "GET"
  if (method == "GET" || method == "HEAD" || method == "DELETE") return
  if (!endpoint(e, method, repo)) return
  add_write("api", ON, OP, REPO, cwd)
  if (input != "") {
    text = input == "-" ? stdin_text(s, cwd) : slurp(resolve(cwd, input))
    if (READ_OK && text ~ /^[ \t\n]*(%[sb](\\n)*[ \t]+)?\{/) {
      t = jstr(text, "title"); if (FOUND) add_title(t)
      add_json_bodies(text)
      if (text ~ /"(title|body)"[ \t\n]*:[ \t\n]*[$`]/) W[NW, "unread"] = 1
    } else W[NW, "unread"] = (input != "-" || !piped_without_text(s))
  } else for (k = 1; k <= nf; k++) {
    if (key[k] != "title" && key[k] != "body" && key[k] !~ /^comments\[.*\]\[body\]$/) continue
    t = val[k]
    if (raw[k] && file_reference(t, cwd)) W[NW, "atfile"] = key[k] "=" t
    else if (raw[k] || substr(t, 1, 1) != "@") t = text_of(t, cwd)
    else {
      t = t == "@-" ? stdin_text(s, cwd) : slurp(resolve(cwd, substr(t, 2)))
      if (!READ_OK) { W[NW, "unread"] = 1; continue }
    }
    if (key[k] == "title") add_title(t)
    else add_body(t)
  }
  if (!W[NW, "has_title"] && !W[NW, "nb"] && !W[NW, "unread"]) NW--
}

# `git commit` and `git push`, from the git token at y.
function read_git(s, y, cwd,   n) {
  for (y++; tok(s, y) ~ /^-/; y += n) {
    n = flag(s, y, GIT_FLAGS)
    if (OPT == "cd") cwd = resolve(cwd, OVAL)
  }
  if (tok(s, y) == "commit") read_commit(s, y + 1, cwd)
  else if (tok(s, y) == "push") read_push(s, y + 1, cwd)
}

# A message that cannot be read, such as the editor's, adds no body.
function read_commit(s, y, cwd,   n, t, file) {
  add_write("git", "commit", "create", ".", cwd)
  SIN = file = ""
  for (; y <= NT[s] && T[s, y] != "--"; y += n) {
    if ((n = redirection(s, y))) continue
    n = 1
    if (T[s, y] !~ /^-./) continue
    n = flag(s, y, COMMIT_FLAGS)
    if (OPT == "file") file = OVAL
    else if (OPT == "message" || OPT == "trailer") {
      t = text_of(OVAL, cwd)
      if (OPT == "trailer" && t ~ /^[A-Za-z0-9-]+=/) sub(/=/, ": ", t)
      add_body(t)
    }
  }
  if (file == "") return
  t = file == "-" ? stdin_text(s, cwd) : slurp(resolve(cwd, file))
  if (READ_OK) add_body(t)
}

function read_push(s, y, cwd,   n, t, remote, refs, args) {
  remote = refs = ""; args = 0
  for (; y <= NT[s]; y += n) {
    if ((n = redirection(s, y))) continue
    t = expand(T[s, y]); n = 1
    if (t ~ /^-./) {
      n = flag(s, y, PUSH_FLAGS)
      if (t == "-d" || t == "--delete") return
      if (t ~ /^--(all|branches|mirror)$/) refs = refs " --branches"
      else if (t == "--tags") refs = refs " --tags"
      else if (OPT == "repo") remote = OVAL
    } else if (++args == 1) remote = t
    else if (t != "tag") {
      sub(/^\+/, "", t)
      if (t ~ /^:./) continue
      sub(/:.*/, "", t)
      refs = refs " " (t ~ /\*/ ? "--branches" : t ~ /[ \t\n$`]/ || t == "" ? "HEAD" : t)
    }
  }
  if (refs == "" && args > 1) return
  add_write("git", "push", "push", ".", cwd)
  W[NW, "remote"] = remote == "" || remote ~ /[ \t\n$`]/ ? "-" : remote
  W[NW, "refs"] = refs == "" ? "HEAD" : substr(refs, 2)
}

# Reads segment s. Returns GH_REPO for the segments after it.
function read_segment(s, cwd, repo,   g, y, n, r, cmd, flagged) {
  if (READ_GIT) {
    for (g = 1; g <= NT[s] && T[s, g] !~ GIT; g++) ;
    if (g <= NT[s]) read_git(s, g, cwd)
  }
  for (g = 1; g <= NT[s] && T[s, g] !~ GH; g++) ;
  r = repo
  for (y = 1; y < g; y++) if (substr(T[s, y], 1, 8) == "GH_REPO=") r = slug(substr(T[s, y], 9))
  if (g > NT[s])
    return T[s, 1] ~ /^(export$|[A-Za-z_][A-Za-z0-9_]*=)/ && T[s, NT[s]] ~ /^[A-Za-z_][A-Za-z0-9_]*=/ ? r : repo
  flagged = ""
  for (y = g + 1; tok(s, y) ~ /^-/; y += n) {
    n = flag(s, y, TEXT_FLAGS)
    if (OPT == "repo") flagged = slug(OVAL)
  }
  cmd = tok(s, y)
  if (cmd == "pr" || cmd == "issue") read_text_command(s, y + 1, cmd, cwd, r, flagged)
  else if (cmd == "api") read_api(s, y + 1, cwd, r)
  return repo
}

function queue_command(cmd, cwd, repo) { NQ++; QCMD[NQ] = cmd; QDIR[NQ] = cwd; QREPO[NQ] = repo }

function read_command(cmd, cwd, repo,   s, k, d, depth, outer) {
  tokenize(cmd)
  split("", VARS)
  depth = 0
  for (s = 1; s <= NSEG; s++) {
    SEG = s
    if (LOW[s] < depth) { cwd = outer[LOW[s]]; depth = LOW[s] }
    for (; depth < DEPTH[s]; depth++) outer[depth] = cwd
    for (k = 1; k <= NS[s]; k++) queue_command(expand(SUB[s, k]), cwd, repo)
    note_vars(s)
    if (T[s, 1] == "cd" || T[s, 1] == "pushd") {
      d = tok(s, 2) == "--" ? tok(s, 3) : NT[s] >= 2 ? T[s, 2] : "~"
      if (d != "-") cwd = resolve(cwd, d)
      continue
    }
    note_written(s, cwd)
    repo = read_segment(s, cwd, repo)
  }
}

# ---- MCP ---------------------------------------------------------------------

function read_mcp(tool, input,   name, on, op, repo, r, title, hast) {
  name = tool
  sub(/.*__/, "", name)
  if (name !~ /pull_request|issue|pending_review/) return
  on = name ~ /pull_request|pending_review/ ? "pr" : name ~ /issue_comment/ ? "either" : "issue"
  op = name ~ /comment|review/ ? "comment" : name ~ /create/ ? "create" : "edit"
  repo = jstr(input, "owner"); r = jstr(input, "repo")
  repo = repo != "" && r != "" ? repo "/" r : jstr(input, "repository_full_name")
  title = jstr(input, "title"); hast = FOUND
  jstr(input, "body")
  if (!hast && !FOUND && op != "create") return
  add_write("mcp", on, op, repo, CWD)
  if (hast) add_title(title)
  add_json_bodies(input)
}

# read_call(payload, harness) is the one place that knows how each harness
# sends a tool call. It sets CWD, CALL_TOOL and either CALL_CMD or CALL_INPUT:
#   CALL_TOOL  "shell" for a shell command, whose text is CALL_CMD; the
#              Claude-style "mcp__<server>__<tool>" for an MCP tool, whose JSON
#              arguments are CALL_INPUT; "" or another name for any other tool
# claude-codex (Claude Code, Codex, Grok Build): {"tool_name", "tool_input",
#   "cwd"}. Grok Build sends its own names in the same fields: the shell tool is
#   run_terminal_command (terminal UI) or Shell (desktop app), with
#   tool_input.working_directory, and an MCP tool is <server>__<tool> with its
#   arguments in tool_input.tool_input.
# antigravity: {"toolCall": {"name", "args"}, "cwd"}. A shell command is
#   run_command with args CommandLine and Cwd. An MCP tool is call_mcp_tool with
#   args ServerName, ToolName and Arguments (an object, or JSON in a string), or
#   mcp_<server>_<tool> with the tool's own args when the server loads eagerly.
#   invoke_subagent is passed through with its args so pre-tool-use can check
#   Workspace modes.
function read_call(payload, harness,   call, args, name, v) {
  CALL_TOOL = CALL_CMD = CALL_INPUT = ""
  if (harness == "antigravity") {
    call = jtop(payload, "toolCall")
    args = jtop(call, "args")
    name = jtopstr(call, "name")
    CWD = jtopstr(payload, "cwd")
    if (name == "run_command") {
      CALL_TOOL = "shell"; CALL_CMD = jtopstr(args, "CommandLine")
      if ((v = jtopstr(args, "Cwd")) != "") CWD = v
    } else if (name == "call_mcp_tool") {
      CALL_TOOL = "mcp__" jtopstr(args, "ServerName") "__" jtopstr(args, "ToolName")
      v = jtop(args, "Arguments")
      CALL_INPUT = substr(v, 1, 1) == "\"" ? jtopstr(args, "Arguments") : v
    } else if (name ~ /^mcp_/) {
      CALL_TOOL = "mcp__" substr(name, 5); CALL_INPUT = args
    } else if (name == "invoke_subagent") {
      CALL_TOOL = "invoke_subagent"; CALL_INPUT = args
    }
  } else {
    CWD = jstr(payload, "cwd")
    name = jstr(payload, "tool_name")
    CALL_INPUT = jtop(payload, "tool_input")
    if (name == "Bash" || name == "run_terminal_command" || name == "Shell") {
      CALL_TOOL = "shell"; CALL_CMD = jstr(CALL_INPUT, "command")
      if ((v = jtopstr(jtop(payload, "tool_input"), "working_directory")) != "") CWD = v ~ /^\// ? v : CWD "/" v
    } else if (name !~ /^mcp__/ && name ~ /.__./) {
      CALL_TOOL = "mcp__" name
      v = jtop(payload, "tool_input")
      CALL_INPUT = jtop(v, "tool_input") != "" ? jtop(v, "tool_input") : v
    } else CALL_TOOL = name
  }
  if (CWD == "") CWD = ENVIRON["PWD"]
}

function collect_writes(payload, harness,   k) {
  NW = NQ = 0
  read_call(payload, harness)
  if (CALL_TOOL != "shell") { read_mcp(CALL_TOOL, CALL_INPUT); return NW }
  queue_command(CALL_CMD, CWD, "")
  for (k = 1; k <= NQ; k++) read_command(QCMD[k], QDIR[k], QREPO[k])
  return NW
}
