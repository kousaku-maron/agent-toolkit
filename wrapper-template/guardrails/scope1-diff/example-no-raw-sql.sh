#!/usr/bin/env bash
# Example check that honors ./guardrails/exceptions.yaml. Off until you make it
# executable (chmod +x). Adapt RULE and the pattern, or delete this file.
# Fails on each line of raw SQL in a changed source file, unless an approved,
# unexpired entry with rule "no-raw-sql" and that exact path covers it: the
# whole file, or with match and max only the lines whose text contains match.
# Before enabling it, replace the next line with your decision (AGENTS.md rule 4):
# team-proposal: <personal: why it stays in the wrapper | row: its Mistake Class in guardrails/team-proposals.md>
set -euo pipefail
. "$GUARDRAIL_HELPERS"

RULE="no-raw-sql"
PATTERN='(select .+ from |insert into |delete from |update .+ set )'
fail=0
while IFS= read -r path; do
  case "$path" in *.ts|*.js|*.py|*.go|*.rb) ;; *) continue ;; esac
  [[ -f "$TARGET_DIR/$path" ]] || continue
  while IFS= read -r hit; do
    # The key is the line's text, not its number, so it survives moved lines.
    if ! guardrail_finding "$RULE" "$path" "${hit#*:}" \
      "$path:${hit%%:*}: raw SQL. Use the query builder, or ask a human for an exception."; then
      fail=1
    fi
  done < <(grep -Ein "$PATTERN" "$TARGET_DIR/$path" || true)
done < "$CHANGED_FILES_FILE"
exit "$fail"
