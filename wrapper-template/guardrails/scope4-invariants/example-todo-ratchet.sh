#!/usr/bin/env bash
# Example Scope 4 ratchet. Off until you make it executable (chmod +x). Adapt
# the pattern, or delete this file. Counts TODO markers in the team repo and
# fails when the count rises above the baseline for this merge base. Record
# the baseline once per merge base: ./scripts/guardrail-runner.sh --scope 4 --update-baseline
# Before enabling it, replace the next line with your decision (AGENTS.md rule 4):
# team-proposal: <personal: why it stays in the wrapper | row: its Mistake Class in guardrails/team-proposals.md>
set -euo pipefail
. "$GUARDRAIL_HELPERS"

list="$(mktemp)"
trap 'rm -f "$list"' EXIT
# One "path:count" line per file, so a failure names the files that grew.
git -C "$TARGET_DIR" grep -c -I --untracked -e 'TODO' > "$list" || true
count="$(awk -F: '{ n += $NF } END { print n + 0 }' "$list")"
guardrail_ratchet todo-markers "$count" "$list"
