#!/usr/bin/env bash
set -euo pipefail

UPSTREAM_REPO="https://github.com/cursor/plugins.git"
UPSTREAM_BRANCH="main"
UPSTREAM_SUBDIR="pstack"
TRACKING_BRANCH="upstream-pstack"
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: scripts/sync-upstream-pstack.sh [--dry-run] [--help]

Syncs the latest cursor/plugins/pstack snapshot onto the local `upstream-pstack`
tracking branch so you can 3-way merge it into `main` (`git merge upstream-pstack`).

Options:
  --dry-run   Fetch upstream metadata and compare against the latest tracking commit
              without modifying any branches or files.
  --help      Show this help message.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

if ! git show-ref --verify --quiet "refs/heads/${TRACKING_BRANCH}"; then
  echo "Error: local branch '${TRACKING_BRANCH}' does not exist." >&2
  echo "Create it from origin/${TRACKING_BRANCH}: git branch ${TRACKING_BRANCH} origin/${TRACKING_BRANCH}" >&2
  exit 1
fi

ORIGINAL_BRANCH="$(git symbolic-ref --short HEAD 2>/dev/null || git rev-parse HEAD)"

if [[ "$DRY_RUN" -eq 0 ]]; then
  if [[ -n "$(git status --porcelain)" ]]; then
    echo "Error: working tree is not clean. Commit or stash changes before syncing." >&2
    exit 1
  fi
fi

LAST_MSG="$(git log -1 --format=%B "$TRACKING_BRANCH")"
LAST_SHA="$(printf '%s\n' "$LAST_MSG" | sed -n 's|.*cursor/plugins/tree/\([0-9a-f]\{7,40\}\)/pstack.*|\1|p' | head -n 1)"

TMP_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

echo "Fetching latest ${UPSTREAM_REPO} (${UPSTREAM_BRANCH}:${UPSTREAM_SUBDIR})..."
git clone --quiet --depth=1 --filter=blob:none --sparse --branch "$UPSTREAM_BRANCH" "$UPSTREAM_REPO" "$TMP_DIR/plugins"
git -C "$TMP_DIR/plugins" sparse-checkout set "$UPSTREAM_SUBDIR"

UPSTREAM_SHA="$(git -C "$TMP_DIR/plugins" rev-parse HEAD)"
UPSTREAM_SHORT="$(git -C "$TMP_DIR/plugins" rev-parse --short HEAD)"
UPSTREAM_COUNT="$(git -C "$TMP_DIR/plugins" ls-files "$UPSTREAM_SUBDIR" | wc -l | tr -d ' ')"

echo "Last recorded upstream SHA : ${LAST_SHA:-<unknown>}"
echo "Latest upstream SHA        : ${UPSTREAM_SHA} (${UPSTREAM_COUNT} files)"

if [[ "$DRY_RUN" -eq 1 ]]; then
  if [[ -n "$LAST_SHA" && "$LAST_SHA" == "$UPSTREAM_SHA" ]]; then
    echo "[dry-run] Already up to date at ${UPSTREAM_SHORT}."
  else
    echo "[dry-run] New upstream commit available: ${UPSTREAM_SHORT}."
    echo "[dry-run] Run without --dry-run to update '${TRACKING_BRANCH}'."
  fi
  exit 0
fi

restore_branch() {
  if [[ "$(git symbolic-ref --short HEAD 2>/dev/null || git rev-parse HEAD)" != "$ORIGINAL_BRANCH" ]]; then
    git checkout --quiet "$ORIGINAL_BRANCH"
  fi
}
trap 'restore_branch; cleanup' EXIT

git checkout --quiet "$TRACKING_BRANCH"
rsync -a --delete --exclude='.git' "$TMP_DIR/plugins/${UPSTREAM_SUBDIR}/" "$REPO_ROOT/"

git add -A

if git diff --cached --quiet; then
  echo "No file changes in ${UPSTREAM_SUBDIR}/ since last sync (upstream SHA: ${UPSTREAM_SHORT})."
  exit 0
fi

STAGED_COUNT="$(git ls-files | wc -l | tr -d ' ')"
git commit --quiet -m "chore: sync upstream cursor/plugins/pstack@${UPSTREAM_SHORT}

Source: https://github.com/cursor/plugins/tree/${UPSTREAM_SHA}/pstack
Files: ${STAGED_COUNT}"

NEW_COMMIT="$(git rev-parse --short HEAD)"
git checkout --quiet "$ORIGINAL_BRANCH"

echo "Updated '${TRACKING_BRANCH}' -> ${NEW_COMMIT} (upstream ${UPSTREAM_SHORT}, ${STAGED_COUNT} files)."
echo "Next steps:"
echo "  1. Push tracking branch : git push origin ${TRACKING_BRANCH}"
echo "  2. Merge into current   : git merge ${TRACKING_BRANCH}"
echo "  3. Resolve any conflicts per CUSTOMIZATION_POLICY.md"
