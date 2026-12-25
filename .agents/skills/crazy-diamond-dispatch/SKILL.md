---
name: crazy-diamond-dispatch
description: crazy-diamond が PR に worker を起こすときに、人や別の worker の hold、ほかの人の push、重なった agent の実行、落ちた実行との順番で、同じ PR に2人が入ったり、ほかの人の push の上に worker が push したりしないか、head が動いて止まった仕事がやり直されるかを、また、積み重なった PR が下から順に進み、待っている PR がいつか始まるかを、TLA+ のモデルと TLC で確かめる。orca/automations/crazy-diamond/ の precheck.py、state.py、outlook.py、crazy_diamond.py の blocked と lock、SKILL.md の worker の手順、orca/lib/ の pr_stack.py と worker_runs.py を変えたときに使う。
---

# crazy-diamond dispatch

Two models, checked by TLC in every order of steps within the bounds of each config in `configs/`:

- `CrazyDiamond.tla` has one PR while crazy-diamond decides whether to start a worker on it. People push, the base moves, a hold-taker holds and works, two agent sessions act at once, a worker that finds the head moved stops and its work is done again, and the precheck, a session, a worker, or the hold-taker dies.
- `CrazyDiamondStack.tla` (configs `Stack*`) has several PRs, some stacked on others, and decides which one starts. A fix goes up from a lower PR into the ones above, workers die, hang, or stop because someone pushed, and a person holds a PR.

## When to use

Run it when a change touches a function in the coverage record below, the order in which `precheck.run` writes `heads.json`, `pending.json`, and `seen.json`, the commands of `state.py` that take `state.lock`, `orca/lib/pr_stack.py`, `orca/lib/worker_runs.py`, or step 3 and the worker rules in step 4 of `orca/automations/crazy-diamond/skills/crazy-diamond/SKILL.md`.

## Run

```bash
.agents/skills/crazy-diamond-dispatch/check.sh             # every config, about 40 minutes with TLC_WORKERS=5
.agents/skills/crazy-diamond-dispatch/check.sh Base NoLock # some configs
TLC_WORKERS=1 .agents/skills/crazy-diamond-dispatch/check.sh NoRefuse   # shortest paths, slower
```

`check.sh` downloads `tla2tools.jar` 1.7.4 once into `.cache/tla/` (gitignored), checks its SHA-256, and runs TLC. When a rule breaks, `check.sh` prints the path as TLC action names, drops the rule, and reruns until every rule left holds. It then compares every verdict with `expected.tsv`, and exits 0 only when every verdict is the expected one. It needs `java` (JDK 11 or later) and, on the first run, network access. With more than one TLC worker a path is short but not always the shortest; `TLC_WORKERS=1` gives the shortest.

Read every result with the `/statechart` skill, and pass it `view.mjs` as the view. It tells each path in plain words and draws the chart in Mermaid.

## Properties of one PR

| Rule | In one sentence | The harm when it breaks |
|---|---|---|
| `OneWorker` | At most one crazy-diamond worker runs on the PR at any moment | Two workers fix the same branch and push over each other |
| `NoOverlapWithHold` | No crazy-diamond worker runs while a hold-taker works under an end time that has not passed | crazy-diamond's worker and the person or worker who held the PR fix the same branch |
| `NoPushAfterMove` | A worker pushes only onto the head commit that `next` gave it, never onto a commit someone pushed later | A worker builds on someone else's work in progress. A worker may start while people push, so this rule is what keeps it off their commits |
| `OneStopPerPush` | Each worker that stops because the head moved met a push of its own, by a person or by the crazy-diamond worker before it | A worker starts on a head already known to be old, and uses up a try |
| `RetriesEnd` | Work is done again at most `MAX_MOVED_STOPS` times in a row before the owner is asked | Someone who keeps pushing wakes a worker each time, without end |
| `OneNoticePerExpiry` | The owner is told at most once that a hold ran out | The same expired hold reaches the owner twice |
| `HoldLeavesAndIsTold` | A hold whose taker died leaves `holds.json`, and the owner is told | The PR stays blocked forever, or it unblocks with no word |
| `ConflictNotLeft` | A conflict that stays gets a worker that is let in by `state.py started` | A conflict waits forever |
| `MovedIsDoneAgain` | A conflict whose worker stopped because the head moved gets another worker, unless the conflict is gone | `seen.json` has the conflict, so nothing would ever raise it again |
| `SlotComesBack` | A record does not say `running` forever once its worker, or the session that started it, is gone | A dead worker takes a slot and its PR until the owner notices |

`HoldLeavesAndIsTold`, `ConflictNotLeft`, `MovedIsDoneAgain`, and `SlotComesBack` assume weak fairness for the precheck, each agent session, each worker, and the clock: a step that can happen eventually does. People, the base, the hold-taker, and crashes get no fairness. A bounded clock would let a long agent run use up the last minutes, so the `Live` configs set `SlowRuns = FALSE`: a minute passes only between agent runs. The other configs let minutes pass anywhere.

