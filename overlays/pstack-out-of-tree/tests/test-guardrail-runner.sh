#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for scripts/guardrail-runner.sh, focused on its
# built-in cleanliness check, exceptions handling, and the helpers for
# wrapper checks (lib/check-helpers.sh) through the wrapper-template examples.
# Builds a throwaway team repo and wrapper under mktemp -d with an isolated
# HOME, so it never touches the developer's real configuration.
#
#   ./overlays/pstack-out-of-tree/tests/test-guardrail-runner.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
RUNNER="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)/scripts/guardrail-runner.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
export GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME"
git config --global user.email "test@example.invalid"
git config --global user.name "test"
git config --global init.defaultBranch main

TODAY="$(date +%Y-%m-%d)"
FUTURE="2999-12-31"
PAST="2000-01-01"

# Team repo that already tracks paths on the gate's forbidden list.
git init -q "$SANDBOX/team"
mkdir -p "$SANDBOX/team/.agents" "$SANDBOX/team/src"
echo "team skill" > "$SANDBOX/team/.agents/skill.md"
echo "app" > "$SANDBOX/team/src/app.ts"
git -C "$SANDBOX/team" add -A
git -C "$SANDBOX/team" commit -qm init

WRAPPER="$SANDBOX/wrapper"
mkdir -p "$WRAPPER/guardrails"
printf 'target_repo=app\n' > "$WRAPPER/.pstack-wrapper"
git clone -q "$SANDBOX/team" "$WRAPPER/app"

FAILURES=0

# TEST_PART=<k>/<n> runs the runner only for every n-th expect, counted in the
# order the test makes them, so CI can split this test across jobs. Every part
# still sets up each case the same way. A check that reads the last expect's
# output runs where that expect ran (LAST). A section whose checks read what
# several runs left behind is a block (block): its expects all run in the part
# the block falls to.
PART="${TEST_PART:-1/1}"
PART_K="${PART%/*}" PART_N="${PART#*/}"
SEQ=0 BLOCK="" LAST=mine
mine() {
  SEQ=$((SEQ + 1))
  [[ $(((SEQ - 1) % PART_N)) -eq $((PART_K - 1)) ]]
}
block() { if mine; then BLOCK=mine; else BLOCK=other; fi; }
end_block() { BLOCK=""; }
mine_check() {
  case "$BLOCK" in
    mine) return 0 ;;
    other) return 1 ;;
    *) mine ;;
  esac
}

reset_case() {
  git -C "$WRAPPER/app" reset -q --hard origin/HEAD
  git -C "$WRAPPER/app" clean -qfd
  printf 'exceptions: []\n' > "$WRAPPER/guardrails/exceptions.yaml"
}

write_exception() {
  # write_exception <path> <expires> [approved_by]
  cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOF
exceptions:
  - rule: "cleanliness-gate"
    path: "$1"
    reason: "Team asked for this edit"
    approved_by: "${3-someone}"
    expires: "$2"
EOF
}

expect() {
  # expect <pass|fail> <case name> [runner args...]
  local want="$1" name="$2" got
  shift 2
  if mine_check; then LAST=mine; else LAST=other; return 0; fi
  if (cd "$WRAPPER" && "$RUNNER" "$@" >"$SANDBOX/out.txt" 2>&1); then got="pass"; else got="fail"; fi
  if [[ "$got" == "$want" ]]; then
    echo "ok   - $name"
  else
    echo "FAIL - $name (want $want, got $got)"
    sed 's/^/       /' "$SANDBOX/out.txt"
    FAILURES=$((FAILURES + 1))
  fi
}

expect_output() {
  # expect_output <case name> <fixed string>: the last expect run printed it
  [[ "$LAST" == mine ]] || return 0
  if grep -Fq -- "$2" "$SANDBOX/out.txt"; then
    echo "ok   - $1"
  else
    echo "FAIL - $1 (output lacks '$2')"
    sed 's/^/       /' "$SANDBOX/out.txt"
    FAILURES=$((FAILURES + 1))
  fi
}

reset_case
expect pass "team already tracks .agents/, untouched"

reset_case
echo "change" >> "$WRAPPER/app/src/app.ts"
expect pass "product code edit"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
expect fail "edit team-owned .agents/skill.md without exception (uncommitted)"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
git -C "$WRAPPER/app" commit -qam "edit team skill"
expect fail "edit team-owned .agents/skill.md without exception (committed)"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
git -C "$WRAPPER/app" commit -qam "edit team skill"
write_exception ".agents/skill.md" "$FUTURE"
expect pass "approved exception covers the edited path"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
write_exception ".agents/skill.md" "$TODAY"
expect pass "exception is still valid on its expires date"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
write_exception ".agents/skill.md" "$PAST"
expect fail "expired exception is ignored"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
write_exception ".agents/skill.md" "$FUTURE" ""
expect fail "exception without approved_by is ignored"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
echo "bot rule" > "$WRAPPER/app/.agents/bot-guardrail.md"
write_exception ".agents/skill.md" "$FUTURE"
expect fail "exception for one file does not cover a new file in the same directory"

reset_case
mkdir -p "$WRAPPER/app/guardrails"
echo "bot" > "$WRAPPER/app/guardrails/check.sh"
write_exception ".agents/" "$FUTURE"
expect fail "exception path is exact, not a directory prefix"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
expect fail "cleanliness check runs even with --scope 3" --scope 3

# pstack's log.sh adds each decision log to info/exclude, so git status omits it.
APP_EXCLUDE="$WRAPPER/app/.git/info/exclude"
cp "$APP_EXCLUDE" "$SANDBOX/exclude.orig"
for log in decisions.tsv .audit/task.tsv; do
  reset_case
  mkdir -p "$(dirname "$WRAPPER/app/$log")"
  echo "row" > "$WRAPPER/app/$log"
  printf '/%s\n' "$log" >> "$APP_EXCLUDE"
  expect fail "decision log hidden by info/exclude: $log"
  expect_output "the hidden decision log is named: $log" "working-tree: $log"
  write_exception "$log" "$FUTURE"
  expect pass "approved exception covers the hidden decision log: $log"
  rm "$WRAPPER/app/$log"
  printf 'exceptions: []\n' > "$WRAPPER/guardrails/exceptions.yaml"
  expect pass "a leftover info/exclude line without its log passes: $log"
