#!/usr/bin/env bash
# Example check that honors ./guardrails/exceptions.yaml. Off until you make it
# executable (chmod +x). Adapt RULE and the pattern, or delete this file.
# Fails when a changed source file contains raw SQL, unless an approved,
# unexpired entry with rule "no-raw-sql" lists that exact path.
set -euo pipefail
. "$GUARDRAIL_HELPERS"

RULE="no-raw-sql"
PATTERN='(select .+ from |insert into |delete from |update .+ set )'
fail=0
while IFS= read -r path; do
  case "$path" in *.ts|*.js|*.py|*.go|*.rb) ;; *) continue ;; esac
  [[ -f "$TARGET_DIR/$path" ]] || continue
  grep -Eiq "$PATTERN" "$TARGET_DIR/$path" || continue
  if guardrail_excepted "$RULE" "$path"; then
    echo "[$RULE] allowed by exception: $path"
  else
    echo "FAIL: [$RULE] raw SQL in $path. Use the query builder, or ask a human for an exception." >&2
    fail=1
  fi
done < "$CHANGED_FILES_FILE"
exit "$fail"
