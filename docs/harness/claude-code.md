# Multi-Harness Adapter (`my-pstack`)

Upstream `pstack` skills occasionally use Cursor terminology. Read this adapter once per session when running in **Claude Code**, **Codex**, **Antigravity (T3 Code)**, or the **self-hosted orchestrator**, and map tool names, subagent fields, models, and `$BOT_HOME` paths using the tables below.

`<my-pstack>` means the root of this repository (default `$MY_PSTACK_HOME`: `~/Workspace/maron/my-pstack`).
`$BOT_HOME` means your private workspace repository holding out-of-tree profiles, guardrails, tools, and artifacts (default `~/Workspace/maron/my-bot-workspace`).

Never pass a field or value rejected by your active harness's tool schema.

## Tools

| Skill term | Claude Code | Codex | Antigravity / T3 Code | Self-hosted Orchestrator |
| --- | --- | --- | --- | --- |
| `Task` (subagent) | `Agent` | `spawn_agent` | `invoke_subagent` (same provider) or `delegate_task` (cross-provider / worktree / custom model) | Worker pool job dispatch |
| `AskQuestion` | `AskUserQuestion` (plain text in `-p` mode) | Plain text / host question UI | `ask_question` | Discord `#approvals` card / thread reply |
| Todolist tool | `TodoWrite` (or reply checklist) | Reply checklist / `update_plan` | Reply checklist / artifact | Task queue state in SQLite |
| Run another skill (`/name`) | `Read` `<my-pstack>/skills/<name>/SKILL.md` and follow it | Read `<my-pstack>/skills/<name>/SKILL.md` and follow it | `read_file` `<my-pstack>/skills/<name>/SKILL.md` and follow it | Prompt loader injects `<my-pstack>/skills/<name>/SKILL.md` |
| `Grep`, `Glob` | `Grep` / `Glob` (or `Bash` + `rg`/`grep`) | Shell `rg`/`grep`/`find` | `run_command` with `rg`/`grep`/`find` | Shell `rg`/`grep`/`find` inside worktree/container |
| PR operations | `gh` CLI | `gh` CLI | `gh` CLI (plus `link_pull_request` in T3 Code) | `gh` CLI |

## Subagent fields

| Skill term | Claude Code | Codex | Antigravity / T3 Code |
| --- | --- | --- | --- |
| `subagent_type: generalPurpose` | `subagent_type: "general-purpose"` | Default spawned agent | `invoke_subagent(TypeName="self")` or `delegate_task` |
| `poteto-agent` | Read `<my-pstack>/agents/poteto-agent.md` + `poteto-mode/SKILL.md` in kickoff | Pass `<my-pstack>/agents/poteto-agent.md` & `poteto-mode/SKILL.md` paths in kickoff | Pass paths in `Prompt` / `task` |
| `comment-sicko` | Read `<my-pstack>/agents/comment-sicko.md` in read-only agent | Read-only spawned agent with `comment-sicko.md` | `research` subagent or read-only `delegate_task` |
| `readonly: true` | `subagent_type: "Explore"` + brief says "do not edit files"; verify `git status` | Read-only sandbox + verify `git status` | `research` subagent or brief says read-only + verify `git status` |
| `environment: "cloud"` / isolated work | `isolation: "worktree"` | Dedicated `git worktree` | `delegate_task(..., isolation="worktree")` |
| `run_in_background: true` | Background agent | Async `spawn_agent` | `delegate_task(..., mode="async")` |
| `resume` | Spawn fresh agent with prior report & branch | Spawn fresh agent with prior report & branch | Spawn fresh `delegate_task` with prior report & branch |

## Models (`$BOT_HOME/profiles/_global/models.yaml`)

All harnesses read per-role model choices from `$BOT_HOME/profiles/_global/models.yaml` (written by `/setup-pstack`).

| Config value | Claude Code | Codex | Antigravity / T3 Code |
| --- | --- | --- | --- |
| `provider: claudeAgent, model: claude-opus-5-5, effort: xhigh` | `model: "opus"`, `effort: "xhigh"` | Cross-provider via T3 `delegate_task` or omit & use session model | `delegate_task(target={providerInstanceId:"claudeAgent", model:"claude-opus-5-5", options:{effort:"xhigh"}})` |
| `provider: antigravity, model: gemini-4-neon, effort: xhigh` | Omit `model` (runs on session model) and note it, or delegate via T3 | Cross-provider via T3 `delegate_task` or omit & note | `invoke_subagent` (inherit) or `delegate_task(..., options:{thought_level:"xhigh"})` |
| `provider: codex, model: <id>, effort: <level>` | Cross-provider via T3 `delegate_task` or omit & note | Native model + `reasoningEffort: <level>` | `delegate_task(target={providerInstanceId:"codex", model:"<id>", options:{reasoningEffort:"<level>"}})` |
| `inherit-parent` or `auto` | Omit `model` | Omit `model` | Omit `model` |

If your active harness cannot target a listed cross-provider model directly (no orchestrator bridge), fall back to the session model and state that explicitly in the report.

## Out-of-Tree Paths (`$BOT_HOME`)

Never write bot-only artifacts into a team-managed repository. Remap every legacy upstream path as follows:

| Legacy upstream path | `my-pstack` out-of-tree target |
| --- | --- |
| `~/.cursor/rules/pstack-models.mdc` or `~/.claude/rules/pstack-models.md` | `$BOT_HOME/profiles/_global/models.yaml` |
| `<team-repo>/.cursor/skills/verify-<app>/` | `$BOT_HOME/profiles/<repo>/verify/` |
| `<team-repo>/.cursor/skills/formal-*/` | `$BOT_HOME/profiles/<repo>/formal/` |
| `<team-repo>/.cursor/rules/` or `<team-repo>/AGENTS.md` bot rules | `$BOT_HOME/profiles/<repo>/guardrails/` and `$BOT_HOME/profiles/<repo>/context/` |
| `<team-repo>/decisions.tsv` or `.audit/*.tsv` | `$BOT_HOME/artifacts/<task-id>/decision-log.tsv` |
| Verification evidence (screenshots, traces, logs) | `$BOT_HOME/artifacts/<task-id>/evidence/` |
| Session resume checkpoints | `$BOT_HOME/artifacts/<task-id>/checkpoints/` |
| Personal skills / `-mode` edits (`~/.cursor/skills/`) | `<my-pstack>/skills/` or `$BOT_HOME/profiles/_global/skills/` |
| Transcript paths (`~/.cursor/projects/<slug>/agent-transcripts/`) | Active harness's workspace-scoped transcript directory (Claude Code: `~/.claude/projects/<slug>/<session>.jsonl`; Antigravity: `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`; Orchestrator: `$BOT_HOME/artifacts/<task-id>/transcript.jsonl`). Never glob across unrelated workspaces. |

## Removed Cursor-only Features

`my-pstack` removes hard dependencies on Cursor-only features:

- **Cursor Automations (`benny`)**: Replaced by the self-hosted orchestrator + Discord workflow in `$BOT_HOME`.
- **Bugbot**: Treat any automated PR review bot comment as an ordinary GitHub review thread in `playbooks/babysit.md`.
- **Origin CLI**: Standardized on GitHub CLI (`gh`).
- **`cursor-team-kit` (`/deslop`, `control-ui`, `control-cli`)**: Replaced by `$BOT_HOME/tools/guardrail-runner`, `$BOT_HOME/tools/cleanliness-gate.sh`, `/no-comments`, and `$BOT_HOME/profiles/<repo>/verify/SKILL.md`.
