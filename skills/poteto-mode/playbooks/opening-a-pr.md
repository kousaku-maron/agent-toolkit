### Opening a PR

Invoked at the end of every other playbook.

Work from an isolated target-repo worktree (`./worktrees/<task>`) off trunk, and keep unrelated work out of it. Rebase into small, landable commits. Before commit, pass Layer 1 team checks, `./scripts/guardrail-runner` (4 scopes), `./scripts/cleanliness-gate.sh` (zero bot/stray pollution in `./<repo>/`), and `/no-comments`.

Title: `type(scope): subject`, naming a real symbol when one carries the change. Body: a one-minute briefing under 40 lines with these `##` headings in order, dropping empty ones: `## Why`, `## What changed`, `## Scope`, `## Tradeoffs` (only rejected alternatives a reviewer would otherwise ask about), `## Blast Radius`, `## Verification`.

Stack follow-ups by base branch. Open PRs via `gh pr create --draft` by default (omit `--draft` only when the wrapper's `CLAUDE.md` / repo config opts into ready PRs or the operator explicitly requests it). Opening a PR does not start a babysit.
