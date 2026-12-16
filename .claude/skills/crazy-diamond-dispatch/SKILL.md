---
name: crazy-diamond-dispatch
description: crazy-diamond が PR に worker を起こすときに、人や別の worker の hold、動いている head と base、重なった agent の実行、落ちた実行との順番で、同じ PR に2人が入ったり、動いているブランチに worker を起こしたりしないかを TLA+ のモデルと TLC で確かめる。orca/automations/crazy-diamond/ の precheck.py、state.py、crazy_diamond.py の blocked と lock、SKILL.md の worker の手順を変えたときに使う。
---

# crazy-diamond dispatch

`CrazyDiamond.tla` models one PR while crazy-diamond decides whether to start a worker on it. People push, the base moves, a hold-taker holds and works, two agent sessions act at once, and the precheck, a session, or the hold-taker dies, all in any order. TLC checks every order within the bounds of each config in `configs/`.

## When to use

Run it when a change touches a function in the coverage record below, the order in which `precheck.run` writes `heads.json`, `pending.json`, and `seen.json`, the commands of `state.py` that take `state.lock`, or the worker rules in step 4 of `orca/automations/crazy-diamond/skills/crazy-diamond/SKILL.md`.

## Run

```bash
.claude/skills/crazy-diamond-dispatch/check.sh             # every config, about 5 minutes
.claude/skills/crazy-diamond-dispatch/check.sh Base NoLock # some configs
TLC_WORKERS=1 .claude/skills/crazy-diamond-dispatch/check.sh NoRefuse   # shortest paths, slower
```

`check.sh` downloads `tla2tools.jar` 1.7.4 once into `.cache/tla/` (gitignored), checks its SHA-256, and runs TLC. When a rule breaks, `check.sh` prints the path as TLC action names, drops the rule, and reruns until every rule left holds. It then compares every verdict with `expected.tsv`, and exits 0 only when every verdict is the expected one. It needs `java` (JDK 11 or later) and, on the first run, network access. With more than one TLC worker a path is short but not always the shortest; `TLC_WORKERS=1` gives the shortest.

Read every result with the `/statechart` skill, and pass it `view.mjs` as the view. It tells each path in plain words and draws the chart in Mermaid.

## Properties

| Rule | In one sentence | The harm when it breaks |
|---|---|---|
| `OneWorker` | At most one crazy-diamond worker runs on the PR at any moment | Two workers fix the same branch and push over each other |
| `NoOverlapWithHold` | No crazy-diamond worker runs while a hold-taker works under an end time that has not passed | crazy-diamond's worker and the person or worker who held the PR fix the same branch |
| `QuietBeforeStart` | A worker starts only when the head and base have not moved for `quiet_minutes`, except for a move after the precheck last read GitHub | A worker starts in the middle of someone's push or a base that is still landing |
| `NoPushAfterMove` | A worker pushes only onto the head commit that `next` gave it, never onto a commit someone pushed later | A worker builds on someone else's work in progress, which covers the moves that `QuietBeforeStart` lets through |
| `OneNoticePerExpiry` | The owner is told at most once that a hold ran out | The same expired hold reaches the owner twice |
| `HoldLeavesAndIsTold` | A hold whose taker died leaves `holds.json`, and the owner is told | The PR stays blocked forever, or it unblocks with no word |
| `ConflictNotLeft` | A conflict that stays gets a worker | A conflict waits forever |

`HoldLeavesAndIsTold` and `ConflictNotLeft` assume weak fairness for the precheck, each agent session, each worker, and the clock: a step that can happen eventually does. People, the base, the hold-taker, and crashes get no fairness. A bounded clock would let a long agent run use up the last minutes, so the `Live` configs set `SlowRuns = FALSE`: a minute passes only between agent runs. The other configs let minutes pass anywhere.

## Configs and bounds

