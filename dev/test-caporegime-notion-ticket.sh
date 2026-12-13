#!/usr/bin/env bash
set -euo pipefail

# Tests what orca-bots/automations/caporegime-notion-ticket promises, against a
# fake Codex app-server (tests/fake_codex.py), never the real Codex or Notion:
# which tickets the precheck picks, its stops and exit codes, the busy rules,
# state.py, labeling with a fake Jev, the append guard, the Automation precheck wrapper, and install.sh.
#
#   ./dev/test-caporegime-notion-ticket.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset CODEX_HOME CODEX_BIN

cd "$ROOT/orca-bots/automations/caporegime-notion-ticket"
python3 -m unittest discover -s tests
