# Skills

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Personal skills that work from any repository. They are separate from the `pstack-out-of-tree` framework: `scripts/install.sh` never installs them, and installing one adds no hook, rule, or playbook.

| Skill | What it does |
|-------|--------------|
| [`capture/`](./capture/) | `/capture` records a screen walkthrough, or a before/after comparison of a bug fix, and attaches it to the pull request after you approve it. It runs only when you type it. Its instructions and captions are in Japanese. |

## Install

Run this from the root of this checkout. It links the skill for Claude Code, so `git pull` updates it.

```bash
mkdir -p ~/.claude/skills
ln -sfn "$PWD/skills/capture" ~/.claude/skills/capture
```

`/capture` needs Node.js 18 or later, and Google Chrome or Playwright's Chromium. On the first run it prints the command that installs Playwright under `~/.cache/agent-toolkit/capture`. Attaching a video needs `gh` 2.99.0 or later.

## Uninstall

```bash
rm ~/.claude/skills/capture
rm -rf ~/.cache/agent-toolkit/capture
```

## Set up an app

How to start an app, sign in with a stand-in, and load test data belongs to that app's repository, or to its wrapper, in `.agents/capture.md`. Copy [`capture/app-template.md`](./capture/app-template.md).
