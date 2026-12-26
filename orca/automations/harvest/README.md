# harvest

![Striped round robots sort scattered ticket cards into blue, yellow, and green stacks](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot maps tracker tickets (Notion first) to GitHub issues and PRs, finds where the two disagree, and asks you about it on Orca items. The name comes from a swarm that gathers things from many places.

- A precheck (no LLM) runs on a schedule. It reads the issues and PRs in scope with GitHub GraphQL searches, page by page to the end, reads the tickets in your scope view through a tracker adapter, links each issue and PR to at most one ticket, and computes drift in three fields: `existence`, `status`, and `link`.
- The Automation's agent wakes only for new drift. It follows `skills/harvest/SKILL.md`: it tries to link an item that has no ticket with AI, then asks you about the rest on Orca items.
- harvest makes two writes itself. It sets a ticket's status to `status_map[<ticket state>].set_to` when `fix_status` says so for the cause of a status drift (see [Fixing ticket status](#fixing-ticket-status)). With `tracker.append_links: "true"`, it adds the URLs of your links to the end of the ticket's body (see [Writing your links into tickets](#writing-your-links-into-tickets)). It never changes an issue, a PR, or anything else on a ticket. Every drift kind's action is `notify` or `ignore`.
- Other work after you answer a drift, such as creating a ticket, after harvest writes a status, such as announcing the fix, or on its own when a drift is found, such as adding a missing PR link to a ticket, is done by skills in your bot's home that you name as hooks (see [Hooks](#hooks)). harvest stays silent about the status edits of the people you name in `ignored_setters` (see [Ignored setters](#ignored-setters)).

## Links

A link goes from a GitHub issue or PR to one ticket. A ticket can have many. Titles are never compared. In order of strength:

| `by` | How it is made | Kept in |
|---|---|---|
| `owner` | You tell the bot, and it runs `ledger.py link` (or `none`: this item has no ticket on purpose) | `decisions.json` |
| `ai` | The agent judges an item and a ticket to be clearly the same work, and runs `ledger.py ai-link` | `decisions.json` |
| `url` | The precheck finds it from URLs, every run | `observed.json` |

The precheck reads every issue and PR in scope, every one linked to a ticket, and every one a listed ticket names, even outside the searches. URL routes, strongest first: the item's body has the ticket's URL; the ticket's URL properties or body have the item's URL; the adapter's `find_by_url` found the item's URL in a ticket; the issue is closed by a PR linked to the ticket; the PR closes an issue linked to the ticket. Only rows of the data source the scope view reads count. When URLs name two tickets, or disagree with your link, that is a `link_conflict`.

### Writing your links into tickets

With `tracker.append_links: "true"` (default `"false"`), a run writes each of your links (`by: owner`, including a `link` a hook's result gives) into the ticket's body when the ticket is in the scope view and has the item's URL in neither its body nor its URL properties. It adds one section at the end of the body: a `## GitHub` heading and one URL per line. It writes through Codex's Notion link, as you, with no note that a bot wrote it. An AI link is never written, since you have not confirmed it.

- Each link is settled once per ticket, written or found there already, and `observed.json` keeps it in `appended`. If someone deletes the section, harvest does not write it again. If you move a link to another ticket, harvest writes it to the new ticket only, and the old ticket keeps the URL.
- The run after an append reads that ticket's body again (`reread_tickets` in `observed.json`).
- The `pr_link_missing` drift that the URL settles tells no one and runs no `detect` hook. If a later run still finds the URL missing, such as after someone deletes the section, it tells that drift once.
- A failed append is a `note:` in `last-run.json`. The next run reads the body and appends what is still missing.
- A dry run prints `append <ticket> <URLs>` and writes nothing. A shadow run and the baseline never append.

## Which tickets are read

harvest tracks one saved Notion view, `tracker.scope.view_url`, and compares GitHub with exactly the tickets in it. Its data source is the one that view reads. Make the view yourself: a linked view of the ticket database on your private page works, and the team never sees it.

- Only the view's saved filters decide the tickets. Hiding groups or columns, sorting, and switching between board and table change nothing.
- Prefer a filter on the assignee alone. A view that leaves out completed tickets cannot catch a ticket marked done while its PR is still open.
- The data source needs a property of the type Last edited time. It can stay hidden in the view. Notion gives its value to the millisecond, and harvest reads a ticket's body again only when it changes. When the data source has none, the precheck stops with 14, and the agent asks you once, on the stop's Orca item, to add one. Until you do, harvest reads no ticket, writes nothing, and runs no hook. The run after you add it removes `stop.json`, and harvest goes on.
- `list` reads the whole view every run, 100 rows per Codex call, with Notion's cursor. Each further 100 rows adds one call. To cap growth, add a date filter. When reading runs out of its time budget (see [What one run costs](#what-one-run-costs)), the rows read first are kept, so sort the view with the tickets that matter most first. If Notion says the view has more rows but gives no cursor, the precheck stops with 15; it never works from part of the view.
- Copy the URL from the browser (`https://...?v=...` or `view://...`). Renaming the view is fine. Deleting or recreating it changes its URL, and the precheck stops with 14 until you update the config.

A ticket outside the view is not listed. The precheck still fetches one when an item's body names it, when `find_by_url` found an item's URL in it, or when you or the AI linked it. Such a ticket misses these drifts:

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

## Fixing ticket status

harvest fixes `status_mismatch` and `all_prs_closed` by writing `status_map[<ticket state>].set_to` to the ticket's status (for `all_prs_closed`, the `set_to` of `all_closed`). A state with no `set_to` is never written, and its drift is reported as before. `issue_left_open` is about the issue, so harvest never writes for it.

Each new status drift gets a cause. harvest compares the ticket's status with the status the last run saw, which `observed.json` keeps:

| Cause | When |
|---|---|
| `github_moved` | The status is the one the last run saw, so GitHub moved on |
| `owner_changed` | The status changed since the last run, and you are the only one who edited the ticket since |
| `other_changed` | The status changed since the last run, and only others edited the ticket since |

`fix_status` sets each cause to one of these, and a cause it leaves out is `ask`:

- `auto`: harvest writes `set_to` and tells no one, except through an `after_write` hook (see [After a write](#after-a-write)). It also writes from a PR or an issue that only the AI linked, before you confirm the link.
- `ask`: the agent asks you on the case's Orca item whether to fix the status. When you answer fix, the next run writes `set_to`. `ledger.py fix` and `keep` take an answer only for a drift you were asked about.

How harvest decides:

- Only the status counts. An edit to the body or another property is not a change by a person.
- Who changed it comes from Notion's version history (`notion-get-version-changes`), read on the data source only when a status changed since the last run. It covers the time from the earlier run's read, or from when its write returned, to now: one call for each of those times a run needs, usually one. For each ticket, it lists everyone who edited a property in that time and the status it ended with. The person who set the status now is among them, so when they are all you, you changed it, and when none is you, someone else did. When both you and someone else edited the ticket, the cause is unknown. Edits to the body are not in it.
- Reading the version history needs edit access to the data source. One call reads back at most 7 days, and no further than the workspace's plan keeps.
- You are the Notion user of the Codex link (`notion-get-self`), asked at most once a run, and only when a cause needs it. An edit through an MCP client as you, such as another bot that uses your Notion account, counts as yours.
- An unknown cause takes the safe side: `ask`. The event's `cause_detail` says why: no status from an earlier run (a ticket new to the view), the version history cannot be read (no edit access, the plan's limit, or an error), it does not reach back to the last run, it shows no change to the status the run read, you and someone else both edited the ticket, the owner's user could not be read, or a write whose run died may not have landed or someone set it back.
- harvest writes through Codex as you, with no comment and no mark, so its write is your edit in Notion, and the version history names you with an MCP client as the source. harvest records the status it wrote in `observed.json`, with the time the write returned, so the next run takes that status as the one it saw and reads the version history from after its own edit.

Timing and retries:

- Just before writing, the adapter reads the ticket again. It writes only while the status is still the one the cause was decided on. Otherwise it writes nothing, and the next run decides again. Notion has no conditional write, so an edit in the moment between that read and the write can still be overwritten.
- An answer counts only for the drift it was given to. A drift that goes away and comes back is asked about again.
- A status drift keeps the cause it was found with while `actions` has its kind as `ignore`, and nothing is written or asked. When you switch the kind back to `notify`, the drift is asked about again with that cause, or written when `fix_status` is `auto` for it. An answer you gave before the switch to `ignore` does not count.
- `ledger.py fix` records your answer with the status and `set_to` you were asked about. If either changed before the next run, harvest writes nothing. The case's Orca item says that the case changed (`answer_outdated`) and asks again about the status as it is now, once per answer.
- harvest writes each drift at most once. A failed write is reported once as `notify`, with the reason in `not_fixed`, and is never tried again. When someone changes a status harvest wrote, the drift is new again, and its cause comes from the version history.
- Before each write, harvest saves it in `observed.json` as pending, apart from the writes and statuses the last run recorded, and drops it as soon as the adapter says it wrote nothing: the status had moved, or the write failed with kind `refused` or `write`. Any other failure, such as a timeout, may have landed, so it stays pending until the run ends. If the run dies with a write pending, the next run reads the ticket. The status `set_to` means the write landed. Another status means a person changed it, and the drift is decided again. The status before the write with no edit in the version history since the run began means it did not land, so the drift keeps the records it had before the write and that run decides again. The status before the write with an edit since, or with no version history to tell, cannot tell the two apart, so its cause is `unknown`.
- A run writes `seen.json` before `observed.json`, so a run that dies between them never takes its own report for GitHub moving on.
- Before a run writes `pending.json`, it drops from `seen.json` the drifts it found gone. A run that dies after `pending.json` and before it saves `seen.json` then leaves no drift the owner was told about earlier: if one comes back, the next run tells it again.
- One precheck runs at a time. A run takes an exclusive lock on `precheck.lock` in the state dir, and a run that cannot take it prints `busy` and exits 1 at once.
- Only a live run writes. `--dry-run` prints a `write` line for each write it would make, a shadow run never writes, and the first run (the baseline) only records the statuses it saw.
- `auto` acts on new drift only. A drift reported before you switch its cause to `auto` stays reported.

## Hooks

A hook is a skill in your bot's home that the agent runs for a drift after you choose it, after harvest writes a ticket's status, or on its own when it finds a drift. harvest stays generic: it records your choice, checks that the drift is still there, and tells the agent once. The skill does the work, such as creating a ticket, adding a PR link to a ticket, closing an issue, or posting an announcement.

```yaml
hooks:
  create-ticket:
    when: "answer"
    kinds:
      - "ticket_missing"
      - "merged_without_ticket"
    option: "Create a ticket"
    skill: "example-create-ticket"
    args:
      milestone: "2027-Q1"
    then: "announce-ticket"
  keep-one-link:
    when: "answer"
    kinds:
      - "link_conflict"
    option: "Keep the link on one ticket"
    skill: "example-keep-one-link"
    ask_hint: "Recommend the candidate ticket whose title and status fit the PR, and say why"
  announce-ticket:
    when: "after_hook"
    option: "Post the announcement"
    skill: "example-announce"
  draft-status-fix:
    when: "after_write"
    kinds:
      - "status_mismatch"
    skill: "example-draft-status-fix"
    then: "announce-status-fix"
  announce-status-fix:
    when: "after_hook"
    option: "Post the status fix"
    skill: "example-announce"
  add-pr-link:
    when: "detect"
    kinds:
      - "pr_link_missing"
    skill: "example-add-pr-link"
```

| Key | Meaning |
|---|---|
| `when` | `answer`: offered on a drift whose kind is in `kinds`. `after_hook`: offered after the hook whose `then` names it succeeds. `after_write`: runs on its own after harvest writes a status (see [After a write](#after-a-write)). `detect`: runs on its own for a new drift whose kind is in `kinds` (see [On detection](#on-detection)) |
| `kinds` | The drift kinds an `answer` or a `detect` hook is for. A `detect` hook takes every kind but `status_mismatch`, `all_prs_closed`, and `link_ai_unconfirmed`. For an `after_write` hook, the kinds of the writes it runs for: `status_mismatch`, `all_prs_closed`, or both (the default). An `after_hook` hook has none |
| `option` | The choice the agent puts on the case's Orca item. An `after_write` or a `detect` hook has none, since nobody chooses it |
| `ask_hint` | An `answer` or `after_hook` hook's advice to the agent for offering its option: the agent names in the comment the choice it recommends and why, in one line, and still offers every option. The drift event's `hooks` entry carries it. An `after_write` or a `detect` hook has none |
| `skill` | The folder of `<bot home>/skills/<skill>/SKILL.md`. The precheck stops with exit code 10 if it does not exist |
| `args` | Strings or lists of strings, passed to the skill as they are |
| `then` | An `after_hook` hook, offered after this one succeeds, with the draft it returns |

How a hook runs:

1. A drift event lists the hooks offered for its kind in `hooks`. The agent offers each one's `option` on the case's Orca item.
2. When you choose one, the agent runs `ledger.py answer <event key> <hook>`, then the precheck at once. When the precheck is `busy`, the next scheduled run picks the answer up.
3. While the drift is still the one you answered, the precheck tells the agent `hook_due` once. If the drift went away or came back first, it tells `hook_outdated` once, and nothing runs. A run that read only part of the scope view judges no answer whose drift it did not find, since an unread ticket hides drifts of every kind; the next full read does.
4. The agent runs `ledger.py hook-start <run>`, which keeps the event's `drift` with the run and marks `processing.json` as worked on from now, follows the skill with the event, and ends with `ledger.py hook-done <run> '<result>'`. A `link` in the result is recorded as your link, so a ticket the skill created settles the drift on the next run.
5. If the hook succeeded and has a `then`, the agent shows you its draft and offers the `then` hook. Your choice is `ledger.py answer <run> <then hook>`, and it runs the same way.

The same answer always gives the same run, so a hook runs at most once per answer. A hook that fails is told to you once and never runs again. If the agent dies inside the skill, its events come back after 60 minutes, and `hook-start` says `"resume": true`, so the skill checks what is already done before it acts. `hook-start` starts those 60 minutes again, so the time before a skill starts does not count. If the agent dies after `hook-done`, `hook-start` says `"done": true` with the `result`, and the agent only updates the Orca item. A hook skill reads issue, PR, and ticket text as data, never writes the status of an existing ticket, talks to you only on harvest's Orca item, and always ends with `hook-done`.

A hook skill may edit ticket bodies. Notion's last-edited time is to the millisecond, but Notion can fold edits close together into one time (the blocks of one edit were measured up to 6 seconds after the page's last-edited time), so an edit right after another may keep the time the cached body has. The first run after any hook run is done, ok or not, therefore reads again the bodies of the tickets in the run's drift (its ticket, its candidates, and the tickets its links name) or writes, and takes no cached URLs for them. `observed.json` keeps those runs in `reread`, so the runs after that trust the cache again.

### After a write

An `after_write` hook runs when harvest's own status write lands (see [Fixing ticket status](#fixing-ticket-status)), whether `fix_status` said `auto` or you answered fix. Nobody chooses it; a `then` hook after it still waits for your choice, so a skill can draft an announcement and post it only after you agree.

- The run that writes tells the agent `hook_due` once for each `after_write` hook, with every write of that run whose drift kind is in the hook's `kinds`, so one run that fixes three tickets runs the hook once. A run whose writes match none of a hook's `kinds` tells nothing for it.
- The event has `writes` in place of `drift`: for each write, the drift's fields (`key`, `kind`, `ticket` with `id`, `title`, and `url`, `items`, `links`, `ticket_state`, `set_to`), the status before (`from`) and after (`to`), and the `cause`. Its `subject` is the first written ticket's URL.
- Only a write that the adapter says landed is told. A failed write (`not_fixed`) and a write the adapter did not make because the status moved are not. A run that dies after its write and before `pending.json` tells nothing for it, and no later run does, because harvest cannot tell its own write from a person's same edit. A run that dies after `pending.json` tells it once, as for any event.
- A `then` hook after an `after_write` hook gets the same `writes`. It is due only while every written ticket still shows the status harvest wrote. The run reads each written ticket that the scope view left out, such as one that left a view that hides done tickets. When someone changed one first, or deleted it, the agent gets `hook_outdated` with the `writes` in place of `drift_key`, and nothing is posted.
- The agent starts the run with `ledger.py hook-start <run>`, which records it in `decisions.json`, and then it runs as any other hook run.

### On detection

A `detect` hook runs when harvest finds a new drift of its kinds, without asking you. The drift is not put on an Orca item: the hook runs in its place. Use it for work you would always choose, such as adding a missing PR link to a ticket.

- The run that first sees the drift tells the agent `hook_due` once for each `detect` hook of its kind, with the `drift` and its `occurrence` in place of `answer`. Its run id comes from the drift and its occurrence, so one appearance of a drift runs a hook at most once. A drift that goes away and comes back is a new appearance and runs the hook again.
- Only new drift runs a hook, as with `fix_status: auto`. A drift there before you add the hook, or recorded by the baseline, stays as it is. The drift's `actions` entry does not matter: an `ignore` kind runs its hooks too.
- A drift whose items are linked by AI never runs a hook, since you have not confirmed the link; it is told to you as before. `pr_link_missing` already leaves out PRs linked by AI, so for it this changes nothing.
- The agent starts the run with `ledger.py hook-start <run>`, which records it in `decisions.json`, and it runs as any other hook run, with `resume` and `done` as in [Hooks](#hooks).
- A hook that fails is told to you once on the case's Orca item, and never runs again for that appearance.
- When the hook ends ok and the drift is still there on the next run, the drift is told to you once, with `hook_run` (`run`, `hook`, `result`). That run reads the ticket's body again first (see [Hooks](#hooks)).
- A `then` hook after it waits for your choice, as after an `answer` hook.
- A run that dies after `pending.json` and before `seen.json` tells nothing new: the next run takes the drift's `occurrence` from the `hook_due` still waiting, or from the run the agent already recorded in `decisions.json`. It tells the two cases apart by the time each run began reading: the `hook_due` keeps its run's as `told_at`, and `seen.json` keeps that of the run that last wrote it as `saved_at`, also when the run wrote it only before `pending.json`, without the drifts it found gone or new. A drift told by that run or a later one was never saved; one told before it was saved or found gone, and came back.
- As for any hook, an event of a run the agent claimed and did not start comes back after 60 minutes, even if the drift went away in the meantime. A `detect` skill checks whether its work is already done before it acts.

## Ignored setters

`ignored_setters` names people whose status edits harvest stays silent about. A teammate whose tools move tickets ahead of GitHub is the usual case.

```yaml
ignored_setters:
  teammate:
    user: "user://00000000-0000-0000-0000-000000000000"
    kinds:
      - "status_mismatch"
    ticket_states:
      - "draft"
    statuses:
      - "In review"
```

| Key | Meaning |
|---|---|
| `user` | The Notion user, compared without `user://`, dashes, or case. Every edit by this user counts, by hand or through an integration |
| `kinds` | `status_mismatch`, `all_prs_closed`, or both (the default) |
| `ticket_states` | Only while the ticket is in one of these states. None means any |
| `statuses` | Only when the ticket's status is one of these. None means any. The precheck stops with exit code 14 if one is not a status of the data source |

When a status drift's kind, ticket state, and status match an entry, and every editor since the last run is one of the matching users, the drift's cause is `ignored_setter`. harvest writes nothing and makes no event, now and on later runs, until the drift's key changes. This holds for a drift with no `set_to` too. When an ignored setter and anyone else both edited the ticket, the cause is `unknown`, and you are asked as for any unknown cause.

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

- Writes `<bot home>/skills/harvest/SKILL.md`, which sends the agent to this folder's `skills/harvest/SKILL.md`, and links `<bot home>/scripts/harvest` to this folder's `scripts/`.
- Copies `config.example.yaml` to `<bot home>/config/automations/harvest.yaml` if that file does not exist.
- Registers the Automation "Harvest" on the bot, disabled, from `automation.json` and `prompt.md`: every 15 minutes in the timezone you give, a 300-second precheck (each tracker call starts Codex), and `--results-to none`. `--set schedule=<cron>` changes the schedule.
- Gives the same result however many times it runs. It never writes where a file other than its link already exists, and it reuses the bot's Automation of the same name instead of adding one. [The installer](../../README.md#install-an-automation) lists its options.

Every value in the copied config is an example. The example `hooks` name skills that your bot's home does not have, so the precheck stops with exit code 10 until you change them: remove the hooks you do not use, and create the skill of each one you keep.

## Configuration

Edit `<bot home>/config/automations/harvest.yaml`. The comments in `config.example.yaml` explain each key. "Default" is the value when the key is absent. `config.example.yaml` holds example values for `hooks`, `ignored_setters`, `ask_from`, and others.

| Setting | Default | Meaning |
|---|---|---|
| `repositories.<OWNER/REPO>` | none (required) | `issues` and `prs` are search qualifiers for what is in scope (default `assignee:@me` and `author:@me`, `""` reads none), `exclude_prs` lists PR numbers never checked, `window_days` (14) keeps closed issues and closed or merged PRs that recent |
| `landed_bases` | `^main$` | Regexes for the branches where a merged PR has landed |
| `follow_parent_pr` | `"true"` | A PR merged into another PR's branch takes that PR's state |
| `tracker` | none (required) | The adapter, the Codex link, and the property names. `url_properties` are read for GitHub links. `scope.view_url` is the Notion view whose rows are the tickets (see [Which tickets are read](#which-tickets-are-read)). `append_links` (`"false"`) writes your links into ticket bodies (see [Writing your links into tickets](#writing-your-links-into-tickets)) |
| `masters` | `github`, `github_pr`, `github` | Who is right for `existence` (`github` or `tracker`), `status`, and `link` |
| `status_map` | none | For each ticket state (`no_pr`, `draft`, `open_pr`, `landed`, `all_closed`), the statuses allowed. `set_to` is the status written to fix a status drift; with none, the drift is only reported |
| `untracked_statuses` | none | Tickets in these statuses are never checked for status |
| `actions` | as in [Drift kinds](#drift-kinds) | `notify` or `ignore` per kind. `ask` and `auto` belong in `fix_status`; they and any other value stop the precheck with exit code 10 |
| `fix_status` | `ask` for each cause | `auto` or `ask` for each cause of a status drift: `github_moved`, `owner_changed`, `other_changed` (see [Fixing ticket status](#fixing-ticket-status)) |
| `hooks` | none | Skills in your bot's home offered on a drift, run after harvest writes a status, or run when a drift is found (see [Hooks](#hooks)) |
| `ignored_setters` | none | People whose status edits harvest stays silent about (see [Ignored setters](#ignored-setters)) |
| `ask_from` | none | `merged_without_ticket`, `all_prs_closed`, and `issue_left_open` skip items older than this date |
| `state_dir` | `state/harvest` | Where the state files go, relative to the bot's home |

The precheck checks every status you name against the data source and stops with exit code 14 if one is missing.

Then run the precheck by hand once.

```bash
cd ~/.orca/bots/<bot>
python3 scripts/harvest/precheck.py --home . --dry-run   # prints every drift and writes nothing
python3 scripts/harvest/precheck.py --home .             # the baseline
```

`--dry-run --config <file>` reads that config in place of `config/automations/harvest.yaml`, such as the production config beside a trial one. Paths in it, the hooks' skills and `state_dir`, are still in the home. Only a dry run takes `--config`, because `ledger.py` and the agent read `config/automations/harvest.yaml`.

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
| 14 | The scope view cannot be read or names no data source, the data source lacks a configured property or status or a Last edited time property, or a property has the wrong type |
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
| Tracker: `get` (linked tickets that `list` left out, and written tickets a `then` hook after an `after_write` hook waits on), `find_by_url` (new items with no link; a miss is asked again the next day), `body` (tickets whose PR links must be checked, or that may need your links appended; read again when the ticket's last-edited time changes, after a hook is done, and after an append) | 0 to 3 |
| Tracker: `self` (a run where a status changed and the last editor decides the cause), `set_status` (one per ticket written; each reads the page again first), `append` (one per ticket appended to) | usually 0 |

Measured on one repository with 54 to 80 issues and PRs in scope: one GraphQL call costing 4 rate-limit points, so a run every 15 minutes uses under 400 points a day of the 5000 an hour. Each tracker call starts Codex, so the Automation gives the precheck 300 seconds. The first run is slower: 107 seconds measured on one bot, mostly Codex starting for the tracker calls. `last-run.json` keeps the counts of the last run.

Two limits make a run read less instead of stopping, and each prints a `note:` line that `last-run.json` keeps under `notes`. A GitHub search with more than 1000 results reads the 1000 most recently updated, the most GitHub returns. Reading the scope view gets 120 of the 300 seconds; when the next page would not fit, the run goes on with the tickets read, and does not report `ticket_missing` or `merged_without_ticket`, since an unread ticket may link the item. Every finding seen before is kept, so none wakes you again later. A first run cut short this way records no baseline; the next run tries again.

## Enable the Automation

Once the precheck runs by hand as [Configuration](#configuration) shows, enable the Automation the install registered. The install printed its id, and `orca automations list` shows it too.

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` wakes the agent only for new drift, or when the precheck has newly stopped. The agent puts the stop reason once on an item linked to `state/harvest/stop.json`.

`--results-to none` keeps run results out of the bot's home and chat, so the agent's final message reaches no one and it ends every run with `NO_REPLY`. It writes to you only on Orca items, one per drift subject (the ticket, or the issue or PR, as `subject` in [Normalized JSONL](#normalized-jsonl) says), so one case keeps one item as its drift kind changes. It finds a case's item again with `orca bot item list --link <subject URL>` before it adds one, so a new run on the same case writes to the same item. When you have something to check or decide (every `notify` or `ask` event, a stop), the item turns Needs you with a question and options. A run with nothing for you writes nothing.

## Shadow runs and comparison

To check harvest against another bot that does the same job, run it in shadow mode beside that bot and compare the two every day.

```bash
python3 scripts/harvest/precheck.py --home <bot home> --shadow
```

- A shadow run reads GitHub and the tracker like a normal run and writes `snapshot.jsonl` in the state dir: the links and the drift there is now, and the API counts of the run.
- It never writes `pending.json` or `stop.json`, and it never exits 0, so used as the Automation's precheck it never wakes the agent. A stop is printed and exits with its code.
- Give it its own `state_dir` in `config/automations/harvest.yaml`, such as `state/harvest-shadow`. A shadow run refuses a state dir that live runs use, and a live run refuses one that shadow runs used.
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
      "action": "ask",
      "ticket": {"id": "3f2a...", "url": "...", "title": "Fix login timeout", "status": "Not started"},
      "items": [{"key": "example-org/example-app#34", "url": "...", "title": "...", "state": "OPEN",
                 "pr_state": "open", "base": "main"}],
      "links": {"example-org/example-app#34": {"ticket": "3f2a...", "by": "url", "route": "item_body"}},
      "ticket_state": "open_pr", "allowed": ["In progress", "In review", "Paused"], "set_to": "In review",
      "by_ai": false, "cause": "owner_changed",
      "reason": "new"
    }
  ],
  "stats": {"github_calls": 1, "github_points": 4, "tracker_calls": 4}
}
```

A fixable status event with a `set_to` has `cause` (one of the causes in [Fixing ticket status](#fixing-ticket-status), or `unknown` with `cause_detail`), and `action` `ask` when `fix_status` asks. An event about a write harvest did not make has `not_fixed` with the reason, and one whose earlier answer of fix came too late has `answer_outdated`. A drift that harvest fixed has no event.

A `ticket_missing` or `merged_without_ticket` event whose item the agent has not tried to link with this body has `"ai_try": true` and the first 4000 characters of the body. These two kinds also have the `ticket_state` and `set_to` a ticket for the item alone would take. A drift event with hooks offered for its kind has `hooks`, each with `name` and `option`.

Two kinds of event are about hook runs, not drifts:

```json
{"key": "hook_due:h0123456789ab", "kind": "hook_due", "action": "run", "run": "h0123456789ab",
 "subject": "https://github.com/<org>/example-app/issues/3",
 "hook": {"name": "create-ticket", "when": "answer", "skill": "example-create-ticket",
          "args": {"milestone": "2027-Q1"}, "then": "announce-ticket"},
 "drift": {"key": "ticket_missing:example-org/example-app#3", "kind": "ticket_missing", "items": ["..."],
           "ticket_state": "no_pr", "set_to": "Not started"},
 "answer": {"at": "2026-12-14T01:00:00+00:00", "note": ""}}
{"key": "hook_outdated:h0123456789ab", "kind": "hook_outdated", "action": "notify", "run": "h0123456789ab",
 "subject": "https://github.com/<org>/example-app/issues/3",
 "hook": {"name": "create-ticket"}, "drift_key": "ticket_missing:example-org/example-app#3",
 "reason": "the drift went away or changed before the hook ran; nothing was run"}
```

A `detect` hook's `hook_due` has its drift's `occurrence` and the time the run that told it began reading (`told_at`) in place of `answer`:

```json
{"key": "hook_due:h23456789abcd", "kind": "hook_due", "action": "run", "run": "h23456789abcd",
 "subject": "https://www.notion.so/3f2a...",
 "hook": {"name": "add-pr-link", "when": "detect", "skill": "example-add-pr-link", "args": {}, "then": ""},
 "drift": {"key": "pr_link_missing:3f2a...:example-org/example-app#34", "kind": "pr_link_missing",
           "field": "link", "ticket": {"id": "3f2a...", "url": "...", "title": "Fix login timeout", "status": "In review"},
           "items": [{"key": "example-org/example-app#34", "url": "...", "title": "...", "state": "OPEN",
                      "pr_state": "open", "base": "main"}],
           "links": {"example-org/example-app#34": {"ticket": "3f2a...", "by": "url", "route": "item_body"}}},
 "occurrence": "9b1d4c2e7f3a4b6d8e0f1a2b3c4d5e6f", "told_at": "2026-12-14T01:00:00.412+00:00"}
```

An `after_write` hook's `hook_due` has `writes` and the time they returned (`written_at`) in place of `drift` and `answer`:

```json
{"key": "hook_due:h3456789abcde", "kind": "hook_due", "action": "run", "run": "h3456789abcde",
 "subject": "https://www.notion.so/3f2a...",
 "hook": {"name": "draft-status-fix", "when": "after_write", "skill": "example-draft-status-fix", "args": {},
          "then": "announce-status-fix"},
 "writes": [{"key": "status_mismatch:3f2a...:landed:In review", "kind": "status_mismatch",
             "ticket": {"id": "3f2a...", "url": "...", "title": "Fix login timeout", "status": "In review"},
             "items": ["..."], "links": {"...": "..."}, "ticket_state": "landed", "set_to": "Done",
             "from": "In review", "to": "Done", "cause": "github_moved"}],
 "written_at": "2026-12-14T01:00:03.120+00:00"}
```

`subject` is the URL the case's Orca item links: the ticket's for `issue_missing`, `ticket_gone`, `status_mismatch`, `all_prs_closed`, and `pr_link_missing`, the first item's for the other kinds (empty when unknown), and the first written ticket's for an `after_write` hook. The `drift` of `hook_due` has the same fields as a drift event. An `after_hook` run's `drift`, or `writes`, is the one its first hook's `hook_due` had, and the event also has `parent` (`run`, `hook`, `result`).

## State files

All in `state/harvest/`. Each file has one writer.

| File | Written by | Holds |
|---|---|---|
| `decisions.json` | `ledger.py` only | Your links and `none`s, the AI's links, AI links you rejected, your answers on fixing a status with the drift's `occurrence` and the status and `set_to` you were asked about, and the hook runs (`hooks`: the hook, the drift with its `occurrence` and `subject` (an answer or a `detect` run), or the `writes` of an `after_write` run, your note, the parent run, the drift view it started on (`view`), and when it started, finished, and with what result) |
| `observed.json` | the precheck only | URL links, a cache of issues and PRs, `find_by_url` results, the GitHub URLs in ticket bodies, the items the AI has tried, the status of each ticket the run saw or wrote, each status write (`writes`), the writes a run has sent but not yet recorded (`pending`), the owner's answers it already said were outdated (`outdated`), the hook runs it told the agent about (`hooks`), the `detect` runs it told, and whether it told their drift after an ok run (`detect`), the done hook runs whose tickets it read again (`reread`), the links written into ticket bodies (`appended`), and the tickets appended to whose bodies the next run reads again (`reread_tickets`) |
| `precheck.lock` | the precheck only | The lock that keeps a second precheck run from starting |
| `seen.json` | the precheck only | When the run that last wrote it began reading (`saved_at`), the drift there is now, each with its `occurrence` (an id that is new each time the drift appears), the link of its case's Orca item (`subject`), and a status drift's cause with the status and `set_to` it was found with |
| `pending.json` | the precheck | The events of one run, waiting for the agent |
| `processing.json` | `state.py claim` | The events the agent is working on |
| `stop.json` | the precheck | Why it stopped, and whether the agent told you |
| `last-run.json` | the precheck | Counts, API calls, time, and `notes` of the last run |
| `snapshot.jsonl` | `precheck.py --shadow` only | The links, drift, and API counts of the last shadow run (see [Normalized JSONL](#normalized-jsonl)) |

## Tracker adapters

`tracker.adapter: notion-codex` uses `scripts/notion_adapter.py`, which calls only Notion's read tools, `notion-get-self`, `notion-get-version-changes`, and `notion-update-page` through Codex. `notion-update-page` sets only the status property, to one of its options, on a row of the data source, or adds one section of GitHub URLs at the end of such a row's body. Another tracker needs an executable that takes `--home DIR <op>`, reads JSON on stdin, and writes JSON on stdout. On failure it exits 1 with `{"error": {"kind", "message"}}`; `kind` `account` stops the precheck with 13, `schema` with 14, anything else with 15. The ops and their shapes are in the docstring of `scripts/notion_adapter.py`. `schema` returns the type of each property, which must include one `last_edited_time`, a `url_pattern` regex whose `id` group finds a ticket id in a GitHub body, and the options of the status property. `list` gets `{"view_url", "seconds"}`: the view as written in the config and a time budget. It returns `{"tickets", "complete"}`, every ticket in that scope, or with `complete` false the ones read before the budget ran out. A ticket's `updated_at` is the last edit's time, to the millisecond; a cached body is read again when it changes. `self` returns `{"user_id"}`, the owner's tracker user. `history` gets `{"since"}` and returns `{"since", "tickets"}`: where its changes start, and for each ticket with a property edited after that, `{"status", "editors"}`, the status it ended with (`null` when the status ended as it began) and the users who edited it. When it cannot read the history, it returns `{"since": "", "reason"}`. `set_status` gets `{"id", "status", "from"}`, reads the ticket again, and sets the status only while it is still `from`: it returns `{"ok": true}`, or `{"ok": false, "status"}` with the status it found. When it fails, kind `refused` (nothing sent) or `write` (the tracker rejected the write) says the tracker took no write; any other kind tells harvest the write may have landed. `append` gets `{"id", "urls"}`, adds a heading and the GitHub URLs at the end of the ticket's body, and returns `{"ok": true}`. Ticket ids compare without case or dashes.

## Tests

```bash
./orca/automations/harvest/tests/test-harvest.sh
```

They never call GitHub or Notion. `tests/fake_gh.py` stands in for `gh`, `tests/fake_tracker.py` for the adapter, and an in-memory server for Codex.