## Properties of a stack

| Rule | In one sentence | The harm when it breaks |
|---|---|---|
| `InLimit` | At most `max_parallel_workers` records say `running` | The computer or the usage quota runs out |
| `OneWorkerOnABranch` | No two workers work on one branch, also while a fix goes up | Two workers push over each other |
| `BottomFirst` | A worker starts only on a PR that has no PR under it with work coming | The upper PR is fixed on a base that is about to change, and again after it |
| `WayUpIsFree` | A fix that goes up never meets a worker on the PR above | The fix stops halfway, and the owner has to carry it up |
| `QueuedStarts` | A queued PR gets a worker, unless a person holds it | A PR waits forever |
| `FixGoesUp` | A fix reaches every PR above, or the owner is told that it did not, unless a person holds a PR under it | An upper PR lacks a fix, and nobody knows |
| `OneAtATime` | Breaks on purpose: at most one worker runs | While it held, PRs that are not in one stack would wait for each other |

`QueuedStarts` and `FixGoesUp` assume weak fairness for `next`, for each worker that neither died nor hangs, for the precheck that gives up a dead worker, and for the 6 hours of `WAIT_LIMIT`.

## Configs and bounds of one PR

Every config has one PR, one kind of change (a conflict), at most 2 pushes or base moves by people (`MaxMoves`), 2 workers in a row that stop at a moved head before the owner is asked (`MaxMoved`), holds of 2 minutes (`D`), and 6 minutes (0 to 5). `Base` has 5 minutes, and `Crash`, `Renew`, and `Overlap` have 5 minutes and 1 move, because a worker may start at any minute, which makes their state spaces the largest. People stop moving the branch 3 minutes before the end, so a run can settle.

| Config | What it adds | Checks |
|---|---|---|
| `Base` | One agent session, one hold, no crash | every invariant |
| `Overlap` | Two agent sessions at once: a new run, and an old run that a worker's report woke | every invariant |
| `Crash` | One crash of a session or a worker at any step, and one precheck crash between `pending.json` and `seen.json` | every invariant |
| `Renew` | Two hold commands: a renewal, or a second try after `hold` exited 3 | every invariant |
| `Live` | `Base` with `SlowRuns = FALSE` | every liveness rule |
| `LiveCrash` | `Crash` with `SlowRuns = FALSE` | every liveness rule |

The other configs each take one guard out of the code, and the rule the guard keeps breaks. They prove that each rule can fail.

| Config | The guard taken out | Breaks |
|---|---|---|
| `NoLock` | `state.lock` in `state.py` (`next` and `hold` read and write in two steps), with two sessions | `OneWorker`, `NoOverlapWithHold` |
| `NoHoldCheck` | The hold check in `crazy_diamond.blocked` | `NoOverlapWithHold` |
| `NoRefuse` | `hold`'s exit 3 when a worker runs on a held PR | `NoOverlapWithHold` |
| `NoStartCheck` | The worker's check that the branch is at `head_sha` | `NoPushAfterMove` |
| `Retry` | The rule not to pull and push again after a rejected push | `NoPushAfterMove` |
| `NoUntilCheck` | `route`'s check that the expired hold's `until` matches, with two holds | `NoOverlapWithHold` |
| `NoReconcile` | `check_workers` in the precheck, which queues the PR of a lost worker again | `ConflictNotLeft`, `SlotComesBack` |
| `NoKeepUnrouted` | `unrouted_events`, which gives the events of a dead run to the next one | `ConflictNotLeft` |
| `NoFence` | The worker's stop when `state.py started` exits 1 | `OneWorker` |
| `NoFenceDone` | `done`'s check of `--run` | `OneWorker` |
| `NoRequeue` | The precheck's way to queue the PR of a worker that stopped at a moved head again | `MovedIsDoneAgain` |
| `NoReadFirst` | The state `moved`, which keeps the PR from starting before a precheck has read the new head | `OneStopPerPush` |
| `NoCap` | `MAX_MOVED_STOPS` | `RetriesEnd` |

## Configs and bounds of a stack

Every PR gets work once, or twice in `StackChain` and `StackLimit`. At most one worker dies and one PR is held, except as the table says.

