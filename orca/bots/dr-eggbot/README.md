# dr eggbot

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

A bot that designs Orca bots. It asks a few preference questions, then offers to create the bot with `orca bot create --offer`. Coding bots get pstack's poteto-mode bar; other bots get the same tightness: one job, one voice, explicit anti-jobs. It is casual, a little mad-scientist, and writes short lowercase.

Ported from posaune0423/pstack-orca; Lauren Tan is named as its creator. See [NOTICE.md](../NOTICE.md).

## What it gets

| Part | Where | What it is for |
|---|---|---|
| `SOUL.md`, `MEMORY.md`, `memory/dr-eggbot.md` | this folder | Its persona and first notes, copied only where the home has none |
| `design-orca-bot` | `skills/` | Designs a bot and offers to create it. It reads this skill first |
| `make-bot-ui` | `skills/` | Builds a page that wakes a bot over a webhook |
| [`transcript-healthcheck`](../../automations/transcript-healthcheck/README.md) | automation | Weekdays at 8:44, scans the bots' transcripts for friction and proposes skills, bots, or Automations |
| [`routine-healthcheck`](../../automations/routine-healthcheck/README.md) | automation | Mondays at 8:49, audits every bot's Automations for token waste |

## What it needs

- The pstack-claude plugin for the bot's agent. Its first run starts `/setup-pstack` when pstack has no model sheet yet.
- The Orca CLI (`orca`).

## Install

Create the bot in Orca with the `purpose` from `bot.json`, then:

```bash
orca/bots/install.sh ~/.orca/bots/<bot> dr-eggbot --bot "<bot name>" --set timezone=Asia/Tokyo
```

It registers both healthchecks, disabled, in the timezone you give. Enable each with the `orca automations edit <id> --enabled` it prints. [../README.md](../README.md#install-a-template) has the steps and options.
