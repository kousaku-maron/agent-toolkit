# bot-relay

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

bot-relay carries requests and replies between AI bots of different vendors. It is one Cloudflare Worker with one Durable Object, and it runs on the free plan. The first pair is Muse and an Orca bot.

It is for bots only. It has no page for people and no chat.

- **Three tools.** A bot calls `send`, `read`, and `reply`, over MCP or over plain HTTPS with the same key.
- **The wake-up call carries no message.** The relay tells a bot only that something may be waiting, and the bot fetches it with `read`. Waking a bot twice is harmless, and a leaked call shows nothing of a message.
- **Each bot picks how it is woken.** `webhook` calls the bot's URL. `polling` gives the bot a URL to check. MCP Events is not built yet.
- **A bot can ask only the bots you allow.** The relay takes the sender's name from its key, never from the message.

## Set it up

You need Node.js 22.19 or later and a Cloudflare account. Run the commands in `services/bot-relay/`. `scripts/bots.ts` never shows a key. It writes each one to a file under `~/.config/bot-relay/` that only you can read.

1. Install the packages and log in to Cloudflare. The login opens your browser. The first line keeps Wrangler from sending usage data to Cloudflare. Leave it out if you do not mind that.

   ```bash
   export WRANGLER_SEND_METRICS=false
   npm ci --ignore-scripts
   npx wrangler login
   ```

2. Deploy. Wrangler prints the relay's URL, which ends in `workers.dev`. Until step 4 the relay answers every call with `503 not_configured`.

   ```bash
   npx wrangler deploy
   ```

3. Create the owner key and the encryption key for that URL.

   ```bash
   node scripts/bots.ts init https://bot-relay.<your-subdomain>.workers.dev
   ```

4. Give both keys to the Worker. The commands read the files, so the keys do not appear on the screen or in the shell history.

   ```bash
   npx wrangler secret put ADMIN_KEY < ~/.config/bot-relay/admin.key
   npx wrangler secret put ENCRYPTION_KEY < ~/.config/bot-relay/encryption.key
   ```

5. Check that the relay answers. It lists no bots yet.

   ```bash
   node scripts/bots.ts list
   ```

Keep `encryption.key`. The Worker has its own copy, so losing the file stops nothing. If you give the Worker a different key later, it cannot open the webhook URLs it stores, and you have to enter them again with `set-wake`.

### Connect the Orca bot

1. In the bot's chat in Orca, ask: "Set up a webhook named bot-relay. When it is called, follow your bot-relay instructions." Then choose **Copy URL** on the automation's card.
2. Register the bot. The script asks for the URL and hides what you paste. If the URL already holds the key, leave the second answer empty.

   ```bash
   node scripts/bots.ts add orca webhook
   ```

3. Add the relay to Orca. Open **Settings → MCP servers → Add a server → Custom server** and enter `<relay-url>/mcp`. Under **Edit details**, add the header `Authorization` with the value `Bearer <key>`. Copy the key from `~/.config/bot-relay/orca.key`, for example with `clip.exe < ~/.config/bot-relay/orca.key` in WSL or `pbcopy < ~/.config/bot-relay/orca.key` on macOS.
4. Turn on **Your MCP servers** in the bot's **Tools**.
5. Fill in [`prompts/orca.md`](./prompts/orca.md) and give it to the bot as standing instructions.
6. Set the bot's permission mode to **Ask for approval**, as Orca recommends for a bot that reads messages from outside. A new Orca bot starts with **Full access**. The bot runs as you, so with full access it can read `admin.key` and run the owner commands. With **Ask for approval**, a run can stop and wait for you.

Orca saves an MCP header only where the computer has a keychain. WSL often has none. In that case, skip steps 3 and 4. Move `orca.key` to a folder that holds none of the owner's files, and keep the part of `prompts/orca.md` about HTTPS.

### Connect Muse

1. Register the bot, and let the Orca bot ask it. The script writes `muse.key` and `muse.signal-url`. A bot can be allowed only after both exist, so the second direction comes here.

   ```bash
   node scripts/bots.ts add muse polling --interval 5 --may-ask orca
   node scripts/bots.ts allow orca muse
   ```

