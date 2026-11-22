### Eval

**You own the experiment design. Plan, blind, run, synthesize.**

**Non-negotiables for blinding:**

- No `eval`, `test`, `judge`, `experiment`, `rubric`, `score`, `compare`, `benchmark`, `candidate`, or `arena` in any directory, file, or prompt the candidate sees.
- The candidate prompt looks like an organic user request. State the goal, not the meta.
- No chain-eliciting cues. Don't ask the candidate to list which skills, principles, or files they applied. Ask for design notes generally and grade chain-following from code shape, not self-report.
- Sanitize directory and slug names. Use project-shaped names a user might pick.
- Don't tell the candidate other candidates exist.
- The judge can know it's judging but sees outputs by sanitized label only, never by model name.
- Comparing two variants: one judge scores both sets in a single pass on one scale, blind to which set each came from.

**Steps:**

1. **Frame.** State what variant under `$MY_PSTACK_HOME` or `$BOT_HOME` is under test and what behavior counts as success. Write the rubric (3-6 concrete criteria) for the judge only. Hold it back from candidates.
2. **Set up sanitized environments.** Per-candidate working dir (under `$BOT_HOME/artifacts/<task-id>/` or a temp dir, never inside a team repo) with the variant in place. Plant any context an organic task would have: a project skeleton, the skills the candidate would naturally read.
3. **Author one organic prompt.** What a user would type. No leakage of what's being measured.
4. **Spawn N parallel candidates** via T3 Code `delegate_task(mode: "async")` on distinct models from `$BOT_HOME/profiles/_global/models.yaml` (`arena_runners`, after calling `orchestrator_capabilities` once). Each works in its own sanitized dir. Same prompt to each. Use `routine_ops` from `models.yaml` for dispatch/packing helpers.
5. **Spawn one blinded judge** via `delegate_task` on a different vendor family from `arena_cross_judge_pool` in `models.yaml`. Judge sees outputs by sanitized label and the rubric, never a model name.
6. **Verify the chain from transcripts, not self-report.** Inspect each candidate delegate's thread activity via `t3_thread_read(threadId=<childThreadId>, view="activity")` (or `$BOT_HOME/artifacts/<task-id>/` when outside T3 Code). Look at which files each candidate actually opened. Grade chain-following from the files it really read plus the shape of the code, never from the candidate's own claims.
7. **Read every candidate output yourself** end to end. Compare to the judge's verdict. Disagreement means a model is biased or the rubric is ambiguous. Synthesize.

**Reply:** variant under test, rubric, per-candidate notes (citing delegate thread `link`s verbatim), judge's verdict, your synthesis, and a recommendation for whether to promote the variant.
