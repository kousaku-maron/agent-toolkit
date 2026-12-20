# Skills

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Skills for coding agents, grouped into plugins in this repository's plugin marketplace, `agent-toolkit`. Each folder here is one plugin, and its skills sit in `plugins/<plugin>/skills/<name>/`. The `mstack` plugin holds every skill for development. A skill for another purpose goes in a new plugin folder next to it.

| Plugin | Skill | What it does |
|--------|-------|--------------|
| `mstack` | [`capture`](./mstack/skills/capture/) | Turns a running app into a screen recording, a screenshot, or a before/after comparison. When you are working on a pull request, it checks the result and attaches it to the description without asking first. Say "do not attach" to keep the file on your machine. Its instructions and captions are in Japanese. |
| `mstack` | [`pr-summary`](./mstack/skills/pr-summary/) | Lists every open pull request you authored, grouped by what each one waits on, with stacks in order from the bottom and a one-line status under each. It reads the repository you are in, or each `--repo OWNER/NAME` you pass, and never writes to GitHub. Its output is in Japanese. |
| `mstack` | [`add-pr-supplements`](./mstack/skills/add-pr-supplements/) | Writes supplement comments in a pull request's conversation, one per topic, so a reviewer sees why each change was made and what was done. It covers only the commits since its last supplement and skips what the pull request already explains. It reads the diff, the commits, the comments, and, when it finds them, Claude Code and Codex sessions on the branch and Orca items linked to the pull request. By default it only shows drafts; it posts only when the project's settings say so. |
| `mstack` | [`add-formal-verification-oracle`](./mstack/skills/add-formal-verification-oracle/) | Uses a TLA+ model that pstack's `/create-formal-verification-skill` wrote as the test oracle for the real code. It writes a test that runs the code in random scenarios, records each step in the model's words, and asks TLC whether the model can take the same steps. It also proves that broken copies of the code fail that test, sorts each difference into a bug in the code, a stale model, or a recording error, and turns the model's counterexamples into tests of the code. It never changes product code or the model. |
| `mstack` | [`openai-image`](./mstack/skills/openai-image/) | Makes images from a text description, or edits local images, through the OpenAI Images API, and saves them as PNG files. It never overwrites a file. |
| `mstack` | [`nano-banana`](./mstack/skills/nano-banana/) | Makes images from a text description, or edits local images, through the Nano Banana models in the Gemini API, and saves them as PNG files. It never overwrites a file. |
| `mstack` | [`x-read`](./mstack/skills/x-read/) | Reads an X (formerly Twitter) post, the same author's thread after it, and an X Article in full, without a login or an API key, and returns Markdown. It reads replies only when asked. It goes through public mirror APIs, the approach [x-post-reader](https://github.com/escape9th/x-post-reader) (MIT) uses, and never writes to X. |

Every `mstack` skill but `x-read` runs only when you call it by name, and the agent never starts one on its own. The agent starts `x-read` by itself when you paste the URL of a post and it needs the post's content. Its [`SKILL.md`](./mstack/skills/x-read/SKILL.md) lists when it does and does not.

## Install

