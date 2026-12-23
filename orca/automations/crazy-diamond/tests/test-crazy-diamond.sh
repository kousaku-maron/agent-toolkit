#!/usr/bin/env bash
set -euo pipefail

# Tests what orca/automations/crazy-diamond promises, against a fake gh and a
# fake orca (tests/fake_gh.py, tests/fake_orca.py), never the real ones: which changes on your PRs become
# events, the baseline, closed PRs, its stops and exit codes, the busy rules,
# state.py's worker slots, what a declined finding needs, the Automation precheck wrapper, and install.sh.
#
#   ./orca/automations/crazy-diamond/tests/test-crazy-diamond.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset GH_TOKEN GITHUB_TOKEN GH_HOST

cd "$SCRIPT_DIR/.."
python3 "$SCRIPT_DIR/../../../../dev/lib/unittest_parallel.py" tests
