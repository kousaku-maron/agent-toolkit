# T3 Code Harness Adapter (`my-pstack`)

**T3 Code** is the primary harness for `my-pstack`. Read this file once per session to map Cursor terms in upstream `pstack` skills to T3 Code tools and out-of-tree `$BOT_HOME` paths (default `$BOT_HOME`: `~/Workspace/maron/my-bot-workspace`, default `$MY_PSTACK_HOME`: `~/Workspace/maron/my-pstack`).

Built-in T3 Code orchestration and PR-linking rules already come from T3 Code's system prompt and are not repeated here.

## Cursor Term → T3 Code Mapping

| Upstream `pstack` term | T3 Code equivalent |
| --- | --- |
| `Task` (cross-provider, custom options, async, or `environment: "cloud"`) | `delegate_task` (`isolation: "worktree"`, `target: { providerInstanceId, model, options }`) |
| `Task` (same provider, inherited settings) | Native subagent tool (`Agent` / `spawn_agent` / `invoke_subagent`) |
| `AskQuestion` | Native structured question tool (`ask_question` / `AskUserQuestion`) |
| `SendToUser` secret-request | `request_secret` (`secretRef` or `delivery: "file"`) |
| `/loop` / Cursor Automations routine / webhook | `schedule_task` (`interval`, `fixed_time`, `once`, or HMAC-signed `webhook`) |
| Remote always-on machine (home Windows PC) | Linked Environments (`t3_environment_links`, pass `environmentId`) |
| `control-ui` (web) / mobile simulator | `preview_*` tools / `device_*` + `agent-device` CLI |
| `scripts/watch-pr` polling loop | `link_pull_request` + `watch_pull_request` (root thread) |
| `~/.cursor/projects/<slug>/agent-transcripts/` | `t3_thread_read` / `t3_thread_search` (scoped to project) |
| `git worktree` / sidebar check | `t3_worktree_list` / `t3_thread_list` |
| `origin pr` (Origin CLI) / `Bugbot` | `gh` CLI (treat bot comments as standard GitHub review threads) |

## Out-of-Tree Path Contract (`$BOT_HOME`)

Never commit bot-only files into a team repository. Remap legacy paths as follows:

| Upstream path | Out-of-tree target |
| --- | --- |
| `~/.cursor/rules/pstack-models.mdc` | `$BOT_HOME/profiles/_global/models.yaml` |
| `.cursor/skills/verify-<app>/` | `$BOT_HOME/profiles/<repo>/verify/` |
| Project-local formal verification skill | `$BOT_HOME/profiles/<repo>/formal/` |
| Team-repo bot lint / `AGENTS.md` rules | `$BOT_HOME/profiles/<repo>/guardrails/` & `context/` |
| `decisions.tsv` / `.audit/*.tsv` | `$BOT_HOME/artifacts/<task-id>/decision-log.tsv` |
| Verification proof artifacts | `$BOT_HOME/artifacts/<task-id>/evidence/` |
| Session checkpoints | `$BOT_HOME/artifacts/<task-id>/checkpoints/` |
| `~/.cursor/skills/<skill>/` edits | `$MY_PSTACK_HOME/skills/` or `$BOT_HOME/profiles/_global/skills/` |
