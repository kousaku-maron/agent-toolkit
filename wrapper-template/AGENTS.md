<!-- pstack-out-of-tree:begin (managed by install.sh --wrapper; change wrapper-template/AGENTS.md in pstack-out-of-tree instead) -->
# Wrapper Repository (`__TARGET_REPO__`)

This directory is a pstack-out-of-tree wrapper. The team-owned product repository is `./__TARGET_REPO__/`; this wrapper holds everything agent-only around it, so `./__TARGET_REPO__/` stays exactly as the team would write it.

1. **Where work runs.** Launch agents here, at the wrapper root. Make product edits in `./__TARGET_REPO__/` or in a worktree created with `git -C ./__TARGET_REPO__ worktree add ../worktrees/<task> -b <branch> <base>`. Never create a worktree of this wrapper repository: no Agent worktree isolation from here, and on Antigravity no `Workspace: "share"` or `"branch"`.
2. **Which repository a skill means.** `git` at this root means the wrapper repository. When a skill works on "the current branch", "the diff against main", `git diff <base>...HEAD`, or "the current git user", resolve it with `git -C ./__TARGET_REPO__` (or the task worktree).
3. **Agent files stay in the wrapper.** Todo lists, decision trails, notes, plans, proof scripts, harnesses, screenshots, generated skills and other evidence go to `./artifacts/<task>/` or elsewhere in this wrapper, never into `./__TARGET_REPO__/`.
4. **Guardrails stay in the wrapper.** Lints, checks, CI jobs, hooks, exception markers and agent instructions written to stop a repeated mistake (from `/correct`, `/no-comments`, or any principle skill) go to `./guardrails/`, exceptions to `./guardrails/exceptions.yaml`, and each rule with what enforces it to the rule table in Project Notes below. A judgment rule that no script can check goes in that table too, so every agent reads it. Each check under `./guardrails/scope*/` records in its first 20 lines whether the team should own it: `# team-proposal: personal: <why it stays in this wrapper>`, or `# team-proposal: row: <Mistake Class>` with a row of that Mistake Class in `./guardrails/team-proposals.md`, which holds only the changes proposed to the team. Decide this whenever you add a row to the rule table; a judgment rule the team should own gets a row there too. Never edit the team's lint or CI config, or its own AGENTS.md or CLAUDE.md, for this. A check that cannot run on this machine (no Docker, database, or toolchain) exits 75, so the runner reports it as not checked instead of passed. Search the diff with `guardrail_diff_matches`, never `git diff | grep -q`. Before you write or fix a check on Go code (an overlay test, or a structural rule that needs types or the AST), read `~/.config/pstack-out-of-tree/docs/wrapper-checks-go.md`.
5. **Before every commit**, run `./scripts/guardrail-runner.sh --target <repo-or-worktree>` from this root and fix what it reports.
6. **Ask a human first** before changing auth, billing, DB migrations, public APIs, or `./guardrails/exceptions.yaml`.

| Rule | Enforced by |
|------|-------------|
| 1. Worktrees come from the team repository | Claude Code `WorktreeCreate` hook in `.claude/settings.json` (Agent isolation), git hook (`git worktree add`), both installed by `install.sh --wrapper`, and the runner's `[wrapper-worktrees]` check. Antigravity's workspace modes: text only |
| 2. Which repository a skill means | PreToolUse gate\*: denies `gh pr ...` without `-R` whose repository is the wrapper, and asks before `git push` of the wrapper repository. Reading the wrapper's branch or diff by mistake: text only |
| 3. Agent files stay in the wrapper | The runner's `[cleanliness]` check (forbidden paths) |
| 4. Guardrails stay in the wrapper | The runner's `[team-proposal]` check (each enabled check records whether the team should own it, and a `row:` has its row in `team-proposals.md`). An edit to a team file: text only (it cannot be told apart from product work) |
| 5. Run the runner | PreToolUse gate\*: runs the runner on the repository before every `git push` and `gh pr create`, and denies the command if it fails. Before a commit: text only |
| 6. Ask a human first | PreToolUse gate\*: asks before `gh pr merge`, an MCP merge tool, and a force push (`--force`, `-f`, `--force-with-lease`, `+<ref>`); Codex cannot ask, so there it denies. The other changes: text only |

\* `scripts/agent-hooks/pre-tool-use` in pstack-out-of-tree, registered in `.claude/settings.json`, `.codex/hooks.json` (trust it once in Codex's `/hooks`) and `.agents/hooks.json` by `install.sh --wrapper`. It reads shell commands as text, so a script or alias that runs `git push` or `gh` gets past it.
<!-- pstack-out-of-tree:end -->

## Project Notes

This part is yours; `install.sh --wrapper` never changes it.

- Build, test and lint commands: read `./__TARGET_REPO__/`'s own AGENTS.md, CLAUDE.md or README first, and add anything missing here.
- Team conventions that differ from pstack's defaults (for example "open PRs as drafts, including PRs opened by subagents"): (fill in)
- High-risk paths beyond rule 6: (fill in)

### Rules this wrapper added

`/correct` keeps this table: one row per rule, with the check under `./guardrails/` that enforces it, the team CI job that already does, or "Judgment" when nothing can fail. When you add a row, decide whether the team should own the rule, and record it in the check's `team-proposal:` line (rule 4). Drop a row once its mistake can't happen.

| Rule | Enforced by |
|------|-------------|
| (example) No debug prints in the diff | `guardrails/scope1-diff/no-debug-logs.sh` |
