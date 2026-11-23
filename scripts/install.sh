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
#        replaced shims, and warns about stale references
#     3. Points the wrapper's core.hooksPath at scripts/git-hooks (blocks
#        worktrees of the wrapper repository itself)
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

find_check_playbooks() {
  local plugin_root="$CLAUDE_DIR/plugins"
  [[ -d "$plugin_root" ]] || return 1
  find "$plugin_root" -path '*/skills/poteto-mode/scripts/check-playbooks.mjs' -type f 2>/dev/null \
    | LC_ALL=C sort \
    | tail -n 1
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
  echo "FAIL: Some wrapper files or settings were not updated. Review the SKIP lines above, then rerun with --force." >&2
  exit 1
fi
