# dark-factory

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

[![check](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml/badge.svg)](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

**Run your personal coding-agent setup against your team's repository, and keep that setup out of the team's commits.**

## pstack-out-of-tree

[`apps/pstack-out-of-tree/`](./apps/pstack-out-of-tree/) runs [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) against a team's repository from a private wrapper repository of your own. The team's repository is a plain clone inside the wrapper, and git ignores it there.

- **Your setup lives in the wrapper.** The wrapper holds your `AGENTS.md`, the playbooks, the harness hooks, and your checks. Setting up a wrapper writes nothing into the team's clone.
- **A guardrail runner checks each change before it ships.** It fails when a commit or the working tree of the team's repository holds a wrapper or agent file, such as `.agents/`, `.claude/skills/`, or `todo.md`, and it runs the checks you add under `./guardrails/`.
- **A gate stops agent mistakes before they leave your machine.** In Claude Code and [the other harnesses it supports](./apps/pstack-out-of-tree/README.md#harnesses-other-than-claude-code), it runs the guardrail runner before `git push` and `gh pr create`, and stops `gh pr merge`, MCP merge tools, and force pushes until you approve them. When the team's repository turns Claude's attribution off, it denies commits and pull request descriptions that carry it. It does not run the runner before `gh pr new`, or stop a merge through `gh api`. The gate reads commands as text, so [other paths get past it too](./apps/pstack-out-of-tree/README.md#pull-request-and-issue-text).

### Quick Start

You need git, Node.js, and Claude Code. On macOS, Linux, or WSL2:

1. Install pstack-claude. For other harnesses, follow [its install commands](./apps/pstack-out-of-tree/README.md#harnesses-other-than-claude-code).

   ```bash
   claude plugin marketplace add michael-denyer/pstack-claude
   claude plugin install pstack@pstack-claude
   ```

2. Clone this repository and install the overlay. The script links `~/.config/pstack-out-of-tree` to the overlay and checks its playbooks against pstack's.

   ```bash
   git clone https://github.com/kousaku-maron/dark-factory.git
   cd dark-factory
   ./apps/pstack-out-of-tree/scripts/install.sh
   ```

3. Create a wrapper around the team's repository and start your agent from the wrapper.

   ```bash
   ./apps/pstack-out-of-tree/scripts/init-wrapper.sh ~/work/wrap-my-app my-app --clone git@github.com:<org>/my-app.git
   cd ~/work/wrap-my-app
   claude
   ```

Next, write your team's conventions under `## Project Notes` in the wrapper's `AGENTS.md`. The [pstack-out-of-tree README](./apps/pstack-out-of-tree/README.md) covers the other harnesses, wrapper checks, and upgrades.

## Also in this repo

Each part installs on its own, and none needs the others.

| Folder | What it holds | Start here |
|--------|---------------|------------|
| [`orca/`](./orca/) | Automations that Orca bots run on a schedule or on an event, and the installer that registers them | [Install an automation](./orca/README.md#install-an-automation) |
| [`plugins/mstack/`](./plugins/) | Agent skills that work from any repository, such as `/mstack:capture` | [Install](./plugins/README.md#install) |
| [`apps/vscode-extension-review-desk/`](./apps/vscode-extension-review-desk/) | A VS Code extension that lists your open PRs in the sidebar and opens the worktree of each | [Install](./apps/vscode-extension-review-desk/README.md#install-on-the-gaming-pcs-vs-code-server) |
| [`apps/bot-network/`](./apps/bot-network/) | A small Cloudflare Worker through which bots of different vendors send each other requests and replies | [Set it up](./apps/bot-network/README.md#set-it-up) |

## Who this is for

- You use pstack, or another set of agent playbooks and skills, and want it on a team's repository that does not use them.
- Your team has not agreed to commit agent files such as `AGENTS.md`, `.claude/`, or playbooks, and you do not want to ask yet.
- You want a check before each push that keeps your agent's files and attribution out of the team's history.

To work on this repository itself, read [CONTRIBUTING.md](./CONTRIBUTING.md).

## Related projects

- [posaune0423/pstack-orca](https://github.com/posaune0423/pstack-orca): pstack skills and Orca bot templates, such as a bot designer and healthcheck automations, packaged for Orca. Read it to see how a finished bot is laid out before you write one under `orca/`.
