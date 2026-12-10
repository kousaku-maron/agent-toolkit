# shellcheck shell=bash
# Sourced by every dev/test-*.sh right after it sets SCRIPT_DIR (dev/check-repo.sh
# enforces it). Runs the test, and every `#!/usr/bin/env bash` script it starts,
# under /bin/bash: Bash 3.2 on macOS, the bash users get, even where a newer
# bash comes first on PATH (CI's macOS runners, Homebrew).
if [[ -x /bin/bash ]]; then
  if [[ "$BASH" != /bin/bash ]]; then
    exec /bin/bash "$0" "$@"
  fi
  PATH="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../bin" && pwd):$PATH"
  export PATH
fi
