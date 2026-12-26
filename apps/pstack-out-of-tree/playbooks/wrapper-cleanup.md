---
extends: worktree-cleanup
when: Auditing or pruning target-repo worktrees and caches from a pstack-out-of-tree wrapper repository.
---

- **In** "then run `skills/poteto-mode/scripts/worktree-audit.mjs` under the installed plugin" Pass the team repository as its first argument (`worktree-audit.mjs ./<repo>`); with no argument it audits the wrapper repository.
- **In** "It reads paths from `git worktree list`, never hand-typed" Run git worktree discovery against the team repository (`git -C ./<repo> worktree list`) so worktrees under `./worktrees/<task>` are enumerated without touching the wrapper repo itself.
- **In** "Per path, `git worktree remove --force <path>`." Run removal and pruning against the team repository: `git -C ./<repo> worktree remove --force <path>` and `git -C ./<repo> worktree prune`.
- **After** "Simulators are usually the next-biggest win." Also offer stale `./artifacts/baselines/` files older than the active branches, pausing on any delete.
