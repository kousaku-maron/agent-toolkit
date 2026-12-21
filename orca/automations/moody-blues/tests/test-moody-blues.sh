#!/usr/bin/env bash
set -euo pipefail

# Tests what orca/automations/moody-blues promises, against a fake gh
# (tests/fake_gh.py), never the real GitHub: config parsing, glob matching,
# CI green filtering, paginated files lookup, immutable artifact storage,
# noise prevention, exit codes, and the Automation precheck wrapper.
#
#   ./orca/automations/moody-blues/tests/test-moody-blues.sh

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
