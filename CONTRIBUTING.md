# Contributing

> **English (`CONTRIBUTING.md`)** | [日本語 (`CONTRIBUTING.ja.md`)](./CONTRIBUTING.ja.md)

## Run the checks

[`AGENTS.md`](./AGENTS.md) holds the rules. Before you open a pull request, run the checks and tests your branch needs:

```bash
./dev/run-all.sh --changed
```

It reads what your branch changes since it left `origin/main`, with uncommitted and untracked files, prints the tests it picks and why, and runs them. The choice is the one CI makes for a pull request ([CI](#ci)). It does not fetch, so run `git fetch origin main` first when your `origin/main` is old. When it finds no commit shared with `origin/main`, it runs everything.

To run every check and test:

```bash
./dev/run-all.sh
```

This runs the checks in `dev/`, the tests that span the repository in `dev/test-*.sh`, and every component's tests in `<component>/tests/test-*.sh`, such as the framework's in `overlays/pstack-out-of-tree/tests/`. The relay's test, `services/bot-network/tests/test-bot-network.sh`, needs Node.js 22.19 or later and installs its npm packages on the first run. `run-all.sh` does not build or test `vscode-extensions/orca-build/`, which has [npm commands of its own](./vscode-extensions/orca-build/README.md#development). `.github/workflows/orca-build.yml` runs on every pull request, runs them when that folder changes, and keeps the `.vsix` as an artifact.

## CI

`.github/workflows/check.yml` runs the entry points split into shards: one job per shard runs `./dev/run-all.sh --shard <k>/<n>`. Each merge to `main` and the daily run at 03:00 JST run every entry point on Ubuntu and on macOS, except the tests under `orca/`, which run only on Ubuntu because the bots run only on Linux. A pull request never runs macOS. It runs `dev/check-repo.sh` and only the tests of the components it changes on Ubuntu, and for some changes the same tests, but those under `orca/` and `services/bot-network/`, in a `bash:3.2` container on Ubuntu (`.github/scripts/run-bash32.sh`), so the Bash 3.2 that macOS ships runs them. The relay's tests start workerd, which does not run in that container. `dev/select-tests.sh` decides:

| A pull request that changes | Runs | Bash 3.2 |
|---|---|---|
| `orca/automations/<bot>/` | that bot's tests, `orca/automations/tests/`, `orca/lib/tests/`, and the tests of what uses the bot | skipped |
| `orca/automations/tests/` | its tests, `orca/lib/tests/`, and the tests of the plugins, which count as using everything | skipped |
| a module or package in `orca/lib/` | `orca/lib/tests/` and the tests of what uses it | skipped |
| `orca/plugins/<plugin>/` | that plugin's tests and the tests of what uses it | skipped |
| `orca/README.md`, `orca/README.ja.md` | `dev/check-repo.sh` only | skipped |
| a deleted or renamed file in `orca/lib/`, a deleted bot or plugin, or anything else under `orca/` | every test under `orca/` | skipped |
| any deleted or renamed file under `orca/` | the tests above, `plugins/mstack/tests/test-add-formal-verification-oracle.sh`, and `dev/test-auto-merge.sh`, which check that the files they name exist | skipped |
| a project skill in `.agents/skills/` or `.claude/skills/` | the tests of the bot its name starts with, as `harvest-status-writes` does, and `plugins/mstack/tests/test-add-formal-verification-oracle.sh` | skipped |
| `overlays/pstack-out-of-tree/` | its tests | runs, except for Markdown |
| `plugins/mstack/` | its tests and `dev/test-marketplace.sh` | runs, except for Markdown |
| `plugins/README.md`, `plugins/README.ja.md`, `.claude-plugin/marketplace.json` | `dev/test-marketplace.sh` | skipped |
| `vscode-extensions/orca-build/` | `dev/check-repo.sh` only | skipped |
| `services/bot-network/` | its tests | skipped |
| `dev/japanese-allowlist.txt` | `dev/test-check-repo.sh` | skipped |
| any other Markdown file, `.agents/capture/` | `dev/check-repo.sh` only | skipped |
| any other file, such as `dev/`, `.github/`, or a file at the root | every entry point | runs |

`dev/lib/orca-users.awk` finds what uses a bot, a plugin, or a module in `orca/lib/`. A file uses it when the file has its name as a whole word, in code, a path, or a shell call. Users of users count too. Markdown, images, and comment lines do not count. A file that builds a module name at run time, such as one with `importlib` or `f"{name}.py"`, counts as using everything. The search does not see:

- a name built at run time without one of the signs that `COMPUTED` in that file lists
- a file that lists a folder and reads what it finds
- a name that is only in Markdown
- a use through a symlink, or in a file whose name has a tab, a quote, or a backslash

A test missed that way runs on `main` after the merge, and in the daily run. To see the reason for each picked test, run `./dev/select-tests.sh --branch --why`.

The Bash 3.2 jobs also run when the pull request changes a shell script outside `orca/`, a `.sh` file or one with a bash or sh shebang, wherever it is. They check Bash 3.2, not the BSD tools of macOS: a difference only those tools show fails on `main`.

When a test job on `main` fails or does not finish, on Ubuntu or macOS, the `main-alert` job opens the issue "Tests fail on main" (`.github/scripts/main-alert.sh`), which names the jobs and links the run. It comments on the issue while they keep failing, and closes it when every job passes. A run of a commit that is no longer the head of `main` reports nothing.

A macOS shard that never got a runner did not fail: GitHub often has no macOS runner free. When that is all that is wrong with a run, `main-alert` neither opens nor closes the issue. It opens the issue only when every macOS shard last ran, passed or failed, more than 3 days ago, or when none of the newest 100 runs on `main` ran them all. The issue then says when they last ran and links that run. `main-alert` reads this from the jobs of the runs, where such a shard has the `runner_id` 0. Its own job fails when it cannot read them.

`dev/select-tests.sh` gives each kind of job one shard per budget of cost, up to 10 shards on Ubuntu, 2 on macOS, and 3 for Bash 3.2. All 10 Ubuntu jobs start at once, each asks `dev/select-tests.sh --ubuntu-shard <k>` for its own shard, and a job past the shards the pull request needs runs nothing; only the macOS and Bash 3.2 jobs wait for the Select tests job. A job installs shellcheck only when its shard runs `dev/check-repo.sh` or `dev/test-check-repo.sh`. `cost_of` in `dev/run-all.sh` holds what each entry point costs and how many parts it splits into: `dev/test-check-repo.sh`, `overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh`, `overlays/pstack-out-of-tree/tests/test-guardrail-runner.sh`, and the tests under `orca/` read `TEST_PART=<k>/<n>` and run only that part of their cases. `--shard` gives each part, costliest first, to the shard with the least cost so far. `check-repo (ubuntu-latest)`, the check the `main` ruleset requires, passes when every Ubuntu and Bash 3.2 shard passed. Nothing waits for macOS. Inside a job, the tests use every CPU: `dev/test-check-repo.sh` runs its cases at once, `dev/check-repo.sh` runs shellcheck four files at a time, and the tests under `orca/` run through `dev/lib/unittest_parallel.py`, one process per CPU.

## Auto-merge

`.github/workflows/auto-merge.yml` turns on GitHub's Auto-merge for two kinds of pull request and labels them `auto-merge`. GitHub then merges once the checks that the `main` ruleset (`.github/rulesets/main.json`) requires have passed. On any other pull request, and after a push that takes one out of these kinds, it turns Auto-merge off. It runs only in this repository and does nothing for wrappers.

- Dependabot's patch and minor updates to this repository's own actions and to the npm packages of `vscode-extensions/orca-build/`. Major updates, and every update that touches a file of the `deploy` group below, are left for a person.
- The owner's ready pull requests to `main`, at any size, that add, edit, rename, or remove no held file. `HELD` in `.github/scripts/auto-merge-gate.sh` lists the held files in four groups, and the gate's notice names each held file with its group:
  - `hook`: everything under `overlays/pstack-out-of-tree/` but its Markdown and `tests/`. `install.sh` links the framework into `~/.config` and wires its hooks into every wrapper, so a merged change runs for every agent on the machine.
  - `write`: the code and agent instructions that write to the team's Notion, GitHub, or Slack as the owner. These are the connector transport (`orca/lib/codex_connector/`, `orca/lib/notion_codex.py`), every bot skill (`orca/automations/*/skills/`), the Notion adapters of `aerosmith` and `harvest`, the files the `harvest-status-writes` and `crazy-diamond-dispatch` models check (`harvest`'s `precheck.py` and `ledger.py`, all of `crazy-diamond/scripts/`), and `hierophant-green`'s Slack post (`slack_codex.py`, `hierophant.py`).
  - `deploy`: everything under `services/bot-network/`, and `.github/workflows/deploy-bot-network.yml`. A merge to `main` deploys the relay to Cloudflare, so the merge is the owner's approval. An update of an action that this workflow uses changes the file too, so it waits as well.
  - `github`: everything under `.github/`: the gate itself, CI, and the ruleset.

A pull request with the `no-auto-merge` label is never auto-merged. Adding the label to one that already has Auto-merge on turns it off, and removing the label decides again. Create the label once in the repository's labels page before you use it.

Auto-merge merges with `GITHUB_TOKEN`, and GitHub starts no push workflow for that. So `.github/workflows/main-tests.yml` runs each time a workflow with a required check completes on a pull request, waits up to 3 minutes for the merge, and starts `check.yml` on `main` (`.github/scripts/start-main-tests.sh`). It starts nothing when Auto-merge did not merge the pull request or when the head of `main` has a run already, and it fails when it cannot start the run. The other workflows that run on a push to `main`, `security.yml`, `orca-build.yml`, and `deploy-bot-network.yml`, do not run after such a merge. For `deploy-bot-network.yml` that changes nothing, because Auto-merge never merges a file that starts it.
