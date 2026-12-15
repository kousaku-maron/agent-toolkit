#!/usr/bin/env bash
set -uo pipefail

# The --precheck command of the Orca Automation. Exit 0 wakes the agent, any
# other exit skips this run.
#
#   automation-precheck.sh [<bot home>]   (default: the current directory)

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
exec python3 "$SCRIPT_DIR/precheck.py" --home "${1:-$PWD}"
