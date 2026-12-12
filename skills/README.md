# Skills

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Skills for coding agents, grouped into plugins in this repository's Claude Code marketplace, `agent-toolkit`. Each folder here is one plugin, and its skills sit in `skills/<plugin>/skills/<name>/`. The `mstack` plugin holds every skill for development. A skill for another purpose goes in a new plugin folder next to it.

| Plugin | Skill | What it does |
|--------|-------|--------------|
| `mstack` | [`capture`](./mstack/skills/capture/) | `/mstack:capture` turns a running app into a screen recording, a screenshot, or a before/after comparison. When you are working on a pull request, it checks the result and attaches it to the description without asking first. Say "do not attach" to keep the file on your machine. It runs only when you type it. Its instructions and captions are in Japanese. |
| `mstack` | [`pr-summary`](./mstack/skills/pr-summary/) | `/mstack:pr-summary` lists every open pull request you authored, grouped by what each one waits on, with stacks in order from the bottom and a one-line status under each. It reads the repository you are in, or each `--repo OWNER/NAME` you pass, and never writes to GitHub. It runs only when you type it. Its output is in Japanese. |

## Install

Replace `<owner>` with the GitHub account that holds this repository, then run:

```bash
claude plugin marketplace add <owner>/agent-toolkit --scope user
claude plugin install mstack@agent-toolkit --scope user
```

Start a new session and type `/mstack:capture` or `/mstack:pr-summary`.

Pick the scope by who needs the skill, and give both commands the same one:

| `--scope` | Who gets it | Where it is written |
|-----------|-------------|---------------------|
| `user` | You, in every repository | `~/.claude/settings.json` |
| `project` | Everyone who works in this repository | `.claude/settings.json`, which you commit |
| `local` | You, in this repository only | `.claude/settings.local.json` |

For `project` and `local`, run the commands from the root of that repository. With `project`, each person runs the same two commands once in each clone.

While this repository is private, you need a GitHub login that can read it: run `gh auth login`, then `gh auth setup-git`.

`/mstack:capture` needs Node.js 18 or later, and Google Chrome or Playwright's Chromium. On the first run it prints the command that installs Playwright under `~/.cache/agent-toolkit/capture`. Attaching a video needs `gh` 2.99.0 or later.

`/mstack:pr-summary` needs Node.js 18.11 or later and `gh`, signed in with `gh auth login` to an account that can read the repositories.

For another agent, copy the skill's folder, such as `mstack/skills/capture/`, into the folder that agent reads skills from. The setting that keeps the agent from starting it by itself works in Claude Code.

### Move from the `capture` plugin

The skill used to ship as its own `capture` plugin. With the scope you installed it with, remove it and fetch the new marketplace, then run the install command above:

```bash
claude plugin uninstall capture@agent-toolkit --scope user
claude plugin marketplace update agent-toolkit
```

## Update

Every commit to this repository is a new version. Fetch it with the same scope you installed with, then start a new session:

```bash
claude plugin marketplace update agent-toolkit
claude plugin update mstack@agent-toolkit --scope user
```

Automatic updates start off. To turn them on, open `/plugin`, select **Marketplaces**, then `agent-toolkit`, and enable auto-update.

## Uninstall

Use the same scope you installed with. With `project`, this removes the skill from `.claude/settings.json`, so committing that file removes it for everyone.

```bash
claude plugin uninstall mstack@agent-toolkit --scope user
claude plugin marketplace remove agent-toolkit --scope user
rm -rf ~/.cache/agent-toolkit/capture
```

## Set up an app

Write how to start the app, sign in with a stand-in, and load test data in `.agents/capture.md` in the app's repository. Copy [`mstack/skills/capture/app-template.md`](./mstack/skills/capture/app-template.md).
