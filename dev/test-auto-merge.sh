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
# Dependabot ones), and files ("<status>\t<path>[\t<previous path>]" lines).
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
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(get head_sha abc123)" "$(get author o)" "$(get head_repo o/r)" \
      "$(get base main)" "$(get draft false)" "$(get opted_out false)" \
      "$(has labeled)" "$(has auto)" "$count"
    ;;
  "api --paginate repos/o/r/pulls/7/files?per_page=100 --jq "*)
    if [ -f "$FAKE/lists-down" ]; then echo "fake gh: HTTP 502" >&2; exit 1; fi
    cat "$FAKE/files" ;;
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

# f <status> <path> [<previous path>]: one line of the fake file list.
f() { if [ -n "${3:-}" ]; then printf '%s\t%s\t%s\n' "$1" "$2" "$3"; else printf '%s\t%s\n' "$1" "$2"; fi; }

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

# The held list. Every pull request starts with Auto-merge on, so a held file
# shows that the gate turns it off.
held() { AUTO=1 expect "$1" "held list: $2" "$3"; }
FREE="$(f modified README.md; f modified README.ja.md; f modified AGENTS.md; f modified CLAUDE.md
  f modified dev/check-repo.sh; f modified dev/run-all.sh; f modified dev/lib/check-language.pl
  f modified dev/japanese-allowlist.txt; f modified .claude-plugin/marketplace.json; f modified .claude/settings.json
  f modified apps/vscode-extension-review-desk/package.json; f modified apps/vscode-extension-review-desk/package-lock.json
  f modified plugins/mstack/skills/x-read/SKILL.md; f modified plugins/other/skills/x/SKILL.md
  f modified apps/pstack-out-of-tree/README.md; f modified apps/pstack-out-of-tree/playbooks/wrapper-pr.md
  f modified apps/pstack-out-of-tree/recipes/ja-pr/ja-pr.md; f modified apps/pstack-out-of-tree/wrapper-template/AGENTS.md
  f modified apps/pstack-out-of-tree/tests/test-install-wrapper.sh; f added apps/pstack-out-of-tree/tests/fixtures/hook.json
  f modified orca/lib/install.py; f modified orca/automations/aerosmith/scripts/state.py
  f modified orca/automations/harvest/scripts/compare.py; f modified orca/automations/hierophant-green/scripts/precheck.py
  f modified orca/automations/harvest/README.md; f modified orca/automations/harvest/config.example.yaml
  f added orca/automations/crazy-diamond/tests/test-new.py; f added orca/lib/tests/test_notion_codex.py
  f removed dev/test-old.sh; f renamed plugins/mstack/b.mjs plugins/mstack/a.mjs; f changed dev/select-tests.sh)"
