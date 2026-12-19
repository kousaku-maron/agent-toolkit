---
name: harvest-status-writes
description: harvest がチケットのステータスを書くときに、人の編集・GitHub の動き・遅れて届くオーナーの答え・落ちた実行・重なった実行との順番で、人が設定したステータスを上書きしないかを TLA+ のモデルと TLC で確かめる。orca/automations/harvest/ の precheck.py、ledger.py、notion_adapter.py の書き込みまわりを変えたときに使う。
---

# harvest status writes

`HarvestStatus.tla` models one ticket while harvest's precheck fixes its Notion status and tells an `after_write` hook about its write. People, a person `ignored_setters` names, a hook's skill, the PR on GitHub, the owner's late answer, the owner switching `actions.status_mismatch` to `ignore` and back, crashes, and a second run all act in any order. TLC checks every order within the bounds of each config in `configs/`.

## When to use

Run it when a change touches a function in the coverage record below, or the order in which `precheck.run` reads and writes `seen.json`, `observed.json`, `decisions.json`, or `pending.json`.

## Run

```bash
.claude/skills/harvest-status-writes/check.sh            # every config, 5 to 15 minutes
.claude/skills/harvest-status-writes/check.sh Gap NoGap  # some configs
```

`check.sh` downloads `tla2tools.jar` 1.7.4 once into `.cache/tla/` (gitignored), checks its SHA-256, and runs TLC with one worker. One worker makes TLC search breadth first, so each broken rule shows its shortest path. When a rule breaks, `check.sh` prints the path as TLC action names, drops the rule, and reruns until every rule left holds. It then compares every verdict with `expected.tsv`. It exits 0 only when every verdict is the expected one. It needs `java` (JDK 11 or later) and, on the first run, network access.

Read every result with the `/statechart` skill, and pass it `view.mjs` as the view. It tells each shortest path in plain words and draws the chart in Mermaid. Above 500 states, it draws only the bug paths.

## Properties

| Rule | In one sentence | The harm when it breaks |
|---|---|---|
| `NoOverwriteOfFreshEdit` | harvest does not replace a status a person set since harvest last looked, unless `fix_status` is `auto` for that person's cause | A person's decision is undone without anyone being asked |
| `NoStaleAnswer` | A write made on the owner's answer lands only on the status the answer was about, with no write by harvest since, and answers the latest ask about the drift | An old "fix" undoes a later edit, or answers an ask the owner has not answered yet |
| `NoDoubleWrite` | harvest writes one drift once | The same fix is written twice |
| `NoSelfAsPerson` | harvest never takes its own write for a person's edit; an `unknown` cause names no one | harvest asks about its own write, or under `auto` writes again |
| `RightPerson` | The cause names the person who changed the status, and a drift a person's status edit made is not taken for GitHub moving on | The other person's status is handled under the owner's `fix_status`, or harvest keeps silent about it, or writes it under `github_moved: auto` |
| `NoSilenceOfOthers` | harvest keeps silent about a drift only when an ignored setter changed its status | A status the owner or someone else set is neither written nor told |
| `NoNoticeWithoutWrite` | harvest tells `after_write` only about a write of its own that landed | A bot announces a fix harvest never made |
| `NoDoubleNotice` | harvest tells `after_write` about each landed write at most once | A bot announces the same fix twice |
| `DriftNotLeft` | A drift goes away, or the owner is told about it, or harvest keeps silent about it because only an ignored setter changed it or `actions` ignores its kind | The ticket stays wrong and nobody knows |

A person who sets the status back to what harvest last saw, with no write of harvest's in between, does not count as a fresh edit. A write that sets the value the ticket already shows does not count as an overwrite. A write the owner sets back and harvest writes again is a new write, so telling it again is not a double notice. A write is told in the `pending.json` of the run that made it; the model takes that step as the moment the agent is told. A write is told even when a person sets the status back between the write and `pending.json`: it landed, and the `then` hook's check before a post covers that (see Left out). A write on the owner's answer is the owner's decision, so `NoStaleAnswer` checks it, not `NoOverwriteOfFreshEdit`. The cause `ignored_setter` is never written, so a write over a status an ignored setter just set breaks `NoOverwriteOfFreshEdit`. A drift a person's status edit made is one whose status a person set while GitHub was as it is now; a status set back where harvest last saw it, with no write of harvest's in between, makes none, as for a fresh edit. An ask replaces the asks before it about the same drift, so an answer to an earlier one is stale. For `DriftNotLeft`, a drift is silent while `seen.json` holds its cause as `ignored_setter` or the config ignores its kind, and the owner stays told about a drift until a run sees it gone or harvest writes, so a person who changes the status and changes it back between two runs does not undo the telling. `DriftNotLeft` assumes weak fairness for each run's own steps: a run that can take its next step eventually does. People, GitHub, the owner, crashes, and a failing write get no fairness, because they may never act.

