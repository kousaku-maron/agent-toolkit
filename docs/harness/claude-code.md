# Claude Code Direct CLI Fallback Adapter (`my-pstack`)

> **Primary harness:** `my-pstack` targets **T3 Code** first — see [`t3-code.md`](./t3-code.md) for the authoritative T3 Code tool, cross-provider `delegate_task`, `schedule_task`, PR watch, and Linked Environment rules.
>
> Use this file only when invoking `my-pstack` directly from standalone Claude Code CLI outside T3 Code.

`<my-pstack>` means the root of this repository (default `$MY_PSTACK_HOME`: `~/Workspace/maron/my-pstack`).
`$BOT_HOME` means your private workspace repository holding out-of-tree profiles, guardrails, tools, and artifacts (default `~/Workspace/maron/my-bot-workspace`).

## Standalone Claude Code Mapping

| Skill term | Standalone Claude Code |
| --- | --- |
| `Task` / `delegate_task` | `Agent` (`subagent_type: "general-purpose"` for writable work, `"Explore"` for read-only, `isolation: "worktree"` for isolated branches) |
| `AskQuestion` | `AskUserQuestion` (plain text in `-p` mode) |
| Todolist tool | `TodoWrite` (or reply checklist) |
| Run another skill (`/name`) | `Read` `<my-pstack>/skills/<name>/SKILL.md` and follow it |
| `models.yaml` (`claudeAgent` entries) | Map `claude-opus-5-5` → `model: "opus"`, `claude-sonnet-5-5` → `"sonnet"`, `claude-haiku-5-5` → `"haiku"`, `claude-fable-5-2` → `"fable"` + `effort` |
| `models.yaml` (non-Claude entries: `codex`, `antigravity`) | Standalone Claude Code cannot call other providers directly; omit `model` (runs on session model) and note the fallback, or run inside T3 Code for true cross-provider panels |
| `link_pull_request` / `watch_pull_request` | Unavailable standalone; use `gh` CLI and `skills/poteto-mode/scripts/watch-pr/watch-pr` |
| `schedule_task` | Unavailable standalone; use host cron or run inside T3 Code |
| Transcripts | `~/.claude/projects/<slug>/<session>.jsonl` (workspace-scoped only) |

All `$BOT_HOME` out-of-tree path rules in [`t3-code.md`](./t3-code.md#4-out-of-tree-path-contract-bot_home) apply identically in standalone Claude Code: never commit bot-only files into team repositories.
