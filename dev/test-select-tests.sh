#!/usr/bin/env bash
set -euo pipefail

# Tests that dev/select-tests.sh, which .github/workflows/check.yml runs, picks
# the entry points each kind of change needs: a pull request runs the tests of
# the components it changes on ubuntu, and in the Bash 3.2 jobs only for a file
# that needs them, and never runs macOS, while a push to main and the daily
# schedule run every entry point on ubuntu and on macOS. Neither macOS nor the
# Bash 3.2 jobs run orca/'s tests.
#
#   ./dev/test-select-tests.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export GIT_CONFIG_NOSYSTEM=1 GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com \
  GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
FAILURES=0

check() {
  if [[ "$2" == "$3" ]]; then
    echo "ok   - $1"
  else
    printf 'FAIL - %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3"
    FAILURES=$((FAILURES + 1))
  fi
}

# A sandbox repository with stand-ins for this repository's entry points.
REPO="$SANDBOX/repo"
mkdir -p "$REPO/dev/lib"
cp "$ROOT/dev/run-all.sh" "$ROOT/dev/select-tests.sh" "$REPO/dev/"
cp "$ROOT/dev/lib/repo-files.sh" "$REPO/dev/lib/"
for t in dev/check-repo.sh dev/test-check-repo.sh dev/test-marketplace.sh \
  orca/lib/tests/test-lib.sh \
  orca/automations/tests/test-owner-contact.sh \
  orca/automations/bot-a/tests/test-bot-a.sh \
  orca/automations/bot-b/tests/test-bot-b.sh \
  overlays/pstack-out-of-tree/tests/test-framework.sh \
  plugins/mstack/tests/test-add-formal-verification-oracle.sh \
  plugins/mstack/tests/test-mstack.sh; do
  mkdir -p "$REPO/$(dirname "$t")"
  printf '#!/usr/bin/env bash\n' > "$REPO/$t"
  chmod +x "$REPO/$t"
done
ALL="dev/check-repo.sh dev/test-check-repo.sh dev/test-marketplace.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/bot-b/tests/test-bot-b.sh orca/automations/tests/test-owner-contact.sh orca/lib/tests/test-lib.sh overlays/pstack-out-of-tree/tests/test-framework.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh"
MAC_ALL="dev/check-repo.sh dev/test-check-repo.sh dev/test-marketplace.sh overlays/pstack-out-of-tree/tests/test-framework.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh"
# A shell script known only by its shebang, outside orca/.
mkdir -p "$REPO/.agents/skills/s"
printf '#!/bin/sh\necho run\n' > "$REPO/.agents/skills/s/run"
git -C "$REPO" init -q -b main
git -C "$REPO" add -A
git -C "$REPO" commit -qm base

# shard_list <n>: the JSON list of n shards.
shard_list() {
  local k=1 list=""
  while [[ "$k" -le "$1" ]]; do
    list="$list${list:+,}\"$k/$1\""
    k=$((k + 1))
  done
  echo "[$list]"
}

# outputs <ubuntu tests> <Bash 3.2 tests> [<macOS tests>]: the lines
# select-tests.sh prints when ubuntu runs the first list, the Bash 3.2 jobs the
# second and macOS the third, an empty one meaning they do not run, in
# $UBUNTU_SHARDS, $BASH32_SHARDS and $MACOS_SHARDS shards, by default one each.
outputs() {
  local bash32_shards=0 mac_shards=0
  [[ -z "$2" ]] || bash32_shards="${BASH32_SHARDS:-1}"
  [[ -z "${3:-}" ]] || mac_shards="${MACOS_SHARDS:-1}"
  echo "ubuntu_tests=$1"
  echo "ubuntu_shards=$(shard_list "${UBUNTU_SHARDS:-1}")"
  echo "macos_tests=${3:-}"
  echo "macos_shards=$(shard_list "$mac_shards")"
  echo "bash32_tests=$2"
  echo "bash32_shards=$(shard_list "$bash32_shards")"
}

# changed <what> <ubuntu tests> <Bash 3.2 tests> <path>...: checks a pull request
# that changes the paths.
changed() {
  local what="$1" ubuntu="$2" bash32="$3"
  shift 3
  check "$what" "$(outputs "$ubuntu" "$bash32")" "$(printf '%s\n' "$@" | "$REPO/dev/select-tests.sh" --changed)"
}

