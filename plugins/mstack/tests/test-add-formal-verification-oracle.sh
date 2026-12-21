#!/usr/bin/env bash
set -euo pipefail

# Tests plugins/mstack/skills/add-formal-verification-oracle: that only the user can start
# it, that every file it links to exists, and that the files of its harvest
# example are where it says. The example itself runs in
# orca/automations/harvest/tests/test-harvest.sh.
#
#   ./plugins/mstack/tests/test-add-formal-verification-oracle.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/../../.." && pwd)"
SKILL="$ROOT/plugins/mstack/skills/add-formal-verification-oracle"
FAILURES=0

check() {
  # check <description> <command...>
  local name="$1"
  shift
  if "$@"; then
    echo "ok   - $name"
  else
    echo "FAIL - $name"
    FAILURES=$((FAILURES + 1))
  fi
}

frontmatter="$(awk 'NR > 1 && /^---$/ { exit } NR > 1' "$SKILL/SKILL.md")"
check "the model cannot start /add-formal-verification-oracle by itself" grep -qx 'disable-model-invocation: true' <<<"$frontmatter"
check "Codex starts it only by name" grep -qx '  allow_implicit_invocation: false' "$SKILL/agents/openai.yaml"

# links: every relative Markdown link in the skill's files opens a file
for doc in "$SKILL/SKILL.md" "$SKILL"/references/*.md; do
  for link in $(grep -oE '\]\([^)#]*\)' "$doc" | sed -e 's/^](//' -e 's/)$//' | grep -vE '^https?:' || true); do
    check "$(basename "$doc") links to $link" test -e "$(dirname "$doc")/$link"
  done
done

# the harvest example: every repository path in backquotes that names a file
paths="$(cat "$SKILL/SKILL.md" "$SKILL"/references/*.md | grep -oE '`(\.agents|orca)/[^`]*\.(tla|py)`' | tr -d '`' | sort -u || true)"
check "the skill names the files of its example" test -n "$paths"
for path in $paths; do
  check "the example file $path exists" test -f "$ROOT/$path"
done

if [[ "$FAILURES" -gt 0 ]]; then
  echo "$FAILURES failed"
  exit 1
fi
echo "all passed"
