# shellcheck shell=bash
# Helpers for the wrapper's own checks under ./guardrails/scope*/. The runner
# exports this file's path as GUARDRAIL_HELPERS; a check sources it with
#   . "$GUARDRAIL_HELPERS"
#
# guardrail_finding <rule> <path> <key> <message>
#   Report one finding. <key> names the finding by its content, not its line
#   number, so it stays the same when lines move (whitespace is normalized
#   here). Returns 0 when an exception in ./guardrails/exceptions.yaml covers
#   the finding, 1 for a violation, which it prints with its key to stderr:
#     - an entry with match and max covers a finding of that exact rule and
#       path whose key contains match (case-sensitive, no wildcards), at most
#       max findings; one more is a violation
#     - an entry without match covers every finding of that rule and path
#   Each result goes to $GUARDRAIL_FINDINGS_FILE, where the runner reports
#   unused and overused entries.
#
# guardrail_excepted <rule> <path>
#   Succeeds when ./guardrails/exceptions.yaml has a whole-file entry (no
#   match) with that exact rule and path, a reason, an approved_by, and an
#   expires not yet past: the same rules as the built-in "cleanliness-gate"
#   exceptions (lib/exceptions.sh).
#
# guardrail_ratchet <name> <count> [<violations-file>]
#   Scope 4 ratchet against $BASELINE_DIR/<name>.count (one per merge-base SHA).
#   Pass the current violation count, and optionally a file with one violation
#   per line so a failure lists only the new ones. Returns 1 when:
#     - count is above the baseline
#     - no baseline exists and count is above 0 (record one with --update-baseline)
#   With --update-baseline (UPDATE_BASELINE=1) it records count and the list and passes.
#   A count of 0 always passes: Strict 0 needs no baseline.
#
# guardrail_diff_matches [--added|--removed] [--path <pathspec>]... <ERE>
#   Searches the lines changed from $BASE_SHA to the working tree of
#   $TARGET_DIR for the extended regex (grep -E), without the +/- prefix and
#   without file headers. Untracked files count as added lines, as they do in
#   $CHANGED_FILES_FILE; with BASE_SHA=unborn they are all there is. Both sides
#   by default; --added or --removed limits it to one. Each --path narrows it
#   to a git pathspec. Returns 0 on a match, 1 on none, and 2 on a usage error
#   or a git failure, which never reads as "no match". Use it instead of
#   `git diff | grep -q`: under pipefail, grep -q exits at the first match,
#   git dies of SIGPIPE, and the pipe reports failure.

_GUARDRAIL_HELPERS_DIR="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=exceptions.sh
. "$_GUARDRAIL_HELPERS_DIR/exceptions.sh"
EXCEPTIONS_FILE="${WRAPPER_ROOT:-.}/guardrails/exceptions.yaml"
_GUARDRAIL_EXCEPTIONS_LOADED="0"
# The runner sets this; a check run on its own records findings in a temp file.
if [[ -z "${GUARDRAIL_FINDINGS_FILE:-}" ]]; then
  GUARDRAIL_FINDINGS_FILE="$(mktemp)"
  export GUARDRAIL_FINDINGS_FILE
fi

_guardrail_load_exceptions() {
  if [[ "$_GUARDRAIL_EXCEPTIONS_LOADED" == "0" ]]; then
    load_exceptions "$(date +%Y-%m-%d)"
    _GUARDRAIL_EXCEPTIONS_LOADED="1"
  fi
}

guardrail_excepted() {
  _guardrail_load_exceptions
  exception_active "$1" "$2"
}

# Findings of exception <line> recorded as excepted so far, across subshells.
_guardrail_used() {
  awk -F'\t' -v n="$1" '$4 == "excepted" && $5 == n { c++ } END { print c + 0 }' "$GUARDRAIL_FINDINGS_FILE"
}

