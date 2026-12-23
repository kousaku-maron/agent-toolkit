#!/usr/bin/env bash
set -euo pipefail

# Sandbox regression test for which pstack-claude check-playbooks.mjs
# `scripts/install.sh --check-only` runs: the installed version first, the
# numerically newest cache/ version next, a marketplaces/ clone after that,
# then Codex's plugin cache, OpenCode's package cache, and the copy
# open-pstack stages under the XDG data directory last. Runs
# under mktemp -d with an isolated HOME, so it never touches the developer's
# real configuration.
#
#   ./overlays/pstack-out-of-tree/tests/test-install-checker.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
INSTALL="$REPO_ROOT/scripts/install.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
unset CLAUDE_CONFIG_DIR XDG_CONFIG_HOME XDG_CACHE_HOME XDG_DATA_HOME CODEX_HOME
PLUGINS="$HOME/.claude/plugins"
REL="skills/poteto-mode/scripts/check-playbooks.mjs"

FAILURES=0
CASE=0

# fake_plugin <plugin dir>: a checker that only reports which copy ran.
fake_plugin() {
  mkdir -p "$1/$(dirname "$REL")"
  printf 'console.log("ran checker in %s");\n' "$1" > "$1/$REL"
}

installed_json() {
  printf '{"version":2,"plugins":{"pstack@pstack-claude":[{"scope":"user","installPath":"%s","version":"%s"}]}}\n' "$1" "${1##*/}" > "$PLUGINS/installed_plugins.json"
}

run_install() {
  CASE=$((CASE + 1))
  INSTALL_OUT="$SANDBOX/out$CASE.txt"
  INSTALL_ERR="$SANDBOX/out$CASE.err.txt"
  INSTALL_RC=0
  "$INSTALL" "$@" >"$INSTALL_OUT" 2>"$INSTALL_ERR" || INSTALL_RC=$?
}

check() {
  local desc="$1"
  shift
  if "$@"; then
    echo "ok   - $desc"
  else
    echo "FAIL - $desc (install.sh exited $INSTALL_RC)"
    FAILURES=$((FAILURES + 1))
  fi
}

# expect <description> <plugin dir that must run>
expect() {
  run_install --check-only
  check "$1" grep -qx "ran checker in $2" "$INSTALL_OUT"
  check "$1: exits 0" test "$INSTALL_RC" -eq 0
}

CACHE="$PLUGINS/cache/pstack-claude/pstack"
MARKET="$PLUGINS/marketplaces/pstack-claude/plugins/pstack"
OPEN_PSTACK="$HOME/.local/share/open-pstack/pstack"
CODEX="$HOME/.codex/plugins/cache/pstack-claude/pstack"
# OpenCode installs each version under a new timestamp into a folder named
# pstack, so only its package.json tells the versions apart.
OPENCODE="$HOME/.cache/opencode/npm/git-pstack-claude-0123abcd"

# opencode_plugin <timestamp> <version>
opencode_plugin() {
  local dir="$OPENCODE/$1/node_modules/pstack/plugins/pstack"
  fake_plugin "$dir"
  printf '{\n  "name": "pstack",\n  "version": "%s",\n  "private": true\n}\n' "$2" > "$dir/package.json"
}

WRAPPER="$SANDBOX/wrapper"
mkdir -p "$WRAPPER"
echo "target_repo=app" > "$WRAPPER/.pstack-wrapper"

run_install --check-only
check "with no copy anywhere, --check-only exits 1" test "$INSTALL_RC" -eq 1
check "with no copy anywhere, --check-only names the missing checker on stderr" grep -q "check-playbooks.mjs was not found" "$INSTALL_ERR"
check "with no copy anywhere, --check-only names npx open-pstack on stderr" grep -q "npx open-pstack" "$INSTALL_ERR"

run_install --wrapper "$WRAPPER" --check-only
check "with no copy anywhere, --wrapper --check-only exits 1" test "$INSTALL_RC" -eq 1

