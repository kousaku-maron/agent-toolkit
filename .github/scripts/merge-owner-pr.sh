#!/usr/bin/env bash
set -euo pipefail

# Merges an owner's pull request once every check passes
# (.github/scripts/merge-when-green.sh), when it changes at most MAX_LINES lines
# and every file it changes is one auto_mergeable accepts. Any other pull
# request is left for a person, and the script exits 0.
#
#   REPO=o/r PR_NUMBER=7 HEAD_SHA=<sha> .github/scripts/merge-owner-pr.sh

: "${REPO:?}" "${PR_NUMBER:?}" "${HEAD_SHA:?}"
MAX_LINES=300

# auto_mergeable <status> <path>: the allowlist. Only the owner uses what
# orca-build/ and skills/mstack/ hold, and a README.md or README.ja.md elsewhere
# is written for people. Dependencies, CI, marketplace settings, agent
# instructions, and the framework stay with a person.
auto_mergeable() {
  case "$1" in
    added | modified) ;;
    *) return 1 ;; # removed, renamed, copied, changed (mode only)
  esac
  case "$2" in
    # Dot files and folders: .github/, .claude-plugin/, agent settings,
    # project playbooks, ignore lists.
    .* | */.*) return 1 ;;
    # Wrappers and agents receive the framework, its READMEs included.
    pstack-out-of-tree/*) return 1 ;;
  esac
  case "${2##*/}" in
    AGENTS.md | CLAUDE.md) return 1 ;;
    package.json | package-lock.json | npm-shrinkwrap.json | yarn.lock | pnpm-lock.yaml | bun.lock | bun.lockb) return 1 ;;
  esac
  case "$2" in
    orca-build/* | skills/mstack/*) return 0 ;;
    # Any other plugin under skills/ ships to people other than the owner.
    skills/*/*) return 1 ;;
  esac
  case "${2##*/}" in
    README.md | README.ja.md) return 0 ;;
  esac
  return 1
}

# The file list stops at 3000 files, so its length is checked against the
# pull request's own count. A failed call stops the script here (set -e).
counts=$(gh api "repos/$REPO/pulls/$PR_NUMBER" --jq '[.changed_files, .additions + .deletions] | @tsv')
read -r changed_files lines <<EOT
$counts
EOT
list=$(gh api --paginate "repos/$REPO/pulls/$PR_NUMBER/files?per_page=100" --jq '.[] | [.status, .filename] | @tsv')
listed=0
others=""
while IFS="$(printf '\t')" read -r status path; do
  [ -n "$path" ] || continue
  listed=$((listed + 1))
  auto_mergeable "$status" "$path" || others="$others$status $path"$'\n'
done <<EOT
$list
EOT
if [ "$listed" -eq 0 ] || [ "$listed" -ne "$changed_files" ]; then
  echo "::notice::Left for a person. GitHub listed $listed of $changed_files changed files."
elif [ -n "$others" ]; then
  printf '::notice::Left for a person. These files are outside the allowlist:\n%s' "$others"
elif [ "$lines" -gt "$MAX_LINES" ]; then
  echo "::notice::Left for a person. It changes $lines lines, more than $MAX_LINES."
else
  exec "$(dirname -- "$0")/merge-when-green.sh"
fi
