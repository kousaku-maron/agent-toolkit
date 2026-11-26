#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for scripts/guardrail-runner.sh, focused on its
# built-in cleanliness check, exceptions handling, and the helpers for
# wrapper checks (lib/check-helpers.sh) through the wrapper-template examples.
# Builds a throwaway team repo and wrapper under mktemp -d with an isolated
# HOME, so it never touches the developer's real configuration.
#
#   ./dev/test-guardrail-runner.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
RUNNER="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)/scripts/guardrail-runner.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
export GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME"
git config --global user.email "test@example.invalid"
git config --global user.name "test"
git config --global init.defaultBranch main

# Run the runner and the wrapper checks under /bin/bash: Bash 3.2 on macOS, the
# shell wrapper users get, even where a newer bash comes first on PATH (CI).
mkdir -p "$SANDBOX/bin"
ln -s /bin/bash "$SANDBOX/bin/bash"
export PATH="$SANDBOX/bin:$PATH"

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
if grep -Fq "WARN: [exceptions]" "$SANDBOX/out.txt"; then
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
