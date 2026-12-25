#!/usr/bin/env bash
set -euo pipefail

# Type checks and tests the relay and scripts/bots.ts against the bundle that
# `wrangler deploy` would upload, in a local Workers runtime. It needs no
# Cloudflare login and calls nothing outside this machine but the npm registry.
#
#   ./services/bot-network/tests/test-bot-network.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
SERVICE="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd -P)"
cd "$SERVICE"

if ! command -v node >/dev/null 2>&1 \
  || ! node -e 'const [major, minor] = process.versions.node.split(".").map(Number); process.exit(major > 22 || (major === 22 && minor >= 19) ? 0 : 1)'; then
  echo "test-bot-network: needs Node 22.19 or newer, found $(node --version 2>/dev/null || echo none)." >&2
  exit 1
fi

# Before HOME is isolated, so npm uses its real cache. npm writes the marker
# file at the end of an install, so an interrupted one is repeated.
MARKER=node_modules/.package-lock.json
if [[ ! -f "$MARKER" || package-lock.json -nt "$MARKER" ]]; then
  npm ci --ignore-scripts --workspaces=false --no-audit --no-fund
fi

SANDBOX="$(mktemp -d)"
TESTS_PID=""
cleanup() {
  # Miniflare stops its workerd when node gets the signal.
  if [[ -n "$TESTS_PID" ]]; then
    kill "$TESTS_PID" 2>/dev/null || true
    wait "$TESTS_PID" 2>/dev/null || true
  fi
  rm -rf "$SANDBOX"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export HOME="$SANDBOX/home"
export TMPDIR="$SANDBOX/tmp"
mkdir -p "$HOME" "$TMPDIR"
unset XDG_CONFIG_HOME
export WRANGLER_SEND_METRICS=false
# Without this, wrangler looks up its agent skills on GitHub.
export WRANGLER_NO_SKILLS_UPDATE_PROMPTS=true
export WRANGLER_HIDE_BANNER=true

npm run --silent typecheck

# Built once here. Each test file runs in a process of its own and would build it again.
if ! node node_modules/wrangler/bin/wrangler.js deploy --config wrangler.jsonc --dry-run --outdir "$SANDBOX/bundle" >"$SANDBOX/build.log" 2>&1; then
  cat "$SANDBOX/build.log" >&2
  exit 1
fi
export BOT_NETWORK_BUNDLE="$SANDBOX/bundle/index.js"

node --test --test-concurrency=1 --test-timeout=300000 --test-reporter=spec --disable-warning=ExperimentalWarning tests/*.test.ts &
TESTS_PID=$!
wait "$TESTS_PID"
