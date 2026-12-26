#!/usr/bin/env bash
set -euo pipefail

# Decides which entry points a change needs, for the test jobs in
# .github/workflows/check.yml and for run-all.sh --changed. It prints GitHub
# step outputs: the entry points each kind of job runs, and the shards its jobs
# split them into, as run-all.sh --shard takes them:
#
#   ubuntu_tests=<entry points>
#   ubuntu_shards=["1/<n>",...]
#   macos_tests=<entry points, or nothing when macOS does not run>
#   macos_shards=["1/<n>",...], or [] when macOS does not run
#   bash32_tests=<entry points, or nothing when the Bash 3.2 jobs do not run>
#   bash32_shards=["1/<n>",...], or [] when the Bash 3.2 jobs do not run
#
#   ./dev/select-tests.sh --event <event>  # CI: pull_request reads the diff
#   ./dev/select-tests.sh --changed        # reads changed paths on stdin
#   ./dev/select-tests.sh --branch         # local: this branch against origin/main
#
# --branch reads what the branch changes since it left origin/main, with
# uncommitted and untracked files. It does not fetch. Without a commit shared
# with origin/main it picks every entry point.
#
# With --why after any of these, it prints one "<entry point><TAB><reason>"
# line for each entry point ubuntu runs.
#
# With --ubuntu-shard <k> after any of these, it prints what the k-th of the
# UBUNTU_MAX ubuntu jobs runs, so those jobs start without waiting for a
# select job:
#
#   shard=<k>/<n>, or nothing when the selection needs fewer than k shards
#   tests=<the ubuntu entry points>
#   needs_shellcheck=<yes when the shard runs a test that runs shellcheck, else no>
#
# A pull_request run checks out the merge commit, so HEAD^1..HEAD is what the
# pull request changes, and --changed reads a pull request's paths too. Any
# other event runs every entry point on ubuntu and on macOS, and a pull request
# whose diff cannot be read runs every entry point on ubuntu and in the Bash 3.2
# jobs.
#
# A pull request runs dev/check-repo.sh and the tests of the components its
# files belong to (scope_of, and dev/lib/orca-users.awk for a file under
# orca/), and never runs macOS. When a file needs a check under the Bash 3.2
# that macOS ships, the Bash 3.2 jobs run the same tests in a bash:3.2
# container on ubuntu: for a shell script outside orca/, a file of a component
# users run on macOS, or a file scope_of does not place.
# Neither macOS nor the Bash 3.2 jobs run the tests under orca/, whose bots
# run only on Linux. The Bash 3.2 jobs skip those of apps/bot-network/ too:
# they start workerd, which has no build for the container's musl libc.
#
# Each kind of job gets one shard per BUDGET of cost (run-all.sh --cost), at
# most MAX shards and no more than the parts to run: a shard of
# ubuntu-latest's four CPUs takes about 15s for its budget. An account runs
# at most five macOS jobs at once, and with four shards macOS jobs waited for
# a runner until their 15-minute limit, so macOS gets two.
UBUNTU_BUDGET=60 UBUNTU_MAX=10
MACOS_BUDGET=60 MACOS_MAX=2
BASH32_BUDGET=60 BASH32_MAX=3

