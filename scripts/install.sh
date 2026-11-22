#!/usr/bin/env bash
set -euo pipefail

# Installs pstack-out-of-tree overlays on the current machine (macOS or Linux/WSL2):
#   1. Symlinks ~/.config/pstack-out-of-tree -> this repository root
#   2. Symlinks playbooks/wrapper-*.md -> ~/.agents/playbooks/
#   3. Seeds ~/.claude/pstack-models.md from config/pstack-models.md if absent
#   4. Runs pstack-claude's check-playbooks.mjs if the plugin is installed

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
TOOL_LINK="$CONFIG_HOME/pstack-out-of-tree"
AGENTS_PLAYBOOKS_DIR="$HOME/.agents/playbooks"

FORCE="0"
CHECK_ONLY="0"
SKIP_MODELS="0"

usage() {
  cat <<'EOF'
Usage: install.sh [--force] [--check-only] [--no-models]

Options:
  --force       Replace existing non-symlink files (backing them up as *.bak)
  --check-only  Only run pstack-claude's check-playbooks.mjs verification
  --no-models   Do not create or update ~/.claude/pstack-models.md
  -h, --help    Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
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

find_check_playbooks() {
  local plugin_root="$CLAUDE_DIR/plugins"
  [[ -d "$plugin_root" ]] || return 1
  find "$plugin_root" -path '*/skills/poteto-mode/scripts/check-playbooks.mjs' -type f 2>/dev/null \
    | LC_ALL=C sort \
    | tail -n 1
}

if [[ "$CHECK_ONLY" == "0" ]]; then
  link_safe "$REPO_ROOT" "$TOOL_LINK"

  mkdir -p "$AGENTS_PLAYBOOKS_DIR"
  for pb in "$REPO_ROOT"/playbooks/*.md; do
    [[ -f "$pb" ]] || continue
    link_safe "$pb" "$AGENTS_PLAYBOOKS_DIR/$(basename "$pb")"
  done

  if [[ "$SKIP_MODELS" == "0" ]]; then
    mkdir -p "$CLAUDE_DIR"
    MODELS_DST="$CLAUDE_DIR/pstack-models.md"
    if [[ ! -e "$MODELS_DST" || "$FORCE" == "1" ]]; then
      [[ -e "$MODELS_DST" ]] && mv "$MODELS_DST" "${MODELS_DST}.bak"
      cp "$REPO_ROOT/config/pstack-models.md" "$MODELS_DST"
      echo "Wrote: $MODELS_DST"
    else
      echo "Kept existing: $MODELS_DST (pass --force to overwrite)"
    fi

    CLAUDE_MD="$CLAUDE_DIR/CLAUDE.md"
    if [[ ! -f "$CLAUDE_MD" ]] || ! grep -Fq "pstack-models.md" "$CLAUDE_MD"; then
      echo "NOTE: Add '@$MODELS_DST' to $CLAUDE_MD (or run /pstack:setup-pstack) so Claude Code loads your model sheet."
    fi
  fi
fi

CHECKER="$(find_check_playbooks || true)"
if [[ -n "$CHECKER" ]]; then
  echo "Verifying playbooks with: $CHECKER"
  node "$CHECKER" "$HOME"
else
  cat <<'EOF'
NOTE: michael-denyer/pstack-claude plugin not found under ~/.claude/plugins/.
Install it inside Claude Code:
  /plugin marketplace add michael-denyer/pstack-claude
  /plugin install pstack@pstack-claude
Then rerun: ./scripts/install.sh --check-only
EOF
fi
