#!/usr/bin/env bash
set -euo pipefail

# Tests how every automation in orca/automations/ whose automation.json says
# `"resultsTo": "none"` tells its owner things. A run's final message then
# reaches no one, so its skill must end runs with NO_REPLY and reach the owner
# only through Orca items it finds again by their link. Every automation must
# have an automation.json.
#
#   ./orca/automations/tests/test-owner-contact.sh [automations dir]
#
# The optional argument checks another copy of the folder, such as an older
# commit's, to prove the checks fail on text that breaks the rule.

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"

DIR="${1:-$SCRIPT_DIR/..}"
failures=0
fail() {
  echo "FAIL: $1" >&2
  failures=$((failures + 1))
}

# A line that tells the agent to reach the owner directly, which now goes nowhere.
DIRECT_RE='(tell|report|pass|send|message|notify)[a-z]* (to |it to )?the owner|tells you|reports? (it |the rest )?to you|orca bot reply|final reply'
DIRECT_JA_RE='オーナーに(伝え|知らせ|報告す)る。'

bots=0
for bot_dir in "$DIR"/*/; do
  bot="$(basename "$bot_dir")"
  skill="$bot_dir/skills/$bot/SKILL.md"
  [[ -f "$skill" ]] || continue
  spec="$bot_dir/automation.json"
  [[ -f "$spec" ]] || { fail "$bot_dir has no automation.json. Copy one from another automation and edit it."; continue; }
  results_to="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("resultsTo", "chat"))' "$spec")"
  [[ "$results_to" == none ]] || continue
  bots=$((bots + 1))

  for needle in 'NO_REPLY' 'orca bot item list --link' 'orca bot item add --title' '--status needs-you' '--ask ' '--option '; do
    grep -qF -- "$needle" "$skill" || fail "$skill does not say \`$needle\`. Copy its \"Telling the owner\" section from another automation's SKILL.md."
  done

  for f in "$skill" "$bot_dir/README.md" "$bot_dir/config.example.yaml"; do
    [[ -f "$f" ]] || continue
    hits="$(sed 's/Telling the owner//g' "$f" | grep -inE "$DIRECT_RE" || true)"
    [[ -z "$hits" ]] || fail "$f tells the agent to reach the owner directly, which --results-to none drops. Put it on the case's Orca item instead:
$hits"
    hits="$(grep -in 'final message' "$f" | grep -vE 'NO_REPLY|reaches no one' || true)"
    [[ -z "$hits" ]] || fail "$f relies on the final message, which reaches no one. End with NO_REPLY and write to an Orca item:
$hits"
  done
  hits="$(grep -nE "$DIRECT_JA_RE" "$bot_dir/README.ja.md" || true)"
  [[ -z "$hits" ]] || fail "$bot_dir/README.ja.md tells the agent to reach the owner directly, which --results-to none drops. Say it writes to the case's Orca item instead:
$hits"

done

[[ "$bots" -gt 0 ]] || fail "found no automation with skills/<name>/SKILL.md and \"resultsTo\": \"none\" under $DIR"
if [[ "$failures" -gt 0 ]]; then
  echo "test-owner-contact: $failures failures" >&2
  exit 1
fi
echo "test-owner-contact: $bots automations pass."