# scope_of <path>, for a path outside orca/: prints "linux", or "bash32" for a
# change the Bash 3.2 jobs check too, then the prefixes of the entry points it
# runs, or "all" for a file this table does not place. dev/check-repo.sh always
# runs.
scope_of() {
  case "$1" in
    # A project skill named <bot>-<what> models that bot, and its tests read it.
    # The add-formal-verification-oracle test checks the skill files it cites.
    .agents/skills/* | .claude/skills/*)
      echo linux plugins/mstack/tests/test-add-formal-verification-oracle.sh \
        "$(bot_tests_of_skill "$(echo "$1" | cut -d/ -f3)")"
      ;;
    apps/pstack-out-of-tree/*.md) echo linux apps/pstack-out-of-tree/tests/ ;;
    apps/pstack-out-of-tree/*) echo bash32 apps/pstack-out-of-tree/tests/ ;;
    # dev/test-marketplace.sh checks how every plugin and skill is listed.
    plugins/mstack/*.md) echo linux plugins/mstack/tests/ dev/test-marketplace.sh ;;
    plugins/mstack/*) echo bash32 plugins/mstack/tests/ dev/test-marketplace.sh ;;
    plugins/README.md | plugins/README.ja.md | .claude-plugin/marketplace.json) echo linux dev/test-marketplace.sh ;;
    # .github/workflows/review-desk.yml builds and tests it.
    apps/vscode-extension-review-desk/*) echo linux ;;
    apps/bot-network/*) echo linux apps/bot-network/tests/ ;;
    dev/new-automation.sh | dev/lib/automation-template.sh | dev/automation-template/*)
      echo bash32 orca/automations/tests/test-new-automation.sh dev/test-check-repo.sh
      ;;
    # dev/test-check-repo.sh appends to the allowlist.
    dev/japanese-allowlist.txt) echo linux dev/test-check-repo.sh ;;
    # Only dev/check-repo.sh reads these.
    *.md | .agents/capture/*) echo linux ;;
    *) echo bash32 all ;;
  esac
}

# bot_tests_of_skill <skill>: prints orca/automations/<bot>/tests/ for the bot
# whose name is <skill> or begins it before a "-", or nothing.
bot_tests_of_skill() {
  local dir bot
  for dir in orca/automations/*/tests; do
    bot="${dir#orca/automations/}"
    bot="${bot%/tests}"
    if [[ "$1" == "$bot" || "$1" == "$bot"-* ]]; then echo "$dir/"; fi
  done
}

usage() {
  echo "usage: $0 (--event <event> | --changed | --branch) [--ubuntu-shard <k> | --why]" >&2
  exit 2
}

