### Session pickup

**You own the resume point. Read the prior trail, don't redo it.**

1. Locate the prior trail. Check in order:
   - T3 Code thread history (`t3_thread_read` if a thread ID is given, or `t3_thread_search` / `t3_thread_list` to find the prior thread; always cite any referenced thread verbatim by its `link`)
   - `$BOT_HOME/artifacts/<task-id>/checkpoints/` and `$BOT_HOME/artifacts/<task-id>/decision-log.tsv` (primary out-of-tree store for unattended runs)
   - The pushed branch, PR description, and review comments (`gh pr view`)
   - Only if outside T3 Code, the active provider's workspace-scoped transcript directory (see `../../docs/harness/t3-code.md`).
   Read the checkpoint/metadata overview and latest messages first, then scan back for decision points. Parse a long trail in a subagent and keep the reduced timeline in the main thread (`principle-guard-the-context-window`). Pick each subagent's model from `$BOT_HOME/profiles/_global/models.yaml`.
2. Reconstruct operational state. The branch and worktree (`t3_worktree_status`), what already landed (`git log`, `git diff` against the base), linked PRs (`list_thread_pull_requests`), the open todos, the decisions made, and any pending approval gate. The prior trail is authoritative input. Resist the bias to re-derive it.
3. Diff done vs pending. Compare what shipped against what was planned, name the resume point, do not re-run the prior repro or redo completed work. A "let me verify from scratch" pass means you're treating the trail as untrustworthy when it's authoritative.
4. Route the remaining work to the matching playbook and pick the verdict: continue the execution, ship a finished recommendation, ratify or override a prior conclusion, or postmortem a failed run. The pickup playbook ends here. The routed playbook owns the rest.
5. Verify the inherited claims against the original goal on the real artifact (`principle-prove-it-works`). A passing prior self-report is not the proof.

**Reply:** where the prior agent stopped (citing prior thread `link` verbatim), what you inherited vs redid (ideally nothing redone), the resume point, and the outcome.
