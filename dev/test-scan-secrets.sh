#!/usr/bin/env bash
set -euo pipefail

# Tests .github/scripts/scan-secrets.sh with the gitleaks release CI runs, on
# throwaway repositories: a made-up key fails the scan however the commit hides
# it, commits without one pass, and a scan that cannot read the commits fails.
# It downloads gitleaks into its sandbox.
#
#   ./dev/test-scan-secrets.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home" GIT_CONFIG_NOSYSTEM=1
unset GIT_CONFIG_GLOBAL GITLEAKS_CONFIG GITLEAKS_CONFIG_TOML
mkdir -p "$HOME"
git config --global user.name t
git config --global user.email t@example.com
git config --global init.defaultBranch main
FAILURES=0

"$ROOT/.github/scripts/install-gitleaks.sh" "$SANDBOX/bin"
export PATH="$SANDBOX/bin:$PATH"

# Put together here, because this repository is public: a key's shape in a file
# would set off secret scanning, and this scan.
KEY="$(printf '%s%s' AKI AQ7RZ2MWX5KPT3VLN)"
REPO="$SANDBOX/repo"

# start: a new repository with one commit, which becomes BASE.
start() {
  rm -rf "$REPO"
  git init -q "$REPO"
  cd "$REPO"
  echo one > a.txt
  commit
  BASE="$(git rev-parse HEAD)"
}
commit() {
  git add -A
  git commit -q -m x
}
# utf <bits> <le|be>: its stdin, ASCII text, as UTF-16 or UTF-32.
utf() {
  BITS="$1" ORDER="$2" perl -0777 -pe '
    my $nul = "\0" x ($ENV{BITS} / 8 - 1);
    s/(.)/$ENV{ORDER} eq "le" ? "$1$nul" : "$nul$1"/gse'
}

# expect <found|passes|refused> <name> [<text in the output>]: scans BASE..HEAD.
expect() {
  local want="$1" name="$2" text="${3:-}" got out rc=0
  out="$(BASE_SHA="$BASE" HEAD_SHA="${HEAD:-$(git rev-parse HEAD)}" "$ROOT/.github/scripts/scan-secrets.sh" 2>&1)" || rc=$?
  if [[ "$rc" -eq 0 ]]; then
    got=passes
  elif [[ "$out" == *"leaks found:"* ]]; then
    got=found
  else
    got=refused
  fi
  if [[ "$out" == *"$KEY"* ]]; then
    echo "FAIL: $name: the output holds the key" >&2
    FAILURES=$((FAILURES + 1))
  elif [[ "$got" == "$want" && "$out" == *"$text"* ]]; then
    echo "ok   - $name"
  else
    printf 'FAIL: %s: expected %s%s, got %s (exit %s):\n%s\n' "$name" "$want" "${text:+ with \"$text\"}" "$got" "$rc" "$out" >&2
    FAILURES=$((FAILURES + 1))
  fi
}

# Commits without a new key pass.
start
echo two > b.txt
commit
expect passes "an ordinary commit"

start
{ printf '\211PNG\r\n\0\0\1\0'; echo text | utf 16 le; printf '\377\0\376'; } > icon.png
commit
expect passes "a binary file"

start
git update-index --add --cacheinfo "160000,$BASE,module"
git commit -q -m module
expect passes "a submodule"

start
echo "aws = $KEY" > k.txt
commit
BASE="$(git rev-parse HEAD)"
git rm -q k.txt
commit
expect passes "a commit that deletes a key the base already has"

# A key is found, whatever the commit does to hide it.
start
echo "aws = $KEY" > k.txt
commit
expect found "a key in a plain file"

git rm -q k.txt
commit
expect found "a key that a later commit deletes"

BASE=0000000000000000000000000000000000000000
expect found "a key in the full history when the base is absent"

start
git switch -q -c side
echo "aws = $KEY" > k.txt
commit
git switch -q main
BASE=""
expect found "a key on another branch when the base is absent"

start
echo "aws = $KEY # gitleaks:allow" > k.txt
commit
expect found "a gitleaks:allow comment"

start
echo "aws = $KEY" > k.txt
printf "[allowlist]\npaths = ['.*']\n" > .gitleaks.toml
commit
expect found "a .gitleaks.toml in the commit"

start
echo "aws = $KEY" > k.txt
commit
echo "$(git rev-parse HEAD):k.txt:aws-access-token:1" > .gitleaksignore
commit
expect found "a .gitleaksignore in the commit"

