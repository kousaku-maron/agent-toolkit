#!/usr/bin/env bash
# Recipe team-proposals (pstack-out-of-tree recipes/team-proposals/), copied
# into a wrapper as guardrails/scope2-cochange/team-proposals.sh. Fails when
# the wrapper's diff adds or changes a guardrail under ./guardrails/ and adds
# no line to ./guardrails/team-proposals.md: either a table row the team should
# own, or a "- personal: <path>: <why>" line for a guardrail that stays here.
# The wrapper's diff runs from its merge base with origin/HEAD, origin/main,
# origin/master, main or master to the working tree, untracked files included.
# It ignores the target repo. Lines count net of removed ones, so an edited
# row is not a new line.
set -euo pipefail

PROPOSALS="guardrails/team-proposals.md"
W="$WRAPPER_ROOT"

if [[ "$(git -C "$W" rev-parse --show-toplevel 2>/dev/null || true)" != "$W" ]]; then
  echo "[team-proposals] $W is not a git repository, so its diff is unknown."
  exit 75
fi

if ! git -C "$W" rev-parse --verify -q HEAD >/dev/null; then
  echo "[team-proposals] The wrapper has no commit yet, so its diff has no base. Commit once, then rerun."
  exit 75
fi
base="$(git -C "$W" rev-parse HEAD)"
for ref in origin/HEAD origin/main origin/master main master; do
  if git -C "$W" rev-parse --verify -q "$ref" >/dev/null; then
    base="$(git -C "$W" merge-base "$ref" HEAD)" && break
  fi
done

self_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)"
self="${self_dir#"$W"/}/${0##*/}"

changed="$(
  {
    git -C "$W" diff --name-only --diff-filter=ACMR "$base" -- guardrails
    git -C "$W" ls-files --others --exclude-standard -- guardrails
  } | LC_ALL=C sort -u | grep -Fxv -e "$PROPOSALS" -e guardrails/exceptions.yaml -e "$self" || true
)"
[[ -n "$changed" ]] || exit 0

LINE_RE='^- personal: [^[:space:]]|^[|].*[^|:[:space:]-].*[|]'
if [[ -n "$(git -C "$W" ls-files --others --exclude-standard -- "$PROPOSALS")" ]]; then
  net="$(grep -Ec "$LINE_RE" "$W/$PROPOSALS" || true)"
else
  net="$(git -C "$W" diff --no-color --no-ext-diff -U0 "$base" -- "$PROPOSALS" | awk -v re="$LINE_RE" '
    /^@@/ { body = 1; next }
    !body { next }
    { line = substr($0, 2) }
    /^\+/ && line ~ re { n++ }
    /^-/ && line ~ re { n-- }
    END { print n + 0 }')"
fi
[[ "$net" -le 0 ]] || exit 0

echo "FAIL: [team-proposals] These guardrails changed, and $PROPOSALS has no new line:"
printf '%s\n' "$changed" | sed 's/^/  - /'
echo "Decide whether the team should own each one, then add to $PROPOSALS either"
echo "  a table row:  | $(date +%Y-%m-%d) | <mistake class> | <clean change in the team repo> | proposed |"
echo "  or, under '## Personal (not for the team)':  - personal: <guardrail path>: <why it stays in the wrapper>"
exit 1
