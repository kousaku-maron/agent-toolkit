#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source=lib/exceptions.sh
. "$SCRIPT_DIR/lib/exceptions.sh"
# shellcheck source=lib/requires.sh
. "$SCRIPT_DIR/lib/requires.sh"
# shellcheck source=lib/cleanliness.sh
. "$SCRIPT_DIR/lib/cleanliness.sh"

usage() {
  cat <<'EOF'
Usage: guardrail-runner.sh [options]

Options:
  --target <path>       Path to target repo or worktree (default: ./<target_repo> from ./.pstack-wrapper)
  --base <ref>          Base git ref for diff/merge-base (default: auto-detect origin/HEAD, main, master)
  --scope <1|2|3|4|all> Wrapper check scope to execute (default: all); the
                        built-in cleanliness, wrapper-worktrees and
                        team-proposal checks always run
  --impact-out <path>   File for Scope 3 unchanged impact candidates (default: ./artifacts/impact-candidates.txt)
  --update-baseline     Let Scope 4 checks record their current counts as the baseline
                        for this merge base (./artifacts/baselines/<merge-base-sha>/)
  --fail-unchecked      Fail on a check that exits 75 instead of warning
                        (also GUARDRAIL_FAIL_UNCHECKED=1)
  -h, --help            Show this help

Check script contract:
  Place executable scripts under ./guardrails/:
    scope1-diff/        Diff-only checks
    scope2-cochange/    Co-change / completeness checks
    scope3-impact/      Emit unchanged affected paths/symbols (one per line) to stdout
    scope4-invariants/  Repo/domain-wide invariants (Strict 0 or Baseline/Ratchet)

  Each executable check records within its first 20 lines whether the team
  should own it, or the built-in [team-proposal] check fails:
    # team-proposal: personal: <why it stays in this wrapper>
    # team-proposal: row: <Mistake Class of its row in guardrails/team-proposals.md>

  A check's exit code is its result:
    0     passed
    75    not checked: something it needs is missing on this machine (Docker, a
          toolchain). A warning, not a pass; --fail-unchecked makes it a failure
    other failed
  The runner prints a check's output when the check exits, with stderr merged
  into stdout (Scope 3: stderr only, since stdout is the impact list). Each run appends its date, rule,
  target HEAD, exit code, and seconds to ./artifacts/guardrail-timings.tsv.

  A check's rule is its file name without the extension. A requires entry in
  ./guardrails/exceptions.yaml skips that rule's check until the target holds
  every item (file: path exists; grep: path contains the fixed text):
    - rule: "widget-invariants"
      requires:
        - file: "src/widget/repo.go"
        - grep: { path: "src/widget/repo.go", text: "func NewWidgetRepo(" }
      reason: "..."
      approved_by: "..."
      expires: "YYYY-MM-DD"
  An item in the merge base but not the target fails the check instead of
  skipping it. Once every item is in the merge base too (the feature merged)
  the runner warns that the entry is unused. Malformed, incomplete, or expired entries fail the run.

  Exported environment variables for every check script:
    WRAPPER_ROOT, TARGET_DIR, BASE_REF, BASE_SHA, CHANGED_FILES_FILE,
    BASELINE_FILE, BASELINE_DIR, IMPACT_OUT, UPDATE_BASELINE, GUARDRAIL_HELPERS,
    GUARDRAIL_FINDINGS_FILE

  Helpers: `. "$GUARDRAIL_HELPERS"`, then
    guardrail_finding <rule> <path> <key> <msg>  report one finding; 0 when an
                                                 approved, unexpired entry in
                                                 ./guardrails/exceptions.yaml covers
                                                 it (same rule and path, and key
                                                 contains its match, up to max),
                                                 1 after printing msg and key
    guardrail_excepted <rule> <path>             exact, approved, unexpired entry
                                                 without match
    guardrail_ratchet <name> <count> [<list>]    fail when count exceeds the
                                                 baseline in BASELINE_DIR; 0 always
                                                 passes; no baseline fails until
                                                 --update-baseline records one
    guardrail_diff_matches [--added|--removed] [--path <pathspec>]... <ERE>
                                                 0 when a line added or removed
                                                 since BASE_SHA matches (untracked
                                                 files count as added), 1 when none
                                                 does, 2 on a usage or git error.
                                                 Use it, not `git diff | grep -q`,
                                                 which SIGPIPE turns into no match
EOF
}

