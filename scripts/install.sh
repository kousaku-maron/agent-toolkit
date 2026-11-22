#!/usr/bin/env bash
set -euo pipefail

# Installs pstack-out-of-tree on the current machine (macOS or Linux/WSL2) or
# links wrapper playbooks into a specific <wrapped_target_repo>:
#
#   Machine setup (default):
#     1. Symlinks ~/.config/pstack-out-of-tree -> this repository root
#     2. Removes any legacy ~/.agents/playbooks/wrapper-*.md links pointing here
#     3. Seeds ~/.claude/pstack-models.md (session hook: off) if absent
#     4. Verifies playbooks/ with pstack-claude's check-playbooks.mjs if installed
#
#   Wrapper setup (--wrapper <dir>):
#     1. Verifies <dir>/.pstack-wrapper exists (fail-closed)
#     2. Symlinks playbooks/wrapper-*.md -> <dir>/.agents/playbooks/
#     3. Verifies <dir> with pstack-claude's check-playbooks.mjs if installed

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
TOOL_LINK="$CONFIG_HOME/pstack-out-of-tree"
LEGACY_AGENTS_PLAYBOOKS_DIR="$HOME/.agents/playbooks"

FORCE="0"
CHECK_ONLY="0"
SKIP_MODELS="0"
WRAPPER_DIR=""

usage() {
  cat <<'EOF'
Usage: install.sh [options]

Options:
  --wrapper <dir>  Link wrapper-*.md playbooks into <dir>/.agents/playbooks/
                   (isolated to that wrapper repo; leaves non-wrapper repos untouched)
  --force          Replace existing non-symlink files (backing them up as *.bak)
  --check-only     Only run pstack-claude's check-playbooks.mjs verification
  --no-models      Do not create or update ~/.claude/pstack-models.md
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
    --no-models) SKIP_MODELS="1"; shift ;;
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

    if [[ "$SKIP_MODELS" == "0" ]]; then
      mkdir -p "$CLAUDE_DIR"
      MODELS_DST="$CLAUDE_DIR/pstack-models.md"
      if [[ ! -e "$MODELS_DST" || "$FORCE" == "1" ]]; then
        [[ -e "$MODELS_DST" ]] && mv "$MODELS_DST" "${MODELS_DST}.bak"
        cp "$REPO_ROOT/config/pstack-models.md" "$MODELS_DST"
        echo "Wrote: $MODELS_DST (session hook: off for non-wrapper repos)"
      else
        echo "Kept existing: $MODELS_DST (pass --force to overwrite; set 'session hook: off' to keep non-wrapper repos plain)"
      fi

      CLAUDE_MD="$CLAUDE_DIR/CLAUDE.md"
      if [[ ! -f "$CLAUDE_MD" ]] || ! grep -Fq "pstack-models.md" "$CLAUDE_MD"; then
        echo "NOTE: Add '@$MODELS_DST' to $CLAUDE_MD (or run /pstack:setup-pstack) so Claude Code loads your global model sheet."
      fi
    fi
  fi
fi

CHECKER="$(find_check_playbooks || true)"
if [[ -n "$CHECKER" ]]; then
  verify_playbooks "$CHECKER"
else
  cat <<'EOF'
NOTE: michael-denyer/pstack-claude plugin not found under ~/.claude/plugins/.
Install it inside Claude Code:
  /plugin marketplace add michael-denyer/pstack-claude
  /plugin install pstack@pstack-claude
Then rerun: ./scripts/install.sh --check-only
EOF
fi
