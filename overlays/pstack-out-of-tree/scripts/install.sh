#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
TOOL_LINK="$CONFIG_HOME/pstack-out-of-tree"

FORCE="0"
CHECK_ONLY="0"
WRAPPER_DIR=""

usage() {
  cat <<'EOF'
Usage: install.sh [options]

Options:
  --wrapper <dir>  Sync scripts/ shims and link wrapper-*.md playbooks into <dir>
                   (isolated to that wrapper repo; leaves non-wrapper repos untouched)
  --force          Replace existing non-symlink files and locally modified shims
                   (backing them up as *.bak)
  --check-only     Only run pstack-claude's check-playbooks.mjs verification
                   (exits 1 when it finds no checker or no playbooks to check)
  -h, --help       Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --wrapper)
      [[ $# -ge 2 ]] || { echo "ERROR: --wrapper requires a directory path" >&2; exit 2; }
      WRAPPER_DIR="$2"
      shift 2
      ;;
    --force) FORCE="1"; shift ;;
    --check-only) CHECK_ONLY="1"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

SKIPPED=()

# Records what this run leaves for a person to fix, so the rest still runs.
# report_skipped lists it at exit, also when a later step fails.
skip() {
  SKIPPED+=("$1")
}

report_skipped() {
  local rc=$?
  [[ "${#SKIPPED[@]}" -gt 0 ]] || return 0
  printf 'SKIP: %s\n' "${SKIPPED[@]}" >&2
  echo "FAIL: Some files or settings were not updated. Review the SKIP lines above: most are fixed by rerunning with --force, and the rest name the edit to make." >&2
  [[ "$rc" -eq 0 ]] || { echo "FAIL: The run also failed on the error above the SKIP lines, so a later step may not have run. Fix it and rerun." >&2; exit "$rc"; }
  exit 1
}
trap report_skipped EXIT

link_safe() {
  local src="$1"
  local dst="$2"
  mkdir -p "$(dirname "$dst")"
  if [[ -L "$dst" ]]; then
    ln -sfn "$src" "$dst"
    echo "Linked: $dst -> $src"
  elif [[ -e "$dst" ]]; then
    if [[ "$FORCE" == "1" ]]; then
      mv "$dst" "${dst}.bak"
      ln -s "$src" "$dst"
      echo "Backed up ${dst}.bak and linked: $dst -> $src"
    else
      skip "$dst exists and is not a symlink (pass --force to replace)."
    fi
  else
    ln -s "$src" "$dst"
    echo "Linked: $dst -> $src"
  fi
}

