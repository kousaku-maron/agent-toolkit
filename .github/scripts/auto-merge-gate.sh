#!/usr/bin/env bash
set -euo pipefail

# Turns GitHub's Auto-merge on or off for pull request $PR_NUMBER of $REPO on
# every pull request event, for .github/workflows/auto-merge.yml. GitHub then
# merges once the checks the main ruleset requires pass.
#
# On (with the auto-merge label) for:
# - Dependabot's patch and minor updates (UPDATE_TYPE, from
#   dependabot/fetch-metadata; empty when it could not verify the update) whose
#   commits are all verified Dependabot commits.
# - The owner's changes of at most MAX_LINES lines to the files auto_mergeable
#   accepts.
# Both must come from a branch of $REPO, target main, be ready for review, and
# lack the no-auto-merge label. Any other pull request has Auto-merge turned off
# (and the label removed), so a later push that adds another file stops it.
#
# Without a required check in main's rules, --auto would merge at once, so then
# the script turns nothing on.
#
#   REPO=o/r PR_NUMBER=7 HEAD_SHA=<sha> OWNER=o [UPDATE_TYPE=...] .github/scripts/auto-merge-gate.sh

: "${REPO:?}" "${PR_NUMBER:?}" "${HEAD_SHA:?}" "${OWNER:?}"
UPDATE_TYPE="${UPDATE_TYPE:-}"
MAX_LINES=300
LABEL="auto-merge"

# auto_mergeable <status> <path>: the allowlist. Only the owner uses what
# vscode-extensions/orca-build/, plugins/mstack/, and orca/ hold. A test file
# under a component's tests/ or a dev/test-*.sh runs only in this repository,
# and a README.md or README.ja.md elsewhere is written for people.
# Dependencies, CI, marketplace settings, agent instructions, the checks in
# dev/, and the framework stay with a person.
auto_mergeable() {
  case "$1" in
    added | modified) ;;
    *) return 1 ;; # removed, renamed, copied, changed (mode only)
  esac
  case "$2" in
    # Dot files and folders: .github/, .claude-plugin/, agent settings,
    # project playbooks, ignore lists.
    .* | */.*) return 1 ;;
  esac
  case "${2##*/}" in
    AGENTS.md | CLAUDE.md) return 1 ;;
    package.json | package-lock.json | npm-shrinkwrap.json | yarn.lock | pnpm-lock.yaml | bun.lock | bun.lockb) return 1 ;;
  esac
  case "$2" in
    # install.sh links the whole framework into ~/.config, but nothing a
    # wrapper runs or copies reads its tests/.
    overlays/pstack-out-of-tree/tests/*) return 0 ;;
    # Wrappers and agents receive the rest of the framework, its READMEs
    # included.
    overlays/pstack-out-of-tree/*) return 1 ;;
    # dev/ holds the checks themselves (check-repo.sh, run-all.sh, lib/).
    dev/test-*/*) return 1 ;;
    dev/test-*.sh) return 0 ;;
    dev/*) return 1 ;;
    */tests/* | vscode-extensions/orca-build/* | plugins/mstack/* | orca/*) return 0 ;;
    # Any other plugin under plugins/ ships to people other than the owner.
    plugins/*/*) return 1 ;;
  esac
  case "${2##*/}" in
    README.md | README.ja.md) return 0 ;;
  esac
  return 1
}

# owner_files_reason: why the owner's files keep Auto-merge off, or nothing.
# The file list stops at 3000 files, so its length is checked against the pull
# request's own count.
owner_files_reason() {
  local list listed=0 others="" status path
  list=$(gh api --paginate "repos/$REPO/pulls/$PR_NUMBER/files?per_page=100" --jq '.[] | [.status, .filename] | @tsv') \
    || { echo "GitHub did not list the files."; return; }
  while IFS="$(printf '\t')" read -r status path; do
    [ -n "$path" ] || continue
    listed=$((listed + 1))
    auto_mergeable "$status" "$path" || others="$others$status $path"$'\n'
  done <<EOT
$list
EOT
  if [ "$listed" -eq 0 ] || [ "$listed" -ne "$changed_files" ]; then
    echo "GitHub listed $listed of $changed_files changed files."
  elif [ -n "$others" ]; then
    printf 'These files are outside the allowlist:\n%s' "$others"
  elif [ "$lines" -gt "$MAX_LINES" ]; then
    echo "It changes $lines lines, more than $MAX_LINES."
  fi
}

