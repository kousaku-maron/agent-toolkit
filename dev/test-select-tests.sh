#!/usr/bin/env bash
set -euo pipefail

# Tests that dev/select-tests.sh, which .github/workflows/check.yml and
# run-all.sh --changed run, picks the entry points each kind of change needs: a
# pull request runs the tests of the components it changes, and of the units
# under orca/ that use them, on ubuntu, and in the Bash 3.2 jobs only for a file
# that needs them, and never runs macOS, while a push to main and the daily
# schedule run every entry point on ubuntu and on macOS. Neither macOS nor the
# Bash 3.2 jobs run orca/'s tests, and the Bash 3.2 jobs skip the relay's too.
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
cp "$ROOT/dev/lib/repo-files.sh" "$ROOT/dev/lib/orca-users.awk" "$REPO/dev/lib/"
for t in dev/check-repo.sh dev/test-auto-merge.sh dev/test-check-repo.sh dev/test-marketplace.sh \
  orca/lib/tests/test-lib.sh \
  orca/automations/tests/test-owner-contact.sh \
  orca/automations/bot-a/tests/test-bot-a.sh \
  orca/automations/bot-b/tests/test-bot-b.sh \
  orca/plugins/panel/tests/test-panel.sh \
  apps/pstack-out-of-tree/tests/test-framework.sh \
  plugins/mstack/tests/test-add-formal-verification-oracle.sh \
  plugins/mstack/tests/test-mstack.sh \
  apps/bot-network/tests/test-bot-network.sh; do
  mkdir -p "$REPO/$(dirname "$t")"
  printf '#!/usr/bin/env bash\n' > "$REPO/$t"
  chmod +x "$REPO/$t"
done
ALL="dev/check-repo.sh apps/bot-network/tests/test-bot-network.sh apps/pstack-out-of-tree/tests/test-framework.sh dev/test-auto-merge.sh dev/test-check-repo.sh dev/test-marketplace.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/bot-b/tests/test-bot-b.sh orca/automations/tests/test-owner-contact.sh orca/lib/tests/test-lib.sh orca/plugins/panel/tests/test-panel.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh"
MAC_ALL="dev/check-repo.sh apps/bot-network/tests/test-bot-network.sh apps/pstack-out-of-tree/tests/test-framework.sh dev/test-auto-merge.sh dev/test-check-repo.sh dev/test-marketplace.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh"
# workerd, which the relay's tests start, does not run in the container.
BASH32_ALL="dev/check-repo.sh apps/pstack-out-of-tree/tests/test-framework.sh dev/test-auto-merge.sh dev/test-check-repo.sh dev/test-marketplace.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh"
# A shell script known only by its shebang, outside orca/.
mkdir -p "$REPO/.agents/skills/s"
printf '#!/bin/sh\necho run\n' > "$REPO/.agents/skills/s/run"
# Who uses whom under orca/: bot-a uses mid, which uses base, and shelled; bot-b
# uses pkg; orca/automations/tests/ uses panel.
# Nothing uses lone: bot-b has its name only in comments, in Markdown, and in
# longer words.
file() {
  mkdir -p "$REPO/$(dirname "$1")"
  printf '%s\n' "${@:2}" > "$REPO/$1"
}
file orca/README.md "lone"
file orca/README.ja.md "lone"
file orca/lib/base.py "X = 1"
file orca/lib/mid.py "from base import X"
file orca/lib/shelled.py "print(1)"
file orca/lib/lone.py "X = 2"
file orca/lib/pkg/__init__.py ""
file orca/lib/pkg/inner.py "X = 3"
file orca/lib/data.json "{}"
file orca/lib/tests/test_lib.py "import base"
file orca/automations/bot-a/scripts/run.py "import mid"
file orca/automations/bot-a/install.sh '#!/usr/bin/env bash' 'exec python3 "$HERE/../../lib/shelled.py" "$@"'
file orca/automations/bot-a/README.md "bot-a"
file orca/automations/bot-b/scripts/run.py "# lone" "  # import lone" "from pkg.inner import X" "alone = loner = lone_2 = X"
file orca/automations/bot-b/scripts/page.js "  // lone"
file orca/automations/bot-b/README.md "lone"
file orca/automations/tests/cards.test.js 'open("../../plugins/panel/panel.js")'
file orca/plugins/panel/panel.js "show()"
printf 'ignored.txt\n' > "$REPO/.gitignore"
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

