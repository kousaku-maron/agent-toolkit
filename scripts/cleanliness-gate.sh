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

A path the team already owns (for example its own .agents/) may be edited only
when ./guardrails/exceptions.yaml lists that exact path under
rule "cleanliness-gate" with reason, approved_by, and an unexpired expires.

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

FORBIDDEN_REGEX='^(\.pstack-wrapper|\.pstack-out-of-tree|\.my_pstack_wrapped_repo|\.agents/|\.audit/|guardrails/|decisions\.tsv$|todo\.md$|\.claude/pstack-models\.md$|\.claude/skills/(verify|formal-))|(^|/)(cleanliness-gate\.sh|guardrail-runner(\.sh)?)$'  # check-repo: allow-sheet-ref (reason: blocks the sheet from entering the team repo, never writes it; approved: PR #5; expires: 2027-11-23)

VIOLATIONS=()
EXCEPTED=()
IGNORED_EXCEPTIONS=()
EXCEPTIONS_FILE="./guardrails/exceptions.yaml"
TODAY="$(date +%Y-%m-%d)"
ALLOWED_PATHS=""

# Human-approved, time-boxed exceptions: exact paths only, never prefixes.
trim_yaml_value() {
  local v="$1"
  v="${v#"${v%%[![:space:]]*}"}"
  v="${v%"${v##*[![:space:]]}"}"
  v="${v#\"}"; v="${v%\"}"
  v="${v#\'}"; v="${v%\'}"
  printf '%s' "$v"
}

E_RULE=""; E_PATH=""; E_REASON=""; E_APPROVED=""; E_EXPIRES=""
flush_exception() {
  if [[ "$E_RULE" == "cleanliness-gate" && -n "$E_PATH" ]]; then
    if [[ -z "$E_REASON" || -z "$E_APPROVED" || -z "$E_EXPIRES" ]]; then
      IGNORED_EXCEPTIONS+=("$E_PATH (needs reason, approved_by, and expires)")
    elif [[ ! "$E_EXPIRES" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ || "$E_EXPIRES" < "$TODAY" ]]; then
      IGNORED_EXCEPTIONS+=("$E_PATH (expired or invalid expires: $E_EXPIRES)")
    else
      ALLOWED_PATHS="$ALLOWED_PATHS$E_PATH"$'\n'
    fi
  fi
  E_RULE=""; E_PATH=""; E_REASON=""; E_APPROVED=""; E_EXPIRES=""
}

if [[ -f "$EXCEPTIONS_FILE" ]]; then
  YAML_KEY_RE='^[[:space:]]*(-[[:space:]]+)?([a-z_]+):[[:space:]]*(.*)$'
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    [[ "$line" =~ $YAML_KEY_RE ]] || continue
    [[ -n "${BASH_REMATCH[1]}" ]] && flush_exception
    key="${BASH_REMATCH[2]}"
    value="$(trim_yaml_value "${BASH_REMATCH[3]}")"
    case "$key" in
      rule) E_RULE="$value" ;;
      path) E_PATH="$value" ;;
      reason) E_REASON="$value" ;;
      approved_by) E_APPROVED="$value" ;;
      expires) E_EXPIRES="$value" ;;
    esac
  done < "$EXCEPTIONS_FILE"
  flush_exception
fi

is_excepted() {
  local allowed
  while IFS= read -r allowed; do
    [[ -n "$allowed" && "$allowed" == "$1" ]] && return 0
  done <<< "$ALLOWED_PATHS"
  return 1
}

record_forbidden() {
  # record_forbidden <path> <where>
  if is_excepted "$1"; then
    EXCEPTED+=("$2: $1")
  else
    VIOLATIONS+=("$2: $1")
  fi
}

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
    record_forbidden "$path" "working-tree"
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
        record_forbidden "$path" "committed ($MERGE_BASE..HEAD)"
      fi
    done < <(git -C "$TARGET" diff --name-only "$MERGE_BASE" HEAD)
  fi
fi

if [[ ${#IGNORED_EXCEPTIONS[@]} -gt 0 ]]; then
  echo "NOTE: Ignored cleanliness-gate exceptions in $EXCEPTIONS_FILE:" >&2
  printf '  - %s\n' "${IGNORED_EXCEPTIONS[@]}" >&2
fi

if [[ ${#EXCEPTED[@]} -gt 0 ]]; then
  echo "NOTE: Allowed by human-approved exceptions in $EXCEPTIONS_FILE:"
  printf '  - %s\n' "${EXCEPTED[@]}"
fi

if [[ ${#VIOLATIONS[@]} -gt 0 ]]; then
  echo "FAIL: Bot/wrapper pollution detected inside $TARGET:" >&2
  printf '  - %s\n' "${VIOLATIONS[@]}" >&2
  echo "If the task explicitly requires editing a team-owned path above, stop and ask the human." >&2
  echo "Only after explicit approval, add a rule \"cleanliness-gate\" entry with that exact path," >&2
  echo "reason, approved_by, and expires to $EXCEPTIONS_FILE (wrapper AGENTS.md rule 8)." >&2
  exit 1
fi

echo "PASS: cleanliness-gate ($TARGET is clean of wrapper/bot artifacts)"
