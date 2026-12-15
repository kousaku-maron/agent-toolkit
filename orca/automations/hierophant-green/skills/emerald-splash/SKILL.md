---
name: emerald-splash
description: Slack のスレッドを期限つきで自動応答に登録する・止める・一覧する。オーナーが /emerald-splash <スレッドのリンク> [期限] [メモ]、/emerald-splash stop <リンク>、/emerald-splash list と打ったときだけ使う。
disable-model-invocation: true
---

# /emerald-splash

The owner registers a Slack thread for hierophant-green to answer, stops one, or lists them. Run every command from the bot's home. Below, `S` is `scripts/hierophant-green`. Only this command adds, replaces, or stops a registration.

| The owner typed | Run |
|---|---|
| `/emerald-splash <link> [deadline] [note]` | `python3 S/register.py add '<link>' [--for <duration> \| --until <time>] [--note '<note>'] [--consult bot:<id>] [--reply-to-owner yes\|no] [--adapter codex\|orca\|<path>] [--link-name '<name>']` |
| `/emerald-splash stop <link>` | `python3 S/register.py stop '<link>'` |
| `/emerald-splash list` | `python3 S/register.py list` |

Read the owner's words after the link as:

- **deadline**: a duration (`90m`, `3h`, `2d`) becomes `--for`. A date or a time becomes `--until` in ISO 8601 with the owner's zone, such as `2026-12-16T18:00+09:00`. With none, leave both out: 5 hours. The most is 14 days; `add` refuses more.
- **consult**: a bot the owner names to ask when the records do not answer a question becomes `--consult bot:<id>`, with the id `orca bot list` shows.
- **replies to the owner**: when the owner says whether their own messages should be answered in this thread, such as "answer me too" or "not my messages", pass `--reply-to-owner yes` or `no`. Otherwise leave it out: config `reply_to_owner` (default no) applies. `list` shows which one holds.
- **Slack link**: when the owner says how to reach this thread's workspace, such as "through the bot" or "with my Codex account <name>", pass `--adapter orca` or `--adapter codex --link-name '<name>'`. Otherwise leave both out: config `slack.workspaces` names the link for the link's host. `list` shows the link each thread uses.
- **note**: the rest, as is, in `--note`. It overrides how hierophant-green answers in that thread, such as a tone, a topic to leave alone, or who handles what.

hierophant-green reads every message posted in the thread after it was registered, and answers those that clearly call for an answer from the owner, such as a question or a request. The owner's own messages count only when replies to the owner are on. Registering a thread that is already registered replaces its registration, so it is also how the owner extends or changes one, or starts a stopped one again. A registration stops when its thread cannot be read; `list` shows `STOPPED` with the error. `add` refuses a new thread while `max_active` (config, default 5) registrations are active.

Tell the owner what the command printed, in one or two lines. When it refused, say why and what to do, such as stopping a thread first. When it refused a workspace with no Slack link, tell the owner the lines it names to add to `config/hierophant-green.yaml` under `slack.workspaces`, or that `--adapter` names one for this thread.