if [[ ! -f "./.pstack-wrapper" ]]; then
  echo "FAIL: ./.pstack-wrapper not found in $(pwd). Run from a wrapper repository root." >&2
  exit 2
fi

read_target_repo() {
  awk -F= '/^[[:space:]]*target_repo[[:space:]]*=/{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $2); print $2; exit}' ./.pstack-wrapper
}

TARGET=""
BASE_REF=""
SCOPE="all"
IMPACT_OUT="./artifacts/impact-candidates.txt"
UPDATE_BASELINE="0"
FAIL_UNCHECKED="${GUARDRAIL_FAIL_UNCHECKED:-0}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      [[ $# -ge 2 ]] || { echo "FAIL: --target requires a value" >&2; exit 2; }
      TARGET="$2"
      shift 2
      ;;
    --base)
      [[ $# -ge 2 ]] || { echo "FAIL: --base requires a value" >&2; exit 2; }
      BASE_REF="$2"
      shift 2
      ;;
    --scope)
      [[ $# -ge 2 ]] || { echo "FAIL: --scope requires a value" >&2; exit 2; }
      SCOPE="$2"
      shift 2
      ;;
    --impact-out)
      [[ $# -ge 2 ]] || { echo "FAIL: --impact-out requires a value" >&2; exit 2; }
      IMPACT_OUT="$2"
      shift 2
      ;;
    --update-baseline)
      UPDATE_BASELINE="1"
      shift
      ;;
    --fail-unchecked)
      FAIL_UNCHECKED="1"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "FAIL: Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

case "$SCOPE" in
  all|1|2|3|4) ;;
  *) echo "FAIL: Invalid --scope '$SCOPE' (expected 1, 2, 3, 4, or all)" >&2; exit 2 ;;
esac

if [[ -z "$TARGET" ]]; then
  DEFAULT_REPO="$(read_target_repo)"
  if [[ -z "$DEFAULT_REPO" ]]; then
    echo "FAIL: target_repo is not set in ./.pstack-wrapper and --target was omitted." >&2
    exit 2
  fi
  TARGET="./$DEFAULT_REPO"
fi

if ! git -C "$TARGET" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "FAIL: '$TARGET' is not a valid git working tree." >&2
  exit 2
fi

WRAPPER_ROOT="$(pwd -P)"
TARGET_DIR="$(cd "$TARGET" && pwd -P)"

if [[ -z "$BASE_REF" ]]; then
  for candidate in origin/HEAD main master; do
    if git -C "$TARGET_DIR" rev-parse --verify "$candidate" >/dev/null 2>&1; then
      BASE_REF="$candidate"
      break
    fi
  done
  if [[ -z "$BASE_REF" ]]; then
    BASE_REF="HEAD"
  fi
fi

BASE_SHA=""
if git -C "$TARGET_DIR" rev-parse --verify HEAD >/dev/null 2>&1 && git -C "$TARGET_DIR" rev-parse --verify "$BASE_REF" >/dev/null 2>&1; then
  BASE_SHA="$(git -C "$TARGET_DIR" merge-base "$BASE_REF" HEAD 2>/dev/null || git -C "$TARGET_DIR" rev-parse HEAD)"
else
  BASE_SHA="unborn"
fi

mkdir -p ./artifacts/baselines "$(dirname "$IMPACT_OUT")"
BASELINE_FILE="$WRAPPER_ROOT/artifacts/baselines/${BASE_SHA}.json"
BASELINE_DIR="$WRAPPER_ROOT/artifacts/baselines/${BASE_SHA}"
GUARDRAIL_HELPERS="$SCRIPT_DIR/lib/check-helpers.sh"
TIMINGS_FILE="$WRAPPER_ROOT/artifacts/guardrail-timings.tsv"
TARGET_HEAD="$(git -C "$TARGET_DIR" rev-parse --verify -q HEAD || echo unborn)"

TMP_DIR="$(mktemp -d)"
GUARDRAIL_FINDINGS_FILE="$TMP_DIR/findings.tsv"
: > "$GUARDRAIL_FINDINGS_FILE"
RUNNER_FINISHED="0"
# Bash 3.2 exits 0 after this trap when set -u aborts on an unset array
# element, so the runner fails unless it reached its PASS line.
trap 'rm -rf "$TMP_DIR"; [[ "$RUNNER_FINISHED" == "1" ]] || exit 1' EXIT