## Configs and bounds

Every config has one ticket, one PR that can land once (`open` to `landed`), and the statuses `InReview`, `Done`, and `Blocked`. `actions.status_mismatch` reports the drift and never changes, unless the table says otherwise. `open` allows only `InReview` and sets it; `landed` allows only `Done` and sets it; no state allows `Blocked`. `fix_status` is the example config's: `github_moved: auto`, `owner_changed: ask`, `other_changed: ask`. The owner and someone else set the status and edit other properties, any number of times up to the bounds, and nobody is an ignored setter, unless the table says otherwise.

| Config | What it adds | Status edits by people |
|---|---|---|
| `Base` | One run, no gap, no crash | 2 |
| `Gap` | An edit can land between `set_status`'s read again and its write | 1 |
| `NoGap` | `Gap` without the gap | 1 |
| `CrashBetweenFiles` | One crash after `seen.json` is written and before `observed.json` | 1 |
| `CrashAfterWrite` | One crash after the Notion write and before any state file | 1 |
| `CrashAnywhere` | One crash before any step, and one edit of another property | 1 |
| `Overlap` | Two runs started together; `precheck.lock` lets one through | 1 |
| `OverlapGap` | `Overlap` with the gap; no `DriftNotLeft` | 0 |
| `Editor` | One edit by a person to a property other than the status | 1 |
| `NoHistory` | `CrashAfterWrite` where any run may find the version history unreadable, and one edit of another property | 1 |
| `HookEdits` | Two edits of another property by the owner, as a hook's skill makes them, at any step, between `Journal` and the write included | 1 |
| `AfterWrite` | One crash after `pending.json`. Only the owner sets the status, so a write the owner sets back is asked about, and the owner's answer writes and tells again | 1 |
| `IgnoredSetter` | One person `ignored_setters` names, for every drift. The ignored person and the owner each set the status at most once; the ignored person edits another property once; nobody else edits | 2 |
| `FailedWriteCrash` | One crash after the write, landed or failed, and before `observed.json`. Only someone else sets the status | 2 |
| `FailedWriteCrashAuto` | One crash just before the write, or after it lands or fails and before any state file. `owner_changed` is `auto` | 1 |
| `UnsureWrite` | `CrashAfterWrite` where `set_status` may fail in a way that says nothing of the write, as a timeout does, and the write may land anyway (`WriteUnsure`) | 1 |
| `ActionToggle` | The owner switches `actions.status_mismatch` to `ignore` and back, twice in all (`OwnerSetsAction`). Only the owner sets the status. `github_moved` is `ask`, so a drift taken for GitHub moving on is asked about | 1 |

Each config stays under 140,000 states, and takes at most a few minutes on one worker; `CrashAnywhere`, `IgnoredSetter`, `NoHistory`, and `FailedWriteCrash` are the largest. A rule that holds under a config holds only within its bounds.

## What the current code breaks (`expected.tsv`)

Each line below is a `breaks` row of `expected.tsv`, at the sync commit. Every other config and rule holds.

- **The gap** (`Gap`: `NoOverwriteOfFreshEdit`). The PR lands. harvest reads In review and decides to write Done. It reads the page again and sees In review. Someone sets Blocked. harvest writes Done over it. `NoGap` holds the same rule, so the gap alone causes this. This is a known limit: Notion has no conditional write.
- **A write that fails and lands anyway** (`UnsureWrite`: `NoSelfAsPerson`). `set_status` times out after Notion took the write. The run records a failed write and the status it read, so the next run takes harvest's own write for a person's edit. This is a known limit: the adapter cannot tell. A run that dies first leaves the write pending, and `settle` decides it from the ticket. With two status edits by people, a person who then sets the status `set_to` is taken for that write too, as with a crash after any write.

`RightPerson` holds in every config. The cause comes from everyone who edited the ticket in the version history since the status the last run saw, and the person who set the status now is always among them, so a cause that names one side is right. The same holds for `ignored_setter`, which needs every editor to be an ignored setter; an ignored setter among other editors gives `unknown`, and the owner is asked. It broke (`Editor` and `CrashAnywhere`) while the cause came from the page's last editor (`last_edited_by`).