held on "a pull request of 1000 files with no held file" "$(i=0; while [ "$i" -lt 970 ]; do f added "plugins/mstack/gen/$i.md"; i=$((i + 1)); done; printf '%s\n' "$FREE")"
held on "agent rules, checks, dependencies, other plugins, and the framework's Markdown and tests" "$FREE"
held off "no files" ""
COUNT=3001 held off "a file list cut short by GitHub" "$FREE"
# hold <group> <description> <files> [<held path>]: the free files plus <files>
# turn Auto-merge off, and the notice names each held file under <group>: every
# path in <files>, or only <held path> when given.
hold() {
  fresh "$FREE
$3"
  touch "$FAKE/auto" "$FAKE/labeled"
  run_cmd "$GATE"
  want=$(printf '%s\n' "$3" | awk -F'\t' -v g="$1" -v only="${4:-}" 'NF {
    for (i = 2; i <= NF; i++) if (only == "" || $i == only) print g ": " $1 " " $i }')
  missing=$(printf '%s\n' "$want" | while IFS= read -r line; do printf '%s\n' "$OUT" | grep -qxF "$line" || echo "$line"; done)
  extra=$(printf '%s\n' "$OUT" | grep -E '^(hook|write|deploy|github): ' | grep -vxF "$want" || true)
  if [ -n "$missing" ] || [ -n "$extra" ]; then GOT="notice missing [$missing] extra [$extra]"; fi
  report off "held list ($1): $2"
}
hold hook "install.sh" "$(f modified apps/pstack-out-of-tree/scripts/install.sh)"
hold hook "the agent PreToolUse hook" "$(f modified apps/pstack-out-of-tree/scripts/agent-hooks/pre-tool-use)"
hold hook "the claude worktree hook" "$(f modified apps/pstack-out-of-tree/scripts/claude-hooks/worktree-create)"
hold hook "a git hook" "$(f added apps/pstack-out-of-tree/scripts/git-hooks/pre-push)"
hold hook "a helper the hooks source" "$(f modified apps/pstack-out-of-tree/scripts/lib/exceptions.sh)"
hold hook "a recipe gate and its hook registration" "$(f modified apps/pstack-out-of-tree/recipes/ja-pr/ja-pr-gate.sh; f modified apps/pstack-out-of-tree/recipes/ja-pr/claude-settings.json)"
hold hook "the wrapper's hook registrations" "$(f modified apps/pstack-out-of-tree/wrapper-template/.claude/settings.json; f modified apps/pstack-out-of-tree/wrapper-template/.opencode/plugins/pstack-out-of-tree.js)"
hold hook "the wrapper's guardrail shim" "$(f modified apps/pstack-out-of-tree/wrapper-template/scripts/guardrail-runner.sh)"
hold hook "a removed hook" "$(f removed apps/pstack-out-of-tree/scripts/opencode/pre-tool-use.mjs)"
hold write "the connector transport" "$(f modified orca/lib/codex_connector/__init__.py)"
hold write "the shared Notion session" "$(f modified orca/lib/notion_codex.py)"
hold write "a bot skill" "$(f modified orca/automations/aerosmith/skills/aerosmith/SKILL.md)"
hold write "a new bot's skill" "$(f added orca/automations/new-bot/skills/new-bot/SKILL.md)"
hold write "a tests/ folder inside a skill" "$(f added orca/automations/harvest/skills/harvest/tests/run.sh)"
hold write "aerosmith's Notion adapter" "$(f modified orca/automations/aerosmith/scripts/notion_codex_adapter.py)"
hold write "aerosmith's PR comments" "$(f modified orca/automations/aerosmith/scripts/pr_links.py)"
hold write "harvest's Notion adapter and the code that decides its writes" "$(f modified orca/automations/harvest/scripts/notion_adapter.py; f modified orca/automations/harvest/scripts/precheck.py; f modified orca/automations/harvest/scripts/ledger.py)"
hold write "crazy-diamond's dispatch" "$(f modified orca/automations/crazy-diamond/scripts/state.py; f modified orca/automations/crazy-diamond/scripts/automation-precheck.sh)"
hold write "hierophant-green's Slack post" "$(f modified orca/automations/hierophant-green/scripts/slack_codex.py; f modified orca/automations/hierophant-green/scripts/hierophant.py)"
hold write "a held file renamed out of the list" "$(f renamed orca/lib/notion_free.py orca/lib/notion_codex.py)" orca/lib/notion_codex.py
hold write "a free file renamed into the list" "$(f renamed orca/lib/notion_codex.py orca/lib/other.py)" orca/lib/notion_codex.py
hold deploy "the relay's code" "$(f modified apps/bot-network/src/relay.ts)"
hold deploy "the relay's packages and README" "$(f modified apps/bot-network/package-lock.json; f modified apps/bot-network/README.md)"
hold deploy "a file moved out of the relay" "$(f renamed dev/relay.ts apps/bot-network/src/relay.ts)" apps/bot-network/src/relay.ts
hold deploy "the workflow that deploys the relay" "$(f modified .github/workflows/deploy-bot-network.yml)"
hold github "a workflow" "$(f modified .github/workflows/check.yml)"
hold github "the ruleset" "$(f modified .github/rulesets/main.json)"
hold github "the gate itself" "$(f modified .github/scripts/auto-merge-gate.sh)"
hold github "a new file in .github/" "$(f added .github/README.md)"
hold github "a removed workflow" "$(f removed .github/workflows/security.yml)"

# Every HELD pattern still matches a file of the repository, so a move updates
# the list in the same change.
patterns=$(awk '/^HELD="$/ { on = 1; next } on && /^"$/ { exit } on' "$GATE" | cut -f2)
files=$(git -C "$ROOT" ls-files)
stale=""
while IFS= read -r pattern; do
  [ -n "$pattern" ] || continue
  hit=""
  while IFS= read -r file; do
    # shellcheck disable=SC2254 # the pattern is a glob on purpose
    case "$file" in $pattern) hit=1; break ;; esac
  done <<EOT2
$files
EOT2
  [ -n "$hit" ] || stale="$stale $pattern;"
done <<EOT
$patterns
EOT
if [ -n "$patterns" ] && [ -z "$stale" ]; then
  echo "ok   - every HELD pattern matches a file of the repository"
else
  echo "FAIL - every HELD pattern matches a file of the repository (none for:$stale)"
  FAILURES=$((FAILURES + 1))
