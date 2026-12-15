---
name: harvest-status-writes
description: harvest がチケットのステータスを書くときに、人の編集・GitHub の動き・遅れて届くオーナーの答え・落ちた実行・重なった実行との順番で、人が設定したステータスを上書きしないかを TLA+ のモデルと TLC で確かめる。orca/automations/harvest/ の precheck.py、ledger.py、notion_adapter.py の書き込みまわりを変えたときに使う。
---

# harvest status writes

`HarvestStatus.tla` models one ticket while harvest's precheck fixes its Notion status. People, the PR on GitHub, the owner's late answer, crashes, and a second run all act in any order. TLC checks every order within the bounds of each config in `configs/`.

## When to use

Run it when a change touches a function in the coverage record below, or the order in which `precheck.run` reads and writes `seen.json`, `observed.json`, `decisions.json`, or `pending.json`.

## Run

```bash
.claude/skills/harvest-status-writes/check.sh            # every config, about 90 seconds
.claude/skills/harvest-status-writes/check.sh Gap NoGap  # some configs
```

`check.sh` downloads `tla2tools.jar` 1.7.4 once into `.cache/tla/` (gitignored), checks its SHA-256, and runs TLC with one worker. One worker makes TLC search breadth first, so each broken rule shows its shortest path. When a rule breaks, `check.sh` prints the path as TLC action names, drops the rule, and reruns until every rule left holds. It then compares every verdict with `expected.tsv`. It exits 0 only when every verdict is the expected one. It needs `java` (JDK 11 or later) and, on the first run, network access.

Read every result with the `/statechart` skill, and pass it `view.mjs` as the view. It tells each shortest path in plain words and draws the chart in Mermaid. Above 500 states, it draws only the bug paths.

## Properties

| Rule | In one sentence | The harm when it breaks |
|---|---|---|
| `NoOverwriteOfFreshEdit` | harvest does not replace a status a person set since harvest last looked, unless `fix_status` is `auto` for that person's cause | A person's decision is undone without anyone being asked |
| `NoStaleAnswer` | A write made on the owner's answer lands only on the status the answer was about, with no write by harvest since | An old "fix" undoes a later edit |
| `NoDoubleWrite` | harvest writes one drift once | The same fix is written twice |
| `NoSelfAsPerson` | harvest never takes its own write for a person's edit | harvest asks about its own write, or under `auto` writes again |
| `RightPerson` | The cause names the person who changed the status | The other person's status is handled under the owner's `fix_status` |
| `DriftNotLeft` | A drift goes away, or the owner is told about it | The ticket stays wrong and nobody knows |

A person who sets the status back to what harvest last saw, with no write of harvest's in between, does not count as a fresh edit. A write that sets the value the ticket already shows does not count as an overwrite. `DriftNotLeft` assumes weak fairness for each run's own steps: a run that can take its next step eventually does. People, GitHub, the owner, crashes, and a failing write get no fairness, because they may never act.

## Configs and bounds

Every config has one ticket, one PR that can land once (`open` to `landed`), and the statuses `InReview`, `Done`, and `Blocked`. `open` allows only `InReview` and sets it; `landed` allows only `Done` and sets it; no state allows `Blocked`. `fix_status` is the example config's: `github_moved: auto`, `owner_changed: ask`, `other_changed: ask`.

| Config | What it adds | Status edits by people |
|---|---|---|
| `Base` | One run at a time, no gap, no crash | 2 |
| `Gap` | An edit can land between `set_status`'s read again and its write | 1 |
| `NoGap` | `Gap` without the gap | 1 |
| `CrashBetweenFiles` | One crash after `observed.json` is written and before `seen.json` | 1 |
| `CrashAfterWrite` | One crash after the Notion write and before any state file | 1 |
| `Overlap` | Two runs that can overlap; only the three rules it breaks (a full search passes 15 million states) | 1 |
| `OverlapGap` | Two overlapping runs with the gap; no `DriftNotLeft` | 0 |
| `Editor` | One edit by a person to something other than the status | 1 |

The bounds keep each config under 25,000 states and a few seconds, except `Overlap`, which takes about 40 seconds to find its three paths. A rule that holds under a config holds only within its bounds.

## What the current code breaks (`expected.tsv`)

Each line below is a `breaks` row of `expected.tsv`, at the sync commit.

