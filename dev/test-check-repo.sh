#!/usr/bin/env bash
set -euo pipefail

# Regression test for dev/check-repo.sh: each case copies the repository into
# mktemp -d, breaks one rule the way a past change did, and expects check-repo
# to fail, or adds a complete exception and expects it to pass.
#
#   ./dev/test-check-repo.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
REPO_ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
GATE_REL="apps/pstack-out-of-tree/scripts/lib/cleanliness.sh"
OK_EXCEPTION="reason: test; approved: PR #1; expires: 2999-12-31"

# put <path> <line>...: writes the lines as the file's whole content.
put() {
  local f="$1"
  shift
  mkdir -p "$(dirname "$f")"
  printf '%s\n' "$@" > "$f"
}
# add <path> <line>: appends one line.
add() { printf '%s\n' "$2" >> "$1"; }
# gate_marker <body>: rewrites the allow-sheet-ref exception in the gate.
gate_marker() {
  awk -v body="$1" '
    /check-repo: allow-sheet-ref \(/ {
      sub(/[[:space:]]*# check-repo: allow-sheet-ref \(.*\)[[:space:]]*$/, "")
      if (body != "") { $0 = $0 "  # check-repo: allow-sheet-ref (" body ")" }
    }
    { print }' "$GATE_REL" > gate.tmp
  mv gate.tmp "$GATE_REL"
}
script() { put "$1" '#!/usr/bin/env bash' "$2"; }
# two_bots <path> <line>...: creates the automations bot-a and bot-b, then puts
# the file.
two_bots() {
  local bot
  for bot in a b; do
    dev/new-automation.sh "bot-$bot" > /dev/null
    put "orca/automations/bot-$bot/scripts/bot_$bot.py" "import state"
    put "orca/automations/bot-$bot/scripts/state.py" "import json"
  done
  put "$@"
}
# two_bots_without <path>: creates them, then removes the file.
two_bots_without() {
  two_bots orca/automations/bot-a/scripts/bot_a.py ''
  rm "$1"
}

# run_case <dir>: runs the case <dir>/case describes in <dir>/tree, a fresh
# copy of $BASE, then check-repo on it with the shellcheck of $SC_BIN, and
# writes check-repo's output to <dir>/out.txt and the verdict to <dir>/result.
# A failing "rule N: ..." case must fail on rule N, and a case that names
# an SC code must report it.
run_case() {
  local dir="$1" got rule WANT NAME SC_BIN
  . "$dir/case"
  cp -R "$BASE" "$dir/tree"
  if [[ $# -gt 0 ]]; then (cd "$dir/tree" && "$@"); fi
  if PATH="$SC_BIN:$PATH" "$dir/tree/dev/check-repo.sh" "$dir/tree" >"$dir/out.txt" 2>&1; then got="pass"; else got="fail"; fi
  rm -rf "$dir/tree"
  rule="${NAME#rule }"
  rule="${rule%%:*}"
  if [[ "$got" == fail && "$NAME" == rule* ]] && ! grep -q "(AGENTS.md rule $rule)" "$dir/out.txt"; then
    got="fail on another rule"
  fi
  if [[ "$got" == fail && "$NAME" =~ SC[0-9]+ ]] && ! grep -qF "[${BASH_REMATCH[0]}]" "$dir/out.txt"; then
    got="fail without ${BASH_REMATCH[0]}"
  fi
  if [[ "$got" == "$WANT" ]]; then
    echo "ok   - $NAME" > "$dir/result"
  else
    echo "FAIL - $NAME (want $WANT, got $got)" > "$dir/result"
  fi
}

# The cases below run this script again, one case each, in parallel.
if [[ "${1:-}" == --case ]]; then
  run_case "$2"
  exit 0
fi

SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
# A version manager's shellcheck shim finds the tool through the real HOME.
# bin-127 and bin-0 hold stubs that cannot run and that find nothing.
mkdir "$SANDBOX/bin" "$SANDBOX/bin-127" "$SANDBOX/bin-0"
printf '#!/bin/bash\nHOME=%q exec %q "$@"\n' "$HOME" "$(command -v shellcheck)" > "$SANDBOX/bin/shellcheck"
put "$SANDBOX/bin-127/shellcheck" '#!/bin/sh' 'exit 127'
put "$SANDBOX/bin-0/shellcheck" '#!/bin/sh' 'exit 0'
chmod +x "$SANDBOX"/bin*/shellcheck
SC_BIN="$SANDBOX/bin"
export HOME="$SANDBOX/home"
export GIT_CONFIG_NOSYSTEM=1
# In CI, check-repo also fails on the text dev/new-automation.sh leaves.
unset CI
mkdir -p "$HOME"

export BASE="$SANDBOX/base"
FAILURES=0

# The tree a commit would carry, as a fresh git work tree so check-repo lists
# files the same way it does here.
mkdir -p "$BASE"
(cd "$REPO_ROOT" && git ls-files --cached --others --exclude-standard) | while IFS= read -r f; do
  [[ -e "$REPO_ROOT/$f" || -L "$REPO_ROOT/$f" ]] || continue
  mkdir -p "$BASE/$(dirname "$f")"
  cp -P "$REPO_ROOT/$f" "$BASE/$f"
done
git -C "$BASE" init -q

# TEST_PART=<k>/<n> runs only every n-th case, starting at the k-th, so CI can
# split the cases across jobs.
PART="${TEST_PART:-1/1}"
PART_K="${PART%/*}" PART_N="${PART#*/}"
CASES=0 LAST=""

# expect <pass|fail> <case name> [<command> [args...]]: adds a case that runs
# <command> inside a fresh copy of the tree, then check-repo on it, with
# $SC_BIN and SHELLCHECK_OPTS as they are now.
expect() {
  CASES=$((CASES + 1))
  LAST=""
  if [[ $(((CASES - 1) % PART_N)) -ne $((PART_K - 1)) ]]; then return; fi
  LAST="$(printf '%s/cases/%03d' "$SANDBOX" "$CASES")"
  mkdir -p "$LAST"
  {
    printf 'WANT=%q NAME=%q SC_BIN=%q\n' "$1" "$2" "$SC_BIN"
    if [[ -n "${SHELLCHECK_OPTS+set}" ]]; then printf 'export SHELLCHECK_OPTS=%q\n' "$SHELLCHECK_OPTS"; fi
    shift 2
    printf 'set --'
    if [[ $# -gt 0 ]]; then printf ' %q' "$@"; fi
    echo
  } > "$LAST/case"
}
# expect_output <text>: the last case printed <text>.
expect_output() {
  if [[ -n "$LAST" ]]; then printf '%s\n' "$1" >> "$LAST/expect-output"; fi
}

[[ -f "$REPO_ROOT/.claude/pstack-models.md" ]] || { echo "FAIL - ./.claude/pstack-models.md is missing" >&2; exit 1; }
expect pass "current repository, with its ./.claude/pstack-models.md"

# Rule 4: shellcheck reports no warning.
unused='main() { local unused=1; }'
expect fail "rule 4: shellcheck SC2034 in a .sh file" script apps/pstack-out-of-tree/scripts/newdir/tool.sh "$unused"
expect fail "rule 4: shellcheck SC2034 in a script without .sh" add apps/pstack-out-of-tree/scripts/agent-hooks/pre-tool-use "$unused"
expect fail "rule 4: shellcheck SC2034 hidden by .shellcheckrc" sh -c 'echo disable=all > .shellcheckrc; echo "$1" >> apps/pstack-out-of-tree/scripts/install.sh' sh "$unused"
export SHELLCHECK_OPTS="-e SC2034"
expect fail "rule 4: shellcheck SC2034 hidden by SHELLCHECK_OPTS" script apps/pstack-out-of-tree/scripts/newdir/tool.sh "$unused"
unset SHELLCHECK_OPTS
expect pass "rule 4: shellcheck SC2034 with a disable directive" put apps/pstack-out-of-tree/scripts/newdir/tool.sh '#!/usr/bin/env bash' \
  '# shellcheck disable=SC2034 # test' "$unused"
# A stub replaces shellcheck from here on, so a case below fails only on the
# check it names.
SC_BIN="$SANDBOX/bin-127"
expect fail "rule 4: shellcheck that cannot run"
SC_BIN="$SANDBOX/bin-0"

# Rule 1: apps/pstack-out-of-tree/playbooks/ never reaches this repository's .agents/playbooks/.
expect fail "rule 1: a playbook linked into .agents/playbooks" sh -c 'mkdir -p .agents/playbooks && ln -s ../../apps/pstack-out-of-tree/playbooks/wrapper-pr.md .agents/playbooks/wrapper-pr.md'
expect fail "rule 1: a playbook copied into .agents/playbooks" sh -c 'mkdir -p .agents/playbooks && cp apps/pstack-out-of-tree/playbooks/wrapper-pr.md .agents/playbooks/'
expect fail "rule 1: .agents/playbooks linked to apps/pstack-out-of-tree/playbooks/" sh -c 'rm -rf .agents && mkdir .agents && ln -s ../apps/pstack-out-of-tree/playbooks .agents/playbooks'
expect pass "rule 1: a project playbook of this repository's own" put .agents/playbooks/release.md '---' 'extends: shipping' '---'

# Rule 2: CLAUDE.md is exactly the @AGENTS.md bridge.
expect fail "rule 2: CLAUDE.md with a rule of its own" add CLAUDE.md "- Run tests before pushing."
expect fail "rule 2: apps/pstack-out-of-tree/wrapper-template/CLAUDE.md drift" add apps/pstack-out-of-tree/wrapper-template/CLAUDE.md "@.claude/pstack-models.md"
expect fail "rule 2: CLAUDE.md missing" rm CLAUDE.md

# Rule 3: an allow-sheet-ref exception needs a reason, an approval and an
# unexpired date; the only sheet is ./.claude/pstack-models.md.
expect pass "rule 3: complete exception" gate_marker "reason: blocks only; approved: PR #1; expires: 2999-12-31"
expect fail "rule 3: no exception marker" gate_marker ""
expect fail "rule 3: reason only" gate_marker "blocks the sheet from entering the team repo"
expect fail "rule 3: missing approved" gate_marker "reason: blocks only; expires: 2999-12-31"
expect fail "rule 3: missing expires" gate_marker "reason: blocks only; approved: PR #1"
expect fail "rule 3: missing reason" gate_marker "approved: PR #1; expires: 2999-12-31"
expect fail "rule 3: expired exception" gate_marker "reason: blocks only; approved: PR #1; expires: 2000-01-01"
expect fail "rule 3: sheet in the wrapper template" put apps/pstack-out-of-tree/wrapper-template/.claude/pstack-models.md "session hook: on"
expect fail "rule 3: nested .claude sheet" put apps/pstack-out-of-tree/docs/.claude/pstack-models.md "session hook: on"
expect fail "rule 3: sheet at the repository root" put pstack-models.md "session hook: on"

# Rule 4: every shell script parses, wherever it lives.
expect fail "rule 4: syntax error in apps/pstack-out-of-tree/recipes/" add apps/pstack-out-of-tree/recipes/draft-pr/draft-pr-gate.sh "if then"
expect fail "rule 4: syntax error in a new scripts/ subdirectory" script apps/pstack-out-of-tree/scripts/newdir/tool.sh "if then"
expect fail "rule 4: syntax error in dev/" add dev/test-marketplace.sh "if then"
expect fail "rule 4: syntax error in a bash script without .sh" script apps/pstack-out-of-tree/scripts/newdir/tool "if then"

# Rule 4: GNU-only flags and Bash 4+ syntax fail; a comment or a complete
# exception passes. The probes are assembled so this file does not match.
d='$'
for probe in "s""ed -i 's/a/b/' f" "s""ed -i.bak 's/a/b/' f" "declare -""A map" "local -""A map" \
  "map""file -t lines < f" "read""array lines < f" "echo ${d}{name,,}" "echo ${d}{name^^}" \
  "g""rep -P '\\d' f" "g""rep -oP 'x' f" "read""link -f \"${d}0\"" "d""ate -d tomorrow" \
  "[[ -""v name ]]" "s""tat -c %s f" "s""ed -E -i.bak 's/a/b/' f" "s""ed -e s/a/b/ -i f" \
  "g""rep -o -P x f" "read""link -n -f x" "d""ate -u -d tomorrow" "echo ${d}{1,,}"; do
  expect fail "rule 4: nonportable: $probe" script apps/pstack-out-of-tree/recipes/draft-pr/probe.sh "$probe"
done
expect pass "rule 4: nonportable construct in a comment" script apps/pstack-out-of-tree/recipes/draft-pr/probe.sh "# never declare -""A here"
expect pass "rule 4: nonportable construct with a complete exception" script apps/pstack-out-of-tree/recipes/draft-pr/probe.sh "declare -""A map  # check-repo: allow-nonportable ($OK_EXCEPTION)"
expect fail "rule 4: nonportable construct with an impossible expiry date" script apps/pstack-out-of-tree/recipes/draft-pr/probe.sh "declare -""A map  # check-repo: allow-nonportable (reason: x; approved: PR #1; expires: 9999-99-99)"
expect fail "rule 4: nonportable construct approved by no PR" script apps/pstack-out-of-tree/recipes/draft-pr/probe.sh "declare -""A map  # check-repo: allow-nonportable (reason: x; approved: me; expires: 2999-12-31)"
expect fail "rule 4: nonportable construct with an expired exception" script apps/pstack-out-of-tree/recipes/draft-pr/probe.sh "declare -""A map  # check-repo: allow-nonportable (reason: x; approved: PR #1; expires: 2000-01-01)"
expect pass "rule 4: portable look-alikes" script apps/pstack-out-of-tree/recipes/draft-pr/probe.sh "s""ed -n 's/i/j/p' f; d""ate +%Y-%m-%d; g""rep -E 'P' f; echo ${d}{name:-x}" \
  "s""ed -n p f | tr -d x; g""rep -q x f && ls -P"
expect fail "rule 4: syntax error in a file with a non-ASCII name" script "apps/pstack-out-of-tree/recipes/draft-pr/caf$(printf '\303\251').sh" "if then"

# Rule 4: every test entry point runs under /bin/bash.
expect fail "rule 4: a dev test that skips lib/system-bash.sh" script dev/test-new.sh "echo hi"
expect fail "rule 4: a framework test that skips lib/system-bash.sh" script apps/pstack-out-of-tree/tests/test-new.sh "echo hi"
expect fail "rule 4: a nested component test that skips lib/system-bash.sh" script orca/automations/probe/tests/test-new.sh "echo hi"

# Rule 6: a dev test that runs scripts/ has a mktemp -d sandbox and its own HOME.
expect fail "rule 6: a dev test that runs scripts/ with the real HOME" put dev/test-new.sh '#!/usr/bin/env bash' \
  'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/lib/system-bash.sh"' 'SANDBOX="$(mktemp -d)"' '"$SCRIPT_DIR/../apps/pstack-out-of-tree/scripts/install.sh"'
expect fail "rule 6: a framework test that runs scripts/ with the real HOME" put apps/pstack-out-of-tree/tests/test-new.sh '#!/usr/bin/env bash' \
  'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/../../dev/lib/system-bash.sh"' 'SANDBOX="$(mktemp -d)"' '"$SCRIPT_DIR/../scripts/install.sh"'
expect pass "rule 6: the same test with an isolated HOME" put dev/test-new.sh '#!/usr/bin/env bash' \
  'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/lib/system-bash.sh"' 'SANDBOX="$(mktemp -d)"' 'export HOME="$SANDBOX/home"' '"$SCRIPT_DIR/../apps/pstack-out-of-tree/scripts/install.sh"'
expect pass "rule 6: the same test with a complete exception" put dev/test-new.sh '#!/usr/bin/env bash' \
  "# check-repo: allow-unsandboxed-test ($OK_EXCEPTION)" 'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/lib/system-bash.sh"' '"$SCRIPT_DIR/../apps/pstack-out-of-tree/scripts/install.sh" --help'
expect fail "rule 6: the same test with an exception missing approved" put dev/test-new.sh '#!/usr/bin/env bash' \
  "# check-repo: allow-unsandboxed-test (reason: x; expires: 2999-12-31)" 'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/lib/system-bash.sh"' '"$SCRIPT_DIR/../apps/pstack-out-of-tree/scripts/install.sh" --help'

# Rule 10: test entry points live with what they test, and dev/ is only the root one.
expect fail "rule 10: a framework dev/ folder" script apps/pstack-out-of-tree/dev/test-new.sh ". lib/system-bash.sh"
expect_output "apps/pstack-out-of-tree/tests/"
expect fail "rule 10: a nested dev/ folder without tests" put plugins/mstack/skills/capture/dev/notes.md "notes"
expect fail "rule 10: a root dev test of one component" put dev/test-probe.sh '#!/usr/bin/env bash' \
  'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/lib/system-bash.sh"' 'ROOT="$SCRIPT_DIR/.."' '. "$ROOT/dev/lib/repo-files.sh"' 'cd "$ROOT/orca/automations/aerosmith"'
expect_output "opens only orca/automations/aerosmith through"
expect pass "rule 10: a root dev test of a component and a dot folder" put dev/test-probe.sh '#!/usr/bin/env bash' \
  'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/lib/system-bash.sh"' 'REPO_ROOT="$SCRIPT_DIR/.."' 'cat "$REPO_ROOT/.github/x" "${REPO_ROOT}/plugins/x"'
expect pass "rule 10: a root dev test of a component and a root file" put dev/test-probe.sh '#!/usr/bin/env bash' \
  'SCRIPT_DIR="$(dirname "$0")"' '. "$SCRIPT_DIR/lib/system-bash.sh"' 'ROOT="$SCRIPT_DIR/.."' 'cat "$ROOT"/README.md "$ROOT/plugins/x"'

# Rule 7: no personal paths or credentials in any file a commit carries.
fake36="$(printf 'a%.0s' 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36)"
expect fail "rule 7: a macOS home path in a README" add README.md "See /""Users/alice/src/app."
expect fail "rule 7: a Linux home path in a script" add apps/pstack-out-of-tree/scripts/install.sh "# cache: /""home/alice/.cache"
expect fail "rule 7: a GitHub token" add AGENTS.md "token: gh""p_$fake36"
expect fail "rule 7: an API key" add apps/pstack-out-of-tree/recipes/README.md "key: s""k-$fake36"
expect fail "rule 7: a path in an untracked, unignored file" put notes/todo.md "/""Users/alice/x"
expect pass "rule 7: a path in an ignored file" put .env "/""Users/alice/x"
expect pass "rule 7: a path with a complete exception" add README.md "/""Users/alice/x  <!-- check-repo: allow-private-ref ($OK_EXCEPTION) -->"
expect pass "rule 7: a home directory inside a test sandbox" add apps/pstack-out-of-tree/tests/test-install-wrapper.sh 'mkdir -p "$SANDBOX/home/alice" "${S}/home/bob"'
expect fail "rule 7: a private repository URL" add README.md "Clone https://git""hub.com/acme-internal/app first."
expect fail "rule 7: an SSH remote with a real owner" add apps/pstack-out-of-tree/recipes/README.md "git clone git@""git""hub.com:acme-internal/app.git"
expect fail "rule 7: a private repository URL beside a public one" add README.md "Fork https://git""hub.com/michael-denyer/pstack-claude into https://git""hub.com/acme-internal/pstack."
expect pass "rule 7: a public owner and a placeholder owner" add README.md "See https://git""hub.com/michael-denyer/pstack-claude and git@""git""hub.com:<org>/app.git"
expect fail "rule 7: another repository of this repository's owner" add README.md "See https://git""hub.com/kousaku-maron/acme-internal."
expect fail "rule 7: a private source in a package-lock.json" put apps/vscode-extension-review-desk/package-lock.json '"resolved": "git+ssh://git@''git''hub.com/acme-internal/app.git#1"'
expect pass "rule 7: a funding link in a package-lock.json" put apps/vscode-extension-review-desk/package-lock.json '"url": "https://git''hub.com/sponsors/someone"'
expect pass "rule 7: this repository and a made-up repository" add README.md "See https://git""hub.com/kousaku-maron/dark-factory.git and git@""git""hub.com:acme/app.git"
expect fail "rule 7: a home path that starts like the made-up one" add README.md "See /""home/meredith/x."
expect fail "rule 7: a dotted home path that starts like the made-up one" add README.md "See /""home/me.smith/x."
expect fail "rule 7: another repository of a made-up owner" add README.md "See https://git""hub.com/acme/real-app."
expect fail "rule 7: a private dependency in a package-lock.json" put apps/vscode-extension-review-desk/package-lock.json '"app": "git+ssh://git@''git''hub.com/acme-internal/app.git#1"'
expect pass "rule 7: the made-up home path" add README.md "See /""home/me/x and /""home/me"
expect pass "rule 7: placeholders and look-alikes" add README.md "Paths like /""Users/... or ~/x; task-slug-with-many-words-and-more."

# Rule 9: README.md and CONTRIBUTING.md come in pairs with their .ja.md, and
# Japanese text stays in *.ja.md files, tests, a SKILL.md description: line,
# and the allowlist.
ALLOW=dev/japanese-allowlist.txt
expect fail "rule 9: README.md without README.ja.md" put dev/docs/README.md "# Docs"
expect_output "dev/docs/README.ja.md is missing"
expect fail "rule 9: README.ja.md without README.md" put dev/docs/README.ja.md "# ドキュメント"
expect_output "dev/docs/README.md is missing"
expect fail "rule 9: CONTRIBUTING.md without CONTRIBUTING.ja.md" put dev/docs/CONTRIBUTING.md "# Contributing"
expect_output "dev/docs/CONTRIBUTING.ja.md is missing"
expect fail "rule 9: CONTRIBUTING.ja.md without CONTRIBUTING.md" put dev/docs/CONTRIBUTING.ja.md "# コントリビュート"
expect_output "dev/docs/CONTRIBUTING.md is missing"
expect pass "rule 9: a README pair with the language switch link" sh -c 'mkdir dev/docs && printf "# Docs\n\n> **English** | [日本語 (\`README.ja.md\`)](./README.ja.md)\n" > dev/docs/README.md && echo "# ドキュメント" > dev/docs/README.ja.md'
expect fail "rule 9: Japanese beside the language switch link" add README.md "[日本語 (\`README.ja.md\`)](./README.ja.md) と英語"
expect fail "rule 9: a hiragana comment in code" put plugins/mstack/skills/capture/scripts/probe.mjs "// ここで待つ"
expect_output "plugins/mstack/skills/capture/scripts/probe.mjs:1 has Japanese text"
expect fail "rule 9: a katakana value in YAML" put .github/workflows/probe.yml "name: テスト"
expect fail "rule 9: a kanji word in JSON" put apps/vscode-extension-review-desk/probe.json '{"title": "設定"}'
expect fail "rule 9: Japanese in an untracked, unignored doc" put apps/pstack-out-of-tree/docs/notes.md "# メモ"
expect pass "rule 9: a middle dot, which older perl counts as Han" put apps/vscode-extension-review-desk/probe.md "Scope · Search"
expect fail "rule 9: a katakana middle dot and a long vowel mark" put apps/vscode-extension-review-desk/probe.md "A・B ー"
expect pass "rule 9: Japanese in a .ja.md file" put apps/pstack-out-of-tree/docs/notes.ja.md "# メモ"
expect pass "rule 9: Japanese in tests and fixtures" sh -c 'mkdir -p apps/vscode-extension-review-desk/test/unit apps/pkg/tests apps/pkg/fixtures && echo "// テスト" > apps/vscode-extension-review-desk/test/unit/probe.test.ts && echo "# テスト" > apps/pkg/tests/probe.py && echo "日本語" > apps/pkg/fixtures/probe.txt'
expect pass "rule 9: Japanese bytes in a binary file" sh -c 'printf "\000\343\201\202" > apps/vscode-extension-review-desk/resources/probe.bin'
expect pass "rule 9: a Japanese SKILL.md description" put plugins/mstack/skills/probe/SKILL.md '---' 'name: probe' 'description: 画面を撮る。' 'disable-model-invocation: true' '---' '' 'Take a screenshot.'
expect fail "rule 9: Japanese in a SKILL.md body" put plugins/mstack/skills/probe/SKILL.md '---' 'name: probe' 'description: 画面を撮る。' '---' '' '画面を撮る。'
expect fail "rule 9: Japanese in another SKILL.md frontmatter key" put plugins/mstack/skills/probe/SKILL.md '---' 'name: 撮影' 'description: 画面を撮る。' '---'
expect fail "rule 9: a description: line in a SKILL.md body" put plugins/mstack/skills/probe/SKILL.md '---' 'name: probe' '---' '' 'description: 画面を撮る。'
expect fail "rule 9: a description: line in another Markdown file" put plugins/mstack/skills/probe/notes.md '---' 'description: 画面を撮る。' '---'
expect pass "rule 9: a file the allowlist names" sh -c 'echo "// ここで待つ" > probe.mjs && echo "probe.mjs | test" >> '"$ALLOW"
expect fail "rule 9: an allowlist entry without a reason" sh -c 'echo "// ここで待つ" > probe.mjs && echo "probe.mjs" >> '"$ALLOW"
expect fail "rule 9: an allowlist entry that covers nothing" sh -c 'echo "// wait here" > probe.mjs && echo "probe.mjs | test" >> '"$ALLOW"
expect_output "allows probe.mjs, which holds no Japanese text"
expect pass "rule 9: text the allowlist names" sh -c 'echo "const NO = \"の\"" > probe.mjs && echo "probe.mjs | test | の" >> '"$ALLOW"
expect fail "rule 9: other Japanese beside text the allowlist names" sh -c 'echo "const NO = \"の\" // 助詞" > probe.mjs && echo "probe.mjs | test | の" >> '"$ALLOW"

# Rule 12: every plugins/mstack skill sets disable-model-invocation: true.
SKILL=plugins/mstack/skills/probe/SKILL.md
expect pass "rule 12: an mstack skill a person calls" put "$SKILL" '---' 'name: probe' 'disable-model-invocation: true' '---'
expect fail "rule 12: an mstack skill without the key" put "$SKILL" '---' 'name: probe' '---' '' 'disable-model-invocation: true'
expect_output "$SKILL does not set disable-model-invocation"
expect_output "Add the line 'disable-model-invocation: true'"
expect fail "rule 12: an mstack skill that sets it to false" put "$SKILL" '---' 'name: probe' 'disable-model-invocation: false' '---'
expect_output "$SKILL sets disable-model-invocation: false"
expect fail "rule 12: an mstack skill without frontmatter" put "$SKILL" '# Probe' '' 'disable-model-invocation: true'
expect_output "$SKILL has no frontmatter"
expect fail "rule 12: an empty mstack skill" put "$SKILL"
expect fail "rule 12: an existing mstack skill that drops the key" sh -c 'grep -v "^disable-model-invocation:" plugins/mstack/skills/capture/SKILL.md > s.tmp && mv s.tmp plugins/mstack/skills/capture/SKILL.md'
expect pass "rule 12: x-read, which the allowlist names, without the key" put plugins/mstack/skills/x-read/SKILL.md '---' 'name: x-read' '---'
expect fail "rule 12: a skill named like x-read that the allowlist does not name" put plugins/mstack/skills/x-read-all/SKILL.md '---' 'name: x-read-all' '---'
expect_output "plugins/mstack/skills/x-read-all/SKILL.md does not set disable-model-invocation"
expect pass "rule 12: an automation skill an agent loads" put orca/automations/aerosmith/skills/probe/SKILL.md '---' 'name: probe' '---'
expect pass "rule 12: a project skill an agent loads" sh -c 'mkdir -p .agents/skills/probe .claude/skills && printf "%s\n" "---" "name: probe" "---" > .agents/skills/probe/SKILL.md && ln -s ../../.agents/skills/probe .claude/skills/probe'

# Rule 13: repo-local skills live in .agents/skills/<name>/ and .claude/skills/<name>
# is a relative symlink to ../../.agents/skills/<name>.
expect pass "rule 13: a repo-local skill with its relative symlink" sh -c 'mkdir -p .agents/skills/probe .claude/skills && printf "%s\n" "---" "name: probe" "---" > .agents/skills/probe/SKILL.md && ln -s ../../.agents/skills/probe .claude/skills/probe'
expect pass "rule 13: an .agents/skills folder without SKILL.md needs no symlink" put .agents/skills/notes/notes.md "notes"
expect fail "rule 13: a real skill directory in .claude/skills" put .claude/skills/probe/SKILL.md '---' 'name: probe' '---'
expect_output ".claude/skills/probe is not a symlink"
expect_output "Keep the canonical skill under .agents/skills/<name>/ and make .claude/skills/<name> a relative symlink to ../../.agents/skills/<name>"
expect fail "rule 13: a regular file in .claude/skills" put .claude/skills/probe "not a symlink"
expect fail "rule 13: .claude/skills itself is a symlink" sh -c 'rm -rf .claude/skills && ln -s ../.agents/skills .claude/skills'
expect fail "rule 13: an absolute symlink in .claude/skills" sh -c 'mkdir -p .agents/skills/probe .claude/skills && printf "%s\n" "---" "name: probe" "---" > .agents/skills/probe/SKILL.md && ln -s "$PWD/.agents/skills/probe" .claude/skills/probe'
expect_output "not '../../.agents/skills/probe'"
expect fail "rule 13: a wrong relative symlink in .claude/skills" sh -c 'mkdir -p .agents/skills/probe .claude/skills && printf "%s\n" "---" "name: probe" "---" > .agents/skills/probe/SKILL.md && ln -s ../.agents/skills/probe .claude/skills/probe'
expect fail "rule 13: a symlink pointing to another skill" sh -c 'mkdir -p .claude/skills && ln -s ../../.agents/skills/jojo-stand-image .claude/skills/probe'
expect fail "rule 13: a broken symlink in .claude/skills" sh -c 'mkdir -p .claude/skills && ln -s ../../.agents/skills/ghost .claude/skills/ghost'
expect_output ".claude/skills/ghost is a broken symlink"
expect fail "rule 13: a skill in .agents/skills missing its .claude/skills symlink" put .agents/skills/probe/SKILL.md '---' 'name: probe' '---'
expect_output ".agents/skills/probe/ has no symlink at .claude/skills/probe"

# Rule 14: a part lives in one of four top-level folders.
expect fail "rule 14: a new top-level folder" put services/new/README.txt "x"
expect_output "services/ is not one of this repository's top-level folders. Move what goes into an Orca bot to orca/, an agent skill to plugins/, what is installed and used on its own to apps/, and a test or tool of this repository to dev/"
expect pass "rule 14: a new folder in apps/" put apps/new/README.txt "x"
expect pass "rule 14: a dot folder and a root file" sh -c 'mkdir .newtool && echo x > .newtool/config.txt && echo x > NOTES.txt'
expect pass "rule 14: an ignored folder left on disk" sh -c 'mkdir -p overlays/x/__pycache__ && echo x > overlays/x/__pycache__/a.pyc'

# Rule 15: orca/lib depends on no automation, and no automation on another one.
A=orca/automations/bot-a
LIB_FIX="orca/lib must not read an automation: take what it needs as an argument from the automation, or move the shared code into orca/lib/ (AGENTS.md rule 15)"
BOT_FIX="An automation must not read another one: move the code both need into orca/lib/, or hand the data over in a state file whose path the config names"
expect fail "rule 15: orca/lib loads an automation by path" two_bots orca/lib/probe.py 'import importlib.util, os' \
  'spec = importlib.util.spec_from_file_location("b", os.path.join(ORCA, "automations", "bot-b", "scripts", "x.py"))'
expect_output "orca/lib/probe.py:2 depends on bot-b. $LIB_FIX"
expect fail "rule 15: orca/lib imports an automation's module without a path" two_bots orca/lib/probe.py 'def f():' '    import json, bot_b as b' '    importlib.import_module("bot_b")'
expect_output "orca/lib/probe.py:2,3 depends on bot-b. $LIB_FIX"
expect fail "rule 15: orca/lib imports a module two automations have" two_bots orca/lib/probe.py 'from state import x'
expect_output "orca/lib/probe.py:1 depends on an automation it does not name. $LIB_FIX"
expect fail "rule 15: orca/lib computes an automation's path" two_bots orca/lib/probe.py \
  'a = os.path.join(os.path.dirname(HERE), "automations", name)' 'b = ORCA / "automations" / name' 'c = f"{ORCA}/automations/{name}/scripts"' \
  'd = os.path.join(ROOT, "orca/automations", name)' 'e = ORCA.joinpath("automations", name)'
expect_output "orca/lib/probe.py:1,2,3,4,5 depends on an automation it does not name. $LIB_FIX"
expect fail "rule 15: an automation adds another one to sys.path" two_bots "$A/scripts/probe.py" 'sys.path.insert(0, os.path.join(HERE, "../../bot-b/scripts"))'
expect_output "$A/scripts/probe.py:1 depends on bot-b. $BOT_FIX"
expect fail "rule 15: an automation imports another one's module" two_bots "$A/scripts/probe.py" 'from bot_b import x'
expect_output "$A/scripts/probe.py:1 depends on bot-b. $BOT_FIX"
expect fail "rule 15: an automation's shell script runs another one's" two_bots "$A/scripts/probe.sh" '#!/usr/bin/env bash' 'python3 "$HERE/../../bot-b/scripts/bot_b.py"'
expect_output "$A/scripts/probe.sh:2 depends on bot-b. $BOT_FIX"
expect fail "rule 15: a SKILL.md runs another automation's script" two_bots "$A/skills/bot-a/SKILL.md" '# Bot A' 'Run `python3 scripts/bot-b/state.py list`.'
expect_output "$A/skills/bot-a/SKILL.md:2 depends on bot-b. $BOT_FIX"
expect pass "rule 15: a test in orca/lib reads an automation" two_bots orca/lib/tests/probe.py 'import bot_b' 'P = "../../automations/bot-b/scripts"'
expect pass "rule 15: an automation's test reads another one" two_bots "$A/tests/probe.py" 'import bot_b' 'P = "../../bot-b/scripts"'
expect pass "rule 15: a comment, a docstring, and a message name another automation" two_bots "$A/scripts/probe.py" '# See "bot-b" for """ quotes.' \
  'def f():' '    """Mirrors' '    ../bot-b/scripts/bot_b.py."""' "    raise ValueError(\"bot-b's outlook.json is missing\")"
expect pass "rule 15: an automation uses orca/lib, its own modules, and its own folder" two_bots "$A/scripts/probe.py" \
  'import state, worker_model' 'from bot_a import x' 'P = f"{ORCA}/automations/bot-a/scripts"'
expect pass "rule 15: paths in the bot home's config/automations" two_bots orca/lib/probe.py \
  'a = os.path.join(home, "config", "automations", name)' 'b = f"{home}/config/automations/{name}.yaml"' 'c = os.path.join(home, "config/automations", name)'
expect pass "rule 15: orca/lib lists every automation's settings.py" two_bots orca/lib/probe.py \
  'for path in glob.glob(os.path.join(ORCA, "automations", "*", "settings.py")):' '    print(path)' 'b = glob.glob(f"{ORCA}/automations/*/settings.py")'
expect fail "rule 15: orca/lib lists another file of every automation" two_bots orca/lib/probe.py \
  'a = glob.glob(os.path.join(ORCA, "automations", "*", "state.py"))' 'b = os.path.join(ORCA, "automations", name, "settings.py")'
expect_output "orca/lib/probe.py:1,2 depends on an automation it does not name. $LIB_FIX"
expect fail "rule 15: an automation lists every automation's settings.py" two_bots "$A/scripts/probe.py" 'a = glob.glob(os.path.join(ORCA, "automations", "*", "settings.py"))'
expect_output "$A/scripts/probe.py:1 depends on an automation it does not name. $BOT_FIX"

# Rule 16: what Bot Config shows of an automation is in the automation's folder.
expect fail "rule 16: orca/lib holds an automation's settings" two_bots orca/lib/probe.py 'SPECS = {"bot-b": 1}'
expect_output "orca/lib/probe.py:1 depends on bot-b. $LIB_FIX"
expect fail "rule 16: a plugin holds an automation's text" two_bots orca/plugins/bot-config/src/probe.js '// for bot-b' "export const LABELS = { 'bot-b': { every: 'How often' } }"
expect_output "orca/plugins/bot-config/src/probe.js:2 depends on bot-b. A plugin must not know an automation: put the setting, its choices, and its text in the settings.py of the automation (AGENTS.md rule 16)."
expect pass "rule 16: a plugin's test names an automation" two_bots orca/plugins/bot-config/src/probe.test.js "const NAME = 'bot-b'"

# Rule 17: every automation has the parts of the template.
expect pass "rule 17: two automations fresh from the template" two_bots orca/lib/probe.py ''
expect_output "note: $A/README.md:5 still has text of the template."
for part in settings.py scripts/precheck.py tests/test_bot_a.py tests/test-bot-a.sh; do
  expect fail "rule 17: an automation without $part" two_bots_without "$A/$part"
  expect_output "$A/ has no $part. Create a new Automation with ./dev/new-automation.sh <name>"
done
expect pass "rule 17: an automation whose config module has another name" two_bots_without "$A/scripts/bot_a.py"
expect fail "rule 17: the template is gone" rm -r dev/automation-template
expect_output "dev/automation-template/ has no files"

# Run the cases, as many at once as there are CPUs, then report them in order.
if [[ -d "$SANDBOX/cases" ]]; then
  JOBS="$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)"
  for dir in "$SANDBOX"/cases/*; do echo "$dir"; done | xargs -n 1 -P "$JOBS" "$SCRIPT_DIR/test-check-repo.sh" --case
  for dir in "$SANDBOX"/cases/*; do
    cat "$dir/result"
    if [[ "$(cat "$dir/result")" == FAIL* ]]; then
      sed 's/^/       /' "$dir/out.txt"
      FAILURES=$((FAILURES + 1))
    fi
    if [[ -f "$dir/expect-output" ]]; then
      while IFS= read -r text; do
        if ! grep -qF "$text" "$dir/out.txt"; then
          echo "FAIL - the output above does not name $text"
          sed 's/^/       /' "$dir/out.txt"
          FAILURES=$((FAILURES + 1))
        fi
      done < "$dir/expect-output"
    fi
  done
fi

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-check-repo: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-check-repo: all cases passed."