Every config has one PR, one kind of change (a conflict), at most 2 moves of the head or base by people (`MaxMoves`), a quiet window of 2 minutes (`Q`), holds of 2 minutes (`D`), and 6 minutes (0 to 5). People stop moving the branch `Q + 1` minutes before the end, so a run can settle.

| Config | What it adds | Checks |
|---|---|---|
| `Base` | One agent session, one hold, no crash | every invariant |
| `Overlap` | Two agent sessions at once: a new run, and an old run that a worker's report woke | every invariant |
| `Crash` | One session crash at any step, and one precheck crash between `pending.json` and `seen.json` | every invariant |
| `Renew` | Two hold commands: a renewal, or a second try after `hold` exited 3 | every invariant |
| `Live` | `Base` with `SlowRuns = FALSE` | both liveness rules |
| `LiveCrash` | `Crash` with `SlowRuns = FALSE` | both liveness rules |

The other configs each take one guard out of the code, and the rule the guard keeps breaks. They prove that each rule can fail.

| Config | The guard taken out | Breaks |
|---|---|---|
| `Today` | The quiet window, holds, and the worker's start check: the code before them | `QuietBeforeStart`, `NoPushAfterMove` |
| `NoLock` | `state.lock` in `state.py` (`next` and `hold` read and write in two steps), with two sessions | `OneWorker`, `NoOverlapWithHold` |
| `NoHoldCheck` | The hold check in `crazy_diamond.blocked` | `NoOverlapWithHold` |
| `NoRefuse` | `hold`'s exit 3 when a worker runs on a held PR | `NoOverlapWithHold` |
| `NoStartCheck` | The worker's check that the branch is at `head_sha` | `NoPushAfterMove` |
| `Retry` | The rule not to pull and push again after a rejected push | `NoPushAfterMove` |
| `NoUntilCheck` | `route`'s check that the expired hold's `until` matches, with two holds | `NoOverlapWithHold` |

## What the current code breaks (`expected.tsv`)

- **An agent run that dies in the middle** (`LiveCrash`: `ConflictNotLeft`). The path: a run claims the conflict, routes it, and `next` marks the PR `running`; the session dies before `worker-start`. The record stays `running` with no worker, so nothing starts on the PR until the owner runs `state.py done`. A session that dies after its claim and before `route` loses the conflict the same way: `precheck.busy` drops the stale `processing.json` after 60 minutes, and `seen.json` already records the conflict. Both were so before the quiet window and holds, and are left for a later change. `HoldLeavesAndIsTold` holds in the same config, because the precheck emits an expired hold again until `route` removes it.

Found by the model before the code was written, and fixed in the design:

- `next` read `moved_at` from `seen.json`, which the precheck writes after `pending.json`. A run that claimed `pending.json` before the precheck wrote `seen.json`, or a precheck that died in between, let `next` start a worker on an old `moved_at` while the base moved (`QuietBeforeStart`). `moved_at` now lives in `heads.json`, which the precheck writes before `pending.json`.

## Code map and coverage

The header of `CrazyDiamond.tla` maps each action to the code. Code that the model covers, in `orca/automations/crazy-diamond/`:

- `scripts/precheck.py`: `run` (the order of `write_heads`, `pending.json`, and `seen.json`; `startable`), `plan` (the deferral of a blocked PR's conflict), `track_heads`, `expired_holds`, `busy`
- `scripts/crazy_diamond.py`: `blocked`, `hold_matches`, `locked`
- `scripts/state.py`: `claim`, `route` (the queue and `hold_expired`), `next_worker`, `done`, `hold`, `release`, and `main` (which commands take the lock, and `finish`)
- `skills/crazy-diamond/SKILL.md`: step 3 (start one worker per `next`), step 4 (the start check, and no pull and push again), step 5 (`done`, then `next`)

Sync commit: `a3a8b7b` ("Make crazy-diamond workers skip events someone already handled"). The model describes the covered code at this commit. Move it forward only after you confirm that the model still describes the code at the new commit.

```bash
git log --oneline a3a8b7b..HEAD -- orca/automations/crazy-diamond/scripts/ orca/automations/crazy-diamond/skills/
```

Every commit this prints may need the model updated.

## A real bug or a modeling error

When a verdict changes, replay the path against the real code before you trust it. `orca/automations/crazy-diamond/tests/test_crazy_diamond.py` runs the real scripts against a fake `gh`. In a scratch test, take one step per action:

- `BaseMoves`, `OtherPush`, `HolderPush`, and `WorkerPush` are `self.set_prs(pr_node(..., sha=..., base_sha=..., mergeable=...))`.
- `Tick` is backdating `moved_at` in `heads.json` or `until` in `holds.json`, as the `QuietWindow` and `HoldExpiry` tests do.
- `PRead` and `PWriteSeen` are one `self.precheck()`. A crash between them is not reachable from a test; write `pending.json` and leave `seen.json` as it was.
- `Claim`, `Route`, `Next`, `Done`, and `Finish` are `self.run_script("state.py", "claim" | "route" | "next" | "done" | "finish", ...)`.
- `Hold` and `HolderRelease` are `self.run_script("state.py", "hold" | "release", REPO, target, ...)`.

If the real code does not do what the path says, the model is wrong until you prove otherwise. Fix the model, not the property.

## Changing the model

- Change the model when the code changes. Never weaken a property or a bound to make a rule hold.
- An intended fix turns a `breaks` row into `holds`. Edit `expected.tsv` in the same change, and say which path the fix closes.
- A new guard gets a constant and a config that sets it to `FALSE`, so that `check.sh` shows the rule it keeps breaking.
- To see the `heads.json` fix matter, write `heads` in `PWriteSeen` instead of `PRead` (keep the new value in a `preHeads` variable between them, as `preSeen` does): `Crash` breaks `QuietBeforeStart`, through a run that claims `pending.json` before the precheck writes the rest.

## Left out

- One PR, and only conflicts. CI failures and comments take the same deferral path in `plan`. Two PRs and `max_parallel_workers` are left to the tests.
- Holds by branch glob: a glob that matches the PR is the same hold as its number. Matching is left to the tests.
- The worker's `git fetch` and compare, and git's refusal of a push that is not a fast-forward, are one step each. A worker does not crash; a worker that never reports keeps its record `running`, which the owner frees with `state.py done`.
- A session that dies after `next` and before `worker-start` leaves the record `running` with no worker. Nothing else starts on the PR, and `hold` exits 3 for it, until the owner runs `state.py done`.
- A session that dies after `route` removed an expired hold and before it told the owner loses that notice. `route` is where the notice counts, so it is never told twice.
- The hold-taker stops working when its end time passes. A taker that works on past it, without holding again, can overlap a worker. The model does not cover a hold-taker that never holds.
- A base that keeps moving (a busy default branch) keeps its PRs waiting; the model stops all moves before its end, so it does not show this.
- The precheck runs only when `pending.json` does not exist. The code also runs it on a `pending.json` older than 15 minutes and merges the old events by key, so a `hold_expired` event can appear twice in one claim; `route` tells the owner once either way.
- The precheck runs every minute it is not busy, and two prechecks never run at once. The agent's manual precheck (step 0 of the crazy-diamond skill) is not modeled.
- Orca items, the agent's messages, `orca orchestration` mail, and GitHub's own `mergeable` delays (`UNKNOWN`) are not in the model.
- What a worker writes on GitHub other than a push (the "Replies" rules in step 4) is not in the model. Two workers never post to one PR at once because `OneWorker` holds, and a worker that repeats a post skips it by the reply's hidden mark, which is per comment and needs no dispatch state.
- Bounds: one PR, 2 moves, 2 sessions, 1 session crash, 1 precheck crash, 2 holds, 6 minutes.
