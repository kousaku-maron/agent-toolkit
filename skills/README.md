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

## Other agents

The skills use the Agent Skills format, so Codex, Antigravity, Grok Build, and OpenCode read them too. The cursor.com docs for Cursor's agent and CLI now lead to Grok Build. Clone this repository, then link each skill folder into the folder the agent reads:

```bash
git clone https://github.com/<owner>/agent-toolkit.git ~/agent-toolkit
mkdir -p ~/.agents/skills
for s in capture pr-summary; do
  ln -s ~/agent-toolkit/skills/mstack/skills/$s ~/.agents/skills/$s
done
```

Codex, Grok Build, and OpenCode all read `~/.agents/skills/`. For Antigravity, link into `~/.gemini/config/skills/` instead. To share a skill with everyone in one repository, copy its folder into that repository's `.agents/skills/` and commit it. If a linked skill does not show up, copy the folder instead. The Node.js and `gh` requirements above still apply.

| Agent | You, in every repository | One repository | Start a skill |
|-------|--------------------------|----------------|---------------|
| [Codex](https://learn.chatgpt.com/docs/build-skills) | `~/.agents/skills/` | `.agents/skills/` | `$capture` |
| [Antigravity](https://antigravity.google/docs/skills) | `~/.gemini/config/skills/` | `.agents/skills/` | `/capture` |
| [Grok Build](https://docs.grok.com/build/agents-window/skills) | `~/.agents/skills/` | `.agents/skills/` (desktop app), `.grok/skills/` (`grok` CLI) | `/capture` |
| [OpenCode](https://opencode.ai/docs/skills/) | `~/.agents/skills/` | `.agents/skills/` | `@capture` |

To update, run `git -C ~/agent-toolkit pull` and start a new session. If you copied the folders, copy them again.

These agents do not replace `$ARGUMENTS` in a skill, so write what you want in the same message as the skill name, such as `/pr-summary --repo OWNER/NAME`. Codex and Antigravity ignore `disable-model-invocation`, so the agent can start a skill by itself when your request matches its description. Grok Build and OpenCode respect it.

## Set up an app

Write how to start the app, sign in with a stand-in, and load test data in `.agents/capture.md` in the app's repository. Copy [`mstack/skills/capture/app-template.md`](./mstack/skills/capture/app-template.md).