fi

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
AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-minor expect on "Dependabot: a minor update" "$(f modified apps/vscode-extension-review-desk/package.json)"
AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-major expect off "Dependabot: a major update" "$WORKFLOW"
AUTO=1 AUTHOR='dependabot[bot]' expect off "Dependabot: an update fetch-metadata could not verify" "$WORKFLOW"
AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch OTHER_COMMITS=def456 expect off "Dependabot: a later commit by someone else" "$WORKFLOW"
AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch OPTED_OUT=true expect off "Dependabot: the no-auto-merge label" "$WORKFLOW"
# A merge deploys the relay, so its updates wait for the owner at any size.
RELAY_LOCK="$(f modified apps/bot-network/package-lock.json)"
for size in patch minor; do
  AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE="version-update:semver-$size" expect off "Dependabot: a $size update of the relay" "$RELAY_LOCK"
  AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE="version-update:semver-$size" expect off "Dependabot: a $size update of an action that the deploy workflow uses" "$WORKFLOW
$(f modified .github/workflows/deploy-bot-network.yml)"
  AUTHOR='dependabot[bot]' UPDATE_TYPE="version-update:semver-$size" expect none "Dependabot: a $size update of the relay never turns Auto-merge on" "$RELAY_LOCK"
done
AUTO=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch COUNT=2 expect off "Dependabot: a file list cut short by GitHub" "$WORKFLOW"
AUTO=1 UPDATE_TYPE=version-update:semver-patch expect off "the owner: an update type does not release a held file" "$WORKFLOW"

# What the gate writes.
expect none "a rejected pull request with Auto-merge off is left alone" "$WORKFLOW"
RULES=0 expect none "no required check on main: nothing is turned on" "$README"
AUTO=1 LISTS_DOWN=1 expect off "no file list from GitHub: Auto-merge goes off" "$README"
AUTO=1 LISTS_DOWN=1 AUTHOR='dependabot[bot]' UPDATE_TYPE=version-update:semver-patch expect off "Dependabot: no commit list from GitHub: Auto-merge goes off" "$WORKFLOW"
API_DOWN=1 AUTO=1 expect refused "no pull request from GitHub: the run fails before any change" "$README"
# A later push: the same pull request, decided again after a push adds a held
# file.
fresh "$README"
run_cmd "$GATE"
report on "a later push: the first event turns Auto-merge on"
printf '%s\n' "$(f modified apps/pstack-out-of-tree/scripts/install.sh)" >> "$FAKE/files"
run_cmd "$GATE"
report off "a later push: adding install.sh turns Auto-merge off"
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
report off "workflow: a pull request that rewrites the base's held list is turned off"

# The ruleset requires only checks some workflow job reports, by name.
RULESET="$ROOT/.github/rulesets/main.json"
contexts=$(grep -o '"context": "[^"]*"' "$RULESET" | sed 's/^"context": "//; s/"$//')
missing=""
while IFS= read -r ctx; do
  grep -qxF "    name: $ctx" "$ROOT"/.github/workflows/*.yml || missing="$missing $ctx;"
done <<EOT
$contexts
EOT
if [ -n "$contexts" ] && [ -z "$missing" ]; then
  echo "ok   - every required check in main.json is a job a workflow runs"
else
  echo "FAIL - every required check in main.json is a job a workflow runs (missing:$missing)"
  FAILURES=$((FAILURES + 1))
fi

# The required check-repo (ubuntu-latest) job waits for every test job a pull
# request runs, so one failed shard fails it. Only macOS, which runs on main,
# stays out.
CHECK="$ROOT/.github/workflows/check.yml"
test_jobs=$(sed -n 's/^  \(test-[a-z0-9-]*\):$/\1/p' "$CHECK" | grep -vx test-macos)
needs=$(awk '/^  check-repo-ubuntu:$/ { on = 1; next } on && /^  [a-z]/ { exit } on && /^    needs:/ { print }' "$CHECK")
unawaited=""
for job in $test_jobs; do
  printf '%s\n' "$needs" | grep -qE "[[ ,]${job}[],]" || unawaited="$unawaited $job"
done
if grep -qxF '    name: check-repo (ubuntu-latest)' "$CHECK" && [ -n "$test_jobs" ] && [ -z "$unawaited" ] \
  && printf '%s\n' "$contexts" | grep -qxF 'check-repo (ubuntu-latest)'; then
  echo "ok   - main.json requires check-repo (ubuntu-latest), which waits for$(printf ' %s' $test_jobs)"
else
  echo "FAIL - main.json requires check-repo (ubuntu-latest), which waits for every test job but macOS (missing:$unawaited)"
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
