#!/usr/bin/env bash
set -euo pipefail
# Makes a throwaway target repository for one timed capture run: a git repository in a new mktemp folder
# holding one static page as the app. Prints the folder and the page's file URL.
#   ./setup-target.sh <page.html>
page="${1:?usage: ./setup-target.sh <page.html>}"
target="$(mktemp -d /var/tmp/capture-target.XXXXXX)"
mkdir -p "$target/app"
cp "$page" "$target/app/index.html"
printf '# Sample app\n\nA static page. Open app/index.html in a browser as a file URL. It needs no server.\n' >"$target/README.md"
git -C "$target" init -q
git -C "$target" add -A
git -C "$target" -c user.name=bench -c user.email=bench@example.com commit -qm "Sample app"
echo "target: $target"
echo "url: file://$target/app/index.html"