done

reset_case
git -C "$WRAPPER/app" worktree add -q "$WRAPPER/worktrees/log" -b log
echo "row" > "$WRAPPER/worktrees/log/decisions.tsv"
expect fail "decision log hidden by info/exclude in a task worktree" --target ./worktrees/log
expect pass "a log in one worktree does not fail another checkout"
git -C "$WRAPPER/app" worktree remove --force "$WRAPPER/worktrees/log"

reset_case
echo "row" > "$WRAPPER/app/decisions.tsv"
git -C "$WRAPPER/app" add -f decisions.tsv
git -C "$WRAPPER/app" commit -qm "team keeps its decision log"
expect pass "decision log already committed at the base passes" --base HEAD

reset_case
printf '/.claude/skills/\n/data/local.tsv\n' >> "$APP_EXCLUDE"
mkdir -p "$WRAPPER/app/.claude/skills" "$WRAPPER/app/data"
echo "mine" > "$WRAPPER/app/.claude/skills/own.md"
echo "row" > "$WRAPPER/app/data/local.tsv"
expect pass "other files a person hides through info/exclude pass"
rm -r "$WRAPPER/app/.claude" "$WRAPPER/app/data"
cp "$SANDBOX/exclude.orig" "$APP_EXCLUDE"

reset_case
cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOF
exceptions:
  - rule: "no-raw-sql"
    path: "src/app.ts"
    reason: "Legacy query"
    approved_by: "someone"
    expires: "$PAST"
EOF
expect fail "expired exception of another rule fails the runner"

# Several entries: each later "- rule:" line flushes the entry before it.
write_mixed_exceptions() {
  # write_mixed_exceptions <expires of the no-raw-sql entry>
  cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOF
exceptions:
  - rule: "no-raw-sql"
    path: "src/app.ts"
    reason: "Legacy query"
    approved_by: "someone"
    expires: "$1"
  # Missing approved_by.
  - rule: "cleanliness-gate"
    path: "AGENTS.md"
    reason: "Team asked for this edit"
    expires: "$FUTURE"
  - rule: "cleanliness-gate"
    path: ".agents/skill.md"
    reason: "Team asked for this edit"
    approved_by: "someone"
    expires: "$FUTURE"
EOF
}

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
write_mixed_exceptions "$FUTURE"
expect pass "several entries: the last one still covers its path"
expect_output "several entries: the incomplete one is noted" "rule=cleanliness-gate path=AGENTS.md (needs reason"

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
write_mixed_exceptions "$PAST"
expect fail "several entries: an expired one fails the runner"
expect_output "several entries: the expired one is named" "rule=no-raw-sql path=src/app.ts expires=$PAST"

reset_case
mkdir -p "$WRAPPER/app/packages/web/.claude/skills/verify"
echo "skill" > "$WRAPPER/app/packages/web/.claude/skills/verify/SKILL.md"
expect fail "nested .claude/skills/ inside a package"

reset_case
mkdir -p "$WRAPPER/app/.claude/skills/my-mode"
echo "skill" > "$WRAPPER/app/.claude/skills/my-mode/SKILL.md"
expect fail "any new .claude/skills/ entry, not only verify or formal-"

reset_case
mkdir -p "$WRAPPER/app/artifacts"
echo "png" > "$WRAPPER/app/artifacts/results.png"
expect fail "artifacts/ at the team repo root"

reset_case
echo "id" > "$WRAPPER/app/decision.tsv"
expect fail "decision.tsv (singular) at the team repo root"

reset_case
mkdir -p "$WRAPPER/app/src/artifacts" "$WRAPPER/app/docs"
echo "x" > "$WRAPPER/app/src/artifacts/build.ts"
echo "x" > "$WRAPPER/app/docs/todo.md"
expect pass "generic names deeper in the product tree are product code"

# --- Helpers for wrapper checks (lib/check-helpers.sh), through the shipped examples.
TEMPLATE="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)/wrapper-template/guardrails"

write_sql_exception() {
  # write_sql_exception <path> <expires> [approved_by]
  cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOT
exceptions:
  - rule: "no-raw-sql"
    path: "$1"
    reason: "Legacy query"
    approved_by: "${3-someone}"
    expires: "$2"
EOT
}

mkdir -p "$WRAPPER/guardrails/scope1-diff" "$WRAPPER/guardrails/scope4-invariants"
cp "$TEMPLATE/scope1-diff/example-no-raw-sql.sh" "$WRAPPER/guardrails/scope1-diff/"
chmod +x "$WRAPPER/guardrails/scope1-diff/example-no-raw-sql.sh"
SQL_CHECK_FAIL="FAIL: [scope1] ./guardrails/scope1-diff/example-no-raw-sql.sh exited non-zero"

reset_case
echo 'db.run("SELECT id FROM users")' > "$WRAPPER/app/src/report.ts"
expect fail "raw SQL without exception" --scope 1

reset_case
echo 'db.run("SELECT id FROM users")' > "$WRAPPER/app/src/report.ts"
write_sql_exception "src/report.ts" "$FUTURE"
expect pass "approved no-raw-sql exception lets the custom check pass" --scope 1
expect_output "custom check reports the exception it used" "excepted by exceptions.yaml:2: src/report.ts"

reset_case
echo 'db.run("SELECT id FROM users")' > "$WRAPPER/app/src/report.ts"
write_sql_exception "src/report.ts" "$PAST"
expect fail "expired no-raw-sql exception" --scope 1
expect_output "custom check ignores the expired exception" "$SQL_CHECK_FAIL"