CHANGED_FILES_FILE="$TMP_DIR/changed-files.txt"
{
  if [[ "$BASE_SHA" != "unborn" ]]; then
    git -C "$TARGET_DIR" diff --name-only "$BASE_SHA"
  fi
  git -C "$TARGET_DIR" ls-files --others --exclude-standard
} | LC_ALL=C sort -u > "$CHANGED_FILES_FILE"

export WRAPPER_ROOT TARGET_DIR BASE_REF BASE_SHA CHANGED_FILES_FILE BASELINE_FILE BASELINE_DIR IMPACT_OUT UPDATE_BASELINE GUARDRAIL_HELPERS GUARDRAIL_FINDINGS_FILE

FAILURES=0
EXECUTED=0
UNCHECKED=0
SKIPPED=0
SEEN_RULES=" "
UNCHECKED_REPORT="$TMP_DIR/unchecked.txt"
: > "$UNCHECKED_REPORT"

check_outcome() {
  case "$1" in
    0) echo pass ;;
    75) if [[ "$FAIL_UNCHECKED" == "1" ]]; then echo fail; else echo unchecked; fi ;;
    *) echo fail ;;
  esac
}

record_timing() {
  [[ -f "$TIMINGS_FILE" ]] || printf 'datetime\trule\ttarget_head\texit\tseconds\n' > "$TIMINGS_FILE"
  printf '%s\t%s\t%s\t%s\t%s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$1" "$TARGET_HEAD" "$2" "$3" >> "$TIMINGS_FILE"
}

run_scope_dir() {
  local scope_num="$1"
  local dir="$2"
  local capture_impact="${3:-0}"

  [[ -d "$dir" ]] || return 0

  local script rule ln rc started seconds
  local log="$TMP_DIR/check.log" out_file="$TMP_DIR/impact-out.txt"
  local found=0
  while IFS= read -r script; do
    [[ -z "$script" ]] && continue
    [[ -x "$script" ]] || continue
    found=1
    rule="${script##*/}"; rule="${rule%.*}"
    SEEN_RULES="$SEEN_RULES$rule "
    evaluate_requires "$rule"
    if [[ "$REQ_STATE" == "fail" ]]; then
      echo "FAIL: [scope$scope_num] $script: a requirement disappeared on this branch" >&2
      printf '%s' "$REQ_LOG" | sed 's/^/  - /' >&2
      FAILURES=$((FAILURES + 1))
      continue
    fi
    if [[ "$REQ_STATE" == "skip" ]]; then
      echo "[scope$scope_num] SKIP $script (requires not met)"
      printf '%s' "$REQ_LOG" | sed 's/^/  - /'
      SKIPPED=$((SKIPPED + 1))
      continue
    fi
    for ln in $REQ_MET; do
      echo "WARN: [requires] exceptions.yaml:$ln (rule=$rule): every requirement is in the merge base too, so the feature has merged and the entry does nothing. Remove it." >&2
    done
    echo "[scope$scope_num] Running $script"
    # A file, not a pipe to tee: a pipe would make the runner wait for any
    # background process the check leaves holding its output.
    rc=0
    started="$(date +%s)"
    if [[ "$capture_impact" == "1" ]]; then
      "$script" > "$out_file" 2> "$log" || rc=$?
      cat "$log" >&2
    else
      "$script" > "$log" 2>&1 || rc=$?
      cat "$log"
    fi
    seconds=$(( $(date +%s) - started ))
    echo "[scope$scope_num] $rule: exit $rc in ${seconds}s"
    record_timing "$rule" "$rc" "$seconds"
    case "$(check_outcome "$rc")" in
      pass)
        EXECUTED=$((EXECUTED + 1))
        if [[ "$capture_impact" == "1" ]]; then
          cat "$out_file" >> "$TMP_DIR/impact-raw.txt"
        fi
        ;;
      unchecked)
        UNCHECKED=$((UNCHECKED + 1))
        {
          echo "WARN: [scope$scope_num] $script exited 75: not checked on this machine (--fail-unchecked makes this a failure)"
          tail -n 5 "$log" | sed 's/^/    /'
        } >> "$UNCHECKED_REPORT"
        ;;
      fail)
        EXECUTED=$((EXECUTED + 1))
        FAILURES=$((FAILURES + 1))
        if [[ "$rc" == "75" ]]; then
          echo "FAIL: [scope$scope_num] $script exited 75 (not checked on this machine), a failure under --fail-unchecked or GUARDRAIL_FAIL_UNCHECKED=1" >&2
        else
          echo "FAIL: [scope$scope_num] $script exited non-zero" >&2
        fi
        ;;
    esac
  done < <(find "$dir" -maxdepth 1 -type f | LC_ALL=C sort)

  if [[ "$found" == "0" ]]; then
    echo "[scope$scope_num] No executable checks in $dir (skipped)"
  fi
}

