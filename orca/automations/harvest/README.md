# harvest

![harvest hero image](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot maps tracker tickets (Notion first) to GitHub issues and PRs, finds where the two disagree, and asks you about it on Orca items. The name comes from a swarm that gathers things from many places.

- A precheck (no LLM) runs on a schedule. It reads the issues and PRs in scope with GitHub GraphQL searches, page by page to the end, reads the tickets in your scope view through a tracker adapter, links each issue and PR to at most one ticket, and computes drift in three fields: `existence`, `status`, and `link`.
- The Automation's agent wakes only for new drift. It follows `skills/harvest/SKILL.md`: it tries to link an item that has no ticket with AI, then asks you about the rest on Orca items.
- This version only reads. It never changes a ticket, an issue, or a PR. Every drift kind's action is `notify` or `ignore`.

## Links

A link goes from a GitHub issue or PR to one ticket. A ticket can have many. Titles are never compared. In order of strength:

| `by` | How it is made | Kept in |
|---|---|---|
| `owner` | You tell the bot, and it runs `ledger.py link` (or `none`: this item has no ticket on purpose) | `decisions.json` |
| `ai` | The agent judges an item and a ticket to be clearly the same work, and runs `ledger.py ai-link` | `decisions.json` |
| `url` | The precheck finds it from URLs, every run | `observed.json` |

The precheck reads every issue and PR in scope, every one linked to a ticket, and every one a listed ticket names, even outside the searches. URL routes, strongest first: the item's body has the ticket's URL; the ticket's URL properties or body have the item's URL; the adapter's `find_by_url` found the item's URL in a ticket; the issue is closed by a PR linked to the ticket; the PR closes an issue linked to the ticket. Only rows of the data source the scope view reads count. When URLs name two tickets, or disagree with your link, that is a `link_conflict`.

## Which tickets are read

harvest tracks one saved Notion view, `tracker.scope.view_url`, and compares GitHub with exactly the tickets in it. Its data source is the one that view reads. Make the view yourself: a linked view of the ticket database on your private page works, and the team never sees it.

- Only the view's saved filters decide the tickets. Hiding groups or columns, sorting, and switching between board and table change nothing.
- Prefer a filter on the assignee alone. A view that leaves out completed tickets cannot catch a ticket marked done while its PR is still open.
- `list` reads the whole view, 100 rows per Codex call, with Notion's cursor. Each further 100 rows adds one call. To cap growth, add a date filter. When reading runs out of its time budget (see [What one run costs](#what-one-run-costs)), the rows read first are kept, so sort the view with the tickets that matter most first. If Notion says the view has more rows but gives no cursor, the precheck stops with 15; it never works from part of the view.
- Copy the URL from the browser (`https://...?v=...` or `view://...`). Renaming the view is fine. Deleting or recreating it changes its URL, and the precheck stops with 14 until you update the config.

A ticket outside the view is not listed. The precheck still fetches one when an item's body names it, or when you or the AI linked it. Such a ticket misses these drifts:

- An issue or PR in scope that only such a ticket links, through its URL properties or body, gets no URL link. It shows as `ticket_missing` or `merged_without_ticket`, unless `find_by_url` finds it. Example: your PR is linked only from a teammate's ticket.
- A ticket that is not listed is not checked for `status_mismatch`, `all_prs_closed`, or `pr_link_missing`, even when one of your items links it. Only `ticket_gone` is checked for it.
- `issue_missing` (`masters.existence: tracker`) covers only the tickets in the view.

## Drift kinds

| Kind | Field | Default | When |
|---|---|---|---|
| `ticket_missing` | existence | `notify` | An open issue or PR in scope has no ticket (`masters.existence: github`) |
| `merged_without_ticket` | existence | `notify` | A PR in scope landed with no ticket, on or after `ask_from` |
| `issue_missing` | existence | `ignore` | A ticket in scope has no issue or PR (`masters.existence: tracker`) |
| `ticket_gone` | existence | `notify` | A linked ticket was deleted or left the data source |
| `status_mismatch` | status | `notify` | The ticket's status is not in `status_map[<ticket state>].allowed` |
| `all_prs_closed` | status | `notify` | Every PR on the ticket closed without merging, and its status is not a landed one |
| `issue_left_open` | status | `notify` | A landed PR says it closes an issue that is still open, and no other open PR will close it |
| `pr_link_missing` | link | `notify` | An open or landed PR linked to the ticket (not by AI) is not in the ticket's URL properties or body |
| `link_ai_unconfirmed` | link | `notify` | The agent linked an item with AI; tell the bot if it is wrong |
| `link_conflict` | link | `notify` | See [Links](#links) |

Each drift wakes the agent once. A drift that goes away and comes back wakes it again, and so does one that was `ignore` when you switch it to `notify`. If the agent stops without finishing a run, the next run after 60 minutes reports its events again.

### PR and ticket states

A PR is `draft`, `open`, `closed`, or `landed` (merged into a branch that matches `landed_bases`). A PR merged into another PR's branch takes that PR's state, up to 3 deep. If that PR merged before it, or the chain loops or breaks, the state is `unknown`.

A ticket's state comes from all its items: `open_pr` if any PR is open, else `draft` if any PR is a draft, else no state if any is `unknown`, else `landed` if any landed, else `all_closed` if it has PRs. With no PR, an open issue makes `no_pr` and an issue closed as completed makes `landed`. AI links count here.

## Requirements

- Python 3 (standard library only)
- The GitHub CLI (`gh`), logged in with `gh auth login` as you
- Codex with a Notion connector, for the bundled adapter (see `orca/lib/codex_connector`)
- The Orca CLI (`orca`)

## Install

Create the bot in Orca first. Then run this with the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/harvest/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- Creates links to this folder at `<bot home>/skills/harvest` and `<bot home>/scripts/harvest`.
- Copies `config.example.yaml` to `<bot home>/config/harvest.yaml` if that file does not exist.
- Registers the Automation "Harvest" on the bot, disabled, from `automation.json` and `prompt.md`: every 15 minutes in the timezone you give, a 300-second precheck (each tracker call starts Codex), and `--results-to none`. `--set schedule=<cron>` changes the schedule.
- Gives the same result however many times it runs. It never writes where a file other than its link already exists, and it reuses the bot's Automation of the same name instead of adding one. [The installer](../../README.md#install-an-automation) lists its options.

## Configuration

Edit `<bot home>/config/harvest.yaml`. The comments in `config.example.yaml` explain each key.

| Setting | Default | Meaning |
|---|---|---|
| `repositories.<OWNER/REPO>` | none (required) | `issues` and `prs` are search qualifiers for what is in scope (default `assignee:@me` and `author:@me`, `""` reads none), `exclude_prs` lists PR numbers never checked, `window_days` (14) keeps closed issues and closed or merged PRs that recent |
| `landed_bases` | `^main$` | Regexes for the branches where a merged PR has landed |
| `follow_parent_pr` | `"true"` | A PR merged into another PR's branch takes that PR's state |
| `tracker` | none (required) | The adapter, the Codex link, and the property names. `url_properties` are read for GitHub links. `scope.view_url` is the Notion view whose rows are the tickets (see [Which tickets are read](#which-tickets-are-read)) |
| `masters` | `github`, `github_pr`, `github` | Who is right for `existence` (`github` or `tracker`), `status`, and `link` |
| `status_map` | none | For each ticket state (`no_pr`, `draft`, `open_pr`, `landed`, `all_closed`), the statuses allowed. `set_to` is kept for a later version that writes |
| `untracked_statuses` | none | Tickets in these statuses are never checked for status |
| `actions` | as in [Drift kinds](#drift-kinds) | `notify` or `ignore` per kind. `ask`, `auto`, and `skill:<name>` stop the precheck with exit code 10 in this version |
| `ask_from` | none | `merged_without_ticket`, `all_prs_closed`, and `issue_left_open` skip items older than this date |
| `state_dir` | `state/harvest` | Where the state files go, relative to the bot's home |

The precheck checks every status you name against the data source and stops with exit code 14 if one is missing.

Then run the precheck by hand once.

```bash
cd ~/.orca/bots/<bot>
python3 scripts/harvest/precheck.py --home . --dry-run   # prints every drift and writes nothing
python3 scripts/harvest/precheck.py --home .             # the baseline
```

The first real run records every drift there is now as already reported, prints the count per kind, and wakes nobody. Only drift after it wakes the agent.

| Exit code | Meaning |
|---|---|
| 0 | Wrote `state/harvest/pending.json` |
| 1 | Nothing to do, a run is in progress, or the baseline was recorded |
| 2 | Usage error |
| 10 | Config error, or a configured repository does not exist or is not readable |
| 11 | `gh` is not logged in |
| 12 | `gh` is missing or failed, or GitHub returned an error |
| 13 | The tracker account: no Notion link in Codex, or the wrong name or workspace |
| 14 | The scope view cannot be read or names no data source, the data source lacks a configured property or status, or a property has the wrong type |
| 15 | The adapter or Codex failed, or Notion said the view has more rows but gave no cursor to read them |
| 16 | Anything else, such as a corrupt state file (the traceback goes to stderr) |

When it stops with 10 or above, the reason stays in `state/harvest/stop.json`.

## What one run costs

| Call | Count |
|---|---|
| GitHub GraphQL: the searches (open and recently closed issues, open and recently closed PRs, 100 per page, newest first) and a check that each repository exists | 1, and one more per further page |
| GitHub GraphQL: issues and PRs the searches did not return (linked or named in a ticket, or closed by an item in scope) that are not already closed in the cache, 50 per call | usually 0 or 1; on the first run, one per 50 such items |
| GitHub GraphQL: the branch a merged PR went into, per stack level | 0 to 3 |
| Tracker: `accounts`, `schema`, `list` (one Notion call per 100 rows of the view) | 3 |
| Tracker: `get` (linked tickets that `list` left out), `find_by_url` (new items with no link; a miss is asked again the next day), `body` (tickets whose PR links must be checked; read again when the ticket changes) | 0 to 3 |

Measured on one repository with 54 to 80 issues and PRs in scope: one GraphQL call costing 4 rate-limit points, so a run every 15 minutes uses under 400 points a day of the 5000 an hour. Each tracker call starts Codex, so the Automation gives the precheck 300 seconds. The first run is slower: 107 seconds measured on one bot, mostly Codex starting for the tracker calls. `last-run.json` keeps the counts of the last run.

Two limits make a run read less instead of stopping, and each prints a `note:` line that `last-run.json` keeps under `notes`. A GitHub search with more than 1000 results reads the 1000 most recently updated, the most GitHub returns. Reading the scope view gets 120 of the 300 seconds; when the next page would not fit, the run goes on with the tickets read, and does not report `ticket_missing` or `merged_without_ticket`, since an unread ticket may link the item. Every finding seen before is kept, so none wakes you again later. A first run cut short this way records no baseline; the next run tries again.

## Enable the Automation

Once the precheck runs by hand as [Configuration](#configuration) shows, enable the Automation the install registered. The install printed its id, and `orca automations list` shows it too.

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` wakes the agent only for new drift, or when the precheck has newly stopped. The agent puts the stop reason once on an item linked to `state/harvest/stop.json`.

`--results-to none` keeps run results out of the bot's home and chat, so the agent's final message reaches no one and it ends every run with `NO_REPLY`. It writes to you only on Orca items, one per drift subject (the ticket, or the issue or PR, as `subject` in [Normalized JSONL](#normalized-jsonl) says), so one case keeps one item as its drift kind changes. It finds a case's item again with `orca bot item list --link <subject URL>` before it adds one, so a new run on the same case writes to the same item. When you have something to check or decide (every `notify` event, a stop), the item turns Needs you with a question and options. A run with nothing for you writes nothing.

## Shadow runs and comparison

To check harvest against another bot that does the same job, run it in shadow mode beside that bot and compare the two every day.

```bash
python3 scripts/harvest/precheck.py --home <bot home> --shadow
```

- A shadow run reads GitHub and the tracker like a normal run and writes `snapshot.jsonl` in the state dir: the links and the drift there is now, and the API counts of the run.
- It never writes `pending.json` or `stop.json`, and it never exits 0, so used as the Automation's precheck it never wakes the agent. A stop is printed and exits with its code.
- Give it its own `state_dir` in `config/harvest.yaml`, such as `state/harvest-shadow`. A shadow run refuses a state dir that live runs use, and a live run refuses one that shadow runs used.
- The snapshot also has links of items outside the searches that a decision or a ticket names, such as old closed issues.
- Register it as an Automation with `--precheck-timeout 300 --precheck "<bot home>/scripts/harvest/precheck.py --home <bot home> --shadow"`. The prompt never runs.

`ledger.py import <file>` adds the `owner` and `ai` links of a normalized file to `decisions.json`, so both bots start from the same decisions. It skips `url` links, which the precheck finds itself. Only an `owner` link replaces a recorded `ai` link. It keeps every other recorded link (it prints each one that differs) and never adds an AI link you rejected, so running it again changes nothing. On a live run, each imported `ai` link is reported once as `link_ai_unconfirmed`.

`compare.py <old.jsonl> <new.jsonl>` prints each side's run time and API counts. For links (item, ticket, `by`) and for drift (kind, subject) it prints the agreement, |common| / |union|, and every entry that only one side has. Drift only the old side has may be drift harvest misses. Drift only the new side has is new detection or a false report. Item keys compare without case, and ticket ids without case or dashes.

### Normalized JSONL

UTF-8, one JSON object per line. Blank lines are skipped and unknown fields are ignored. `scripts/normalized.py` defines it, and both `compare.py` and `ledger.py import` reject a malformed line with its line number.

```json
{"type": "run", "at": "2026-12-14T01:00:00+00:00", "github_calls": 1, "tracker_calls": 5}
{"type": "link", "item": "example-org/example-app#34", "ticket": "3f2a...", "by": "url"}
{"type": "link", "item": "example-org/example-app#35", "ticket": null, "by": "owner"}
{"type": "link", "item": "example-org/example-app#36", "ticket": "4b1c...", "by": "ai", "reason": "same login fix"}
{"type": "drift", "kind": "status_mismatch", "subject": "3f2a..."}
{"type": "drift", "kind": "ticket_missing", "subject": "example-org/example-app#37"}
```

| Field | Value |
|---|---|
| `item` | `OWNER/REPO#N`, or a GitHub issue or PR URL |
| `ticket` | The ticket id or URL, or `null` only with `by: owner` (the item has no ticket on purpose). One link line per item |
| `by` | `owner` (a person decided), `ai` (an agent decided), or `url` (found from URLs on every run) |
| `kind` | One of the [drift kinds](#drift-kinds) |
| `subject` | The ticket id or URL for `issue_missing`, `ticket_gone`, `status_mismatch`, `all_prs_closed`, and `pr_link_missing`; the item for the other kinds |
| `run` | At most one line. `compare.py` prints `no run line` without it |

A ticket with several drifts of one kind, such as `pr_link_missing` for two PRs, counts once.

## pending.json

```json
{
  "generated_at": "2026-12-14T01:00:00+00:00",
  "events": [
    {
      "key": "status_mismatch:3f2a...:open_pr:Not started",
      "kind": "status_mismatch",
      "field": "status",
      "action": "notify",
      "ticket": {"id": "3f2a...", "url": "...", "title": "Fix login timeout", "status": "Not started"},
      "items": [{"key": "example-org/example-app#34", "url": "...", "title": "...", "state": "OPEN",
                 "pr_state": "open", "base": "main"}],
      "links": {"example-org/example-app#34": {"ticket": "3f2a...", "by": "url", "route": "item_body"}},
      "ticket_state": "open_pr", "allowed": ["In progress", "In review", "Paused"], "set_to": "In review",
      "by_ai": false,
      "reason": "new"
    }
  ],
  "stats": {"github_calls": 1, "github_points": 4, "tracker_calls": 4}
}
```

A `ticket_missing` or `merged_without_ticket` event whose item the agent has not tried to link with this body has `"ai_try": true` and the first 4000 characters of the body.

## State files

All in `state/harvest/`. Each file has one writer.

| File | Written by | Holds |
|---|---|---|
| `decisions.json` | `ledger.py` only | Your links and `none`s, the AI's links, and AI links you rejected |
| `observed.json` | the precheck only | URL links, a cache of issues and PRs, `find_by_url` results, the GitHub URLs in ticket bodies, and the items the AI has tried |
| `seen.json` | the precheck only | The drift there is now, and when each was first seen |
| `pending.json` | the precheck | The events of one run, waiting for the agent |
| `processing.json` | `state.py claim` | The events the agent is working on |
| `stop.json` | the precheck | Why it stopped, and whether the agent told you |
| `last-run.json` | the precheck | Counts, API calls, time, and `notes` of the last run |
| `snapshot.jsonl` | `precheck.py --shadow` only | The links, drift, and API counts of the last shadow run (see [Normalized JSONL](#normalized-jsonl)) |

## Tracker adapters

`tracker.adapter: notion-codex` uses `scripts/notion_adapter.py`, which calls only Notion's read tools through Codex. Another tracker needs an executable that takes `--home DIR <op>`, reads JSON on stdin, and writes JSON on stdout. On failure it exits 1 with `{"error": {"kind", "message"}}`; `kind` `account` stops the precheck with 13, `schema` with 14, anything else with 15. The ops and their shapes are in the docstring of `scripts/notion_adapter.py`. `schema` returns a `url_pattern` regex whose `id` group finds a ticket id in a GitHub body, and the options of the status property. `list` gets `{"view_url", "seconds"}`: the view as written in the config and a time budget. It returns `{"tickets", "complete"}`, every ticket in that scope, or with `complete` false the ones read before the budget ran out. Ticket ids compare without case or dashes.

## Tests

```bash
./orca/automations/harvest/tests/test-harvest.sh
```

They never call GitHub or Notion. `tests/fake_gh.py` stands in for `gh`, `tests/fake_tracker.py` for the adapter, and an in-memory server for Codex.
