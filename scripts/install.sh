#!/usr/bin/env bash
set -euo pipefail

# Installs pstack-out-of-tree on the current machine (macOS or Linux/WSL2) or
# links wrapper playbooks into a specific <wrapped_target_repo>.
# Intentionally leaves pstack-claude's model/hook sheets untouched (manage those
# via pstack-claude's own /setup-pstack).
#
#   Machine setup (default):
#     1. Symlinks ~/.config/pstack-out-of-tree -> this repository root
#     2. Removes any legacy ~/.agents/playbooks/wrapper-*.md links pointing here
#     3. Verifies playbooks/ with pstack-claude's check-playbooks.mjs if installed
#
#   Wrapper setup (--wrapper <dir>), safe to rerun after updating this repo:
#     1. Verifies <dir>/.pstack-wrapper exists (fail-closed)
#     2. Syncs wrapper-template/scripts/* shims into <dir>/scripts/, removes
#        replaced shims, syncs the managed block of <dir>/AGENTS.md, makes
#        <dir>/CLAUDE.md import @AGENTS.md, and warns about stale references
#     3. Registers the harness hooks: creates <dir>/.claude/settings.json
#        (WorktreeCreate and PreToolUse), <dir>/.codex/hooks.json and
#        <dir>/.agents/hooks.json (PreToolUse), or reports one without them, and
#        points the wrapper's core.hooksPath at scripts/git-hooks to block
#        `git worktree add` of the wrapper repository
#     4. Symlinks playbooks/wrapper-*.md -> <dir>/.agents/playbooks/
#     5. Verifies <dir> with pstack-claude's check-playbooks.mjs if installed

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
TOOL_LINK="$CONFIG_HOME/pstack-out-of-tree"
LEGACY_AGENTS_PLAYBOOKS_DIR="$HOME/.agents/playbooks"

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
      echo "SKIP: $dst exists and is not a symlink (pass --force to replace)." >&2
      return 1
    fi
  else
    ln -s "$src" "$dst"
    echo "Linked: $dst -> $src"
  fi
}

