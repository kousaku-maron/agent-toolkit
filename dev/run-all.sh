#!/usr/bin/env bash
set -euo pipefail

# Runs dev/check-repo.sh and every dev/test-*.sh, locally and in CI, and fails
# when any of them fails. A new dev/test-*.sh runs here without an edit.
#
#   ./dev/run-all.sh

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
failed=""
for t in dev/check-repo.sh dev/test-*.sh; do
  echo "== $t"
  "./$t" || failed="$failed $t"
done
if [[ -n "$failed" ]]; then
  echo "run-all: failed:$failed" >&2
  exit 1
fi
echo "run-all: all passed."
