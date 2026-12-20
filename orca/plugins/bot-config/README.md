# Bot Config

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Orca desktop sidebar plugin that inspects and edits bot `worker-models.yaml` files and supported automation `worker_models` blocks (`crazy-diamond` and `aerosmith`) through [`orca/lib/bot_config_api.py`](../../lib/bot_config_api.py).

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

## Automatic host and script resolution

The plugin discovers hosts from two sources without adding any new capability to `orca-plugin.json`:

1. **Host API (`host-api`)**: Groups open workspaces from `workspace.list()` by host (treating empty or `null` `hostId` as `local`) and combines them with `project.list()`. Hosts that only appear in `project.list()` with no open workspace are skipped because `terminal.create` needs a `workspaceId`.
2. **Paired remote Orca servers (`cli-env`)**: Runs `orca environment list --json` and, for each environment, queries `orca repo list --environment <id> --json` and `orca worktree ps --environment <id> --limit 50 --json` in parallel. Each environment is exposed as `env:<id>` with its display name as the selector label. If `environment list` fails, discovery logs a warning and falls back to `host-api` hosts. If one environment query fails, healthy environments are still returned.

The worker resolves the `orca` CLI binary on `ENOENT` in this order: `ORCA_CLI_COMMAND` (if set), `orca` on `PATH`, `/opt/homebrew/bin/orca`, `/usr/local/bin/orca`, `$HOME/.local/bin/orca` (if `HOME` is set), and `/Applications/Orca.app/Contents/Resources/bin/orca`.

On each host:
- **Runner workspace priority**: (1) an open `agent-toolkit` workspace (matched by `project`/`repo`, `name`/`displayName`, or `projectId`/`repoId`), (2) an open bot-folder workspace (`botHome: true`, `/.orca/bots/`, or `\.orca\bots\`), (3) the first open workspace on that host.
- **`bot_config_api.py` path priority**: (1) `apiScriptPath` from plugin settings, (2) an `agent-toolkit` project/repo path on the same host (preferring repos where `hiddenAt` is unset or `null`), (3) an `agent-toolkit` workspace/worktree path on the same host, (4) a runtime symlink fallback walking parent directories from `$HOME/.config/pstack-out-of-tree`.
- **Default target host priority**: (1) remote host (`ssh:` or `env:`) with a bot folder and resolved script path, (2) local host with a bot folder and resolved script path, (3) any host with a bot folder, (4) remote host with `agent-toolkit`, (5) local host with `agent-toolkit`, (6) any remaining host.

When only one host is available, the server selector stays hidden. When two or more hosts are available, the panel shows a target server selector displaying the environment name for `env:` hosts.

## Usage

All backend calls run one at a time through a temporary background terminal (`terminal.create` -> `terminal.read` -> `terminal.close` in `finally`). For `cli-env` hosts, the worker runs `orca terminal create --environment <id>`, `orca terminal read --environment <id> --limit 2000`, and `orca terminal close --environment <id> --tab` in `finally`. Payloads are passed as UTF-8 Base64 via `--payload-b64`, and responses are decoded from `--framed` Base64 output after stripping ANSI escapes and PTY line wraps.

- **Worker models tab**:
  - Edit global defaults (`_orca/worker-models.yaml`) with Select controls. Agents with `supportsEffort: true` show Model and Effort selects (hiding Effort when the chosen model has no efforts); agents with `supportsEffort: false` (`antigravity`) show only the flattened Model select. Existing values outside the catalog stay selectable with a warning badge.
  - Edit per-bot overrides (`<bot>/config/worker-models.yaml`). Turning the override switch off previews and saves with `deleteWhenEmpty: true`.
  - Inspect resolved effective values (`agent / model / effort / source`) for every bot.
- **Automations tab**:
  - Select a bot to list its `config/automations/*.yaml` files.
  - Edit `default` on supported automations (`crazy-diamond`, `aerosmith`), and `by_event` entries on `crazy-diamond`. Other automations appear read-only.
- **Preview before save**:
  - Press the preview button to run `preview` and inspect the target path and unified diff.
  - Press the save button to run `save` with optimistic SHA-256 locking and refresh from the returned snapshot. If the file changed externally, the panel shows a conflict notice and prompts you to reload.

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