reset_case
echo 'db.run("SELECT id FROM users")' > "$WRAPPER/app/src/report.ts"
write_sql_exception "src/report.ts" "$FUTURE" ""
expect fail "no-raw-sql exception without approved_by" --scope 1
expect_output "custom check ignores the incomplete exception" "$SQL_CHECK_FAIL"
expect_output "runner notes the incomplete exception" "rule=no-raw-sql path=src/report.ts (needs reason"

reset_case
echo 'db.run("SELECT id FROM users")' > "$WRAPPER/app/src/report.ts"
write_exception "src/report.ts" "$FUTURE"
expect fail "an exception of another rule does not cover the path" --scope 1

reset_case
echo 'db.run("SELECT id FROM users")' > "$WRAPPER/app/src/report.ts"
cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOT
exceptions:
  - rule: "cleanliness-gate"
    path: "src/report.ts"
    reason: "Team asked for this edit"
    approved_by: "someone"
    expires: "$FUTURE"
  - rule: "no-raw-sql"
    path: "src/report.ts"
    reason: "Legacy query"
    approved_by: "someone"
    expires: "$FUTURE"
  - rule: "no-raw-sql"
    path: "src/other.ts"
    reason: "Legacy query"
EOT
expect pass "custom check finds its exception among several entries" --scope 1
expect_output "custom check reports the exception it used among several" "excepted by exceptions.yaml:7: src/report.ts"

# --- match and max: an exception that covers only the findings whose key
# (here the line's text) contains match, at most max of them.
write_match_exception() {
  # write_match_exception <match line or ""> <max line or "">
  {
    printf 'exceptions:\n  - rule: "no-raw-sql"\n    path: "src/report.ts"\n'
    [[ -z "$1" ]] || printf '    %s\n' "$1"
    [[ -z "$2" ]] || printf '    %s\n' "$2"
    printf '    reason: "One approved query"\n    approved_by: "someone"\n    expires: "%s"\n' "$FUTURE"
  } > "$WRAPPER/guardrails/exceptions.yaml"
}
two_queries() {
  printf '%s\n' 'db.run("SELECT id FROM orders")' 'db.run("SELECT * FROM users")' > "$WRAPPER/app/src/report.ts"
}

reset_case
two_queries
write_sql_exception "src/report.ts" "$FUTURE"
expect pass "match: an entry without match still covers every finding in the file"

reset_case
echo 'db.run("SELECT id FROM orders")' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "FROM orders"' 'max: 1'
expect pass "match: the entry covers the finding whose key contains match"
expect_output "match: the covered finding names the entry and its key" 'excepted by exceptions.yaml:2: src/report.ts (key: db.run("SELECT id FROM orders"))'

reset_case
two_queries
write_match_exception 'match: "FROM orders"' 'max: 1'
expect fail "match: another finding in the same file is not covered"
expect_output "match: the uncovered finding prints its key to copy into match" 'key: db.run("SELECT * FROM users")'

reset_case
echo 'db.run("SELECT id FROM orders")' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "from orders"' 'max: 1'
expect fail "match: comparison is case-sensitive"

reset_case
echo 'db.run("SELECT * FROM users")' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "SELECT * FROM"' 'max: 1'
expect pass "match: * in match is a literal character, not a wildcard"

reset_case
printf '%s\n' 'db.run("SELECT id FROM orders")' 'db.run("SELECT total FROM orders")' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "FROM orders"' 'max: 1'
expect fail "max: more findings than max fail the run"
expect_output "max: the check names the overused entry" "exceptions.yaml:2 already covers max=1 finding(s)"
expect_output "max: the runner names the overused entry" 'FAIL: [exceptions] exceptions.yaml:2 (rule=no-raw-sql path=src/report.ts match="FROM orders" max=1) matched 2 finding(s), more than max'

reset_case
printf '%s\n' 'db.run("SELECT id FROM orders")' 'db.run("SELECT total FROM orders")' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "FROM orders"' 'max: 2'
expect pass "max: findings up to max pass"

reset_case
echo 'db.run("SELECT id FROM orders")' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "FROM orders"' ''
expect fail "config: match without max disables the entry"
expect_output "config: the runner notes match without max" "exceptions.yaml:2 rule=no-raw-sql path=src/report.ts (match and max go together"

reset_case
echo 'db.run("SELECT id FROM orders")' > "$WRAPPER/app/src/report.ts"
write_match_exception '' 'max: 1'
expect fail "config: max without match disables the entry"
expect_output "config: the runner notes max without match" "(match and max go together"

reset_case
echo 'db.run("SELECT id FROM orders")' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "FROM orders"' 'max: 0'
expect fail "config: max below 1 disables the entry"
expect_output "config: the runner notes the invalid max" "(max must be an integer of 1 or more: 0)"

reset_case
echo 'const ok = 1' > "$WRAPPER/app/src/report.ts"
write_match_exception 'match: "FROM orders"' 'max: 1'
expect pass "unused: an entry whose path is in the diff but matched nothing passes"
expect_output "unused: it is reported as a warning" 'WARN: [exceptions] exceptions.yaml:2 (rule=no-raw-sql path=src/report.ts match="FROM orders" max=1) matched no finding'

reset_case
write_match_exception 'match: "FROM orders"' 'max: 1'
expect pass "unused: an entry whose path is not in the diff passes"
if [[ "$LAST" != mine ]]; then
  :
elif grep -Fq "WARN: [exceptions]" "$SANDBOX/out.txt"; then
  echo "FAIL - unused: an entry for another branch's file is not reported"; FAILURES=$((FAILURES + 1))
else
  echo "ok   - unused: an entry for another branch's file is not reported"
fi

reset_case
echo "change" >> "$WRAPPER/app/.agents/skill.md"
cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOT
exceptions:
  - rule: "cleanliness-gate"
    path: ".agents/skill.md"
    match: "skill"
    max: 1
    reason: "Team asked for this edit"
    approved_by: "someone"
    expires: "$FUTURE"