BOT_A="dev/check-repo.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/tests/test-owner-contact.sh orca/lib/tests/test-lib.sh"
ORCA="dev/check-repo.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/bot-b/tests/test-bot-b.sh orca/automations/tests/test-owner-contact.sh orca/lib/tests/test-lib.sh orca/plugins/panel/tests/test-panel.sh"
# Every test under orca/, and the two that check that orca/ files exist.
ORCA_GONE="dev/check-repo.sh dev/test-auto-merge.sh ${ORCA#* } plugins/mstack/tests/test-add-formal-verification-oracle.sh"
MSTACK="dev/check-repo.sh dev/test-marketplace.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh"
FRAMEWORK="dev/check-repo.sh apps/pstack-out-of-tree/tests/test-framework.sh"

changed "one bot: its tests and those that check every bot, ubuntu only" "$BOT_A" "" \
  orca/automations/bot-a/scripts/run.py orca/automations/bot-a/README.md
changed "the shared bot test: itself, ubuntu only" "dev/check-repo.sh orca/automations/tests/test-owner-contact.sh" "" \
  orca/automations/tests/test-owner-contact.sh
LIB_A="dev/check-repo.sh orca/automations/bot-a/tests/test-bot-a.sh orca/lib/tests/test-lib.sh"
changed "a module a bot imports: that bot and orca/lib" "$LIB_A" "" orca/lib/mid.py
changed "a module a bot uses through another module: that bot and orca/lib" "$LIB_A" "" orca/lib/base.py
changed "a module a bot's shell script runs by path: that bot and orca/lib" "$LIB_A" "" orca/lib/shelled.py
changed "a file of a package: the bot that imports the package, and orca/lib" \
  "dev/check-repo.sh orca/automations/bot-b/tests/test-bot-b.sh orca/lib/tests/test-lib.sh" "" orca/lib/pkg/inner.py
changed "a module named only in comments, Markdown, and longer words: orca/lib" \
  "dev/check-repo.sh orca/lib/tests/test-lib.sh" "" orca/lib/lone.py
changed "orca/lib/tests/: itself" "dev/check-repo.sh orca/lib/tests/test-lib.sh" "" orca/lib/tests/test_lib.py
changed "a plugin: its tests and those that name it" \
  "dev/check-repo.sh orca/automations/tests/test-owner-contact.sh orca/plugins/panel/tests/test-panel.sh" "" orca/plugins/panel/panel.js
file orca/plugins/panel/src/tests/test-deep.sh '#!/usr/bin/env bash'
changed "an entry point deeper in a plugin: itself too" \
  "dev/check-repo.sh orca/automations/tests/test-owner-contact.sh orca/plugins/panel/src/tests/test-deep.sh orca/plugins/panel/tests/test-panel.sh" "" \
  orca/plugins/panel/src/tests/test-deep.sh
rm -r "$REPO/orca/plugins/panel/src"
changed "the orca/ README: dev/check-repo.sh" dev/check-repo.sh "" orca/README.md orca/README.ja.md
changed "a data file in orca/lib/: every orca/ test" "$ORCA" "" orca/lib/data.json
changed "a deleted module: every orca/ test and the two that check that files exist" "$ORCA_GONE" "" orca/lib/gone.py
changed "a deleted file of a package: every orca/ test and the two that check that files exist" "$ORCA_GONE" "" orca/lib/pkg/gone.py
changed "a renamed module: every orca/ test and the two that check that files exist" "$ORCA_GONE" "" orca/lib/gone.py orca/lib/lone.py
changed "a deleted file of a bot: as another file of that bot, and the two that check that files exist" \
  "dev/check-repo.sh dev/test-auto-merge.sh ${BOT_A#* } plugins/mstack/tests/test-add-formal-verification-oracle.sh" "" orca/automations/bot-a/scripts/gone.py
