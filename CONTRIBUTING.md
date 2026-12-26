# Contributing

> **English (`CONTRIBUTING.md`)** | [日本語 (`CONTRIBUTING.ja.md`)](./CONTRIBUTING.ja.md)

## Run the checks

[`AGENTS.md`](./AGENTS.md) holds the rules. Before you open a pull request, run the checks and tests your branch needs:

```bash
./dev/run-all.sh --changed
```

It reads what your branch changes since it left `origin/main`, with uncommitted and untracked files, prints the tests it picks and why, and runs them. The choice is the one CI makes for a pull request ([CI](./dev/ci.md#tests-in-a-pull-request)). It does not fetch, so run `git fetch origin main` first when your `origin/main` is old. When it finds no commit shared with `origin/main`, it runs everything.

To run every check and test:

```bash
./dev/run-all.sh
```

This runs the checks in `dev/`, the tests that span the repository in `dev/test-*.sh`, and every component's tests in `<component>/tests/test-*.sh`, such as the framework's in `apps/pstack-out-of-tree/tests/`. The relay's test, `apps/bot-network/tests/test-bot-network.sh`, needs Node.js 22.19 or later and installs its npm packages on the first run. `run-all.sh` does not build or test `apps/vscode-extension-review-desk/`, which has [npm commands of its own](./apps/vscode-extension-review-desk/README.md#development). `.github/workflows/review-desk.yml` runs on every pull request, runs them when that folder changes, and keeps the `.vsix` as an artifact.

## What may read what in `orca/`

An Automation reads its own folder and `orca/lib/`. `orca/lib/` reads no Automation other than its `settings.py`, and no Automation reads the code of another (rule 15 in [`AGENTS.md`](./AGENTS.md)). This way you can change or delete one bot without reading the others, and an error in one bot does not break the rest.

Two Automations can still work together through a state file whose path the config names, as moody-blues reads crazy-diamond's `outlook.json` through `crazy_diamond_outlook`. Tests are free to read any part, because they do not ship to a bot; put a test of two Automations in `orca/automations/tests/`.

The settings of an Automation, with their types, defaults, checks, and the Japanese text Bot Config shows, are in its own `settings.py` (rule 16). `orca/lib/automation_settings.py` lists `automations/*/settings.py` and loads what it finds, so a new Automation appears in Bot Config without a change to `orca/lib/` or `orca/plugins/`. The check allows this one listing and no other path into an Automation: it names no Automation, so the shared code treats them all alike, and `settings.py` is the file an Automation writes to be read. A default or a list of choices stays in the Automation's scripts, and `settings.py` imports it. Where it cannot, `orca/automations/tests/test_bot_config_forms.py` fails when the two differ.

The top of `dev/lib/check-automation-deps.pl` says what the check finds and what it misses.

## After you open a pull request

CI runs only the tests your change needs on a pull request, and every test on `main`. When a test fails on `main`, it opens the issue "Tests fail on main".

GitHub merges the owner's pull request on its own once the required checks pass, unless it is a draft or touches a held file. To merge one yourself, add the `no-auto-merge` label before you open it. A person merges a pull request that changes a held file.

[`dev/ci.md`](./dev/ci.md) holds the table of tests, the shards, and the conditions of Auto-merge.