sync_wrapper_shims() {
  local src name dst
  mkdir -p "$WRAPPER_DIR/scripts"
  for src in "$REPO_ROOT"/wrapper-template/scripts/*; do
    [[ -f "$src" ]] || continue
    name="$(basename "$src")"
    dst="$WRAPPER_DIR/scripts/$name"
    if [[ -f "$dst" ]] && cmp -s "$src" "$dst"; then
      continue
    fi
    if [[ -e "$dst" ]]; then
      if [[ "$FORCE" != "1" ]]; then
        skip "$dst differs from wrapper-template/scripts/$name (pass --force to replace)."
        continue
      fi
      mv "$dst" "${dst}.bak"
      echo "Backed up ${dst}.bak"
    fi
    cp "$src" "$dst"
    chmod +x "$dst"
    echo "Synced shim: $dst"
  done
}

AGENTS_BEGIN='<!-- pstack-out-of-tree:begin'
AGENTS_END='<!-- pstack-out-of-tree:end -->'

agents_marker_count() {
  awk -v m="$1" 'index($0, m) == 1 { n++ } END { print n + 0 }' "$2"
}

agents_block_body() {
  awk -v b="$AGENTS_BEGIN" -v e="$AGENTS_END" 'index($0, e) == 1 { inside = 0 } inside { print } index($0, b) == 1 { inside = 1 }' "$1"
}

agents_write_block() {
  local tmp_new="$1.pstack-tmp"
  awk -v nb="$2" -v body="$3" -v b="$AGENTS_BEGIN" -v e="$AGENTS_END" '
    index($0, b) == 1 { print nb; while ((getline l < body) > 0) print l; skip = 1; next }
    index($0, e) == 1 { skip = 0 }
    !skip { print }' "$1" > "$tmp_new"
  mv "$tmp_new" "$1"
}

sync_wrapper_agents() {
  local file="$WRAPPER_DIR/AGENTS.md" template="$REPO_ROOT/wrapper-template/AGENTS.md"
  local tmp target suffix want_sum new_begin begins ends have_sum stored
  target="$(awk -F= '/^[[:space:]]*target_repo[[:space:]]*=/{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $2); print $2; exit}' "$WRAPPER_DIR/.pstack-wrapper")"
  if [[ -z "$target" ]]; then
    skip "target_repo is not set in $WRAPPER_DIR/.pstack-wrapper; AGENTS.md not synced."
    return 0
  fi
  tmp="$(mktemp -d)"
  awk -v repo="$target" '{ gsub(/__TARGET_REPO__/, repo); print }' "$template" > "$tmp/template"
  agents_block_body "$tmp/template" > "$tmp/want"
  want_sum="$(cksum < "$tmp/want" | awk '{ print $1 }')"
  suffix="$(awk -v b="$AGENTS_BEGIN" 'index($0, b) == 1 { print substr($0, length(b) + 1); exit }' "$tmp/template")"
  new_begin="$AGENTS_BEGIN cksum=$want_sum$suffix"

  if [[ ! -f "$file" ]]; then
    cp "$tmp/template" "$file"
    agents_write_block "$file" "$new_begin" "$tmp/want"
    echo "Created $file from wrapper-template/AGENTS.md"
    rm -rf "$tmp"
    return 0
  fi

  begins="$(agents_marker_count "$AGENTS_BEGIN" "$file")"
  ends="$(agents_marker_count "$AGENTS_END" "$file")"
  if [[ "$begins" != "1" || "$ends" != "1" ]]; then
    skip "$file must contain exactly one '$AGENTS_BEGIN' line and one '$AGENTS_END' line. Fix the markers by hand (for a file with neither, add both at the top), then rerun with --force."
    rm -rf "$tmp"
    return 0
  fi

  agents_block_body "$file" > "$tmp/have"
  have_sum="$(cksum < "$tmp/have" | awk '{ print $1 }')"
  stored="$(awk -v b="$AGENTS_BEGIN" 'index($0, b) == 1 { if (match($0, /cksum=[0-9]+/)) print substr($0, RSTART + 6, RLENGTH - 6); exit }' "$file")"
  if cmp -s "$tmp/have" "$tmp/want"; then
    [[ "$stored" == "$want_sum" ]] || agents_write_block "$file" "$new_begin" "$tmp/want"
  elif [[ -n "$stored" && "$have_sum" == "$stored" ]]; then
    agents_write_block "$file" "$new_begin" "$tmp/want"
    echo "Synced the managed block in $file"
  elif [[ "$FORCE" == "1" ]]; then
    cp "$file" "${file}.bak"
    agents_write_block "$file" "$new_begin" "$tmp/want"
    echo "Backed up ${file}.bak and replaced the locally edited managed block in $file"
  else
    skip "the managed block in $file was edited locally (pass --force to replace it; move your changes into Project Notes first)."
  fi
  rm -rf "$tmp"
}

sync_wrapper_claude_bridge() {
  local file="$WRAPPER_DIR/CLAUDE.md" agents="$WRAPPER_DIR/AGENTS.md"
  if [[ -L "$file" && "$file" -ef "$agents" ]]; then
    return 0
  fi
  if [[ ! -e "$file" ]]; then
    cp "$REPO_ROOT/wrapper-template/CLAUDE.md" "$file"
    echo "Created $file (imports AGENTS.md for Claude Code)"
    return 0
  fi
  grep -Eq '^@AGENTS\.md[[:space:]]*$' "$file" && return 0
  skip "$file does not import @AGENTS.md, so Claude Code never reads AGENTS.md. Add an '@AGENTS.md' line to it by hand."
}

# The matcher of each entry in hook file $1 that registers the pre-tool-use
# gate, one per line; "*" for an entry that has none.
gate_matchers() {
  awk '
    { s = s $0 "\n" }
    END {
      for (i = 1; i <= length(s); i++) {
        c = substr(s, i, 1)
        if (c == "\"") {
          v = ""
          for (i++; i <= length(s) && (c = substr(s, i, 1)) != "\""; i++) {
            if (c == "\\") c = substr(s, ++i, 1)
            v = v c
          }
          rest = substr(s, i + 1)
          if (rest ~ /^[ \t\r\n]*:/) { key = v; if (v == "hooks") entry[d] = 1; continue }
          if (key == "matcher") matcher[d] = v
          if (key == "command" && index(v, "scripts/agent-hooks/pre-tool-use")) gate[d] = 1
        } else if (c == "{") { d++; matcher[d] = ""; entry[d] = gate[d] = 0 }
        else if (c == "}") {
          if (gate[d] && entry[d]) print (matcher[d] == "" ? "*" : matcher[d])
          else if (gate[d]) gate[d - 1] = 1
          d--
        }
      }
    }' "$1"
}

# Whether a matcher on stdin covers tool $1. A matcher made only of names and
# separators is compared exactly, any other one is a regular expression, which
# must match the whole name when $2 is "whole" (Antigravity). \w, \d and (?:
# are turned into grep -E syntax first; a matcher that still does not match,
# such as one with \w inside brackets, only has to name the kind of tool.
matcher_covers() {
  local m names='^[A-Za-z0-9_|, -]+$' js
  while IFS= read -r m; do
    [[ "$m" != "*" ]] || return 0
    js=0
    case "$m" in
      *\\* | *'(?'*)
        js=1
        m="$(printf '%s' "$m" | sed -e 's/(?:/(/g' -e 's/\\w/[[:alnum:]_]/g' -e 's/\\d/[0-9]/g')"
        ;;
    esac
    if [[ "$m" =~ $names ]]; then
      m="^($(printf '%s' "$m" | tr -s ', ' '||'))\$"
    elif [[ "${2:-}" == whole ]]; then
      m="^($m)\$"
    fi
    ! printf '%s\n' "$1" | grep -Eq -- "$m" 2>/dev/null || return 0
    [[ "$js" == 1 ]] || continue
    case "$1:$m" in *pull_request*:*pull_request* | *issue*:*issue* | *pending_review:*pending_review* | call_mcp_tool:*call_mcp_tool* | invoke_subagent:*invoke_subagent*) return 0 ;; esac
  done
  return 1
}

# Antigravity names an MCP tool call_mcp_tool, or mcp_<server>_<tool> when the
# server loads eagerly; Claude Code and Codex name it mcp__<server>__<tool>.
# Antigravity also runs invoke_subagent through the gate to block wrapper
# worktree modes.
check_gate_matcher() {
  local file="$1" src="$2" have tool prefix="mcp__github__" extra="" match=""
  [[ "$file" != */.agents/hooks.json ]] || { prefix="mcp_github_"; extra="call_mcp_tool invoke_subagent"; match="whole"; }
  gate_matchers "$src" | matcher_covers "${prefix}create_pull_request" "$match" || return 0
  have="$(gate_matchers "$file")"
  [[ -n "$have" ]] || return 0
  for tool in $extra "${prefix}"create_pull_request "${prefix}"update_pull_request "${prefix}"pull_request_review_write \
    "${prefix}"issue_write "${prefix}"add_issue_comment "${prefix}"add_comment_to_pending_review; do
    if ! printf '%s\n' "$have" | matcher_covers "$tool" "$match"; then
      if [[ "$tool" == invoke_subagent ]]; then
        skip "$file runs scripts/agent-hooks/pre-tool-use only for \"$(printf '%s' "$have" | tr '\n' ' ')\", so the gate never sees invoke_subagent Workspace modes. Set that entry's matcher to \"$(gate_matchers "$src")\" by hand."
      else
        skip "$file runs scripts/agent-hooks/pre-tool-use only for \"$(printf '%s' "$have" | tr '\n' ' ')\", so the gate never sees pull request and issue text sent through MCP tools. Set that entry's matcher to \"$(gate_matchers "$src")\" by hand."
      fi
      return 0
    fi
  done
}

