#!/usr/bin/env bash
set -euo pipefail

# Tests what orca-bots/automations/harvest promises, against a fake gh
# (tests/fake_gh.py), a fake tracker adapter (tests/fake_tracker.py), and an
# in-memory Codex app-server, never the real GitHub or Notion: PR and ticket
# states, the URL link routes and their order, owner, AI, and URL links, each
# drift kind, the baseline, --dry-run, the busy rules, exit codes 10 to 15,
# state.py, ledger.py, the Notion adapter, the Automation precheck wrapper,
# and install.sh.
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
