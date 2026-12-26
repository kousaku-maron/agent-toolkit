#!/usr/bin/env bash
set -euo pipefail

# Turns GitHub's Auto-merge on or off for pull request $PR_NUMBER of $REPO on
# every pull request event, for .github/workflows/auto-merge.yml. GitHub then
# merges once the checks the main ruleset requires pass.
#
# On (with the auto-merge label) for:
# - Dependabot's patch and minor updates (UPDATE_TYPE, from
#   dependabot/fetch-metadata; empty when it could not verify the update) whose
#   commits are all verified Dependabot commits, and that touch no file of
#   HELD's deploy group.
# - The owner's changes that touch no file HELD lists, at any size.
# Both must come from a branch of $REPO, target main, be ready for review, and
# lack the no-auto-merge label. Any other pull request has Auto-merge turned off
# (and the label removed), so a later push that adds a held file stops it.
#
# Without a required check in main's rules, --auto would merge at once, so then
# the script turns nothing on.
#
#   REPO=o/r PR_NUMBER=7 HEAD_SHA=<sha> OWNER=o [UPDATE_TYPE=...] .github/scripts/auto-merge-gate.sh

: "${REPO:?}" "${PR_NUMBER:?}" "${HEAD_SHA:?}" "${OWNER:?}"
UPDATE_TYPE="${UPDATE_TYPE:-}"
LABEL="auto-merge"

