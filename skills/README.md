# Skills

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Skills for coding agents. Install one once, and you can use it in any repository.

| Skill | What it does |
|-------|--------------|
| [`capture/`](./capture/) | `/capture` turns a running app into a screen recording, a screenshot, or a before/after comparison. When you are working on a pull request, it checks the result and attaches it to the description without asking first. Say "do not attach" to keep the file on your machine. It runs only when you type it. Its instructions and captions are in Japanese. |

## Install

Run this from the root of this checkout. It links the skill into the Claude Code skills folder, so `git pull` updates it. For another agent, link it into the folder that agent reads skills from. The setting that keeps the agent from starting it by itself works in Claude Code.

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

Write how to start the app, sign in with a stand-in, and load test data in `.agents/capture.md` in the app's repository. Copy [`capture/app-template.md`](./capture/app-template.md).
