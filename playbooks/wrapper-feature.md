---
extends: feature
when: Implementing features or refactors from a pstack-out-of-tree wrapper repository.
---

- **In** "Default to splitting the target (the **separate-before-serializing-shared-state** principle skill)." Treat the wrapper's `./guardrails/` and `.claude/skills/` as read-only during concurrent feature/bugfix worktrees. Write any guardrail or skill proposals to `./artifacts/<task-id>/` and apply them separately in a dedicated `/correct` or `/reflect` session.
- **Replace** "Give every file-writing delegate its own worktree" with: Always stay anchored at `<wrapped_target_repo>/` (verify `./.pstack-out-of-tree` exists; never launch from inside `./worktrees/<task>` and never use `Agent(isolation: "worktree")` on the wrapper repo). Give every file-writing delegate its own target-repo worktree created via `git -C ./<repo> worktree add ../worktrees/<task> -b <delegate-branch> <base>` and pass that worktree path in the brief.