# HELD: the files whose change waits for the owner's approval, one
# "<group><tab><case pattern>" line each; the first pattern a path matches
# decides, and the group "pass" holds nothing. dev/test-auto-merge.sh checks
# that every pattern still matches a file of the repository.
# - hook: install.sh links the framework into ~/.config and wires its hooks
#   into every wrapper, so everything under apps/pstack-out-of-tree/ runs
#   for every agent on the machine once merged, except Markdown and tests.
# - write: the code and agent instructions that write to the team's Notion,
#   GitHub, or Slack as the owner: the connector transport, each write
#   adapter, aerosmith's PR comments, the code the harvest-status-writes and
#   crazy-diamond-dispatch models check, hierophant-green's post gate, and
#   every bot skill.
# - deploy: a merge to main deploys the relay (deploy-bot-network.yml), so what
#   ends up on Cloudflare is decided by the merge. This group holds Dependabot's
#   updates too. The workflow is in it because it runs with the Cloudflare
#   token. Nothing else outside apps/bot-network/ reaches the deployed
#   code: the workflow and deploy.ts name the lockfile's folder and the config,
#   so no package.json or wrangler.json in a parent folder takes their place.
# - github: the gate itself, CI, and the ruleset.
HELD="
pass	apps/pstack-out-of-tree/tests/*
pass	apps/pstack-out-of-tree/*.md
hook	apps/pstack-out-of-tree/*
write	orca/lib/codex_connector/*
write	orca/lib/notion_codex.py
write	orca/automations/*/skills/*
write	orca/automations/aerosmith/scripts/notion_codex_adapter.py
write	orca/automations/aerosmith/scripts/pr_links.py
write	orca/automations/harvest/scripts/notion_adapter.py
write	orca/automations/harvest/scripts/precheck.py
write	orca/automations/harvest/scripts/ledger.py
write	orca/automations/crazy-diamond/scripts/*
write	orca/lib/pr_stack.py
write	orca/lib/worker_runs.py
write	orca/automations/hierophant-green/scripts/slack_codex.py
write	orca/automations/hierophant-green/scripts/hierophant.py
deploy	apps/bot-network/*
deploy	.github/workflows/deploy-bot-network.yml
github	.github/*
"

held_groups=()
held_patterns=()
while IFS="$(printf '\t')" read -r g p; do
  [ -z "$p" ] || { held_groups+=("$g"); held_patterns+=("$p"); }
done <<EOT
$HELD
EOT

# held_group <path>: sets group to the HELD group of <path>, or to nothing.
held_group() {
  local i
  group=""
  for i in "${!held_patterns[@]}"; do
    # shellcheck disable=SC2254 # the pattern is a glob on purpose
    case "$1" in
      ${held_patterns[$i]})
        [ "${held_groups[$i]}" = pass ] || group="${held_groups[$i]}"
        return
        ;;
    esac
  done
}

# held_files_reason [<group>]: why the changed files keep Auto-merge off, or
# nothing. With <group>, only that group's files do.
# A rename counts both its old and its new path. The file list stops at 3000
# files, so its length is checked against the pull request's own count.
held_files_reason() {
  local only="${1:-}" list listed=0 held="" status path previous p group
  list=$(gh api --paginate "repos/$REPO/pulls/$PR_NUMBER/files?per_page=100" --jq '.[] | [.status, .filename, .previous_filename // ""] | @tsv') \
    || { echo "GitHub did not list the files."; return; }
  while IFS="$(printf '\t')" read -r status path previous; do
    [ -n "$path" ] || continue
    listed=$((listed + 1))
    for p in "$path" "$previous"; do
      [ -n "$p" ] || continue
      held_group "$p"
      [ -z "$group" ] || [ "$group" != "${only:-$group}" ] || held="$held$group: $status $p"$'\n'
    done
  done <<EOT
$list
EOT
  if [ "$listed" -eq 0 ] || [ "$listed" -ne "$changed_files" ]; then
    echo "GitHub listed $listed of $changed_files changed files."
  elif [ -n "$held" ]; then
    printf 'These files wait for the owner'"'"'s approval:\n%s' "$held"
  fi
}

# dependabot_commits_reason: why the commits keep Auto-merge off, or nothing.
# dependabot/fetch-metadata verifies only the first commit, so every commit
# must be a verified one by Dependabot. These reason functions run inside $(),
# where set -e is off, so a failed call must give a reason itself.
dependabot_commits_reason() {
  local others
  others=$(gh api --paginate "repos/$REPO/pulls/$PR_NUMBER/commits?per_page=100" \
    --jq '.[] | select(.author.login != "dependabot[bot]" or .commit.verification.verified != true) | .sha') \
    || { echo "GitHub did not list the commits."; return; }
  [ -z "$others" ] || printf 'These commits are not verified Dependabot commits:\n%s\n' "$others"
}

# A failed call stops the script here (set -e), before anything changes.
pr=$(gh api "repos/$REPO/pulls/$PR_NUMBER" --jq '[
  .head.sha, .user.login, .head.repo.full_name, .base.ref, .draft,
  any(.labels[]; .name == "no-auto-merge"), any(.labels[]; .name == "'"$LABEL"'"),
  .auto_merge != null, .changed_files
] | @tsv')
IFS="$(printf '\t')" read -r head_sha author head_repo base draft opted_out labeled auto changed_files <<EOT
$pr
EOT

# The file list belongs to the head GitHub shows now, so a newer head turns
# Auto-merge off until the run for that push decides again.
if [ "$head_sha" != "$HEAD_SHA" ]; then
  reason="The head moved from $HEAD_SHA to $head_sha after this event."
elif [ "$head_repo" != "$REPO" ]; then
  reason="It comes from $head_repo, not a branch of $REPO."
elif [ "$base" != main ]; then
  reason="It targets $base, not main."
elif [ "$draft" = true ]; then
  reason="It is a draft."
elif [ "$opted_out" = true ]; then
  reason="It has the no-auto-merge label."
elif [ "$author" = "dependabot[bot]" ]; then
  case "$UPDATE_TYPE" in
    version-update:semver-patch | version-update:semver-minor)
      reason=$(dependabot_commits_reason)
      [ -n "$reason" ] || reason=$(held_files_reason deploy)
      ;;
    *) reason="Dependabot update type '$UPDATE_TYPE' is not a verified patch or minor update." ;;
  esac
elif [ "$author" = "$OWNER" ]; then
  reason=$(held_files_reason)
else
  reason="$author is neither the owner nor Dependabot."
fi

if [ -n "$reason" ]; then
  printf '::notice::Auto-merge stays off. %s\n' "$reason"
  if [ "$auto" = true ]; then
    gh pr merge "$PR_NUMBER" --repo "$REPO" --disable-auto
  fi
  if [ "$labeled" = true ]; then
    gh api --method DELETE "repos/$REPO/issues/$PR_NUMBER/labels/$LABEL" --silent
  fi
  exit 0
fi

required=$(gh api repos/"$REPO"/rules/branches/main --jq '[.[] | select(.type == "required_status_checks") | .parameters.required_status_checks[]] | length')
if [ "${required:-0}" -eq 0 ]; then
  echo "::warning::Auto-merge not turned on. No ruleset requires a status check on main, so GitHub would merge at once."
  exit 0
fi

# --match-head-commit refuses when a newer commit arrived after this event; the
# run for that push decides again.
gh pr merge "$PR_NUMBER" --repo "$REPO" --auto --merge --match-head-commit "$HEAD_SHA"
gh api --method POST "repos/$REPO/issues/$PR_NUMBER/labels" -f "labels[]=$LABEL" --silent
echo "::notice::Auto-merge is on. GitHub merges once main's required checks pass."
