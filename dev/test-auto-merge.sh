#!/usr/bin/env bash
set -euo pipefail

# Tests .github/scripts/merge-owner-pr.sh and merge-when-green.sh against a fake
# gh: which file lists the allowlist accepts, and when the scripts wait,
# merge, or leave the pull request alone.
#
#   ./dev/test-auto-merge.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
OWNER="$ROOT/.github/scripts/merge-owner-pr.sh"
GREEN="$ROOT/.github/scripts/merge-when-green.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME" "$SANDBOX/bin"
export PATH="$SANDBOX/bin:$PATH" REPO=o/r PR_NUMBER=7 HEAD_SHA=abc123 POLL_SECONDS=0
FAILURES=0
TAB="$(printf '\t')"

# The fake gh prints what the real one prints after --jq. FAKE/files holds
# "<status>\t<changed lines>\t<path>" lines, whose line counts add up to the
# pull request's total. FAKE/runs.<n> holds the check runs for the n-th poll
# (the last one repeats), and every merge call is appended to FAKE/merged.
FAKE="$SANDBOX/fake"
export FAKE
cat > "$SANDBOX/bin/gh" <<'GH'
#!/usr/bin/env bash
set -euo pipefail
case "$*" in
  "api repos/o/r/pulls/7 "*)
    # changed_files and additions + deletions; FAKE/count overrides the count.
    if [ -f "$FAKE/api-down" ]; then echo "fake gh: HTTP 502" >&2; exit 1; fi
    count=$(cat "$FAKE/count" 2>/dev/null || grep -c . "$FAKE/files" || true)
    printf '%s\t%s\n' "$count" "$(awk -F'\t' '{ n += $2 } END { print n + 0 }' "$FAKE/files")"
    ;;
  "api --paginate repos/o/r/pulls/7/files?per_page=100 --jq .[].filename") cut -f3 "$FAKE/files" ;;
  "api --paginate repos/o/r/pulls/7/files?per_page=100 "*) cut -f1,3 "$FAKE/files" ;;
  "api --paginate repos/o/r/commits/abc123/check-runs?per_page=100 "*)
    n=$(($(cat "$FAKE/polls") + 1))
    echo "$n" > "$FAKE/polls"
    # A script that would wait forever fails the test instead of hanging it.
    if [ "$n" -gt 20 ]; then echo "fake gh: still polling" >&2; exit 3; fi
    while [ ! -f "$FAKE/runs.$n" ]; do n=$((n - 1)); done
    cat "$FAKE/runs.$n"
    ;;
  "pr merge "*)
    # Stands in for a push during the wait: --match-head-commit no longer matches.
    if [ -f "$FAKE/moved" ]; then echo "head moved" >&2; exit 1; fi
    echo "$*" >> "$FAKE/merged"
    ;;
  *) echo "fake gh: unexpected: $*" >&2; exit 2 ;;
esac
GH
chmod +x "$SANDBOX/bin/gh"

GREEN_RUNS="check-repo (macos-latest)${TAB}completed${TAB}success
check-repo (ubuntu-latest)${TAB}completed${TAB}success
Workflow audit (zizmor)${TAB}completed${TAB}success
Secret scan (gitleaks)${TAB}completed${TAB}success
Auto-merge (owner)${TAB}in_progress${TAB}
Auto-merge (Dependabot)${TAB}completed${TAB}skipped"

# scenario <script> <files> <runs.1> [<runs.2> ...]: runs <script> against a
# fresh fake and sets RC, OUT, MERGED and POLLS.
scenario() {
  local script="$1" files="$2" n=1
  shift 2
  rm -rf "$FAKE"
  mkdir -p "$FAKE"
  printf '%s\n' "$files" | sed '/^$/d' > "$FAKE/files"
  echo 0 > "$FAKE/polls"
  for runs in "$@"; do
    printf '%s\n' "$runs" > "$FAKE/runs.$n"
    n=$((n + 1))
  done
  [ -z "${MOVED:-}" ] || touch "$FAKE/moved"
  [ -z "${COUNT:-}" ] || echo "$COUNT" > "$FAKE/count"
  [ -z "${API_DOWN:-}" ] || touch "$FAKE/api-down"
  OUT="$("$script" 2>&1)" && RC=0 || RC=$?
  MERGED="$(cat "$FAKE/merged" 2>/dev/null || true)"
  POLLS="$(cat "$FAKE/polls")"
}

