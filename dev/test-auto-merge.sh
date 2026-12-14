#!/usr/bin/env bash
set -euo pipefail

# Tests .github/scripts/auto-merge-gate.sh and .github/workflows/auto-merge.yml
# against a fake gh that keeps the pull request's Auto-merge and label state:
# which pull requests get Auto-merge turned on, which get it turned off, and
# when the gate changes nothing.
#
#   ./dev/test-auto-merge.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
GATE="$ROOT/.github/scripts/auto-merge-gate.sh"
WF="$ROOT/.github/workflows/auto-merge.yml"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME" "$SANDBOX/bin"
export PATH="$SANDBOX/bin:$PATH" REPO=o/r PR_NUMBER=7 HEAD_SHA=abc123 OWNER=o
FAILURES=0

# The fake gh prints what the real one prints after --jq. The pull request is
# FAKE/<field> files: head_sha, author, head_repo, base, draft, opted_out, count
# (overrides the file count), other_commits (the commits that are not verified
# Dependabot ones), and files ("<status>\t<lines>\t<path>" lines).
# FAKE/auto and FAKE/labeled exist while Auto-merge is on and the auto-merge
# label is set; the fake's merge and label calls change them. FAKE/rules holds
# the number of required checks in main's rules. Every write is appended to
# FAKE/calls.
FAKE="$SANDBOX/fake"
export FAKE
cat > "$SANDBOX/bin/gh" <<'GH'
#!/usr/bin/env bash
set -euo pipefail
get() { cat "$FAKE/$1" 2>/dev/null || echo "$2"; }
has() { if [ -f "$FAKE/$1" ]; then echo true; else echo false; fi; }
case "$*" in
  "api repos/o/r/pulls/7 --jq "*)
    if [ -f "$FAKE/api-down" ]; then echo "fake gh: HTTP 502" >&2; exit 1; fi
    count=$(get count "$(grep -c . "$FAKE/files" || true)")
    lines=$(awk -F'\t' '{ n += $2 } END { print n + 0 }' "$FAKE/files")
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(get head_sha abc123)" "$(get author o)" "$(get head_repo o/r)" \
      "$(get base main)" "$(get draft false)" "$(get opted_out false)" \
      "$(has labeled)" "$(has auto)" "$count" "$lines"
    ;;
  "api --paginate repos/o/r/pulls/7/files?per_page=100 --jq "*)
    if [ -f "$FAKE/lists-down" ]; then echo "fake gh: HTTP 502" >&2; exit 1; fi
    cut -f1,3 "$FAKE/files" ;;
  # The commits that are not verified Dependabot ones.
  "api --paginate repos/o/r/pulls/7/commits?per_page=100 --jq "*)
    if [ -f "$FAKE/lists-down" ]; then echo "fake gh: HTTP 502" >&2; exit 1; fi
    get other_commits "" ;;
  "api repos/o/r/rules/branches/main --jq "*) get rules 5 ;;
  "pr merge 7 --repo o/r --auto "*) echo "$*" >> "$FAKE/calls"; touch "$FAKE/auto" ;;
  "pr merge 7 --repo o/r --disable-auto") echo "$*" >> "$FAKE/calls"; rm -f "$FAKE/auto" ;;
  "api --method POST repos/o/r/issues/7/labels -f labels[]=auto-merge --silent")
    echo "label +" >> "$FAKE/calls"; touch "$FAKE/labeled" ;;
  "api --method DELETE repos/o/r/issues/7/labels/auto-merge --silent")
    echo "label -" >> "$FAKE/calls"; rm -f "$FAKE/labeled" ;;
  *) echo "fake gh: unexpected: $*" >&2; exit 2 ;;
esac
GH
chmod +x "$SANDBOX/bin/gh"

# f <status> <path> [<lines>]: one line of the fake file list.
f() { printf '%s\t%s\t%s\n' "$1" "${3:-1}" "$2"; }

