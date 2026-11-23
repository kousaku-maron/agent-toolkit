---
extends: autopilot-full, autopilot-stack
when: Running autonomous or multi-PR workflows from a pstack-out-of-tree wrapper repository.
---

- **After** "The operator's gates come first." Default autonomous and overnight multi-PR requests to `autopilot-stack`; run `autopilot-full` only when the user explicitly names it. Always pause for explicit human confirmation before merging to trunk/main or shipping high-risk changes (auth, billing, DB migrations, public API breaks, or guardrail exceptions).
- **In** "Each owner is a background subagent in its own worktree" Create each owner's worktree from `./<repo>/` under `./worktrees/<task>` (never `isolation: "worktree"` on the wrapper root), keep `./guardrails/` and `.claude/skills/` read-only while owners run in parallel, and require `./scripts/guardrail-runner.sh` (built-in cleanliness check plus 4 scopes) to pass before marking any PR ready.
- **After** "Stop when each PR is verified and green at its current head, then hand the PRs to the operator." Include the guardrail-runner status (cleanliness check and 4 scopes) (plus any queued `./artifacts/<task-id>/` guardrail proposals) in the handoff summary.
