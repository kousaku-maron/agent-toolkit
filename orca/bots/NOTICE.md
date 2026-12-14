# Notice

The bot templates in this folder, and the two automations `routine-healthcheck` and `transcript-healthcheck`, are ported from [posaune0423/pstack-orca](https://github.com/posaune0423/pstack-orca) at commit [`807086a07d63d87a13051a4a382e380f6e8b4485`](https://github.com/posaune0423/pstack-orca/tree/807086a07d63d87a13051a4a382e380f6e8b4485), under the MIT license below.

The templates' source metadata names Lauren Tan as the creator of both bots, dr eggbot and samwise. The upstream `docs/NOTICE.md` credits Lauren Tan (poteto) for pstack, and Asuma Yamada for the Orca adaptations, packaging, and build and install tools "under MIT"; upstream's `LICENSE` names only Lauren Tan. pstack itself is not copied here: the bots need the pstack-claude plugin installed for their agent.

Upstream's `docs/NOTICE.md` also says that the bot recipes it archived from a bot listing service "declare no license", and its recipe list includes dr eggbot and samwise. Their `SOUL.md`, `MEMORY.md`, and memory text came from those recipes. Upstream ships them in its MIT-licensed repository, and this port keeps that license and the credits above; upstream makes no other license statement for them.

## Files

| Here | Upstream |
|---|---|
| `orca/bots/dr-eggbot/SOUL.md` | `bots/dr-eggbot/SOUL.md` |
| `orca/bots/dr-eggbot/MEMORY.md` | `bots/dr-eggbot/MEMORY.md` |
| `orca/bots/dr-eggbot/memory/dr-eggbot.md` | `bots/dr-eggbot/memory/dr-eggbot.md` |
| `orca/bots/dr-eggbot/skills/make-bot-ui/SKILL.md` | `bots/dr-eggbot/skills/make-bot-ui/SKILL.md` |
| `orca/bots/dr-eggbot/skills/design-orca-bot/SKILL.md` | `skills/design-orca-bot/SKILL.md` |
| `orca/bots/dr-eggbot/bot.json` | `bots/dr-eggbot/template.json` (rewritten) |
| `orca/bots/samwise/SOUL.md` | `bots/samwise/SOUL.md` |
| `orca/bots/samwise/MEMORY.md` | `bots/samwise/MEMORY.md` |
| `orca/bots/samwise/skills/samwise-getting-started/SKILL.md` | `skills/samwise-getting-started/SKILL.md` |
| `orca/bots/samwise/skills/samwise-garden/SKILL.md` | `skills/samwise-garden/SKILL.md` |
| `orca/bots/samwise/bot.json` | `bots/samwise/template.json` (rewritten) |
| `orca/automations/routine-healthcheck/skills/automation-healthcheck/SKILL.md` | `skills/automation-healthcheck/SKILL.md` |
| `orca/automations/routine-healthcheck/prompt.md` | `bots/dr-eggbot/automations/routine-healthcheck.md` |
| `orca/automations/routine-healthcheck/automation.json` | `bots/dr-eggbot/template.json`, `automations[1]` (rewritten) |
| `orca/automations/transcript-healthcheck/skills/transcript-healthcheck/SKILL.md` | `skills/transcript-healthcheck/SKILL.md` |
| `orca/automations/transcript-healthcheck/prompt.md` | `bots/dr-eggbot/automations/transcript-healthcheck.md` |
| `orca/automations/transcript-healthcheck/automation.json` | `bots/dr-eggbot/template.json`, `automations[0]` (rewritten) |

## Changes from upstream

The text is upstream's except for these changes.

1. Each ported `SKILL.md` drops its first paragraph, which told the agent to read upstream's runtime adapter (`docs/harness/runtime.md`). That adapter is not ported; the pstack-claude plugin maps its own tools.
2. Both `SOUL.md` files say `pstack (the pstack-claude plugin)` instead of `pstack (published plugin 9717366)`, and `Use pstack's skills, such as /pstack:poteto-mode,` instead of `Use skills from <pstack>/skills/`. Upstream's installer filled `<pstack>` with its own checkout.
3. `design-orca-bot/SKILL.md`, step 1 of "Fresh install", runs `/setup-pstack` "when this runtime has no pstack model sheet yet" instead of "when `~/.config/pstack-orca/models.json` is missing", a file only upstream writes.
4. Each `prompt.md` keeps only the paragraph that starts with "Run `skills/...`". The other lines of the upstream file (the cron summary, "Schedule:", "If this routine is missing after template import...", "Fires on:", and "Ask the importing user for:") became `trigger`, `timezone`, and `inputs` in `automation.json`, and the installer registers the Automation.
5. `template.json` became `bot.json` in this repository's schema. `name`, `purpose`, `skills`, the automations' names and cron schedules, `gettingStarted`, the pstack requirement, and the creator are kept. The avatar, the published title, the published listing's URL, the plugin's id and description, and `includePstack` are dropped.
6. The skills `design-orca-bot`, `samwise-garden`, and `samwise-getting-started` moved from upstream's shared `skills/` into the one bot that uses each. `automation-healthcheck` and `transcript-healthcheck` moved into the automations that run them.

## License

```text
MIT License

Copyright (c) 2026 Lauren Tan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
