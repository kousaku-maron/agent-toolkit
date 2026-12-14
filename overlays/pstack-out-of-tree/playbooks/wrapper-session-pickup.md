---
extends: session-pickup
when: Resuming earlier work from a pstack-out-of-tree wrapper repository.
---

- **In** "Read the project checkpoint first" Pass the wrapper root as `--project`, the same project `wrapper-pause-safely` publishes to. A checkpoint lookup run against a team checkout reads that repository's Git common directory and misses it.
- **In** "Reconstruct operational state." Read the branch, worktree, `git log`, and `git diff` against the base from the team checkouts: list them with `git -C ./<repo> worktree list`, then run each command as `git -C ./<repo>` or `git -C ./worktrees/<task>`. A plain `git` at the wrapper root shows the wrapper repository.
