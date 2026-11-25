# shellcheck shell=bash
# Helpers for the wrapper's own checks under ./guardrails/scope*/. The runner
# exports this file's path as GUARDRAIL_HELPERS; a check sources it with
#   . "$GUARDRAIL_HELPERS"
#
# guardrail_excepted <rule> <path>
#   Succeeds when ./guardrails/exceptions.yaml has an entry with that exact rule
#   and path, a reason, an approved_by, and an expires not yet past: the same
#   rules as the built-in "cleanliness-gate" exceptions (lib/exceptions.sh).
#
# guardrail_ratchet <name> <count> [<violations-file>]
#   Scope 4 ratchet against $BASELINE_DIR/<name>.count (one per merge-base SHA).
#   Pass the current violation count, and optionally a file with one violation
#   per line so a failure lists only the new ones. Returns 1 when:
#     - count is above the baseline
#     - no baseline exists and count is above 0 (record one with --update-baseline)
#   With --update-baseline (UPDATE_BASELINE=1) it records count and the list and passes.
#   A count of 0 always passes: Strict 0 needs no baseline.

_GUARDRAIL_HELPERS_DIR="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=exceptions.sh
. "$_GUARDRAIL_HELPERS_DIR/exceptions.sh"
EXCEPTIONS_FILE="${WRAPPER_ROOT:-.}/guardrails/exceptions.yaml"
_GUARDRAIL_EXCEPTIONS_LOADED="0"

guardrail_excepted() {
  if [[ "$_GUARDRAIL_EXCEPTIONS_LOADED" == "0" ]]; then
    load_exceptions "$(date +%Y-%m-%d)"
    _GUARDRAIL_EXCEPTIONS_LOADED="1"
  fi
  exception_active "$1" "$2"
}

guardrail_ratchet() {
  local name="$1" count="$2" list="${3:-}" base
  if [[ ! "$name" =~ ^[A-Za-z0-9._-]+$ || ! "$count" =~ ^[0-9]+$ ]]; then
    echo "FAIL: [ratchet] usage: guardrail_ratchet <name: [A-Za-z0-9._-]+> <count: integer> [<violations-file>]" >&2
    return 1
  fi
  if [[ -n "$list" && ! -f "$list" ]]; then
    echo "FAIL: [ratchet] $name: violations file '$list' not found" >&2
    return 1
  fi
  if [[ -z "${BASELINE_DIR:-}" ]]; then
    echo "FAIL: [ratchet] BASELINE_DIR is not set. Run this check through scripts/guardrail-runner.sh." >&2
    return 1
  fi
  local count_file="$BASELINE_DIR/$name.count" list_file="$BASELINE_DIR/$name.list"
  base=""
  [[ -f "$count_file" ]] && base="$(tr -d '[:space:]' < "$count_file")"

  if [[ "${UPDATE_BASELINE:-0}" == "1" ]]; then
    mkdir -p "$BASELINE_DIR"
    printf '%s\n' "$count" > "$count_file"
    if [[ -n "$list" ]]; then
      LC_ALL=C sort -u "$list" > "$list_file"
    else
      rm -f "$list_file"
    fi
    echo "[ratchet] $name: baseline ${base:-none} -> $count recorded in $count_file"
    return 0
  fi

  if [[ "$count" -eq 0 ]]; then
    echo "[ratchet] $name: PASS (0 violations)"
    return 0
  fi
  if [[ -z "$base" ]]; then
    echo "FAIL: [ratchet] $name: $count violation(s) and no baseline for merge base ${BASE_SHA:-?}." >&2
    echo "Fix them, or ask a human to record the count with: ./scripts/guardrail-runner.sh --scope 4 --update-baseline" >&2
    return 1
  fi
  if [[ ! "$base" =~ ^[0-9]+$ ]]; then
    echo "FAIL: [ratchet] $name: $count_file does not hold a count. Rerun with --update-baseline." >&2
    return 1
  fi
  if [[ "$count" -gt "$base" ]]; then
    echo "FAIL: [ratchet] $name: $count violation(s), up from the baseline of $base." >&2
    if [[ -n "$list" && -f "$list_file" ]]; then
      echo "New since the baseline:" >&2
      LC_ALL=C sort -u "$list" | LC_ALL=C comm -13 "$list_file" - | sed 's/^/  - /' >&2
    fi
    return 1
  fi
  if [[ "$count" -lt "$base" ]]; then
    echo "[ratchet] $name: PASS ($count, down from $base; --update-baseline locks in the lower count)"
  else
    echo "[ratchet] $name: PASS ($count, same as the baseline)"
  fi
}
