### Session pickup

**You own the resume point. Read the prior trail, don't redo it.**

1. Locate the prior trail. Check in order:
   - `$BOT_HOME/artifacts/<task-id>/checkpoints/` and `$BOT_HOME/artifacts/<task-id>/decision-log.tsv` (primary out-of-tree store for orchestrator and unattended runs)
   - The active harness's workspace-scoped transcript directory (see `../../docs/harness/claude-code.md`; never glob across unrelated workspaces)
   - The pushed branch, PR description, and review comments (`gh pr view`)
   Read the checkpoint/metadata overview and last messages first, then scan back for decision points. Parse a long transcript in a subagent and keep the reduced timeline in the main thread (`principle-guard-the-context-window`). Pick each subagent's reasoning level from `$BOT_HOME/profiles/_global/models.yaml`.
2. Reconstruct operational state. The branch and worktree, what already landed (`git log`, `git diff` against the base), the open todos, the decisions made, and any pending `#approvals` gate. The prior trail is authoritative input. Resist the bias to re-derive it.
3. Diff done vs pending. Compare what shipped against what was planned, name the resume point, do not re-run the prior repro or redo completed work. A "let me verify from scratch" pass means you're treating the trail as untrustworthy when it's authoritative.
4. Route the remaining work to the matching playbook and pick the verdict: continue the execution, ship a finished recommendation, ratify or override a prior conclusion, or postmortem a failed run. The pickup playbook ends here. The routed playbook owns the rest.
5. Verify the inherited claims against the original goal on the real artifact (`principle-prove-it-works`). A passing prior self-report is not the proof.

**Reply:** where the prior agent stopped, what you inherited vs redid (ideally nothing redone), the resume point, and the outcome.
