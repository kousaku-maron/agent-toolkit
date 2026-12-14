#!/usr/bin/env bash
set -euo pipefail

# Tests the shared modules in orca-bots/lib that bots import (notion_codex, yaml_subset),
# against in-memory stand-ins, never the real Codex or Notion.
#
#   ./dev/test-orca-bots-lib.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset CODEX_HOME CODEX_BIN

cd "$ROOT/orca-bots/lib"
python3 -m unittest discover -s tests
