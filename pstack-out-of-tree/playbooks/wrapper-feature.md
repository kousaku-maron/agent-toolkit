---
extends: feature
when: Implementing features or refactors from a pstack-out-of-tree wrapper repository.
---

- **In** "Default to splitting the target (the **separate-before-serializing-shared-state** principle skill)." Treat the wrapper's `./guardrails/` and `.claude/skills/` as read-only during concurrent feature/bugfix worktrees. Write any guardrail or skill proposals to `./artifacts/<task-id>/` and apply them separately in a dedicated `/correct` or `/reflect` session.
- **Replace** "Give every file-writing delegate its own worktree" with: Give every file-writing delegate its own team-repo worktree, created from the wrapper root with `git -C ./<repo> worktree add ../worktrees/<task> -b <delegate-branch> <base>`, and pass that worktree path in the brief. Do not use Agent worktree isolation or a bare `git worktree add` here: from the wrapper root both make worktrees of the wrapper repository, which the wrapper's hooks reject.
- **Replace** "When the delegate builds on commits the default branch lacks, commit them, create its worktree with `git worktree add <path> -b <delegate-branch> HEAD`, and name that base commit in the brief." with: When the delegate builds on commits the team repo's default branch lacks, commit them in the team repo or its worktree, create the delegate's worktree with `git -C ./<repo> worktree add ../worktrees/<task> -b <delegate-branch> <commit>`, and name that base commit in the brief.