expect() {
  # expect <merged|skipped|refused> <description> <script> <files> <runs...>
  local want="$1" name="$2" got
  shift 2
  scenario "$@"
  if [ -n "$MERGED" ] && [ "$RC" -eq 0 ]; then got=merged
  elif [ -z "$MERGED" ] && [ "$RC" -eq 0 ]; then got=skipped
  elif [ -z "$MERGED" ]; then got=refused
  else got="merged but exited $RC"
  fi
  if [ "$got" = "$want" ]; then
    echo "ok   - $name"
  else
    echo "FAIL - $name (want $want, got $got)"
    printf '%s\n' "$OUT" | sed 's/^/       /'
    FAILURES=$((FAILURES + 1))
  fi
}

# f <status> <path> [<lines>]: one line of the fake file list.
f() { printf '%s\t%s\t%s\n' "$1" "${3:-1}" "$2"; }
# An orca-build/ change also waits for the extension check, so these runs have it.
ALL_GREEN="$GREEN_RUNS
Extension (orca-build)${TAB}completed${TAB}success"
allow() { expect "$1" "allowlist: $2" "$OWNER" "$3" "$ALL_GREEN"; }

# The allowlist.
allow merged "the root README" "$(f modified README.md)"
allow merged "READMEs in several folders" "$(f modified README.ja.md; f added skills/README.md)"
allow merged "orca-build/ source and its README" "$(f modified orca-build/src/extension.ts; f modified orca-build/README.md)"
allow merged "a skill in skills/mstack/" "$(f modified skills/mstack/skills/capture/SKILL.md; f added skills/mstack/skills/capture/scripts/new.mjs)"
allow skipped "a README and another file" "$(f modified README.md; f modified dev/run-all.sh)"
allow skipped "AGENTS.md" "$(f modified AGENTS.md)"
allow skipped "CLAUDE.md beside a README" "$(f modified README.md; f modified CLAUDE.md)"
allow skipped "AGENTS.md in skills/mstack/" "$(f added skills/mstack/AGENTS.md)"
allow skipped "orca-build/package.json" "$(f modified orca-build/src/extension.ts; f modified orca-build/package.json)"
allow skipped "orca-build/package-lock.json" "$(f modified orca-build/package-lock.json)"
allow skipped "a lockfile in skills/mstack/" "$(f added skills/mstack/skills/capture/pnpm-lock.yaml)"
allow skipped "a dot file in orca-build/" "$(f modified orca-build/.vscodeignore)"
allow skipped "the plugin manifest" "$(f modified skills/mstack/.claude-plugin/plugin.json)"
allow skipped "the marketplace" "$(f modified .claude-plugin/marketplace.json)"
allow skipped "a workflow" "$(f modified .github/workflows/check.yml)"
allow skipped "a README in .github/" "$(f added .github/README.md)"
allow skipped "a SKILL.md in another plugin" "$(f modified skills/other/skills/x/SKILL.md)"
allow skipped "a README in another plugin" "$(f modified skills/other/README.md)"
allow skipped "a removed README" "$(f removed skills/README.md)"
allow skipped "a removed orca-build/ file" "$(f removed orca-build/src/old.ts)"
allow skipped "a renamed skills/mstack/ file" "$(f renamed skills/mstack/skills/capture/scripts/b.mjs)"
allow skipped "a mode-only change" "$(f changed README.md)"
allow skipped "another Markdown file at the root" "$(f added NOTES.md)"
allow skipped "a file only named like a README" "$(f added README.md.sh)"
allow skipped "the framework README" "$(f modified pstack-out-of-tree/README.md)"
allow skipped "a recipe README" "$(f modified pstack-out-of-tree/recipes/ja-pr/README.md)"
allow skipped "a README in playbooks/" "$(f added pstack-out-of-tree/playbooks/README.md)"
allow skipped "no files" ""
allow merged "300 changed lines" "$(f modified README.md 120; f modified orca-build/src/a.ts 180)"
allow skipped "301 changed lines" "$(f modified README.md 121; f modified orca-build/src/a.ts 180)"
COUNT=3001 allow skipped "a file list cut short by GitHub" "$(f modified README.md)"
API_DOWN=1 allow refused "no counts from GitHub" "$(f modified README.md)"
scenario "$OWNER" "$(f modified README.md; f modified AGENTS.md; f modified CLAUDE.md)" "$ALL_GREEN"
if printf '%s\n' "$OUT" | grep -qx 'modified CLAUDE.md'; then
  echo "ok   - the notice lists each file outside the allowlist on its own line"
