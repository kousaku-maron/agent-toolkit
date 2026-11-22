### Opening a PR

Invoked at the end of every other playbook.

Work from a git worktree off trunk, and keep unrelated work out of it. Rebase into small, landable commits. Before commit, pass Layer 1 team checks, `$BOT_HOME/tools/guardrail-runner` (4 scopes), `$BOT_HOME/tools/cleanliness-gate.sh` (zero bot/stray pollution in the team repo), and `/no-comments`.

Title: `type(scope): subject`, naming a real symbol when one carries the change. Body: a one-minute briefing under 40 lines with these `##` headings in order, dropping empty ones: `## Why`, `## What changed`, `## Scope`, `## Tradeoffs` (only rejected alternatives a reviewer would otherwise ask about), `## Blast Radius`, `## Verification`.

Stack follow-ups by base branch. Open PRs via `gh pr create --draft` by default (omit `--draft` only when `$BOT_HOME/profiles/<repo>/profile.yaml` sets `pr.draft: false` or the operator explicitly requests a ready PR). Opening a PR does not start a babysit.
