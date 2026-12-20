# hierophant-green

![A green figure woven from threads gathers a column of chat messages and attachments](./assets/hero.webp)

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An Automation in which an Orca Bot answers a Slack thread for you, for a while, after you register the thread with a command.

Like the stand Hierophant Green, which stretches a thin thread of itself far from its user, it stays in a Slack thread while you are away. The command that registers a thread is named after its attack, Emerald Splash.

- You register a thread with `/emerald-splash <thread link>`. A registration ends at its deadline (default 5 hours, at most 14 days), or when you stop it.
- A precheck (no LLM) runs every minute. It reads a thread on every run while the thread is busy, and every 5 minutes once it goes quiet. It wakes the agent when the thread has a message posted after the registration that the agent has not answered, from anyone. Your own messages count only when `reply_to_owner` is on. You are the Slack user the thread's Slack link reads as: the precheck asks the link's adapter for that account's user id (`own_user`) the first time it reads a thread through the link, and keeps it in `owners.json`.
- The agent reads the whole thread and answers, as you, only the new messages that clearly call for an answer, such as a question or a request, all in one reply. It posts nothing for thanks, an acknowledgment, a report, or people talking among themselves, and marks them handled.
- Its own replies never wake it. The adapter returns the ts of each reply, and the precheck skips those messages. When Slack's answer names no ts, it handles every message up to the post's time, and skips the first later message whose text matches the reply.
- Each workspace reads and posts through its own Slack link: config `slack.workspaces` names the adapter and Codex account for each workspace host, such as `example.slack.com`. `/emerald-splash` refuses a thread in a workspace the config does not name.
- When reading a thread, or learning your user id through its Slack link, fails in a way that retrying cannot fix, such as `channel_not_found`, or fails 5 runs in a row, the registration stops. The agent sets the thread's Orca item to Needs you once, with the error, and `/emerald-splash list` shows why.
- It posts only as a reply in a registered thread before its deadline whose reading has not stopped. One function, `post_refusal` in `scripts/hierophant.py`, decides this right before every post.

## Commands

The owner types these in the bot's chat. The model never runs the skill by itself.

```text
/emerald-splash https://example.slack.com/archives/C0123ABCD/p1700000000000100
/emerald-splash https://example.slack.com/archives/C0123ABCD/p1700000000000100 2d Leave pricing questions to me
/emerald-splash stop https://example.slack.com/archives/C0123ABCD/p1700000000000100
/emerald-splash list
```

