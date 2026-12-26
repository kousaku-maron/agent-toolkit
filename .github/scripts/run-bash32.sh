#!/usr/bin/env bash
set -euo pipefail

# Runs ./dev/run-all.sh --shard <k>/<n> <entry point>... in a bash:3.2
# container, so `bash`, and every script that starts with
# #!/usr/bin/env bash, is the Bash 3.2 that macOS ships. For the test-bash32
# jobs in .github/workflows/check.yml. Locally it needs docker, a clone (the
# container cannot follow a worktree's .git file), and the static shellcheck
# release on PATH (a version manager's shim does not run in the container).
#
#   .github/scripts/run-bash32.sh <k>/<n> <entry point>...

[[ $# -ge 2 ]] || { echo "usage: $0 <k>/<n> <entry point>..." >&2; exit 2; }
ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)"
# bash:3.2 as of 2026-12, pinned so the image cannot change under the check.
IMAGE="bash:3.2@sha256:c96e207d53f6a1cd1758e53319fb534940b0715547f0db50b498e36db743015a"
SHELLCHECK="$(command -v shellcheck)"

# The tests run git in the checkout, which git refuses to do in a mount another
# user owns, so the container works on its own copy. It uses the runner's
# pinned shellcheck, mounted in, since the tests compare its output.
docker run --rm \
  -v "$ROOT:/src:ro" \
  -v "$(dirname -- "$SHELLCHECK"):/opt/shellcheck:ro" \
  -e TESTS_SHARD="$1" \
  "$IMAGE" bash -c '
    set -e
    apk add --quiet --no-progress git perl python3 coreutils curl procps nodejs > /dev/null
    cp -R /src /work
    cd /work
    export PATH="/opt/shellcheck:$PATH"
    echo "$(bash --version | head -n 1)"
    ./dev/run-all.sh --shard "$TESTS_SHARD" "$@"
  ' bash "${@:2}"
