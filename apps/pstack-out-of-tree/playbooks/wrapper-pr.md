---
extends: opening-a-pr
when: Opening or updating a pull request from a pstack-out-of-tree wrapper repository.
---

- **Replace** "Work from a git worktree off trunk, and keep unrelated work out of it." with: Work inside `./<repo>/` or a team-repo worktree under `./worktrees/<task>` (created with `git -C ./<repo> worktree add`), keep unrelated work out of it, and keep the agent anchored at the wrapper root.
- **In** "then run `git status` and read the tree you are about to ship." Run it against the team checkout, as `git -C <repo-or-worktree> status`; a plain `git status` at the wrapper root shows the wrapper repository.
- **After** "Run `/deslop` over the diff before commit." Run `./scripts/guardrail-runner.sh --target <repo-or-worktree>` from the wrapper root. Fix any failures before committing or opening the PR, and feed any unchanged impact candidates from `./artifacts/impact-candidates.txt` into `/blast-radius` or `/interrogate`.