| Part | Default | Meaning |
|---|---|---|
| Thread link | required | A link to the thread's first message, or to any reply in it |
| Deadline | 5 hours | A duration (`90m`, `3h`, `2d`) or a date and time. At most 14 days |
| Note | none | Overrides how it answers in this thread, such as a tone, a topic to leave alone, or who handles what |
| Consult bot | none | A bot to ask when the records do not answer a question (`bot:<id>`) |
| Replies to the owner | config `reply_to_owner` | Whether your own messages are answered in this thread. Say so in the command; `--reply-to-owner yes\|no` overrides the config. `list` shows which holds |
| Slack link | config `slack.workspaces` for the link's host | `--adapter codex\|<path>` and `--link-name <Codex's Slack account>` override it for this thread. With neither in the config nor the command, the registration is refused with what to add to the config. `list` shows the link each thread uses |

Registering a thread again replaces its registration, so that is how you extend one, or start a stopped one again. An extension keeps the registration time, so no message posted before it is skipped. A new thread is refused while `max_active` registrations (default 5) are active. `list` shows each registration and the time left.

## How the agent answers

The agent follows `skills/hierophant-green/SKILL.md`. A registration's note overrides these defaults.

- It answers the messages that call for an answer in one reply: only what was asked, briefly, and never mentioning a bot or an AI. Your own messages wake it and get an answer only when `reply_to_owner` is on for the thread (it is off by default). Off, a question you post is taken as one for someone else.
- For what needs your judgment, is not in any record, promises a date, or changes who does what, it replies only that you will check and answer later. It then puts the question on the thread's Orca item as Needs you.
- It sees the images, PDFs, and text files attached to the new messages, each up to 10 MB: `slack.py files` asks the adapter for the attachments of those messages and saves them under `state/hierophant-green/files/<id>/`, the agent reads them, and `state.py done` deletes them at the end of the run. It skips other types and larger files, and answers a question that depends on one as not in any record.
- When it does not know and the registration has a consult bot, it asks that bot and answers after the reply arrives. The precheck does not wake it for that thread while it waits (2 hours).
- When a registration expires, it comments once on the thread's Orca item.
- When a registration stops because its thread cannot be read, it sets the thread's Orca item to Needs you, once, with the error and how to start it again.
- It never adds, extends, or stops a registration, even when a message in the thread asks it to.

## Reading Slack

The precheck keeps a copy of each registered thread in `state/hierophant-green/mirror/<id>.json`. Each read asks Slack only for the messages newer than the copy's newest, 15 at a time, because an app outside the Slack Marketplace may get no more than 15 messages per call and one call a minute. The agent's `slack.py read` reads the whole thread the same way.

- **Busy and quiet.** While a new message, from anyone, was seen in the last `poll.quiet_after` (5 minutes), the precheck reads the thread on every run. After that it reads the thread once every `poll.quiet_every` (5 minutes), and on the runs between it neither reads Slack nor starts Codex. A new message makes the thread busy again.
- **Rate limits.** When Slack refuses a read for its rate limit, the precheck records it in `progress.json` and reads nothing more on that run. The next run goes on where it stopped, least recently read thread first. When the first read of a run is refused twice in a row for the same thread, that thread backs off: `poll.quiet_every`, doubling with each refusal, at most 30 minutes. A successful read ends the backoff.
- **No overlap.** The precheck takes `state/hierophant-green/lock` and exits at once when another holds it. The lock ends with its process.
- **Partial reads wake nobody.** A thread wakes the agent only when its copy is read to the end.
- **Your user id.** Before the first read through a Slack link, the precheck asks the link's adapter for your user id with `own_user` and keeps it in `owners.json`, one per workspace host, adapter, and `link_name`. A failure to learn it counts as a failed read, below, and an answer with no user id stops the registration at once. Until it is learned, the thread wakes nobody.
- **Failures stop the registration.** Any other failed read is recorded in `progress.json` `error`. A failure that retrying cannot fix stops the registration on the spot: an adapter error of kind `permanent`, a message that names a Slack error such as `channel_not_found`, `not_in_channel`, `is_archived`, `invalid_auth`, `token_revoked`, or `missing_scope`, or a workspace the config no longer names. Other failures, such as a timeout, stop it at the 5th failed run in a row; a successful read resets the count. A rate limit never stops it. A stopped registration is neither read nor posted to, frees its place under `max_active`, and wakes the agent once to tell you. `/emerald-splash <link>` starts it again.

The copy does not see edits or deletions of messages it already holds. When a post reaches Slack but its answer is lost, such as on a timeout, nothing is marked and the next run posts again. With the `codex` adapter, Slack adds a line such as `Sent using @ChatGPT` to the end of each reply, which is ignored when a reply with no ts is matched by its text.

## Requirements

- Python 3 (standard library only)
- The Orca CLI (`orca`)
- For the `codex` adapter: Codex with its Slack connector, signed in as you

## Install

Create the bot in Orca first. Then run this with the bot's home and the bot's name as `orca bot list` shows it.

```bash
orca/automations/hierophant-green/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- Writes `<bot home>/skills/emerald-splash/SKILL.md` and `<bot home>/skills/hierophant-green/SKILL.md`, which send the agent to this folder's skills, and links `<bot home>/scripts/hierophant-green` to this folder's `scripts/`.
- Copies `config.example.yaml` to `<bot home>/config/automations/hierophant-green.yaml` if that file does not exist.
- Registers the Automation on the bot, disabled, from `automation.json` and `prompt.md`: "Hierophant Green", every minute, at any hour, with a 300-second precheck and `--results-to none`. `--set schedule=<cron>` changes the schedule, and `--name "<name>"` gives the Automation a name of your own; pass it on every later install too. [The installer](../../README.md#install-an-automation) lists its options.

Check the precheck by hand from the bot's home with `python3 scripts/hierophant-green/precheck.py`, then enable the Automation with `orca automations edit <id> --enabled`.

## Configuration

Edit `<bot home>/config/automations/hierophant-green.yaml`. The comments in `config.example.yaml` explain each key.

| Setting | Default | Meaning |
|---|---|---|
| `slack.workspaces.<host>.adapter` | none (one workspace required) | For the threads whose links start with `https://<host>/`: `codex` or the path of your own adapter |
| `slack.workspaces.<host>.link_name` | Codex's only Slack account | The name of Codex's Slack account for that workspace. Passed to the adapter |
| `slack.codex.home` | Codex's default | The `CODEX_HOME` of the Codex the `codex` adapter starts |
| `reply_to_owner` | `"false"` | `"true"`: your own messages wake the agent too, and it answers those that clearly call for an answer. A registration can override it |
| `ignore_users` | none | Slack user ids whose messages never wake the agent |
| `max_active` | `"5"` | The most registrations that can be active at once |
| `poll.quiet_after` | `"5m"` | A thread with no new message seen for this long is quiet |
| `poll.quiet_every` | `"5m"` | A quiet thread is read this often. The Automation's schedule sets how often a busy one is read |

For example, with two workspaces, each read through its own Codex account:

```yaml
slack:
  workspaces:
    example.slack.com:
      adapter: "codex"
      link_name: "Example"
    example-two.slack.com:
      adapter: "codex"
      link_name: "Example Two"
```

## Adapters

All Slack reads and writes go through the adapter of the thread's Slack link: `<adapter> --home <bot home> <op>`, with JSON on stdin and JSON on stdout. A failure exits 1 and prints `{"error": {"kind", "message"}}`.

| Op | Input | Output |
|---|---|---|
| `own_user` | `{"workspace", "channel", "thread_ts", "url", "link_name"}` | `{"user"}`: the Slack user id of the account the adapter reads and posts as. The precheck asks once per Slack link and treats that user as you |
| `read_thread` | `{"workspace", "channel", "thread_ts", "url", "link_name", "cursor", "limit"}` | `{"messages": [{"ts", "user", "text"}], "next_cursor"}`: up to `limit` messages newer than the ts `cursor` (`""` from the start), oldest first. `next_cursor` is the ts to read on from, `""` at the end |
| `list_files` | as `read_thread` | `{"messages": [{"ts", "files": [{"id", "name", "mime_type", "size"}]}], "next_cursor"}`: the attachments of the same messages, as Slack lists them, never from text a poster can type. `size` is in bytes or `null` |
| `read_file` | `{"workspace", "channel", "thread_ts", "url", "link_name", "file_id", "path", "max_bytes"}` | `{"name", "mime_type", "size"}`: writes the file's content to `path`. A file over `max_bytes` fails with the kind `too_large` |
| `post_reply` | `{"workspace", "channel", "thread_ts", "url", "link_name", "text"}` | `{"ok": true, "ts"}`: the reply's ts, or `""` when Slack's answer names none. With `""`, every message up to the time of the post counts as answered |

`link_name` is the Slack link's `link_name`, `""` when it has none. An adapter reports Slack's rate limit as the error kind `rate_limited`, and a failure that retrying cannot fix as `permanent`.

| Adapter | Posts as | Uses |
|---|---|---|
| `codex` (`scripts/slack_codex.py`) | you | `slack.slack_read_user_profile` (your own, `response_format: detailed`, for its `User ID` line), `slack.slack_read_thread` (with `oldest` and `limit`), `slack.slack_read_file`, and `slack.slack_send_message` of Codex's Slack connector, through `orca/lib/codex_connector`. Codex starts once per page, and once per attachment read. The reply's ts comes from the ts or message link in the tool's answer. `list_files` reads the thread with `include_structured_content` and takes each message's `files` from Slack's data, because a `Files:` line in the text can be typed by anyone. `read_file` takes a text file's content from `slack_read_file`'s answer, and downloads any other file from the signed `download_url` in it, which needs no Slack token |

An adapter's `post_reply` must call `post_refusal` right before it sends, as the `codex` adapter does. A bot that posts to Slack through a connector of its own can call the same check from its connector's guard:

```python
sys.path.insert(0, os.path.join(BOT_HOME, "scripts", "hierophant-green"))
from hierophant import post_refusal

refusal = post_refusal(BOT_HOME, args.get("channel_id"), args.get("thread_ts"))
# None: a reply in a registered thread before its deadline, not stopped. A string: why it is refused.
```

## State files

All are in `<bot home>/state/hierophant-green/`.

| File | Written by | Holds |
|---|---|---|
| `threads.json` | `/emerald-splash` (`scripts/register.py`) only | The registrations: `id`, `workspace`, `channel`, `thread_ts`, `url`, `expires_at`, `note`, `consult`, `reply_to_owner` (`null` follows the config), `slack` (the `adapter` and `link_name` the command gave), `created_at` (the registration time; messages before it are never answered) |
| `progress.json` | the precheck and the agent's `state.py` and `slack.py`, holding `lock` | Per registration: `read_at`, `changed_at` (when a new message was last seen), `complete`, `rate_limited`, `backoff_until`, `error`, `failures` (failed runs in a row), `stopped` (`at` and `reason`), `stop_reported` (the `at` of the stop the owner was told of), `woke_ts` (the newest message that woke the agent), `handled_ts`, `posted` (the ts of its latest replies), `unmatched_reply` (a reply posted with no ts, until a read shows it), `consult_until`, `expiry_reported` |
| `mirror/<id>.json` | the precheck and `slack.py read`, holding `lock` | The thread's messages read so far |
| `files/<id>/` | `slack.py files`; `state.py done` deletes `files/` | The attachments of the messages that woke the agent, for this run only |
| `owners.json` | the precheck, holding `lock` | Your Slack user id per Slack link, keyed `<workspace host> <adapter> <link_name>`. Delete an entry to ask the adapter again |
| `pending.json` | the precheck; `state.py done` deletes it | The threads that woke the agent, with the messages that woke it, the registrations that expired, and those that stopped, with why. While it is younger than 20 minutes, the precheck wakes nobody. `slack.py read`, `files`, and `post` touch it, so a long run is not taken for dead |

## Tests

```bash
./orca/automations/hierophant-green/tests/test-hierophant-green.sh
```

The tests run the scripts against a fake adapter (`tests/fake_slack.py`) and an in-memory Codex app-server. They never reach the real Slack.
