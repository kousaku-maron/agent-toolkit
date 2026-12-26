# aerosmith

![A radar-guided propeller plane drops a ticket card by parachute onto one glowing laptop](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot takes the work on the tickets assigned to you on a Notion kanban board and does it.

Like the stand Aerosmith, whose carbon dioxide radar finds its targets, it finds the tickets that are yours.

- A precheck (no LLM) reads the whole list of your tickets on a schedule, with each ticket's last edit time. It reads the body only of a ticket that is new or was edited since, and turns each GitHub issue of the configured repository that the body or a URL property names into a task. A new ticket also gets a task for its body. A task added to an existing ticket, such as an issue linked when its PR merged, is found the same way.
- The Automation's agent wakes only when there is work to do. It follows `skills/aerosmith/SKILL.md`: it gives each task one label ([Labels](#labels)) and a goal, the PR that caused it ([Goals](#goals)), puts the open tasks of one goal in a bundle, and has a worker settle the bundle in one PR, reproducing, fixing, and recording before and after as each task's label says.
- At most `max_parallel_workers` bundle workers (default 2) run at once. Each worker's `/capture` starts a browser, so the limit keeps the machine responsive. Bundles over the limit wait as queued and start oldest first when a worker frees up.
- A worker opens one draft PR for each bundle. When it adds to an open PR, it puts commits on that PR's branch and adds to its description. It never merges or force-pushes, and it never changes a ticket's status.
- The PR's description closes (`Closes #N`) every issue the PR fixes completely, so the issue closes when the PR lands on the default branch. When a worker reports, `state.py done` checks this on GitHub, and the agent adds a line that is missing.
- An Orca item is created only for a ticket whose bundle starts, for a ticket with a question for you, and for a precheck stop. It asks, for example, when it cannot tell a task's goal, when the goal PR closed without merging, and before it adds to an open PR that someone else wrote or that the config says to ask about. The agent never asks the owner how to classify a task.
- For each bundle a worker settles, the agent adds one heading at the end of the body of each of its tickets that names the bundle's tasks, with before-and-after images or videos and the PR link. It never changes the original body.

The bot connects to Notion through Codex's Notion connector, without running a model (`../../lib/codex_connector`). It can call only `notion.fetch`, `notion.query-data-sources`, `notion.notion-get-version-changes`, `notion.notion-update-page`, and `notion.notion-create-file-upload`. The only write is an append (`insert_content`) to the end of the body of a ticket while a bundle holding a task of it has a running worker, at most once per run of that bundle for each ticket. Images and videos (20 MiB each at most; any other file is refused) are uploaded to Notion with `notion-create-file-upload` and placed in the append. An append that contains tags that move pages or databases (such as `<page>`) is also refused.

## Tickets, tasks, and bundles

| Unit | What it is | Id |
|---|---|---|
| Ticket | A Notion page you track. aerosmith holds its tasks | The page's 32-hex id |
| Task | One piece of work: the ticket's body, or one issue of `repository` named in the body or in a `notion.url_properties` property | `<ticket>#body`, or `OWNER/REPO#N` (lowercase) |
| Goal | The PR that caused a task (the goal PR), or, when none did, the task's ticket. A body task's goal is its ticket | `pr#N`, or the ticket's id |
| Bundle | The tasks of one goal that one worker settles in one PR. It may hold tasks of several tickets | `<goal>-b<n>` |

- An issue is one task even when several tickets name it; the first ticket that names it holds it. An issue of another repository and a PR URL never become tasks.
- An issue that is closed before it joins a bundle becomes `closed` and is never worked on. One that closes after that still goes to the worker, also when its bundle was only waiting.
- `state.py route` puts a goal's open tasks in a new bundle when the goal has no open bundle, or in its queued bundle that has not started. When a bundle of the goal runs or its PR is open, `merge` in the config says, by the PR's state, whether new tasks join it or the agent asks you first ([Adding to an open PR](#adding-to-an-open-pr)). Once that PR merges or closes, new tasks go to a new bundle and a new PR.
- A task with no goal yet waits (`awaiting_target`) while the agent asks you for it. Only that task waits.
- The precheck follows each bundle's PR. When it merges, its tasks are merged. When it closes without merging, its tasks stop and the agent says so on the ticket's item; `state.py reopen-task <task>` opens one again.
- A worker reports which tasks its PR holds. With a PR, the tasks it left out open again for a later bundle, and one left out twice stops. Without a PR, the bundle and its tasks stop, but those the report lists as left. A task the worker found under the wrong goal (`retarget` in the report) opens again with no goal, and the agent asks you for it.
- A ticket that is no longer assigned to you, or is in a status in `notion.exclude_statuses`, is left alone. Its tasks are neither labeled nor routed.

The precheck stores this in `state/aerosmith/state.json`, which the baseline creates.

### Goals

An issue is fixed in the PR of its goal, so issues that follow up on one change land together, apart from the other work on the same ticket.

| Goal | Where its tasks go |
|---|---|
| An open goal PR | That PR itself (`join_target`), under `merge` for its state, the same as [Adding to an open PR](#adding-to-an-open-pr). When someone other than the `gh` user wrote it, the agent always asks first |
| A merged goal PR | A new PR on the branch the goal PR landed on: its base while that branch exists, else the base of the PR that branch was the head of, down the stack, else the default branch. Never a PR stacked on the goal PR |
| A goal PR closed without merging | Nowhere. The agent asks you for another goal |
| A ticket | A new PR on the default branch, one bundle per ticket |

How the goal is found, in order:

1. The precheck (no LLM) gathers candidates for each issue: the PRs its body and comments name (`#N`, `OWNER/REPO#N`, or a URL), and the PRs that mention it (cross-references in its timeline). It leaves out the PRs that close the issue (closing keywords and Development links) and aerosmith's own PRs.
2. The agent reads the candidates and picks the one that caused the issue (`--source candidates`).
3. With no candidate that did, the agent follows the git history of the files the issue names to the PRs that changed them (`--source inferred`), or decides there is no goal PR (the ticket).
4. When it cannot tell, it asks you on the ticket's item (`--source owner`).

The worker confirms the goal with `git blame` before it fixes anything, and writes the goal PR and the agent's evidence in the PR description.

A deadline, such as fixing something before a change that enables it ships, is kept by merge order. When the issue says so, the agent records the PRs the fix must merge before (`before`). The worker states it at the top of the PR description, and if one of those PRs merges first, the agent says so once on the ticket's item (`order_broken`).

A change of a different kind of risk, such as a migration, goes in the same PR as its own commit.

### Adding to an open PR

| PR state of the goal's open bundle, or of the open goal PR | Default | `auto` | `ask` |
|---|---|---|---|
| `draft` (also a running bundle with no PR yet) | `auto` | Running worker: the agent hands it the tasks. Worker done: the bundle is queued again, and a new worker adds the tasks to the same PR | The agent asks on the ticket's item whether to put the tasks in that PR or a new one |
| `review` (open, not a draft, not approved) | `ask` | Same as above | Same as above |
| `approved` | `ask` | Same as above | Same as above |

`auto` applies only to a PR the `gh` user wrote; for anyone else's, the agent asks. The agent asks once per PR and records your answer with `state.py answer <goal> merge|new`; the next run follows it. `new` for an open goal PR makes a new PR on its head branch. While it waits for the answer, it does not wake for that goal. If the PR merges or closes first, the tasks go to a new bundle.

### How a change is found

1. Each run reads every one of your tickets, 100 per request, with its `last_edited_time` property, to the millisecond.
2. A ticket whose edit time equals the one recorded is not read further. Nor is one whose edit time equals the one recorded right after aerosmith's own last append to it.
3. Any other ticket has its body read. Its issues are read from the whole body and its URL properties; each one that is not a task yet becomes one.
4. The ticket's fingerprint, its body without aerosmith's own sections and its URL properties, is recorded for later runs. A status or assignee edit adds no task.

## Labels

Each task gets one of the `labels` in the config, and that label's `action` decides what happens. There are four default labels.

| Label | Meaning | action | Behavior |
|---|---|---|---|
| `bug` | Defect | `fix` | Opens the task for a bundle; a worker reproduces it twice with `/capture`, fixes it, confirms the fix, and puts it in the bundle's PR |
| `improvement` | Improvement | `improve` | Opens the task for a bundle; a worker records the current behavior, changes it, records the result, and puts it in the bundle's PR |
| `feature` | New feature | `skip` | Record only. No item and no write to Notion |
| `verification` | Verification (work whose goal is not a code change) | `skip` | Same as above |

You can change the label names, descriptions, and `action`s in the config. The comments in `config.example.yaml` show how.

With `jev.enabled` set to `true`, the precheck has Jev (typesafe's judging model) pick the label of a new ticket's body task. A task with a `skip` label is recorded and stops there, so the agent does not wake for it. When Jev returns an error, times out, or answers with a label the config does not have, the precheck leaves that task and the rest of that run's body tasks unlabeled, and the agent picks one of the same labels. Issue tasks, and every task with `jev.enabled` set to `false` (the default), are labeled by the agent.

With Jev on, each new ticket's title and body are sent to typesafe.

Put the API key in `jev.api_key_file` (default `~/.config/typesafe/api-key`). If Jev is on and the key is missing, the precheck stops with exit code 15.

## Requirements

- Python 3 (standard library only)
- Codex CLI, logged in under the `CODEX_HOME` the bot uses, with Notion connected.
- The Orca CLI (`orca`) and the GitHub CLI (`gh`), logged in as you. The precheck reads issues, their comments and timelines, PRs, and branches with `gh`, and treats a PR whose author is the `gh` user as yours. The workers push, open PRs, and edit their descriptions as you, and with `post_fix_comments` on, `state.py done` comments on PRs as you.
- A "Last edited time" property (type `last_edited_time`) on the ticket database. It may stay hidden in every view. Without it the precheck stops with exit code 16, and the agent asks you once to add it.

## Install

Create the bot in Orca first. Then run this with the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/aerosmith/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- Writes `<bot home>/skills/aerosmith/SKILL.md`, which sends the agent to this folder's `skills/aerosmith/SKILL.md`, and links `<bot home>/scripts/aerosmith` to this folder's `scripts/`.
- Copies `config.example.yaml` to `<bot home>/config/automations/aerosmith.yaml` if that file does not exist.
- Registers the Automation "Work Notion tickets" on the bot, disabled, from `automation.json` and `prompt.md`: every 30 minutes in the timezone you give, a 120-second precheck (the precheck starts Codex several times), and `--results-to none`. `--set schedule=<cron>` changes the schedule.
- Gives the same result however many times it runs. It never writes where a file other than its link already exists, and it reuses the bot's Automation of the same name instead of adding one. [The installer](../../README.md#install-an-automation) lists its options.

## Configuration

Edit `<bot home>/config/automations/aerosmith.yaml`. The comments in `config.example.yaml` explain each key.

Check the Codex connector's name and workspace with this command.

```bash
cd ~/.orca/bots/<bot>
python3 scripts/aerosmith/notion_codex_adapter.py --home . raw links notion
```

After you check them, record the baseline.

```bash
python3 scripts/aerosmith/precheck.py --home . --baseline
```

The baseline records every matching ticket assigned to the owner now, with its body and the issues it names, as "do not process". The bot then works only on tickets that appear after it, and on issues added to any ticket after it.

- A baseline ticket's body and its issues at the baseline are never worked on. An issue added to it later is.
- A ticket that `include` and `exclude` filtered out does not go into the baseline. If it matches the filters later, the bot picks it up as new.
- You can run it any number of times. Each run adds matching tickets not yet recorded and leaves recorded tickets alone. Use it also when you decide not to process a batch of tickets assigned at once.
- It reads the body of every ticket it records, so run it by hand: it can take longer than the Automation's 120 seconds.

While there is no `state.json`, the precheck picks up nothing and stops with exit code 14.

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
| 13 | The adapter, Codex, or `gh` failed, or Notion said there are more tickets than it returned and gave no cursor to read them |
| 14 | No baseline yet (run `--baseline` first) |
| 15 | `jev.enabled` is `true` but `jev.api_key_file` holds no API key |
| 16 | The data source has no `last_edited_time` property. Add one; the precheck starts on its own once it is there |

When it stops with 10 or above, the reason stays in `state/aerosmith/stop.json`. While it is stopped, the precheck writes nothing to `state.json` and starts no new work. `state.py next` does not look at the stop, so when a running worker finishes, the agent still starts the next waiting bundle.

### Settings

| Setting | Default | Meaning |
|---|---|---|
| `merge.draft`, `merge.review`, `merge.approved` | `auto`, `ask`, `ask` | Whether a new task joins the goal's open bundle, or the open goal PR, by itself (`auto`) or after you answer (`ask`), by its PR's state ([Adding to an open PR](#adding-to-an-open-pr)) |
| `post_fix_comments` | `false` | When a bundle adds to a PR that was already open, comment on it once per issue it fixes, with a link to the lines that fix it and the reason. The run that opens a PR posts none |
| `max_parallel_workers` | 2 | How many bundle workers run at once. While the limit is reached, bundles wait as queued and start oldest first on the next run after a worker finishes. `workers` in `pending.json` shows how many are running, how many are waiting, and how many can start now |
| `notion.url_properties` | none | Properties whose values are read for issue URLs, besides the body |
| `notion.include` | none | A list of values per property name. Picks up only tickets that have one of the listed values in every property given |
| `notion.exclude` | none | A list of values per property name. Never picks up a ticket that has one of the listed values in any property given |
| `worker_models` | none | Optional `default` mapping of agent ID to `model` and optional `effort` for bundle workers ([Worker models](#worker-models)) |

In `include` and `exclude`, the value `""` means empty. For example, `Priority: [""]` under `exclude` skips tickets with no priority. When a property name is not in the data source, the precheck stops with exit code 12.

When a worker stops without reporting, stop its bundle with `state.py stop <bundle> '<reason>'` to free its slot.

## Worker models

`worker_models` configures the model and optional reasoning effort passed to `orca orchestration worker-start` through `worker_model` and `worker_start_args` in `pending.json` and `state.py next`. Only `default` is allowed under `worker_models`.

```yaml
worker_models:
  default:
    claude:
      model: claude-opus-5-6
      effort: high
    antigravity:
      model: gemini-helium-xhigh
```

For the selected agent, resolution uses set-level replacement (`effort` is never merged across layers) in this order:

1. `worker_models.default.<agent>` in `<bot home>/config/automations/aerosmith.yaml`
2. `<bot home>/config/worker-models.yaml`
3. `<bots_root>/_orca/worker-models.yaml` (`ORCA_BOTS_ROOT` if set, otherwise the parent of `<bot home>`)
4. Agent default (no `--model` or `--effort`)

Omit `worker_models` or an agent entry to inherit the lower layers. Omit `effort` when the model does not take one, as with `antigravity` above. Both `precheck.py` and `state.py next` accept `--agent <agent>` to select or override the agent; otherwise they read `<bot home>/bot.json`. When `<bot home>/bot.json` is absent and `--agent` is not passed, `worker_model` and `worker_start_args` are omitted from their JSON output.

## Enable the Automation

Once the precheck runs by hand as [Configuration](#configuration) shows, enable the Automation the install registered. The install printed its id, and `orca automations list` shows it too.

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` wakes the agent only when there is work to do or when it has newly stopped. The agent puts the stop reason once on an item linked to `state/aerosmith/stop.json`. For exit code 14 (no baseline yet) it asks whether to record the baseline; for exit code 16 it asks you to add the last edited time property. While it stays stopped for the same reason, it does not wake the agent.

`--results-to none` keeps run results out of the bot's home and chat, so the agent's final message reaches no one and it ends every run with `NO_REPLY`. It writes to you only on Orca items, one per ticket. It finds a ticket's item again with `orca bot item list --link <ticket URL>` before it adds one, so a new run on the same ticket writes to the same item. A worker's result, with its PR link, is a comment on the ticket's item. When you have something to check or decide (a question a worker could not settle, a stop), the item turns Needs you with a question and options. A run with nothing for you writes nothing.

## Replace the adapter

Set `adapter` to an executable's path (relative to the bot's home is fine) to use it instead of the bundled Codex adapter. It is called as `<adapter> --home DIR <op>`, with JSON input on stdin and JSON output on stdout.

| op | Input | Output |
|---|---|---|
| `accounts` | none | `{"accounts": [{"name", "workspace"}]}` |
| `schema` | none | `{"properties": {name: type}}` |
| `query` | `{"edited_property"}` | `{"tickets": [ticket]}` (every one assigned to the owner and not in an excluded status; the precheck applies `include` and `exclude`) |
| `get` | `{"ids": [...]}` | `{"tickets": [ticket + "in_data_source"]}`; a missing page is `{"id", "missing": true}` |
| `fetch` | `{"id"}` | `{"text"}` (the whole page) |
| `bodies` | `{"ids": [...]}` | `{"bodies": {id: body}}` |
| `history` | `{"id", "since"?}` | `{"text"}` (change history) |
| `append` | `{"id", "heading", "text", "files"?, "bundle"?}` | `{"ok": true, "files": number uploaded}` (adds a heading, text, and images or videos at the end of the body, and records the ticket's edit time after it in the ticket's `own_writes`) |

A ticket is `{"id", "url", "title", "status", "assignees", "properties", "edited_at", "urls"}`. `id` is 32 hex digits, and `assignees` is an array of user UUIDs. `properties` holds the values of the properties named in `include` and `exclude`, as `{name: [values]}` (`[]` when empty). `edited_at` is the last edit time (ISO 8601, milliseconds), and `urls` the values of `notion.url_properties`. A failure is exit code 1 with `{"error": {"kind", "message"}}`, and a refusal is exit code 3 with `kind: "refused"`. `kind: "account"` becomes precheck exit code 11, and any other kind becomes 13.

## Tests

```bash
./orca/automations/aerosmith/tests/test-aerosmith.sh
```

They use no real Codex, Notion, GitHub, or Jev. `tests/fake_codex.py` stands in for Codex's app-server, `tests/fake_gh.py` for `gh`, and a small HTTP server inside the tests for Jev and for Notion's upload endpoint.