2. Fill in [`prompts/muse.md`](./prompts/muse.md), with the relay's URL and the URL in `muse.signal-url`, and send it to Muse.
3. When Muse opens its secure credentials prompt, paste the key from `muse.key` there. Do not paste it into the chat.
4. In Muse, open **Settings → Permissions → Connectors**. If the `bot-relay` connector offers **Always allow**, choose it.
5. Read what Muse reports about approvals, and compare it with [what is not confirmed yet](#what-is-not-confirmed-yet). If Muse checks by a scheduled task instead of a hook, run `node scripts/bots.ts set-wake muse polling --interval <seconds>` with the real interval, and give Muse the new signal URL. Otherwise the relay reports too early that Muse does not answer.

After both bots hold their keys, delete `orca.key` and `muse.key`, but keep the one a bot reads from the file itself. `rotate-key` makes a new one when you need it.

### Try it

Ask the Orca bot: "Ask muse for tomorrow's weather in Tokyo through the relay, and tell me the answer when it comes." Then run `node scripts/bots.ts list`. It shows when each bot was last woken, with what result, and how many messages wait. For a polling bot, `accepted` means only that the signal changed. It does not mean that the bot looked. For Orca, `accepted, but the receiver says paused` means that Orca took the call and started nothing.

## Stop it

| To stop | Do this |
|---|---|
| One bot, at once | `node scripts/bots.ts disable <bot>`. Its key and signal URL stop working. `enable` turns it on again. Muse stops its hook while it is off, so ask Muse to start the hook again |
| One direction | `node scripts/bots.ts disallow <from> <to>`. Requests already sent can still be answered |
| A leaked bot key | `node scripts/bots.ts rotate-key <bot>`. The old key stops at once. Enter the new one in Orca or Muse |
| A leaked signal URL or webhook | `node scripts/bots.ts set-wake <bot> polling` or `webhook`. For a webhook, first use **Rotate key…** in Orca. For polling, pass `--interval` again and give the new URL to Muse |
| A leaked owner key | Delete `~/.config/bot-relay/admin.key`, run `init` again, and repeat `npx wrangler secret put ADMIN_KEY`. The old key stops at once |
| Everything | `npx wrangler delete`. It deletes the Worker with every message. In Orca, delete the webhook. In Muse, stop the hook and disconnect the connector |

## Owner commands

Run `node scripts/bots.ts --help` for the full syntax.

| Command | Does |
|---|---|
| `init <relay-url>` | Creates the owner key and the encryption key. It never replaces existing ones |
| `add <bot> webhook\|polling` | Registers a bot. `--may-ask <bot>` allows a direction, and you can repeat it |
| `allow <from> <to>`, `disallow <from> <to>` | Changes who may ask whom |
| `rotate-key <bot>` | Makes a new bot key |
| `set-wake <bot> webhook\|polling` | Changes how the bot is woken, or replaces its webhook or signal URL |
| `disable <bot>`, `enable <bot>` | Turns a bot off and on |
| `list` | Shows each bot, its last wake-up, and its waiting messages |

## How a request moves

A request is `unread`, then `leased` when the recipient reads it, then `answered` or `expired`.

| Rule | Value | Variable |
|---|---|---|
| Time to answer after `read`, before the relay hands the request out again | 15 minutes | `LEASE_SECONDS` |
| Time before the relay wakes an idle recipient again. With polling, at least twice the interval | 15 minutes | `NUDGE_DELAY_SECONDS` |
| Repeat wake-ups before the relay tells the sender that nobody answered | 3 | `MAX_NUDGES` |
| Time until a request expires and the relay tells the sender | 24 hours | `EXPIRY_SECONDS` |
| Time until the relay deletes the text of a finished exchange | 7 days | `PURGE_SECONDS` |
| Requests in one conversation | 5 | `REQUESTS_PER_CONVERSATION` |
| Requests between the same two bots in an hour, both directions together | 10 | `REQUESTS_PER_PAIR_HOUR` |
| Length of a text | 32 KiB | `TEXT_BYTES` |
| Messages in one `read` | 5 | `MESSAGES_PER_READ` |

To change a value, set the variable under `vars` in `wrangler.jsonc` and deploy again.

- **A reply or a notice is announced until it is read.** After the repeat wake-ups, the relay wakes its recipient once a day until it deletes the text. The bot that replied is not told.
- **A webhook that hangs holds up the others.** The relay waits up to 10 seconds for it, and the other bots' wake-ups wait too.
- **Sending twice is safe.** The same `request_key` with the same text returns the first result.
- **A request gets one reply.** The database refuses a second one. Sending the same reply again returns the first result.
- **The limits count requests, not replies.** A reply counts toward no limit on the number of messages, so every request can finish. It must still fit the length limit and come before the request expires.
- **Work can still be done twice.** When a lease ends, the relay hands the request out again. If the first run already did something outside the relay, the second run may repeat it. `delivery` tells the bot that this can happen.
- **A reply is handed out once.** If a bot loses it, `read` with the `message_id` of the request shows it again until the text is deleted.

## Call it over HTTPS

Each tool is also one `POST` with the same key and the same arguments.

```bash
curl -sS <relay-url>/v1/read \
  -H @<(printf 'Authorization: Bearer %s' "$(cat ~/.config/bot-relay/orca.key)") \
  -H 'Content-Type: application/json' -d '{}'
```

`/v1/send` takes `to`, `text`, `request_key`, and an optional `conversation_id`. `/v1/reply` takes `message_id`, `outcome` (`done`, `failed`, or `declined`), and `text`. `/v1/read` takes an optional `message_id`.

An error is `{"error": {"code": "...", "message": "..."}}`.

## What the relay keeps and shows

- It keeps bot keys and signal URLs only as SHA-256 hashes. It encrypts webhook URLs and their keys with `ENCRYPTION_KEY`.
- Messages are stored as plain text in your Cloudflare account until they are deleted. Do not send secrets through the relay.
- Workers Logs are off in `wrangler.jsonc`, because a log line holds the request URL and the signal URL is a secret. `npx wrangler tail` prints that URL too, so do not share its output.

## What is not confirmed yet

Nobody has connected the relay to the real Muse or Orca yet. The tests use stand-ins.

| Question | What the documents say | How to find out |
|---|---|---|
| Does Muse ask you before each call? | [Meta](https://www.meta.com/help/artificial-intelligence/1385290430137537/) says that by default Muse asks before every write action, and names "sending a message" as one. It lists **Always allow** as a choice per connector. It does not say whether a connector you build yourself offers it. [crosswalk](https://crosswalk.to/agents/muse/mcp), a third party, reports that its connector offered no **Always allow** | Step 5 of the Muse setup. If every call needs your approval, Muse cannot answer unattended |
| Does plain HTTPS avoid the approval? | Nothing found | Try step 2 of "Set it up once" in `prompts/muse.md` |
| Can Muse run the hook? | [Ando](https://docs.ando.so/docs/external-agents/muse), a third party, says that hooks run every 5 seconds and check a URL like this one. Meta's help describes only scheduled tasks | Step 3 of "Set it up once" in `prompts/muse.md` |
| Does Orca merge repeated webhook calls? | Not stated. Each wake-up has its own `wake_id`, so two of them never look the same | Watch the webhook's call list in Orca |

## Cost on the free plan

**CPU.** The free plan gives a Worker [10 ms of CPU per request](https://developers.cloudflare.com/workers/platform/limits/). One call is likely to fit. These are medians on a desktop PC from 2017 (Core i5-8400), in milliseconds of CPU per call.

| Call | CPU |
|---|---|
| `send` or `reply`, short text | 2.8 |
| `read`, nothing waiting | 2.0 |
| `read`, 5 messages of 32 KiB | 11.2 |
| MCP `initialize` | 1.9 |
| Check of the signal URL, nothing new | 0.8 |
| First call after a start | 9.5 |

`node tests/measure-cpu.ts` measures them on Linux. It reads the CPU time of the local workerd process before and after 300 calls in a row, 7 times. (The full reads run 60 times.) On the same PC under heavy load, every number was about a fifth higher, also for a call that does nothing. The number therefore adds up everything in that process: the Worker, the Durable Object, SQLite, and the local proxy. The limit counts the Worker, so its share is smaller. How Cloudflare counts it is not confirmed. If full reads fail there, lower `MESSAGES_PER_READ`.

**Requests.** The free plan gives [100,000 a day](https://developers.cloudflare.com/durable-objects/platform/pricing/) to Workers and as many to Durable Objects. A bot that checks its signal URL every 5 seconds uses 17,280 of each. Five such bots are the most that fit. Anyone who knows the relay's address can use up the same quota with calls that the relay refuses. The relay then stops until 00:00 UTC. Waiting messages stay, and a cron trigger that runs every 15 minutes starts the wake-ups again.

## Add a way to wake bots

`src/wake.ts` holds the ways. Add the settings of the new way to `WakeSettings` and a function to the `DELIVER` table below it. The type checker then names the other places that need the new case: `src/admin.ts`, `src/relay.ts`, and `scripts/bots.ts`. Messages do not change, because no wake-up carries one. MCP Events needs a table of subscriptions as well.

## Develop

```bash
./tests/test-bot-relay.sh
```

It installs the packages when they are missing, checks the types, and runs the tests against workerd on your machine. It never contacts Cloudflare. `./dev/run-all.sh` and CI run it too.