ubuntu_shard="" why=""
if [[ $# -ge 2 && "${*: -2:1}" == --ubuntu-shard ]]; then
  ubuntu_shard="${*: -1}"
  [[ "$ubuntu_shard" =~ ^[1-9][0-9]*$ ]] || usage
  set -- "${@:1:$(($# - 2))}"
elif [[ $# -ge 2 && "${*: -1}" == --why ]]; then
  why=1
  set -- "${@:1:$(($# - 1))}"
fi

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
. dev/lib/repo-files.sh

# PICKS: one line "<prefix><TAB><reason>" per prefix of the entry points to
# run, where "all" is a prefix of every entry point.
PICKS=""

# pick <reason> <prefix>...: adds the prefixes PICKS does not have yet.
pick() {
  local reason="$1" prefix
  shift
  for prefix in "$@"; do
    [[ $'\n'"$PICKS" == *$'\n'"$prefix"$'\t'* ]] || PICKS="$PICKS$prefix"$'\t'"$reason"$'\n'
  done
}

# macos: every entry point but orca/'s runs on macOS. bash32: the selection
# runs in the Bash 3.2 jobs too, without the entry points they skip. The diffs take --no-renames to list both
# names of a rename.
changed="" macos="" bash32=""
case "${1:-}" in
  --event)
    [[ $# -eq 2 ]] || usage
    if [[ "$2" != pull_request ]]; then
      macos=1
      pick "a $2 run takes every entry point" all
    elif ! changed=$(git -c core.quotePath=false diff --name-only --no-renames HEAD^1 HEAD); then
      bash32=1
      pick "the pull request's diff cannot be read" all
    fi
    ;;
  --changed)
    [[ $# -eq 1 ]] || usage
    changed=$(cat)
    ;;
  --branch)
    [[ $# -eq 1 ]] || usage
    if base=$(git merge-base origin/main HEAD 2>/dev/null); then
      changed=$(
        set -e
        git -c core.quotePath=false diff --name-only --no-renames "$base"
        git -c core.quotePath=false ls-files --others --exclude-standard
      )
    else
      bash32=1
      echo "select-tests: no commit shared with origin/main, so every entry point runs. Run git fetch origin main." >&2
      pick "no commit shared with origin/main" all
    fi
    ;;
  *) usage ;;
esac

orca_changed=""
while IFS= read -r path; do
  [[ -n "$path" ]] || continue
  if [[ "$path" == orca/* ]]; then
    orca_changed="$orca_changed$path"$'\n'
    continue
  fi
  scope="$(scope_of "$path") "
  # shellcheck disable=SC2086 # prefixes hold no spaces
  pick "changed $path" ${scope#* }
  if [[ "$scope" == bash32* ]] || is_shell_file "$path"; then bash32=1; fi
done <<EOF
$changed
EOF

if [[ -n "$orca_changed" ]]; then
  orca_picks="$({ printf '%s\n' "$orca_changed"; repo_files; } | LC_ALL=C awk -f dev/lib/orca-users.awk)"
  while IFS=$'\t' read -r prefix reason; do
    [[ -z "$prefix" ]] || pick "$reason" "$prefix"
  done <<EOF
$orca_picks
EOF
fi

tests="" macos_all="" bash32_all="" reasons=""
while IFS= read -r t; do
  picked=""
  if [[ "$t" == dev/check-repo.sh ]]; then picked="it always runs"; fi
  while [[ -z "$picked" ]] && IFS=$'\t' read -r prefix reason; do
    if [[ -n "$prefix" ]] && [[ "$prefix" == all || "$t" == "$prefix"* ]]; then picked="$reason"; fi
  done <<<"$PICKS"
  [[ -n "$picked" ]] || continue
  reasons="$reasons$t"$'\t'"$picked"$'\n'
  tests="${tests:+$tests }$t"
  [[ "$t" != orca/* ]] || continue
  macos_all="${macos_all:+$macos_all }$t"
  [[ "$t" == apps/bot-network/* ]] || bash32_all="${bash32_all:+$bash32_all }$t"
done <<EOF
$(./dev/run-all.sh --list)
EOF

if [[ -n "$why" ]]; then
  printf '%s' "$reasons"
  exit 0
fi

# shards <budget> <max> [<entry point>...]: prints the JSON list of shards.
shards() {
  local budget="$1" max="$2" cost parts n k list=""
  shift 2
  if [[ $# -eq 0 ]]; then
    echo "[]"
    return
  fi
  cost="$(./dev/run-all.sh --cost "$@")" || return 1
  read -r cost parts <<<"$cost"
  n=$(((cost + budget - 1) / budget))
  if [[ "$n" -gt "$max" ]]; then n="$max"; fi
  if [[ "$n" -gt "$parts" ]]; then n="$parts"; fi
  if [[ "$n" -lt 1 ]]; then n=1; fi
  k=1
  while [[ "$k" -le "$n" ]]; do
    list="$list${list:+,}\"$k/$n\""
    k=$((k + 1))
  done
  echo "[$list]"
}

mac_tests="" bash32_tests=""
[[ -z "$macos" ]] || mac_tests="$macos_all"
[[ -z "$bash32" ]] || bash32_tests="$bash32_all"
# Each list is taken before it is printed, so a failed cost fails the run.
# shellcheck disable=SC2086 # entry points hold no spaces
ubuntu_shards="$(shards "$UBUNTU_BUDGET" "$UBUNTU_MAX" $tests)"
# shellcheck disable=SC2086 # entry points hold no spaces
macos_shards="$(shards "$MACOS_BUDGET" "$MACOS_MAX" $mac_tests)"
# shellcheck disable=SC2086 # entry points hold no spaces
bash32_shards="$(shards "$BASH32_BUDGET" "$BASH32_MAX" $bash32_tests)"
if [[ -n "$ubuntu_shard" ]]; then
  shard="$(grep -o "\"$ubuntu_shard/[0-9]*\"" <<<"$ubuntu_shards" | tr -d '"' || true)"
  needs_shellcheck=no
  # Only these three run shellcheck.
  # shellcheck disable=SC2086 # entry points hold no spaces
  if [[ -n "$shard" ]] && grep -qE '^(dev/(test-)?check-repo|orca/automations/tests/test-new-automation)\.sh ' <<<"$(./dev/run-all.sh --plan "$shard" $tests)"; then
    needs_shellcheck=yes
  fi
  echo "shard=$shard"
  echo "tests=$tests"
  echo "needs_shellcheck=$needs_shellcheck"
  exit 0
fi
echo "ubuntu_tests=$tests"
echo "ubuntu_shards=$ubuntu_shards"
echo "macos_tests=$mac_tests"
echo "macos_shards=$macos_shards"
echo "bash32_tests=$bash32_tests"
echo "bash32_shards=$bash32_shards"