- **The gap** (`Gap`: `NoOverwriteOfFreshEdit`). The PR lands. harvest reads In review and decides to write Done. It reads the page again and sees In review. Someone sets Blocked. harvest writes Done over it. `NoGap` holds the same rule, so the gap alone causes this. This is a known limit: Notion has no conditional write.
- **A revert right after harvest's write is never reported** (every config with `DriftNotLeft`). The PR lands, and harvest writes Done. Before harvest's next run, someone sets In review back. Every later run finds the drift in `seen.json` with a write recorded in `observed.json`, so it neither writes nor tells anyone. The owner never learns, even when someone else reverted the write.
- **A crash between `observed.json` and `seen.json`** (`CrashBetweenFiles`: `NoOverwriteOfFreshEdit`). The owner sets Done while the PR is open. harvest reads it, puts an ask on the Orca item, and writes `observed.json` with Done as the status it saw. It dies before it writes `seen.json`. The next run finds the drift new, and the status equal to the one saw, so the cause is `github_moved`, which is `auto`. It writes In review over the owner's Done, while the owner's ask is still open.
- **A crash after the write, then a revert** (`CrashAfterWrite`: `NoOverwriteOfFreshEdit`). The PR lands. harvest writes Done and dies before it saves anything. Someone sets In review back. `settle` sees a status other than Done and takes the write as never made. The cause is `github_moved` again, and harvest writes Done a second time over the person's In review.
- **Overlapping runs** (`Overlap`: `NoOverwriteOfFreshEdit`, `NoStaleAnswer`, `NoSelfAsPerson`; `OverlapGap`: `NoDoubleWrite`). A run reads `seen.json` at its start and `observed.json` later, so a second run's files can land between the two reads. Then the shortest paths show the same `github_moved` overwrite as above, and harvest's own write taken as the owner's edit. A run that decided on the owner's fix can stall before its write while the other run writes In review, sees the PR land, and writes Done. The stalled run reads Done again, the status it decided on, and writes In review over a landed PR. With the gap, two runs both write the same drift. A manual Run now makes the agent run `precheck.py` itself (step 0 of the harvest skill), so it can overlap a scheduled precheck.
- **The last editor is not the status editor** (`Editor`: `RightPerson`). Someone else sets In review, and the owner edits the page body. `last_edited_by` names the owner, so the cause is `owner_changed`. The README documents this limit.

## Code map and coverage

The header of `HarvestStatus.tla` maps each action to the code. Code that the model covers:

- `orca/automations/harvest/scripts/precheck.py`: `run`, `plan_fixes`, `apply_fixes`, `journal_to`, `settle`, `next_statuses`, and the reads in `plan` and `list_tickets`
- `orca/automations/harvest/scripts/model.py`: `detect` (the `status_mismatch` key), `fix_cause`, `fix_mode`
- `orca/automations/harvest/scripts/ledger.py`: `answer_fix`
- `orca/automations/harvest/scripts/notion_adapter.py`: `Notion.set_status`

Sync commit: `c1a6ae9` ("Count an owner's fix answer only for the drift it was given to"). The model describes the covered code at this commit. Move it forward only after you confirm that the model still describes the code at the new commit.

```bash
git log --oneline c1a6ae9..HEAD -- orca/automations/harvest/scripts/
```

Every commit this prints may need the model updated.

## A real bug or a modeling error

When a verdict changes, replay the shortest path against the real code before you trust it. `FixStatusTest` in `orca/automations/harvest/tests/test_harvest.py` runs the real precheck against a fake tracker. In a scratch test, take one step per action:

- `PersonSetsStatus` and `PersonEditsBody` are `self.edit(status, OWNER or OTHER, at)`.
- `GitHubMoves` sets `self.gh["items"]` to a merged PR.
- A whole run is `self.events()`, and `OwnerAnswers` is `self.ledger("fix", key)`.
- A Notion write that landed is `self.edit(set_to, OWNER, <a time after the run>)`, because the fake tracker never changes a status itself.
- `CrashAfterWrite` is `self.tracker["kill_after_write"] = True`.
- `CrashBetweenFiles`, and a second run that read `seen.json` before the first saved it, are both "`seen.json` keeps its content from before the run": copy the file before `self.events()` and write the copy back after it.

If the real code does not do what the path says, the model is wrong until you prove otherwise. Fix the model, not the property.

## Changing the model

- Change the model when the code changes. Never weaken a property or a bound to make a rule hold.
- An intended fix turns a `breaks` row into `holds`. Edit `expected.tsv` in the same change, and say which path the fix closes.
- Check that a property can still fail. For example, in `ReadGitHub`, drop `~new` and the `fixesOcc` check from `fix`, the state before `c1a6ae9`. `Base` then breaks `NoOverwriteOfFreshEdit` and `NoStaleAnswer`: an old answer of fix writes again when the same drift comes back.

## Left out

- One ticket, one drift kind (`status_mismatch`), one PR that only lands, and three statuses. `all_prs_closed` follows the same write path.
- Unknown causes: a new ticket, no `last_edited_by` property, an unknown owner, and the "last edit may be harvest's own write" branch of `fix_cause`. The model assumes that a status that differs from one harvest recorded was edited after it.
- Incomplete scope reads, the baseline run, `--dry-run`, `--shadow`, `ignore` actions, and `busy` (it only delays a run).
- The agent's own steps: claiming `pending.json`, Orca items, and telling an outdated answer once. A committed `ask` event is an open ask.
- `first_seen` is a token, not a time. An answer counts when it was given to the `seen.json` entry the run read. In the code, it counts when its time is at or after that entry's `first_seen`. These differ only for overlapping runs.
- Bounds: at most 2 status edits by people, 1 body edit, 1 crash, and 2 runs.
