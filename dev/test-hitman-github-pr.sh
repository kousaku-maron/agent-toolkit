#!/usr/bin/env bash
set -euo pipefail

# Tests what orca-bots/automations/hitman-github-pr promises, against a fake gh
# (tests/fake_gh.py), never the real GitHub: which changes on your PRs become
# events, the baseline, closed PRs, its stops and exit codes, the busy rules,
# state.py's worker slots, the Automation precheck wrapper, and install.sh.
#
#   ./dev/test-hitman-github-pr.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset GH_TOKEN GITHUB_TOKEN GH_HOST

cd "$ROOT/orca-bots/automations/hitman-github-pr"
python3 -m unittest discover -s tests
