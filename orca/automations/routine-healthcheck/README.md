# routine-healthcheck

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca bot audits every bot's scheduled and event Automations for token waste (too frequent, recurring on a long chat, noisy empty runs, dead or duplicate) and lists a fix for each. It reports to the bot's chat and stays quiet when there is nothing worth proposing.

It runs on Mondays at 8:49 (`49 8 * * 1`) in the timezone you give, with no precheck. The agent follows `skills/automation-healthcheck/SKILL.md` and never changes another bot or creates anything until you pick a proposal. It is a part of the [dr eggbot](../../bots/dr-eggbot/README.md) template, and any bot can run it.

Ported from posaune0423/pstack-orca under the MIT license. See [NOTICE.md](../../bots/NOTICE.md).

## Requirements

- The Orca CLI (`orca`).

## Install

Create the bot in Orca first. Then run this with the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/routine-healthcheck/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- Creates a link to this folder's skill at `<bot home>/skills/automation-healthcheck`.
- Registers the Automation "routine-healthcheck" on the bot, disabled, from `automation.json` and `prompt.md`. `--set schedule=<cron>` changes the schedule.
- Gives the same result however many times it runs, and reuses the bot's Automation of the same name instead of adding one. [The installer](../../README.md#install-an-automation) lists its options.

## Enable the Automation

Enable the Automation the install registered. The install printed its id, and `orca automations list` shows it too.

```bash
orca automations edit <id> --enabled
```