Fixed at `2277e3e`, each shown by a check that breaks when the fix is taken out of the model: the crash between `seen.json` and `observed.json` (`save`), the crash after the write and a revert (the edit check in `settle`), overlapping runs (`state_lock`), and a revert right after harvest's write that nobody was told about (`undone`). Fixed at `f84856c`: a write that never landed, then a body edit. The ticket still shows the status before the write, so `settle` cannot tell a write that never landed from one set back, and the cause is `unknown` instead of the body's editor. Fixed at `20e21b8` and `a62b7c8`: a run that dies around a failed write. `journal_to` wrote the pending write over the drift's write record and the ticket's status record, and a failed write stayed pending, so the next run lost the record of a write that landed before (`FailedWriteCrashAuto`: `DriftNotLeft`) or took a person's later edit for harvest's write (`FailedWriteCrash`: `NoOverwriteOfFreshEdit` and `NoStaleAnswer`). Pending writes are now kept apart, and a write the adapter says it never made (deferred, or failed with kind `refused` or `write`) is dropped from them at once. Any other failure stays pending. Fixed for issue #119: a crash between `pending.json` and `seen.json` (`FailedWriteCrash`: `DriftNotLeft`). A write fails and is told. Someone sets another status, and the next run tells that drift and dies before `seen.json`. Someone sets the status back. `seen.json` still held the first drift, so the next run took it for one the owner knew about and told no one. A run now writes `seen.json` without the drifts it found gone, and still without the new ones, before `pending.json` (`DropGone`). Fixed in the same change that added `ActionToggle`: a drift reported again after `ignore` (`ActionToggle`: `RightPerson` and `NoStaleAnswer`). `plan_fixes` left out a drift of a kind `actions` ignores, so `seen.json` kept no cause for it, and when the kind was reported again the drift's cause was decided anew from a status record that already showed it: the owner sets Blocked while the kind is ignored, and the run after the switch back takes it for GitHub moving on, which `github_moved: auto` writes. The drift also kept its `occurrence`, so an answer to an ask before the ignore answered the ask after it. `plan_fixes` now decides the cause of each drift `seen.json` does not hold, under any action, keeps the one it holds, and a drift reported again gets a new `occurrence` (`precheck.occurrence`). Fixed after that: a write that never landed, from a run that died (`FailedWriteCrashAuto`: `RightPerson`). The owner sets the status, and a run decides to write under `owner_changed: auto` and dies before the write. `settle` found the status before the write, with no edit since, and set the ticket's status record to that status at the dead run's `read_at`. That status already showed the drift, and `seen.json` never held it, so the next run took the owner's edit for GitHub moving on, and asked under `github_moved: ask`. `settle` now leaves the status record as the last run saved it, and sets it only for an uncertain write. `FixStatusTest.test_an_owners_edit_whose_write_never_landed_keeps_its_cause` replays the path: `set_fix(github_moved="ask", owner_changed="auto")`, `edit("In review", OWNER)`, `precheck_dying_after("observed.json")`, then `events()` writes In progress and tells no one.

Kept by checks that break when the guard is taken out of the model (see Changing the model): the mixed editors case of `fix_cause`, the check that the version history shows the status the run read, and the edit check in `settle`.

## Code map and coverage

The header of `HarvestStatus.tla` maps each action to the code. Code that the model covers:

- `orca/automations/harvest/scripts/precheck.py`: `main` (the lock), `state_lock`, `run` (with `read_at`, a drift that is new because its kind is reported again after `ignore`, `occurrence`, the `seen.json` written before `pending.json`, no event for an ignored setter's drift, the `asked` mark of a drift's `ask` event in `seen.json`, and the `after_write` events in `pending.json`), `after_write_events`, `stamp`, `save`, `History`, `plan_fixes` (with the ignore mode of an ignored setter and of a kind `actions` ignores), `apply_fixes`, `journal_to`, `settle` (with its uncertain writes), `undone`, `next_statuses`, and the reads in `plan` and `list_tickets`
- `orca/automations/harvest/scripts/model.py`: `detect` (the `status_mismatch` key), `changes_since`, `fix_cause` (with the ignored setters), `fix_mode`
- `orca/automations/harvest/scripts/harvest.py`: `user_id`, `IgnoredSetter.matches`
- `orca/automations/harvest/scripts/ledger.py`: `answer_fix` (an answer only to a drift `seen.json` marks `asked`)
- `orca/automations/harvest/scripts/notion_adapter.py`: `Notion.history`, `Notion.set_status`
- `orca/lib/notion_codex.py`: `NotionSession.version_changes`

