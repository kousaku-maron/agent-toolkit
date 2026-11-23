#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for scripts/guardrail-runner.sh, focused on its
# built-in cleanliness check and exceptions handling.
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