changed "a deleted bot: every orca/ test and the two that check that files exist" "$ORCA_GONE" "" orca/automations/bot-gone/scripts/run.py
changed "a file of no bot, module, or plugin: every orca/ test and, deleted, those two" "$ORCA_GONE" "" orca/automations/notes.txt

PANEL=orca/plugins/panel/
panel_reason() { echo "${1:-orca/lib/lone.py}" | "$REPO/dev/select-tests.sh" --changed --why | sed -n "s|^${PANEL}tests/test-panel.sh$(printf '\t')||p"; }
for code in 'import importlib' '__import__(name)' 'runpy.run_path(p)' 'pkgutil.iter_modules()' \
  'open(f"{name}.py")' 'open(name + ".py")' "open(name + '.py')" 'python3 "$1/$name.py"' 'python3 "$dir"/*.py' \
  'open("%s.py" % name)' 'cat lib/$name' 'cat "$ROOT/lib/"$name' 'cat lib/{a,b}' 'cat lib/*'; do
  file orca/plugins/panel/panel.js "$code"
  check "a file with $code uses every module" "${PANEL}panel.js computes a module name; changed orca/lib/lone.py" "$(panel_reason)"
done
for code in 'open("state.py")' 'open(name + ".pyc")' '# import importlib' 'cat lib/name'; do
  file orca/plugins/panel/panel.js "$code"
  check "a file with $code does not" "" "$(panel_reason)"
done
file orca/plugins/panel/panel.js 'read("automations/bot-b/scripts/run.py")'
check "a file that names a bot uses that bot" "${PANEL}panel.js names bot-b; changed orca/automations/bot-b/scripts/run.py" \
  "$(panel_reason orca/automations/bot-b/scripts/run.py)"
check "and what that bot uses" "${PANEL}panel.js names bot-b; orca/automations/bot-b/scripts/run.py names pkg; changed orca/lib/pkg/inner.py" \
  "$(panel_reason orca/lib/pkg/inner.py)"
check "and no other bot" "" "$(panel_reason orca/automations/bot-a/scripts/run.py)"
git -C "$REPO" checkout -q orca/plugins/panel/panel.js

mkdir "$SANDBOX/no-awk"
printf '#!/bin/sh\nexit 1\n' > "$SANDBOX/no-awk/awk"
chmod +x "$SANDBOX/no-awk/awk"
rc=0; echo orca/lib/lone.py | PATH="$SANDBOX/no-awk:$PATH" "$REPO/dev/select-tests.sh" --changed --why > "$SANDBOX/out" || rc=$?
check "a failing awk fails the run and picks nothing" "1 " "$rc $(cat "$SANDBOX/out")"
changed "a shell script in a bot: ubuntu only" "$BOT_A" "" orca/automations/bot-a/install.sh
changed "plugins/mstack code: its tests and the marketplace test, ubuntu and Bash 3.2" "$MSTACK" "$MSTACK" \
  plugins/mstack/skills/capture/scripts/capture.mjs
changed "plugins/mstack Markdown: its tests and the marketplace test, ubuntu only" "$MSTACK" "" \
  plugins/mstack/skills/capture/SKILL.md
changed "the framework: its tests, ubuntu and Bash 3.2" "$FRAMEWORK" "$FRAMEWORK" \
  apps/pstack-out-of-tree/scripts/install.sh
changed "framework Markdown: its tests, ubuntu only" "$FRAMEWORK" "" apps/pstack-out-of-tree/playbooks/wrapper-pr.md
changed "review-desk: dev/check-repo.sh, ubuntu only" dev/check-repo.sh "" \
  apps/vscode-extension-review-desk/src/extension.ts