BOT_A="dev/check-repo.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/tests/test-owner-contact.sh"
ORCA="dev/check-repo.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/bot-b/tests/test-bot-b.sh orca/automations/tests/test-owner-contact.sh orca/lib/tests/test-lib.sh"
MSTACK="dev/check-repo.sh dev/test-marketplace.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh"
FRAMEWORK="dev/check-repo.sh overlays/pstack-out-of-tree/tests/test-framework.sh"

changed "one bot: its tests and the shared bot test, ubuntu only" "$BOT_A" "" \
  orca/automations/bot-a/scripts/run.py orca/automations/bot-a/README.md
changed "the shared bot test: itself, ubuntu only" "dev/check-repo.sh orca/automations/tests/test-owner-contact.sh" "" \
  orca/automations/tests/test-owner-contact.sh
changed "orca/lib: every bot and orca/lib, ubuntu only" "$ORCA" "" orca/lib/install.py
changed "the orca/ README: every orca/ test, ubuntu only" "$ORCA" "" orca/README.md
changed "a shell script in a bot: ubuntu only" "$BOT_A" "" orca/automations/bot-a/scripts/run.sh
changed "plugins/mstack code: its tests and the marketplace test, ubuntu and Bash 3.2" "$MSTACK" "$MSTACK" \
  plugins/mstack/skills/capture/scripts/capture.mjs
changed "plugins/mstack Markdown: its tests and the marketplace test, ubuntu only" "$MSTACK" "" \
  plugins/mstack/skills/capture/SKILL.md
changed "the framework: its tests, ubuntu and Bash 3.2" "$FRAMEWORK" "$FRAMEWORK" \
  overlays/pstack-out-of-tree/scripts/install.sh
changed "framework Markdown: its tests, ubuntu only" "$FRAMEWORK" "" overlays/pstack-out-of-tree/playbooks/wrapper-pr.md
changed "orca-build: dev/check-repo.sh, ubuntu only" dev/check-repo.sh "" \
  vscode-extensions/orca-build/src/extension.ts
changed "orca/ and plugins/mstack together: both sets, and Bash 3.2 without orca/'s" \
  "dev/check-repo.sh dev/test-marketplace.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/tests/test-owner-contact.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh" \
  "$MSTACK" orca/automations/bot-a/x plugins/mstack/y
for path in README.md README.ja.md AGENTS.md CLAUDE.md docs/guide.md \
  .agents/capture/page.mjs; do
  changed "$path: dev/check-repo.sh, ubuntu only" dev/check-repo.sh "" "$path"
done
# dev/test-check-repo.sh costs 250 in four parts, so a change that runs it
# takes four shards on each system that runs it; ubuntu's budget is 80 a shard.
UBUNTU_SHARDS=4
changed "the Japanese allowlist: dev/test-check-repo.sh, which appends to it, ubuntu only, in four shards" \
  "dev/check-repo.sh dev/test-check-repo.sh" "" dev/japanese-allowlist.txt
unset UBUNTU_SHARDS
for path in plugins/README.md plugins/README.ja.md .claude-plugin/marketplace.json; do
  changed "$path: the marketplace test, ubuntu only" "dev/check-repo.sh dev/test-marketplace.sh" "" "$path"
done
SKILL_A="dev/check-repo.sh orca/automations/bot-a/tests/test-bot-a.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh"
changed "a project skill named after a bot: that bot's tests and the oracle skill's, ubuntu only" \
  "$SKILL_A" "" .agents/skills/bot-a-model/Model.tla
changed "a project skill symlink under .claude/skills: that bot's tests and the oracle skill's, ubuntu only" \
  "$SKILL_A" "" .claude/skills/bot-a-model
changed "a project skill named as a bot: that bot's tests and the oracle skill's, ubuntu only" \
  "$SKILL_A" "" .agents/skills/bot-a/SKILL.md
changed "a project skill whose name only starts like a bot's: the oracle skill's tests, ubuntu only" \
  "dev/check-repo.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh" "" .agents/skills/bot-ab-model/SKILL.md
