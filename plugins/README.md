# Skills

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Skills for coding agents. The `mstack` plugin holds them all, and this repository's marketplace, `dark-factory`, lists it. They work from any repository.

| Skill | What it does |
|-------|--------------|
| [`capture`](./mstack/skills/capture/) | Turns a running app into a screen recording, a screenshot, or a before/after comparison. When you are working on a pull request, it attaches the result to the description without asking first. Say "do not attach" to keep the file on your machine. Its instructions and captions are in Japanese |
| [`pr-summary`](./mstack/skills/pr-summary/) | Lists the open pull requests you authored, grouped by what each one waits on, with a one-line status under each. It never writes to GitHub. Its output is in Japanese |
| [`add-pr-supplements`](./mstack/skills/add-pr-supplements/) | Writes, for reviewers, why each change was made and what was done, one comment per topic in the pull request's conversation. By default it only shows drafts, and it posts only when you set it to |
| [`add-formal-verification-oracle`](./mstack/skills/add-formal-verification-oracle/) | Uses a TLA+ model that pstack's `/create-formal-verification-skill` wrote as the oracle for a test of the real code. It never changes product code or the model |
| [`openai-image`](./mstack/skills/openai-image/) | Makes or edits images through the OpenAI Images API and saves them as PNG files. It never overwrites a file |
| [`nano-banana`](./mstack/skills/nano-banana/) | Makes or edits images through the Nano Banana models in the Gemini API and saves them as PNG files. It never overwrites a file |
| [`x-read`](./mstack/skills/x-read/) | Reads an X (formerly Twitter) post, the thread after it, and an X Article without a login, and returns Markdown. It reads through public mirror APIs and never writes to X |

Every skill but `x-read` runs only when you call it by name. The agent starts `x-read` by itself when you paste the URL of a post and it needs the post's content.

Each folder in this one is one plugin. Skills for development go in `mstack`, and skills for another purpose go in a new folder beside it. [`orca/plugins/`](../orca/plugins/) is something else: it holds plugins that add a panel to Orca.

## Install