# The relay's tests and dev/check-repo.sh cost more than one shard's budget.
UBUNTU_SHARDS=2
changed "the relay: its tests, ubuntu only" "dev/check-repo.sh apps/bot-network/tests/test-bot-network.sh" "" \
  apps/bot-network/src/index.ts
changed "the relay's shell script: its tests, and only dev/check-repo.sh under Bash 3.2" \
  "dev/check-repo.sh apps/bot-network/tests/test-bot-network.sh" dev/check-repo.sh apps/bot-network/tests/test-bot-network.sh
unset UBUNTU_SHARDS
changed "orca/ and plugins/mstack together: both sets, and Bash 3.2 without orca/'s" \
  "dev/check-repo.sh dev/test-marketplace.sh orca/automations/bot-a/tests/test-bot-a.sh orca/automations/tests/test-owner-contact.sh orca/lib/tests/test-lib.sh plugins/mstack/tests/test-add-formal-verification-oracle.sh plugins/mstack/tests/test-mstack.sh" \
  "$MSTACK" orca/automations/bot-a/README.md plugins/mstack/y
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
UBUNTU_SHARDS=4 BASH32_SHARDS=3
for path in dev/new-automation.sh dev/automation-template/README.md; do
  changed "$path: dev/test-check-repo.sh, which creates automations with it, under Bash 3.2 too" \
    "dev/check-repo.sh dev/test-check-repo.sh" "dev/check-repo.sh dev/test-check-repo.sh" "$path"
done
unset UBUNTU_SHARDS BASH32_SHARDS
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
UBUNTU_SHARDS=7 BASH32_SHARDS=3 MACOS_SHARDS=2
for path in dev/run-all.sh .github/workflows/check.yml apps/other/a newfolder/a; do
  changed "$path: everything, and Bash 3.2 without orca/'s and the relay's tests" "$ALL" "$BASH32_ALL" orca/lib/lone.py "$path"
done

for event in push schedule workflow_dispatch; do
  check "a $event run: everything, and macOS without orca/'s tests" "$(outputs "$ALL" "" "$MAC_ALL")" "$("$REPO/dev/select-tests.sh" --event "$event")"
done
check "a pull request with no parent to diff: everything, and Bash 3.2 without orca/'s and the relay's tests" "$(outputs "$ALL" "$BASH32_ALL")" \
  "$("$REPO/dev/select-tests.sh" --event pull_request 2> /dev/null)"
unset UBUNTU_SHARDS BASH32_SHARDS MACOS_SHARDS
changed "no change: dev/check-repo.sh, ubuntu only" dev/check-repo.sh ""

# --ubuntu-shard <k>: what the k-th ubuntu job runs.
shard_of() { printf '%s\n' "$2" | "$REPO/dev/select-tests.sh" --changed --ubuntu-shard "$1"; }
# The first shard holds the relay's tests, which cost the most. It and the last
# one hold no test that runs shellcheck.
for k in 1 7; do
  check "everything, ubuntu job $k of the 7 shards: its shard, without shellcheck" \
    "$(printf 'shard=%s\ntests=%s\nneeds_shellcheck=no' "$k/7" "$ALL")" "$(shard_of "$k" newfolder/a)"
done
for k in 2 3 4 5 6; do
  check "everything, ubuntu job $k of the 7 shards: its shard, with shellcheck for dev/check-repo.sh or its part of dev/test-check-repo.sh" \
    "$(printf 'shard=%s\ntests=%s\nneeds_shellcheck=yes' "$k/7" "$ALL")" "$(shard_of "$k" newfolder/a)"
done
check "everything, ubuntu job 8: nothing to run" "$(printf 'shard=\ntests=%s\nneeds_shellcheck=no' "$ALL")" "$(shard_of 8 newfolder/a)"
check "one bot, ubuntu job 1: the one shard, with shellcheck for dev/check-repo.sh" \
  "$(printf 'shard=1/1\ntests=%s\nneeds_shellcheck=yes' "$BOT_A")" "$(shard_of 1 orca/automations/bot-a/README.md)"
