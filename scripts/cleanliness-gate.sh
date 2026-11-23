#!/usr/bin/env bash
set -euo pipefail

# Layer 2 cleanliness gate: verifies zero bot/wrapper pollution inside the
# target team repository (or one of its worktrees).
# Must be executed from a <wrapped_target_repo> root containing ./.pstack-wrapper.

usage() {
  cat <<'EOF'
Usage: cleanliness-gate.sh [--target <path>] [--base <ref>]

Checks the target team repository (or worktree) for accidentally created,
staged, or committed bot/wrapper files.

Options:
  --target <path>   Path to target repo or worktree (default: ./<target_repo> from ./.pstack-wrapper)
  --base <ref>      Also inspect committed paths in <base>...HEAD
  -h, --help        Show this help
EOF
}

if [[ ! -f "./.pstack-wrapper" ]]; then
  echo "FAIL: ./.pstack-wrapper not found in $(pwd). Run from a wrapper repository root." >&2
  exit 2
fi

read_target_repo() {
  awk -F= '/^[[:space:]]*target_repo[[:space:]]*=/{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $2); print $2; exit}' ./.pstack-wrapper
}

TARGET=""
BASE_REF=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      [[ $# -ge 2 ]] || { echo "FAIL: --target requires a value" >&2; exit 2; }
      TARGET="$2"
      shift 2
      ;;
    --base)
      [[ $# -ge 2 ]] || { echo "FAIL: --base requires a value" >&2; exit 2; }
      BASE_REF="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "FAIL: Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$TARGET" ]]; then
  DEFAULT_REPO="$(read_target_repo)"
  if [[ -z "$DEFAULT_REPO" ]]; then
    echo "FAIL: target_repo is not set in ./.pstack-wrapper and --target was omitted." >&2
    exit 2
  fi
  TARGET="./$DEFAULT_REPO"
fi

if ! git -C "$TARGET" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "FAIL: '$TARGET' is not a valid git working tree." >&2
  exit 2
fi

FORBIDDEN_REGEX='^(\.pstack-wrapper|\.pstack-out-of-tree|\.my_pstack_wrapped_repo|\.agents/|\.audit/|guardrails/|decisions\.tsv$|todo\.md$|\.claude/pstack-models\.md$|\.claude/skills/(verify|formal-))|(^|/)(cleanliness-gate\.sh|guardrail-runner)$'  # check-repo: allow-sheet-ref (reason: blocks the sheet from entering the team repo, never writes it; approved: PR #5; expires: 2027-11-23)

VIOLATIONS=()

# 1. Check untracked, modified, and staged files in working tree
while IFS= read -r line; do
  [[ -z "$line" ]] && continue
  # Strip 2-char status + space; handle renames ("old -> new")
  path="${line:3}"
  if [[ "$path" == *" -> "* ]]; then
    path="${path##* -> }"
  fi
  path="${path%\"}"
  path="${path#\"}"
  if [[ "$path" =~ $FORBIDDEN_REGEX ]]; then
    VIOLATIONS+=("working-tree: $path")
  fi
done < <(git -C "$TARGET" status --porcelain --untracked-files=all)

# 2. Check committed files against base ref (if provided or resolvable)
if [[ -z "$BASE_REF" ]]; then
  if git -C "$TARGET" rev-parse --verify origin/HEAD >/dev/null 2>&1; then
    BASE_REF="origin/HEAD"
  fi
fi

if [[ -n "$BASE_REF" ]] && git -C "$TARGET" rev-parse --verify "$BASE_REF" >/dev/null 2>&1 && git -C "$TARGET" rev-parse --verify HEAD >/dev/null 2>&1; then
  MERGE_BASE="$(git -C "$TARGET" merge-base "$BASE_REF" HEAD 2>/dev/null || true)"
  if [[ -n "$MERGE_BASE" ]]; then
    while IFS= read -r path; do
      [[ -z "$path" ]] && continue
      if [[ "$path" =~ $FORBIDDEN_REGEX ]]; then
        VIOLATIONS+=("committed ($MERGE_BASE..HEAD): $path")
      fi
    done < <(git -C "$TARGET" diff --name-only "$MERGE_BASE" HEAD)
  fi
fi

if [[ ${#VIOLATIONS[@]} -gt 0 ]]; then
  echo "FAIL: Bot/wrapper pollution detected inside $TARGET:" >&2
  printf '  - %s\n' "${VIOLATIONS[@]}" >&2
  exit 1
fi

echo "PASS: cleanliness-gate ($TARGET is clean of wrapper/bot artifacts)"
