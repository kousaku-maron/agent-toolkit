# Contributing

> **English (`CONTRIBUTING.md`)** | [日本語 (`CONTRIBUTING.ja.md`)](./CONTRIBUTING.ja.md)

## Run the checks

[`AGENTS.md`](./AGENTS.md) holds the rules. Before you open a pull request, run every check and test:

```bash
./dev/run-all.sh
```

It runs the checks in `dev/`, the tests that span the repository in `dev/test-*.sh`, and every component's tests in `<component>/tests/test-*.sh`, such as the framework's in `overlays/pstack-out-of-tree/tests/`. It does not build or test `vscode-extensions/orca-build/`, which has [npm commands of its own](./vscode-extensions/orca-build/README.md#development). `.github/workflows/orca-build.yml` runs on every pull request, runs them when that folder changes, and keeps the `.vsix` as an artifact.

## CI

`.github/workflows/check.yml` runs the entry points split into shards: one job per shard runs `./dev/run-all.sh --shard <k>/<n>`. A push to `main` and the daily run at 03:00 JST run every entry point on Ubuntu and on macOS, except the tests under `orca/`, which run only on Ubuntu because the bots run only on Linux. A pull request never runs macOS. It runs `dev/check-repo.sh` and only the tests of the components it changes on Ubuntu, and for some changes the same tests, but those under `orca/`, in a `bash:3.2` container on Ubuntu (`.github/scripts/run-bash32.sh`), so the Bash 3.2 that macOS ships runs them. `dev/select-tests.sh` decides:

| A pull request that changes | Runs | Bash 3.2 |
|---|---|---|
| `orca/automations/<bot>/` | that bot's tests and `orca/automations/tests/` | skipped |
| `orca/lib/` | its tests and every test under `orca/automations/` | skipped |
| anything else under `orca/` | every test under `orca/` | skipped |
| a project skill in `.agents/skills/` or `.claude/skills/` | the tests of the bot its name starts with, as `harvest-status-writes` does, and `plugins/mstack/tests/test-add-formal-verification-oracle.sh` | skipped |
| `overlays/pstack-out-of-tree/` | its tests | runs, except for Markdown |
| `plugins/mstack/` | its tests and `dev/test-marketplace.sh` | runs, except for Markdown |
| `plugins/README.md`, `plugins/README.ja.md`, `.claude-plugin/marketplace.json` | `dev/test-marketplace.sh` | skipped |
| `vscode-extensions/orca-build/` | `dev/check-repo.sh` only | skipped |
| `dev/japanese-allowlist.txt` | `dev/test-check-repo.sh` | skipped |
| any other Markdown file, `.agents/capture/` | `dev/check-repo.sh` only | skipped |
| any other file, such as `dev/`, `.github/`, or a file at the root | every entry point | runs |

The Bash 3.2 jobs also run when the pull request changes a shell script outside `orca/`, a `.sh` file or one with a bash or sh shebang, wherever it is. They check Bash 3.2, not the BSD tools of macOS: a difference only those tools show fails on `main`. When the macOS tests fail on `main`, the `macos-alert` job opens the issue "macOS tests fail on main" (`.github/scripts/macos-alert.sh`), comments on it while they keep failing, and closes it when they pass.

`dev/select-tests.sh` gives each kind of job one shard per budget of cost, up to 10 shards on Ubuntu, 2 on macOS, and 3 for Bash 3.2. All 10 Ubuntu jobs start at once, each asks `dev/select-tests.sh --ubuntu-shard <k>` for its own shard, and a job past the shards the pull request needs runs nothing; only the macOS and Bash 3.2 jobs wait for the Select tests job. A job installs shellcheck only when its shard runs `dev/check-repo.sh` or `dev/test-check-repo.sh`. `cost_of` in `dev/run-all.sh` holds what each entry point costs and how many parts it splits into: `dev/test-check-repo.sh`, `overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh`, `overlays/pstack-out-of-tree/tests/test-guardrail-runner.sh`, and the tests under `orca/` read `TEST_PART=<k>/<n>` and run only that part of their cases. `--shard` gives each part, costliest first, to the shard with the least cost so far. `check-repo (ubuntu-latest)`, the check the `main` ruleset requires, passes when every Ubuntu and Bash 3.2 shard passed. Nothing waits for macOS. Inside a job, the tests use every CPU: `dev/test-check-repo.sh` runs its cases at once, `dev/check-repo.sh` runs shellcheck four files at a time, and the tests under `orca/` run through `dev/lib/unittest_parallel.py`, one process per CPU.

## Auto-merge

`.github/workflows/auto-merge.yml` turns on GitHub's Auto-merge for two kinds of pull request and labels them `auto-merge`. GitHub then merges once the checks that the `main` ruleset (`.github/rulesets/main.json`) requires have passed. On any other pull request, and after a push that takes one out of these kinds, it turns Auto-merge off. It runs only in this repository and does nothing for wrappers.

- Dependabot's patch and minor updates to this repository's own actions and to the npm packages of `vscode-extensions/orca-build/`. Major updates are left for a person.
- The owner's ready pull requests to `main`, at any size, that add, edit, rename, or remove no held file. `HELD` in `.github/scripts/auto-merge-gate.sh` lists the held files in three groups, and the gate's notice names each held file with its group:
  - `hook`: everything under `overlays/pstack-out-of-tree/` but its Markdown and `tests/`. `install.sh` links the framework into `~/.config` and wires its hooks into every wrapper, so a merged change runs for every agent on the machine.
  - `write`: the code and agent instructions that write to the team's Notion, GitHub, or Slack as the owner. These are the connector transport (`orca/lib/codex_connector/`, `orca/lib/notion_codex.py`), every bot skill (`orca/automations/*/skills/`), the Notion adapters of `aerosmith` and `harvest`, the files the `harvest-status-writes` and `crazy-diamond-dispatch` models check (`harvest`'s `precheck.py` and `ledger.py`, all of `crazy-diamond/scripts/`), and `hierophant-green`'s Slack post (`slack_codex.py`, `hierophant.py`).
  - `github`: everything under `.github/`: the gate itself, CI, and the ruleset.

A pull request with the `no-auto-merge` label is never auto-merged. Adding the label to one that already has Auto-merge on turns it off, and removing the label decides again. Create the label once in the repository's labels page before you use it.