Each agent installs `mstack` with its own plugin command. Open the section for your agent.

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude plugin marketplace add kousaku-maron/agent-toolkit --scope user
claude plugin install mstack@agent-toolkit --scope user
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
claude plugin marketplace update agent-toolkit
claude plugin update mstack@agent-toolkit --scope user
```

Automatic updates start off. To turn them on, open `/plugin`, select **Marketplaces**, then `agent-toolkit`, and enable auto-update.

To uninstall, use the same scope you installed with. With `project`, this removes the skill from `.claude/settings.json`, so committing that file removes it for everyone.

```bash
claude plugin uninstall mstack@agent-toolkit --scope user
claude plugin marketplace remove agent-toolkit --scope user
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex plugin marketplace add kousaku-maron/agent-toolkit
codex plugin add mstack@agent-toolkit
```

Start a new session. Type `$` and the skill name, such as `$capture`, then choose its entry, which inserts `$mstack:capture`. The skills run only when you call them with `$`, except `x-read`.

To update, run these, then start a new session:

```bash
codex plugin marketplace upgrade agent-toolkit
codex plugin add mstack@agent-toolkit
```

To uninstall:

```bash
codex plugin remove mstack@agent-toolkit
codex plugin marketplace remove agent-toolkit
```

</details>

<details>
<summary><strong>Antigravity</strong></summary>

```bash
git clone https://github.com/kousaku-maron/agent-toolkit.git ~/agent-toolkit
agy plugin install ~/agent-toolkit/plugins/mstack
```

Start a new session and type `/` and the skill name, such as `/capture` or `/openai-image`.

To update, run `git -C ~/agent-toolkit pull` and `agy plugin uninstall mstack`, then run the `agy plugin install` line again.

To uninstall, run `agy plugin uninstall mstack`.

</details>

<details>
<summary><strong>Grok Build</strong></summary>

```bash
git clone https://github.com/kousaku-maron/agent-toolkit.git ~/agent-toolkit
grok plugin install ~/agent-toolkit/plugins/mstack --trust
grok plugin enable mstack
```

Start a new session and type `/` and the skill name, such as `/capture` or `/openai-image`.

To update, quit Grok Build, run `git -C ~/agent-toolkit pull` and `grok plugin uninstall mstack --keep-data`, then run the last two install lines again. `grok plugin update` does not refresh a plugin installed from a folder.

To uninstall, run `grok plugin uninstall mstack`.

</details>

<details>
<summary><strong>OpenCode</strong></summary>

With OpenCode 2:

```bash
opencode plugin add 'github:kousaku-maron/agent-toolkit#main::path:plugins/mstack'
```

Start a new session and mention a skill in your message as `@mstack-` and its name, such as `@mstack-capture` or `@mstack-openai-image`.

OpenCode checks for a new version when it starts and every 24 hours. To update now, run `opencode plugin update 'github:kousaku-maron/agent-toolkit#main::path:plugins/mstack'`.

To uninstall, run `opencode plugin remove 'github:kousaku-maron/agent-toolkit#main::path:plugins/mstack'`.

</details>

Outside Claude Code, write what you want in the same message as the skill name, such as `$mstack:pr-summary --repo OWNER/NAME`.

## Requirements

`capture` needs Node.js 18 or later, and Google Chrome or Playwright's Chromium. On the first run it prints the command that installs Playwright under `~/.cache/agent-toolkit/capture`. It ships [Mediabunny](./mstack/skills/capture/vendor/mediabunny/SOURCE.md) (MPL-2.0), which packs the video into an mp4 file. Attaching a video needs `gh` 2.99.0 or later. When you uninstall `mstack`, also run `rm -rf ~/.cache/agent-toolkit/capture`.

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

The skill always works out the trigger before what was done, links the trigger, uses a trigger only if it came before the change, and says "previously" only about the base branch. It skips a topic that the pull request already explains where a reviewer reading the conversation from the top sees it. An explanation only in a folded `<details>` block of the body, a resolved or outdated line-comment thread, or a hidden comment does not count, unless the body of the settings file says otherwise. A comment in the code never counts as an explanation already given, though the skill reads it for the reason. Every fact in a supplement comes from a record or from the code at the head commit. When no record says why a change was made, the skill writes no supplement for it. It lists the change apart from the drafts, with what is unknown, and never posts that list.

### How the skill knows what it covered

The first line of each supplement is a permalink pinned to the head commit, and nothing else. The newest conversation comment by your `gh` account whose first line is such a link is the last supplement, and its commit is where the next run starts. If a rebase removed that commit, the next run covers the whole pull request again and skips what earlier supplements already explain. Nothing else marks a supplement.

### Agent sessions

The skill reads user and assistant messages from sessions where a user or assistant message names the pull request's URL (a URL only in tool output does not count), and from sessions in a checkout of its repository, or in a wrapper that holds one, that ran on its branch or name it:

- Claude Code: `~/.claude/projects/*/*.jsonl` (or under `CLAUDE_CONFIG_DIR`).
- Codex: `rollout-*.jsonl` under `~/.codex/sessions/` and `~/.codex/archived_sessions/` (or under `CODEX_HOME`). It skips compressed rollouts (`.zst`).

From each session it keeps the messages within 3 of one that names the pull request, its branch, or a changed file. From a session with no such message, it keeps only the user's messages. It leaves out each turn, from one user message to the next, that starts `add-pr-supplements`, runs `supplements.mjs`, or shows its output, since those turns are about supplements, not the change. Before it calls a change unexplained, the skill searches the whole session for the changed file, tool results included, with `supplements.mjs around`.

It does not read Grok Build, OpenCode, or Antigravity sessions, because their documentation does not describe how a message is stored.