# fresh <files>: a new fake pull request. Each VAR=value in the environment
# named after a FAKE field (HEAD_SHA_NOW, AUTHOR, OTHER_COMMITS, HEAD_REPO, BASE, DRAFT, OPTED_OUT, COUNT,
# RULES) sets that field; AUTO=1 starts with Auto-merge on and the label set.
fresh() {
  rm -rf "$FAKE"
  mkdir -p "$FAKE"
  printf '%s\n' "$1" | sed '/^$/d' > "$FAKE/files"
  [ -z "${HEAD_SHA_NOW:-}" ] || echo "$HEAD_SHA_NOW" > "$FAKE/head_sha"
  [ -z "${AUTHOR:-}" ] || echo "$AUTHOR" > "$FAKE/author"
  [ -z "${OTHER_COMMITS:-}" ] || echo "$OTHER_COMMITS" > "$FAKE/other_commits"
  [ -z "${HEAD_REPO:-}" ] || echo "$HEAD_REPO" > "$FAKE/head_repo"
  [ -z "${BASE:-}" ] || echo "$BASE" > "$FAKE/base"
  [ -z "${DRAFT:-}" ] || echo "$DRAFT" > "$FAKE/draft"
  [ -z "${OPTED_OUT:-}" ] || echo "$OPTED_OUT" > "$FAKE/opted_out"
  [ -z "${COUNT:-}" ] || echo "$COUNT" > "$FAKE/count"
  [ -z "${RULES:-}" ] || echo "$RULES" > "$FAKE/rules"
  [ -z "${API_DOWN:-}" ] || touch "$FAKE/api-down"
  [ -z "${LISTS_DOWN:-}" ] || touch "$FAKE/lists-down"
  [ -z "${AUTO:-}" ] || touch "$FAKE/auto" "$FAKE/labeled"
}