else
  echo "FAIL - the notice lists each file outside the allowlist on its own line"
  printf '%s\n' "$OUT" | sed 's/^/       /'
  FAILURES=$((FAILURES + 1))
fi
check_merge_call() {
  if [ "$MERGED" = "pr merge 7 --repo o/r --merge --match-head-commit abc123" ]; then
    echo "ok   - a merge names the head commit it checked"
  else
    echo "FAIL - a merge names the head commit it checked (got '$MERGED')"
    FAILURES=$((FAILURES + 1))
  fi
}
scenario "$OWNER" "$(f modified README.md)" "$GREEN_RUNS"
check_merge_call

# Waiting and merging.
PENDING="$(printf '%s\n' "$GREEN_RUNS" | sed "s/^Secret scan (gitleaks)${TAB}completed${TAB}success\$/Secret scan (gitleaks)${TAB}in_progress${TAB}/")"
MISSING="$(printf '%s\n' "$GREEN_RUNS" | grep -v '^Workflow audit')"
FAILED="$(printf '%s\n' "$GREEN_RUNS" | sed "s/^\(check-repo (ubuntu-latest)${TAB}completed${TAB}\)success\$/\1failure/")"
SKIPPED="$(printf '%s\n' "$GREEN_RUNS" | sed "s/^\(Secret scan (gitleaks)${TAB}completed${TAB}\)success\$/\1skipped/")"
EXTRA_FAILED="$GREEN_RUNS
Other check${TAB}completed${TAB}failure"

expect merged "waits for a running check, then merges" "$OWNER" "$(f modified README.md)" "$PENDING" "$PENDING" "$GREEN_RUNS"
if [ "$POLLS" = 3 ]; then echo "ok   - it polled until the check finished"; else echo "FAIL - it polled until the check finished (polls: $POLLS)"; FAILURES=$((FAILURES + 1)); fi
expect merged "waits for a required check that has not started" "$OWNER" "$(f modified README.md)" "$MISSING" "$GREEN_RUNS"
expect refused "a failed check stops the merge" "$OWNER" "$(f modified README.md)" "$FAILED"
expect refused "a skipped check stops the merge" "$OWNER" "$(f modified README.md)" "$SKIPPED"
expect refused "a failed check outside the required list stops the merge" "$OWNER" "$(f modified README.md)" "$EXTRA_FAILED"
expect merged "Dependabot: an update outside orca-build/ merges" "$GREEN" "$(f modified .github/workflows/check.yml)" "$GREEN_RUNS"
expect merged "Dependabot: an orca-build/ update waits for its extension check" "$GREEN" "$(f modified orca-build/package.json)" "$GREEN_RUNS" "$ALL_GREEN"
if [ "$POLLS" = 2 ]; then echo "ok   - it waited for the extension check"; else echo "FAIL - it waited for the extension check (polls: $POLLS)"; FAILURES=$((FAILURES + 1)); fi
MOVED=1 expect refused "a push during the wait stops the merge" "$OWNER" "$(f modified README.md)" "$PENDING" "$GREEN_RUNS"
expect refused "Dependabot: no changed files refuses" "$GREEN" "" "$GREEN_RUNS"

