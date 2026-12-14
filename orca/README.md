# orca

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Parts for Orca bots, and bots made of them. An automation is a reusable part that a bot runs on a schedule or on an event. A bot template puts a persona, skills, and automations together.

| Folder | Holds |
|---|---|
| [`automations/<name>/`](./automations/) | One automation: `automation.json`, `prompt.md`, `skills/`, `scripts/`, `tests/`, `config.example.yaml`, and its README pair |
| [`bots/<name>/`](./bots/) | One bot template: `bot.json`, `SOUL.md`, `MEMORY.md`, its own `skills/`, and its README pair. [Install a template](./bots/README.md#install-a-template) |
| [`lib/`](./lib/) | The Python the automations share, and `install.py`, the one installer for automations and bots |

| Automation | What it does |
|---|---|
| [`aerosmith`](./automations/aerosmith/README.md) | Takes the tickets assigned to you on a Notion board and works them |
| [`crazy-diamond`](./automations/crazy-diamond/README.md) | Watches your open PRs and has workers handle new conflicts, CI failures, and comments |
| [`harvest`](./automations/harvest/README.md) | Finds where tracker tickets and GitHub issues and PRs disagree |
| [`routine-healthcheck`](./automations/routine-healthcheck/README.md) | Audits every bot's Automations for token waste |
| [`transcript-healthcheck`](./automations/transcript-healthcheck/README.md) | Scans the bots' transcripts for friction and proposes skills, bots, or Automations |

## Install an automation

Create the bot in Orca first. Each automation's `install.sh` takes the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/<name>/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

1. It checks `automation.json`, finds the bot, and looks for an Automation of the same name on it with `orca automations list`. It stops before it changes anything when an input is missing, the bot does not exist, or the bot has two Automations of that name.
2. It links each folder in `skills/` to `<bot home>/skills/<skill>`, links `scripts/` to `<bot home>/scripts/<name>`, and copies `config.example.yaml` to `<bot home>/config/<name>.yaml` when that file does not exist. It never replaces a file that is not its own link.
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

## Tests

```bash
./orca/lib/tests/test-orca-lib.sh
```

The installer's tests put `lib/tests/fake_orca.py` first on `PATH` as `orca` and never call the real Orca CLI.