start
echo "k.txt -diff" > .gitattributes
echo "aws = $KEY" > k.txt
commit
expect found "a file .gitattributes marks -diff"

start
echo "* -" > .gitattributes
echo "aws = $KEY" > k.txt
commit 2> /dev/null # git warns about the file
expect found "a malformed .gitattributes"

# merging: leaves a merge ready to commit.
merging() {
  start
  git switch -q -c side
  echo side > side.txt
  commit
  git switch -q main
  echo main > main.txt
  commit
  git merge -q --no-commit --no-ff side > /dev/null 2>&1
}
merging
echo "aws = $KEY" > k.txt
commit
expect found "a key added in a merge commit"

merging
printf '%s' "$KEY" | utf 16 le > k.txt
commit
expect found "a UTF-16 key added in a merge commit"

# gitleaks skips *.svg, so it never read the key under the old name.
start
echo "aws = $KEY" > icon.svg
commit
BASE="$(git rev-parse HEAD)"
git mv icon.svg k.txt
commit
expect found "a file renamed from .svg"

for enc in "16 le" "16 be" "32 le" "32 be"; do
  start
  # The key alone, because one letter too few on either side hides it.
  # shellcheck disable=SC2086 # two arguments
  printf '%s' "$KEY" | utf $enc > k.txt
  commit
  expect found "UTF-$enc without a byte order mark"
done

start
{ printf '\377\376'; echo "aws = $KEY" | utf 16 le; } > k.txt
commit
expect found "UTF-16 with a byte order mark"

start
echo "aws = $KEY # gitleaks:allow" | utf 16 le > k.txt
commit
expect found "a gitleaks:allow comment in UTF-16"

start
printf 'MZ\0aws = %s\0' "$KEY" > k.exe
commit
expect found "a key in a file that starts like a Windows program"

start
echo text | utf 16 le > first.txt
printf '%s' "$KEY" | utf 16 le > k.txt
commit
echo text | utf 16 le > z.txt
git rm -q k.txt
commit
expect found "a UTF-16 key that a later commit deletes"

start
printf 'x\0x' > k.p12
commit
expect found "a .p12 file, which a rule flags by its name"

start
echo "MZ;aws;$KEY" | utf 16 le > k.csv
commit
expect found "UTF-16 that starts like a Windows program"

# The rule for this key needs a character it knows after the key.
start
printf 'PATH=/bin\0STRIPE=%s%s\0HOME=/x\0' sk_live _4Tq8ZrW2nXc7VbK9sLmD3fGh > environ
commit
expect found "a key between NUL bytes"

# U+300C, a Japanese bracket, is the bytes 0C 30, and 30 is an ASCII digit.
start
{ printf '\014\060'; printf '%s' "$KEY" | utf 16 le; printf '\015\060'; } > k.txt
commit
expect found "a UTF-16 key beside Japanese text"

# PowerShell 5's >> appends UTF-16 to a file of any length.
start
{ echo four; printf '%s\n' "$KEY" | utf 16 le; } > k.txt
commit
expect found "UTF-16 after an odd number of bytes"

# gitleaks exits 0 for each of these.
start
echo "aws = $KEY" > 'k\'
commit
expect refused "a file whose name ends in a backslash" 'k\'

start
blob="$(git rev-parse HEAD:a.txt)"
git rm -q a.txt
echo two > b.txt
commit
rm -f ".git/objects/$(echo "$blob" | cut -c1-2)/$(echo "$blob" | cut -c3-)"
expect refused "a commit git cannot read"

start
HEAD=1111111111111111111111111111111111111111
expect refused "a head that is not in the repository"
HEAD=""

# The workflow gives the script every commit the event adds.
WORKFLOW="$(sed 's/^ *//' "$ROOT/.github/workflows/security.yml")"
while IFS= read -r line; do
  if grep -qxF -- "$line" <<<"$WORKFLOW"; then
    echo "ok   - security.yml has '$line'"
  else
    echo "FAIL: security.yml does not have the line '$line'" >&2
    FAILURES=$((FAILURES + 1))
  fi
done <<'EOF'
fetch-depth: 0
BASE_SHA: ${{ github.event.pull_request.base.sha || github.event.before }}
HEAD_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
run: .github/scripts/scan-secrets.sh
EOF

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-scan-secrets: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-scan-secrets: all cases passed."
