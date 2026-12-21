#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
# shellcheck source=../../../../dev/lib/system-bash.sh
. "$SCRIPT_DIR/../../../../dev/lib/system-bash.sh"

PLUGIN_DIR="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
node --test "$PLUGIN_DIR/src/core.test.ts" "$PLUGIN_DIR/src/panel-state.test.js"
