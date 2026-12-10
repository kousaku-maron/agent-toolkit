# Reads the JSON a PreToolUse hook gets and the shell command inside it. Not run
# by itself: a hook puts its own awk code after this file's text and runs both
# under LC_ALL=C, so that text is bytes in gawk, mawk and macOS awk alike. The
# hook passes -v U8=<the bytes 0x80 to 0xF4 in order>, which decodes \u escapes.
# Used by recipes/ja-pr/ja-pr-gate.sh, whose copies in wrappers load this file
# from the installed pstack-out-of-tree: keep the names they use.

BEGIN {
  SQ = "'"
  HOME = ENVIRON["HOME"]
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

# ---- shell tokenizer ---------------------------------------------------------
# Splits CMD into segments 1..NSEG with tokens T[s, 1..NT[s]], quotes and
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
