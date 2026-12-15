# agent-toolkit

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Tools for coding agents.

| Folder | What it holds | Start here |
|--------|---------------|------------|
| [`overlays/pstack-out-of-tree/`](./overlays/pstack-out-of-tree/) | A framework for running [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) against a team's repository without adding files to it | [Quick Start](./overlays/pstack-out-of-tree/README.md#quick-start) |
| [`orca/`](./orca/) | Automations that Orca bots run on a schedule or on an event, and the installer that registers them | [Install an automation](./orca/README.md#install-an-automation) |
| [`plugins/`](./plugins/) | Agent skills that work from any repository, such as `/mstack:capture` | [Install](./plugins/README.md#install) |
| [`vscode-extensions/orca-build/`](./vscode-extensions/orca-build/) | A VS Code extension that lists Orca's repositories and AI sessions in the sidebar | [Install](./vscode-extensions/orca-build/README.md#install-on-the-gaming-pcs-vs-code-server) |

Each installs separately, and none needs the others.

## Develop this repository

[`AGENTS.md`](./AGENTS.md) holds the rules. Before you open a pull request, run every check and test:

```bash
./dev/run-all.sh
```

It runs the checks in `dev/`, the tests that span the repository in `dev/test-*.sh`, and every component's tests in `<component>/tests/test-*.sh`, such as the framework's in `overlays/pstack-out-of-tree/tests/`. It does not build or test `vscode-extensions/orca-build/`, which has [npm commands of its own](./vscode-extensions/orca-build/README.md#development). `.github/workflows/orca-build.yml` runs on every pull request, runs them when that folder changes, and keeps the `.vsix` as an artifact.

`.github/workflows/check.yml` runs `./dev/run-all.sh --parallel` on Ubuntu and macOS. A push to `main` and the daily run at 03:00 JST run every entry point on both. A pull request runs `dev/check-repo.sh` and only the tests of the components it changes, as `dev/select-tests.sh` decides:

| A pull request that changes | Runs | macOS |
|---|---|---|
| `orca/automations/<bot>/` | that bot's tests and `orca/automations/tests/` | skipped |
| `orca/lib/` | its tests and every test under `orca/automations/` | skipped |
| anything else under `orca/` | every test under `orca/` | skipped |
| `overlays/pstack-out-of-tree/` | its tests | runs |
| `plugins/mstack/` | its tests and `dev/test-marketplace.sh` | runs |
| `vscode-extensions/orca-build/` | `dev/check-repo.sh` only | runs |
| any other file, such as `dev/`, `.github/`, or a file at the root | every entry point | runs |

A pull request whose every file is under `orca/` skips macOS, because the bots run only on Linux. The skipped `check-repo (macos-latest)` job then runs on an Ubuntu runner, runs nothing, and passes, so it never waits for a macOS runner.

`.github/workflows/auto-merge.yml` turns on GitHub's Auto-merge for two kinds of pull request and labels them `auto-merge`. GitHub then merges once the checks that the `main` ruleset (`.github/rulesets/main.json`) requires have passed. On any other pull request, and after a push that takes one out of these kinds, it turns Auto-merge off. It runs only in this repository and does nothing for wrappers.

- Dependabot's patch and minor updates to this repository's own actions and to the npm packages of `vscode-extensions/orca-build/`. Major updates are left for a person.
- The owner's ready pull requests to `main` that change at most 300 lines and only add or edit files that reach no one but the owner or only run here: files under `vscode-extensions/orca-build/`, `plugins/mstack/`, and `orca/`, test files under a component's `tests/` (the framework's `overlays/pstack-out-of-tree/tests/` included) and `dev/test-*.sh`, and a `README.md` or `README.ja.md` written for people. Dependency lists and lockfiles, dot folders such as `.github/` and `.claude-plugin/`, `AGENTS.md`, `CLAUDE.md`, the checks in `dev/` (`check-repo.sh`, `run-all.sh`, `japanese-allowlist.txt`, `lib/`), and the rest of `overlays/pstack-out-of-tree/` stay with a person. `auto_mergeable` in `.github/scripts/auto-merge-gate.sh` holds the list.

A pull request with the `no-auto-merge` label is never auto-merged. Adding the label to one that already has Auto-merge on turns it off, and removing the label decides again. Create the label once in the repository's labels page before you use it.

## Related projects

- [posaune0423/pstack-orca](https://github.com/posaune0423/pstack-orca): pstack skills and Orca bot templates, such as a bot designer and healthcheck automations, packaged for Orca. Read it to see how a finished bot is laid out before you write one under `orca/`.
