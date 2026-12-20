# Bot Config

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Orca desktop sidebar inspector that displays and edits the selected bot's `worker-models.yaml`, automation `worker_models` (`crazy-diamond` and `aerosmith`), and server global defaults (`_orca/worker-models.yaml`) through [`orca/lib/bot_config_api.py`](../../lib/bot_config_api.py).

## Install and approve

Validate the plugin folder first:

```bash
orca plugin validate orca/plugins/bot-config --json
```

Load it into the Orca desktop app as a development plugin:

```bash
orca plugin dev load orca/plugins/bot-config --json
```

Because this plugin uses `execution: "trusted-worker"` and requests `workspace:read`, `terminal:send`, `terminal:read`, and `settings:own`, the first load fails with `approval_required` (exit code `3`). Review the granted capabilities printed in `error.data`, then re-run the printed command with `--approve <fingerprint>`.

After approval, open the sidebar panel:

```bash
orca plugin open local.bot-config --panel main
```

To generate editor typings locally (`.orca/` is git-ignored):

```bash
orca plugin types orca/plugins/bot-config
```

## Settings

Configure these options under Settings -> Plugins -> Bot Config:

| Key | Default | Meaning |
|---|---|---|
| `apiScriptPath` | `""` | Optional override for the `bot_config_api.py` path on the target host. Leave empty to resolve automatically. |
| `botsRoot` | `""` | Optional `--bots-root` override on the target host. Leave empty to use `~/.orca/bots`. |

## Automatic host and bot resolution

The plugin discovers hosts from two sources without adding any new capability to `orca-plugin.json`:

1. **Host API (`host-api`)**: Groups open workspaces from `workspace.list()` by host (treating empty or `null` `hostId` as `local`) and combines them with `project.list()`. Hosts that only appear in `project.list()` with no open workspace are skipped because `terminal.create` needs a `workspaceId`.
2. **Paired remote Orca servers (`cli-env`)**: Runs `orca environment list --json` and, for each environment, queries `orca repo list --environment <id> --json` and `orca worktree ps --environment <id> --limit 50 --json` in parallel. Each environment is exposed as `env:<id>` with its display name. If `environment list` fails, discovery logs a warning and falls back to `host-api` hosts. If one environment query fails, healthy environments are still returned.

Each host records its detected bot workspaces (`workspaceId`, `displayName`, and directory basename). The panel subscribes to `workspace.changed` and reads `workspace.readContext` on open:

- When the selected left-sidebar workspace matches a bot workspace on any host (by `workspaceId`, `displayName`, or cached snapshot), the panel focuses that host and bot. Switching between bots on the same host reuses the cached snapshot without re-running backend commands.
- When a non-bot workspace (or no workspace) is focused, the panel auto-selects a host with bots (skipping hosts whose cached snapshot has zero bots) and shows a compact bot switcher `Select` below the header.

The worker resolves the `orca` CLI binary on `ENOENT` in this order: `ORCA_CLI_COMMAND` (if set), `orca` on `PATH`, `/opt/homebrew/bin/orca`, `/usr/local/bin/orca`, `$HOME/.local/bin/orca` (if `HOME` is set), and `/Applications/Orca.app/Contents/Resources/bin/orca`.

On each host:
- **Runner workspace priority**: (1) an open `agent-toolkit` workspace (matched by `project`/`repo`, `name`/`displayName`, or `projectId`/`repoId`), (2) an open bot-folder workspace (`botHome: true`, `/.orca/bots/`, or `\.orca\bots\`), (3) the first open workspace on that host.
- **`bot_config_api.py` path priority**: (1) `apiScriptPath` from plugin settings, (2) an `agent-toolkit` project/repo path on the same host (preferring repos where `hiddenAt` is unset or `null`), (3) an `agent-toolkit` workspace/worktree path on the same host, (4) a runtime symlink fallback walking parent directories from `$HOME/.config/pstack-out-of-tree`.
- **Default target host priority**: (1) remote host (`ssh:` or `env:`) with a bot folder and resolved script path, (2) local host with a bot folder and resolved script path, (3) any host with a bot folder, (4) remote host with `agent-toolkit`, (5) local host with `agent-toolkit`, (6) any remaining host.

## Usage

All backend calls run one at a time through a temporary background terminal (`terminal.create` -> `terminal.read` -> `terminal.close` in `finally`). For `cli-env` hosts, the worker runs `orca terminal create --environment <id>`, `orca terminal read --environment <id> --limit 2000`, and `orca terminal close --environment <id> --tab` in `finally`. Payloads are passed as UTF-8 Base64 via `--payload-b64`, and responses are decoded from `--framed` Base64 output after stripping ANSI escapes and PTY line wraps.

The panel uses a single vertical inspector layout separated by horizontal rules:

- **Header**: Selected bot name, agent badge, host label, and refresh button (a small spinner replaces the button while refreshing). When a non-bot workspace is active, a bot switcher `Select` appears directly below the header.
- **Default worker**: Shows the effective model, source badge (`Bot override`, `Global default`, or `Agent default`), and a subtle fallback chain summary when configured. Toggle the override switch to edit the bot's model (and effort for agents with `supportsEffort: true`). For `antigravity`, you can also manage an ordered list of quota-based `fallbacks` and the `minRemainingPercent` threshold (`5%` default, or presets `10%`, `15%`, `20%`, `30%`, `50%`). Empty fallback lists and their threshold are omitted from payloads, and changing the primary model removes any matching fallback automatically. Out-of-catalog values remain selectable with a warning badge. Turning the switch off previews and saves with `deleteWhenEmpty: true`.
- **Automations** (hidden when the bot has none): Lists each `config/automations/*.yaml`. Supported automations (`crazy-diamond`, `aerosmith`) provide an inherit-capable `default` model selector, and `crazy-diamond` lists configured `by_event` rows with delete and add controls. For `antigravity`, both `default` (when not inherited) and `by_event` rows support editing `fallbacks` and `minRemainingPercent`, and the header shows a fallback summary when effective defaults include fallbacks. Other automations appear as single quiet rows.
- **Server global defaults** (collapsed by default): Displays a one-line summary (including fallback chains and thresholds) in the header of the collapsible section. Expand it to add, edit, or remove `_orca/worker-models.yaml` entries across agents, including `antigravity` fallback settings.
- **Diff review and save**: Reset and preview buttons appear only on targets with unsaved edits. Pressing preview runs `preview` and shows a unified diff inside a compact `CodeView`. Pressing save runs `save` with optimistic SHA-256 locking and updates from the returned snapshot. Conflicts appear in a danger callout with a reload action.

## Tests

Run the pure logic suite directly with Node:

```bash
./orca/plugins/bot-config/tests/test-bot-config-plugin.sh
```

Run Orca's plugin checks on a host that ships the declarative plugin test runtime:

```bash
orca plugin validate orca/plugins/bot-config --json
orca plugin test orca/plugins/bot-config --json
orca plugin check orca/plugins/bot-config --json
```