EOT
expect fail "an entry with match never covers a whole path (guardrail_excepted, cleanliness)"

# A check that calls guardrail_finding in a pipe's subshell and ignores its
# result: max still holds, because the runner counts the recorded findings.
cat > "$WRAPPER/guardrails/scope1-diff/sloppy.sh" <<'EOT'
#!/usr/bin/env bash
. "$GUARDRAIL_HELPERS"
printf 'a FROM orders\nb FROM orders\n' | while IFS= read -r k; do
  guardrail_finding no-raw-sql src/report.ts "$k" "raw SQL" || true
done
exit 0
EOT
chmod +x "$WRAPPER/guardrails/scope1-diff/sloppy.sh"
reset_case
write_match_exception 'match: "FROM orders"' 'max: 1'
expect fail "max: holds across subshells even when the check ignores the result"
expect_output "max: the runner reports the overuse" "matched 2 finding(s), more than max"
rm -f "$WRAPPER/guardrails/scope1-diff/sloppy.sh"

rm -f "$WRAPPER/guardrails/scope1-diff/example-no-raw-sql.sh"
cp "$TEMPLATE/scope4-invariants/example-todo-ratchet.sh" "$WRAPPER/guardrails/scope4-invariants/"
chmod +x "$WRAPPER/guardrails/scope4-invariants/example-todo-ratchet.sh"
rm -rf "$WRAPPER/artifacts"

# The ratchet cases read the baseline an earlier run recorded.
block
reset_case
expect pass "ratchet: 0 violations need no baseline" --scope 4

reset_case
printf 'a // TODO\nb // TODO\n' > "$WRAPPER/app/src/legacy.ts"
git -C "$WRAPPER/app" add -A
git -C "$WRAPPER/app" commit -qm "legacy todos"
git -C "$WRAPPER/app" update-ref refs/remotes/origin/HEAD HEAD
expect fail "ratchet: violations and no baseline" --scope 4
expect_output "ratchet: missing baseline names the fix" "--update-baseline"
expect pass "ratchet: --update-baseline records the count" --scope 4 --update-baseline
expect pass "ratchet: same count as the baseline" --scope 4

echo 'c // TODO' >> "$WRAPPER/app/src/legacy.ts"
echo 'd // TODO' > "$WRAPPER/app/src/new.ts"
expect fail "ratchet: count above the baseline" --scope 4
expect_output "ratchet: failure lists the new violations" "src/new.ts:1"

reset_case
printf 'a // TODO\n' > "$WRAPPER/app/src/legacy.ts"
expect pass "ratchet: count below the baseline" --scope 4

rm -f "$WRAPPER/guardrails/scope4-invariants/example-todo-ratchet.sh"
end_block

# --- requires: a rule's check runs only once the target holds what it needs.
cat > "$WRAPPER/guardrails/scope4-invariants/widget-invariants.sh" <<'EOT'
#!/usr/bin/env bash
echo "widget-invariants ran"
EOT
chmod +x "$WRAPPER/guardrails/scope4-invariants/widget-invariants.sh"

write_requires() {
  # write_requires <expires> <requires item lines...>
  local expires="$1" item
  shift
  {
    printf 'exceptions:\n  - rule: "widget-invariants"\n    requires:\n'
    for item in "$@"; do printf '      %s\n' "$item"; done
    printf '    reason: "Widget repo lands in the feature branch"\n    approved_by: "someone"\n    expires: "%s"\n' "$expires"
    # A later entry must still parse after the requires list.
    printf '  - rule: "cleanliness-gate"\n    path: ".agents/skill.md"\n    reason: "Team asked"\n    approved_by: "someone"\n    expires: "%s"\n' "$FUTURE"
  } > "$WRAPPER/guardrails/exceptions.yaml"
}
REQ_FILE='- file: "src/widget/repo.go"'
REQ_GREP='- grep: { path: "src/widget/repo.go", text: "func NewWidgetRepo(" }'
add_widget() {
  mkdir -p "$WRAPPER/app/src/widget"
  printf 'package widget\n\nfunc NewWidgetRepo() {}\n' > "$WRAPPER/app/src/widget/repo.go"
}
expect_no_output() {
  [[ "$LAST" == mine ]] || return 0
  if grep -Fq -- "$2" "$SANDBOX/out.txt"; then
    echo "FAIL - $1 (output has '$2')"; sed 's/^/       /' "$SANDBOX/out.txt"; FAILURES=$((FAILURES + 1))
  else
    echo "ok   - $1"
  fi
}

reset_case
write_requires "$FUTURE" "$REQ_FILE" "$REQ_GREP"
expect pass "requires: unmet in the target and the base skips the check"
expect_no_output "requires: the skipped check did not run" "widget-invariants ran"
expect_output "requires: the skip names the missing item" 'requires file "src/widget/repo.go": not in the target or the merge base yet'
expect_output "requires: the summary counts the skip" "1 skipped by requires"

reset_case
mkdir -p "$WRAPPER/app/src/widget"
echo 'package widget' > "$WRAPPER/app/src/widget/repo.go"
write_requires "$FUTURE" "$REQ_FILE" "$REQ_GREP"
expect pass "requires: every item must hold (file present, text absent skips)"
expect_no_output "requires: AND of items keeps the check off" "widget-invariants ran"

reset_case
add_widget
echo "change" >> "$WRAPPER/app/.agents/skill.md"
write_requires "$FUTURE" "$REQ_FILE" "$REQ_GREP"
expect pass "requires: met in the target runs the check (later entry still parses)"
expect_output "requires: the met check ran" "widget-invariants ran"
expect_no_output "requires: met in the target but not the base (feature branch) is not unused" "WARN: [requires]"
expect_output "requires: the summary counts no skip" "0 skipped by requires"

reset_case
write_requires "$PAST" "$REQ_FILE"
expect fail "requires: an expired entry fails the run"
expect_output "requires: the expired entry is named" "exceptions.yaml:2 rule=widget-invariants requires expires=$PAST"

