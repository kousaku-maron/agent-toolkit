# Bot Config

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Orca desktop sidebar HTML panel that displays and edits the selected bot's `worker-models.yaml`, the settings and `worker_models` of each automation that defines them in `orca/automations/<name>/settings.py`, and server global defaults (`_orca/worker-models.yaml`) through [`orca/lib/bot_config_api.py`](../../lib/bot_config_api.py). The panel requires no build step, loads zero external network assets, and follows Orca's active `--orca-*` theme variables in both light and dark modes.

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

Each host records its detected bot workspaces (`workspaceId`, `displayName`, and directory basename). The panel subscribes to `workspace.changed` via `orca.on` and reads `workspace.readContext` on open:

- When the selected left-sidebar workspace matches a bot workspace on any host (by `workspaceId`, `displayName`, or cached snapshot), the panel focuses that host and bot. Switching between bots on the same host reuses the cached snapshot without re-running backend commands.
- When a non-bot workspace (or no workspace) is focused, the panel auto-selects a host with bots (skipping hosts whose cached snapshot has zero bots) and shows a compact bot switcher inside the header card.

The worker resolves the `orca` CLI binary on `ENOENT` in this order: `ORCA_CLI_COMMAND` (if set), `orca` on `PATH`, `/opt/homebrew/bin/orca`, `/usr/local/bin/orca`, `$HOME/.local/bin/orca` (if `HOME` is set), and `/Applications/Orca.app/Contents/Resources/bin/orca`.

On each host:
- **Runner workspace priority**: (1) an open `dark-factory` workspace (matched by `project`/`repo`, `name`/`displayName`, or `projectId`/`repoId`), (2) an open bot-folder workspace (`botHome: true`, `/.orca/bots/`, or `\.orca\bots\`), (3) the first open workspace on that host.
- **`bot_config_api.py` path priority**: (1) `apiScriptPath` from plugin settings, (2) a `dark-factory` project/repo path on the same host (preferring repos where `hiddenAt` is unset or `null`), (3) a `dark-factory` workspace/worktree path on the same host, (4) a runtime symlink fallback walking parent directories from `$HOME/.config/pstack-out-of-tree`.
- **Default target host priority**: (1) remote host (`ssh:` or `env:`) with a bot folder and resolved script path, (2) local host with a bot folder and resolved script path, (3) any host with a bot folder, (4) remote host with `dark-factory`, (5) local host with `dark-factory`, (6) any remaining host.

## Usage

All backend calls run one at a time through a temporary background terminal (`terminal.create` -> `terminal.read` -> `terminal.close` in `finally`). For `cli-env` hosts, the worker runs `orca terminal create --environment <id>`, `orca terminal read --environment <id> --limit 2000` (paging with `--cursor` from `oldestCursor` / `nextCursor` when output is limited), and `orca terminal close --environment <id> --tab` in `finally`. Payloads are passed as UTF-8 Base64 via `--payload-b64`, and responses are decoded from `--framed` gzip-compressed, 76-char-wrapped Base64 output after stripping ANSI escapes and PTY line wraps. If `<<<ORCA_BOT_CONFIG_END>>>` appears without `<<<ORCA_BOT_CONFIG_BEGIN>>>`, the worker fails immediately instead of waiting for the 75-second timeout.

The panel uses Orca's native grouped-row settings layout with three sections:

- **Header card**: Selected bot name, agent badge, server label, and refresh button (spins while loading). When a non-bot workspace is active, a bot switcher appears inside the header card.
- **Server (`_orca/worker-models.yaml`)**: Displays only configured agents as grouped rows (`Claude`, `Codex`, `Antigravity`, or custom agent ids). Click `+` in the section header to add an unconfigured agent through the selector modal, click any row to edit it, or hover a row and click `×` to remove and save immediately. When nothing is configured, no empty card or placeholder row is shown.
- **Bot (`<bot>/config/worker-models.yaml`)**: Uses the exact same grouped-row UI and `+` / hover `×` actions as Server. Adding an agent creates the YAML file when absent, and removing the last remaining agent saves with `deleteWhenEmpty: true` to delete the file.
- **Automations (`<bot>/config/automations/*.yaml`)**: Hidden when the bot has no automations. Each automation with a `settings.py` renders as its own named group card with typed controls derived from `settingsSchema`: boolean toggle switches that save immediately, enum rows (`auto`/`ask`, `notify`/`ignore`, actions, masters) that open a compact selection modal, where a `crazy-diamond` action also takes `skill:` plus a skill name you type (a saved value that is not allowed stays as it is, marked in red, until you pick another), number and string rows that open a compact edit modal (showing a subtle `Default` hint when omitted from YAML), string-list rows with inline `+` addition and hover `×` deletion, and integer-map rows (such as `crazy-diamond`'s `round_limits.comment.overrides`) with per-entry rows (click to edit count, hover `×` to remove) and a `+` modal to add a normalized login and positive limit. A setting that takes the value of another key while the YAML does not have it, such as `crazy-diamond`'s two `wont_fix_allowed` rows, shows that value, and its modal has a choice that takes the key out of the YAML again. For an automation that takes `worker_models`, its rows (`default`, and `by_event` for `crazy-diamond`) appear inside the same group card and open the model selector modal; `+` in the group header adds an unconfigured scope/agent and hover `×` deletes it (removing the `worker_models` block when empty). Nested settings no control can edit (such as `harvest`'s `hooks`, the rest of `crazy-diamond`'s `replies`, and `hierophant-green`'s `slack.workspaces`) stay in the YAML file, and saving keeps them. Other automations stay as quiet read-only rows.
- **In-place selector modal**: Clicking any row or `+` button opens an overlay modal with search filtering by model name or ID, a checkmark on the selected model, out-of-catalog existing values pinned at the top with a warning badge, a segmented Effort selector when `supportsEffort: true` and the model exposes efforts, and (for `antigravity` only) ordered quota `fallbacks` management plus a `minRemainingPercent` threshold selector (`5%` default, or `10%`, `15%`, `20%`, `30%`, `50%`). The percentage is what remains of the weekly or the 5-hour quota, whichever is lower; below it, the next candidate is used, and the modal says so under the selector. Saving executes `save` with optimistic SHA-256 locking directly from the modal; conflicts and validation errors stay inline inside the modal without closing it. Escape and backdrop clicks close the modal except while saving.

## Tests

Run the pure logic suite directly with Node (covers `core.ts`, `domain.js`, `panel-state.js`, and `worker` transport helpers):

```bash
./orca/plugins/bot-config/tests/test-bot-config-plugin.sh
```

Check that every automation in `orca/automations/` gets its own card, and that each key of its `config.example.yaml` has a field or a reason to have none. A pull request that adds an automation or a config key runs this test:

```bash
./orca/automations/tests/test-bot-config-forms.sh
```

Validate the plugin manifest and static files with the Orca CLI:

```bash
orca plugin validate orca/plugins/bot-config --json
```