changed "a shell script in a bot's project skill: those tests, and Bash 3.2 with the oracle skill's" \
  "$SKILL_A" "dev/check-repo.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh" .agents/skills/bot-a-model/check.sh
changed "a shell script known by its shebang: Bash 3.2 too" \
  "dev/check-repo.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh" \
  "dev/check-repo.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh" .agents/skills/s/run
UBUNTU_SHARDS=4 BASH32_SHARDS=3 MACOS_SHARDS=2
for path in dev/run-all.sh .github/workflows/check.yml vscode-extensions/other/a newfolder/a; do
  changed "$path: everything, and Bash 3.2 without orca/'s tests" "$ALL" "$MAC_ALL" orca/lib/install.py "$path"
done

for event in push schedule workflow_dispatch; do
  check "a $event run: everything, and macOS without orca/'s tests" "$(outputs "$ALL" "" "$MAC_ALL")" "$("$REPO/dev/select-tests.sh" --event "$event")"
done
check "a pull request with no parent to diff: everything, and Bash 3.2 without orca/'s tests" "$(outputs "$ALL" "$MAC_ALL")" \
  "$("$REPO/dev/select-tests.sh" --event pull_request 2> /dev/null)"
unset UBUNTU_SHARDS BASH32_SHARDS MACOS_SHARDS
changed "no change: dev/check-repo.sh, ubuntu only" dev/check-repo.sh ""

# --ubuntu-shard <k>: what the k-th ubuntu job runs.
shard_of() { printf '%s\n' "$2" | "$REPO/dev/select-tests.sh" --changed --ubuntu-shard "$1"; }
for k in 1 2 3 4; do
  check "everything, ubuntu job $k of the 4 shards: its shard, with shellcheck for its part of dev/test-check-repo.sh" \
    "$(printf 'shard=%s\ntests=%s\nneeds_shellcheck=yes' "$k/4" "$ALL")" "$(shard_of "$k" newfolder/a)"
done
check "everything, ubuntu job 5: nothing to run" "$(printf 'shard=\ntests=%s\nneeds_shellcheck=no' "$ALL")" "$(shard_of 5 newfolder/a)"
check "one bot, ubuntu job 1: the one shard, with shellcheck for dev/check-repo.sh" \
  "$(printf 'shard=1/1\ntests=%s\nneeds_shellcheck=yes' "$BOT_A")" "$(shard_of 1 orca/automations/bot-a/x)"
check "one bot, ubuntu job 2: nothing to run" "$(printf 'shard=\ntests=%s\nneeds_shellcheck=no' "$BOT_A")" "$(shard_of 2 orca/automations/bot-a/x)"
rc=0; shard_of 0 README.md > /dev/null 2>&1 || rc=$?
check "--ubuntu-shard 0 is a usage error" 2 "$rc"

# check.yml starts one ubuntu job for each of the UBUNTU_MAX shards.
max="$(sed -n 's/^UBUNTU_BUDGET=[0-9]* UBUNTU_MAX=\([0-9]*\)$/\1/p' "$ROOT/dev/select-tests.sh")"
jobs="$(sed -n 's/^ *k: \[\(.*\)\]$/\1/p' "$ROOT/.github/workflows/check.yml" | tr ',' '\n' | grep -c .)"
check "check.yml starts UBUNTU_MAX ubuntu jobs" "$max" "$jobs"

# A pull request run checks out the merge commit, whose first parent is the base.
git -C "$REPO" switch -q -c topic
echo change >> "$REPO/orca/automations/bot-b/tests/test-bot-b.sh"
git -C "$REPO" commit -qam "change bot-b"
git -C "$REPO" switch -q main
echo change >> "$REPO/plugins/mstack/tests/test-mstack.sh"
git -C "$REPO" commit -qam "change main"
git -C "$REPO" merge -q --no-ff -m merge topic
check "a pull request run reads what the merge commit adds to the base" \
  "$(outputs "dev/check-repo.sh orca/automations/bot-b/tests/test-bot-b.sh orca/automations/tests/test-owner-contact.sh" "")" \
  "$("$REPO/dev/select-tests.sh" --event pull_request)"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-select-tests: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-select-tests: all passed."
