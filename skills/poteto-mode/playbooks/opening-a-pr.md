### Opening a PR

Invoked at the end of every other playbook.

Work from an isolated `git worktree` (in T3 Code, prefer `delegate_task(isolation: "worktree")` for children or `t3_worktree_handoff` when moving the current thread) off the base branch, and keep unrelated work out of it. Rebase into small, landable commits.

Before committing and opening the PR, pass these mandatory gates:
1. **Layer 1 (Team repo checks)**: run the repo's own typecheck, lint, test, and build commands from `$BOT_HOME/profiles/<repo>/profile.yaml`.
2. **Layer 2 (Out-of-tree guardrails & cleanliness)**: run `$BOT_HOME/tools/guardrail-runner` (Scopes 1–4) and `$BOT_HOME/tools/cleanliness-gate.sh` to verify **zero** bot-only files, stray scripts, `.gitignore` edits, or unrelated formatting diffs pollute the team repository.
3. **Comment & diff hygiene**: run `/no-comments` over the diff.

Title: `type(scope): subject`, naming a real symbol when one carries the change. Body: a one-minute briefing under 40 lines with these `##` headings in order, dropping empty ones: `## Why`, `## What changed`, `## Scope`, `## Tradeoffs` (only rejected alternatives a reviewer would otherwise ask about), `## Blast Radius`, `## Verification` (summarizing Layer 1, Layer 2 guardrail verdict, and live verification evidence without leaking private local paths).

Stack follow-ups by base branch. Standardize on GitHub CLI (`gh pr create`). **Default to `--draft`** during the Trust Ladder initial phase (override to ready-for-review only when `$BOT_HOME/profiles/<repo>/profile.yaml` sets `pr.draft: false` or the operator explicitly requests a ready PR).

**T3 Code PR linking (mandatory):** Immediately after `gh pr create` (or pushing to an existing PR), call `link_pull_request` with the full PR URL as your next tool call. If running as a delegated child, end your final reply with `PR <full URL>, head <SHA>, checks and reviews <state>` and never call `watch_pull_request`. Opening a PR does not start a babysit and never merges.
