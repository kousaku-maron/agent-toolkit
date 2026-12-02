#!/usr/bin/env bash
# Recipe team-proposals (pstack-out-of-tree recipes/team-proposals/), copied
# into a wrapper as guardrails/scope2-cochange/team-proposals.sh. Fails when
# the wrapper's diff adds or changes a guardrail under ./guardrails/ and adds
# no line to ./guardrails/team-proposals.md: either a table row the team should
# own, or a "- personal: <path>: <why>" line for a guardrail that stays here.
# The wrapper's diff runs from its merge base with origin/HEAD, main or master
# to the working tree, untracked files included. It ignores the target repo.
set -euo pipefail

PROPOSALS="guardrails/team-proposals.md"
W="$WRAPPER_ROOT"

if [[ "$(git -C "$W" rev-parse --show-toplevel 2>/dev/null || true)" != "$W" ]]; then
  echo "[team-proposals] $W is not a git repository, so its diff is unknown."
  exit 75
fi

base=""
for ref in origin/HEAD main master; do
  if git -C "$W" rev-parse --verify -q "$ref" >/dev/null && git -C "$W" rev-parse --verify -q HEAD >/dev/null; then
    base="$(git -C "$W" merge-base "$ref" HEAD)" && break
  fi
done
[[ -n "$base" ]] || base="$(git -C "$W" rev-parse --verify -q HEAD || git -C "$W" hash-object -t tree /dev/null)"

self_dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)"
self="${self_dir#"$W"/}/${0##*/}"

changed="$(
  {
    git -C "$W" diff --name-only --diff-filter=ACMR "$base" -- guardrails
    git -C "$W" ls-files --others --exclude-standard -- guardrails
  } | LC_ALL=C sort -u | grep -Fxv -e "$PROPOSALS" -e guardrails/exceptions.yaml -e "$self" || true
)"
[[ -n "$changed" ]] || exit 0

added="$(
  if [[ -n "$(git -C "$W" ls-files --others --exclude-standard -- "$PROPOSALS")" ]]; then
    cat "$W/$PROPOSALS"
  else
    git -C "$W" diff --no-color --no-ext-diff -U0 "$base" -- "$PROPOSALS" | awk '/^@@/ { body = 1; next } body && /^\+/ { print substr($0, 2) }'
  fi
)"
if printf '%s\n' "$added" | grep -Eq '^- personal: [^[:space:]]|^\|.*[^|:[:space:]-].*\|'; then
  exit 0
fi

echo "FAIL: [team-proposals] These guardrails changed, and $PROPOSALS has no new line:"
printf '%s\n' "$changed" | sed 's/^/  - /'
echo "Decide whether the team should own each one, then add to $PROPOSALS either"
echo "  a table row:  | $(date +%Y-%m-%d) | <mistake class> | <clean change in the team repo> | proposed |"
echo "  or, under '## Personal (not for the team)':  - personal: <guardrail path>: <why it stays in the wrapper>"
exit 1
