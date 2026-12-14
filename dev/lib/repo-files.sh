# shellcheck shell=bash
# Sourced by dev/run-all.sh and dev/check-repo.sh, so both see the same files
# and the same test entry points. Run from the repository root.

# repo_files: prints the files a commit would carry, one per line, sorted:
# tracked plus untracked-but-not-ignored, or, outside a git work tree, every
# file but those under .git/ and node_modules/. Symlinks are skipped: their
# content belongs to the file they point at.
repo_files() {
  local f
  {
    if [[ "$(git rev-parse --show-toplevel 2>/dev/null || true)" == "$(pwd -P)" ]]; then
      git -c core.quotePath=false ls-files --cached --others --exclude-standard
    else
      find . \( -name .git -o -name node_modules \) -prune -o -type f -print | sed 's|^\./||'
    fi
  } | LC_ALL=C sort -u | while IFS= read -r f; do
    if [[ -f "$f" && ! -L "$f" ]]; then printf '%s\n' "$f"; fi
  done
}

# TEST_ENTRY_RE matches a test entry point: a repository-wide test in the root
# dev/, or a component's test in that component's tests/ folder.
# shellcheck disable=SC2034 # read by the scripts that source this file
TEST_ENTRY_RE='^(dev|(.+/)?tests)/test-[^/]+\.sh$'
