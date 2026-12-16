# aerosmith

![A radar-guided propeller plane drops a ticket card by parachute onto one glowing laptop](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot takes the tickets assigned to you on a Notion kanban board and works them.

Like the stand Aerosmith, whose carbon dioxide radar finds its targets, it finds the tickets that are yours.

- A precheck (no LLM) looks at the board on a schedule for new tickets and for changes to tickets in progress. It gives each new ticket one label ([Labels](#labels)).
- The Automation's agent wakes only when there is work to do. It follows `skills/aerosmith/SKILL.md` and, as the label's behavior says, reproduces, fixes, and opens a draft PR.
- At most `max_parallel_workers` reproduce-and-fix workers (default 2) run at once. Each worker's `/capture` starts a browser, so the limit keeps the machine responsive. Tickets over the limit wait as "queued for reproduction" and start oldest first when a worker frees up.
- An Orca item is created only for a ticket whose worker starts, and for a precheck stop. The agent never asks the owner how to classify a ticket.
- For each piece of worker output, the agent adds one heading at the end of the ticket body, with before-and-after images or videos of the reproduction and fix, and the PR link. It never changes the original body.

The bot connects to Notion through Codex's Notion connector, without running a model (`../../lib/codex_connector`). It can call only `notion.fetch`, `notion.query-data-sources`, `notion.notion-get-version-changes`, `notion.notion-update-page`, and `notion.notion-create-file-upload`. The only write is an append (`insert_content`) to the end of the body of the one in-progress ticket whose worker is running, at most once per worker run. Images and videos (20 MiB each at most; any other file is refused) are uploaded to Notion with `notion-create-file-upload` and placed in the append. An append that contains tags that move pages or databases (such as `<page>`) is also refused.

## Labels

Each new ticket gets one of the `labels` in the config, and that label's `action` decides what happens. There are four default labels.

| Label | Meaning | action | Behavior |
|---|---|---|---|
| `bug` | Defect | `fix` | Queue for reproduction; a worker reproduces it twice with `/capture`, fixes it, confirms the fix, and opens a PR |
| `improvement` | Improvement | `improve` | Queue for reproduction; a worker records the current behavior, changes it, records the result, and opens a PR |
| `feature` | New feature | `skip` | Record only. No item and no write to Notion |
| `verification` | Verification (work whose goal is not a code change) | `skip` | Same as above |

You can change the label names, descriptions, and `action`s in the config. The comments in `config.example.yaml` show how.

With `jev.enabled` set to `true`, the precheck has Jev (typesafe's judging model) pick the label. The precheck records a ticket with a `skip` label and stops there, so the agent does not wake. When Jev returns an error, times out, or answers with a label the config does not have, the precheck passes that ticket and the rest of that run's tickets on unclassified, and the agent picks one of the same labels. With `jev.enabled` set to `false` (the default), the agent picks the label for every ticket.

With Jev on, each ticket's title and body are sent to typesafe.

Put the API key in `jev.api_key_file` (default `~/.config/typesafe/api-key`). If Jev is on and the key is missing, the precheck stops with exit code 15.

## Requirements

- Python 3 (standard library only)
- Codex CLI, logged in under the `CODEX_HOME` the bot uses, with Notion connected.
- The Orca CLI (`orca`) and the GitHub CLI (`gh`)

## Install

Create the bot in Orca first. Then run this with the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/aerosmith/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- Writes `<bot home>/skills/aerosmith/SKILL.md`, which sends the agent to this folder's `skills/aerosmith/SKILL.md`, and links `<bot home>/scripts/aerosmith` to this folder's `scripts/`.
- Copies `config.example.yaml` to `<bot home>/config/aerosmith.yaml` if that file does not exist.
- Registers the Automation "Work Notion tickets" on the bot, disabled, from `automation.json` and `prompt.md`: every 30 minutes in the timezone you give, a 120-second precheck (the precheck starts Codex several times), and `--results-to none`. `--set schedule=<cron>` changes the schedule.
- Gives the same result however many times it runs. It never writes where a file other than its link already exists, and it reuses the bot's Automation of the same name instead of adding one. [The installer](../../README.md#install-an-automation) lists its options.

## Configuration

Edit `<bot home>/config/aerosmith.yaml`. The comments in `config.example.yaml` explain each key.

Check the Codex connector's name and workspace with this command.

```bash
cd ~/.orca/bots/<bot>
python3 scripts/aerosmith/notion_codex_adapter.py --home . raw links notion
```

After you check them, record the baseline.

```bash
python3 scripts/aerosmith/precheck.py --home . --baseline
```

The baseline records every matching ticket assigned to the owner now as "do not process". The bot then picks up only tickets that appear after it.

- A baseline ticket is never treated as new, even if its assignee or status changes later.
- A ticket that `include` and `exclude` filtered out does not go into the baseline. If it matches the filters later, the bot picks it up as new.
- You can run it any number of times. Each run adds matching tickets not yet recorded to the baseline and leaves recorded tickets alone. Use it also when you decide not to process a batch of tickets assigned at once.

While there is no baseline and no recorded ticket, the precheck picks up nothing and stops with exit code 14.

After you record the baseline, run the precheck by hand.

```bash
python3 scripts/aerosmith/precheck.py --home .
```

| Exit code | Meaning |
|---|---|
| 0 | Wrote `state/aerosmith/pending.json` |
| 1 | Nothing to do, or a run is in progress |
| 10 | Config error |
| 11 | Codex has no Notion connector, or its name or workspace differs |
| 12 | The data source lacks a property, or a property has the wrong type |
| 13 | The adapter or Codex failed, or Notion said there are more tickets than it returned and gave no cursor to read them |
| 14 | No baseline yet (run `--baseline` first) |
| 15 | `jev.enabled` is `true` but `jev.api_key_file` holds no API key |

When it stops with 10 or above, the reason stays in `state/aerosmith/stop.json`.

### Settings that limit volume

| Setting | Default | Meaning |
|---|---|---|
| `max_parallel_workers` | 2 | How many reproduce-and-fix workers run at once. While the limit is reached, `fix` and `improve` tickets are recorded as "queued for reproduction" and start oldest first on the next run after a worker finishes. `workers` in `pending.json` shows how many are running, how many are waiting, and how many can start now |
| `notion.include` | none | A list of values per property name. Picks up only tickets that have one of the listed values in every property given |
| `notion.exclude` | none | A list of values per property name. Never picks up a ticket that has one of the listed values in any property given |

In `include` and `exclude`, the value `""` means empty. For example, `Priority: [""]` under `exclude` skips tickets with no priority. When a property name is not in the data source, the precheck stops with exit code 12.

When a worker stops without finishing, stop its ticket with `state.py mark <id> stopped` to free its slot.

A ticket the agent took but left in progress with no item and not queued counts as unfinished, and the next run picks it up again.

A ticket whose status is in development or in review and that has a PR falls under the stop conditions "someone else is already fixing it" or "an existing PR may fix it".

## Enable the Automation

Once the precheck runs by hand as [Configuration](#configuration) shows, enable the Automation the install registered. The install printed its id, and `orca automations list` shows it too.

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` wakes the agent only when there is work to do or when it has newly stopped. The agent puts the stop reason once on an item linked to `state/aerosmith/stop.json`; for exit code 14 (no baseline yet) it asks whether to record the baseline. While it stays stopped for the same reason, it does not wake the agent.

`--results-to none` keeps run results out of the bot's home and chat, so the agent's final message reaches no one and it ends every run with `NO_REPLY`. It writes to you only on Orca items, one per ticket. It finds a case's item again with `orca bot item list --link <ticket URL>` before it adds one, so a new run on the same case writes to the same item. A worker's result, with its PR link, is a comment on the ticket's item. When you have something to check or decide (a question a worker could not settle, a stop), the item turns Needs you with a question and options. A run with nothing for you writes nothing.

## Replace the adapter

Set `adapter` to an executable's path (relative to the bot's home is fine) to use it instead of the bundled Codex adapter. It is called as `<adapter> --home DIR <op>`, with JSON input on stdin and JSON output on stdout.

| op | Input | Output |
|---|---|---|
| `accounts` | none | `{"accounts": [{"name", "workspace"}]}` |
| `schema` | none | `{"properties": {name: type}}` |
| `query` | none | `{"tickets": [ticket]}` (assigned to the owner and not in an excluded status; the precheck applies `include` and `exclude`) |
| `get` | `{"ids": [...]}` | `{"tickets": [ticket + "in_data_source"]}`; a missing page is `{"id", "missing": true}` |
| `fetch` | `{"id"}` | `{"text"}` (the whole page) |
| `bodies` | `{"ids": [...]}` | `{"bodies": {id: body}}` (the body sent to Jev; called only when `jev.enabled`) |
| `history` | `{"id", "since"?}` | `{"text"}` (change history) |
| `append` | `{"id", "heading", "text", "files"?}` | `{"ok": true, "files": number uploaded}` (adds a heading, text, and images or videos at the end of the body) |

A ticket is `{"id", "url", "title", "status", "assignees", "properties"}`. `id` is 32 hex digits, and `assignees` is an array of user UUIDs. `properties` holds the values of the properties named in `include` and `exclude`, as `{name: [values]}` (`[]` when empty). A failure is exit code 1 with `{"error": {"kind", "message"}}`, and a refusal is exit code 3 with `kind: "refused"`. `kind: "account"` becomes precheck exit code 11, and any other kind becomes 13.

## Tests

```bash
./orca/automations/aerosmith/tests/test-aerosmith.sh
```

They use no real Codex, Notion, or Jev. `tests/fake_codex.py` stands in for Codex's app-server, and a small HTTP server inside the tests stands in for Jev and for Notion's upload endpoint.
