---
extends: pause-safely
when: Pausing work safely from a pstack-out-of-tree wrapper repository.
---

- **Replace** "Commit uncommitted edits as one clear `wip:` commit on the current branch so nothing is lost." with: Commit uncommitted product edits as one clear `wip:` commit in each team checkout that has them (`git -C ./<repo>` or `git -C ./worktrees/<task>`), never in the wrapper repository. Commit wrapper-owned edits (`guardrails/`, `.claude/skills/`, `AGENTS.md`) to the wrapper separately.
- **In** "Publish the checkpoint through `resume.mjs`" Pass the wrapper root as `--project`, so the checkpoint lives with the wrapper and a pickup from the wrapper root finds it.