cleanup_legacy_global_playbooks() {
  [[ -d "$LEGACY_AGENTS_PLAYBOOKS_DIR" ]] || return 0
  local dst target
  for pb in "$REPO_ROOT"/playbooks/*.md; do
    [[ -f "$pb" ]] || continue
    dst="$LEGACY_AGENTS_PLAYBOOKS_DIR/$(basename "$pb")"
    if [[ -L "$dst" ]]; then
      target="$(readlink "$dst")"
      if [[ "$target" == "$pb" || "$target" == "$REPO_ROOT/playbooks/"* ]]; then
        rm -f "$dst"
        echo "Removed legacy global link: $dst (playbooks now live per-wrapper in .agents/playbooks/)"
      fi
    fi
  done
}

# Shims replaced in this repository, as "<old shim> <replacement shim>" pairs:
# guardrail-runner was renamed, and cleanliness-gate.sh merged into it.
REPLACED_SHIMS="guardrail-runner guardrail-runner.sh cleanliness-gate.sh guardrail-runner.sh"
SYNC_SKIPPED="0"

# Shims carry no per-wrapper content, so this repository owns them.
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
        echo "SKIP: $dst differs from wrapper-template/scripts/$name (pass --force to replace)." >&2
        SYNC_SKIPPED="1"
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

remove_replaced_shims() {
  local old new old_path
  set -- $REPLACED_SHIMS
  while [[ $# -ge 2 ]]; do
    old="$1"; new="$2"; shift 2
    old_path="$WRAPPER_DIR/scripts/$old"
    [[ -f "$old_path" ]] || continue
    if grep -Fqx "exec \"\$ROOT/scripts/$old\" \"\$@\"" "$old_path"; then
      rm -f "$old_path"
      echo "Removed replaced shim: $old_path (use scripts/$new)"
    else
      echo "WARN: $old_path is not a pstack-out-of-tree shim; left in place. Use scripts/$new instead." >&2
    fi
  done
}

warn_stale_shim_references() {
  local old new hits f
  set -- $REPLACED_SHIMS
  while [[ $# -ge 2 ]]; do
    old="$1"; new="$2"; shift 2
    hits=""
    for f in "$WRAPPER_DIR"/AGENTS.md "$WRAPPER_DIR"/CLAUDE.md "$WRAPPER_DIR"/guardrails/*.md "$WRAPPER_DIR"/guardrails/*.yaml; do
      [[ -f "$f" ]] || continue
      hits="$hits$(grep -nE "scripts/$old([^.]|\$)" "$f" 2>/dev/null | sed "s#^#  ${f#"$WRAPPER_DIR"/}:#" || true)"$'\n'
    done
    if [[ -n "${hits//$'\n'/}" ]]; then
      echo "WARN: scripts/$old is replaced by scripts/$new. Update these references:" >&2
      printf '%s' "$hits" | grep -v '^$' >&2
    fi
  done
}

# The wrapper AGENTS.md has a block owned by this repository, between the
# begin/end markers, and Project Notes owned by the wrapper. Only the block is
# rewritten from wrapper-template/AGENTS.md. The begin marker records the
# block's cksum, so an edited block is kept unless --force.
AGENTS_BEGIN='<!-- pstack-out-of-tree:begin'
AGENTS_END='<!-- pstack-out-of-tree:end -->'

agents_marker_count() {
  awk -v m="$1" 'index($0, m) == 1 { n++ } END { print n + 0 }' "$2"
}

agents_block_body() {
  awk -v b="$AGENTS_BEGIN" -v e="$AGENTS_END" 'index($0, e) == 1 { inside = 0 } inside { print } index($0, b) == 1 { inside = 1 }' "$1"
}

agents_write_block() {
  # agents_write_block <file> <begin line> <body file>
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
    echo "SKIP: target_repo is not set in $WRAPPER_DIR/.pstack-wrapper; AGENTS.md not synced." >&2
    SYNC_SKIPPED="1"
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
  if [[ "$begins" == "0" && "$ends" == "0" ]]; then
    if [[ "$FORCE" != "1" ]]; then
      echo "SKIP: $file predates the managed block. Rerun with --force to put the block at the top and keep your current text below it as Legacy Notes (backed up as AGENTS.md.bak)." >&2
      SYNC_SKIPPED="1"
    else
      cp "$file" "${file}.bak"
      cp "$tmp/template" "$tmp/new"
      agents_write_block "$tmp/new" "$new_begin" "$tmp/want"
      {
        cat "$tmp/new"
        printf '\n## Legacy Notes\n\nYour previous AGENTS.md, kept by `install.sh --wrapper --force`. Move what still matters into Project Notes, then delete this section.\n\n'
        cat "${file}.bak"
      } > "$file"
      echo "Backed up ${file}.bak and added the managed block to $file (old text kept under Legacy Notes)"
    fi
    rm -rf "$tmp"
    return 0
  fi
  if [[ "$begins" != "1" || "$ends" != "1" ]]; then
    echo "SKIP: $file must contain exactly one '$AGENTS_BEGIN' line and one '$AGENTS_END' line; fix the markers by hand." >&2
    SYNC_SKIPPED="1"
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
    echo "SKIP: the managed block in $file was edited locally (pass --force to replace it; move your changes into Project Notes first)." >&2
    SYNC_SKIPPED="1"
  fi
  rm -rf "$tmp"
}

# Claude Code reads CLAUDE.md, not AGENTS.md, so a wrapper's CLAUDE.md must
# import @AGENTS.md (or be a symlink to it). Other @ imports, such as the one
# /pstack:setup-pstack appends, are kept.
sync_wrapper_claude_bridge() {
  local file="$WRAPPER_DIR/CLAUDE.md" agents="$WRAPPER_DIR/AGENTS.md" imports
  if [[ -L "$file" && "$file" -ef "$agents" ]]; then
    return 0
  fi
  if [[ ! -e "$file" ]]; then
    cp "$REPO_ROOT/wrapper-template/CLAUDE.md" "$file"
    echo "Created $file (imports AGENTS.md for Claude Code)"
    return 0
  fi
  grep -Eq '^@AGENTS\.md[[:space:]]*$' "$file" && return 0
  if [[ "$FORCE" != "1" ]]; then
    echo "SKIP: $file does not import @AGENTS.md, so Claude Code never reads AGENTS.md. Rerun with --force to make it '@AGENTS.md' plus its other @ imports and keep its current text under Legacy Notes in AGENTS.md (backed up as CLAUDE.md.bak)." >&2
    SYNC_SKIPPED="1"
    return 0
  fi
  cp "$file" "${file}.bak"
  imports="$(grep -E '^@[^[:space:]]+[[:space:]]*$' "${file}.bak" || true)"
  {
    printf '@AGENTS.md\n'
    [[ -z "$imports" ]] || printf '\n%s\n' "$imports"
  } > "$file"
  {
    printf '\n## Legacy Notes (from CLAUDE.md)\n\nYour previous CLAUDE.md, kept by `install.sh --wrapper --force`. Move what still matters into Project Notes, then delete this section.\n\n'
    grep -Ev '^@[^[:space:]]+[[:space:]]*$' "${file}.bak" || true
  } >> "$agents"
  echo "Backed up ${file}.bak, made $file import @AGENTS.md, and kept its old text under Legacy Notes in $agents"
}

# Hook files register this repository's hooks with each harness: Claude Code's
# WorktreeCreate hook (Agent isolation runs `git worktree add` with git hooks
# disabled, so only it can stop a worktree of the wrapper) and the PreToolUse
# gate for Claude Code, Codex and Antigravity. A wrapper may keep its own hooks
# in these files, and this script cannot merge JSON portably, so a file is
# created when missing, replaced only while it is an unedited older template
# (listed by cksum below), and otherwise reported, never rewritten.
OLD_HOOK_FILES=".claude/settings.json=3753776269"

sync_wrapper_hook_file() {
  # sync_wrapper_hook_file <path in the wrapper> <hook script>...
  local rel="$1" file="$WRAPPER_DIR/$1" src="$REPO_ROOT/wrapper-template/$1" sum missing="" h
  shift
  if [[ ! -e "$file" ]]; then
    mkdir -p "$(dirname "$file")"
    cp "$src" "$file"
    echo "Created $file (registers the pstack-out-of-tree hooks)"
    return 0
  fi
  cmp -s "$src" "$file" && return 0
  sum="$(cksum < "$file" | awk '{ print $1 }')"
  case " $OLD_HOOK_FILES " in
    *" $rel=$sum "*)
      cp "$src" "$file"
      echo "Updated $file to the current wrapper-template/$rel"
      return 0
      ;;
  esac
  for h in "$@"; do
    grep -q "scripts/$h" "$file" || missing="$missing scripts/$h"
  done
  [[ -z "$missing" ]] && return 0
  echo "SKIP: $file does not register$missing, so the wrapper rules those hooks enforce are not enforced for this harness. Add the matching entries from wrapper-template/$rel by hand." >&2
  SYNC_SKIPPED="1"
}

# The wrapper's local git config points core.hooksPath at this repository's
# scripts/git-hooks, so hook fixes reach every wrapper without another sync.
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
      echo "SKIP: $WRAPPER_DIR already sets core.hooksPath=$current (pass --force to point it at $hooks_dir)." >&2
      SYNC_SKIPPED="1"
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
# behind what is installed. Versions compare numerically, so 0.9.146 beats
# 0.9.99.
find_check_playbooks() {
  local plugin_root="$CLAUDE_DIR/plugins" rel="skills/poteto-mode/scripts/check-playbooks.mjs" found p
  [[ -d "$plugin_root" ]] || return 1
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
  for p in cache marketplaces; do
    [[ -d "$plugin_root/$p" ]] || continue
    found="$(find "$plugin_root/$p" -path "*/$rel" -type f 2>/dev/null | newest_by_version)" || true
    [[ -n "$found" ]] && { printf '%s\n' "$found"; return 0; }
  done
  return 1
}

