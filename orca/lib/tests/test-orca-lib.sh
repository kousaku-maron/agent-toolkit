#!/usr/bin/env bash
set -euo pipefail

# Tests the shared modules in orca/lib that bots import (notion_codex, worker_model, yaml_subset, bot_config_api, pr_artifact, verification_artifacts, verification_text, pr_stack, worker_runs, closing_refs),
# against in-memory stand-ins, never the real Codex, Notion, or Orca CLI.
#
#   ./orca/lib/tests/test-orca-lib.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
export TMPDIR="$SANDBOX"
export PYTHONDONTWRITEBYTECODE=1
unset CODEX_HOME CODEX_BIN ORCA_BOTS_ROOT ORCA_CLI_COMMAND

cd "$SCRIPT_DIR/.."
python3 "$SCRIPT_DIR/../../../dev/lib/unittest_parallel.py" tests