# run_cmd <command...>: runs it against the current fake, setting RC, OUT, GOT.
# GOT is what the run did: on (turned Auto-merge on and set the label), off
# (turned it off and removed the label), none (no write), or refused (exited
# non-zero without a write). Anything else is spelled out.
run_cmd() {
  rm -f "$FAKE/calls"
  OUT="$("$@" 2>&1)" && RC=0 || RC=$?
  CALLS="$(cat "$FAKE/calls" 2>/dev/null || true)"
  if [ "$RC" -eq 0 ] && [ "$CALLS" = "pr merge 7 --repo o/r --auto --merge --match-head-commit abc123
label +" ]; then GOT=on
  elif [ "$RC" -eq 0 ] && [ "$CALLS" = "pr merge 7 --repo o/r --disable-auto
label -" ]; then GOT=off
  elif [ "$RC" -eq 0 ] && [ -z "$CALLS" ]; then GOT=none
  elif [ -z "$CALLS" ]; then GOT=refused
  else GOT="exit $RC with calls: $(printf '%s' "$CALLS" | tr '\n' ';')"
  fi
}

report() {
  # report <want> <description>
  if [ "$GOT" = "$1" ]; then
    echo "ok   - $2"
  else
    echo "FAIL - $2 (want $1, got $GOT)"
    printf '%s\n' "$OUT" | sed 's/^/       /'
    FAILURES=$((FAILURES + 1))
  fi
}

# expect <on|off|none|refused> <description> <files>: the gate on a fresh fake.
expect() {
  fresh "$3"
  run_cmd "$GATE"
  report "$1" "$2"
}

# The allowlist. Every pull request starts with Auto-merge on, so a rejected
# file list shows that the gate turns it off.
allow() { AUTO=1 expect "$1" "allowlist: $2" "$3"; }
allow on "the root README" "$(f modified README.md)"
allow on "READMEs in several folders" "$(f modified README.ja.md; f added plugins/README.md)"
allow on "vscode-extensions/orca-build/ source and its README" "$(f modified vscode-extensions/orca-build/src/extension.ts; f modified vscode-extensions/orca-build/README.md)"
allow on "a skill in plugins/mstack/" "$(f modified plugins/mstack/skills/capture/SKILL.md; f added plugins/mstack/skills/capture/scripts/new.mjs)"
allow off "a README and another file" "$(f modified README.md; f modified dev/run-all.sh)"
allow off "AGENTS.md" "$(f modified AGENTS.md)"
allow off "CLAUDE.md beside a README" "$(f modified README.md; f modified CLAUDE.md)"
allow off "AGENTS.md in plugins/mstack/" "$(f added plugins/mstack/AGENTS.md)"
allow off "vscode-extensions/orca-build/package.json" "$(f modified vscode-extensions/orca-build/src/extension.ts; f modified vscode-extensions/orca-build/package.json)"
allow off "vscode-extensions/orca-build/package-lock.json" "$(f modified vscode-extensions/orca-build/package-lock.json)"
allow off "a lockfile in plugins/mstack/" "$(f added plugins/mstack/skills/capture/pnpm-lock.yaml)"
allow off "a dot file in vscode-extensions/orca-build/" "$(f modified vscode-extensions/orca-build/.vscodeignore)"
allow off "the plugin manifest" "$(f modified plugins/mstack/.claude-plugin/plugin.json)"
allow off "the marketplace" "$(f modified .claude-plugin/marketplace.json)"
allow off "a workflow" "$(f modified .github/workflows/check.yml)"
allow off "the ruleset" "$(f modified .github/rulesets/main.json)"
allow off "a README in .github/" "$(f added .github/README.md)"
allow off "a SKILL.md in another plugin" "$(f modified plugins/other/skills/x/SKILL.md)"
allow off "a README in another plugin" "$(f modified plugins/other/README.md)"
allow off "a removed README" "$(f removed plugins/README.md)"
allow off "a removed vscode-extensions/orca-build/ file" "$(f removed vscode-extensions/orca-build/src/old.ts)"
allow off "a renamed plugins/mstack/ file" "$(f renamed plugins/mstack/skills/capture/scripts/b.mjs)"
allow off "a mode-only change" "$(f changed README.md)"
allow off "another Markdown file at the root" "$(f added NOTES.md)"
allow off "a file only named like a README" "$(f added README.md.sh)"
allow off "the framework README" "$(f modified overlays/pstack-out-of-tree/README.md)"
allow off "a recipe README" "$(f modified overlays/pstack-out-of-tree/recipes/ja-pr/README.md)"
allow off "a README in playbooks/" "$(f added overlays/pstack-out-of-tree/playbooks/README.md)"
allow on "orca/ automations and lib" "$(f modified orca/automations/harvest/run.sh; f added orca/lib/notify.sh)"
allow on "tests of orca/ and plugins/mstack/" "$(f modified orca/automations/tests/test-install.sh; f added plugins/mstack/tests/fixtures/a.json)"
allow on "the framework's tests" "$(f modified overlays/pstack-out-of-tree/tests/test-recipes.sh; f added overlays/pstack-out-of-tree/tests/fixtures/hook.json)"
allow on "tests of another plugin" "$(f added plugins/other/tests/test-x.sh)"
allow on "a root test in dev/" "$(f modified dev/test-auto-merge.sh; f added dev/test-new.sh)"
allow off "dev/check-repo.sh" "$(f modified dev/test-check-repo.sh; f modified dev/check-repo.sh)"
allow off "dev/run-all.sh" "$(f modified dev/run-all.sh)"
allow off "dev/japanese-allowlist.txt" "$(f modified dev/japanese-allowlist.txt)"
allow off "a helper in dev/lib/" "$(f modified dev/lib/check-language.pl)"
allow off "a test-named file in dev/lib/" "$(f added dev/lib/test-x.sh)"
allow off "a tests/ folder in dev/lib/" "$(f added dev/lib/tests/test-x.sh)"
allow off "a file in a test-named folder in dev/" "$(f added dev/test-x/run.sh)"
allow off "a dev/ file that only starts like a test" "$(f added dev/test-notes.txt)"
allow off "a framework script beside its tests" "$(f modified overlays/pstack-out-of-tree/tests/test-recipes.sh; f modified overlays/pstack-out-of-tree/scripts/install.sh)"
allow off "a tests/ folder in the wrapper template" "$(f added overlays/pstack-out-of-tree/wrapper-template/tests/test-x.sh)"
allow off "a removed test" "$(f removed orca/lib/tests/test-old.sh)"
allow off "package.json in orca/" "$(f modified orca/automations/harvest/package.json)"
allow off "AGENTS.md in orca/" "$(f added orca/AGENTS.md)"
allow off "a dot folder in a tests/ folder" "$(f added plugins/mstack/tests/.claude/settings.json)"
allow off "no files" ""
allow on "300 changed lines" "$(f modified README.md 120; f modified vscode-extensions/orca-build/src/a.ts 180)"
allow off "301 changed lines" "$(f modified README.md 121; f modified vscode-extensions/orca-build/src/a.ts 180)"
COUNT=3001 allow off "a file list cut short by GitHub" "$(f modified README.md)"

# The pull request itself. Each starts with Auto-merge on and an allowed file.
README="$(f modified README.md)"
AUTO=1 HEAD_SHA_NOW=def456 expect off "a head that moved after the event" "$README"
AUTO=1 HEAD_REPO=fork/r expect off "a branch from a fork" "$README"
AUTO=1 BASE=release expect off "a base other than main" "$README"
AUTO=1 DRAFT=true expect off "a draft" "$README"
AUTO=1 OPTED_OUT=true expect off "the no-auto-merge label" "$README"
OPTED_OUT=true expect none "the no-auto-merge label: Auto-merge never comes on" "$README"
AUTO=1 AUTHOR=someone expect off "an author who is neither the owner nor Dependabot" "$README"
AUTO=1 AUTHOR=o-impostor expect off "an author whose name only starts like the owner's" "$README"
WORKFLOW="$(f modified .github/workflows/check.yml)"
AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch expect on "Dependabot: a patch update" "$WORKFLOW"
AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-minor expect on "Dependabot: a minor update" "$(f modified vscode-extensions/orca-build/package.json)"
AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-major expect off "Dependabot: a major update" "$WORKFLOW"
AUTO=1 AUTHOR='dependabot[bot]' expect off "Dependabot: an update fetch-metadata could not verify" "$WORKFLOW"
AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch OTHER_COMMITS=def456 expect off "Dependabot: a later commit by someone else" "$WORKFLOW"
AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch OPTED_OUT=true expect off "Dependabot: the no-auto-merge label" "$WORKFLOW"
AUTO=1 UPDATE_TYPE=version-update:semver-patch expect off "the owner: an update type does not widen the allowlist" "$WORKFLOW"

# What the gate writes.
expect none "a rejected pull request with Auto-merge off is left alone" "$(f modified AGENTS.md)"
RULES=0 expect none "no required check on main: nothing is turned on" "$README"
AUTO=1 LISTS_DOWN=1 expect off "no file list from GitHub: Auto-merge goes off" "$README"
AUTO=1 LISTS_DOWN=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch expect off "Dependabot: no commit list from GitHub: Auto-merge goes off" "$WORKFLOW"
API_DOWN=1 AUTO=1 expect refused "no pull request from GitHub: the run fails before any change" "$README"
fresh "$(f modified README.md; f modified AGENTS.md; f modified CLAUDE.md)"
run_cmd "$GATE"
if printf '%s\n' "$OUT" | grep -qx 'modified CLAUDE.md'; then
  echo "ok   - the notice lists each file outside the allowlist on its own line"
else
  echo "FAIL - the notice lists each file outside the allowlist on its own line"
  printf '%s\n' "$OUT" | sed 's/^/       /'
  FAILURES=$((FAILURES + 1))
fi

# A later push: the same pull request, decided again after a push adds a file
# outside the allowlist.
fresh "$README"
run_cmd "$GATE"
report on "a later push: the first event turns Auto-merge on"
printf '%s\n' "$(f modified AGENTS.md)" >> "$FAKE/files"
run_cmd "$GATE"
report off "a later push: adding AGENTS.md turns Auto-merge off"
if [ ! -f "$FAKE/auto" ] && [ ! -f "$FAKE/labeled" ]; then
  echo "ok   - a later push: Auto-merge and the label end up off"
else
  echo "FAIL - a later push: Auto-merge and the label end up off"
  FAILURES=$((FAILURES + 1))
fi

# The no-auto-merge label added after Auto-merge came on turns it off.
fresh "$README"
run_cmd "$GATE"
report on "the label added later: the first event turns Auto-merge on"
echo true > "$FAKE/opted_out"
run_cmd "$GATE"
report off "the label added later: the labeled event turns Auto-merge off"
rm "$FAKE/opted_out"
run_cmd "$GATE"
report on "the label removed: the unlabeled event turns Auto-merge on again"
if grep -qE '^    types: \[.*labeled, unlabeled\]$' "$WF"; then
  echo "ok   - auto-merge.yml runs on labeled and unlabeled"
else
  echo "FAIL - auto-merge.yml runs on labeled and unlabeled"
  FAILURES=$((FAILURES + 1))
fi

# The workflow runs the script of the base commit, never the pull request's.
checkouts=$(grep -c 'uses: actions/checkout@' "$WF" || true)
base_refs=$(grep -cx '          ref: ${{ github.event.pull_request.base.sha }}' "$WF" || true)
if [ "$checkouts" -eq 1 ] && [ "$base_refs" -eq "$checkouts" ]; then
  echo "ok   - the checkout in auto-merge.yml takes the base commit"
else
  echo "FAIL - the checkout in auto-merge.yml takes the base commit ($base_refs of $checkouts)"
  FAILURES=$((FAILURES + 1))
fi

# step <base dir>: runs the run: block of the gate job's last step inside
# <base dir>, which stands for the base checkout.
step() {
  local block
  block=$(awk '
    /^        run: \|$/ { grab = 1; out = ""; next }
    grab && /^          / { out = out substr($0, 11) "\n"; next }
    grab { grab = 0 }
    END { printf "%s", out }' "$WF")
  (cd "$1" && bash -e -c "$block")
}
NO_SCRIPT="$SANDBOX/base-without-script"
WITH_SCRIPT="$SANDBOX/base-with-script"
mkdir -p "$NO_SCRIPT" "$WITH_SCRIPT/.github"
cp -R "$ROOT/.github/scripts" "$WITH_SCRIPT/.github/scripts"
AUTO=1 fresh "$README"
run_cmd step "$NO_SCRIPT"
report none "workflow: a base without the script changes nothing"
fresh "$README"
run_cmd step "$WITH_SCRIPT"
report on "workflow: the base script turns Auto-merge on for an allowed change"
AUTO=1 fresh "$(f modified .github/scripts/auto-merge-gate.sh; f modified README.md)"
run_cmd step "$WITH_SCRIPT"
report off "workflow: a pull request that rewrites the base's allowlist is turned off"

# The ruleset requires only checks some workflow job reports, by name.
RULESET="$ROOT/.github/rulesets/main.json"
contexts=$(grep -o '"context": "[^"]*"' "$RULESET" | sed 's/^"context": "//; s/"$//')
missing=""
while IFS= read -r ctx; do
  case "$ctx" in
    "check-repo ("*")")
      os="${ctx#check-repo (}"
      os="${os%)}"
      grep -E '^ +os: \[' "$ROOT/.github/workflows/check.yml" | grep -qF "$os" || missing="$missing $ctx;"
      ;;
    *) grep -qxF "    name: $ctx" "$ROOT"/.github/workflows/*.yml || missing="$missing $ctx;" ;;
  esac
done <<EOT
$contexts
EOT
if [ -n "$contexts" ] && [ -z "$missing" ]; then
  echo "ok   - every required check in main.json is a job a workflow runs"
else
  echo "FAIL - every required check in main.json is a job a workflow runs (missing:$missing)"
  FAILURES=$((FAILURES + 1))
fi

# A gate run that failed, or that has not yet turned Auto-merge off after a
# push, stops the merge only while the ruleset requires the gate job.
gate_name=$(sed -n 's/^    name: //p' "$WF")
if [ -n "$gate_name" ] && printf '%s\n' "$contexts" | grep -qxF "$gate_name"; then
  echo "ok   - main.json requires the gate job ($gate_name)"
else
  echo "FAIL - main.json requires the gate job ('$gate_name')"
  FAILURES=$((FAILURES + 1))
fi

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-auto-merge: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-auto-merge: all passed."