run_install
check "with no copy anywhere, a plain install exits 0" test "$INSTALL_RC" -eq 0
check "with no copy anywhere, a plain install names npx open-pstack on stdout" grep -q "npx open-pstack" "$INSTALL_OUT"
check "with no copy anywhere, a plain install writes nothing to stderr" test ! -s "$INSTALL_ERR"

fake_plugin "$SANDBOX/xdg-data/open-pstack/pstack"
XDG_DATA_HOME="$SANDBOX/xdg-data" expect "open-pstack's copy under XDG_DATA_HOME is used without ~/.claude/plugins" "$SANDBOX/xdg-data/open-pstack/pstack"

fake_plugin "$OPEN_PSTACK"
expect "open-pstack's copy under ~/.local/share is used without ~/.claude/plugins" "$OPEN_PSTACK"

opencode_plugin 1797136776033 0.9.99
expect "OpenCode's package cache beats open-pstack's copy" "$OPENCODE/1797136776033/node_modules/pstack/plugins/pstack"

opencode_plugin 1797136779999 0.9.146
opencode_plugin 1797136780000 0.9.120
expect "OpenCode's newest version comes from package.json, not the timestamp" "$OPENCODE/1797136779999/node_modules/pstack/plugins/pstack"

fake_plugin "$SANDBOX/xdg-cache/opencode/npm/git-pstack-claude-0123abcd/1/node_modules/pstack/plugins/pstack"
XDG_CACHE_HOME="$SANDBOX/xdg-cache" expect "OpenCode's cache under XDG_CACHE_HOME is used" "$SANDBOX/xdg-cache/opencode/npm/git-pstack-claude-0123abcd/1/node_modules/pstack/plugins/pstack"

fake_plugin "$CODEX/0.9.99"
fake_plugin "$CODEX/0.9.146"
expect "Codex's plugin cache beats OpenCode's, newest version by number" "$CODEX/0.9.146"

fake_plugin "$SANDBOX/codex-home/plugins/cache/pstack-claude/pstack/0.9.1"
CODEX_HOME="$SANDBOX/codex-home" expect "Codex's cache under CODEX_HOME is used" "$SANDBOX/codex-home/plugins/cache/pstack-claude/pstack/0.9.1"

fake_plugin "$MARKET"
expect "a marketplaces/ clone beats Codex's cache" "$MARKET"

fake_plugin "$CACHE/0.9.99"
fake_plugin "$CACHE/0.9.146"
expect "cache/ beats the marketplaces/ clone, newest version by number" "$CACHE/0.9.146"

rm -rf "$PLUGINS/marketplaces"
expect "cache/ alone picks 0.9.146 over 0.9.99" "$CACHE/0.9.146"

fake_plugin "$MARKET"
installed_json "$CACHE/0.9.99"
expect "the installPath in installed_plugins.json wins" "$CACHE/0.9.99"

installed_json "$CACHE/0.9.7"
expect "an installPath without a checker falls back to the newest cache/" "$CACHE/0.9.146"

run_install --wrapper "$WRAPPER" --check-only
check "a freshly cloned wrapper with no playbook links: --check-only exits 1" test "$INSTALL_RC" -eq 1
check "a freshly cloned wrapper with no playbook links: --check-only names install.sh --wrapper on stderr" grep -q "install.sh --wrapper $WRAPPER" "$INSTALL_ERR"

mkdir -p "$WRAPPER/.agents/playbooks"
run_install --wrapper "$WRAPPER" --check-only
check "a wrapper with an empty playbooks folder: --check-only exits 1" test "$INSTALL_RC" -eq 1

run_install --wrapper "$WRAPPER"
check "a wrapper install links the playbooks and exits 0" test "$INSTALL_RC" -eq 0
run_install --wrapper "$WRAPPER" --check-only
check "a wrapper with playbooks: --check-only runs the checker" grep -qx "ran checker in $CACHE/0.9.146" "$INSTALL_OUT"
check "a wrapper with playbooks: --check-only exits 0" test "$INSTALL_RC" -eq 0

if [[ "$FAILURES" -gt 0 ]]; then
  for f in "$SANDBOX"/out*.txt; do echo "--- ${f##*/}"; cat "$f"; done
  echo "test-install-checker: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-install-checker: all cases passed."
