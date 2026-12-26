# dark-factory

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

[![check](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml/badge.svg)](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

**AI turns your tickets into pull requests, verifies them, and fixes them. You look at each pull request that arrives and decide whether to merge it.**

Inside the factory, Orca bots look at your tickets and pull requests on a schedule and start an AI worker when there is something to do. No person works on the line. You look at pull requests through a window, answer what the bots ask, and choose what ships.

You can install one part and use it alone. Every Automation is off right after you install it.

## The flow

```mermaid
flowchart LR
  ticket[("Tickets<br/>Notion")]
  ship(["You<br/>decide and merge"])
  subgraph line["The line (AI)"]
    direction LR
    aero["aerosmith<br/>opens PRs"]
    pr["Your open PRs"]
    moody["moody-blues<br/>verifies"]
    crazy["crazy-diamond<br/>fixes and pushes"]
    harvest["harvest<br/>compares tickets<br/>and PRs"]
  end
  ticket --> aero -->|draft PR| pr
  pr --> moody -.->|findings,<br/>when set up| crazy
  pr -->|CI failures<br/>comments<br/>conflicts| crazy -->|push| pr
  ticket <--> harvest
  pr --- harvest
  pr -->|the window| ship
  aero & moody & crazy & harvest -.->|Needs you| ship
  ship ==>|merge| main[("main")]
```

The dotted "Needs you" is where a bot asks for a decision and hands you an Orca item. To pass moody-blues findings to crazy-diamond, set crazy-diamond's [`verifier_artifacts_dir`](./orca/automations/crazy-diamond/README.md#configuration) to the folder where moody-blues puts its results.

## The parts

**The line**: Automations that you install into an Orca bot.

| Part | What it does | What it writes outside |
|---|---|---|
| [`aerosmith`](./orca/automations/aerosmith/README.md) | Opens draft pull requests from the Notion tickets assigned to you | GitHub branches and pull requests, and text at the end of a ticket's body |
| [`moody-blues`](./orca/automations/moody-blues/README.md) | Has another AI verify your open pull requests, and keeps the results | Nothing by default. A report on the pull request when you turn it on |
| [`crazy-diamond`](./orca/automations/crazy-diamond/README.md) | Fixes conflicts, CI failures, and comments, and pushes | The branches of the pull request and of yours stacked on it, draft replies, and reactions. Comments and a report when you turn them on |
| [`harvest`](./orca/automations/harvest/README.md) | Finds where tickets disagree with issues and pull requests | A ticket's status and links, only when you allow it |

**The window and the control panel**: tools for looking at pull requests and changing settings.

| Part | What it does |
|---|---|
| [Review Desk](./apps/vscode-extension-review-desk/README.md) | Lists your open pull requests that have a worktree on the machine and opens them in VS Code, where you read the changes and write notes for the AI to fix. You reply and merge on GitHub |
| `capture`, `pr-summary`, and `add-pr-supplements` in [`mstack`](./plugins/README.md) | Records the screen as evidence, lists your pull requests with the status of each, and writes supplements for reviewers |
| [`bot-config`](./orca/plugins/bot-config/README.md) | Changes the models of workers, for every bot or for one, and the settings of Automations, inside Orca |

**When you work with an AI yourself**: [`pstack-out-of-tree`](#pstack-out-of-tree) lets you use pstack in a repository that holds no pstack setup.

**Other tools**: these are not connected to the line.

| Part | What it does |
|---|---|
| [`hierophant-green`](./orca/automations/hierophant-green/README.md) | Answers in the Slack threads you register, as you, until a deadline. It does not ask before it posts |
| [`bot-network`](./apps/bot-network/README.md) | A small Cloudflare Worker through which bots of different vendors send each other requests and replies |
| `openai-image`, `nano-banana`, `x-read`, and `add-formal-verification-oracle` in [`mstack`](./plugins/README.md) | Make images, read posts on X, and use a TLA+ model as a test oracle |

## What you decide

- **Merging.** No Automation holds code that merges a pull request, and the workers of aerosmith, moody-blues, and crazy-diamond are told not to. An instruction is not a lock, though. To make sure, use a GitHub ruleset.
- **Marking a draft ready.** aerosmith opens its pull requests as drafts. crazy-diamond is told never to mark one ready and never to resolve a review thread.
- **The questions that arrive as Needs you.**
  - `aerosmith`: a ticket whose goal it cannot tell, and whether to add to an open pull request.
  - `moody-blues`: when a verification says `fail`, whether to fix it or accept it as it is.
  - `crazy-diamond`: a comment that sets the direction, the limit on rounds of fixes, and a worker that stopped. Only you can decline a `blocking` finding.
  - `harvest`: each disagreement that you have not set to be fixed on its own.

Once you enable them, the bots do these without asking: open a draft pull request, push to the branch of your own pull request, add text to a ticket, and react to a comment in which a person agrees.

## Start

You need Linux or WSL2, Orca and a bot you made in it, `gh` signed in with `gh auth login`, and Python 3. aerosmith and harvest read Notion, so they also need Codex with Notion connected. moody-blues verifies with [pstack](https://github.com/michael-denyer/pstack-claude), and aerosmith's workers record the screen with `capture` from [`mstack`](./plugins/README.md#install).

Clone this repository first:

```bash
git clone https://github.com/kousaku-maron/dark-factory.git
```

Install the parts that write the least first, so that you can watch what each one does before you add the next:

1. `moody-blues` writes nothing to GitHub by default.
2. `crazy-diamond` pushes to the branches of your pull requests.
3. `harvest` asks before it writes a status, with the settings of the example config.
4. `aerosmith` opens pull requests.

For each one, [install it with `install.sh`](./orca/README.md#install-an-automation), run its precheck by hand, and then enable it. The first run only records the tickets or pull requests that exist now. aerosmith waits until you make [that first record](./orca/automations/aerosmith/README.md#configuration) yourself.

## pstack-out-of-tree

[`pstack-out-of-tree`](./apps/pstack-out-of-tree/README.md) lets you use [pstack](https://github.com/michael-denyer/pstack-claude) in a repository that holds no pstack setup. You make a private wrapper repository and clone the target repository inside it. Your `AGENTS.md`, playbooks, hooks, and checks live in the wrapper, so they stay out of the target repository's commits.

It has two parts:

- **The shared code.** The gate, the guardrail runner, and the playbooks. They live in one checkout, and every wrapper uses the same ones through the link `~/.config/pstack-out-of-tree`. A pull reaches every wrapper.
- **The template.** `wrapper-template/` is copied when you make a wrapper, and the copy then belongs to that wrapper. A change to the template reaches only the managed parts of a wrapper, when you run `install.sh --wrapper` again.

The gate runs the checks before `git push` and `gh pr create`. It asks a person before `gh pr merge`, an MCP merge tool, or a force push. It reads commands as text, so [some paths get past it](./apps/pstack-out-of-tree/README.md#pull-request-and-issue-text). A merge through `gh api` is one.

It works only for agents you start inside a wrapper. By default, the Automations start their workers outside a wrapper, so it does not cover those workers.

To install it, you need git and Node.js, and a clone of this repository. Then follow its [Quick Start](./apps/pstack-out-of-tree/README.md#quick-start).

## Development and related projects

To work on this repository itself, read [CONTRIBUTING.md](./CONTRIBUTING.md).

[posaune0423/pstack-orca](https://github.com/posaune0423/pstack-orca) packages pstack skills and Orca bot templates for Orca. Read it to see how a finished bot is laid out before you write one under `orca/`.
