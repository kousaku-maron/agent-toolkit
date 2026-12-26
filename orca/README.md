# orca

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Parts for Orca bots. An automation is a reusable part that a bot runs on a schedule or on an event.

| Folder | Holds |
|---|---|
| [`automations/<name>/`](./automations/) | One automation: `automation.json`, `prompt.md`, `skills/`, `scripts/`, `tests/`, `config.example.yaml`, and its README pair |
| [`lib/`](./lib/) | The Python the automations share, and `install.py`, the one installer |
| [`plugins/bot-config/`](./plugins/bot-config/README.md) | Orca desktop sidebar plugin that edits bot and automation worker model configs via `bot_config_api.py` |

| Automation | What it does |
|---|---|
| [`aerosmith`](./automations/aerosmith/README.md) | Takes the tickets assigned to you on a Notion board and works them |
| [`crazy-diamond`](./automations/crazy-diamond/README.md) | Watches your open PRs and has workers handle new conflicts, CI failures, and comments |
| [`harvest`](./automations/harvest/README.md) | Finds where tracker tickets and GitHub issues and PRs disagree, and fixes a ticket's status when you allow it |
| [`hierophant-green`](./automations/hierophant-green/README.md) | Answers every new message in a Slack thread you register with a command, until its deadline |
| [`moody-blues`](./automations/moody-blues/README.md) | Has a worker in a separate context, told not to change code, verify your open PRs, and records proven failures as immutable artifacts |

## Install an automation

Create the bot in Orca first. Each automation's `install.sh` takes the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/<name>/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

1. It checks `automation.json`, finds the bot, and looks for an Automation of the same name on it with `orca automations list`. It stops before it changes anything when an input is missing, the bot does not exist, or the bot has two Automations of that name.
2. For each folder in `skills/`, it writes `<bot home>/skills/<skill>/SKILL.md` as a real file in a real folder, because Orca offers a bot only those skills, not links. The file holds the skill's frontmatter and tells the agent to read the skill's `SKILL.md` in this checkout. A pull brings new skill text with no reinstall. After a frontmatter change, such as a new `description`, run `install.sh` again to rewrite the file. It links `scripts/` to `<bot home>/scripts/<name>`, and copies `config.example.yaml` to `<bot home>/config/automations/<name>.yaml` when that file does not exist. It never replaces a file that it did not write or link.
3. With no Automation of that name, it creates one with `orca automations create --bot <bot> ... --disabled`. Enable it after you check the precheck by hand: `orca automations edit <id> --enabled`.
4. With one, it reuses it and changes nothing. It prints each setting that differs from `automation.json`.

Run it again and nothing changes.

| Option | Does |
|---|---|
| `--set <input>=<value>` | Gives an input, such as `timezone` or `schedule`. Run in a terminal, it asks for each input that has no default. Run anywhere else, it stops and names the `--set` to add |
| `--name "<name>"` | Reuses the bot's Automation of this name, such as one you made by hand, instead of the name in `automation.json`. Pass it on every later install too |
| `--update` | Edits the reused Automation's settings that differ from `automation.json`. An input you do not pass keeps its saved value. It never enables or disables the Automation |
| `--dry-run` | Prints what it would link, copy, create, or edit, and changes nothing |

To check what an install would do to an Automation you made by hand, run it with `--name "<its name>" --dry-run` first.

## automation.json