reset_case
write_requires "$FUTURE" '- glob: "src/*.go"'
expect fail "requires: an unknown item fails the run"
expect_output "requires: the unknown item is named" "unknown requires item '- glob: \"src/*.go\"'"

reset_case
write_requires "$FUTURE" '- file: "src/widget/*.go"'
expect fail "requires: a wildcard path fails the run"
expect_output "requires: the wildcard is named" "file path takes no wildcards: src/widget/*.go"

reset_case
write_requires "$FUTURE" '- grep: { path: "src/widget/repo.go" }'
expect fail "requires: grep without text fails the run"

reset_case
cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOT
exceptions:
  - rule: "widget-invariants"
    requires:
      - file: "src/widget/repo.go"
    reason: "Widget repo lands in the feature branch"
    expires: "$FUTURE"
EOT
expect fail "requires: an entry without approved_by fails the run"
expect_output "requires: the missing field is named" "needs reason, approved_by, and expires"

reset_case
cat > "$WRAPPER/guardrails/exceptions.yaml" <<EOT
exceptions:
  - rule: "gadget-invariants"
    requires:
      - file: "src/gadget.go"
    reason: "Typo in the rule name"
    approved_by: "someone"
    expires: "$FUTURE"
EOT
expect pass "requires: an entry for no check passes"
expect_output "requires: an entry for no check is reported" "(rule=gadget-invariants) names no executable check"

# The merge base gains the widget repo; a branch that drops it must fail.
reset_case
add_widget
git -C "$WRAPPER/app" add -A
git -C "$WRAPPER/app" commit -qm "add widget repo"
git -C "$WRAPPER/app" update-ref refs/remotes/origin/HEAD HEAD
git -C "$WRAPPER/app" rm -q src/widget/repo.go
git -C "$WRAPPER/app" commit -qm "rename widget repo"
write_requires "$FUTURE" "$REQ_FILE" "$REQ_GREP"
expect fail "requires: an item in the merge base but gone from the target fails"
expect_output "requires: the failure says the branch removed it" 'requires file "src/widget/repo.go": in the merge base'
expect_no_output "requires: the check did not run" "widget-invariants ran"

reset_case
write_requires "$FUTURE" "$REQ_FILE" "$REQ_GREP"
expect pass "requires: met through the merge base runs the check"
expect_output "requires: the check ran on the base content" "widget-invariants ran"
expect_output "requires: met in the merge base (feature merged) is reported as unused" "WARN: [requires] exceptions.yaml:2 (rule=widget-invariants): every requirement is in the merge base too"

# The file merged, but one item's text exists only on this branch: not unused.
reset_case
echo 'func NewWidgetCache() {}' >> "$WRAPPER/app/src/widget/repo.go"
write_requires "$FUTURE" "$REQ_FILE" '- grep: { path: "src/widget/repo.go", text: "func NewWidgetCache(" }'
expect pass "requires: one item only in the target runs the check"
expect_output "requires: the partly merged check ran" "widget-invariants ran"
expect_no_output "requires: a partly merged entry is not unused" "WARN: [requires]"

rm -f "$WRAPPER/guardrails/scope4-invariants/widget-invariants.sh"

# --- Exit codes: 0 passed, 75 not checked on this machine, anything else failed.
# The timing and impact checks read what several runs wrote.
block
write_check() {
  # write_check <name> <exit code>: a scope1 check that prints 7 lines, then exits
  cat > "$WRAPPER/guardrails/scope1-diff/$1.sh" <<EOT
#!/usr/bin/env bash
for i in 1 2 3 4 5 6; do echo "$1: line \$i"; done
echo "$1: docker is not installed" >&2
exit $2
EOT
  chmod +x "$WRAPPER/guardrails/scope1-diff/$1.sh"
}
NOT_CHECKED_WARN="WARN: [scope1] ./guardrails/scope1-diff/needs-docker.sh exited 75: not checked on this machine (--fail-unchecked makes this a failure)"

reset_case
write_check needs-docker 75
expect pass "exit 75: a check that could not run does not fail the run" --scope 1
expect_output "exit 75: the summary counts it as not checked" "1 check(s) passed, 1 not checked, 0 skipped by requires"
expect_output "exit 75: a warning names the check and the flag" "$NOT_CHECKED_WARN"
expect_output "exit 75: the warning quotes the check's last output line" "    needs-docker: docker is not installed"
expect_no_output "exit 75: the warning keeps only the last 5 lines" "    needs-docker: line 1"

expect fail "exit 75: --fail-unchecked fails the run" --scope 1 --fail-unchecked
expect_output "exit 75: the failure names the flag" "exited 75 (not checked on this machine), a failure under --fail-unchecked"

export GUARDRAIL_FAIL_UNCHECKED=1
expect fail "exit 75: GUARDRAIL_FAIL_UNCHECKED=1 fails the run" --scope 1
unset GUARDRAIL_FAIL_UNCHECKED
rm -f "$WRAPPER/guardrails/scope1-diff/needs-docker.sh"

reset_case
write_check exits-three 3
expect fail "exit 3 is a failure, not 'not checked'"
expect_output "exit 3: reported as a failed check" "FAIL: [scope1] ./guardrails/scope1-diff/exits-three.sh exited non-zero"
rm -f "$WRAPPER/guardrails/scope1-diff/exits-three.sh"

