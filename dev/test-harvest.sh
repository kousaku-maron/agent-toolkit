#!/usr/bin/env bash
set -euo pipefail

# Tests what orca-bots/automations/harvest promises, against a fake gh
# (tests/fake_gh.py), a fake tracker adapter (tests/fake_tracker.py), and an
# in-memory Codex app-server, never the real GitHub or Notion.
#
#   ./dev/test-harvest.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset GH_TOKEN GITHUB_TOKEN GH_HOST CODEX_HOME CODEX_BIN

cd "$ROOT/orca-bots/automations/harvest"
python3 -m unittest discover -s tests