sync_wrapper_hook_file() {
  local rel="$1" file="$WRAPPER_DIR/$1" src="$REPO_ROOT/wrapper-template/$1" missing="" h
  shift
  if [[ ! -e "$file" ]]; then
    mkdir -p "$(dirname "$file")"
    cp "$src" "$file"
    echo "Created $file (registers the pstack-out-of-tree hooks)"
    return 0
  fi
  cmp -s "$src" "$file" && return 0
  for h in "$@"; do
    grep -q "scripts/$h" "$file" || missing="$missing scripts/$h"
  done
  if [[ -z "$missing" ]]; then
    check_gate_matcher "$file" "$src"
    return 0
  fi
  skip "$file does not register$missing, so the wrapper rules those hooks enforce are not enforced for this harness. Add the matching entries from wrapper-template/$rel by hand."
}

install_wrapper_git_hooks() {
  local hooks_dir="$REPO_ROOT/scripts/git-hooks" current h
  if [[ ! -e "$WRAPPER_DIR/.git" ]]; then
    echo "NOTE: $WRAPPER_DIR is not a git repository yet; rerun install.sh --wrapper after git init to install its git hooks."
    return 0
  fi
  current="$(git -C "$WRAPPER_DIR" config --local --get core.hooksPath || true)"
  if [[ -n "$current" && "$current" != "$hooks_dir" ]]; then
    if [[ -d "$current" && "$(CDPATH='' cd -- "$current" && pwd -P)" == "$(CDPATH='' cd -- "$hooks_dir" && pwd -P)" ]]; then
      :
    elif [[ "$FORCE" != "1" ]]; then
      skip "$WRAPPER_DIR already sets core.hooksPath=$current (pass --force to point it at $hooks_dir)."
      return 0
    fi
  fi
  for h in "$WRAPPER_DIR"/.git/hooks/*; do
    [[ -f "$h" && "$h" != *.sample ]] || continue
    echo "WARN: $h is ignored once core.hooksPath is set; move it into a hooks directory you manage." >&2
  done
  if [[ "$current" != "$hooks_dir" ]]; then
    git -C "$WRAPPER_DIR" config --local core.hooksPath "$hooks_dir"
    echo "Set core.hooksPath: $WRAPPER_DIR -> $hooks_dir"
  fi
}

# Prefers the pstack-claude version Claude Code actually loads: the
# installPath that installed_plugins.json records, then the newest version
# under cache/, and only then a marketplaces/ clone, which can be ahead of or
# behind what is installed. Codex's plugin cache comes next, then OpenCode's
# package cache, then the copy open-pstack stages for Antigravity and the other
# harnesses.
find_check_playbooks() {
  local plugin_root="$CLAUDE_DIR/plugins" rel="skills/poteto-mode/scripts/check-playbooks.mjs" found p
  local codex_cache="${CODEX_HOME:-$HOME/.codex}/plugins/cache"
  local opencode_cache="${XDG_CACHE_HOME:-$HOME/.cache}/opencode/npm"
  local open_pstack="${XDG_DATA_HOME:-$HOME/.local/share}/open-pstack/pstack"
  if [[ -f "$plugin_root/installed_plugins.json" ]] && command -v node >/dev/null 2>&1; then
    found="$(node -e '
      const d = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
      for (const [k, v] of Object.entries(d.plugins || {})) {
        if (!k.startsWith("pstack@")) continue;
        for (const e of [].concat(v)) if (e && e.installPath) console.log(e.installPath);
      }' "$plugin_root/installed_plugins.json" 2>/dev/null \
      | while IFS= read -r p; do [[ -f "$p/$rel" ]] && printf '%s\n' "$p/$rel"; done \
      | newest_by_version)" || true
    [[ -n "$found" ]] && { printf '%s\n' "$found"; return 0; }
  fi
  for found in "$(newest_under "$plugin_root/cache" "*/$rel")" \
    "$(newest_under "$plugin_root/marketplaces" "*/$rel")" \
    "$(newest_under "$codex_cache" "*/pstack/*/$rel")" \
    "$(newest_under "$opencode_cache" "*/node_modules/pstack/plugins/pstack/$rel")"; do
    [[ -n "$found" ]] && { printf '%s\n' "$found"; return 0; }
  done
  [[ -f "$open_pstack/$rel" ]] && { printf '%s\n' "$open_pstack/$rel"; return 0; }
  return 1
}