# The workflow runs the scripts of the base commit, never the pull request's.
WF="$ROOT/.github/workflows/auto-merge.yml"
checkouts=$(grep -c 'uses: actions/checkout@' "$WF")
base_refs=$(grep -cx '          ref: ${{ github.event.pull_request.base.sha }}' "$WF")
if [ "$checkouts" -eq 2 ] && [ "$base_refs" -eq "$checkouts" ]; then
  echo "ok   - every checkout in auto-merge.yml takes the base commit"
else
  echo "FAIL - every checkout in auto-merge.yml takes the base commit ($base_refs of $checkouts)"
  FAILURES=$((FAILURES + 1))
fi

# step <job> <base dir>: runs the run: block of <job>'s last step in
# auto-merge.yml inside <base dir>, which stands for the base checkout.
step() {
  local block
  block=$(awk -v job="  $1:" '
    $0 == job { in_job = 1; next }
    in_job && /^  [a-z]/ { in_job = 0 }
    in_job && /^        run: \|$/ { grab = 1; out = ""; next }
    grab && /^          / { out = out substr($0, 11) "\n"; next }
    grab { grab = 0 }
    END { printf "%s", out }' "$WF")
  (cd "$2" && bash -e -c "$block")
}
step_case() {
  # step_case <merged|skipped|refused> <description> <job> <base dir> <files>
  local want="$1" name="$2" job="$3" base="$4" got
  rm -rf "$FAKE"
  mkdir -p "$FAKE"
  printf '%s\n' "$5" | sed '/^$/d' > "$FAKE/files"
  echo 0 > "$FAKE/polls"
  printf '%s\n' "$ALL_GREEN" > "$FAKE/runs.1"
  OUT="$(step "$job" "$base" 2>&1)" && RC=0 || RC=$?
  MERGED="$(cat "$FAKE/merged" 2>/dev/null || true)"
  if [ -n "$MERGED" ] && [ "$RC" -eq 0 ]; then got=merged
  elif [ -z "$MERGED" ] && [ "$RC" -eq 0 ]; then got=skipped
  else got=refused
  fi
  if [ "$got" = "$want" ]; then
    echo "ok   - $name"
  else
    echo "FAIL - $name (want $want, got $got)"
    printf '%s\n' "$OUT" | sed 's/^/       /'
    FAILURES=$((FAILURES + 1))
  fi
}
NO_SCRIPTS="$SANDBOX/base-without-scripts"
WITH_SCRIPTS="$SANDBOX/base-with-scripts"
mkdir -p "$NO_SCRIPTS" "$WITH_SCRIPTS/.github"
cp -R "$ROOT/.github/scripts" "$WITH_SCRIPTS/.github/scripts"
step_case skipped "owner job: a base without the scripts leaves the pull request alone" owner "$NO_SCRIPTS" "$(f modified README.md)"
UPDATE_TYPE=version-update:semver-patch step_case skipped "Dependabot job: a base without the scripts leaves the pull request alone" dependabot "$NO_SCRIPTS" "$(f modified orca-build/src/a.ts)"
step_case merged "owner job: the base scripts merge an allowed change" owner "$WITH_SCRIPTS" "$(f modified README.md)"
step_case skipped "owner job: a pull request that rewrites the base's allowlist is left for a person" owner "$WITH_SCRIPTS" "$(f modified .github/scripts/merge-owner-pr.sh; f modified README.md)"
UPDATE_TYPE=version-update:semver-patch step_case merged "Dependabot job: the base scripts merge a patch update" dependabot "$WITH_SCRIPTS" "$(f modified .github/workflows/check.yml)"
UPDATE_TYPE=version-update:semver-major step_case skipped "Dependabot job: a major update is left for a person" dependabot "$WITH_SCRIPTS" "$(f modified .github/workflows/check.yml)"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-auto-merge: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-auto-merge: all passed."