```json
{
  "name": "harvest",
  "displayName": "Harvest",
  "trigger": {"schedule": "{schedule}"},
  "timezone": "{timezone}",
  "precheck": {"command": "{home}/scripts/harvest/automation-precheck.sh {home}", "timeoutSeconds": 300},
  "runsIn": "new",
  "resultsTo": "none",
  "inputs": {
    "schedule": {"description": "when the precheck runs", "default": "*/15 * * * *"},
    "timezone": {"description": "the IANA timezone the schedule is in, such as Asia/Tokyo"}
  }
}
```

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | The folder's name |
| `displayName` | yes | The Automation's name on the bot. The installer finds an existing Automation by it |
| `trigger` | yes | Exactly one of `schedule` (a 5-field cron expression, or an RRULE such as `FREQ=DAILY;BYHOUR=9;BYMINUTE=0`; a preset such as `hourly` is refused, because Orca stores it as an RRULE that would never match) or `on` (a list of event rules such as `"github.pr_opened in={repository} from=me"`) |
| `timezone` | no | The IANA timezone of the schedule. Without it, Orca uses the host's clock |
| `precheck` | no | `command`, and `timeoutSeconds` (Orca's default is 60, at most 600) |
| `runsIn` | no | `new` (default), `chat`, or `chat:<id>` |
| `resultsTo` | no | `chat` (default), `thread`, `none`, or `channel:<channel>` |
| `inputs` | no | What the installer asks for: `description`, and `default` when there is one |

`prompt.md`, beside it, is the Automation's prompt. `displayName`, `trigger`, `timezone`, and `precheck.command` may hold `{home}` (the bot's home), `{bot}` (the bot's name), and `{<input>}`. The installer quotes the values it puts in `precheck.command`. Every input must be used, and every placeholder must be an input or `{home}` or `{bot}`. `orca/lib/tests/test_install.py` checks each `automation.json` in this folder.

## Worker models

`orca/lib/worker_model.py` resolves the worker model and reasoning effort for one coding agent.

Put top-level coding agent IDs in `<bots_root>/_orca/worker-models.yaml` and `<bot_home>/config/worker-models.yaml`. Do not wrap them in an `agents:` key.

```yaml
antigravity:
  model: gemini-helium-xhigh
  fallbacks:
    - claude-opus-5-5-high
    - claude-sonnet-5-5-high
  min_remaining_percent: 5

claude:
  model: claude-opus-5-6
  effort: high
```

Each agent entry accepts `model`, `effort`, `fallbacks`, and `min_remaining_percent`. `model` is required and must be a non-empty string. `effort` is optional. Omit `effort` when you do not want to pass it, because `effort:` or an empty string fails validation. Because `yaml_subset.py` reads bare words as strings, do not write `effort: null`.

`fallbacks` and `min_remaining_percent` are supported only for `antigravity`. `fallbacks` is a non-empty list of unique fallback model IDs (block `- item` or inline `[a, b]`), none equal to `model`. `min_remaining_percent` requires `fallbacks` and must be an integer from `0` to `100` (default `5`). When `fallbacks` is set and the primary model belongs to a known quota group (`gemini-*` -> `Gemini Models`, `claude-*`/`gpt-*` -> `Claude and GPT models`), `worker_model.py` runs `agy usage --json` (overridable via `AGY_CLI_COMMAND`, 20s timeout, at most once per process). Each group has a weekly and a 5-hour quota, and `min_remaining_percent` is compared with whichever has less left: when either the weekly or the 5-hour quota falls below it, the next candidate is used. It evaluates `[model, *fallbacks]` in order, selecting the first candidate whose group has at least `min_remaining_percent` remaining (or whose prefix is not in a known group). If every known candidate is below the threshold, it picks the highest remaining percent (ties keep the earliest candidate). Missing CLI, errors, timeouts, invalid JSON, or missing primary quota group fail open and keep `model`; a fallback whose group is missing is skipped. Each prints one line with the reason on stderr, and stdout keeps its format. When a fallback is chosen, `--format json` adds `"fallback_used": true` and `"primary_model"`.

Resolution checks these layers in order and returns the first match:

1. Caller override (`override`)
2. `<bot_home>/config/worker-models.yaml` (`bot`)
3. `<bots_root>/_orca/worker-models.yaml` (`global`)
4. Agent ID only, with `model` and `effort` unset (`default`)

The winning layer replaces `model`, `effort`, `fallbacks`, and `min_remaining_percent` as one set. It never inherits fields from a lower layer. Every existing YAML file is loaded and validated on each call, so a broken lower file fails even when a higher layer matches. Missing, empty, and comment-only files are skipped.

```bash
python3 orca/lib/worker_model.py --home <bot_home> --format shell
```

| Option | Default | Meaning |
|---|---|---|
| `--home DIR` | `.` | The bot home directory |
| `--bots-root DIR` | `ORCA_BOTS_ROOT`, else parent of `--home` | Directory that contains `_orca/worker-models.yaml` |
| `--agent ID` | `agent` in `<home>/bot.json` | Coding agent ID |
| `--override-model ID` | none | Override model ID |
| `--override-effort LEVEL` | none | Override reasoning effort. Requires `--override-model` |
| `--no-quota-check` | off | Skip calling `agy usage --json` and keep the primary model |
| `--format shell\|args\|json` | `shell` | Print shell-quoted flags, one argument per line, or JSON |

From Python, import `resolve_worker_model` and `format_worker_start_args`:

```python
from worker_model import format_worker_start_args, resolve_worker_model

resolved = resolve_worker_model("claude", bot_home="<bot_home>")
args = format_worker_start_args(resolved)
```

## PR artifacts

`orca/lib/pr_artifact.py` publishes or updates a Markdown report on a GitHub Pull Request Artifact through the standard `gh` CLI, with no extension required:

```python
from pr_artifact import publish_pr_artifact

publish_pr_artifact(
    "example-org/example-app",
    42,
    "verification-report",
    "# Verification Report\n",
    commit_oid="0123456789abcdef0123456789abcdef01234567",
)
```

It validates `repo` (`OWNER/REPO`, no `.` or `..` segments), `pr_number` (positive `int`, not `bool`), `identifier` (`^[A-Za-z0-9._-]+$`, not `.`/`..`, not ASCII digits only), non-empty `body`, and optional `commit_oid` (7 to 64 hex characters, normalized to lowercase and omitted from the payload when `None`). It runs `gh api --method PUT /repos/{owner}/{repo}/pulls/{pull_number}/artifacts/{identifier} --input -` with `{"type": "generic", "body": ...}` on stdin and raises `PrArtifactError` on validation errors, non-zero exits, timeouts, or missing binaries. `read_pr_artifact(repo, pr_number, identifier, commit_oid)` returns the body published on that commit, or `None`. It also provides `escape_md_cell` for Markdown tables. The Japanese text of both reports is in `orca/lib/verification_text.py`, and `orca/lib/verification_artifacts.py` reads the saved verifications and numbers their findings for both. `moody-blues` (`verification-report`) and `crazy-diamond` (`verification-triage`) call it only when `publish_pr_artifact: true`.

## Bot config API

`orca/lib/bot_config_api.py` is a JSON CLI that reads, previews, and atomically writes global, per-bot, and automation worker model configs (`crazy-diamond`, `aerosmith`, and `moody-blues`) as well as automation-specific settings (`harvest`, `crazy-diamond`, `aerosmith`, `hierophant-green`, and `moody-blues`). It reuses `worker_model.py`, `yaml_subset.py`, and each automation's config parser.

```bash
python3 orca/lib/bot_config_api.py snapshot --bots-root <bots_root> [--orca-cmd <cmd>] [--skip-catalog] [--framed]
python3 orca/lib/bot_config_api.py preview --bots-root <bots_root> [--payload-file <path> | --payload-b64 <base64>] [--skip-catalog] [--framed]
python3 orca/lib/bot_config_api.py save --bots-root <bots_root> [--orca-cmd <cmd>] [--payload-file <path> | --payload-b64 <base64>] [--skip-catalog] [--framed]
```

| Subcommand | Does |
|---|---|
| `snapshot` | Reads `_orca/worker-models.yaml`, every bot directory with `bot.json`, `config/automations/*.yaml` (including `settings`, `settingsExplicitKeys`, `settingsSchema`, and `settingsError` for the four known automations), effective resolutions (without calling `agy usage`), and model catalogs from `orca agent models --agent <id> --json`. For `antigravity`, it expands each effort variant into a flat `<model>-<effort>` entry with `supportsEffort: false`, and exposes configured `fallbacks` and `minRemainingPercent` on agent entries and `effective` objects (omitted when unset). |
| `preview` | Validates a payload and returns a unified diff without writing any file. |
| `save` | Validates a payload, writes through a temporary file with `fsync` and `os.replace` (or unlinks when deleting), and returns the updated snapshot. |

Pass `--framed` to compress the compact UTF-8 JSON output with `gzip` (`compresslevel=6, mtime=0`), encode it as Base64 wrapped at 76 characters per line, and wrap it between `<<<ORCA_BOT_CONFIG_BEGIN>>>` and `<<<ORCA_BOT_CONFIG_END>>>` lines for PTY transport. For `preview` and `save`, pass the JSON payload with `--payload-file`, `--payload-b64`, or stdin.

| Target kind | Path | Payload fields |
|---|---|---|
| `global_worker_models` | `<bots_root>/_orca/worker-models.yaml` | `expectedSha256`, `agents` |
| `bot_worker_models` | `<bots_root>/<botDir>/config/worker-models.yaml` | `expectedSha256`, `agents`, optional `deleteWhenEmpty` |
| `automation_worker_models` | `<bots_root>/<botDir>/config/automations/<automation>.yaml` | `expectedSha256`, `workerModels` |
| `automation_settings` | `<bots_root>/<botDir>/config/automations/<automation>.yaml` | `expectedSha256`, `patch` |

Every edit requires `expectedSha256` (`null` when expecting the file to be absent). A SHA-256 mismatch returns `ok: false` with `code: "conflict"` and writes nothing. In JSON payloads, `antigravity` entries accept `fallbacks` (non-empty array of unique strings differing from `model`, or `null` to clear) and `minRemainingPercent` (integer `0..100` requiring `fallbacks`, or `null` to clear), rendered in YAML as block-style `fallbacks:` and `min_remaining_percent:`. Path traversal, symlink escapes outside `--bots-root`, `effort` on `antigravity`, `fallbacks` or `minRemainingPercent` on other agents, and YAML or parser errors return `ok: false` with `code: "validation_error"` and write nothing. Editing `automation_worker_models` updates, inserts, or removes only the top-level `worker_models:` block and preserves other keys and comments. Editing `automation_settings` updates only the dotted keys in `patch` (including `crazy-diamond`'s `round_limits` and `int_map` field `round_limits.comment.overrides`, normalizing GitHub logins with `[bot]` stripped and removing the key when empty unless it has a trailing comment; clearing `crazy-diamond`'s `verifier_artifacts_dir` or `moody-blues`'s `path_globs` or `crazy_diamond_outlook` removes it the same way), preserves comments, unknown keys, complex blocks, and `worker_models:`, and validates the resulting YAML with the target automation's parser before writing.

## Tests

```bash
./orca/lib/tests/test-orca-lib.sh
```

The installer's tests put `lib/tests/fake_orca.py` first on `PATH` as `orca` and never call the real Orca CLI.