# newest_under <dir> <find -path pattern>
newest_under() {
  [[ -d "$1" ]] || return 0
  find "$1" -path "$2" -type f 2>/dev/null | newest_by_version
}

# Pads each numeric part instead of using GNU-only `sort -V`. The version is
# the plugin folder's name, or the "version" in its package.json when the name
# holds no digit (OpenCode installs every version into a folder named pstack).
newest_by_version() {
  awk '{
    root = $0; sub("/skills/poteto-mode/scripts/check-playbooks.mjs$", "", root)
    ver = root; sub(".*/", "", ver)
    if (ver !~ /[0-9]/) {
      ver = ""
      while ((getline line < (root "/package.json")) > 0)
        if (ver == "" && match(line, /"version"[ \t]*:[ \t]*"[^"]*"/)) { ver = substr(line, RSTART, RLENGTH); sub(/^"version"[ \t]*:[ \t]*/, "", ver) }
      close(root "/package.json")
    }
    n = split(ver, part, "[^0-9]+"); key = ""; c = 0
    for (i = 1; i <= n && c < 4; i++) if (part[i] != "") { key = key sprintf("%012d", part[i]); c++ }
    for (; c < 4; c++) key = key sprintf("%012d", 0)
    print key "\t" $0
  }' | LC_ALL=C sort | tail -n 1 | cut -f 2-
}

