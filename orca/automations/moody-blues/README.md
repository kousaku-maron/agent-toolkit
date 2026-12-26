# moody-blues

![A purple armored figure fans out a trail of diff cards and points at a red crack splitting one card](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot has a worker in a separate context verify your open PRs and stores proven findings as immutable JSON artifacts. The worker is told not to change code, push, or post. That is an instruction only: nothing in its environment blocks a write.

Like Moody Blues replaying a scene to uncover what went wrong, it verifies a PR's changes in a separate context and records proven failures as artifacts.

- A precheck (no LLM) checks that enabled `pstack` skills exist for the resolved Coding Agent, then runs one GitHub GraphQL call on a schedule to inspect open PRs you authored in the configured repositories.
- On its first run (when `seen.json` does not exist), the precheck records the current `head_sha` of your open PRs, at most the 20 most recently updated, as a baseline and wakes no one. Only new PRs or new commits (`head_sha` changes) start verification after that.
- PRs are filtered by baseline `seen.json`, `exclude`, `require_ci_green`, optional `path_globs`, and whether an artifact already exists for the PR's current `head_sha`.
- PRs stacked on each other are verified from the bottom up. PRs that are not in one stack are verified at the same time. See [Which PR is verified next](#which-pr-is-verified-next).
- When a new head only took in the base branch and the PR's own diff is the same byte for byte, the precheck carries the previous result over, with no worker. See [Carrying a result over](#carrying-a-result-over).
- Each matching PR is verified in a separate worker context using the enabled `pstack` verification skills (`interrogate`, `blast-radius`, `thermos`).
- Workers never edit files, commit, push, comment on PRs, submit reviews, change labels, or close/merge PRs.
- Results are stored as immutable `1 PR x 1 SHA = 1 JSON` files under `artifacts_dir` (default `state/verifications/`). A new commit (`head_sha`) triggers a fresh verification automatically. The first review runs in `full` mode, and subsequent commits run in `incremental` mode against the latest verified artifact SHA when that commit is still an ancestor.

## Requirements

- Python 3 (standard library only)
- The GitHub CLI (`gh`), logged in with `gh auth login` as you
- The Orca CLI (`orca`)

## Install

Create the bot in Orca first. Then run this with the bot's home and name as `orca bot list` shows it.

```bash
orca/automations/moody-blues/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- Writes `<bot home>/skills/moody-blues/SKILL.md`, pointing to this folder's `skills/moody-blues/SKILL.md`, and links `<bot home>/scripts/moody-blues` to this folder's `scripts/`.
- Copies `config.example.yaml` to `<bot home>/config/automations/moody-blues.yaml` if it does not exist.
- Registers the Automation "Moody Blues" on the bot, disabled, from `automation.json` and `prompt.md`. `--set schedule=<cron>` changes the schedule.
- Rerunning is idempotent. See [the installer](../../README.md#install-an-automation) for options.

## Configuration

Edit `<bot home>/config/automations/moody-blues.yaml`.

| Setting | Default | Meaning |
|---|---|---|
| `repositories` | none (required) | Non-empty list of `OWNER/REPO` repositories to inspect |
| `path_globs` | omitted (all PRs match) | Optional non-empty list of globs. A PR matches when any changed file matches at least one glob |
| `exclude.labels` | none | PRs with any of these labels are skipped |
| `exclude.branches` | none | PRs whose head branch matches any of these globs are skipped |
| `exclude.drafts` | `"false"` | `"true"` skips draft PRs |
| `checks` | `interrogate: true`, others `false` | Skill toggles (`interrogate`, `blast_radius`, `thermos`). At least one must be `true`. If `checks` is present in the YAML, omitted keys default to `false` |
| `require_ci_green` | `true` | Verify only PRs whose latest commit checks all passed |
| `max_parallel_workers` | `4` | Verification workers running at once (`>= 1`), as a safety valve. See [Which PR is verified next](#which-pr-is-verified-next) |
| `state_dir` | `state/moody-blues` | State directory relative to the bot home |
| `artifacts_dir` | `state/verifications` | Directory for immutable verification JSON files, relative to the bot home |
| `crazy_diamond_outlook` | unset (moody-blues works alone) | Path of the `outlook.json` of a [crazy-diamond](../crazy-diamond/README.md#what-moody-blues-reads) that works on the same PRs, relative to the bot home (for example `state/crazy-diamond/outlook.json`). See [Which PR is verified next](#which-pr-is-verified-next) |
| `publish_pr_artifact` | `false` | When `true`, `state.py write-artifact` publishes a Markdown `verification-report` to GitHub Pull Request Artifacts via `gh api` |
| `worker_models` | inherit | Optional `default`-only worker model overrides (same structure as `aerosmith`) |

### CI green rule

When `require_ci_green` is `true`, only PRs with `ci == "green"` are selected:

- **Zero checks is not green:** if a PR has no commits, no `statusCheckRollup`, or `0` check contexts, `ci_status` returns `"none"`, so the PR is skipped when `require_ci_green: true`.
- `CheckRun`: `status != "COMPLETED"` is `"pending"`. `conclusion` in `{"SUCCESS", "NEUTRAL", "SKIPPED"}` is green; every other conclusion (including `CANCELLED` and `FAILURE`) fails.
- `StatusContext`: `state == "SUCCESS"` is green; `state` in `{"PENDING", "EXPECTED"}` is `"pending"`; every other state fails.
- `rollup.state`: if any check is pending or `rollup.state` is `PENDING`/`EXPECTED`, status is `"pending"`. If any check failed or `rollup.state` is `FAILURE`/`ERROR` (or present and not `SUCCESS`), status is `"failed"`. Otherwise status is `"green"`.

Set `require_ci_green: false` to include `"none"`, `"pending"`, and `"failed"` PRs.

### `path_globs` behavior

Patterns support `**/`, `/**`, `**`, `*`, `?`, and character classes `[...]`.

- `**/migrations/**` matches both `migrations/001.sql` and `apps/api/migrations/sub/001.sql`.
- It does not match `apps/api/notmigrations/001.sql` or `apps/api/migrations.sql`.
- When a PR has more than 100 changed files (`files.totalCount > len(files.nodes)`), `precheck.py` fetches the complete file list with `gh api --paginate --slurp repos/<repo>/pulls/<number>/files`.

### Worker models

`worker_models` supports only `default` (no `by_event`), matching `aerosmith`:

```yaml
worker_models:
  default:
    claude:
      model: claude-opus-5-6
      effort: high
    antigravity:
      model: gemini-helium-high
```

Resolution follows `orca/lib/worker_model.py` (`config/automations/moody-blues.yaml` -> `<bot home>/config/worker-models.yaml` -> `<bots_root>/_orca/worker-models.yaml` -> agent default). When `<bot home>/bot.json` is missing and `--agent` is not passed, `worker_model` and `worker_start_args` are omitted.

## Which PR is verified next

Two separate questions decide when a PR gets its worker. `state.py show` prints the answer for each PR under `heads`, in `waiting`, as of the last precheck.

**May it start?** This depends only on the PR and on the PRs of its stack. PR B is stacked on PR A when A's head branch is B's base branch, in one repository. A verification of B is out of date as soon as A changes, because the change comes up into B. So a PR waits while a PR below it, at any depth, is expected to change without a person. Six hours in a row on the same head are the most it waits:

| State of the lower PR | The upper PR |
|---|---|
| Its checks run, or its head is new and has had no check for less than 10 seconds | Waits |
| It is being verified, or is itself next | Waits |
| crazy-diamond has not looked at it, at its new head, or at the findings just saved for it yet, has findings, a comment, a conflict, or a failed check to handle, or is fixing it | Waits |
| Its checks still run, and crazy-diamond would fix a failure | Waits |
| `crazy_diamond_outlook` is set and [cannot be read](#when-the-state-of-crazy-diamond-cannot-be-read) | Waits, also after 6 hours |
| It is verified, and only the owner's answer is left | Goes ahead |
| Its checks failed and nobody fixes them, or it has no checks | Goes ahead |
| `exclude` matches it (a draft with `drafts: "true"`, too), `path_globs` does not, or it is in the baseline | Goes ahead |
| crazy-diamond holds it, is at its round limit, or excludes it | Goes ahead |
| The time in its `work_from` has passed: crazy-diamond takes it up from then on, although `outlook.json` was written before | Waits |
| It is merged, closed, somebody else's, in another repository, or not among the 20 PRs of the search | Goes ahead |
| Any other state that waits, after 6 hours in a row on the same head | Goes ahead |

moody-blues reads the crazy-diamond states from the file `crazy_diamond_outlook` names, and runs nothing of crazy-diamond. Without the setting, no PR waits for crazy-diamond. Single PRs, separate stacks, and PRs on the same base branch never wait for each other. Neither do PRs stacked on each other in a circle, and a PR from a fork counts as below nothing.

**Is there a free slot?** `max_parallel_workers` is only a safety valve for the computer and the usage quota, never a way to put PRs in order. A PR that may start and finds no free slot stays in line. The next precheck after a worker ends starts the PR that has waited longest, and does not wait for the other workers. One PR never has two workers.

### When the state of crazy-diamond cannot be read

`crazy_diamond_outlook` is set, and the file is missing, is not JSON, has another shape, or no precheck of crazy-diamond has written it for 90 minutes. Then nobody knows what crazy-diamond will still do:

- A PR with an open PR below it waits until the file can be read. `waiting` says why. The other PRs are verified as usual.
- A PR waits too when it could be [carried over](#carrying-a-result-over) only if somebody decided on its earlier findings. No worker starts on it.
- A file that is gone for a moment does not start the 6 hours of a wait again. After 30 minutes without it, a wait for crazy-diamond starts from zero.
- After 30 minutes in a row, the agent puts a Needs you item on `state/moody-blues/outlook_unreadable.json`, once each time this happens. Get crazy-diamond running again, or remove the setting to let moody-blues work alone.

### A worker that ends without a result

The precheck asks Orca every 5 minutes about each worker that `workers.json` says runs. When the worker ended and nobody ran `state.py done` for it within 10 minutes, the slot is free again and the PR goes to the back of the line. The same happens to a PR whose agent died before it recorded a dispatch, after 15 minutes, and to a worker Orca could say nothing about for 6 hours. A saved artifact frees the slot at once. A worker that Orca says is alive keeps its slot, however long it runs; stop it with `orca orchestration worker-stop`. A head whose workers failed twice waits 30 minutes before the third try, and 30 minutes more before each further one.

Each start has its own `run` id. A worker's first step is `state.py started` with that id. When it fails, the PR has another worker, and this one writes nothing. `write-artifact --run` refuses a run that is no longer the PR's worker.

### Carrying a result over

A PR that takes in its base branch gets a new head with nothing new to verify. The precheck saves the artifact for that head itself, without a worker and without a slot, when all of this holds:

- The previous artifact has a `base_sha`, and its `target_sha` is an ancestor of the new head.
- The PR's own diff (`<base>...<head>`, from GitHub) is the same byte for byte at both heads, line numbers included, and names as many files as the PR has.
- For every finding that may still be wrong at the previous head, also one of an older run that no later run saw solved, the newest decision in crazy-diamond's records declines it or asks the owner about it. `fixed` is no such decision, because only a verification can tell. A decision on a suggestion does not cover the same finding raised as `blocking`. Without crazy-diamond, a PR with such findings is never carried over. While its state cannot be read, a PR waits when only this rule is open.

In every other case, also when GitHub does not answer, a worker verifies the head. `needs_worker` in `heads.json` says why. The artifact is the one a worker writes for a clean base-branch merge (`"skills_run": []`), with every earlier finding as `not_checked`, and it is published the same way. One run spends at most 15 seconds on comparing and goes on in the next one.

## Verification artifacts

Each completed verification writes one immutable file:

```text
<artifacts_dir>/<owner>__<repo>__<pr_number>__<sha>.json
```

`repo` must be a valid `OWNER/REPO` with no `.` or `..` segments, `pr_number` must be a positive integer, and `target_sha` must match `^[0-9a-fA-F]{7,64}$` (normalized to lowercase). `artifact_path` resolves real paths and rejects path traversal and symlinks.

```json
{
  "schema_version": 1,
  "repo": "example-org/example-app",
  "pr_number": 42,
  "pr_title": "Sign in with an account of another service",
  "target_sha": "abc1234",
  "base_sha": "9876543",
  "created_at": "2026-12-21T10:00:00Z",
  "review_mode": "incremental",
  "previous_sha": "0123456",
  "skills_run": ["interrogate"],
  "verdict": "fail",
  "production_impact": "None. Sign-in is still switched off.",
  "before_release": "Does sign-in work with the real account service?",
  "spec": {
    "purpose": "People can sign in with an account they already have.",
    "example": {
      "situation": "Someone opens the app for the first time on May 1.",
      "steps": ["They choose the other service and agree there.", "The app opens, and they are signed in."]
    },
    "note": null,
    "exceptions": [{"when": "The link is older than 10 minutes", "what": "The app asks them to start again", "money_loss": null}],
    "decisions": [
      {
        "id": "S1",
        "summary": "A sign-in link works for 10 minutes.",
        "topic": "How long a token works",
        "value": "10 minutes",
        "reason": "Twice the slowest sign-in measured",
        "source": {"kind": "design", "ref": "Design page, section 2", "url": "https://example.com/design", "date": "2026-12-01"}
      }
    ]
  },
  "checked": [{"by": "verifier", "text": "A link older than 10 minutes is refused"}],
  "unchecked": ["Sign-in through the real service"],
  "findings": [
    {
      "id": "F1",
      "skill": "interrogate",
      "severity": "blocking",
      "file": "src/auth.py",
      "line": 88,
      "summary": "A used link signs in again",
      "situation": "Someone opens the same link a second time.",
      "impact": "Anyone who copies the link can sign in as that person.",
      "cause": "Using a link does not mark it as used.",
      "decision_ids": ["S1"],
      "proposed_fix": "Let each link work only once.",
      "failure_path": "POST /callback with a reused nonce bypasses expiry check on line 88"
    }
  ],
  "past_findings": []
}
```

`write-artifact` refuses an artifact that lacks one of these fields or has one over its limit, and names the field. A field with a limit is one line that the reports show. Longer text goes in the field in the last column. The report folds `failure_path`. It does not show the other fields of that column, which stay in the JSON for the next run and for crazy-diamond's questions.

| Field | Holds | At most | Longer text goes in |
|---|---|---|---|
| `pr_title` | The PR's title | | |
| `production_impact` | What it does to production today, the conclusion first | 80 characters | `checked` |
| `before_release` | What a person must check before the release, or `null` | 80 | `unchecked` |
| `spec.purpose` | Who can do what after this PR | 60 | `spec.exceptions`, `spec.decisions` |
| `spec.example` | One typical case: `situation` and 1 to 5 `steps`, or `null` | 60 each | `spec.exceptions` |
| `spec.note` | One more thing the example does not show, or `null` | 80 | `spec.exceptions` |
| `spec.exceptions` | `{"when", "what", "money_loss"}` rows of how it can go differently; may be `[]` | | |
| `spec.exceptions[].money_loss` | When a user of the product loses money by it though it works as designed: who, how much, and how it is put right. The report shows every such row, with the `when` of the row before it, which may then have 60 characters and one line. `null` otherwise | 70 | `what` |
| `spec.decisions` | The choices that shape the behavior, each with `id`, `summary`, `topic`, `value`, `reason`, and `source`; may be `[]` | `summary` 60 | `value`, `reason` |
| `source` | `kind` (`owner`, `design`, `external`, `ai`, or `unknown`) and `ref`, with an optional `url` and `date` (`YYYY-MM-DD`) | | |
| `checked` | `{"by", "text"}` rows; `by` is `verifier` (ran it), `pr_test`, or `code_read`. Not empty when a skill ran | | |
| `unchecked` | What nobody checked; may be `[]` | | |
| `findings[].summary` | The harm, as a heading | 50 | `failure_path` |
| `findings[].situation` | When it happens | 90 | `failure_path` |
| `findings[].impact` | What people see | 70 | `failure_path` |
| `findings[].cause` | Why it happens | 70 | `failure_path` |
| `findings[].proposed_fix` | How to fix it | 70 | `failure_path` |
| `findings[].title` | The heading instead of `summary`. Only for an earlier finding whose `summary` is over the limit; saved for every finding | 50 | `failure_path` |
| `findings[].decision_ids` | Ids of `spec.decisions` the finding comes from, the closest first; may be `[]` | | |

`write-artifact` adds `base_sha`, the base commit that `state.py next` gave the worker of `--run`, and refuses it in the input. Without `--run`, as after a verification by hand, it is `null`.

### Finding numbers

`write-artifact` sets `findings[].id`, so the input has no `id`. The number belongs to the PR, not to one run: `orca/lib/verification_artifacts.py` walks the PR's saved artifacts from the oldest and gives each finding it has not seen the next number. A finding is the same one when its `skill`, `file`, and `summary` are the same. A number is never given to another finding, and crazy-diamond counts the same way, so finding 2 is the same finding in both reports, however many times the PR is verified. A finding an earlier artifact already has may keep a `summary` over the limit, because other words would make it a new finding. The new artifact's `created_at` is always after the newest saved one, so no number changes later. One artifact cannot hold the same finding twice.

### Past findings

`past_findings` has one entry for each finding an earlier artifact of the PR raised and this one does not. `write-artifact` refuses an artifact that leaves one out, and names it by number and summary. `state.py earlier-findings` prints what there is to write about. The entries play no part in the verdict, the numbers, or what wakes crazy-diamond.

A finding stays as it was raised. The report shows a past finding as the first artifact that raised it has it: the texts, the decision it comes from, the severity, the place, and the reproduction, with the date and commit of that run. No later run changes that part of the report, except to add once what no artifact had saved. What a run saw of it later is in the entry. The first line of the report warns of the ones that block the merge, and only crazy-diamond's [`verification-triage`](../crazy-diamond/README.md#the-published-report) shows it for each finding, next to what was decided. Without crazy-diamond, it is in the JSON only.

| Field | Holds | At most |
|---|---|---|
| `id` | The number of the finding, such as `F1` | |
| `status` | What this run saw: `resolved`, `remains`, or `not_checked` | |
| `checked_by` | `verifier`, `pr_test`, or `code_read`; `null` for `not_checked` | |
| `status_note` | What was done and seen, or why nobody looked | 70 characters |
| `title`, `situation`, `impact`, `cause`, `proposed_fix` | As in `findings`. Only what no earlier artifact has | 50, 90, 70, 70, 70 |
| `decision_ids` | As in `findings`. Only when no earlier artifact has it, and optional | |

- `id`, `status`, `checked_by`, and `status_note` are all an entry needs in every run. A finding saved before one of the texts existed needs that text once, and `write-artifact` names it. The oldest saved text counts, and `write-artifact` refuses other words for it. The same holds for the `title` of a finding raised again.
- With `"skills_run": []` nothing was checked, so `write-artifact` lists the earlier findings itself as `not_checked` and refuses a status.
- `write-artifact` adds `fingerprint`, by which crazy-diamond finds the finding.

`write-artifact` checks the shape only of what it writes. An artifact saved in an older shape still counts as verified, still serves as the previous artifact, and still appears in the history with its findings.

### Full and incremental verification

When `precheck.py` selects a PR, it inspects `artifacts_dir` for the latest valid `schema_version: 1` artifact matching the same `repo` and `pr_number` with a different `target_sha`:

- Candidates are ordered by parsed `created_at` in UTC descending, with filename descending as the deterministic tie-break.
- Corrupt JSON, non-object files, unsupported `schema_version`, invalid `target_sha`, and missing or invalid `created_at` are skipped with a warning on stderr. Artifacts for other repos or PR numbers and symlinks are ignored silently.
- If no previous artifact exists, `pending.json` sets `"review_mode": "full"` and `"previous_sha": null`, and the worker verifies the full PR diff (`base_sha...head_sha`).
- If a previous artifact exists, `pending.json` sets `"review_mode": "incremental"` and `"previous_sha": "<prev_target_sha>"`.
  - If `previous_sha` is missing locally or is not an ancestor of `head_sha` (rebase, force-push, or shallow clone), the worker falls back to `full` verification and records `"review_mode": "full"` and `"previous_sha": null`.
  - When `previous_sha` is an ancestor of `head_sha`, the worker excludes unrelated upstream changes from base-branch merges by intersecting `<previous_sha>..<head_sha>` with the PR's own changed files (`git diff --name-only <base_sha>...<head_sha>`) and inspecting non-merge diffs (`git log --no-merges -p <previous_sha>..<head_sha> -- <pr_files>`).
  - If the update is only a clean base-branch merge with no meaningful new PR-side diff, the worker skips running skills and writes `"skills_run": []`, `"verdict": "pass"`, `"findings": []`, `"review_mode": "incremental"`, and `"previous_sha": "<previous_sha>"`. It does not skip while nobody has decided on a finding of the previous artifact; it checks that finding again.
- In `incremental` mode, `write-artifact` copies `spec` and `production_impact` from the artifact of `previous_sha` when the input leaves them out, so the worker writes them only when they changed. With `"skills_run": []` it copies `checked`, `unchecked`, and `before_release` too, so the report of a base-branch merge keeps the spec. When the previous artifact lacks such a field or holds one that today's checks refuse, it exits `1` and says which keys to write.

`review_mode` and `previous_sha` are optional fields on `schema_version: 1` artifacts. When both are omitted from `write-artifact` input and CLI flags, both keys are omitted from the saved JSON to stay compatible with `crazy-diamond`.

### Noise prevention

`normalize_artifact` enforces three mechanical rules before writing:

1. **Demotion:** any finding with `severity: "blocking"` whose `failure_path` is missing, `null`, empty, or whitespace-only is automatically demoted to `"suggestion"`.
2. **Verdict recomputation:** `verdict` is always recomputed from the final findings: `"fail"` if at least one finding remains `"blocking"`, otherwise `"pass"`.
3. **Review metadata validation:** `review_mode: "full"` requires `previous_sha` to be absent or `null`; `review_mode: "incremental"` requires a valid `previous_sha` different from `target_sha`. `skills_run: []` is allowed only when `review_mode` is `"incremental"` and `findings` is empty.

Writes use a temp file in `artifacts_dir` with `flush()`, `os.fsync()`, `os.replace()`, and directory fsync. If the file for `(repo, pr_number, target_sha)` already exists, writing fails with exit code `3`.

## Commands

### `pstack` skill availability precheck

When the Coding Agent is known (`claude`, `antigravity`, or `codex`), `precheck.py` verifies before querying PRs that every skill enabled under `checks` exists in that agent's environment:

| Agent | Paths checked (under `--skills-home`, `MOODY_BLUES_SKILLS_HOME`, or `HOME`) |
|---|---|
| `claude` | `.claude/plugins/**/pstack*/skills/<skill>/SKILL.md`, `.claude/skills/<skill>/SKILL.md` |
| `antigravity` | `.gemini/config/plugins/pstack/skills/<skill>/SKILL.md`, `.gemini/skills/<skill>/SKILL.md` |
| `codex` | `.codex/skills/<skill>/SKILL.md`, `.agents/skills/<skill>/SKILL.md` |

If any enabled skill is missing:

- `precheck.py` does not select PRs for workers, records `state/moody-blues/missing_skills.json`, writes `pending.json` with `"prs": []` and `"missing_skills": {"agent": ..., "skills": [...], "searched": [...]}`, and exits `0`.
- The agent puts a Needs you item on `state/moody-blues/missing_skills.json` asking to install the missing `pstack` skill (`pstack-claude` / `open-pstack`) and rerun, then runs `state.py ack-missing-skills`.
- While the same `(agent, skills)` pair remains marked `reported: true`, `precheck.py` exits `1` so it does not trigger duplicate wakeups. Once the skills are installed, `missing_skills.json` is cleared automatically and normal PR checks resume.

When no `bot.json` exists and `--agent` is omitted, or for an agent outside those three IDs, the skill precheck is skipped.

### `precheck.py`

```bash
cd ~/.orca/bots/<bot>
python3 scripts/moody-blues/precheck.py --home . [--agent ID] [--skills-home DIR] [--dry-run]
```

#### First-run automatic baseline

When `state/moody-blues/seen.json` does not exist, the first run records the current `head_sha` of at most the 20 most recently updated open PRs (including excluded PRs, non-green CI, and PRs that do not match `path_globs`) into `seen.json` with an ISO8601 UTC `baseline_at` timestamp, prints `baseline: recorded <N> PRs; only new PRs or new commits from now on wake the agent`, and exits `1` without waking the agent.

- The `pstack` skill availability check runs before baseline recording. If a required skill is missing, `missing_skills` is reported and `seen.json` is not written until the skill is installed.
- `--dry-run` skips writing or removing state files (`seen.json`, `pending.json`, `missing_skills.json`, `outlook_unreadable.json`, and `stop.json`).
- On subsequent runs, PRs whose `head_sha` matches `seen.json` are skipped even if `exclude`, `require_ci_green`, or `path_globs` changes. New PRs and existing PRs whose `head_sha` moved are evaluated normally.
- Entries whose `head_sha` moved are pruned from `seen.json`, and closed PRs are pruned when the search returns all open PRs (`issueCount <= 20`). `seen.json` and `baseline_at` are always kept so subsequent runs never re-baseline.
- Like `crazy-diamond`, the single GraphQL call reads at most the 20 most recently updated open PRs (`MAX_PRS = 20`) during both the initial baseline and subsequent runs.

| Exit code | Meaning |
|---|---|
| 0 | Found PRs to verify and a free slot, or has to tell you about a missing skill or an unreadable `outlook.json`, and wrote `state/moody-blues/pending.json` (with `--dry-run`, it would be written) |
| 1 | Nothing to do, no free slot, busy (`pending.json` is younger than 15 minutes), or baseline recorded |
| 2 | Usage error |
| 10 | Config error, invalid `seen.json`, or repository not found / inaccessible |
| 11 | `gh` is not logged in |
| 12 | `gh` missing, failed, or returned a GitHub API error |

When `precheck.py` exits `10` or above, the reason is recorded in `state/moody-blues/stop.json`. `automation-precheck.sh` wakes the agent once for each new stop until `state.py ack-stop` marks it reported.

### `state.py`

```bash
cd ~/.orca/bots/<bot>
python3 scripts/moody-blues/state.py --home . next
python3 scripts/moody-blues/state.py --home . started <OWNER/REPO#N> --run <run> --dispatch <id> [--item <N>]
python3 scripts/moody-blues/state.py --home . done <OWNER/REPO#N> --run <run>
python3 scripts/moody-blues/state.py --home . ack-stop
python3 scripts/moody-blues/state.py --home . unreported-stop
python3 scripts/moody-blues/state.py --home . ack-missing-skills
python3 scripts/moody-blues/state.py --home . ack-outlook-unreadable
python3 scripts/moody-blues/state.py --home . show
python3 scripts/moody-blues/state.py --home . write-artifact [--run R] [--input-file PATH] [--review-mode MODE] [--previous-sha SHA]
python3 scripts/moody-blues/state.py --home . list-artifacts [--repo OWNER/REPO] [--pr NUMBER]
python3 scripts/moody-blues/state.py --home . earlier-findings <OWNER/REPO> <PR_NUMBER>
python3 scripts/moody-blues/state.py --home . show-artifact <OWNER/REPO> <PR_NUMBER> <SHA>
```

`next` marks the first PR of `pending.json` running in `workers.json` and prints what its worker needs, or exits `1` when no PR is left or no slot is free. When `pending.json` has `outlook_unreadable`, it prints only that, until `ack-outlook-unreadable` marks it reported. `started` records the worker's dispatch, and `done` deletes the record. Both exit `1` and change nothing when `<run>` is no longer the PR's worker.

`write-artifact` reads JSON from `--input-file` or stdin, normalizes and writes it atomically, and prints the final artifact JSON. It exits `0` on success, `3` if the artifact already exists, `1` on validation/path/IO error, and `2` on usage error.

When `publish_pr_artifact: true`, `write-artifact` saves the local JSON first and then calls `orca/lib/pr_artifact.py` to `PUT /repos/{owner}/{repo}/pulls/{pr_number}/artifacts/verification-report` via `gh api` with the report below. Publishing never deletes or rolls back the local artifact. On success the output JSON adds `"pr_artifact_published": true`. On failure it warns on stderr, keeps the local JSON, adds `"pr_artifact_published": false` and `"pr_artifact_error"`, and still exits `0`. When `false`, `gh` is not called.

The report is in Japanese (`orca/lib/verification_text.py`). In order, it shows the result, the impact on production, what to check before the release, every way users of the product lose money by design, what the PR makes possible with one example, the findings, with the ones that block the merge first, every past finding by number [as it was found](#past-findings), and a table of this and every past verification. The first line counts the past findings, and warns when one that blocks the merge remains or was not checked. The money lines are the `spec.exceptions` rows with a `money_loss`, each as its `when` and its `money_loss`; they are no findings, so the verdict and the counts leave them out. A crazy-diamond that reads the artifacts publishes [its own report](../crazy-diamond/README.md#the-published-report) on the same commit. The place and the reproduction of each finding are folded. The report does not show the rest of `spec.exceptions` and `spec.decisions`, `checked`, or `unchecked`.

## Enable the Automation

```bash
orca automations edit <id> --enabled
```

The Automation runs with `--results-to none`, so the agent's final message reaches no one and every run ends with `NO_REPLY`. Updates are written only to each case's Orca item (looked up via `orca bot item list --link <link>`): a `fail` verdict sets the item to Needs you with a question and options, a `pass` verdict adds a comment and parks the item as Waiting (unless another question to you on the item, such as one from crazy-diamond, is still unanswered; it then stays Needs you), and a run with nothing to verify writes nothing.

## Tests

```bash
./orca/automations/moody-blues/tests/test-moody-blues.sh
```

Tests run against `tests/fake_gh.py` inside isolated temporary directories and never call GitHub.