guardrail_finding() {
  if [[ $# -ne 4 ]]; then
    echo "FAIL: [guardrail_finding] usage: guardrail_finding <rule> <path> <key> <message>" >&2
    return 1
  fi
  local rule="$1" path="$2" key msg="$4" e_rule e_path e_match e_max e_line
  local status="violation" hit="-" full="" over="" over_max=""
  key="$(printf '%s' "$3" | tr '\t\r\n' '   ' | sed -e 's/[[:space:]][[:space:]]*/ /g' -e 's/^ //' -e 's/ $//')"
  _guardrail_load_exceptions
  while IFS="$EXC_SEP" read -r e_rule e_path e_match e_max e_line; do
    [[ -n "$e_rule" && "$e_rule" == "$rule" && "$e_path" == "$path" ]] || continue
    if [[ -z "$e_match" ]]; then
      [[ -n "$full" ]] || full="$e_line"
    elif [[ "$key" == *"$e_match"* ]]; then
      if [[ "$(_guardrail_used "$e_line")" -lt "$e_max" ]]; then
        status="excepted"; hit="$e_line"
        break
      fi
      [[ -n "$over" ]] || { over="$e_line"; over_max="$e_max"; }
    fi
  done <<< "$ACTIVE_EXCEPTIONS"
  if [[ "$status" != "excepted" && -n "$full" ]]; then
    status="excepted"; hit="$full"
  elif [[ "$status" != "excepted" && -n "$over" ]]; then
    status="over"; hit="$over"
  fi
  printf '%s\t%s\t%s\t%s\t%s\n' "$rule" "$path" "$key" "$status" "$hit" >> "$GUARDRAIL_FINDINGS_FILE"
  if [[ "$status" == "excepted" ]]; then
    echo "[$rule] excepted by exceptions.yaml:$hit: $path (key: $key)" >&2
    return 0
  fi
  echo "FAIL: [$rule] $msg" >&2
  echo "  key: $key" >&2
  if [[ "$status" == "over" ]]; then
    echo "  exceptions.yaml:$over already covers max=$over_max finding(s); narrow its match or raise max" >&2
  fi
  return 1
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

guardrail_diff_matches() {
  local usage="usage: guardrail_diff_matches [--added|--removed] [--path <pathspec>]... <ERE>"
  local added=0 removed=0 tmp f rc=0
  local -a paths=()
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --added) added=1; shift ;;
      --removed) removed=1; shift ;;
      --path)
        [[ $# -ge 2 ]] || { echo "FAIL: [guardrail_diff_matches] --path needs a value; $usage" >&2; return 2; }
        paths+=("$2"); shift 2 ;;
      --) shift; break ;;
      -*) echo "FAIL: [guardrail_diff_matches] unknown option $1; $usage" >&2; return 2 ;;
      *) break ;;
    esac
  done
  if [[ $# -ne 1 || -z "$1" ]]; then
    echo "FAIL: [guardrail_diff_matches] $usage" >&2
    return 2
  fi
  if [[ -z "${TARGET_DIR:-}" || -z "${BASE_SHA:-}" ]]; then
    echo "FAIL: [guardrail_diff_matches] TARGET_DIR and BASE_SHA are not set. Run this check through scripts/guardrail-runner.sh." >&2
    return 2
  fi
  [[ "$added$removed" != "00" ]] || { added=1; removed=1; }

  tmp="$(mktemp -d)" || { echo "FAIL: [guardrail_diff_matches] mktemp -d failed" >&2; return 2; }
  : > "$tmp/lines"
  if [[ "$BASE_SHA" != "unborn" ]]; then
    if ! git -C "$TARGET_DIR" diff --no-color --no-ext-diff --no-textconv -U0 "$BASE_SHA" -- ${paths[@]+"${paths[@]}"} > "$tmp/diff"; then
      rc=2
    # A header runs from "diff --git" to the first @@, so a content line that
    # starts with ++ or -- is never taken for a +++ or --- header.
    elif ! awk -v add="$added" -v rm="$removed" '
        /^diff / { header = 1; next }
        /^@@/ { header = 0; next }
        header { next }
        /^\+/ { if (add) print substr($0, 2); next }
        /^-/ { if (rm) print substr($0, 2) }
      ' "$tmp/diff" > "$tmp/lines"; then
      rc=2
    fi
  fi
  if [[ "$rc" == "0" && "$added" == "1" ]]; then
    if git -C "$TARGET_DIR" ls-files -z --others --exclude-standard -- ${paths[@]+"${paths[@]}"} > "$tmp/untracked"; then
      while IFS= read -r -d '' f; do
        [[ -f "$TARGET_DIR/$f" ]] || continue
        # awk 1 ends each file with a newline, so files never join on one line.
        awk 1 "$TARGET_DIR/$f" >> "$tmp/lines" || { rc=2; break; }
      done < "$tmp/untracked"
    else
      rc=2
    fi
  fi
  if [[ "$rc" == "0" ]]; then
    grep -Eq -e "$1" "$tmp/lines" || rc=$?
  fi
  rm -rf "$tmp"
  if [[ "$rc" -gt 1 ]]; then
    echo "FAIL: [guardrail_diff_matches] could not search the diff of $TARGET_DIR from $BASE_SHA for '$1'" >&2
    return 2
  fi
  return "$rc"
}
