# bots

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Bot templates. A template is a bot made of parts: its persona (`SOUL.md`), a first memory (`MEMORY.md` and `memory/`), skills only it uses, and automations from [`../automations/`](../automations/) by name.

| Template | What it does | Needs |
|---|---|---|
| [`dr-eggbot`](./dr-eggbot/README.md) | Designs Orca bots with you, then offers to create them | pstack, and the automations `transcript-healthcheck` and `routine-healthcheck` |
| [`samwise`](./samwise/README.md) | Gardens a codebase: each weed it pulls becomes a rule | pstack |

Both are ported from posaune0423/pstack-orca under the MIT license, with Lauren Tan named as their creator. [NOTICE.md](./NOTICE.md) has the source commit, the license, the ported files, and every change.

## Install a template

1. Install the [pstack-claude](https://github.com/michael-denyer/pstack-claude) plugin for the agent the bot will run on. The templates use its skills and do not copy them.
2. Create the bot in Orca, in the app or from any bot's chat with `orca bot create --offer --name "<name>" --purpose "<purpose>"`. The template's `bot.json` has a `purpose` you can paste.
3. Run the installer with the bot's home, the template, and the bot's name as `orca bot list` shows it.

   ```bash
   orca/bots/install.sh ~/.orca/bots/<bot> dr-eggbot --bot "<bot name>" --set timezone=Asia/Tokyo
   ```

4. Put the template's persona in place. Orca writes a `SOUL.md` from the purpose you gave, and the installer never replaces it, so it prints a `cp` command that copies the template's `SOUL.md` over it. Compare the two and run it.
5. Enable each Automation it registered, with the command it printed: `orca automations edit <id> --enabled`.
6. Say hello to the bot. The template's `SOUL.md` tells it which skill to read first.

The installer does this, and gives the same result however many times it runs:

- It checks `bot.json` and every automation it names (no skill may come from two places), finds the bot, and resolves each automation's inputs. It stops before it changes anything when one fails.
- It copies `SOUL.md`, `MEMORY.md`, and each file under `memory/` into the home where that file does not exist. It never replaces one. When the home's `SOUL.md` is not the template's, it prints the `cp` command of step 4.
- It links each of the template's skills to `<bot home>/skills/<skill>`.
- It installs each automation as [`../README.md`](../README.md#install-an-automation) describes: links its skills and scripts, and registers its Automation, disabled, or reuses the bot's Automation of the same name. An input that several automations take, such as `timezone`, is given or asked once.

`--update` and `--dry-run` work as they do for one automation. Orca has no command to import a template from a folder; `orca bot create --template` takes only Orca's built-in templates.

## bot.json

```json
{
  "name": "dr-eggbot",
  "displayName": "dr eggbot",
  "purpose": "Designs high-quality Orca bots. ...",
  "requires": {"plugins": ["pstack"]},
  "gettingStarted": "design-orca-bot",
  "skills": ["design-orca-bot", "make-bot-ui"],
  "automations": ["transcript-healthcheck", "routine-healthcheck"],
  "source": {"repository": "https://github.com/posaune0423/pstack-orca", "commit": "<full SHA>",
             "path": "bots/dr-eggbot", "license": "MIT", "creator": "Lauren Tan"}
}
```

| Key | Required | Meaning |
|---|---|---|
| `name` | yes | The folder's name |
| `displayName` | yes | The bot's name to give it in Orca |
| `purpose` | yes | The one paragraph to pass to `orca bot create --offer --purpose` |
| `requires.plugins` | no | Plugins the bot's agent needs. The installer prints them; it does not install them |
| `gettingStarted` | yes | The skill the bot reads first. It must be one of the bot's skills or its automations' skills |
| `skills` | no | The folders in this template's `skills/`, each with a `SKILL.md`. It must list every folder there |
| `automations` | no | Folder names in `../automations/`. Their inputs are the inputs the installer asks for |
| `source` | no | Where a ported template came from: `repository`, `commit` (the full SHA), `path`, `license`, and `creator` |

Beside it, `SOUL.md` and `MEMORY.md` are required, and `memory/` is optional. `orca/lib/tests/test_install_bot.py` checks each template, and that its `SOUL.md` names every skill the bot gets.

## Tests

```bash
./orca/lib/tests/test-orca-lib.sh
```

They install each template into a `mktemp -d` home with `lib/tests/fake_orca.py` first on `PATH` as `orca`, never the real Orca CLI.
