---
extends: autopilot-full, autopilot-stack
when: Running autonomous or multi-PR workflows from a pstack-out-of-tree wrapper repository.
---

- **After** "The operator's gates come first." Default autonomous and overnight multi-PR requests to `autopilot-stack`; run `autopilot-full` only when the user explicitly names it.
- **In** "write the full program objective into `notes.md` in the program's store" When your harness keeps the program store under a Git common directory, use the wrapper repository's, `git -C <wrapper-root> rev-parse --path-format=absolute --git-common-dir`. Put the store's absolute path in each owner's kickoff, because an owner in a team checkout would resolve the team repository's Git directory and start a second store.
- **In** "Each owner is a background subagent in its own worktree" Create each owner's worktree with `git -C ./<repo> worktree add ../worktrees/<task> -b <branch> <base>` (never Agent worktree isolation from the wrapper root), keep `./guardrails/` and `.claude/skills/` read-only while owners run in parallel, and require `./scripts/guardrail-runner.sh --target <worktree>` to pass before any push or PR. Put both in each owner's kickoff, because `worker.md` treats the kickoff's bar as the whole bar.
- **After** "Stop when each PR is verified and green at its current head, then hand the PRs to the operator." Include each PR's `guardrail-runner.sh` result and any queued `./artifacts/<task-id>/` guardrail proposals in the handoff summary.
- **In** "Each tick re-reads this playbook from disk under the installed plugin" Each tick also re-reads this wrapper's `.agents/playbooks/wrapper-autopilot.md` and `AGENTS.md`, so the wrapper's changes still apply after the first tick.
- **After** "Every loop tick prompt names this file, so each tick sees the no-merge rule." Every tick prompt also names this wrapper's `.agents/playbooks/wrapper-autopilot.md`.