# Reads checker paths on stdin and prints the one whose plugin directory name
# (cache/<marketplace>/<plugin>/<version>/skills/...) is the highest version.
# Pads each numeric part instead of using GNU-only `sort -V`.
newest_by_version() {
  awk '{
    root = $0; sub("/skills/poteto-mode/scripts/check-playbooks.mjs$", "", root)
    ver = root; sub(".*/", "", ver)
    n = split(ver, part, "[^0-9]+"); key = ""; c = 0
    for (i = 1; i <= n && c < 4; i++) if (part[i] != "") { key = key sprintf("%012d", part[i]); c++ }
    for (; c < 4; c++) key = key sprintf("%012d", 0)
    print key "\t" $0
  }' | LC_ALL=C sort | tail -n 1 | cut -f 2-
}

verify_playbooks() {
  local checker="$1"
  if [[ -n "$WRAPPER_DIR" ]]; then
    echo "Verifying wrapper playbooks with: $checker"
    node "$checker" "$WRAPPER_DIR"
  else
    # Verify this repo's playbooks/ in an isolated staging dir without touching ~/.agents/playbooks/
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
    remove_replaced_shims
    sync_wrapper_agents
    sync_wrapper_claude_bridge
    sync_wrapper_hook_file .claude/settings.json claude-hooks/worktree-create agent-hooks/pre-tool-use
    sync_wrapper_hook_file .codex/hooks.json agent-hooks/pre-tool-use
    sync_wrapper_hook_file .agents/hooks.json agent-hooks/pre-tool-use
    warn_stale_shim_references
    install_wrapper_git_hooks
    mkdir -p "$WRAPPER_DIR/.agents/playbooks"
    for pb in "$REPO_ROOT"/playbooks/*.md; do
      [[ -f "$pb" ]] || continue
      link_safe "$pb" "$WRAPPER_DIR/.agents/playbooks/$(basename "$pb")"
    done
  fi
else
  if [[ "$CHECK_ONLY" == "0" ]]; then
    link_safe "$REPO_ROOT" "$TOOL_LINK"
    cleanup_legacy_global_playbooks
  fi
fi

CHECKER="$(find_check_playbooks || true)"
if [[ -n "$CHECKER" ]]; then
  verify_playbooks "$CHECKER"
else
  cat <<'EOF'
NOTE: michael-denyer/pstack-claude plugin not found under ~/.claude/plugins/.
Install it in your runtime (e.g. Claude Code / Codex / Antigravity):
  Claude Code:
    /plugin marketplace add michael-denyer/pstack-claude
    /plugin install pstack@pstack-claude
Then rerun: ./scripts/install.sh --check-only
EOF
fi

if [[ "$SYNC_SKIPPED" == "1" ]]; then
  echo "FAIL: Some wrapper files or settings were not updated. Review the SKIP lines above: most are fixed by rerunning with --force, and the rest name the edit to make." >&2
  exit 1
fi
