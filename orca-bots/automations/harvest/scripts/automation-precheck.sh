#!/usr/bin/env bash
set -uo pipefail

# The --precheck command of the Orca Automation. Exit 0 wakes the agent, any
# other exit skips this run. A stop wakes the agent, to tell the owner, on
# each run until state.py ack-stop marks it reported.
#
#   automation-precheck.sh [<bot home>]   (default: the current directory)

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
BOT_HOME="${1:-$PWD}"

python3 "$SCRIPT_DIR/precheck.py" --home "$BOT_HOME"
rc=$?
if [[ "$rc" -eq 0 ]]; then
  exit 0
fi
if [[ "$rc" -ge 10 ]]; then
  python3 "$SCRIPT_DIR/state.py" --home "$BOT_HOME" unreported-stop && exit 0
fi
exit 1
