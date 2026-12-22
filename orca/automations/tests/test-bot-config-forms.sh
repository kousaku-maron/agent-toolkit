#!/usr/bin/env bash
set -euo pipefail

# Checks that Bot Config (orca/plugins/bot-config/) shows and edits the config of every automation here.
# It lives here because a pull request that adds an automation or a config key runs these tests, not
# those of orca/lib/ or the plugin (dev/select-tests.sh).
#
#   ./orca/automations/tests/test-bot-config-forms.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset ORCA_BOTS_ROOT ORCA_CLI_COMMAND

python3 "$SCRIPT_DIR/test_bot_config_forms.py"
node --test "$SCRIPT_DIR/bot-config-cards.test.js"
