#!/usr/bin/env bash
set -euo pipefail

# Tests that moody-blues waits for the real crazy-diamond on one bot. It lives
# here because it runs both automations, and a change to either runs these tests.
#
#   ./orca/automations/tests/test-stack-order-of-both-bots.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset GH_TOKEN GITHUB_TOKEN GH_HOST

python3 "$SCRIPT_DIR/test_stack_order_of_both_bots.py"