| Config | PRs | Checks |
|---|---|---|
| `StackChain` | 3 PRs, each on the one before, and 2 slots | every rule but `OneAtATime` |
| `StackSiblings` | PRs 2 and 3 on PR 1, PR 4 alone, 2 slots, no hold | every rule; `OneAtATime` breaks |
| `StackLimit` | PR 2 on PR 1, and PR 3 alone, which gets work again and again; 1 slot | every rule but `OneAtATime` |
| `StackCircle` | PRs 1 and 2 on each other, and PR 3 on PR 2, without `WAIT_LIMIT`, which would hide a deadlock | every rule but `WayUpIsFree` and `OneAtATime` |
| `StackMoved` | `StackChain` with one push to the PR of a worker, which stops, and no hold | every rule but `OneAtATime` |
| `StackHang` | `StackChain` with a worker that never ends | all but `WayUpIsFree`, `FixGoesUp`, and `OneAtATime` |

Each of these takes one guard out.

| Config | The guard taken out | Breaks |
|---|---|---|
| `StackNoLowerFirst` | The wait for work on a PR under it (`coming_work`) | `BottomFirst` |
| `StackNoUpperWait` | The wait for a worker on a PR above it | `WayUpIsFree` |
| `StackNoHoldAbove` | The hold on the PR above while a fix goes up | `OneWorkerOnABranch` |
| `StackNoWaitLimit` | `WAIT_LIMIT`, with a worker that never ends | `QueuedStarts` |
| `StackNoCircleRule` | The rule that PRs in a circle are not under each other | `QueuedStarts` |
| `StackNewestFirst` | Oldest first in `next` | `QueuedStarts` |
| `StackNoReconcile` | The precheck's way to queue the PR of a dead worker again | `QueuedStarts` |
| `StackNoRetryUp` | The rule that a worker after a lost one goes up even when it pushed nothing | `FixGoesUp` |
| `StackNoKeepLost` | The rule that a record with `lost` stays when its worker stopped at a moved head and none of its events still stands | `FixGoesUp` |

## What the model found

No rule breaks with every guard in place. Found by the model before the code was written, and fixed in the design:

- A worker that died after its push and before the fix went up left the upper PRs without the fix: the worker that came after it found nothing to push, and so skipped "Propagating to stacked PRs" (`FixGoesUp`). A worker whose record has `lost` now goes up in any case.
- When such a next worker stopped because someone pushed, and the CI failure it had was of the old commit, nothing was left to do again, so the record went, and with it the only sign that a fix still had to go up (`FixGoesUp`). A record with `lost` now stays.
- `heads.json` was written after the lock under which the precheck queues a PR again. `next` of another session could take the lock in between and start the worker on the old head (`OneStopPerPush`). `heads.json` now comes first.

Until `check_workers` and `unrouted_events` came, `LiveCrash` broke `ConflictNotLeft`: a run that died after `next` left a record that said `running` forever, and one that died after its claim lost its events. `NoReconcile` and `NoKeepUnrouted` show both paths.

## Code map and coverage

The header of each `.tla` file maps each action to the code. Code that the models cover, in `orca/automations/crazy-diamond/`:

- `scripts/precheck.py`: `run` (the order of `write_heads`, `workers.json`, `pending.json`, and `seen.json`; `startable`), `plan` (the deferral of a held PR's conflict), `track_heads`, `expired_holds`, `busy`, `check_workers`, `queue_again`, `still_stands`, `queue_moved`
- `scripts/outlook.py`: `unrouted_events`, `given_up`, `Outlook.coming_work`, `start_blocker`, and `queue`
- `scripts/crazy_diamond.py`: `blocked`, `hold_matches`, `locked`, `without_run`
- `scripts/state.py`: `claim`, `route` and `send` (the queue and `hold_expired`), `next_worker`, `started`, `done`, `hold`, `release`, and `main` (which commands take the lock, and `finish`)
- `skills/crazy-diamond/SKILL.md`: step 3 (start one worker per `next`), step 4 (`started` first, the start check, no pull and push again, and "Propagating to stacked PRs"), step 5 (`done`, with `--moved`, then `next`)
- `orca/lib/`: `pr_stack.below` and `WAIT_LIMIT`, `worker_runs.check` and `without_report`

The models describe the covered code at the commit that added `configs/StackMoved.cfg`. Put a newer commit in `sync` below only after you confirm that the models still describe the code there.

```bash
sync="$(git log --diff-filter=A --format=%h -- .agents/skills/crazy-diamond-dispatch/configs/StackMoved.cfg)"
git log --oneline "$sync..HEAD" -- orca/automations/crazy-diamond/scripts/ orca/automations/crazy-diamond/skills/ \
  orca/lib/pr_stack.py orca/lib/worker_runs.py
```

Every commit this prints may need the model updated.

## A real bug or a modeling error

When a verdict changes, replay the path against the real code before you trust it. `orca/automations/crazy-diamond/tests/test_crazy_diamond.py` runs the real scripts against a fake `gh`, and `test_stack_order.py` beside it also against a fake `orca`. In a scratch test, take one step per action:

- `BaseMoves`, `OtherPush`, `HolderPush`, and `WorkerPush` are `self.set_prs(pr_node(..., sha=..., mergeable=...))`.
- `Tick` is backdating `until` in `holds.json`, as the `HoldExpiry` tests do.
- `PRead` and `PWriteSeen` are one `self.precheck()`. A crash between them is not reachable from a test; write `pending.json` and leave `seen.json` as it was.
- `Claim`, `Route`, `Next`, `WorkerStarted`, `Done`, and `Finish` are `self.run_script("state.py", "claim" | "route" | "next" | "started" | "done" | "finish", ...)`.
- `GiveUp` is one `self.precheck()` after `ended_at` or `started_at` in `workers.json` is backdated, as the `LostWorkers` tests do.
- `Hold` and `HolderRelease` are `self.run_script("state.py", "hold" | "release", REPO, target, ...)`.

If the real code does not do what the path says, the model is wrong until you prove otherwise. Fix the model, not the property.

## Changing the model

- Change the model when the code changes. Never weaken a property or a bound to make a rule hold.
- An intended fix turns a `breaks` row into `holds`. Edit `expected.tsv` in the same change, and say which path the fix closes.
- A new guard gets a constant and a config that sets it to `FALSE`, so that `check.sh` shows the rule it keeps breaking.

## Left out

- Only conflicts. CI failures and comments take the same deferral path in `plan`. That a CI failure waits for the other checks of its head, for `WAIT_LIMIT` at most, and that a CI failure or a verifier finding of an old commit goes when its worker stopped at a moved head, are left to the tests. So is that a CI failure on a worker's own push waits for the end of that worker, and that an upper PR waits while GitHub works out whether the lower one has a conflict. `CrazyDiamondStack.tla` has several PRs, but takes the start of a worker as one step and has no round limit, no two PRs from one branch, and no change that waits before it is queued. A PR at its round limit is to the others what a held PR is. The tests cover these.
- A worker that hangs does so before its first push. One that hangs while it works on a PR above lets its hold run out after 30 minutes, and then only git's refusal of its push keeps it off a second worker's branch.
- What Orca says about a worker. The models take its end as known for certain. When Orca could say nothing about a worker for 6 hours, `worker_runs.check` gives up a worker that may still be alive, and a second one can start. That worker's check of the head, and git's refusal of a push, are what is left.
- The precheck writes `pending.json` first and removes the old `processing.json` after `seen.json`. The model takes both as one step. After a crash in between, the next claim replaces the old `processing.json`, whose unrouted events are all in the new one.
- `route` that dies after it queued the event and before it marked it `routed` gives the event out twice. The second worker finds nothing to do.
- Holds by branch glob: a glob that matches the PR is the same hold as its number. Matching is left to the tests.
- The worker's `git fetch` and compare, and git's refusal of a push that is not a fast-forward, are one step each.
- A session that dies after `route` removed an expired hold and before it told the owner loses that notice. `route` is where the notice counts, so it is never told twice.
- The hold-taker stops working when its end time passes. A taker that works on past it, without holding again, can overlap a worker. The model does not cover a hold-taker that never holds.
- The precheck runs only when `pending.json` does not exist. The code also runs it on a `pending.json` older than 15 minutes and merges the old events by key, so a `hold_expired` event can appear twice in one claim; `route` tells the owner once either way.
- The precheck runs every minute it is not busy, and two prechecks never run at once. The agent's manual precheck (step 0 of the crazy-diamond skill) is not modeled.
- Orca items, the agent's messages, `orca orchestration` mail, and GitHub's own `mergeable` delays (`UNKNOWN`) are not in the model. While it is `UNKNOWN`, a record that a worker left at a moved head keeps its conflict, and the next worker looks again.
- That a worker says in its report that the head moved, and that the agent passes `--moved` for it, are steps of the skill. The model takes both as done.
- A worker that stops at a moved head takes back its own unpushed commits, so that the next worker in the same worktree does not push them. The model has no worktrees.
- `outlook.json`, which crazy-diamond writes for moody-blues and never reads, so it decides no start of a worker. That it never hides work, also when a process is killed before any of its writes, is left to `KilledAtAnyPoint` in `orca/automations/crazy-diamond/tests/test_outlook.py`.
- What a worker writes on GitHub other than a push (the "Replies" rules in step 4) is not in the model. Two workers never post to one PR at once because `OneWorker` holds, and a worker that repeats a post skips it by the reply's hidden mark, which is per comment and needs no dispatch state.
- Bounds of one PR: 2 moves (1 in `Crash`, `Renew`, and `Overlap`), 2 sessions, 1 crash of a session or worker, 1 precheck crash, 2 holds, 6 minutes, and 2 lost workers and 2 stops at a moved head in a row instead of 3. Bounds of a stack: 4 PRs, 1 dead worker, 1 hung worker, 1 stop at a moved head, 1 hold.