reset_case
rm -f "$WRAPPER/artifacts/guardrail-timings.tsv"
write_check needs-docker 75
write_check quick-pass 0
cat > "$WRAPPER/guardrails/scope4-invariants/widget-invariants.sh" <<'EOT'
#!/usr/bin/env bash
echo "widget-invariants ran"
EOT
chmod +x "$WRAPPER/guardrails/scope4-invariants/widget-invariants.sh"
write_requires "$FUTURE" '- file: "src/not-yet.go"'
expect pass "a requires skip and an exit 75 are counted apart"
expect_output "the summary counts each kind once" "2 check(s) passed, 1 not checked, 1 skipped by requires"
expect_output "timings: the run prints each check's time" "[scope1] quick-pass: exit 0 in"
TIMINGS="$WRAPPER/artifacts/guardrail-timings.tsv"
TARGET_HEAD="$(git -C "$WRAPPER/app" rev-parse HEAD)"
expect_timing() {
  # expect_timing <case name> <awk condition on the TSV rows>
  [[ "$LAST" == mine ]] || return 0
  if [[ -f "$TIMINGS" ]] && awk -F'\t' -v head="$TARGET_HEAD" "$2 { found = 1 } END { exit !found }" "$TIMINGS"; then
    echo "ok   - $1"
  else
    echo "FAIL - $1"; sed 's/^/       /' "$TIMINGS" 2>/dev/null || true; FAILURES=$((FAILURES + 1))
  fi
}
expect_timing "timings: a new file starts with a header" 'NR == 1 && $0 == "datetime\trule\ttarget_head\texit\tseconds"'
expect_timing "timings: a row has the rule, target HEAD, exit code, and seconds" '$2 == "quick-pass" && $3 == head && $4 == "0" && $5 ~ /^[0-9]+$/'
expect_timing "timings: an exit 75 is recorded too" '$2 == "needs-docker" && $4 == "75"'
if [[ "$LAST" != mine ]]; then
  :
elif grep -Fq "widget-invariants" "$TIMINGS"; then
  echo "FAIL - timings: a check skipped by requires gets no row"; FAILURES=$((FAILURES + 1))
else
  echo "ok   - timings: a check skipped by requires gets no row"
fi
rm -f "$WRAPPER/guardrails/scope1-diff/needs-docker.sh" "$WRAPPER/guardrails/scope1-diff/quick-pass.sh" \
  "$WRAPPER/guardrails/scope4-invariants/widget-invariants.sh"

# A background process that keeps the check's output open must not hold up the runner.
reset_case
printf '#!/usr/bin/env bash\nsleep 6 &\necho started\nexit 0\n' > "$WRAPPER/guardrails/scope1-diff/bg-server.sh"
chmod +x "$WRAPPER/guardrails/scope1-diff/bg-server.sh"
bg_started="$(date +%s)"
expect pass "a check that leaves a background process passes" --scope 1
if [[ "$LAST" != mine ]]; then
  :
elif [[ $(( $(date +%s) - bg_started )) -lt 4 ]]; then
  echo "ok   - the runner does not wait for a check's background process"
else
  echo "FAIL - the runner does not wait for a check's background process"; FAILURES=$((FAILURES + 1))
fi
rm -f "$WRAPPER/guardrails/scope1-diff/bg-server.sh"

# Scope 3: stdout is the impact list, stderr goes to the terminal.
mkdir -p "$WRAPPER/guardrails/scope3-impact"
write_impact_check() {
  # write_impact_check <exit code>
  printf '#!/usr/bin/env bash\necho "src/caller.ts"\necho "callers: scanned 1 file" >&2\nexit %s\n' "$1" \
    > "$WRAPPER/guardrails/scope3-impact/callers.sh"
  chmod +x "$WRAPPER/guardrails/scope3-impact/callers.sh"
}
IMPACT="$WRAPPER/artifacts/impact-candidates.txt"

reset_case
write_impact_check 0
expect pass "scope 3: a passing check writes its impact list" --scope 3
expect_output "scope 3: its stderr reaches the terminal" "callers: scanned 1 file"
expect_no_output "scope 3: its stdout stays out of the terminal" "src/caller.ts"
if [[ "$LAST" != mine ]]; then
  :
elif [[ "$(cat "$IMPACT")" == "src/caller.ts" ]]; then
  echo "ok   - scope 3: the impact file holds the check's stdout"
else
  echo "FAIL - scope 3: the impact file holds the check's stdout"; FAILURES=$((FAILURES + 1))
fi

reset_case
write_impact_check 75
expect pass "scope 3: an exit 75 does not fail the run" --scope 3
expect_output "scope 3: the warning quotes the check's stderr" "    callers: scanned 1 file"
if [[ "$LAST" != mine ]]; then
  :
elif [[ ! -s "$IMPACT" ]]; then
  echo "ok   - scope 3: a check that was not checked adds no impact candidates"
else
  echo "FAIL - scope 3: a check that was not checked adds no impact candidates"; FAILURES=$((FAILURES + 1))
fi
rm -rf "$WRAPPER/guardrails/scope3-impact"

end_block

# --- guardrail_diff_matches, called the way a check calls it.
mkdir -p "$SANDBOX/tmp"
diff_matches() {
  # diff_matches <want 0|1|2> <case name> [guardrail_diff_matches args...]
  local want="$1" name="$2" got=0
  shift 2
  (
    export TARGET_DIR="$WRAPPER/app" BASE_SHA="$DIFF_BASE" WRAPPER_ROOT="$WRAPPER" TMPDIR="$SANDBOX/tmp"
    export GUARDRAIL_FINDINGS_FILE="$SANDBOX/findings.tsv"
    . "$(dirname "$RUNNER")/lib/check-helpers.sh"
    guardrail_diff_matches "$@"
  ) >"$SANDBOX/out.txt" 2>&1 || got=$?
  if [[ "$got" == "$want" ]]; then
    echo "ok   - $name"
  else
    echo "FAIL - $name (want $want, got $got)"
    sed 's/^/       /' "$SANDBOX/out.txt"
    FAILURES=$((FAILURES + 1))
  fi
}

