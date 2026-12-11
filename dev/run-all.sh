#!/usr/bin/env bash
set -euo pipefail

# Runs dev/check-repo.sh and every test-*.sh in dev/ and pstack-out-of-tree/dev/,
# locally and in CI, and fails when any of them fails. A new test-*.sh in either
# folder runs here without an edit.
#
#   ./dev/run-all.sh

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
failed=""
for t in dev/check-repo.sh dev/test-*.sh pstack-out-of-tree/dev/test-*.sh; do
  echo "== $t"
  "./$t" || failed="$failed $t"
done
if [[ -n "$failed" ]]; then
  echo "run-all: failed:$failed" >&2
  exit 1
fi
echo "run-all: all passed."
