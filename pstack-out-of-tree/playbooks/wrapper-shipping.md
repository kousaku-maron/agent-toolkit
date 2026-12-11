---
extends: shipping
when: Landing team-repository pull requests from a pstack-out-of-tree wrapper repository.
---

- **In** "Land bottom-up, one PR at a time." Before each merge request, this wrapper's `AGENTS.md` rule 6 applies: ask a human, naming the PR, its team repository, and the verified head SHA, and wait for an explicit yes. An earlier yes or a loop prompt does not cover the next PR.
- **In** "GitHub CLI (`gh`) is the default." Point every PR read and write at the team repository, never the wrapper. Resolve it once with `(cd ./<repo> && gh repo view --json nameWithOwner -q .nameWithOwner)`, pass it to `gh` as `-R <owner>/<repo>`, and record it as the destination repository. At the wrapper root a bare `gh` resolves the wrapper repository.
- **In** "On GitHub, use `gh pr merge <pr> --repo <owner/repo> --squash --match-head-commit <verified-head>`" `<owner/repo>` is the team repository; never omit `--repo`.
- **In** "watch the run with `skills/poteto-mode/scripts/watch-pr/watch-pr --queued-stack`" Pass the team repository as `--owner <owner> --repo <repo>`.
