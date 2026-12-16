# crazy-diamond

![crazy-diamond hero image](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot watches your own open PRs and has workers handle what comes up on them.

Like the stand Crazy Diamond, which restores what is broken, it fixes your broken PRs.

- A precheck (no LLM) makes one GitHub GraphQL call on a schedule. It looks at the open PRs you authored in the configured repositories for three kinds of change: a new merge conflict, a CI failure not reported yet for the head commit, and a new or edited comment.
- The Automation's agent wakes only when there is a change. It follows `skills/crazy-diamond/SKILL.md` and gives each change to the PR's worker, one worker per PR.
- At most `max_parallel_workers` workers (default 2) run at once. PRs over the limit wait and start oldest first when a worker frees up. A change on a PR whose worker is running goes to that worker.
- Workers push only to the PR's own head branch, never force-push, and write replies as drafts in your pending review. You submit the review. They never open, merge, or close a PR.
- A worker starts only on a PR whose head and base have not moved for `quiet_minutes` (default 15), and only while no one holds the PR. A worker that finds the branch moved since the precheck looked, or whose push is rejected, stops and reports instead of working on top of someone else. See [Keeping crazy-diamond off a PR](#keeping-crazy-diamond-off-a-pr).

## Actions

Each kind of change has an action, set under `actions` in the config.

| Kind | Default action | What happens |
|---|---|---|
| `conflict` | `merge_base` | A worker merges the base branch into the PR (merge, not rebase), runs the checks, and pushes. If resolving needs a design decision, it aborts the merge and reports |
| `ci_failed` | `fix_ci` | A worker reads the failed logs, fixes the cause, and pushes. A failure the PR did not cause (an outage or a flaky test) is only reported |
| `comment` | `triage_comments` | A worker fixes the small, clear requests, and drafts a reply to every thread in your pending review. A comment that only agrees gets a thumbs-up reaction |

Any of `merge_base`, `fix_ci`, and `triage_comments` works for any kind. Two more values:

- `notify`: the agent puts the change on the PR's Orca item as Needs you and starts no worker.
- `ignore`: the precheck records the change and wakes nobody.

For behavior specific to your project, such as handling an AI reviewer's comments, rerunning CI, or assigning reviewers, write a project skill and set the action to `skill:<name>`. The worker then runs that skill on the change, under the same rules. Nothing project-specific is built in.

## Requirements

- Python 3 (standard library only)
- The GitHub CLI (`gh`), logged in with `gh auth login` as you
- The Orca CLI (`orca`)

## Install

Create the bot in Orca first. Then run this with the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/crazy-diamond/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- Writes `<bot home>/skills/crazy-diamond/SKILL.md`, which sends the agent to this folder's `skills/crazy-diamond/SKILL.md`, and links `<bot home>/scripts/crazy-diamond` to this folder's `scripts/`.
- Copies `config.example.yaml` to `<bot home>/config/crazy-diamond.yaml` if that file does not exist.
- Registers the Automation "Watch my PRs" on the bot, disabled, from `automation.json` and `prompt.md`: every minute in the timezone you give, a 60-second precheck, and `--results-to none`. `--set schedule=<cron>` changes the schedule.
- Gives the same result however many times it runs. It never writes where a file other than its link already exists, and it reuses the bot's Automation of the same name instead of adding one. [The installer](../../README.md#install-an-automation) lists its options.

## Configuration

Edit `<bot home>/config/crazy-diamond.yaml`. The comments in `config.example.yaml` explain each key.

| Setting | Default | Meaning |
|---|---|---|
| `repositories` | none (required) | Watch your open PRs in these repositories (`OWNER/REPO`). A repository that does not exist or that you cannot read stops the precheck with exit code 10 |
| `exclude.labels` | none | PRs with one of these labels wake nobody |
| `exclude.branches` | none | PRs whose head branch matches one of these globs (such as `release/*`) wake nobody |
| `exclude.drafts` | `"false"` | `"true"` makes draft PRs wake nobody |
| `comment_authors` | everyone but you | Only comments from these logins count. `name[bot]` matches `name`, case does not matter, and your own comments never count |
| `actions` | as in [Actions](#actions) | The action for each kind of change |
| `max_parallel_workers` | 2 | Workers running at once |
| `quiet_minutes` | 15 | A PR's changes wake the agent only after its head and base have not moved for this many minutes. `0` wakes it at once |
| `state_dir` | `state/crazy-diamond` | Where the state files go, relative to the bot's home |

An excluded PR is still tracked: its changes are recorded and wake nobody, so removing an exclusion later does not replay them.

Then run the precheck by hand once.

```bash
cd ~/.orca/bots/<bot>
python3 scripts/crazy-diamond/precheck.py --home .
```

The first run records what is on your PRs now (conflicts, failing checks, comments) as the baseline and wakes nobody. Only changes after it wake the agent.

| Exit code | Meaning |
|---|---|
| 0 | Wrote `state/crazy-diamond/pending.json` |
| 1 | Nothing to do, a run is in progress, or the baseline was recorded |
| 2 | Usage error |
| 10 | Config error, or a configured repository does not exist or is not readable |
| 11 | `gh` is not logged in |
| 12 | `gh` is missing or failed, or GitHub returned an error |

When it stops with 10 or above, the reason stays in `state/crazy-diamond/stop.json`.

## Keeping crazy-diamond off a PR

Two things keep a crazy-diamond worker off a PR that someone else is fixing.

**The quiet window.** While a PR's head commit, base branch, or base commit has moved within the last `quiet_minutes`, the precheck keeps the PR's changes for later and `state.py next` does not start its worker. Someone who is landing a stack of PRs pushes every few minutes, so the window covers them without any step on their side. When the PR has been still for `quiet_minutes`, the changes that are still there wake the agent as usual. A conflict that was resolved in the meantime wakes nobody.

**A hold.** A person or another worker who is about to work on your PRs can hold them. A hold lives only in `state/crazy-diamond/holds.json` in the bot's home, so nobody else sees it on GitHub. While it lasts, the held PRs wake no worker, as in the quiet window. A hold names one repository and either a PR number or a glob on the PR's head branch, and it always has an end time.

```bash
cd ~/.orca/bots/<bot>
python3 scripts/crazy-diamond/state.py --home . hold example-org/example-app 42 --for 2h
python3 scripts/crazy-diamond/state.py --home . hold example-org/example-app 'feature-x/*' --for 90m
# ... the work on PR 42 and the feature-x/* stack ...
python3 scripts/crazy-diamond/state.py --home . release example-org/example-app 42
python3 scripts/crazy-diamond/state.py --home . release example-org/example-app 'feature-x/*'
```

- `--for` takes minutes, hours, or days (`30m`, `2h`, `1d`) and is required. Holding the same target again sets a new end time.
- `hold` exits 3 and lists the PRs when a crazy-diamond worker is already running on one of them. The hold is recorded anyway; wait for that worker to report, then run `hold` again before you start.
- `hold` exits 2 for a repository that is not in `repositories`, and for a missing or bad `--for`.
- A hold that reaches its end time without a `release` is removed, and the agent writes that once on an Orca item linked to `state/crazy-diamond/holds.json`. From then on the PRs are handled as usual, so a conflict that is still there gets a worker.

When you give another worker a task on your PRs, put both steps in its spec: hold first, with the bot's home as `--home`, and release last, also when the work fails. `python3 scripts/crazy-diamond/state.py --home . show` prints the holds and when each PR last moved.

## What one call reads

Each run is one GraphQL call that costs about 7 rate-limit points, so a run every minute uses about 420 of the 5000 points an hour. A PR that the search no longer returns costs one more small call on that run, to confirm whether it closed. A closed or merged PR is dropped from the state and wakes nobody.

| What | Cap |
|---|---|
| Open PRs | the 20 most recently updated (the precheck prints a warning when you have more) |
| Check runs and statuses on the head commit | 100 |
| PR comments | the newest 30 |
| Reviews | the newest 30 |
| Review threads | the newest 30, with the newest 10 comments each |

A new comment is always among the newest, so the caps miss one only when more than the cap arrive between two runs. A cancelled check is not a failure. A review counts as a comment only when it has a body.

## Enable the Automation

Once the precheck runs by hand as [Configuration](#configuration) shows, enable the Automation the install registered. The install printed its id, and `orca automations list` shows it too.

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` wakes the agent only when there is a change, when a worker slot frees up for a waiting PR, when a hold ran out, or when the precheck has newly stopped. The agent puts the stop reason once on an item linked to `state/crazy-diamond/stop.json`. While it stays stopped for the same reason, it does not wake the agent.

`--results-to none` keeps run results out of the bot's home and chat, so the agent's final message reaches no one and it ends every run with `NO_REPLY`. It writes to you only on Orca items, one per PR. It finds a case's item again with `orca bot item list --link <PR URL>` before it adds one, so a new run on the same case writes to the same item. A worker's result is a comment on the PR's item, which stays open as Waiting while the PR is open. When you have something to check or decide (drafted replies to send, a merge that needs a design call, a `notify` change, a stop), the item turns Needs you with a question and options. A run with nothing for you writes nothing.

## pending.json

The precheck writes one event per change. `workers` tells the agent how many workers it may start now.

```json
{
  "generated_at": "2026-12-14T01:02:03+00:00",
  "events": [
    {
      "key": "example-org/example-app#12:ci_failed:abc123:test",
      "kind": "ci_failed",
      "action": "fix_ci",
      "pr": {"key": "example-org/example-app#12", "repo": "example-org/example-app", "number": 12,
             "url": "...", "title": "...", "head_ref": "feature/x", "base_ref": "main",
             "head_sha": "abc123", "base_sha": "def456", "is_draft": false},
      "detail": {"sha": "abc123", "failed": [{"name": "test", "url": "..."}], "new": ["test"]}
    }
  ],
  "workers": {"running": 1, "queued": 0, "max": 2, "startable": 0}
}
```

A hold that ran out is an event with `"kind": "hold_expired"`, `"action": "notify"`, no `pr`, and `"hold": {"repo", "target", "until", "held_at"}`.

`detail` is `{}` for `conflict`, and for `comment` it is `{"comments": [{"id", "type", "author", "url", "updated_at", "edited", "thread_id"?, "path"?}]}`. `type` is `issue_comment`, `review`, or `review_comment`. Comment bodies are not copied; the worker reads them with `gh`.

## State files

All in `state/crazy-diamond/`.

| File | Written by | Holds |
|---|---|---|
| `seen.json` | the precheck only | Each open PR's last mergeable state, reported CI failures for its head commit, and the comments seen |
| `heads.json` | the precheck only | Each open PR's head commit, base branch, and base commit, and when the precheck saw them change last. The precheck writes it before `pending.json` |
| `holds.json` | `state.py hold` and `release`; `route` removes a hold that ran out | The holds and their end times |
| `workers.json` | `state.py` only | One record per PR with a worker: `queued` or `running`, its events, its item, and its dispatch |
| `pending.json` | the precheck | The events of one run, waiting for the agent |
| `processing.json` | `state.py claim` | The events the agent is working on |
| `stop.json` | the precheck | Why it stopped, and whether the agent told you |
| `state.lock` | `state.py` | A lock that lets one `state.py` command at a time change `workers.json` or `holds.json` |

When a worker stops without finishing, run `python3 scripts/crazy-diamond/state.py --home . done <OWNER/REPO#N>` to free its slot.

## Tests

```bash
./orca/automations/crazy-diamond/tests/test-crazy-diamond.sh
```

They never call GitHub. `tests/fake_gh.py` stands in for `gh`, first on `PATH`.