check "one bot, ubuntu job 2: nothing to run" "$(printf 'shard=\ntests=%s\nneeds_shellcheck=no' "$BOT_A")" "$(shard_of 2 orca/automations/bot-a/README.md)"
rc=0; shard_of 0 README.md > /dev/null 2>&1 || rc=$?
check "--ubuntu-shard 0 is a usage error" 2 "$rc"

T=$'\t'
check "--why names the chain of files from the entry point's component to the change" \
  "dev/check-repo.sh${T}it always runs
orca/automations/bot-a/tests/test-bot-a.sh${T}orca/automations/bot-a/scripts/run.py names mid; orca/lib/mid.py names base; changed orca/lib/base.py
orca/lib/tests/test-lib.sh${T}changed orca/lib/base.py" \
  "$(echo orca/lib/base.py | "$REPO/dev/select-tests.sh" --changed --why)"
check "--why gives every entry point of a full run a reason" "$(tr ' ' '\n' <<<"$ALL" | sed '1d')" \
  "$("$REPO/dev/select-tests.sh" --event push --why | sed -n "s/${T}a push run takes every entry point\$//p")"
rc=0; "$REPO/dev/select-tests.sh" --changed --why --ubuntu-shard 1 < /dev/null > /dev/null 2>&1 || rc=$?
check "--why with --ubuntu-shard is a usage error" 2 "$rc"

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
  "$(outputs "dev/check-repo.sh orca/automations/bot-b/tests/test-bot-b.sh orca/automations/tests/test-owner-contact.sh orca/lib/tests/test-lib.sh" "")" \
  "$("$REPO/dev/select-tests.sh" --event pull_request)"
git -C "$REPO" switch -q -c rename
git -C "$REPO" mv orca/lib/lone.py orca/lib/moved.py
git -C "$REPO" commit -qm "rename lone"
git -C "$REPO" switch -q main
git -C "$REPO" merge -q --no-ff -m merge rename
check "a pull request run reads the old name of a rename too" "$(outputs "$ORCA_GONE" "")" \
  "$("$REPO/dev/select-tests.sh" --event pull_request)"

# --branch: what the branch, the index, and the work tree change since the
# branch left origin/main.
branch() { "$REPO/dev/select-tests.sh" --branch; }
UBUNTU_SHARDS=7 BASH32_SHARDS=3
check "--branch without origin/main: everything" "$(outputs "$ALL" "$BASH32_ALL")" "$(branch 2> "$SANDBOX/err")"
check "--branch without origin/main says why" yes "$(grep -q "no commit shared with origin/main" "$SANDBOX/err" && echo yes || echo no)"
unset UBUNTU_SHARDS BASH32_SHARDS
git -C "$REPO" switch -q -c work
echo change >> "$REPO/plugins/mstack/tests/test-mstack.sh"
git -C "$REPO" commit -qam "change main again"
git -C "$REPO" update-ref refs/remotes/origin/main HEAD
git -C "$REPO" reset -q --hard main
echo x > "$REPO/ignored.txt"
check "--branch with no change, behind origin/main: dev/check-repo.sh" "$(outputs dev/check-repo.sh "")" "$(branch)"
echo "# more" >> "$REPO/orca/lib/base.py"
check "--branch reads an uncommitted change" "$(outputs "$LIB_A" "")" "$(branch)"
git -C "$REPO" add -A
check "--branch reads a staged change" "$(outputs "$LIB_A" "")" "$(branch)"
git -C "$REPO" commit -qm "change base"
check "--branch reads a committed change" "$(outputs "$LIB_A" "")" "$(branch)"
git -C "$REPO" reset -q --hard main
file orca/automations/bot-a/scripts/new.py "X = 4"
check "--branch reads an untracked file" "$(outputs "$BOT_A" "")" "$(branch)"
rm "$REPO/orca/automations/bot-a/scripts/new.py"
git -C "$REPO" mv orca/lib/base.py orca/lib/ground.py
check "--branch reads the old name of a rename" "$(outputs "$ORCA_GONE" "")" "$(branch)"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-select-tests: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-select-tests: all passed."
