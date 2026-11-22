---
extends: worktree-cleanup
when: Auditing or pruning target-repo worktrees and caches from a pstack-out-of-tree wrapper repository.
---

- **In** "It reads paths from `git worktree list`, never hand-typed" Run git worktree discovery against the target repository (`git -C ./<repo> worktree list`) so worktrees under `./worktrees/<task>` are enumerated accurately without touching the wrapper repo itself.
- **After** "Simulators are usually the next-biggest win." On Linux/WSL2 hosts, also check Docker build cache (`docker system df`) and stale `./artifacts/baselines/` files older than active branches before reclaiming disk space, pausing on any irreversible delete.
