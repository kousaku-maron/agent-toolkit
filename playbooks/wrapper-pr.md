---
extends: opening-a-pr
when: Opening or updating a pull request from a pstack-out-of-tree wrapper repository.
---

- **Replace** "Work from a git worktree off trunk, and keep unrelated work out of it." with: Work inside `./<repo>/` or an isolated target-repo worktree under `./worktrees/<task>` created from `./<repo>/`, while keeping Claude Code anchored at `<wrapped_target_repo>/` (verified by `./.pstack-out-of-tree`).
- **After** "Run `/deslop` over the diff before commit." Run `./scripts/guardrail-runner --target <repo-or-worktree>` and `./scripts/cleanliness-gate.sh --target <repo-or-worktree>` from the wrapper root. Fix any failures before committing or opening the PR, and feed any unchanged impact candidates from `./artifacts/impact-candidates.txt` into `/blast-radius` or `/interrogate`.
- **Replace** "Open PRs ready, through the run's PR tool with `draft: false`. Without one, use `gh pr create` without `--draft`" with: Default to opening draft PRs via `gh pr create --draft` run against `./<repo>/` (or the task worktree), unless the user explicitly asks for ready-for-review.