reset_case
mkdir -p "$WRAPPER/app/docs"
printf 'removed_marker\n--minusminus_marker\nstay\n' > "$WRAPPER/app/src/diffme.ts"
printf 'docs\n' > "$WRAPPER/app/docs/notes.md"
git -C "$WRAPPER/app" add -A
git -C "$WRAPPER/app" commit -qm "diff fixtures"
git -C "$WRAPPER/app" update-ref refs/remotes/origin/HEAD HEAD
DIFF_BASE="$(git -C "$WRAPPER/app" rev-parse HEAD)"
printf 'added_marker\n++plusplus_marker\nstay\n' > "$WRAPPER/app/src/diffme.ts"
echo "docs_marker" >> "$WRAPPER/app/docs/notes.md"
printf 'untracked_marker' > "$WRAPPER/app/src/new.ts"

diff_matches 0 "diff: an added line matches by default" 'added_marker'
diff_matches 0 "diff: a removed line matches by default" 'removed_marker'
diff_matches 1 "diff: an unchanged line is not in the diff" 'stay'
diff_matches 0 "diff: --added finds an added line" --added 'added_marker'
diff_matches 1 "diff: --added skips removed lines" --added 'removed_marker'
diff_matches 0 "diff: --removed finds a removed line" --removed 'removed_marker'
diff_matches 1 "diff: --removed skips added lines" --removed 'added_marker'
diff_matches 0 "diff: --path keeps lines under the pathspec" --path docs 'docs_marker'
diff_matches 1 "diff: --path drops lines elsewhere" --path docs 'added_marker'
diff_matches 0 "diff: untracked file content counts as added" --added '^untracked_marker$'
diff_matches 1 "diff: untracked file content is never removed" --removed 'untracked_marker'
diff_matches 1 "diff: --path filters untracked files too" --path docs 'untracked_marker'
diff_matches 0 "diff: an added line starting with ++ keeps it" --added '^[+][+]plusplus_marker$'
diff_matches 0 "diff: a removed line starting with -- keeps it" --removed '^--minusminus_marker$'
diff_matches 1 "diff: +++ file headers are not content" '^[+][+] b/'
diff_matches 1 "diff: --- file headers are not content" '^-- a/'
diff_matches 1 "diff: diff --git and @@ lines are not content" '(^diff |^@@)'
diff_matches 2 "diff: no pattern is a usage error"
diff_matches 2 "diff: an unknown option is a usage error" --both 'x'
DIFF_BASE="0000000000000000000000000000000000000000"
diff_matches 2 "diff: a bad BASE_SHA is an error, not 'no match'" 'added_marker'
expect_output "diff: the error is reported" "FAIL: [guardrail_diff_matches]"
DIFF_BASE=""
diff_matches 2 "diff: an unset BASE_SHA is an error" 'added_marker'
DIFF_BASE="unborn"
diff_matches 0 "diff: unborn base searches untracked files" 'untracked_marker'
diff_matches 1 "diff: unborn base has no tracked changes" 'added_marker'
if [[ -z "$(ls -A "$SANDBOX/tmp")" ]]; then
  echo "ok   - diff: temp files are removed"
else
  echo "FAIL - diff: temp files are removed (left: $(ls -A "$SANDBOX/tmp"))"; FAILURES=$((FAILURES + 1))
fi

# A textconv diff driver rewrites what git diff prints; the helper searches the real lines.
reset_case
printf 'plain\n' > "$WRAPPER/app/src/data.dat"
git -C "$WRAPPER/app" add -A
DIFF_BASE="$(git -C "$WRAPPER/app" rev-parse HEAD)"
git -C "$WRAPPER/app" commit -qm "data fixture"
printf '*.dat diff=upper\n' > "$WRAPPER/app/.git/info/attributes"
git -C "$WRAPPER/app" config diff.upper.textconv "tr a-z A-Z <"
diff_matches 0 "textconv: the real added line matches" --added '^plain$'
diff_matches 1 "textconv: the converted text is not searched" --added 'PLAIN'
rm -f "$WRAPPER/app/.git/info/attributes"
git -C "$WRAPPER/app" config --unset diff.upper.textconv

# The SIGPIPE trap: grep -q exits at the first match, git dies writing the
# rest, and pipefail reports the pipe failed, so a match reads as "no match".
reset_case
echo "sigpipe_marker" > "$WRAPPER/app/src/a-first.ts"
awk 'BEGIN { for (i = 0; i < 200000; i++) printf "line %d of a large generated change\n", i }' > "$WRAPPER/app/src/zz-big.txt"
git -C "$WRAPPER/app" add -A
DIFF_BASE="$(git -C "$WRAPPER/app" rev-parse HEAD)"
old_rc=0
# shellcheck disable=SC2337 # this case reproduces that race
(set -o pipefail; git -C "$WRAPPER/app" diff "$DIFF_BASE" | grep -q sigpipe_marker) || old_rc=$?
if [[ "$old_rc" != "0" ]]; then
  echo "ok   - sigpipe: 'git diff | grep -q' misses a match near the top of a large diff (exit $old_rc)"
else
  echo "FAIL - sigpipe: 'git diff | grep -q' found the match; make the diff bigger so it reproduces"; FAILURES=$((FAILURES + 1))
fi
diff_matches 0 "sigpipe: guardrail_diff_matches finds the same match" 'sigpipe_marker'

# --- A merge not yet committed is judged like the merge commit it becomes.
# upstream is in BASE_REF (origin/HEAD); side is a branch BASE_REF lacks.
APP="$WRAPPER/app"
reset_case
mkdir -p "$WRAPPER/guardrails/scope1-diff"
cat > "$WRAPPER/guardrails/scope1-diff/no-marker.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
. "$GUARDRAIL_HELPERS"
echo "changed: $(tr '\n' ' ' < "$CHANGED_FILES_FILE")"
rc=0
guardrail_diff_matches --added 'banned_marker' || rc=$?
[[ "$rc" == "1" ]]
EOF
chmod +x "$WRAPPER/guardrails/scope1-diff/no-marker.sh"

