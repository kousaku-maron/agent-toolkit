<!-- pstack-out-of-tree:begin (managed by install.sh --wrapper; change wrapper-template/AGENTS.md in pstack-out-of-tree instead) -->
# Wrapper Repository (`__TARGET_REPO__`)

This directory is a pstack-out-of-tree wrapper. The team-owned product repository is `./__TARGET_REPO__/`; this wrapper holds everything agent-only around it, so `./__TARGET_REPO__/` stays exactly as the team would write it.

1. **Where work runs.** Launch agents here, at the wrapper root. Make product edits in `./__TARGET_REPO__/` or in a worktree created with `git -C ./__TARGET_REPO__ worktree add ../worktrees/<task> -b <branch> <base>`. Never create a worktree of this wrapper repository: no Agent worktree isolation from here, and on Antigravity no `Workspace: "share"` or `"branch"`.
2. **Which repository a skill means.** `git` and `gh` at this root always mean the wrapper repository. When a skill works on "the current branch", "the diff against main", `git diff <base>...HEAD`, "the current git user", or "the PR", resolve it with `git -C ./__TARGET_REPO__` (or the task worktree) and run `gh` inside that checkout.
3. **Agent files stay in the wrapper.** Todo lists, decision trails, notes, plans, proof scripts, harnesses, screenshots, generated skills and other evidence go to `./artifacts/<task>/` or elsewhere in this wrapper, never into `./__TARGET_REPO__/`.
4. **Guardrails stay in the wrapper.** Lints, checks, CI jobs, hooks, exception markers and agent instructions written to stop a repeated mistake (from `/correct`, `/no-comments`, or any principle skill) go to `./guardrails/`: rules in `./guardrails/RULES.md`, exceptions in `./guardrails/exceptions.yaml`. Changes the team should own go to `./guardrails/team-proposals.md`. Never edit the team's lint or CI config, or its own AGENTS.md or CLAUDE.md, for this.
5. **Before every commit, push or PR**, run `./scripts/guardrail-runner.sh --target <repo-or-worktree>` from this root and fix what it reports.
6. **Ask a human first** before merging, force-pushing, or changing auth, billing, DB migrations, public APIs, or `./guardrails/exceptions.yaml`.

| Rule | Enforced by |
|------|-------------|
| 1. Worktrees come from the team repository | git hook installed by `install.sh --wrapper`, and the runner's `[wrapper-worktrees]` check |
| 2. Which repository a skill means | Text only |
| 3. Agent files stay in the wrapper | The runner's `[cleanliness]` check (forbidden paths) |
| 4. Guardrails stay in the wrapper | Text only (an edit to a team file cannot be told apart from product work) |
| 5. Run the runner | Text only |
| 6. Ask a human first | Text only |
<!-- pstack-out-of-tree:end -->

## Project Notes

This part is yours; `install.sh --wrapper` never changes it.

- Build, test and lint commands: read `./__TARGET_REPO__/`'s own AGENTS.md, CLAUDE.md or README first, and add anything missing here.
- Team conventions that differ from pstack's defaults (for example "open PRs as drafts, including PRs opened by subagents"): (fill in)
- High-risk paths beyond rule 6: (fill in)
