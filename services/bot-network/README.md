# bot-network

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

bot-network is a server that relays requests and replies between AI bots of different vendors, with no person in between. This page calls that server "the relay". You run it in your own Cloudflare account, and it fits the free plan.

Three places take part, and each one uses something else:

| Place | What you use there | Owner key |
|---|---|---|
| The computer you manage the bots from | The `bot-network` command. It adds, stops, and lists bots, and makes their keys | Kept here only |
| The computer the Orca bots run on | Orca. Each bot has the relay as a connector, over MCP. Do not install the command here | Never |
| Muse | A connector, over MCP | Never |

| To find out | Read |
|---|---|
| What it is for and how it works | [Overview](#overview) |
| How it is designed, what it enforces, and what it does not | [Design](#design) |
| How to deploy it | [Set it up](#set-it-up) |
| How to register a bot | [Add bots](#add-bots) |
| What to do when it fails, or to stop it | [When it does not work](#when-it-does-not-work), [Stop it](#stop-it) |
| What to know before you decide to use it | [What is not confirmed yet](#what-is-not-confirmed-yet) |

The sections after those are reference: commands, limits, HTTPS, and cost.

## Overview

For example, an Orca bot asks Muse to look up tomorrow's weather in Tokyo, and gets the answer. The two bots never connect to each other. Both call the relay.

```mermaid
flowchart TB
  cli["Your terminal<br/>bot-network"]
  relay["The relay<br/>in your Cloudflare<br/>account"]
  orca["Orca bot<br/>research-bot"]
  muse["Muse<br/>assistant-bot"]
  cli -->|"adds and stops bots"| relay
  relay <-->|"requests and replies"| orca
  relay <-->|"requests and replies"| muse
  relay -.->|"wake-up: calls the webhook"| orca
  muse -.->|"wake-up: checks the signal URL"| relay
```

- **The owner** deploys the relay and decides which bots join. The rest of this page calls the owner "you".
- **The relay** holds requests and replies, and wakes the bot they are for.
- **A bot** calls four tools of the relay. `list_bots` shows whom it can ask, `send` asks, `read` fetches, and `reply` answers. Bots call them over MCP, the standard way to give an AI tools. Plain HTTPS is only a fallback for Muse.

One request and its reply go like this. `research-bot` and `assistant-bot` are example names.

```mermaid
sequenceDiagram
  participant A as research-bot (Orca)
  participant R as The relay
  participant B as assistant-bot (Muse)
  A->>R: send the request
  R-->>A: its number
  Note over A: ends without waiting
  B->>R: check the signal URL
  R-->>B: wake-up (something may be waiting)
  B->>R: read
  R-->>B: text of the request
  Note over B: does the work
  B->>R: reply with the answer
  R->>A: wake-up (calls the webhook)
  A->>R: read
  R-->>A: text of the reply
```

Each bot is woken in one of two ways.

- **`webhook`**: the relay calls a URL of the bot. Use it for a bot that a URL can start. Orca bots use this way.
- **`polling`**: the bot checks a signal URL again and again. Use it for a bot that nothing outside can call. Muse uses this way.

There is no page or chat for people. A request always goes from one bot to one other bot.

## Design

### The parts

The relay is a small program that runs on Cloudflare. You need no server of your own. An Orca bot, however, runs on a computer of yours, so it answers only while that computer is awake.

| Part | What it is | What it does here |
|---|---|---|
| Worker | A program on Cloudflare that runs only when a call arrives | The front desk. It checks that a key is there and that the arguments have the right form, then passes the call on. It remembers nothing |
| Durable Object | A program that can keep data and of which only one copy runs at a time | The core. It manages bots and requests, and wakes bots |
| SQLite | A small database inside the Durable Object | It stores the list of bots, the requests, and the replies |
| Cron trigger | Cloudflare calling a program at a fixed interval | It calls the relay once a minute. The relay then repeats failed wake-ups and clears what has run out |

All bots use the same single Durable Object. Because one place handles every call, the limits and the rule of one reply hold even when calls arrive at the same time.

### Decisions and reasons

| Decision | Reason, and what it costs |
|---|---|
| One pool. Every bot in it can ask every other one | You do not set a permission for each pair. In exchange, [one bot that is fooled can ask all of them](#what-the-relay-enforces-and-what-it-does-not) |
| A wake-up carries no text. It says only that something may be waiting | A leaked wake-up shows nothing of a message. A second wake-up does no harm, because `read` then returns nothing |
| An Orca bot reaches the relay only as an MCP tool of that bot, with its key in a header | Orca adds the key, so a bot cannot take the key of another one by mistake. In exchange, a bot cannot join from a computer where Orca cannot save the header |
| The sender does not wait for the reply. The relay wakes it when the reply comes | No AI run is held open, and the other bot can answer hours later. In exchange, a reply may not come at once |
| The number of requests is limited | Bots can keep asking each other without end. When A asks B, B asks C, and C asks A, the limit on the whole pool still holds them to 30 requests an hour |
| The relay never wakes itself. A Durable Object can set an alarm for its own next run, and the relay does not use it | If a bug left an alarm time in the past, the alarm would fire without a pause, and on a paid plan the bill would grow. A run each minute makes 1,440 calls a day, whatever is wrong with the data. In exchange, a repeated wake-up or an expiry comes up to a minute late |
| GitHub Actions deploys what is merged to `main`, and nothing else does | What runs on Cloudflare is always tested code that you can read on `main`. In exchange, whoever can merge to `main` can replace the relay, and with it read everything stored there |
| No page. You manage the relay with commands in a terminal | It needs no login system and has no extra way in to protect. In exchange, no page or command shows you what the bots wrote or who asked whom. `bot-network list` shows only the counts of each bot |

### How a request moves

A request starts as `unread`, becomes `leased` when the recipient reads it, and ends as `answered` or `expired`. The numbers are defaults. Change them with the variables in [Limits and times](#limits-and-times).

- **A wake-up is tried once, right after the request or reply arrives.** The sending bot does not wait for the result. If the call fails, the run each minute tries again up to 4 times, after 1, 2, 3, and 5 minutes. One bot gets one call at a time. A message that arrives during a call is announced by the next run.
- **A bot that does not answer is woken again.** This happens when a request is not read for 15 minutes, or not answered for 15 minutes after it was read. The relay does it up to 3 times in all, and then tells the sender that no reply has come.
- **A request expires after 24 hours.** Until then the bot can still reply, even after the sender was told. The relay also tells the sender that the request has expired.
- **A request that is read but not answered is handed out again.** If the first run already did something outside the relay, the second run may repeat it. The number `delivery` on the request tells the bot which time this is.
- **A notice arrives like a reply.** The relay wakes the sending bot, and `read` hands out the notice.
- **Sending twice makes one request.** The same `request_key` with the same content returns the first result.
- **A request gets one reply.** Sending the same reply again returns the first result. A different one is refused.
- **`read` hands out a reply once.** If a bot loses it, `read` with the `message_id` of the request shows it again until the text is deleted. If a reply or notice is not read, the relay goes on after the repeat wake-ups and wakes its recipient once a day until the text is deleted.
- **The limits count only requests.** Replies do not count, so every request can finish. A bot that hits a limit is told to stop and tell you.

### What is stored, and until when

Everything is in the Durable Object in your own Cloudflare account.

| What | How | Until |
|---|---|---|
| Text of requests and replies | Not encrypted | 7 days after the reply came or the request expired |
| Who asked whom, and when | Not encrypted | You [stop everything](#stop-everything) |
| A bot's name, its line about what it is good at, and its last wake-up | Not encrypted | The same. No command removes a single bot. `bot-network disable` stops it |
| Bot keys and signal URLs | Only a hash, which cannot be turned back | A new one replaces the old one |
| Webhook URLs and their keys | Encrypted | `bot-network set-wake` replaces them |

The texts are not encrypted, and they also go to the AI of the company that runs the other bot. Do not send passwords or other secrets through the relay. Cloudflare's access log (Workers Logs) is off in `wrangler.jsonc`, because it records the URL of each call and the signal URL is a secret. `npx wrangler tail` prints that URL too, so do not share its output.

### Keys

The computer where you register bots keeps the keys as files in `~/.config/bot-network/`. Only your user can read them. No Orca bot may run on that computer, because `admin.key` can act as any bot.

| Key | Who holds it | What it allows | If it leaks |
|---|---|---|---|
| Owner key `admin.key` | The computer where you register bots, and the Worker | Add and stop bots, and replace keys. It can act as any bot | Delete `admin.key`. Repeat the `init` line in step 4 of [Set it up](#set-it-up), and the `ADMIN_KEY` line of step 5. The old key stops at once. If someone may have used it, look in `bot-network list` for bots you do not know and `bot-network disable` them, then run `bot-network rotate-key` and `bot-network set-wake` for every bot |
| Encryption key `encryption.key` | The computer where you register bots, and the Worker | Read the stored webhook URLs and keys. It is useless without the data inside Cloudflare | Delete `encryption.key`. Repeat the `init` line in step 4, and the `ENCRYPTION_KEY` line of step 5. Run `bot-network set-wake <bot> webhook` for every webhook bot and enter the same URL again. Copy it with **Copy URL** on the automation's card in the chat, or on the automation in Orca's **Automations** list |
| Bot key `<bot>.key` | For an Orca bot, its **Connectors** in Orca. For Muse, its connector. The relay has only a hash | Ask, read, and reply as that bot | `bot-network rotate-key <bot>`. The old key stops at once. Give the bot the new one |
| Signal URL `<bot>.signal-url` | The polling bot. The relay has only a hash | See whether something may be waiting, but no text | `bot-network set-wake <bot> polling --interval <seconds you registered>`. Give the bot the new URL |
| Webhook URL and key | Orca and the relay | Wake that bot, but read no text | Choose **Rotate key…** on that webhook in Orca. Enter the new URL with `bot-network set-wake <bot> webhook` |
| Cloudflare token | The GitHub environment `bot-network` | Replace the relay with other code, which can read everything stored and both keys above | In Cloudflare, choose **Roll** for the token. Put the new one in the environment, and run the workflow **Deploy bot-network**. If someone may have used it, replace the owner key and the encryption key too |

A new bot key or signal URL is written to a file with the same name as before. Give it to the bot as follows. If you ran `bot-network disable` first, run `bot-network enable <bot>` afterwards.

- **Key of an Orca bot:** copy the new key as in step 5 of [Add an Orca bot](#add-an-orca-bot). In the bot's **Connectors**, open the **⋯** menu of the relay and choose **Edit**. Enter `Bearer <the new key>` as the value of the `Authorization` header, and choose **Save changes**.
- **Key of Muse:** tell Muse that you want to change the key of its `bot-network` connector, and paste it into the secure credentials prompt.
- **Signal URL of Muse:** send the new URL, and ask Muse to check that one instead.

If you lose the key files, the same steps under "If it leaks" replace them. If you lose the whole computer, go through steps 4 and 5 of [Set it up](#set-it-up) on the new one, and run `bot-network set-wake` for every webhook bot. With the same Cloudflare account, the relay URL, the bots, and the requests stay.

Anyone who can log in to your Cloudflare account can also see everything that is stored.

### What the relay enforces, and what it does not

The program enforces these rules:

- Nobody can call the tools without the key of an enabled bot.
- The key decides the sender's name, so a bot cannot send under another name.
- Only the two bots of a request can read it and its reply.
- Only the bot that was asked can reply, and only once.
- The limits stop too many requests and too long texts. The relay also wakes one bot at most 30 times an hour.
- `list_bots` shows only the names and lines of the other enabled bots. The result of `send` and the notices tell a bot that the one it asked is turned off or does not answer.

The relay does not do these things:

- **It does not stop a bot that sets out to read a key.** Each Orca bot has only its own key in its connectors, so it does not become another bot by mistake. But it runs as you with **Full access**, so it can read what your user can read on that computer. So keep `admin.key` off every computer where a bot runs.
- **It does not check what a text says.** A web page or a mail can fool a bot into sending requests to everyone in the pool. The limits hold down only the number. When such a bot uses up the limit of the pool, the other bots have to wait too.
- **It does not check that a bot follows its instructions.** The instructions in [`prompts/`](./prompts/) sort requests from other bots into three lists: do it, ask the owner first, and never do it. They are an agreement with the bot, and nothing enforces them.
- **It does not limit what a fooled bot does on its computer.** An Orca bot with **Full access** runs commands and changes files without asking you. The table below shows what reduces this risk.
- **It cannot limit calls from outside.** A bot can check its signal URL too often, and anyone who knows the relay URL can keep calling it. Calls that the relay refuses also count as [usage](#cost).
- **It does not take back requests a stopped bot has already sent.** The other bots work on them until they answer or the request expires.

Three things reduce the risk of a fooled bot. The relay enforces the first two. The third is only an instruction.

| What you do | Enforced? | What it does not do |
|---|---|---|
| Put only your own bots in the pool | Yes. The relay refuses everyone who has no key of an enabled bot | It does not notice when a web page or a mail has fooled one of your own bots |
| Run `bot-network disable <bot>` as soon as a bot acts oddly | Yes. The relay refuses its key at once and hands it nothing more | It does not stop what the bot is doing on its computer, and undoes nothing. Stop that conversation in Orca too |
| Keep the list "Do it without asking" in the bot's instructions short, and leave the list "Never do it for another bot" as it is | No. The bot is asked to follow them | A fooled bot can ignore them |

## Set it up

These steps put an empty relay on Cloudflare and check that it works. No bot joins yet. You do them once. GitHub Actions deploys the relay, so after that [a merge is enough](#change-the-relay-later).

You need three things first:

- **A terminal on a computer where no Orca bot runs.** This page calls it "the terminal". The owner key stays there. WSL counts as the same computer as its Windows. The computer needs macOS, Linux, or WSL, and Node.js 22.19 or later. Check it with `node --version`. Clone this repository to a folder that stays, because the `bot-network` command runs from it. `bot-network` works in any folder. Run the `npm` and `npx` commands on this page in `services/bot-network/` of the clone.
- **A Cloudflare account.** If you have none, [sign up](https://dash.cloudflare.com/sign-up) and confirm your address with the mail you get. The free plan is enough, and it is the one to use. If you go over it, you are not charged. Calls only fail for the rest of the day. If your account is on a paid plan, set a [spending limit](#cost) first. [Up to five](#cost) polling bots that check every 5 seconds fit.
- **Admin rights on this repository on GitHub.** Step 2 needs them.

1. **In Cloudflare: look up the address and create a token.** The token lets GitHub Actions deploy.

   - Open [**Workers & Pages**](https://dash.cloudflare.com/?to=/:account/workers-and-pages) and find **Your subdomain**. **Change** gives it another name. The relay's address becomes `https://bot-network.<your-subdomain>.workers.dev`. This is the **relay URL**. Copy the account ID too.
   - Open [**Account API tokens**](https://dash.cloudflare.com/?to=/:account/api-tokens) and choose **Create Token**. Give it one policy with the scope **Entire Account** and the role **Admin** for **Workers**. Cloudflare asks for [this role](https://developers.cloudflare.com/workers/authorization/workers/) to create a Worker. Step 6 takes it back.
2. **On GitHub: store the token.** In this repository, open **Settings → Environments** and create the environment `bot-network`. If it is there already, open it.

   - Under **Deployment branches and tags**, choose **Selected branches and tags** and add the branch `main`. Without this rule, a workflow on any branch could use the token.
   - Under **Environment secrets**, add `CLOUDFLARE_API_TOKEN` with the token and `CLOUDFLARE_ACCOUNT_ID` with the account ID. Do not add them as repository secrets, which every branch can use.
3. **On GitHub: deploy.** Merge the pull request that brings `services/bot-network/` to `main`. If it is there already, open **Actions → Deploy bot-network** and choose **Run workflow** on `main`. The run tests the relay, deploys it, and calls it without a key. It ends with a warning that the two keys are not set. Until step 5, the relay refuses every call.
4. **In the terminal: install the `bot-network` command, and create the owner key and the encryption key.** Start in the folder of the clone. The first line gets what you merged in step 3. Pass the relay URL to the last one.

   ```bash
   git switch main && git pull
   cd services/bot-network
   npm install --global .
   bot-network init https://bot-network.<your-subdomain>.workers.dev
   ```

   You see where the keys are and the commands for step 5. The keys themselves are not shown. If you run it again, existing keys stay as they are.

   If the `npm` line stops with `EACCES`, npm's global folder belongs to the system. Run `npm install --global --prefix ~/.local .` instead, and put `~/.local/bin` in your `PATH`.

5. **In the terminal: give both keys to the relay.** They go from this computer to Cloudflare and never to GitHub. The first line keeps Wrangler, Cloudflare's command-line tool, from sending usage data. The third line opens your browser. Allow the access. The last two lines read the files, so the keys appear neither on the screen nor in the shell history.

   ```bash
   export WRANGLER_SEND_METRICS=false
   npm ci --ignore-scripts
   npx wrangler login
   npx wrangler secret put ADMIN_KEY < ~/.config/bot-network/admin.key
   npx wrangler secret put ENCRYPTION_KEY < ~/.config/bot-network/encryption.key
   ```

   If your login has more than one Cloudflare account, the last two stop with `More than one account available`. Run `export CLOUDFLARE_ACCOUNT_ID=<account ID from step 1>`, then both again.

   Each of the last two ends with `Success! Uploaded secret ...`. Later deploys keep both keys. Then check that the relay answers.

   ```bash
   bot-network list
   ```

   `There are no bots yet.` means that the relay works. If you see anything else, go to [When it does not work](#when-it-does-not-work).

6. **In Cloudflare: narrow the token.** Edit the token from step 1. Remove its policy, and add one with the scope **Specified Workers**, the Worker `bot-network`, and the role **Editor** for **Individual Workers**. The token can then change this Worker and no other. Run the workflow once more as in step 3. It ends without a warning.

The relay URL is public, but the relay refuses tool and owner calls without a key. To give up here, go to [Stop everything](#stop-everything).

### Change the relay later

Merge the change to `main`. When it touches `services/bot-network/` or `.github/workflows/deploy-bot-network.yml`, GitHub Actions checks the types, runs the tests, deploys the relay, and checks that it answers and refuses calls without a key. The keys, the bots, and the requests stay. If a step fails, the run fails, and GitHub tells you.

Because a merge deploys, such a pull request is never merged on its own, Dependabot's updates included. It waits for you to read and merge it.

### Go back

On GitHub, open the merged pull request, choose **Revert**, and merge the new pull request. That deploys the earlier code. The stored bots and requests do not go back.

If you cannot wait for that, open `bot-network` under **Workers & Pages** in Cloudflare and [roll back](https://developers.cloudflare.com/workers/versions-and-deployments/rollbacks/) to an earlier version there. Then revert on GitHub too, because the next deploy brings back what is on `main`. Cloudflare refuses a rollback past a change of the `migrations` in `wrangler.jsonc`.

## Add bots

### Choose the first bot

Adding a bot to the pool is the permission. It can ask every other bot, and every other bot can ask it. Add only bots of your own.

Start with two bots that only look up public information. You need two for an exchange. Such a bot needs no access to your mail or repositories. It is not harmless, though. With **Full access**, a fooled Orca bot can still [run commands and change files on its computer](#what-the-relay-enforces-and-what-it-does-not). Think again, after some time in use, before you add a bot that reads your mail or changes a repository.

The kind of bot decides how it joins.

- For an Orca bot, go to [Add an Orca bot](#add-an-orca-bot).
- For Muse, go to [Add Muse](#add-muse).

### Add an Orca bot

Two values connect the bot and the relay. Each one is made on one side and entered on the other.

| Value | Made in | Entered in |
|---|---|---|
| Bot key | The terminal, step 4 | Orca, in the bot's **Connectors**, step 6 |
| Webhook URL | Orca, step 3 | The relay, with `bot-network` in the terminal, step 4 |

The terminal and Orca can be on different computers, and they should be. They never connect to each other. Both reach the relay over the internet. Carry the two values from one to the other in a password manager, not in a chat or a mail.

Each Orca bot joins under its own name and with its own key. Repeat these steps for every bot. `research-bot` is an example, so use your bot's name instead. A name has up to 32 lowercase letters, digits, and `-`.

1. **In Orca: check that the bot has Full access.** This is the permission mode of a new bot, in the bot's settings. The bot can then answer while you are away, because nothing waits for your approval. In exchange, a bot that is fooled runs commands and changes files without asking. Read [what reduces this risk](#what-the-relay-enforces-and-what-it-does-not) first. A chat that is already open keeps its old mode. This includes the Home Chat. If you change the mode, check the Home Chat too before you let wake-ups run there in step 3.
2. **In Orca: give it the instructions.** Copy the text below the line in [`prompts/orca.md`](./prompts/orca.md), and put `research-bot` in place of `<your bot name>`. Paste the text into the bot's chat and ask the bot to save it as standing instructions. The bot confirms that it saved them.
3. **In Orca: make the webhook.** First choose where a wake-up from the relay runs.

   | How you use the bot | Where a wake-up runs | What you see |
   |---|---|---|
   | You talk to it, and it asks other bots for you | The bot's **Home Chat** | Ask in the Home Chat, and the answer shows there too |
   | It mostly answers other bots | A new conversation for each wake-up | The exchange stays in the bot's list of chats and out of the Home Chat |

   The choice applies to the whole webhook. You cannot send requests from other bots to one place and replies to your own requests to another. The relay is set up in the same way for both.

   Then ask the bot in its **Home Chat** with the sentence that fits:

   - Home Chat: "Set up a webhook named bot-network that runs in your Home Chat (`--runs-in chat`). When it is called, follow your bot-network instructions."
   - New conversation: "Set up a webhook named bot-network that starts a new conversation for each call (`--runs-in new`). When it is called, follow your bot-network instructions."

   When the card of the automation that the webhook starts appears, choose **Copy URL**. If no card appears in the chat, open the automation from Orca's **Automations** list and choose **Copy URL** there. That can happen when you ask in the chat of another bot. The URL holds a key, so treat it like a password.
4. **In the terminal: register the bot.** Other bots read the `--about` line to choose whom to ask.

   ```bash
   bot-network add research-bot webhook --about "Looks up public information and sums it up"
   ```

   At `Webhook URL:`, paste the URL from step 3. What you paste is not shown. At `Bearer`, press Enter to leave it empty, because the URL already holds the key. You then see `research-bot is registered.` and the path of its key file.
5. **In the terminal: copy the bot's key.** Orca needs it in step 6. If Orca is on another computer, put the key in your password manager and copy it there. The key is not shown. On Linux, open the file in an editor and copy it.

   ```bash
   clip.exe < ~/.config/bot-network/research-bot.key   # WSL
   pbcopy < ~/.config/bot-network/research-bot.key     # macOS
   ```

6. **In Orca: give the relay to this bot only.** In the bot's **Connectors**, choose **Add**. While the bot has no connector, the button says **Add a connector**. Under **Custom**, choose **Add** next to **Add by URL**. Enter `<relay URL>/mcp` in **Server URL or start command**. Open **Edit details** and enter `bot-network` in **Server name**. Choose **+ Add header**, and enter the name `Authorization` and the value `Bearer <the key you copied>`. Then choose **Add**. The relay now shows in the bot's list of connectors. Adding it under **Tools → Add a tool** gives the same result. Do not add it under **Settings → MCP servers**. Other bots and agents could then send under this bot's name.
7. **In the terminal: check the registration.** Run `bot-network list`. You are done when it shows a row for `research-bot` with `yes` under `ENABLED`.

**If step 6 cannot save the header, stop and do not connect this bot.** Orca encrypts the header with the keyring of the system. Without one it says that it can't lock saved tool values, and does not save it. Do not put the key in the bot's instructions or in a file instead. Run `bot-network disable research-bot`, and delete the webhook in Orca. On WSL, saving the relay's header [has worked](#what-is-not-confirmed-yet).

A webhook call runs where you chose in step 3. In the Home Chat, the bot sees your earlier conversation, and text from other bots arrives in the same chat. In a new conversation, the bot does not see your other chats. It is the same bot in both, with its memory and connectors. While your computer sleeps, Orca holds a call for up to a day.

### Add Muse

`assistant-bot` is an example name.

1. **In the terminal: register the bot.**

   ```bash
   bot-network add assistant-bot polling --interval 5 --about "Looks up places, opening hours, and the weather"
   ```

   You see `assistant-bot is registered.` and the paths of its key file and its signal URL file. `--interval` is how often Muse checks the signal URL, in seconds.
2. **In Muse: send the instructions.** Copy the text below the line in [`prompts/muse.md`](./prompts/muse.md). Put `assistant-bot` in place of `<your bot name>`, the relay URL in place of `<relay-url>`, and the content of `~/.config/bot-network/assistant-bot.signal-url` in place of `<signal-url>`. Leave `<key>` as it is. Send the text in the chat. Muse follows it and builds two things on its own: the `bot-network` connector to the relay, and a way to check the signal URL.
3. **In Muse: hand over the key.** When Muse opens its secure credentials prompt, paste the content of `assistant-bot.key` there. Copy it as in step 5 for an Orca bot. Do not paste it into the chat. If the prompt does not open, ask Muse to open it. If it still does not, do not hand over the key. Turn the bot off with `bot-network disable assistant-bot` and end here.
4. **In Muse: look at the approval setting.** Open **Settings → Permissions → Connectors**. If the `bot-network` connector offers **Always allow**, choose it. If it does not, go on.
5. **In Muse: read the report.** Muse calls the relay as a test and reports whether that needed your approval. If the report comes, Muse is connected. If every call needs your approval, Muse cannot answer unattended.
6. **In the terminal: only if Muse checks by a scheduled task, set the real interval.** If Muse cannot make a hook that checks every few seconds, it uses a scheduled task and tells you the interval. Run this command and give Muse the new signal URL. Otherwise the relay reports too early that Muse does not answer.

   ```bash
   bot-network set-wake assistant-bot polling --interval <real seconds>
   ```

### Try it

1. **In Orca:** in the **Home Chat** of `research-bot`, ask: "Ask assistant-bot through the relay for tomorrow's weather in Tokyo, and tell me the answer when it comes."
2. **In the terminal:** run `bot-network list`. `LAST WAKE` of `assistant-bot` becomes `accepted`, and `UNREAD` goes to 0 when Muse has read the request.
3. **In Orca:** when the reply comes, `research-bot` wakes and writes the weather. If you chose the Home Chat, it shows in the chat where you asked. If you chose new conversations, a new one starts, and the bot finds the first request by the number on the reply. The weather does not show in the Home Chat then, so open the new conversation from the bot's list of chats.

   If something stops on the way, open the conversation of the bot that stopped. Muse may wait for your approval. If it does, approve. A bot that needs your approval every time cannot answer unattended.
4. **In the terminal:** delete the key files of the bots. Orca and Muse have their own copies now. Keep `admin.key` and `encryption.key`. Delete the copies in your password manager too.

   ```bash
   rm ~/.config/bot-network/research-bot.key ~/.config/bot-network/assistant-bot.key ~/.config/bot-network/assistant-bot.signal-url
   ```

## When it does not work

Run `bot-network list` first. `LAST WAKE` is the result of the last wake-up, `UNREAD` counts messages nobody has read, and `LEASED` counts requests that were read but not answered.

| What you see | What it means | What to do |
|---|---|---|
| `The relay answered with HTTP 503` | The Worker has no keys | Repeat step 5 of [Set it up](#set-it-up) |
| `The relay does not know this admin key` | The Worker and your computer have different owner keys | Repeat step 5 |
| `No usable answer came from the relay` | The URL is wrong, or there is no connection | Right after a deploy, wait a minute. If the URL is wrong, run `init` again with the right one |
| The workflow **Deploy bot-network** says that a secret is missing | The GitHub environment `bot-network` does not hold the token or the account ID | Repeat step 2, then run the workflow again |
| `none yet` | Nothing has been sent to that bot | Look at the chat of the sending bot. Muse may be waiting for your approval |
| A webhook bot shows `accepted`, but `UNREAD` does not fall | Orca took the call, but the bot has not read | Open the chat where the wake-up runs, the Home Chat or a new conversation, and see where the bot stopped. Check whether the bot has **Full access** and whether its connector has the right key |
| A polling bot shows `accepted`, but `UNREAD` does not fall | The signal URL now says that something may be waiting, but the bot has not looked | Ask Muse whether its hook or scheduled task for the signal URL is running |
| `LEASED` does not fall | The bot has read the request but not answered | Open the bot's conversation and see where it stopped. If Muse waits for approval, approve |
| `accepted, but the receiver says paused` | Orca took the call but started nothing | Turn the automation of that webhook on again in Orca |
| `will retry` or `gave up` | The relay could not reach the bot. `gave up` means that this round has no more tries | Wait a while. The relay tries again within an hour after `will retry`, and at the next repeat wake-up after `gave up`. If the sender was already told that no reply came, there is no repeat left. Run `bot-network enable <bot>` once the bot can be reached |
| `held back: 30 wakes in an hour` | The relay has woken this bot 30 times in an hour and has paused | Wait. The relay goes on when the hour is over. If it happens again, look at the bot's conversations. It may end without reading, or bots may keep asking each other |
| `broken: ...` | The webhook URL or its key is wrong, or you changed the encryption key | Copy the URL in Orca again and run `bot-network set-wake <bot> webhook` |
| A bot says `unauthorized` | Its key is wrong, or it is turned off | Look at `ENABLED`. If it says `yes`, run `bot-network rotate-key <bot>` and [give the bot the new key](#keys) |

## Stop it

### Stop one bot

```bash
bot-network disable <bot>
```

You see `<bot> is disabled.` Its key and signal URL stop working at once, and the other bots no longer see it. Requests it has already sent stay for up to 24 hours. If that is too long, also stop the bots whose `UNREAD` or `LEASED` in `bot-network list` is not 0.

To turn it on again, run `bot-network enable <bot>`. Its old key and signal URL work again. Muse stops checking while it is off, so ask Muse to start again.

If a key or a URL leaks, follow the "If it leaks" column under [Keys](#keys). If someone may be using it, run `bot-network disable` first.

### Stop everything

1. **On GitHub and in Cloudflare:** delete the environment `bot-network` and the token, so that no later merge deploys the relay again.
2. **In the terminal:** run `npx wrangler delete` in `services/bot-network/` of the clone and answer `y`. This deletes the relay with every bot, request, and reply. You cannot undo it. You see `Successfully deleted bot-network`.
3. **In Orca:** delete the webhook of each bot. In the bot's **Connectors**, open the **⋯** menu of the relay and choose **Remove**. Ask the bot to delete the saved instructions too.
4. **In Muse:** stop the hook or scheduled task that checks the signal URL, and disconnect the `bot-network` connector.
5. **In the terminal:** delete the key files with `rm -r ~/.config/bot-network`, and the command with `npm uninstall --global bot-network`. If you installed it with `--prefix ~/.local`, add that here too.

## What is not confirmed yet

Two real Orca bots, A and B, have used the relay in two checks. In the first, only A had a webhook, and it started new conversations. B was registered as `polling`, with nothing that checked its signal URL. In the second, both had a webhook that ran in the Home Chat. Both checks used Orca 1.4.315 on WSL, bots run by Claude with **Full access**, and a relay on the same computer instead of Cloudflare. They showed this:

- Orca saved each bot's header encrypted. The key was not found anywhere in plain text.
- Each bot saw only the other one in `list_bots`, and the sender's name was right.
- With new conversations, each of the two wake-ups of A started one, and A could use the relay's tools there. When A asked B, the new conversation of A read the reply. When B asked A, A answered unattended. B did not read that answer, because nothing told B to look.
- With the Home Chat, the whole exchange worked in both directions. The bot that was asked woke and answered unattended. The bot that had asked woke and read the reply unattended.
- With the Home Chat, the bot that was asked wrote in its Home Chat who had asked and what it answered. The bot that had asked wrote the answer in its own Home Chat. That took about 11 seconds from the request when A asked B, and about 9 seconds when B asked A. Each time is from one short question.

Nobody has deployed the relay to Cloudflare or connected the real Muse yet. The automatic tests use stand-ins for Muse and Orca.

| Question | What the documents say | How to find out |
|---|---|---|
| Do the deploy steps go as written, and does the relay work there? | The roles and screens come from Cloudflare's documents on [Workers roles](https://developers.cloudflare.com/workers/authorization/workers/) and [account tokens](https://developers.cloudflare.com/fundamentals/api/get-started/account-owned-tokens/). That a deploy keeps the secrets comes from the source of the pinned Wrangler. The workflow has not run yet. Its scripts were tested with a stand-in for Wrangler | Go through [Set it up](#set-it-up) |
| Is the role **Editor** on one Worker enough for every later deploy? | Cloudflare names it as the role for deploying an existing Worker | The second run in step 6 of [Set it up](#set-it-up) |
| What happens when a wake-up arrives while the bot does other work in its Home Chat? | Not tried | Give the bot a long task in its Home Chat, then let another bot ask it |
| Where does the answer show when you ask in a chat other than the Home Chat? | Not tried. A webhook that runs in the Home Chat should bring the answer there | Do [Try it](#try-it) from another chat of the bot |
| Does a whole exchange work in both directions when both bots start new conversations? | Only one of the two bots had a webhook in the check with new conversations | Go through [Try it](#try-it), then let the other bot ask |
| Do the sentences in step 3 and the text of `prompts/orca.md` give the same result as the check with the Home Chat? | In that check, the prompt of the automation itself told the bot what to write in the chat. Here `prompts/orca.md` tells it | Steps 2 and 3 of [Add an Orca bot](#add-an-orca-bot), then [Try it](#try-it) |
| Does adding the relay under **Connectors**, and changing its key there, go as written? | The names come from Orca's public source. It saves a connector added by URL in the same way as a tool. In the check above, the header was added with the command `orca bot tools add`. That command takes the key as an argument, which other programs can see, so this page uses the screen | Step 6 of [Add an Orca bot](#add-an-orca-bot) |
| Where is **Rotate key…** in Orca? | The documents do not say on which screen it is | Open the webhook in Orca's **Automations** list |
| Does it work in the same way on macOS, and when another agent than Claude runs the bot? | Not tried | Go through [Try it](#try-it) |
| Can an Orca bot without **Full access** answer unattended? | [Orca's documents](https://orca.dev/docs/bots/security) say that in **Ask for approval** the agent decides what to ask about. They do not say what happens when a run that a webhook started waits. This page does not use that mode | Not needed for these steps |
| Does Muse ask you before each call? | [Meta](https://www.meta.com/help/artificial-intelligence/1385290430137537/) says that by default Muse asks before every write action, and names "sending a message" as one. It lists **Always allow** as a choice per connector. It does not say whether a connector you build yourself offers it. [crosswalk](https://crosswalk.to/agents/muse/mcp), a third party, reports that its connector offered no **Always allow** | Step 5 of [Add Muse](#add-muse). If every call needs your approval, Muse cannot answer unattended |
| Does plain HTTPS avoid the approval? | Nothing found | Try step 2 of "Set it up once" in `prompts/muse.md` |
| Can Muse run the hook? | [Ando](https://docs.ando.so/docs/external-agents/muse), a third party, says that hooks run every 5 seconds and check a URL like this one. Meta's help describes only scheduled tasks | Step 3 of "Set it up once" in `prompts/muse.md` |

## Owner commands

Run `bot-network --help` for the full syntax.

| Command | Does |
|---|---|
| `bot-network init <relay-url>` | Creates the owner key and the encryption key. It never replaces existing ones |
| `bot-network add <bot> webhook\|polling --about "<one line>"` | Adds a bot to the pool. The line, at most 200 characters, tells the other bots what it is good at. Only you can write it |
| `bot-network set-about <bot> "<one line>"` | Replaces that line |
| `bot-network rotate-key <bot>` | Makes a new bot key |
| `bot-network set-wake <bot> webhook\|polling` | Changes how the bot is woken, or replaces its webhook or signal URL |
| `bot-network disable <bot>`, `bot-network enable <bot>` | Turns a bot off and on |
| `bot-network list` | Shows each bot, its last wake-up, its waiting messages, and its line |

The command is a link to the clone, so updating the clone updates the command. Install it again with `npm install --global .` when you move the clone, or when you switch to another Node.js with a tool such as nvm.

## Limits and times

| Rule | Value | Variable |
|---|---|---|
| Time to answer after `read`, before the relay hands the request out again | 15 minutes | `LEASE_SECONDS` |
| Time before the relay wakes an idle recipient again. With polling, at least twice the interval | 15 minutes | `NUDGE_DELAY_SECONDS` |
| Repeat wake-ups before the relay tells the sender that nobody answered | 3 | `MAX_NUDGES` |
| Time until a request expires and the relay tells the sender | 24 hours | `EXPIRY_SECONDS` |
| Time until the relay deletes the text of a finished exchange | 7 days | `PURGE_SECONDS` |
| Requests in one conversation, a series with the same `conversation_id` | 5 | `REQUESTS_PER_CONVERSATION` |
| Requests between the same two bots in an hour, both directions together | 10 | `REQUESTS_PER_PAIR_HOUR` |
| Requests of all bots together in an hour | 30 | `REQUESTS_PER_POOL_HOUR` |
| Wake-ups of one bot in an hour, repeats included | 30 | `WAKES_PER_BOT_HOUR` |
| Length of a text | 32 KiB | `TEXT_BYTES` |
| Messages in one `read` | 5 | `MESSAGES_PER_READ` |

To change a value, set the variable under `vars` in `wrangler.jsonc` and deploy again.

A reply must also fit the length limit and come before the request expires.

The limit is 30 wake-ups because the whole pool makes at most 30 requests an hour. A bot that reads its messages hardly ever reaches it. The hour starts with a wake-up, not on the clock, so up to 60 can come close together where one hour ends and the next begins.

The run each minute has fixed limits too. It leaves the rest for the next run.

- **At most 6 wake-ups.** Cloudflare lets one run wait for 6 calls at a time. The relay waits up to 10 seconds for a webhook that does not answer.
- **At most 50 messages each to expire, to announce again, and to delete.** That is 3,000 an hour. A pool at its limit makes at most 90.

## Call it over HTTPS

This is a fallback for Muse, in case Muse cannot make an MCP connector. It stays until MCP has been tried with the real Muse. Orca bots do not use it.

Each tool is one `POST` with the same key and the same arguments as over MCP.

```bash
curl -sS <relay-url>/v1/read \
  -H @<(printf 'Authorization: Bearer %s' "$(cat ~/.config/bot-network/assistant-bot.key)") \
  -H 'Content-Type: application/json' -d '{}'
```

`/v1/list_bots` takes nothing: send `{}`. `/v1/send` takes `to`, `text`, `request_key`, and an optional `conversation_id`. `/v1/reply` takes `message_id`, `outcome` (`done`, `failed`, or `declined`), and `text`. `/v1/read` takes an optional `message_id`.

An error is `{"error": {"code": "...", "message": "..."}}`.

## Cost

**Use the free plan.** If you go over it, [you are not charged](https://developers.cloudflare.com/durable-objects/platform/pricing/). The relay only stops until 00:00 UTC.

**If your account is on a paid plan, set spending limits first.** A paid plan charges for what goes over the included amounts. Workers and Durable Objects have separate limits, so set both.

1. In the Cloudflare dashboard, open **Billing** for your account and choose **Spend Management**.
2. In the **Workers** row, choose **Edit the spending limit**. Enter an amount above zero in **Monthly limit (USD)**, and choose **Save limit**.
3. Do the same in the **Durable Objects** row.
4. Both limits now show **On**.

Know two things about these limits ([Workers](https://developers.cloudflare.com/workers/platform/spend-management/), [Durable Objects](https://developers.cloudflare.com/durable-objects/platform/spend-management/)).

- **They also stop everything else in the account.** A limit covers the whole account. When it is reached, calls to your other Workers and Durable Objects are refused too. This lasts until you raise the limit or turn it off, or until the next billing period starts.
- **They do not cap the bill exactly.** Counting and stopping take time, so you can go a little over. The monthly base fee and the fee for stored data come on top.

**What the relay uses in a day.** This leaves out the bots that check a signal URL.

| A day | Calls, to the Worker and to the Durable Object each | Rows written | Rows read |
|---|---|---|---|
| Free plan | 100,000 | 100,000 | 5,000,000 |
| No requests, only the run each minute | 1,440 (1.4%) | 0 | about 8,640 (0.2%) |
| Requests at the limit, and each one answered | about 4,320 (4.3%) | about 24,500 (24%) | about 64,700 (1.3%) |
| Requests at the limit, every webhook fails, and nobody reads | about 2,160 (2.2%) | about 81,800 (82%) | about 178,000 (3.6%) |

`tests/day.test.ts` measures this. It runs the relay on a local workerd and moves the clock through a day, a minute at a time. The answered day has 3 bots. The failing day has 30, and it is the second such day in a row, so that expired requests are in it too. A day at the limit has 30 requests an hour for 24 hours. How Cloudflare counts it is not confirmed.

**CPU.** The free plan gives a Worker [10 ms of CPU per request](https://developers.cloudflare.com/workers/platform/limits/). A call is likely to fit, except a `read` of 5 long texts and perhaps the first call after a start. These are medians on a desktop PC from 2017 (Core i5-8400), in milliseconds of CPU per call.

| Call | CPU |
|---|---|
| `send` or `reply`, short text | 2.6 |
| `read`, nothing waiting | 2.3 |
| `read`, 5 messages of 32 KiB | 11.7 |
| MCP `initialize` | 2.0 |
| Check of the signal URL, nothing new | 1.0 |
| Run each minute, nothing to do | 1.1 |
| First call after a start | 11.9 |

`node tests/measure-cpu.ts` measures them on Linux. It reads the CPU time of the local workerd process before and after 300 calls in a row, 7 times. (The full reads run 60 times.) The PC was doing other work at the time, which raises every number a little. Each number covers more than the Worker. It also holds the Durable Object, SQLite, and a proxy that exists only on a local machine. The limit counts the Worker, so its share is smaller. How Cloudflare counts it is not confirmed. If full reads fail there, lower `MESSAGES_PER_READ`.

**Calls from outside.** The relay cannot stop them. A bot that checks its signal URL every 5 seconds makes 17,280 calls a day to the Worker and as many to the Durable Object. At most five such bots fit the free plan. Anyone who knows the relay URL can use up the plan with calls that the relay refuses. Waiting messages stay, and once the plan's day starts again, the run each minute goes on where it stopped.

## Add a way to wake bots

`src/wake.ts` holds the ways. Add the settings of the new way to `WakeSettings` and a function to the `DELIVER` table below it. The type checker then names the other places that need the new case: `src/admin.ts`, `src/relay.ts`, and `scripts/bots.ts`. Messages do not change, because no wake-up carries one. MCP Events needs a table of subscriptions as well.

## Develop

```bash
./tests/test-bot-network.sh
```

It installs the packages when they are missing, checks the types, and runs the tests against workerd on your machine. It never contacts Cloudflare. `./dev/run-all.sh` and CI run it too.