echo "guardrail-runner: target=$TARGET_DIR base=$BASE_REF ($BASE_SHA) scope=$SCOPE"

load_exceptions "$(date +%Y-%m-%d)"
if [[ ${#EXPIRED_EXCEPTIONS[@]} -gt 0 ]]; then
  for expired in "${EXPIRED_EXCEPTIONS[@]}"; do
    echo "FAIL: Expired or invalid guardrail exception in $EXCEPTIONS_FILE: $expired" >&2
    FAILURES=$((FAILURES + 1))
  done
fi
if [[ ${#IGNORED_EXCEPTIONS[@]} -gt 0 ]]; then
  echo "NOTE: Ignored guardrail exceptions in $EXCEPTIONS_FILE:" >&2
  printf '  - %s\n' "${IGNORED_EXCEPTIONS[@]}" >&2
fi
if [[ ${#REQUIRES_ERRORS[@]} -gt 0 ]]; then
  for req_error in "${REQUIRES_ERRORS[@]}"; do
    echo "FAIL: Invalid requires entry in $EXCEPTIONS_FILE: $req_error" >&2
    FAILURES=$((FAILURES + 1))
  done
fi

EXECUTED=$((EXECUTED + 1))
if ! run_cleanliness_check "$TARGET_DIR" "$BASE_SHA"; then
  FAILURES=$((FAILURES + 1))
fi

if [[ -e "$WRAPPER_ROOT/.git" ]]; then
  EXECUTED=$((EXECUTED + 1))
  wrapper_worktrees="$(git -C "$WRAPPER_ROOT" worktree list --porcelain | awk '/^worktree /{sub(/^worktree /, ""); print}' | tail -n +2)"
  if [[ -n "$wrapper_worktrees" ]]; then
    echo "FAIL: [wrapper-worktrees] The wrapper repository has linked worktrees:" >&2
    printf '%s\n' "$wrapper_worktrees" | sed 's/^/  - /' >&2
    echo "Remove each with 'git worktree remove <path>' from the wrapper root, and create product worktrees" >&2
    echo "from the team repository: git -C ./<repo> worktree add ../worktrees/<task> -b <branch> <base>" >&2
    FAILURES=$((FAILURES + 1))
  else
    echo "[wrapper-worktrees] PASS: no worktrees of the wrapper repository"
  fi
fi

# Each enabled check records in its first 20 lines whether the team should own
# it: "team-proposal: personal: <why>" or "team-proposal: row: <Mistake Class>",
# the latter matching a table row of guardrails/team-proposals.md.
EXECUTED=$((EXECUTED + 1))
PROPOSALS_FILE="./guardrails/team-proposals.md"
unmarked=""
unmatched=""
while IFS= read -r check; do
  [[ -n "$check" && -x "$check" ]] || continue
  mark="$(head -n 20 "$check" | sed -n 's/.*team-proposal:[[:space:]]*//p' | head -n 1 | sed 's/[[:space:]]*$//')"
  case "$mark" in
    "personal:"*) value="${mark#personal:}" ;;
    "row:"*) value="${mark#row:}" ;;
    *) value="" ;;
  esac
  value="$(printf '%s' "$value" | sed 's/^[[:space:]]*//')"
  case "$value" in
    ""|"<"*) unmarked="$unmarked  - ${check#./}"$'\n'; continue ;;
  esac
  if [[ "$mark" == "row:"* ]] && ! { [[ -f "$PROPOSALS_FILE" ]] && grep '^[[:space:]]*|' "$PROPOSALS_FILE" | grep -Fq -- "$value"; }; then
    unmatched="$unmatched  - ${check#./}: row: $value"$'\n'
  fi
done < <(find ./guardrails/scope1-diff ./guardrails/scope2-cochange ./guardrails/scope3-impact ./guardrails/scope4-invariants -maxdepth 1 -type f 2>/dev/null | LC_ALL=C sort)
if [[ -n "$unmarked" || -n "$unmatched" ]]; then
  if [[ -n "$unmarked" ]]; then
    echo "FAIL: [team-proposal] These checks do not record whether the team should own them:" >&2
    printf '%s' "$unmarked" >&2
    echo "Decide for each, then add one comment line within its first 20 lines:" >&2
    echo "  # team-proposal: personal: <why it stays in this wrapper>" >&2
    echo "  # team-proposal: row: <Mistake Class of its row in guardrails/team-proposals.md>" >&2
  fi
  if [[ -n "$unmatched" ]]; then
    echo "FAIL: [team-proposal] guardrails/team-proposals.md has no table row containing the Mistake Class these checks name:" >&2
    printf '%s' "$unmatched" >&2
    echo "Add the row, with that text as its Mistake Class:" >&2
    echo "  | $(date +%Y-%m-%d) | <Mistake Class> | <clean change in the team repo> | proposed |" >&2
  fi
  FAILURES=$((FAILURES + 1))
else
  echo "[team-proposal] PASS: every enabled check records whether the team should own it"
fi

if [[ "$SCOPE" == "all" || "$SCOPE" == "1" ]]; then
  run_scope_dir 1 "./guardrails/scope1-diff" 0
fi

if [[ "$SCOPE" == "all" || "$SCOPE" == "2" ]]; then
  run_scope_dir 2 "./guardrails/scope2-cochange" 0
fi

if [[ "$SCOPE" == "all" || "$SCOPE" == "3" ]]; then
  : > "$TMP_DIR/impact-raw.txt"
  run_scope_dir 3 "./guardrails/scope3-impact" 1
  if [[ -s "$TMP_DIR/impact-raw.txt" ]]; then
    LC_ALL=C sort -u "$TMP_DIR/impact-raw.txt" \
      | LC_ALL=C comm -23 - "$CHANGED_FILES_FILE" > "$IMPACT_OUT"
    echo "[scope3] Wrote $(wc -l < "$IMPACT_OUT" | tr -d ' ') unchanged impact candidate(s) to $IMPACT_OUT"
  else
    : > "$IMPACT_OUT"
  fi
fi

if [[ "$SCOPE" == "all" || "$SCOPE" == "4" ]]; then
  run_scope_dir 4 "./guardrails/scope4-invariants" 0
fi

while IFS="$EXC_SEP" read -r e_rule e_path e_match e_max e_line; do
  [[ -n "$e_rule" && -n "$e_match" ]] || continue
  e_id="exceptions.yaml:$e_line (rule=$e_rule path=$e_path match=\"$e_match\" max=$e_max)"
  e_used="$(awk -F'\t' -v n="$e_line" '$5 == n { c++ } END { print c + 0 }' "$GUARDRAIL_FINDINGS_FILE")"
  if [[ "$e_used" -gt "$e_max" ]]; then
    echo "FAIL: [exceptions] $e_id matched $e_used finding(s), more than max. Narrow match, or ask a human to raise max." >&2
    FAILURES=$((FAILURES + 1))
  elif [[ "$e_used" -eq 0 && "$SCOPE" == "all" ]] && grep -Fxq -- "$e_path" "$CHANGED_FILES_FILE"; then
    echo "WARN: [exceptions] $e_id matched no finding, though its path is in this diff. The key changed or the change is gone: fix match or remove the entry." >&2
  fi
done <<< "$ACTIVE_EXCEPTIONS"

if [[ "$SCOPE" == "all" ]]; then
  while IFS="$EXC_SEP" read -r r_rule r_line r_rest; do
    [[ -n "$r_rule" && "$SEEN_RULES" != *" $r_rule "* ]] || continue
    SEEN_RULES="$SEEN_RULES$r_rule "
    echo "WARN: [requires] exceptions.yaml:$r_line (rule=$r_rule) names no executable check under ./guardrails/scope*/ (a check's rule is its file name without the extension)." >&2
  done <<< "$REQUIRES_ACTIVE"
fi

cat "$UNCHECKED_REPORT" >&2

if [[ "$FAILURES" -gt 0 ]]; then
  echo "FAIL: guardrail-runner finished with $FAILURES failure(s) across $EXECUTED check(s), $UNCHECKED not checked, $SKIPPED skipped by requires." >&2
  exit 1
fi

RUNNER_FINISHED="1"
echo "PASS: guardrail-runner ($EXECUTED check(s) passed, $UNCHECKED not checked, $SKIPPED skipped by requires; baseline=$BASELINE_FILE)"
