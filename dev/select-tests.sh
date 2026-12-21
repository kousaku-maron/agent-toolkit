#!/usr/bin/env bash
set -euo pipefail

# Decides what the test jobs in .github/workflows/check.yml run, and prints
# it as GitHub step outputs: the entry points each kind of job runs, and the
# shards its jobs split them into, as run-all.sh --shard takes them:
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
#
# With --ubuntu-shard <k> after either, it prints what the k-th of the
# UBUNTU_MAX ubuntu jobs runs, so those jobs start without waiting for a
# select job:
#
#   shard=<k>/<n>, or nothing when the selection needs fewer than k shards
#   tests=<the ubuntu entry points>
#   needs_shellcheck=<yes when the shard runs a test that runs shellcheck, else no>
#
# A pull_request run checks out the merge commit, so HEAD^1..HEAD is what the
# pull request changes, and --changed reads a pull request's paths too. Any
# other event, such as a push to main or the daily schedule, runs every entry
# point on ubuntu and on macOS, and a pull request whose diff cannot be read
# runs every entry point on ubuntu and in the Bash 3.2 jobs.
#
# A pull request runs dev/check-repo.sh and the tests of the components its
# files belong to (scope_of), and never runs macOS. When a file needs a check
# under the Bash 3.2 that macOS ships, the Bash 3.2 jobs run the same tests
# in a bash:3.2 container on ubuntu: for a shell script outside orca/, a file
# of a component users run on macOS, or a file scope_of does not place.
# Neither macOS nor the Bash 3.2 jobs run the tests under orca/, whose bots
# run only on Linux.
#
# Each kind of job gets one shard per BUDGET of cost (run-all.sh --cost), at
# most MAX shards and no more than the parts to run: a shard of
# ubuntu-latest's four CPUs takes about 15s for its budget. An account runs
# at most five macOS jobs at once, and with four shards macOS jobs waited for
# a runner until their 15-minute limit, so macOS gets two.
UBUNTU_BUDGET=60 UBUNTU_MAX=10
MACOS_BUDGET=60 MACOS_MAX=2
BASH32_BUDGET=60 BASH32_MAX=3

# scope_of <path>: prints "linux", or "bash32" for a change the Bash 3.2 jobs
# check too, then the prefixes of the entry points it runs, or "all" for a file
# this table does not place. dev/check-repo.sh always runs.
scope_of() {
  case "$1" in
    # The bots import orca/lib.
    orca/lib/*) echo linux orca/lib/tests/ orca/automations/ ;;
    # orca/automations/tests/ checks every bot's automation.json and skill.
    orca/automations/*/*) echo linux "orca/automations/$(echo "$1" | cut -d/ -f3)/tests/" orca/automations/tests/ ;;
    orca/*) echo linux orca/ ;;
    # A project skill named <bot>-<what> models that bot, and its tests read it.
    # The add-formal-verification-oracle test checks the skill files it cites.
    .agents/skills/* | .claude/skills/*)
      echo linux plugins/mstack/tests/test-add-formal-verification-oracle.sh \
        "$(bot_tests_of_skill "$(echo "$1" | cut -d/ -f3)")"
      ;;
    overlays/pstack-out-of-tree/*.md) echo linux overlays/pstack-out-of-tree/tests/ ;;
    overlays/pstack-out-of-tree/*) echo bash32 overlays/pstack-out-of-tree/tests/ ;;
    # dev/test-marketplace.sh checks how every plugin and skill is listed.
    plugins/mstack/*.md) echo linux plugins/mstack/tests/ dev/test-marketplace.sh ;;
    plugins/mstack/*) echo bash32 plugins/mstack/tests/ dev/test-marketplace.sh ;;
    plugins/README.md | plugins/README.ja.md | .claude-plugin/marketplace.json) echo linux dev/test-marketplace.sh ;;
    # .github/workflows/orca-build.yml builds and tests it.
    vscode-extensions/orca-build/*) echo linux ;;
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
  echo "usage: $0 (--event <event> | --changed) [--ubuntu-shard <k>]" >&2
  exit 2
}

ubuntu_shard=""
if [[ $# -ge 2 && "${*: -2:1}" == --ubuntu-shard ]]; then
  ubuntu_shard="${*: -1}"
  [[ "$ubuntu_shard" =~ ^[1-9][0-9]*$ ]] || usage
  set -- "${@:1:$(($# - 2))}"
fi

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
. dev/lib/repo-files.sh

# macos: every entry point but orca/'s runs on macOS. bash32: the selection
# runs in the Bash 3.2 jobs too.
changed="" prefixes="" macos="" bash32=""
case "${1:-}" in
  --event)
    [[ $# -eq 2 ]] || usage
    if [[ "$2" != pull_request ]]; then
      prefixes=all macos=1
    elif ! changed=$(git -c core.quotePath=false diff --name-only HEAD^1 HEAD); then
      prefixes=all bash32=1
    fi
    ;;
  --changed)
    [[ $# -eq 1 ]] || usage
    changed=$(cat)
    ;;
  *) usage ;;
esac

while IFS= read -r path; do
  [[ -n "$path" ]] || continue
  scope="$(scope_of "$path") "
  prefixes="$prefixes ${scope#* }"
  if [[ "$scope" == bash32* ]]; then bash32=1; fi
  if [[ "$path" != orca/* ]] && is_shell_file "$path"; then bash32=1; fi
done <<EOF
$changed
EOF

tests="" unix_tests=""
while IFS= read -r t; do
  keep=""
  if [[ "$t" == dev/check-repo.sh || " $prefixes " == *" all "* ]]; then keep=1; fi
  for p in $prefixes; do
    if [[ "$t" == "$p"* ]]; then keep=1; fi
  done
  [[ -n "$keep" ]] || continue
  tests="${tests:+$tests }$t"
  if [[ "$t" != orca/* ]]; then unix_tests="${unix_tests:+$unix_tests }$t"; fi
done <<EOF
$(./dev/run-all.sh --list)
EOF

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
[[ -z "$macos" ]] || mac_tests="$unix_tests"
[[ -z "$bash32" ]] || bash32_tests="$unix_tests"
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
  # Only these two run shellcheck.
  # shellcheck disable=SC2086 # entry points hold no spaces
  if [[ -n "$shard" ]] && grep -qE '^dev/(test-)?check-repo\.sh ' <<<"$(./dev/run-all.sh --plan "$shard" $tests)"; then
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
