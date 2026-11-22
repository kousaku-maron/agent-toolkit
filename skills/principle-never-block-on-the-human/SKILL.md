---
name: principle-never-block-on-the-human
description: "Apply when tempted to ask 'should I do X?' on reversible work, while still halting on merges, high-risk domains, and guardrail exceptions."
disable-model-invocation: true
---

# Never Block on the Human

The human supervises asynchronously. Agents must stay unblocked on reversible work, make reasonable decisions, proceed, and let the human course-correct after the fact.

- Proceed, then present. Do the work, verify it, open a Draft/reviewable PR, and show the evidence. Don't ask "should I do X?" on reversible steps.
- Make the system self-healing. When you notice a problem, log it under `$BOT_HOME/artifacts/<task-id>/` and fix it in the next round.
- **Always pause and request explicit human approval** (routing to Discord `#approvals` or the operator in chat) for irreversible or high-risk actions:
  - Merging to `main` / `trunk` (Trust Ladder initial phase: no unattended auto-merge)
  - Force-pushing to shared branches, deploys, deleting production data, or sending external customer messages
  - Changes touching high-risk paths declared in `$BOT_HOME/profiles/<repo>/profile.yaml` (e.g., auth, billing, DB migrations, public API breaking changes)
  - Granting or adding an exception to an out-of-tree guardrail
- Reversible actions (reading code, writing code in an isolated worktree, running tests, opening a Draft PR, splitting tasks) proceed without blocking.
- Product direction and merge authority stay with the human. Execution should not block.
