#!/usr/bin/env bash
set -euo pipefail
ROOT="${PSTACK_OUT_OF_TREE_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/pstack-out-of-tree}"
if [[ ! -x "$ROOT/scripts/guardrail-runner.sh" ]]; then
  echo "ERROR: pstack-out-of-tree not installed at $ROOT (run scripts/install.sh in pstack-out-of-tree)." >&2
  exit 2
fi
exec "$ROOT/scripts/guardrail-runner.sh" "$@"
