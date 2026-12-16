# Skills

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Skills for coding agents, grouped into plugins in this repository's plugin marketplace, `agent-toolkit`. Each folder here is one plugin, and its skills sit in `plugins/<plugin>/skills/<name>/`. The `mstack` plugin holds every skill for development. A skill for another purpose goes in a new plugin folder next to it.

| Plugin | Skill | What it does |
|--------|-------|--------------|
| `mstack` | [`capture`](./mstack/skills/capture/) | Turns a running app into a screen recording, a screenshot, or a before/after comparison. When you are working on a pull request, it checks the result and attaches it to the description without asking first. Say "do not attach" to keep the file on your machine. Its instructions and captions are in Japanese. |
| `mstack` | [`pr-summary`](./mstack/skills/pr-summary/) | Lists every open pull request you authored, grouped by what each one waits on, with stacks in order from the bottom and a one-line status under each. It reads the repository you are in, or each `--repo OWNER/NAME` you pass, and never writes to GitHub. Its output is in Japanese. |
| `mstack` | [`add-formal-verification-oracle`](./mstack/skills/add-formal-verification-oracle/) | Uses a TLA+ model that pstack's `/create-formal-verification-skill` wrote as the test oracle for the real code. It writes a test that runs the code in random scenarios, records each step in the model's words, and asks TLC whether the model can take the same steps. It also proves that broken copies of the code fail that test, sorts each difference into a bug in the code, a stale model, or a recording error, and turns the model's counterexamples into tests of the code. It never changes product code or the model. |
| `mstack` | [`openai-image`](./mstack/skills/openai-image/) | Makes images from a text description, or edits local images, through the OpenAI Images API, and saves them as PNG files. It never overwrites a file. |
| `mstack` | [`nano-banana`](./mstack/skills/nano-banana/) | Makes images from a text description, or edits local images, through the Nano Banana models in the Gemini API, and saves them as PNG files. It never overwrites a file. |

Every `mstack` skill runs only when you call it by name. The agent never starts one on its own.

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

Start a new session. Type `$` and the skill name, such as `$capture`, then choose its entry, which inserts `$mstack:capture`. The skills run only when you call them with `$`.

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

`add-formal-verification-oracle` needs a skill that `/create-formal-verification-skill` wrote with a TLA+ model, the command in it that runs TLC, and `java` (JDK 11 or later). The test it writes runs in the repository's own test command.

`openai-image` and `nano-banana` need Node.js 18.11 or later and an API key. `openai-image` reads the key from `OPENAI_API_KEY` or the file `~/.config/mstack/openai-api-key`, and `nano-banana` from `GEMINI_API_KEY` or `~/.config/mstack/gemini-api-key`. If you keep the key in a file, run `chmod 600` on it so that only you can read it. The API's vendor bills each run to the account that owns the key.

## Set up an app

Write how to start the app, sign in with a stand-in, and load test data in `.agents/capture.md` in the app's repository. Copy [`mstack/skills/capture/app-template.md`](./mstack/skills/capture/app-template.md).
