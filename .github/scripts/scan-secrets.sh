#!/usr/bin/env bash
set -euo pipefail

# Fails when gitleaks finds a secret in the commits after $BASE_SHA up to
# $HEAD_SHA, for the gitleaks job in .github/workflows/security.yml.
# dev/check-repo.sh reads only the final tree, so a secret added in one commit
# and removed in the next passes it. This reads every commit, and the full
# history when $BASE_SHA is empty or not in the repository, as after a force
# push. Needs gitleaks on PATH; install-gitleaks.sh puts it there.
#
#   BASE_SHA=<sha> HEAD_SHA=<sha> .github/scripts/scan-secrets.sh
#
# A commit cannot turn the scan off for itself, so to allow a false positive,
# give both gitleaks commands a --config with an allowlist.
#
# The git log options and the loop over the files are adapted from pstack-claude,
# https://github.com/michael-denyer/pstack-claude/blob/6c45794/.github/workflows/gitleaks.yml
# Copyright (c) 2026 Lauren Tan
# Copyright (c) 2026 Michael Denyer
# MIT License, the same terms as LICENSE in this repository.

: "${HEAD_SHA:?}"

# Inside .git, gitleaks and git see no .gitleaks.toml, .gitleaksignore or
# .gitattributes from a commit.
cd "$(git rev-parse --absolute-git-dir)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# --text shows files with a NUL byte, which a rule can flag by name, such as
# *.p12. --no-renames shows a renamed file whole, since gitleaks may have skipped
# its old name, such as *.svg. git log leaves out what a merge commit adds unless
# --diff-merges names a parent.
log_opts=(--text --no-renames --diff-merges=first-parent)
if [[ -n "${BASE_SHA:-}" ]] && git cat-file -e "$BASE_SHA^{commit}" 2>/dev/null; then
  log_opts+=("$BASE_SHA..$HEAD_SHA")
else
  log_opts+=(--full-history --all "$HEAD_SHA")
fi

# gitleaks reports no leaks when its git log fails or prints an error, so the
# same git log has to succeed first.
if ! git log -p -U0 "${log_opts[@]}" 2> "$WORK/stderr" > /dev/null || [[ -s "$WORK/stderr" ]]; then
  cat "$WORK/stderr" >&2
  echo "scan-secrets: git log failed, so gitleaks cannot read every commit." >&2
  exit 1
fi

# gitleaks misses some keys that a NUL byte follows, and finds nothing in UTF-16
# or UTF-32 text. So each file with a NUL byte gets two copies: <sha>.txt has a
# newline for each NUL, and <sha>.utf.txt has every run of ASCII letters that
# alternate with one or three NUL bytes, on a line of its own. Both start with a
# newline, because gitleaks dir skips a file that starts like a program, such as
# "MZ".
mkdir "$WORK/copies"
git log --format= --raw --no-abbrev -z --diff-filter=d "${log_opts[@]}" > "$WORK/files"
while read -r -d '' _ mode _ sha _ && IFS= read -r -d '' path; do
  if [[ "$path" == *\\ ]]; then
    echo "scan-secrets: gitleaks skips a file whose name ends in a backslash. Rename it in the commit that adds it: $path" >&2
    exit 1
  fi
  if [[ "$mode" == 160000 ]]; then continue; fi # a submodule has no content here
  git cat-file blob "$sha" > "$WORK/blob"
  LC_ALL=C IFS= read -r -d '' _ < "$WORK/blob" || continue
  echo "scan-secrets: $sha.txt and $sha.utf.txt are the text of $path"
  { echo; LC_ALL=C tr '\0' '\n' < "$WORK/blob"; } > "$WORK/copies/$sha.txt"
  perl -0777 -ne '
    print "\n";
    for my $nul ("\0", "\0\0\0") {
      print tr/\0//dr, "\n" for /((?:[\t\r -~]$nul)+)/g, /((?:$nul[\t\r -~])+)/g;
    }' "$WORK/blob" > "$WORK/copies/$sha.utf.txt"
done < "$WORK/files"

gitleaks git --ignore-gitleaks-allow --redact --no-banner --verbose --log-opts="${log_opts[*]}"
gitleaks dir --ignore-gitleaks-allow --redact --no-banner --verbose "$WORK/copies"
