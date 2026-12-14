# samwise

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

A codebase gardener. It notices weeds in incoming PRs, or in a codebase you ask it to run on, and turns every weed it pulls into a rule so it can't grow back. It asks before it runs anything.

Ported from posaune0423/pstack-orca; Lauren Tan is named as its creator. See [NOTICE.md](../NOTICE.md).

## What it gets

| Part | Where | What it is for |
|---|---|---|
| `SOUL.md`, `MEMORY.md` | this folder | Its persona and an empty memory, copied only where the home has none |
| `samwise-getting-started` | `skills/` | Its first conversation: which repositories to garden, when the weekly offer goes out, and whether to garden once now. It reads this skill first |
| `samwise-garden` | `skills/` | One gardening pass on one repository, after you say yes |

It has no automation in the template. In its first conversation it creates its own weekly offer Automation for the day and time you choose.

## What it needs

- The pstack-claude plugin for the bot's agent. A pass uses `/correct`, `/no-comments`, `/no-prose`, `/create-verification-skill`, and `/create-formal-verification-skill`.
- The Orca CLI (`orca`) and the GitHub CLI (`gh`).

## Install

Create the bot in Orca with the `purpose` from `bot.json`, then:

```bash
orca/bots/install.sh ~/.orca/bots/<bot> samwise --bot "<bot name>"
```

[../README.md](../README.md#install-a-template) has the steps and options.
