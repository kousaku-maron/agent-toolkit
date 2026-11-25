---
extends: babysit
when: Babysitting a team-repository pull request from a pstack-out-of-tree wrapper repository.
---

- **In** "Use `gh` by default, or `origin pr` when Origin's CLI resolves the repository." Point every PR read and write at the team repository, never the wrapper. Resolve it once with `(cd ./<repo> && gh repo view --json nameWithOwner -q .nameWithOwner)`, pass it to `gh` as `-R <owner>/<repo>`, and start the watcher as `watch-pr --owner <owner> --repo <repo> --pr <pr>`. At the wrapper root a bare `gh` or watcher resolves the wrapper repository.
- **In** "Only the diff's own failures get a commit." Commit the fix in the PR's team checkout (`git -C ./worktrees/<task>` or `git -C ./<repo>`), and run `./scripts/guardrail-runner.sh --target <repo-or-worktree>` from the wrapper root before pushing it.
- **In** "Reply with `gh api --method POST" `<owner>/<repo>` in the replies path is the team repository.
