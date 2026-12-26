# my-automation

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

TODO(template): say in one sentence what this Automation does for the owner of the bot.

- A precheck (no LLM) runs on a schedule and wakes the agent only when it finds work. TODO(template): say what it looks for.
- TODO(template): say what the agent does with it, what it writes outside the bot, and what it never does.

## Requirements

- Python 3 (standard library only)
- The Orca CLI (`orca`)

## Install

Create the bot in Orca first. Then run this with the bot's home and name as `orca bot list` shows it.

```bash
orca/automations/my-automation/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

It registers the Automation "My Automation" on the bot, disabled. See [the installer](../../README.md#install-an-automation) for what it writes and its options.

## Configuration

Edit `<bot home>/config/automations/my-automation.yaml`, or use Bot Config.

| Setting | Default | Meaning |
|---|---|---|
| `repositories` | none (required) | The `OWNER/REPO` list to look at |

## Enable the Automation

Run the precheck by hand first. It exits with `0` when it found work, `1` when there is nothing to do, and `10` when the config is wrong.

```bash
~/.orca/bots/<bot>/scripts/my-automation/automation-precheck.sh ~/.orca/bots/<bot>
orca automations edit <id> --enabled
```

## Tests

```bash
./orca/automations/my-automation/tests/test-my-automation.sh
```
