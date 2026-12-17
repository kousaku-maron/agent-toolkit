#!/usr/bin/env bash
set -euo pipefail

# Tests what orca/automations/harvest promises, against a fake gh
# (tests/fake_gh.py), a fake tracker adapter (tests/fake_tracker.py), and an
# in-memory Codex app-server, never the real GitHub or Notion.
#
#   ./orca/automations/harvest/tests/test-harvest.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset GH_TOKEN GITHUB_TOKEN GH_HOST CODEX_HOME CODEX_BIN

cd "$SCRIPT_DIR/.."
python3 "$SCRIPT_DIR/../../../../dev/lib/unittest_parallel.py" tests --first test_oracle
