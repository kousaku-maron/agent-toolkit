# crazy-diamond

![A pink armored figure punches through a failing red check, and a passing green check appears](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot watches your own open PRs and has workers handle what comes up on them.

Like the stand Crazy Diamond, which restores what is broken, it fixes your broken PRs.

- A precheck (no LLM) makes one GitHub GraphQL call on a schedule. It looks at the open PRs you authored in the configured repositories for four kinds of change: a new merge conflict, a CI failure not reported yet for the head commit, a new or edited comment, and (when `verifier_artifacts_dir` is set) a verifier artifact for the head commit with `blocking` findings or untriaged `suggestion` findings.
- The Automation's agent wakes only when there is a change. It follows `skills/crazy-diamond/SKILL.md` and gives each change to the PR's worker, one worker per PR.
- PRs stacked on each other are fixed from the bottom up. PRs that are not in one stack are fixed at the same time. See [Which PR starts](#which-pr-starts). At most `max_parallel_workers` workers (default 4) run at once. A change on a PR whose worker is running goes to that worker.
- Workers push only to the PR's own head branch, or to your own open stacked PR's head branch when propagating a change upward, and never force-push. By default they draft replies, and you send them or [approve them on the PR's item](#when-you-decided), but they put a thumbs-up on a person's comment that only agrees or thanks right away. `replies` in the config lets them post some replies as ordinary comments. They never submit, approve, or request changes on a review, never resolve a review thread, and never open, mark ready, merge, or close a PR.
- A worker starts on the next precheck after a change, and only while no one holds the PR. A CI failure first waits until no check runs on the head any more, for 6 hours at most, so that one worker gets all failures. A worker that finds that someone else pushed to the PR stops instead of working on top of them, and the next worker does the open work on the new head. See [Keeping crazy-diamond off a PR](#keeping-crazy-diamond-off-a-pr).

## Actions

Each kind of change has an action, set under `actions` in the config.

| Kind | Default action | What happens |
|---|---|---|
| `conflict` | `fix` | A worker merges the base branch into the PR (merge, not rebase), runs the checks, and pushes. It then propagates the merge bottom-up into any open stacked PRs you authored, checking CI after each push. It aborts and reports when it hits a branch, a cycle, a hold, concurrent work, or a conflict that needs new code or a design decision |
| `ci_failed` | `fix` | A worker compares the failed job with earlier runs on the PR and the base branch. It fixes a cause it can tie to the PR, pushes, and propagates to open stacked PRs when it pushes a commit. A failure that is already on the base, or whose cause is unknown, is only reported, with links to the compared runs |
| `comment` | `triage_fix` | A worker fixes the small, clear requests, answers each comment as [Replies](#replies) sets (by default a draft in your pending review, and a thumbs-up for a comment that only agrees), and propagates to open stacked PRs when it pushes a commit |
| `verifier` | `triage_fix` | When `verifier_artifacts_dir` is configured and `<owner>__<repo>__<number>__<head_sha>.json` reports `schema_version: 1`, matching `repo`/`pr_number`/`target_sha`, and at least one finding left to handle, one worker gets all of them. A finding is left to handle when it is an unsuppressed `severity: "blocking"` finding with a non-empty `failure_path` under `verdict: "fail"`, or a `severity: "suggestion"` finding nobody has triaged yet, under either verdict. The worker fixes the blocking findings, and decides each suggestion itself: fix it, decline it with [evidence](#declining-a-suggestion), or ask you. It runs checks, pushes once without force-push or PR comments, records each disposition in `verifier-triage.jsonl`, and propagates to open stacked PRs when it pushes a commit. Findings that need your decision become a [question](#questions-to-the-owner) on Needs you |

Each kind takes its own default action or one of these three. Any other value stops the precheck with exit code 10.

- `notify`: the agent puts the change on the PR's Orca item as Needs you and starts no worker. For `verifier`, only an artifact with blocking findings does this; suggestions alone do not call you.
- `ignore`: the precheck records the change and wakes nobody.
- `skill:<name>`: a worker runs that project skill on the change, under the same rules, [Replies](#replies) included. For `ci_failed`, it first compares with earlier runs as `fix` does.

For behavior specific to your project, such as handling an AI reviewer's comments, rerunning CI, or assigning reviewers, write a project skill and set the action to `skill:<name>`. Nothing project-specific is built in.

## Replies

`replies` in the config sets which comments wake a worker and how the worker answers them. It sorts comment authors into two classes: `machine` (a GitHub Bot account, such as `github-actions` or `name[bot]`) and `human` (everyone else).

Each class takes `include` and `exclude`, lists of texts matched against the comment's body. A comment counts only when its body holds one of the `include` texts (no `include`: every comment) and none of the `exclude` texts. A line comment also matches through the body of the review it belongs to, so an AI reviewer that marks only its review still counts. A comment that does not count is recorded and wakes nobody.

The worker gives each counted comment exactly one reply: a reply in its review thread for a thread comment, and a conversation comment for anything else. This holds for `machine` and `human` comments alike.

A comment can hold several findings. The worker gives each finding one kind, and the class sets what it does for each kind:

| Kind | When | `machine` default | `human` default |
|---|---|---|---|
| `fixed` | It fixed what the finding asked | `draft` | `draft` |
| `wont_fix` | It changed nothing, and says why | `draft` | `draft` |
| `wont_fix_allowed` | It changed nothing, and the person who raised the finding wrote that this PR need not fix it. See [When they say it can stay](#when-they-say-it-can-stay) | as `wont_fix` | as `wont_fix` |
| `needs_owner` | It needs your decision | `draft` | `draft` |
| `agree` | The comment only agrees or thanks | `none` | `react` |

The reply has one line per finding: fixed, with the commit; not changed, with the reason; or asking you. The class's value for the most cautious finding in the comment decides what the worker does with the whole reply, in the order `needs_owner`, `wont_fix`, `wont_fix_allowed`, `fixed`, `agree`. For example, with `machine` set as below, a comment with two fixed findings and one `needs_owner` finding gets one reply, drafted in your pending review.

| Value | What the worker does |
|---|---|
| `post` | Posts an ordinary comment: a reply in the review thread, or a conversation comment for anything else. Never a line comment or a submitted review. While your pending review holds anything of yours, a thread reply cannot be posted beside it, so the worker drafts it there and says so |
| `draft` | Drafts a thread reply in your pending review. A reply to a conversation comment or a review goes in the worker's report for you to post |
| `react` | A thumbs-up reaction, no text |
| `none` | Nothing |

`overrides` changes values for one login or one GitHub team (`org/team`). The first entry that matches the author applies, top to bottom. A team check costs one GraphQL call on a run that has a new comment from a person and an `org/team` override, about 1 rate-limit point, and `gh` needs the `read:org` scope for it. A team that does not exist or that you cannot read stops the precheck with exit code 10. GitHub Bot accounts are in no team, so their comments need no check.

```yaml
replies:
  machine:
    include: ["<!-- example-ai-review -->"]   # only the AI reviewer that writes this mark
    fixed: post
    wont_fix: post
    needs_owner: draft
    agree: none
  human:
    exclude: ["[no-bot]"]
    fixed: post
    wont_fix: draft
    wont_fix_allowed: post   # post it when they wrote themselves that it can stay
    needs_owner: draft
    agree: react
  overrides:
    example-org/core-team:   # people in this team get every fix and refusal posted
      wont_fix: post
    carol:                   # never react to carol
      agree: none
```

### When they say it can stay

Sometimes the person who raises a finding also writes that this PR need not fix it. `wont_fix_allowed` sets what happens to the refusal then:

- `post`: it is posted without a question to you, once the checks below hold.
- `draft`: you are always asked first.
- Not set: it takes the `wont_fix` value of the same section (`machine`, `human`, or an entry of `overrides`). An entry that sets neither keeps the value of the class.

It takes no other value. The worker first sorts the finding as if the permission were not there. So a typo or a missing test is still fixed, and a bug that harms users or data still comes to you. The worker also judges whether the words allow it. Right before a reply is posted, crazy-diamond reads GitHub again and checks the rest:

- The worker recorded why the finding is not one to fix right away.
- The permission is in the same thread, in whole sentences of the person who raised the finding. Somebody else's words, quoted lines (`>`), and a sentence without its condition do not count.
- That person wrote, edited, and deleted nothing there after the worker read it.
- When they send the work to another PR or a later time, an open Orca item of its own holds the work and names the comment.

When a check fails, or GitHub or Orca cannot be read, nothing is posted. The reply stays a draft, and the question on the PR's item says which check failed. No setting turns the checks off. Once you were asked about the finding, or about another comment in its thread, only your answer posts the reply. While a question about the same comment has no answer, a permission posts nothing either.

For each reply posted this way, the PR's item gets a comment with their words, why the finding was not fixed right away, the item that holds the later work, and the links.

### When you decided

A reply stays a draft while one of its findings waits for you. On the PR's item you get a question for each such finding, with the text that would be posted when you decide against a change. Once you have decided them all:

- **You chose a change:** a worker makes it, and the reply follows the `fixed` value: `post` posts it, and `draft` leaves the draft for you to send.
- **You chose no change:** the option says whether it posts the reply you were shown. Picking it posts the reply also when `wont_fix` is `draft`, because that value means "not before you have seen it". You are asked in the same way about a refusal the worker drafted on its own.
- **You answered in your own words:** that never allows a post of a drafted refusal, whatever `wont_fix` is. The draft stays, and you are asked again.
- **You wrote something more after picking an option:** it may take the pick back, so nothing is posted before that is clear.
- **The text changed after you approved it:** you are asked again.

With several findings in one comment, the reply is posted only when each of them may be. A `fixed: draft` beside a refusal you approved keeps the whole reply a draft, and with `fixed: none` nothing is written. The `replies` values of the moment of writing count, also for a reply that was drafted before you changed them.

To post a reply that was drafted, crazy-diamond deletes its own draft first. It never deletes, changes, or sends anything you wrote: when your pending review has a comment or text of yours, or a draft you edited, everything stays where it is, and you are told. A draft you delete on GitHub is not written again, unless it is decided that its reply is posted. A permission of the person who raised the finding does not decide that.

`state/crazy-diamond/replies.json` keeps the text of every reply, and the answer that allowed it to be posted. To see where each one is, or to try again what could not be written:

```bash
python3 scripts/crazy-diamond/replies.py --home . list --repo example-org/example-app --pr 42
python3 scripts/crazy-diamond/replies.py --home . settle --repo example-org/example-app --pr 42
```

**Replies that were left.** When a decided reply is still not on GitHub 6 hours later, or a PR is merged or closed while a draft is left, the PR's item turns Needs you, once while the PR is open and once after. On a merged or closed PR nothing is posted unless you say so.

Every reply, a draft too, ends with a hidden `<!-- crazy-diamond reply:<comment id> -->` mark, and a reply whose mark is already on the PR is not written again, so a retried worker does not post twice. Your own comments never wake a worker, so its posts do not either. The PR's Orca item lists the links of posted replies, and turns Needs you only for drafts and questions.

## Round limits

`round_limits` in the config caps how many worker rounds that push a commit may run on one PR before crazy-diamond stops starting workers for that bucket and notifies you on the PR's Orca item (never on GitHub).

```yaml
round_limits:
  conflict: 10
  ci_failed: 10
  comment:
    machine: 5
    human: 10
    overrides:
      alice: 2
      review-bot: 3
  verifier: 2
  total: 20
```

Omitted keys default to `10` (`conflict`), `10` (`ci_failed`), `5` (`comment.machine`), `10` (`comment.human`), `2` (`verifier`), and `20` (`total`), with no overrides. Every limit must be a whole number of 1 or more. Override keys are GitHub logins, lowercased with a trailing `[bot]` stripped; duplicates after normalization are rejected.

- **Counting:** Only a worker run that moves the PR's head commit (`end_head_sha != start_head_sha`) counts. When a worker reports without pushing, no bucket increments and `last_worker_head_sha` is updated. When one worker handles several event kinds together, each unique bucket increments by 1 and `total` increments by 1. When `state.py done` is called without `--head-sha`, the run is stored as `pending_round` and resolved on the next precheck.
- **Independent override quotas:** Comments from an author listed in `comment.overrides` count only against `comment.override:<login>`, not `comment.human` or `comment.machine`. If one author reaches their override limit while another author comments (or CI fails) on the same tick, only the limited author's comments are held back and reported as `limit_reached`; the remaining events still start a worker.
- **What happens at the limit:** Blocked events stay unrecorded in `seen.json`, and the precheck emits one `limit_reached` event (`action: "notify"`, omitting `worker_model` and `worker_start_args`) per bucket until the bucket is reset. `total` stops all worker-starting events for the PR and also skips the PR in `state.py next`; a change that was already queued stays queued, and the same event names it. Round limits do not apply to `notify` or `ignore` actions, and `limit_reached` is never emitted while a PR is excluded or held.
- **Verifier suggestions:** A round that handles only suggestions counts toward the same `verifier` limit as one that fixes blocking findings. When only suggestions are waiting at the `verifier` or `total` limit, the precheck does not notify you and emits no `limit_reached`. It records each one once in `verifier-triage.jsonl` as `not_triaged`. They start a worker after a manual reset, while the PR is still at that commit; on a later commit, only if the verifier reports them again. A blocking finding at the limit still notifies you.
- **Auto-reset on external push:** When the precheck sees a new `head_sha` that differs from `last_worker_head_sha` and no worker is running on the PR, all counts, `limit_notified`, and `last_worker_head_sha` reset automatically. Comments alone do not reset counts. How often a worker stopped because [someone else pushed](#keeping-crazy-diamond-off-a-pr) is counted apart from the rounds, and a push does not reset it.
- **Manual reset:**

```bash
python3 scripts/crazy-diamond/state.py --home . reset-rounds example-org/example-app#42
python3 scripts/crazy-diamond/state.py --home . reset-rounds example-org/example-app#42 --bucket comment.override:alice
```

Resetting all buckets clears every count, `limit_notified`, and `last_worker_head_sha`. Passing `--bucket <bucket>` (`conflict`, `ci_failed`, `comment.machine`, `comment.human`, `comment.override:<login>`, `verifier`, or `total`) clears only that bucket and its `limit_notified` entry while preserving other buckets and `last_worker_head_sha`. The command is idempotent.

## Verifier triage

Verifier artifacts stay immutable. Per-finding dispositions go in the append-only log `state/crazy-diamond/verifier-triage.jsonl`, keyed by `(repo, pr_number, fingerprint)`.

Each entry records `severity` (`blocking`, `suggestion`, or `null` when the artifact cannot tell), `disposition` (`fixed`, `needs_human`, `wontfix`, `false_positive`, `follow_up`, or `not_triaged`), `actor` (`worker`, `owner`, or `precheck`), `reason`, optional `detail`, `artifact` (basename only), `target_sha`, and optional `commit_sha` (required for `fixed`). A worker's `wontfix` also has [`grounds`](#declining-a-suggestion), and `follow_up` has its [`item`](#fixing-a-finding-in-another-pr). `reason` is what the report shows under the finding, so `record-round` and `record-triage` refuse one over 110 characters. Names and exact conditions go in `detail`, which the report folds. The `fingerprint` hashes the normalized `skill`, `file`, and `summary`, excluding `line`, `target_sha`, `id`, and `failure_path`.

`record-triage` looks `severity` up in the verifier artifact for the PR and `target_sha`, so a worker cannot relabel a finding. A finding that is there as both counts as `blocking`.

- **Blocking findings:** Only entries with `actor: "owner"` and `disposition` of `wontfix`, `false_positive`, or `follow_up` suppress one in `precheck.py`. Workers cannot record those for a blocking finding or one of unknown severity; they [ask you](#questions-to-the-owner). An entry about a suggestion never suppresses the same finding once it comes back as blocking.
- **Suggestions:** A worker may fix one, or ask you. It may also decline one without your approval, but only with [evidence](#declining-a-suggestion). That a problem is rare or its fix is big is no reason to decline. Only you can send one to another PR. After any record but `not_triaged`, by a worker or by you, the suggestion never wakes a worker on that PR again. When you answer a question with a change to make, the agent starts a worker for it. That worker's push counts as an external one, so it resets the round counts.
- **Rules an agent set:** To fix a finding, a worker may change a rule of the spec without asking you, but only when the records show that an agent set the rule and none shows that a person set it or agreed to it. The record of the finding then says which rule changed, and how. A worker still asks you when a person set the rule or agreed to it, when the records do not tell who set it, and when the fix changes the design, such as a new stored field, or the PR's scope.
- **`not_triaged`:** The precheck writes this, as `actor: "precheck"`, when a [round limit](#round-limits) was reached before a worker looked at a suggestion. It does not count as triaged.

Invalid or forged lines are warned and skipped so they never suppress findings.

```bash
python3 scripts/crazy-diamond/state.py --home . record-triage \
  --repo example-org/example-app --pr 42 --target-sha abc123 \
  --artifact example-org__example-app__42__abc123.json \
  --fingerprint 0123456789abcdef01234567 \
  --disposition wontfix --actor owner --reason "This screen goes away next week"

python3 scripts/crazy-diamond/state.py --home . list-triage \
  --repo example-org/example-app --pr 42
```

You can pass `--file <path> --summary <text>` (with optional `--skill <name>`) instead of `--fingerprint` to compute the fingerprint from the finding fields.

### Declining a suggestion

A worker's `wontfix` needs `grounds`: which step of the triage in `skills/crazy-diamond/SKILL.md` allowed it, and the evidence. In `record-round` they are a field of the record. For `record-triage`, `--grounds-file <json>` names a file with the same object. Your own `wontfix` takes none.

| `step` | When | Fields |
|---|---|---|
| `not_wrong` | Nothing behaves wrongly | `seen`; what `users`, `operators`, and `other_code` get; `team_rules`, the files of rules it checked; `fix_places`, `{"now", "later", "why"}`, how many places a fix touches now and later |
| `leaves_no_trace` | It behaves wrongly, and comes right with nothing left to clean up | `seen`; `returns`, `by_itself` or `by_release` (once the fixed code is out); `run`, `{"command", "output_file", "wrong", "right"}`, a real run with one line of its output while it was wrong and a later one when it was right |

Both commands refuse the record and write nothing when:

- `grounds` are missing, lack a field, have an unknown one, or belong to any other record
- `seen` is over 110 characters, a sentence is under 10, or two fields, or a field and `reason`, say the same
- `fix_places.later` is more than `fix_places.now`
- `team_rules` holds something other than file paths, or a path twice
- `run.output_file` cannot be read or is empty, `wrong` and `right` are not two different whole lines of it, or `wrong` comes again after the last `right`

`output_file` is relative to the current directory. The commands read it once and do not save its path. An older `wontfix` line without `grounds` still counts.

### Fixing a finding in another PR

`follow_up` is your decision only, usually the answer to a question that has it as an option. The finding is settled once an open Orca item holds the work, so `--disposition follow_up` needs `--item <number>`, in `answer-question` and in `record-triage --actor owner`:

```bash
python3 scripts/crazy-diamond/state.py --home . answer-question \
  --repo example-org/example-app --pr 42 --question Q1 --option C --disposition follow_up --item 123
```

The command reads the item with `orca bot item show`, and saves its number and title as `item`. It refuses and writes nothing when Orca cannot be asked, or when the item does not exist, is closed, links this PR (it is then the PR's own item and closes with it), or does not name the fingerprint of every finding in its text or comments. Only these two commands ask Orca. The precheck and the report use what was saved. Nothing is recorded then, not even the answer, so the question stays open. When you answer several findings differently, the answer is recorded alone, and the report shows a finding as having no record since the answer until its item is recorded.

### Questions to the owner

A worker does not decide a finding that needs your call. It asks, and one question can cover several findings. Questions go in the append-only log `state/crazy-diamond/verifier-questions.jsonl`, with ids `Q1`, `Q2`, and so on for each PR.

- **`record-round`:** The worker records its whole round once: `questions`, `records` (`fixed`, `wontfix`, or `false_positive`), and `not_landed` (fixes whose push failed). It refuses the round and writes nothing when a finding is left out or appears twice, when a `wontfix` lacks its [evidence](#declining-a-suggestion), when a question lacks a required field (such as `happens`, which says whether the problem really happens and when, and whether that is a fact, a guess, or not checked), has fewer than two options, or does not recommend exactly one, when the visible part of a question is longer than 2,000 characters, or when the PR would have more than four open questions. Each finding of a question gets a `needs_human` record. `--dry-run` prints the text you would see and records nothing.
- **`needs-you`:** Writes the text of the PR's open questions to a file and prints the `--comment-file`, `--ask`, `--option`, and `--recommended` arguments for `orca bot item set`. The text shows the question, whether the problem really happens, examples, the impact today, the options, and the recommendation. The rules behind them, who decided each one, and the technical details are folded below, and left out when the text would pass Orca's limit of 8,000 characters.
- **`answer-question`:** Records your answer. With `--disposition wontfix`, `false_positive`, or [`follow_up`](#fixing-a-finding-in-another-pr), it also records that as your decision for every finding of the question. An agent that closes a question whose subject is gone adds `--actor worker`, and the report does not show it as your answer.
- **`list-questions`:** Prints each question with its state: `open`, `answered`, or `settled` (no answer needed, because each finding was asked again or decided another way).

`record-triage` refuses `needs_human`, because a finding waits for you only through a question.

```bash
python3 scripts/crazy-diamond/state.py --home . record-round \
  --repo example-org/example-app --pr 42 --target-sha abc123 --input-file round.json --dry-run

python3 scripts/crazy-diamond/state.py --home . needs-you \
  --repo example-org/example-app --pr 42 --comment-file question.md

python3 scripts/crazy-diamond/state.py --home . answer-question \
  --repo example-org/example-app --pr 42 --question Q1 --option B
```

The fields of a question are in `skills/crazy-diamond/SKILL.md`, under "Asking the owner".

### The published report

When `publish_pr_artifact: true`, `record-round`, `answer-question`, and `record-triage` append to the logs under `state.lock` first, release the lock, and then publish a report to `PUT /repos/{owner}/{repo}/pulls/{pr_number}/artifacts/verification-triage` via `orca/lib/pr_artifact.py` and `gh api`. The report is in Japanese (`orca/lib/verification_text.py`). In order, it shows whether anything waits for you and how many findings were fixed, declined, or sent to another PR, the open questions, the answered ones with what you decided, and one section per other finding: what became of it, whose decision that was, and why, next to what the last verification saw of it. A finding a worker declined also shows the step that allowed it and what the worker saw, with the rest of the evidence folded. One sent to another PR shows the number and title of its item. The `verification-report` shows a past finding [as it was found](../moody-blues/README.md#past-findings), so only this report says for each one whether it is solved. A finding of an earlier run that is in a question has such a section too. A fix a worker made after you answered a question is your decision. Folded below are where each finding is, and the earlier records that differ from the latest one. A `needs_human` record that belongs to no question is listed with the open questions, with its reason. Finding numbers are the ones of the `verification-report` ([how they are given](../moody-blues/README.md#finding-numbers)). When `verifier_artifacts_dir` is set, each finding shows its title (its summary when no artifact gives it a title) and `` `file:line` `` from valid `schema_version: 1` artifacts for the same `(repo, pr_number)`, preferring exact `(target_sha, fingerprint)` matches and falling back to the bare fingerprint when no source artifact is found (including missing, corrupt, or symlinked files). `commit_oid` uses `commit_sha` if it is 40 hex characters, otherwise `target_sha` if it is 40 hex characters, and is omitted otherwise. Publishing never alters the JSONL log. On success the output JSON adds `"pr_artifact_published": true`. On failure it warns on stderr, adds `"pr_artifact_published": false` and `"pr_artifact_error"`, and still exits `0`. When `false`, `gh` is not called.

A later commit whose findings leave nothing to handle wakes no worker, so nothing is recorded there. The precheck publishes the report on such a commit itself, from the logs, with no agent (`scripts/standing_triage.py`). It does so when the PR's newest artifact is for its head commit, and that artifact has past findings, also when all of them are solved, or findings of which none waits for a worker, such as suggestions it just recorded as `not_triaged`. Past findings do not wait for the worker of a new one: at a round limit none starts, and only this report says what became of them. The new one then shows as having no record yet. It leaves a commit alone when findings still stand there and all of them were recorded there, because the record commands published that report. A finding still stands unless the run saw it solved, or did not look and the last run that did saw it solved. One nobody recorded anything about says so. `triage-reports.json` remembers which logs the report was made from, so later runs do nothing until the logs change, and a report GitHub already has with the same text is not sent again. After a record command publishes, the next run compares with GitHub again, because a slow older report may have landed last. Publishing has 10 seconds a run for all PRs, in random order; what fails or does not fit is tried again on a later run. To do the same by hand, such as while the Automation is off (this always compares with GitHub, and may take up to a minute):

```bash
python3 scripts/crazy-diamond/state.py --home . publish-triage --repo example-org/example-app --pr 42
```

It prints `result` (`published`, `current`, `nothing`, or `failed`) and `why`, and is safe to run again.

## Worker models

`worker_models` in the config overrides the model and reasoning effort passed to each worker. Omit the whole section to inherit the bot, global, or agent default.

- `default` maps an agent ID (such as `claude` or `antigravity`) to `{ model, effort }`. `effort` is optional.
- `by_event` maps an event kind (`conflict`, `ci_failed`, `comment`, or `verifier`) to the same `<agent>: { model, effort }` mapping.
- When a PR combines multiple event kinds in one launch (including events already queued for that PR), a `by_event` override applies only when every event kind resolves to the same choice; otherwise it falls back to `default` (or the lower layers when `default` has no entry for that agent).

Resolution order is set-level replacement (an override never inherits `effort` from a lower layer):

1. `worker_models` in `config/automations/crazy-diamond.yaml`
2. `<bot home>/config/worker-models.yaml`
3. `<bots_root>/_orca/worker-models.yaml` (`ORCA_BOTS_ROOT` if set, otherwise the parent of `<bot home>`)
4. Agent default (no `--model` or `--effort`)

When `<bot home>/bot.json` is missing and `--agent` is not passed, `worker_model` and `worker_start_args` are omitted.

```yaml
worker_models:
  default:
    claude:
      model: claude-sonnet-5-6
      effort: high
    antigravity:
      model: gemini-helium-xhigh
  by_event:
    ci_failed:
      claude:
        model: claude-sonnet-5-6
        effort: high
      antigravity:
        model: gemini-helium-xhigh
    conflict:
      claude:
        model: claude-sonnet-5-6
        effort: high
      antigravity:
        model: gemini-helium-xhigh
```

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
- Copies `config.example.yaml` to `<bot home>/config/automations/crazy-diamond.yaml` if that file does not exist.
- Registers the Automation "Watch my PRs" on the bot, disabled, from `automation.json` and `prompt.md`: every minute in the timezone you give, a 60-second precheck, and `--results-to none`. `--set schedule=<cron>` changes the schedule.
- Gives the same result however many times it runs. It never writes where a file other than its link already exists, and it reuses the bot's Automation of the same name instead of adding one. [The installer](../../README.md#install-an-automation) lists its options.

## Configuration

Edit `<bot home>/config/automations/crazy-diamond.yaml`. The comments in `config.example.yaml` explain each key.

| Setting | Default | Meaning |
|---|---|---|
| `repositories` | none (required) | Watch your open PRs in these repositories (`OWNER/REPO`). A repository that does not exist or that you cannot read stops the precheck with exit code 10 |
| `exclude.labels` | none | PRs with one of these labels wake nobody |
| `exclude.branches` | none | PRs whose head branch matches one of these globs (such as `release/*`) wake nobody |
| `exclude.drafts` | `"false"` | `"true"` makes draft PRs wake nobody |
| `comment_authors` | everyone but you | Only comments from these logins count. `name[bot]` matches `name`, case does not matter, and your own comments never count |
| `replies` | drafts, and a thumbs-up on a person's comment that only agrees | Which comments count, and how a worker answers them. See [Replies](#replies) |
| `actions` | as in [Actions](#actions) | The action for each kind of change |
| `verifier_artifacts_dir` | unset (disabled) | Optional directory relative to the bot's home (for example `state/verifications`) holding verifier artifact JSON files (`<owner>__<repo>__<number>__<head_sha>.json`) |
| `publish_pr_artifact` | `false` | When `true`, `state.py record-round`, `answer-question`, `record-triage`, and the precheck (for a PR whose head has past findings, or findings but nothing for a worker) publish a Markdown `verification-triage` report to GitHub Pull Request Artifacts via `gh api` |
| `round_limits` | `10 / 10 / 5 / 10 / 2 / 20` | Max worker pushes per PR before notifying you on the PR's item. See [Round limits](#round-limits) |
| `worker_models` | inherit | Optional model and effort overrides for workers, automation-wide or per event kind. See [Worker models](#worker-models) |
| `max_parallel_workers` | 4 | Workers running at once, as a safety valve. See [Which PR starts](#which-pr-starts) |
| `state_dir` | `state/crazy-diamond` | Where the state files go, relative to the bot's home |

An excluded PR is still tracked: its changes are recorded and wake nobody, so removing an exclusion later does not replay them.

Then run the precheck by hand once.

```bash
cd ~/.orca/bots/<bot>
python3 scripts/crazy-diamond/precheck.py --home .
```

The first run records what is on your PRs now (conflicts, failing checks, comments) as the baseline and wakes nobody. Changes after it wake the agent. A PR the precheck first sees later, because you added its repository or it first came among the 20 most recently updated PRs, counts the conflicts, failing checks, and comments it already has as new changes.

| Exit code | Meaning |
|---|---|
| 0 | Wrote `state/crazy-diamond/pending.json` |
| 1 | Nothing to do, a run is in progress, or the baseline was recorded |
| 2 | Usage error |
| 10 | Config error, or a configured repository or `replies` team does not exist or is not readable |
| 11 | `gh` is not logged in |
| 12 | `gh` is missing or failed, or GitHub returned an error |

When it stops with 10 or above, the reason stays in `state/crazy-diamond/stop.json`.

## Which PR starts

Two separate questions decide when a queued PR gets its worker. `state.py show` prints the answer for each queued PR under `waiting`.

**May it start?** This depends only on the PR and on the PRs of its stack. PR B is stacked on PR A when A's head branch is B's base branch, in one repository. A PR does not start while it is held or at its round limit. It also does not start while a PR below it, at any depth, still gets work from crazy-diamond:

| State of the lower PR | The upper PR |
|---|---|
| It is queued for a worker, also when it waits for a free slot, or for the next precheck after someone else pushed | Waits, for 6 hours at most |
| A worker runs on it | Waits, for 6 hours at most |
| It has a change or verifier findings that no agent has taken up yet | Waits |
| One of its checks failed, and others still run | Waits, for 6 hours at most |
| GitHub still works out whether it has a conflict | Waits, for 6 hours at most |
| It is held | Goes ahead |
| It is at its round limit | Goes ahead |
| An owner's answer or a `notify` change is all that is left | Goes ahead |
| `exclude` matches it, or the action for its change is `ignore` | Goes ahead |
| Its checks still run and none failed, or they failed and a worker already reported on them | Goes ahead |
| Its last 3 workers in a row were lost, or one was at the round limit | Goes ahead |
| It is merged or closed, or not among the 20 PRs of the search | Goes ahead |

A lower PR also waits, for 6 hours at most, while a worker runs on a PR above it. Its fix has to go up into that branch, and two workers must not be on one branch. No other PR of the stack starts above it in the meantime, so the lower PR is next. Two PRs from one head branch into different bases wait for each other's worker for the same reason.

Single PRs, separate stacks, and PRs on the same base branch never wait for each other. Neither do PRs stacked on each other in a circle, and a PR from a fork counts as below nothing.

**Is there a free slot?** `max_parallel_workers` is only a safety valve for the computer and the usage quota, never a way to put PRs in order. The PRs that may start and find no free slot stay queued. They start oldest first when a worker ends, and a change that arrives later never moves ahead of them.

## A worker that ends without a report

The precheck asks Orca every 5 minutes about each worker that `workers.json` says runs. When the worker ended and nobody ran `state.py done` for it within 10 minutes, the precheck frees the slot and queues the PR again, in its old place and with the same events. The same happens to a PR whose agent run died before it recorded a dispatch, after 15 minutes, and to a worker Orca could say nothing about for 6 hours. When the agent notices the end of such a worker first, it runs `state.py done --run` without `--head-sha`, and the next precheck does the same. After 3 lost workers in a row, or one at the round limit, the PR leaves the queue, and the agent puts it once on the PR's Orca item as Needs you. A new change gives the PR new tries, with the changes the lost workers had.

A worker that Orca says is alive keeps its slot, however long it runs or waits for an answer in its terminal. Stop it with `orca orchestration worker-stop`.

Each start has its own `run` id. A worker's first step is `state.py started` with that id. When it fails, the PR has another worker, and this one changes nothing.

## Keeping crazy-diamond off a PR

A hold keeps crazy-diamond off a PR that someone else is working on. Without one, a worker can start a minute after a push. It then stops as soon as it sees another push.

**A hold.** A person or another worker who is about to work on your PRs can hold them. A hold lives only in `state/crazy-diamond/holds.json` in the bot's home, so nobody else sees it on GitHub. While it lasts, no worker starts on the held PRs, and the precheck keeps their changes for later. A conflict that was resolved in the meantime wakes nobody. A hold names one repository and either a PR number or a glob on the PR's head branch, and it always has an end time.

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

When you give another worker a task on your PRs, put both steps in its spec: hold first, with the bot's home as `--home`, and release last, also when the work fails. `python3 scripts/crazy-diamond/state.py --home . show` prints the holds.

**When someone pushes anyway.** A worker compares the PR's head branch with the commit it was started for before it changes anything, and with the commit it built on right before each push. When someone else pushed, it takes back its own unpushed work, stops, and reports. It never pulls and pushes again, and never force-pushes. The agent then runs `state.py done --moved`, and the first precheck that reads the PR after that queues it again in its old place, with the changes that are still there:

| Change the stopped worker had | On the new head |
|---|---|
| Comments | Start a worker again. It skips those already answered |
| A conflict | Starts a worker again, unless GitHub says that the PR can be merged |
| CI failures and verifier findings | Start a worker again only when they are about the new head. Those of the old commit are dropped, because the new one has checks and a verification of its own |

When none is left, or `exclude` matches the PR now, the PR leaves the queue, and the count below starts again. The exception is a PR that `exclude` does not match and whose earlier worker [ended without a report](#a-worker-that-ends-without-a-report): it keeps its changes, because that worker's push may still have to go up into the PRs above. After 3 workers in a row that a push stopped, also when new changes came in between, the PR leaves the queue and the agent turns its Orca item Needs you.

## What one call reads

Each run is one GraphQL call that costs about 7 rate-limit points, so a run every minute uses about 420 of the 5000 points an hour. A PR that the search no longer returns costs one more small call on that run, to confirm whether it closed. A closed or merged PR is dropped from the state and wakes nobody, unless [a reply was left on it](#when-you-decided): the same call reads that, too. A decided reply that is still missing on an open PR costs one more small call, once.

| What | Cap |
|---|---|
| Open PRs | the 20 most recently updated (the precheck prints a warning when you have more) |
| Check runs and statuses on the head commit | 100 |
| PR comments | the newest 30 |
| Reviews | the newest 30 |
| Review threads | the newest 30, with the newest 10 comments each |

A new comment is always among the newest, so the caps miss one only when more than the cap arrive between two runs. A cancelled check is not a failure. A review counts as a comment only when it has a body. A line comment matches `replies` texts through its review's body only while that review is among the newest 30.

## Enable the Automation

Once the precheck runs by hand as [Configuration](#configuration) shows, enable the Automation the install registered. The install printed its id, and `orca automations list` shows it too.

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` wakes the agent only when there is a change, when a worker slot frees up for a waiting PR, when a hold ran out, when a reply was left, or when the precheck has newly stopped. The agent puts the stop reason once on an item linked to `state/crazy-diamond/stop.json`. While it stays stopped for the same reason, it does not wake the agent.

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
      "action": "fix",
      "pr": {"key": "example-org/example-app#12", "repo": "example-org/example-app", "number": 12,
             "url": "...", "title": "...", "head_ref": "feature/x", "base_ref": "main",
             "head_sha": "abc123", "base_sha": "def456", "is_draft": false},
      "detail": {"sha": "abc123", "failed": [{"name": "test", "url": "..."}], "new": ["test"]}
    }
  ],
  "workers": {"running": 1, "queued": 0, "max": 4, "startable": 0}
}
```

A hold that ran out is an event with `"kind": "hold_expired"`, `"action": "notify"`, no `pr`, and `"hold": {"repo", "target", "until", "held_at"}`. A round limit reached is an event with `"kind": "limit_reached"`, `"action": "notify"`, `pr`, and `"detail": {"bucket", "count", "limit", "head_sha", "blocked_kinds", "blocked_comments"?}`. A PR whose workers were lost 3 times in a row, or once at the round limit, is an event with `"kind": "worker_lost"`, `"action": "notify"`, `pr`, and `"detail": {"lost": [{"dispatch", "at", "why"}], "kinds"}`. Replies that were left are an event with `"kind": "replies_left"`, `"action": "notify"`, a `pr` with only `key`, `repo`, `number`, and `url`, and `"detail": {"state", "replies": [{"note", "comment", "url", "step", "to_post"}]}`.

When `<bot home>/bot.json` exists or `--agent` is passed, each event that starts a worker (one with `pr` and an `action` other than `notify`) also carries `worker_model` (`{"agent", "model", "effort", "source"}`) and `worker_start_args` (a list such as `["--agent", "claude", "--model", "...", "--effort", "..."]`). `hold_expired` and `notify` events omit them. `state.py next` emits the same two fields for the worker it starts without storing them in `workers.json`.

In a `ci_failed` event, `failed` has every check that failed on the head, and `new` the names of those no event had yet. While checks run, failures wait for the others, so one event has them all. When a check is still running 6 hours after checks were first seen running on that head, the failures fire without it, and each later one fires at once. Failures on another head than the one a running worker started from, such as its own push, wait until that worker ends, because it fixes only the head it started from. With `ci_failed: notify` they do not wait for it.

`detail` is `{}` for `conflict`, `{"sha", "artifact", "verdict", "blocking": [{"fingerprint", "file", "line", "summary", "failure_path"}], "suggestions": [...]}` for `verifier` (`artifact` is relative to the bot's home, `verdict` is the artifact's own, and `suggestions` items have the same keys as `blocking` items), and for `comment` it is `{"comments": [{"id", "type", "author", "class", "replies", "url", "updated_at", "edited", "thread_id"?, "path"?}]}`. `type` is `issue_comment`, `review`, or `review_comment`. `class` is `machine` or `human`, and `replies` is `{"needs_owner", "wont_fix", "fixed", "agree"}`, each `post`, `draft`, `react`, or `none`, with `overrides` applied. Comment bodies are not copied; the worker reads them with `gh`.

## State files

All in `state/crazy-diamond/`.

| File | Written by | Holds |
|---|---|---|
| `seen.json` | the precheck only | Each open PR's last mergeable state, reported CI failures for its head commit, comments seen, and last processed verifier artifact SHA |
| `heads.json` | the precheck only | Each open PR's head commit, base branch, base commit, and head branch, whether `exclude` matches it, since when checks run on the head without a break (`checks_since`), since when GitHub does not know whether it has a conflict (`unknown_since`), whether that conflict would start a worker (`may_conflict`), whether a change that would start a worker waits for the end of a hold (`held_change`), and `due`: `ci` while checks run and a failure would start a worker, `ci_failed` when one already failed and waits. The precheck writes it before `workers.json` and `pending.json` |
| `holds.json` | `state.py hold` and `release`; `route` removes a hold that ran out | The holds and their end times |
| `workers.json` | `state.py`; the precheck queues the PR of a lost worker, or of one that someone else's push stopped, again | One record per PR with a worker: `queued`, `running`, or `moved` (someone else pushed, and no precheck has read the new head yet), its events, its item, its `run` and dispatch, its `start_head_sha`, when Orca was asked about it, its lost workers, and in `moved` the workers in a row that a push stopped |
| `rounds.json` | `state.py` and the precheck | Per-PR worker push counts by bucket, `total`, `last_worker_head_sha`, `limit_notified`, and any unresolved `pending_round` |
| `pending.json` | the precheck | The events of one run, waiting for the agent |
| `processing.json` | `state.py claim` | The events the agent is working on, each marked `routed` once it is. The precheck gives the others of a run that died to the next run |
| `stop.json` | the precheck | Why it stopped, and whether the agent told you |
| `verifier-questions.jsonl` | `state.py record-round` and `answer-question` | Append-only questions to the owner and their answers |
| `verifier-triage.jsonl` | `state.py record-round`, `answer-question`, and `record-triage`; the precheck adds `not_triaged` entries | Append-only verifier finding dispositions; owner-approved `wontfix`, `false_positive`, and `follow_up` entries suppress matching blocking findings, and any entry but `not_triaged` stops a suggestion, in `precheck.py` |
| `triage-reports.json` | the precheck and `state.py publish-triage` | Per PR, the commit the last report without a worker is on and a hash of the logs it was made from |
| `replies.json` | `replies.py`, under `replies.lock` | Per PR and comment, the findings and text of the reply, your answers about them with the Orca event each came from, and what of it is on GitHub |
| `reply-notices.json` | the precheck and `state.py route` | Which replies were looked up as left, and which of them you were told about |
| `outlook.json` | the precheck; the commands of `state.py` that change one of the other files write it again | For [moody-blues](../moody-blues/README.md): when the precheck that last read GitHub for it began (`written_at`); per open PR its head commit, what crazy-diamond will still do on it by itself (`work`, or `null`), whether a failure of its running checks would start a worker (`ci`), and, only when it has no work yet, from when on it will have some (`work_from`); and per PR the findings somebody declined or asked you about (`decided`) |
| `state.lock` | `state.py` and the precheck | A lock that serializes updates to `workers.json`, `holds.json`, `rounds.json`, `verifier-questions.jsonl`, `verifier-triage.jsonl`, `triage-reports.json`, `reply-notices.json`, and `outlook.json` |

When a worker finishes, run `python3 scripts/crazy-diamond/state.py --home . done <OWNER/REPO#N> --run <run> --head-sha <ending head sha>` to record the outcome and free its slot. Leave out `--head-sha` only when the worker ended without a report: the next precheck then queues its PR again. To free a slot by hand and drop the record, leave out both.

Add `--moved` to `--run` and `--head-sha` when the worker stopped because someone else pushed to the PR's own head branch. It prints `"retry": true` when the next precheck queues the PR again. For the third such worker in a row it prints `"retry": false`, with the stops in `moved` and the `kinds` of change that are left, and deletes the record.

### What moody-blues reads

`outlook.json` says what crazy-diamond will still do on each PR by itself. [moody-blues](../moody-blues/README.md) reads it to verify a stack from the bottom up. The file must never say that a PR has no work left when it has some:

- The file is gone while the other files change. A process that is killed on the way leaves no file, and moody-blues waits.
- Only a precheck that read GitHub through to its end creates the file, once its other files are written.
- A command that changes what the file says removes it first and writes it again last. It does so only when the file was there.
- A command keeps `written_at`, so the file shows its age when no precheck runs any more. moody-blues waits once it is 90 minutes old.
- A precheck that is busy or cannot read GitHub leaves the file as it is. A run of the agent keeps the precheck busy for 75 minutes at most, so the file does not get too old by that.
- `work_from` is a time at which a PR with `"work": null` gets work although no file changes. Today that is the end of the hold on a PR with a waiting change, also one that came during the hold. From then on, moody-blues treats the PR as one that has work.
- One gap is left: after `reset-rounds`, a change that came while the PR was at its round limit shows up only with the next precheck.

## Tests

```bash
./orca/automations/crazy-diamond/tests/test-crazy-diamond.sh
```

They never call GitHub or Orca. `tests/fake_gh.py` and `tests/fake_orca.py` stand in for `gh` and `orca`, first on `PATH`.
