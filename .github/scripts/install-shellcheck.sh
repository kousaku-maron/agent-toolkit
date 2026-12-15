#!/usr/bin/env bash
set -euo pipefail

# Installs shellcheck 0.11.0 on a GitHub Actions runner and puts it on PATH for
# the steps after it. Pinned, with a checksum, so a new release cannot add
# warnings that fail dev/check-repo.sh.
#
#   .github/scripts/install-shellcheck.sh

case "$RUNNER_OS-$RUNNER_ARCH" in
  Linux-X64) platform=linux.x86_64 sha256=b7af85e41cc99489dcc21d66c6d5f3685138f06d34651e6d34b42ec6d54fe6f6 ;;
  macOS-ARM64) platform=darwin.aarch64 sha256=339b930feb1ea764467013cc1f72d09cd6b869ebf1013296ba9055ab2ffbd26f ;;
  *) echo "::error::No pinned shellcheck for $RUNNER_OS-$RUNNER_ARCH."; exit 1 ;;
esac
archive="$RUNNER_TEMP/shellcheck.tar.gz"
curl --fail --no-progress-meter --show-error --location \
  "https://github.com/koalaman/shellcheck/releases/download/v0.11.0/shellcheck-v0.11.0.$platform.tar.gz" \
  --output "$archive"
printf '%s  %s\n' "$sha256" "$archive" | shasum -a 256 --check
tar -xzf "$archive" -C "$RUNNER_TEMP"
echo "$RUNNER_TEMP/shellcheck-v0.11.0" >> "$GITHUB_PATH"
"$RUNNER_TEMP/shellcheck-v0.11.0/shellcheck" --version