# dependabot_commits_reason: why the commits keep Auto-merge off, or nothing.
# dependabot/fetch-metadata verifies only the first commit, so every commit
# must be a verified one by Dependabot. These reason functions run inside $(),
# where set -e is off, so a failed call must give a reason itself.
dependabot_commits_reason() {
  local others
  others=$(gh api --paginate "repos/$REPO/pulls/$PR_NUMBER/commits?per_page=100" \
    --jq '.[] | select(.author.login != "dependabot[bot]" or .commit.verification.verified != true) | .sha') \
    || { echo "GitHub did not list the commits."; return; }
  [ -z "$others" ] || printf 'These commits are not verified Dependabot commits:\n%s\n' "$others"
}

# A failed call stops the script here (set -e), before anything changes.
pr=$(gh api "repos/$REPO/pulls/$PR_NUMBER" --jq '[
  .head.sha, .user.login, .head.repo.full_name, .base.ref, .draft,
  any(.labels[]; .name == "no-auto-merge"), any(.labels[]; .name == "'"$LABEL"'"),
  .auto_merge != null, .changed_files, .additions + .deletions
] | @tsv')
IFS="$(printf '\t')" read -r head_sha author head_repo base draft opted_out labeled auto changed_files lines <<EOT
$pr
EOT

# The file list belongs to the head GitHub shows now, so a newer head turns
# Auto-merge off until the run for that push decides again.
if [ "$head_sha" != "$HEAD_SHA" ]; then
  reason="The head moved from $HEAD_SHA to $head_sha after this event."
elif [ "$head_repo" != "$REPO" ]; then
  reason="It comes from $head_repo, not a branch of $REPO."
elif [ "$base" != main ]; then
  reason="It targets $base, not main."
elif [ "$draft" = true ]; then
  reason="It is a draft."
elif [ "$opted_out" = true ]; then
  reason="It has the no-auto-merge label."
elif [ "$author" = "dependabot[bot]" ]; then
  case "$UPDATE_TYPE" in
    version-update:semver-patch | version-update:semver-minor) reason=$(dependabot_commits_reason) ;;
    *) reason="Dependabot update type '$UPDATE_TYPE' is not a verified patch or minor update." ;;
  esac
elif [ "$author" = "$OWNER" ]; then
  reason=$(owner_files_reason)
else
  reason="$author is neither the owner nor Dependabot."
fi

if [ -n "$reason" ]; then
  printf '::notice::Auto-merge stays off. %s\n' "$reason"
  if [ "$auto" = true ]; then
    gh pr merge "$PR_NUMBER" --repo "$REPO" --disable-auto
  fi
  if [ "$labeled" = true ]; then
    gh api --method DELETE "repos/$REPO/issues/$PR_NUMBER/labels/$LABEL" --silent
  fi
  exit 0
fi

required=$(gh api repos/"$REPO"/rules/branches/main --jq '[.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[]] | length')
if [ "${required:-0}" -eq 0 ]; then
  echo "::warning::Auto-merge not turned on. No ruleset requires a status check on main, so GitHub would merge at once."
  exit 0
fi

# --match-head-commit refuses when a newer commit arrived after this event; the
# run for that push decides again.
gh pr merge "$PR_NUMBER" --repo "$REPO" --auto --merge --match-head-commit "$HEAD_SHA"
gh api --method POST "repos/$REPO/issues/$PR_NUMBER/labels" -f "labels[]=$LABEL" --silent
echo "::notice::Auto-merge is on. GitHub merges once main's required checks pass."
