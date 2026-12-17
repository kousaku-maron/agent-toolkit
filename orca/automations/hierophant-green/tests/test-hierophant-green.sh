#!/usr/bin/env bash
set -euo pipefail

# Tests what orca/automations/hierophant-green promises, against a fake Slack
# adapter (tests/fake_slack.py) and an in-memory Codex app-server, never the
# real Slack.
#
#   ./orca/automations/hierophant-green/tests/test-hierophant-green.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset CODEX_HOME CODEX_BIN

cd "$SCRIPT_DIR/.."
python3 "$SCRIPT_DIR/../../../../dev/lib/unittest_parallel.py" tests
