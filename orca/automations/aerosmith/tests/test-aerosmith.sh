#!/usr/bin/env bash
set -euo pipefail

# Tests what orca/automations/aerosmith promises, against a
# fake Codex app-server (tests/fake_codex.py), never the real Codex or Notion:
# which tickets the precheck picks, its stops and exit codes, the busy rules,
# state.py, labeling with a fake Jev, the append guard, the Automation precheck wrapper, and install.sh.
#
#   ./orca/automations/aerosmith/tests/test-aerosmith.sh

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