Sync commit: `5e6c6bd` (#124, which keeps a write pending when its failure may have landed). The model describes the covered code at this commit. Move it forward only after you confirm that the model still describes the code at the new commit.

```bash
git log --oneline 5e6c6bd..HEAD -- orca/automations/harvest/scripts/ orca/lib/notion_codex.py
```

Every commit this prints may need the model updated.

## A real bug or a modeling error

When a verdict changes, replay the shortest path against the real code before you trust it. `FixStatusTest` in `orca/automations/harvest/tests/test_harvest.py` runs the real precheck against a fake tracker. In a scratch test, take one step per action:

- `PersonSetsStatus` is `self.edit(status, OWNER or OTHER)`, and `PersonEditsProperty` is `self.edit_title(OWNER or OTHER)`. Each adds an entry to the fake tracker's version history. The person `"ignored"` is a user that the test config's `ignored_setters` names, in an entry with no filters.
- `GitHubMoves` sets `self.gh["items"]` to a merged PR.
- A whole run is `self.events()`, and `OwnerAnswers` is `self.ledger("fix", key)`. `OwnerSetsAction` is `self.set_action("ignore")`, and `self.set_action()` sets it back.
- A Notion write that landed is `self.landed(set_to)`, because the fake tracker never changes a status itself. Its version history already has the write as the owner's edit, unless `self.tracker["write_lost"]` is set.
- An unreadable version history (`HistoryFails`) is `self.tracker["history_unreadable"] = "<reason>"`.
- `CrashAfterWrite` is `self.tracker["kill_after_write"] = True`.
- `WriteFails` is `self.tracker["fail"] = {"set_status": {"kind": "write", "message": "<reason>"}}`, and `WriteUnsure` is the same with another kind, such as `"connector"`; a `WriteUnsure` that lands is that, then `self.edit(set_to, OWNER)`. A crash right after it, before `pending.json`, is `self.precheck_dying_after("last-run.json")`.
- A crash right after a state file is written is `self.precheck_dying_after("<file>.json")`. A run with events writes `seen.json` twice: `DropGone` first, then `CommitSeen`. `"seen.json"` dies after the first, and `"seen.json:2"` after the second. The first `observed.json` a run writes is the journal, before `set_status`.

If the real code does not do what the path says, the model is wrong until you prove otherwise. Fix the model, not the property.

## Changing the model

- Change the model when the code changes. Never weaken a property or a bound to make a rule hold.
- Then run `orca/automations/harvest/tests/test-harvest.sh`. Its `test_oracle.py` runs the real code in random scenarios and asks TLC whether this model can take the same steps (`orca/automations/harvest/tests/oracle/HarvestStatusTrace.tla` maps them). A trace it rejects is a difference between the model and the code.
- An intended fix turns a `breaks` row into `holds`. Edit `expected.tsv` in the same change, and say which path the fix closes.
- Check that a property can still fail. Each of these takes one guard back out of the model, and the config named after it breaks:
  - drop `~new` and the `fixesOcc` check from `fix` (before `c1a6ae9`): `Base` breaks `NoStaleAnswer`;
  - make `Uncertain` empty, so a write whose ticket still shows the status before it is never made (`settle` without its edit check): `CrashAfterWrite` breaks `NoOverwriteOfFreshEdit`;
  - make `FixCause` name the owner whenever the owner is among the editors (no mixed case): `Editor` and `Base` break `RightPerson`;
  - make `FixCause` give `ignored_setter` whenever an ignored setter is among the editors (`Editors(h, prevAt) \cap Ignored # {}` in place of `\subseteq Ignored`): `IgnoredSetter` breaks `RightPerson` and `NoSilenceOfOthers`, through the ignored person setting the status and then the owner setting it, both before a run;
  - drop `EndStatus(h, prevAt) # s` from `FixCause` (no check that the history shows the status the run read): `Base`, `Editor`, and `CrashAnywhere` break `RightPerson`, through a status edit right after harvest's write that the write's record time misses;
  - drop the `Others(i)` line from `Start` (no lock): `Overlap` breaks `NoOverwriteOfFreshEdit`, `NoSelfAsPerson`, and `NoStaleAnswer` within seconds, and then searches past 10 million states for the rest, so stop it there;
  - set `undone` to `FALSE`: `NoGap` breaks `DriftNotLeft`;
  - leave a failed write pending (`UNCHANGEDExceptRun` in place of `Unsent(i)` in `WriteFails`): `FailedWriteCrash` breaks `NoOverwriteOfFreshEdit` and `NoStaleAnswer`;
  - set the status record to the status before a write that never landed (`<<k[2], at[k]>>` for `NotLanded` in `SettledStatus`): `FailedWriteCrashAuto` breaks `RightPerson`, through the owner's edit that a run dies before writing;
  - drop the drift's write record when `settle` finds a pending write never landed (`"-"` in place of `w[k]` in `Settled`): `FailedWriteCrashAuto` breaks `DriftNotLeft`;
  - make `DropGone` leave `seen.json` as it is: `FailedWriteCrash` breaks `DriftNotLeft`, through the path of issue #119 above;
  - commit `observed.json` before `seen.json`, with the `ackVer` lines on the run's last step, and crash before `commitSeen`: `CrashBetweenFiles` breaks `NoOverwriteOfFreshEdit`;
  - decide the cause anew for a drift reported again after `ignore` (`decided == new` in `ReadGitHub`): `ActionToggle` breaks `RightPerson`, through the owner setting the status while the kind is ignored;
  - keep the occurrence of a drift reported again after `ignore` (`IF inSeen THEN` for `occ` in `ReadGitHub`): `ActionToggle` breaks `NoStaleAnswer`, through an answer to the ask before the ignore;
  - tell `after_write` also about each pending write that `settle` finds at its status (`m.s = SetTo(k[1])` in `ReadGitHub`, told at `CommitPending`): `CrashAnywhere` breaks `NoNoticeWithoutWrite`, through a run that dies before the write and a person who then sets the same status, and `NoDoubleNotice`, through a run that dies after `pending.json`.

## Left out

- One ticket, one drift kind (`status_mismatch`), one PR that only lands, and three statuses. `all_prs_closed` follows the same write path.
- One `ignored_setters` entry that matches every drift. An entry whose `kinds`, `ticket_states`, or `statuses` do not match leaves its user an ordinary person, as `other` is. Every state has a `set_to`, so the cause that `plan_fixes` decides for a drift with no `set_to` is not in the model.
- A hook's skill writes no status of a ticket that exists, so it is an edit of another property by the owner. The ledger of hook runs (`answer`, `hook-start`, `hook-done`) writes no status, and the tests in `orca/automations/harvest/tests/` cover it.
- `detect` hooks. They never run for `status_mismatch` or `all_prs_closed`, so they decide no write, and their skill's edit of a ticket is the hook edit above, which `HookEdits` places at every step. Telling a `detect` run once per drift appearance is in `observed.json`, `seen.json`'s `saved_at`, and the ledger, which `DetectTest` covers, a drift that comes back after two runs died after `pending.json` included.
- Unknown causes other than an unreadable version history: a new ticket, an unknown owner, and a history that does not reach back to the last run (one call reads at most 7 days).
- Incomplete scope reads, the baseline run, `--dry-run`, `--shadow`, and `busy` (it only delays a run). `actions` for `status_mismatch` only, read when a run starts; a config edit during a run takes effect on the next.
- The agent's own steps: claiming `pending.json`, Orca items, and telling an outdated answer once. A committed `ask` event is an open ask. The code keeps the `asked` mark after an answer, so the owner can answer the same drift again and the last answer counts; the model takes one answer per ask.
- An occurrence is a token, as in the code (`seen.json`'s `occurrence`, a random id for each new drift). An answer counts when its `occurrence` is that of the `seen.json` entry the run read.
- The version history is a sequence of property edits, and a time is its length then. The run's `read_at` is the length when it reads the view, with no skew between this machine's clock and Notion's. A write's record time is taken as late as the run's last step, a superset of the moment between the write and `stamp()` in which the code can miss an edit.
- One ticket. The code reads the history once for each distinct record time a run needs, so each ticket's row starts at its own record's time, as in the model. Notion merges a row's editors over the whole range of a call, so one call from the earliest time would add editors from before a ticket's own record.
- Edits to the page body are not in the version history of a data source, so the model has none.
- The cache of ticket bodies and `hook_rechecks`, which reads again the bodies of the tickets a done hook run named. A body's URLs decide which ticket a PR links, not when or what harvest writes, and the model's ticket and PR are linked from the start. Reading a body again after a hook only makes the links fresher.
- The append of the owner's links to ticket bodies (`tracker.append_links`). It writes only the body, which the version history of a data source does not hold, and adds URLs of links the owner already made, so it changes neither a status nor a cause.
- The `then` hook after an `after_write` hook, and its check that the written status still stands before a post. A person can change the status between that check and the post, as in the gap. The batch of one run's writes is one ticket's write here.
- Bounds: at most 2 status edits by people, 2 edits of another property, 1 crash, and 2 runs.
