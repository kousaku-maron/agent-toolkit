### Shipping

**You own what lands. Independently verify each PR across Layer 1 + Layer 2 + live behavior, prepare the contiguous verified run from the root, and obtain explicit human approval before any merge executes.**

> **Trust Ladder default (Constraint C):** Steps 1–3 run autonomously to verify and prepare a stack. Step 4 (merging to `main`/trunk) is **paused by default behind explicit human approval** (chat confirmation or Discord `#approvals`). Never arm unattended auto-merge unless the operator explicitly authorizes that specific PR or stack.

1. **Standardize on GitHub CLI (`gh`), then verify each PR independently.**
   - Use `gh` for every PR operation. Never require Origin CLI or Graphite (`gt`).
   - One fresh independent verifier per PR (never the author agent) runs:
     - Layer 1 (team CI) + Layer 2 (`$BOT_HOME/tools/guardrail-runner` across all 4 scopes + `$BOT_HOME/tools/cleanliness-gate.sh`)
     - Live user-path verification via `$BOT_HOME/profiles/<repo>/verify/SKILL.md` (parent against head), storing proof under `$BOT_HOME/artifacts/<task-id>/evidence/`
     - Verdict summary (`PASS`, `PASS+NOTES`, or `FAIL`) reported to the operator / PR briefing.
   - Only a verdict from an agent that did not write the code counts. Green CI alone is never a verdict.

2. **Identify the contiguous verified run rooted at the bottom.**
   - Walk up from the lowest unmerged PR and stop at the first one without `PASS` or `PASS+NOTES`. The PRs below it are the verified run, and the top one is the ceiling. A verified PR above an unverified one waits. One whose branch neither holds nor needs the code below can move onto trunk on its own, after earning a fresh verdict against trunk.

3. **Re-check that the verdicts still describe the code.**
   - A verdict covers a patch, and a chain rebase moves every PR above it to a new SHA. Compare `git patch-id` at the verdict SHA with the current head before trusting an older verdict. When patches differ only in tests, docs, or formatting, re-run affected checks and verify build equivalence. Any live behavior lane with no deterministic build artifact must be re-driven when touched.

4. **Request explicit human approval, then land bottom-up only if authorized.**
   - Present the verified run, ceiling, each PR's verdict and evidence, and ask the operator for merge approval (or post to Discord `#approvals`). **Stop here unless explicit merge approval is granted.**
   - Once the operator explicitly approves landing specific PRs: merge the run's lowest unmerged PR with `gh pr merge <pr> --squash`, then read the PR back (`gh pr view <pr> --json state,mergedAt,baseRefName`) to confirm it actually merged with trunk as its base.
   - After a merge lands, retarget the child PR whose base was the merged branch to trunk (`gh pr edit <pr> --base <trunk>`), rebase its patch onto the merge result, push with `--force-with-lease`, verify `git patch-id` / CI, and proceed only for PRs included in the operator's approval.

5. **Watch the approved landing cleanly.**
   - On GitHub, monitor approved stack progress with `scripts/watch-pr/watch-pr --queued-stack --stack-prs <bottom-to-top>` until `COMPLETE` at the ceiling. Do not mutate branches outside step 4's restack of the next PR. If a merge stalls, diagnose why before changing anything.

6. **Stop at the ceiling.** Extending the run takes new independent verdicts and new approval, so it is a fresh pass through step 1.

**Reply:** the verified run and its ceiling, each PR's independent verdict and evidence location, approval status (awaiting human merge vs. confirmed landed PRs), and what the next gap needs.