print_pstack_note() {
  cat <<'EOF'
NOTE: michael-denyer/pstack-claude plugin not found under ~/.claude/plugins/,
~/.codex/plugins/cache/, ~/.cache/opencode/npm/ or in open-pstack's copy
(~/.local/share/open-pstack/pstack).
Install it in your runtime (e.g. Claude Code / Codex / OpenCode / Antigravity):
  Any harness:
    npx open-pstack
  Claude Code:
    /plugin marketplace add michael-denyer/pstack-claude
    /plugin install pstack@pstack-claude
  Codex:
    codex plugin marketplace add michael-denyer/pstack-claude
    codex plugin add pstack@pstack-claude
  OpenCode 2:
    opencode plugin add 'github:michael-denyer/pstack-claude#main'
Then rerun: ./overlays/pstack-out-of-tree/scripts/install.sh --check-only
EOF
}

verify_playbooks() {
  local checker="$1"
  if [[ -n "$WRAPPER_DIR" ]]; then
    if [[ -z "$(find "$WRAPPER_DIR/.agents/playbooks/" -maxdepth 1 -name '*.md' 2>/dev/null)" ]]; then
      echo "FAIL: Nothing was checked: $WRAPPER_DIR/.agents/playbooks/ has no playbooks. Link them with: $SCRIPT_DIR/install.sh --wrapper $WRAPPER_DIR" >&2
      return 1
    fi
    echo "Verifying wrapper playbooks with: $checker"
    node "$checker" "$WRAPPER_DIR"
  else
    local stage rc=0
    stage="$(mktemp -d)"
    mkdir -p "$stage/.agents"
    ln -s "$REPO_ROOT/playbooks" "$stage/.agents/playbooks"
    echo "Verifying repo playbooks with: $checker"
    node "$checker" "$stage" || rc=$?
    rm -rf "$stage"
    return "$rc"
  fi
}

if [[ -n "$WRAPPER_DIR" ]]; then
  if [[ ! -f "$WRAPPER_DIR/.pstack-wrapper" ]]; then
    echo "ERROR: '$WRAPPER_DIR/.pstack-wrapper' not found. Pass a valid wrapper repository root." >&2
    exit 2
  fi
  WRAPPER_DIR="$(CDPATH='' cd -- "$WRAPPER_DIR" && pwd)"

  if [[ "$CHECK_ONLY" == "0" ]]; then
    sync_wrapper_shims
    sync_wrapper_agents
    sync_wrapper_claude_bridge
    sync_wrapper_hook_file .claude/settings.json claude-hooks/worktree-create agent-hooks/pre-tool-use
    sync_wrapper_hook_file .codex/hooks.json agent-hooks/pre-tool-use
    sync_wrapper_hook_file .agents/hooks.json agent-hooks/pre-tool-use
    sync_wrapper_hook_file .opencode/plugins/pstack-out-of-tree.js opencode/pre-tool-use.mjs
    install_wrapper_git_hooks
    mkdir -p "$WRAPPER_DIR/.agents/playbooks"
    for pb in "$REPO_ROOT"/playbooks/*.md; do
      [[ -f "$pb" ]] || continue
      link_safe "$pb" "$WRAPPER_DIR/.agents/playbooks/$(basename "$pb")"
    done
  fi
else
  if [[ "$CHECK_ONLY" == "0" ]]; then
    # Resolve the path: through $TOOL_LINK it would make the link point at itself.
    REPO_ROOT="$(CDPATH='' cd -- "$REPO_ROOT" && pwd -P)"
    link_safe "$REPO_ROOT" "$TOOL_LINK"
  fi
fi

CHECKER="$(find_check_playbooks || true)"
if [[ -n "$CHECKER" ]]; then
  verify_playbooks "$CHECKER"
elif [[ "$CHECK_ONLY" == "1" ]]; then
  echo "FAIL: Nothing was checked: pstack-claude's check-playbooks.mjs was not found." >&2
  print_pstack_note >&2
  exit 1
else
  print_pstack_note
fi
