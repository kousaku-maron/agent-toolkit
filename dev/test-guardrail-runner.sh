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
expect_output "custom check reports the exception it used" "allowed by exception: src/report.ts"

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
expect_output "custom check reports the exception it used among several" "allowed by exception: src/report.ts"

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
