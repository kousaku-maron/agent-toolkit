#!/usr/bin/env bash
set -euo pipefail

# Runs dev/check-repo.sh and every test entry point, locally and in CI, and
# fails when any of them fails: dev/test-*.sh for the whole repository and
# <component>/tests/test-*.sh for each component. A new test-*.sh in either
# place runs here without an edit.
#
#   ./dev/run-all.sh

cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
. dev/lib/repo-files.sh
ENTRIES=(dev/check-repo.sh)
while IFS= read -r t; do ENTRIES+=("$t"); done < <(repo_files | grep -E "$TEST_ENTRY_RE")
failed=""
for t in "${ENTRIES[@]}"; do
  echo "== $t"
  "./$t" || failed="$failed $t"
done
if [[ -n "$failed" ]]; then
  echo "run-all: failed:$failed" >&2
  exit 1
fi
echo "run-all: all ${#ENTRIES[@]} passed."