Each agent installs `mstack` with its own plugin command. Open the section for your agent.

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude plugin marketplace add kousaku-maron/dark-factory --scope user
claude plugin install mstack@dark-factory --scope user
```

Start a new session and type `/mstack:` and the skill name, such as `/mstack:capture` or `/mstack:openai-image`.

Pick the scope by who needs the skill, and give both commands the same one:

| `--scope` | Who gets it | Where it is written |
|-----------|-------------|---------------------|
| `user` | You, in every repository | `~/.claude/settings.json` |
| `project` | Everyone who works in this repository | `.claude/settings.json`, which you commit |
| `local` | You, in this repository only | `.claude/settings.local.json` |

For `project` and `local`, run the commands from the root of that repository. With `project`, each person runs the same two commands once in each clone.

Every commit to this repository is a new version. To update, run these with the scope you installed with, then start a new session:

```bash
claude plugin marketplace update dark-factory
claude plugin update mstack@dark-factory --scope user
```

Automatic updates start off. To turn them on, open `/plugin`, select **Marketplaces**, then `dark-factory`, and enable auto-update.

To uninstall, use the same scope you installed with. With `project`, this removes the skill from `.claude/settings.json`, so committing that file removes it for everyone.

```bash
claude plugin uninstall mstack@dark-factory --scope user
claude plugin marketplace remove dark-factory --scope user
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex plugin marketplace add kousaku-maron/dark-factory
codex plugin add mstack@dark-factory
```

Start a new session. Type `$` and the skill name, such as `$capture`, then choose its entry, which inserts `$mstack:capture`. The skills run only when you call them with `$`, except `x-read`.

To update, run these, then start a new session:

```bash
codex plugin marketplace upgrade dark-factory
codex plugin add mstack@dark-factory
```

To uninstall:

```bash
codex plugin remove mstack@dark-factory
codex plugin marketplace remove dark-factory
```

</details>

<details>
<summary><strong>Antigravity</strong></summary>

```bash
git clone https://github.com/kousaku-maron/dark-factory.git ~/dark-factory
agy plugin install ~/dark-factory/plugins/mstack
```

Start a new session and type `/` and the skill name, such as `/capture` or `/openai-image`.

To update, run `git -C ~/dark-factory pull` and `agy plugin uninstall mstack`, then run the `agy plugin install` line again.

To uninstall, run `agy plugin uninstall mstack`.

</details>

<details>
<summary><strong>Grok Build</strong></summary>

```bash
git clone https://github.com/kousaku-maron/dark-factory.git ~/dark-factory
grok plugin install ~/dark-factory/plugins/mstack --trust
grok plugin enable mstack
```

Start a new session and type `/` and the skill name, such as `/capture` or `/openai-image`.

To update, quit Grok Build, run `git -C ~/dark-factory pull` and `grok plugin uninstall mstack --keep-data`, then run the last two install lines again. `grok plugin update` does not refresh a plugin installed from a folder.

To uninstall, run `grok plugin uninstall mstack`.

</details>

<details>
<summary><strong>OpenCode</strong></summary>

With OpenCode 2:

```bash
opencode plugin add 'github:kousaku-maron/dark-factory#main::path:plugins/mstack'
```

Start a new session and mention a skill in your message as `@mstack-` and its name, such as `@mstack-capture` or `@mstack-openai-image`.

OpenCode checks for a new version when it starts and every 24 hours. To update now, run `opencode plugin update 'github:kousaku-maron/dark-factory#main::path:plugins/mstack'`.

To uninstall, run `opencode plugin remove 'github:kousaku-maron/dark-factory#main::path:plugins/mstack'`.

</details>

Outside Claude Code, write what you want in the same message as the skill name, such as `$mstack:pr-summary --repo OWNER/NAME`.

## Requirements

`capture` needs Node.js 18 or later, and Google Chrome or Playwright's Chromium. On the first run it prints the command that installs Playwright under `~/.cache/mstack/capture`. It ships [Mediabunny](./mstack/skills/capture/vendor/mediabunny/SOURCE.md) (MPL-2.0), which packs the video into an mp4 file. Attaching a video needs `gh` 2.99.0 or later. When you uninstall `mstack`, also run `rm -rf ~/.cache/mstack/capture`.

`pr-summary` needs Node.js 18.11 or later and `gh`, signed in with `gh auth login` to an account that can read the repositories.

`add-pr-supplements` needs Node.js 18.11 or later and `gh`, signed in with `gh auth login` to an account that can read the repository, and that can comment on it if you turn posting on. It reads Orca items only when the `orca` command works.

`add-formal-verification-oracle` needs a skill that `/create-formal-verification-skill` wrote with a TLA+ model, the command in it that runs TLC, and `java` (JDK 11 or later). The test it writes runs in the repository's own test command.

`openai-image` and `nano-banana` need Node.js 18.11 or later and an API key. `openai-image` reads the key from `OPENAI_API_KEY` or the file `~/.config/mstack/openai-api-key`, and `nano-banana` from `GEMINI_API_KEY` or `~/.config/mstack/gemini-api-key`. If you keep the key in a file, run `chmod 600` on it so that only you can read it. The API's vendor bills each run to the account that owns the key.

`x-read` needs Node.js 18.3 or later and access to the public mirror APIs it reads through.

## Set up an app

Write how to start the app, sign in with a stand-in, and load test data in `.agents/capture.md` in the app's repository. Copy [`mstack/skills/capture/app-template.md`](./mstack/skills/capture/app-template.md).

## Set up PR supplements

`add-pr-supplements` reads a project's writing rules from `.agents/pr-supplements.md` at the root of the folder you start the agent in, or from the file you pass with `--config`. In a pstack-out-of-tree wrapper, put the file in the wrapper, since the agent starts at its root. Without the file, the skill shows drafts in the language of the pull request.

The frontmatter holds only `mode`: `draft` (the default) shows the drafts in the conversation and writes nothing to GitHub, and `post` posts them with `gh`. Write everything else in the body: the language, the tone, how to open, and the topics to avoid. An example for a made-up team:

```markdown
---
mode: draft
---

- Write in Japanese, in the polite desu/masu form.
- Open with why the change was made, then what was done.
- Soften claims: say what the change is meant to do, not that it fixes everything.
- Do not mention the internal deploy tool; the reviewers do not use it.
```

The skill also reads records on your machine: the sessions about the pull request from Claude Code (`~/.claude/projects/`) and Codex (`~/.codex/sessions/` and `~/.codex/archived_sessions/`), and the Orca items linked to it. It looks there for why a change was made, and never quotes them in a supplement. A change whose reason it cannot find gets no supplement, and it lists that change for you.

[`SKILL.md`](./mstack/skills/add-pr-supplements/SKILL.md) says what becomes a supplement and what it leaves out.