commit_files() {
  # commit_files <branch> <start> <path>...: each path gets a banned_marker line
  local branch="$1" f
  git -C "$APP" checkout -q -B "$branch" "$2"
  shift 2
  for f in "$@"; do
    mkdir -p "$APP/$(dirname "$f")"
    echo "banned_marker" >> "$APP/$f"
  done
  git -C "$APP" add -A
  git -C "$APP" commit -qm "$branch"
}
MERGE_OLD="$(git -C "$APP" rev-parse HEAD)"
commit_files upstream "$MERGE_OLD" src/upstream.ts .agents/skill.md
commit_files side "$MERGE_OLD" src/side.ts .agents/side.md
git -C "$APP" update-ref refs/remotes/origin/HEAD upstream
git -C "$APP" checkout -q -B mine "$MERGE_OLD"
echo "mine" > "$APP/src/mine.ts"
git -C "$APP" add -A
git -C "$APP" commit -qm mine
MERGE_MINE="$(git -C "$APP" rev-parse HEAD)"

start_merge() {
  # start_merge <checkout> <commit>...: merge into mine and stop before the commit
  local dir="$1"
  shift
  git -C "$dir" reset -q --hard "$MERGE_MINE"
  git -C "$dir" clean -qfd
  git -C "$dir" merge -q --no-commit --no-ff "$@" >/dev/null 2>&1
}

expect_same_after_commit() {
  # expect_same_after_commit <case name> <checkout>: committing the merge
  # changes neither the base nor the changed files of the last expect run
  git -C "$2" commit -qm merge
  [[ "$LAST" == mine ]] || return 0
  grep -E '^(guardrail-runner: target|changed: )' "$SANDBOX/out.txt" > "$SANDBOX/during.txt"
  (cd "$WRAPPER" && "$RUNNER" --target "$2" >"$SANDBOX/out.txt" 2>&1) || true
  grep -E '^(guardrail-runner: target|changed: )' "$SANDBOX/out.txt" > "$SANDBOX/after.txt"
  if diff "$SANDBOX/during.txt" "$SANDBOX/after.txt" > "$SANDBOX/same.txt"; then
    echo "ok   - $1"
  else
    echo "FAIL - $1"; sed 's/^/       /' "$SANDBOX/same.txt"; FAILURES=$((FAILURES + 1))
  fi
}

start_merge "$APP" upstream
expect pass "merge in progress: violations already in BASE_REF are not this branch's"
expect_output "merge in progress: only this branch's file is changed" "changed: src/mine.ts "
expect_same_after_commit "merge in progress: same base and files after the commit" "$APP"

start_merge "$APP" upstream
echo "banned_marker" >> "$APP/src/mine.ts"
git -C "$APP" add -A
expect fail "merge in progress: this branch's own violation is found"
expect_output "merge in progress: the check is what failed" "no-marker.sh exited non-zero"

start_merge "$APP" upstream
echo "bot rule" > "$APP/.agents/bot.md"
git -C "$APP" add -A
expect fail "merge in progress: a staged bot file is found"
expect_output "merge in progress: the staged bot file is named" ": .agents/bot.md"

# git quotes a path that is not plain ASCII.
start_merge "$APP" upstream
echo "bot rule" > "$APP/.agents/規約.md"
git -C "$APP" add -A
expect fail "merge in progress: a staged bot file with a non-ASCII name is found"
git -C "$APP" commit -qm merge
expect fail "merge committed: a bot file with a non-ASCII name is found"

start_merge "$APP" upstream
echo "bot rule" >> "$APP/.agents/skill.md"
expect fail "merge in progress: an unstaged edit of a file upstream also changed is found"
expect_output "merge in progress: the unstaged edit is named" "working-tree: .agents/skill.md"

start_merge "$APP" upstream
echo "bot rule" > "$APP/.agents/bot.md"
git -C "$APP" add -A
expect fail "merge in progress: a staged bot file is found when BASE_REF does not resolve" --base no-such-ref
expect_output "merge in progress: that bot file is named" "working-tree: .agents/bot.md"

start_merge "$APP" side
expect fail "merge in progress: violations BASE_REF lacks still count"
expect_output "merge in progress: the side branch's bot file is named" ": .agents/side.md"
expect_same_after_commit "merge in progress: a side branch counts the same after the commit" "$APP"
expect_output "merge committed: the side branch's bot file is named" ": .agents/side.md"

# Octopus: upstream is the second line of MERGE_HEAD.
start_merge "$APP" side upstream
expect fail "octopus merge in progress: the side branch's violations count"
expect_output "octopus merge in progress: upstream's files do not" "changed: .agents/side.md src/mine.ts src/side.ts "
expect_same_after_commit "octopus merge in progress: same base and files after the commit" "$APP"

# In a linked worktree .git is a file, and MERGE_HEAD is in its own git dir.
git -C "$APP" worktree add -q --detach "$SANDBOX/app-wt" "$MERGE_MINE"
start_merge "$SANDBOX/app-wt" upstream
expect pass "linked worktree, merge in progress: violations in BASE_REF are not this branch's" --target "$SANDBOX/app-wt"
expect_same_after_commit "linked worktree, merge in progress: same base and files after the commit" "$SANDBOX/app-wt"
start_merge "$SANDBOX/app-wt" upstream
git -C "$APP" reset -q --hard "$MERGE_MINE"
expect pass "main checkout: a merge in a linked worktree does not move its base"
expect_output "main checkout: its base is still the old one" "($MERGE_OLD)"
git -C "$APP" worktree remove --force "$SANDBOX/app-wt"
rm -rf "$WRAPPER/guardrails/scope1-diff"

reset_case
git -C "$WRAPPER" init -q
expect pass "wrapper repository without linked worktrees"
git -C "$WRAPPER" commit -q --allow-empty -m init
git -C "$WRAPPER" worktree add -q --no-checkout "$SANDBOX/wrapper-wt" -b stray
expect fail "linked worktree of the wrapper repository (hook bypassed with --no-checkout)"
git -C "$WRAPPER" worktree remove --force "$SANDBOX/wrapper-wt"
expect pass "after removing the wrapper worktree"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-guardrail-runner: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-guardrail-runner: all cases passed."
