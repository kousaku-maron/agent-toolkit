#!/usr/bin/env bash
set -euo pipefail

# Scaffolds a new <wrapped_target_repo> from wrapper-template/.

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
TEMPLATE_DIR="$REPO_ROOT/wrapper-template"

usage() {
  cat <<'EOF'
Usage: init-wrapper.sh <wrapper-dir> <target-repo-name> [--clone <git-url>] [--no-git-init]

Creates a new private wrapper repository directory configured for <target-repo-name>.

Arguments:
  <wrapper-dir>        Path to the new wrapper directory (must not exist or must be empty)
  <target-repo-name>   Subdirectory name of the wrapped team repository (e.g. my-app)

Options:
  --clone <git-url>    Clone the team repository into <wrapper-dir>/<target-repo-name>
  --no-git-init        Do not run `git init` in <wrapper-dir>
  -h, --help           Show this help
EOF
}

WRAPPER_DIR=""
TARGET_REPO=""
CLONE_URL=""
DO_GIT_INIT="1"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --clone)
      [[ $# -ge 2 ]] || { echo "ERROR: --clone requires a URL" >&2; exit 2; }
      CLONE_URL="$2"
      shift 2
      ;;
    --no-git-init)
      DO_GIT_INIT="0"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "ERROR: Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [[ -z "$WRAPPER_DIR" ]]; then
        WRAPPER_DIR="$1"
      elif [[ -z "$TARGET_REPO" ]]; then
        TARGET_REPO="$1"
      else
        echo "ERROR: Unexpected argument: $1" >&2
        usage >&2
        exit 2
      fi
      shift
      ;;
  esac
done

if [[ -z "$WRAPPER_DIR" || -z "$TARGET_REPO" ]]; then
  usage >&2
  exit 2
fi

if [[ "$TARGET_REPO" == *"/"* || "$TARGET_REPO" == "." || "$TARGET_REPO" == ".." ]]; then
  echo "ERROR: <target-repo-name> must be a simple directory name (got '$TARGET_REPO')." >&2
  exit 2
fi

if [[ -e "$WRAPPER_DIR" ]]; then
  if [[ ! -d "$WRAPPER_DIR" ]] || [[ -n "$(ls -A "$WRAPPER_DIR")" ]]; then
    echo "ERROR: '$WRAPPER_DIR' already exists and is not empty. Refusing to overwrite." >&2
    exit 1
  fi
fi

mkdir -p "$WRAPPER_DIR"
cp -R "$TEMPLATE_DIR"/. "$WRAPPER_DIR"/

# Substitute __TARGET_REPO__ portably across macOS and Linux
for rel in ".pstack-wrapper" ".gitignore" "AGENTS.md"; do
  file="$WRAPPER_DIR/$rel"
  tmp="$(mktemp)"
  awk -v repo="$TARGET_REPO" '{ gsub(/__TARGET_REPO__/, repo); print }' "$file" > "$tmp"
  mv "$tmp" "$file"
done

chmod +x "$WRAPPER_DIR/scripts/cleanliness-gate.sh" "$WRAPPER_DIR/scripts/guardrail-runner.sh"

mkdir -p \
  "$WRAPPER_DIR/guardrails/scope1-diff" \
  "$WRAPPER_DIR/guardrails/scope2-cochange" \
  "$WRAPPER_DIR/guardrails/scope3-impact" \
  "$WRAPPER_DIR/guardrails/scope4-invariants" \
  "$WRAPPER_DIR/.claude/skills" \
  "$WRAPPER_DIR/artifacts" \
  "$WRAPPER_DIR/worktrees"

for d in scope1-diff scope2-cochange scope3-impact scope4-invariants; do
  touch "$WRAPPER_DIR/guardrails/$d/.gitkeep"
done

# Link wrapper playbooks locally inside <wrapper-dir>/.agents/playbooks/ (gitignored)
"$SCRIPT_DIR/install.sh" --wrapper "$WRAPPER_DIR"

if [[ "$DO_GIT_INIT" == "1" ]]; then
  git -C "$WRAPPER_DIR" init -q
fi

if [[ -n "$CLONE_URL" ]]; then
  git clone "$CLONE_URL" "$WRAPPER_DIR/$TARGET_REPO"
fi

cat <<EOF
Initialized wrapper repository: $WRAPPER_DIR
  - Marker:      $WRAPPER_DIR/.pstack-wrapper (target_repo=$TARGET_REPO)
  - Playbooks:   $WRAPPER_DIR/.agents/playbooks/ (linked, gitignored)
  - Ignored:     /$TARGET_REPO/, /.agents/playbooks/, /worktrees/, /artifacts/
  - Next steps:
      1. Fill in build/test/lint commands and high-risk paths in $WRAPPER_DIR/AGENTS.md
      2. If not cloned yet: git clone <team-repo-url> "$WRAPPER_DIR/$TARGET_REPO"
      3. Launch your coding agent from $WRAPPER_DIR (never from inside $TARGET_REPO or worktrees/)
      4. Optional (Claude Code): run /pstack:setup-pstack (project sheet -> session hook: on) if your global session hook is off
      5. On another machine after cloning this wrapper: ~/.config/pstack-out-of-tree/scripts/install.sh --wrapper .
EOF
