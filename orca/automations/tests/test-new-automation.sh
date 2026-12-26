#!/usr/bin/env bash
set -euo pipefail

# Tests dev/new-automation.sh in a copy of the repository: an Automation fresh
# from dev/automation-template/ passes its own tests, dev/check-repo.sh, and
# the tests that check every Automation (Bot Config, install.sh, and how it
# reaches its owner), so a template that falls behind fails here. A name that
# cannot be used, or a failure on the way, writes nothing. It lives here
# because a change to any Automation or to what they share runs this folder.
#
#   ./orca/automations/tests/test-new-automation.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
# A version manager's shellcheck shim finds the tool through the real HOME.
mkdir "$SANDBOX/bin"
printf '#!/bin/bash\nHOME=%q exec %q "$@"\n' "$HOME" "$(command -v shellcheck)" > "$SANDBOX/bin/shellcheck"
chmod +x "$SANDBOX/bin/shellcheck"
export PATH="$SANDBOX/bin:$PATH" HOME="$SANDBOX/home" TMPDIR="$SANDBOX" GIT_CONFIG_NOSYSTEM=1 PYTHONDONTWRITEBYTECODE=1
# CI=true makes check-repo fail on the text the template leaves to replace.
unset CI TEST_PART
mkdir -p "$HOME" "$SANDBOX/repo"
cd "$SCRIPT_DIR/../../.."
git ls-files --cached --others --exclude-standard | while IFS= read -r f; do
  [[ -e "$f" || -L "$f" ]] || continue
  mkdir -p "$SANDBOX/repo/$(dirname "$f")"
  cp -P "$f" "$SANDBOX/repo/$f"
done
cd "$SANDBOX/repo"
git init -q

FAILURES=0
ok() { echo "ok   - $1"; }
bad() {
  echo "FAIL - $1"
  FAILURES=$((FAILURES + 1))
}
# passes <what> <command>...
passes() {
  local what="$1"
  shift
  if "$@" > "$SANDBOX/out" 2>&1; then ok "$what"; else bad "$what"; cat "$SANDBOX/out"; fi
}
# listing: every file and folder, and what git sees as changed.
listing() {
  find . -name .git -prune -o -print | LC_ALL=C sort
  git status --porcelain
}
# refuses <what> <text> <command>...: it fails, prints <text>, and leaves no
# file, folder, or change.
refuses() {
  local what="$1" text="$2" before after
  shift 2
  before="$(listing)"
  if "$@" > "$SANDBOX/out" 2>&1; then bad "$what: it did not fail"; return; fi
  after="$(listing)"
  if [[ "$before" != "$after" ]]; then
    bad "$what: it left something behind: $(diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") || true)"
  elif ! grep -qF -- "$text" "$SANDBOX/out"; then
    bad "$what: it did not say '$text': $(cat "$SANDBOX/out")"
  else
    ok "$what"
  fi
}

NEW=dev/new-automation.sh
refuses "no name" "usage:" "$NEW"
refuses "two names" "usage:" "$NEW" night watch
refuses "a name with a capital" "Use lowercase letters" "$NEW" Made-By-This-Test
refuses "a name that leaves the folder" "Use lowercase letters" "$NEW" ../made-by-this-test
refuses "a name that is taken" "Choose another name" "$NEW" harvest
refuses "the name of the shared tests" "Choose another name" "$NEW" tests
refuses "a module of Python" "such as json-bot" "$NEW" json
refuses "a module of orca/lib" "such as yaml-subset-bot" "$NEW" yaml-subset
refuses "a word the shared code uses" "such as precheck-bot" "$NEW" precheck
# The third file cannot be written.
printf '#!/bin/bash\n[ "$(find orca/automations/.new-automation.* -type f | wc -l)" -lt 3 ] || { echo disk full >&2; exit 1; }\nexec %q "$@"\n' "$(command -v sed)" > "$SANDBOX/bin/sed"
chmod +x "$SANDBOX/bin/sed"
refuses "a failure on the way" "disk full" "$NEW" made-by-this-test
rm "$SANDBOX/bin/sed"

passes "it creates an Automation" "$NEW" made-by-this-test
passes "its own tests" orca/automations/made-by-this-test/tests/test-made-by-this-test.sh
passes "dev/check-repo.sh" dev/check-repo.sh
passes "Bot Config shows its settings, and they agree with its config parser" orca/automations/tests/test-bot-config-forms.sh
passes "it tells its owner things on Orca items" orca/automations/tests/test-owner-contact.sh
passes "install.sh registers it, disabled" python3 orca/lib/tests/test_install.py
refuses "dev/check-repo.sh in CI, while the template's text is left" "orca/automations/made-by-this-test/README.md:" env CI=true dev/check-repo.sh

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-new-automation: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-new-automation: all passed."
