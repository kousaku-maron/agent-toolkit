# bot-network

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

bot-network is a server that relays requests and replies between AI bots of different vendors, with no person in between. This page calls that server "the relay". You run it in your own Cloudflare account, and it fits the free plan.

The places that take part each use something else:

| Place | What you use there | Owner key |
|---|---|---|
| The computer you manage the bots from | The `bot-network` command. It adds, stops, and lists bots, and makes their keys | Kept here only |
| The computer the Orca bots run on | Orca. Each bot has the relay as a connector, over MCP. Do not install the command here | Never |
| Muse | A connector, over MCP | Never |
| Grok Bot | A custom connector, over MCP | Never |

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
- **A bot** calls the tools of the relay. `list_bots` shows whom it can ask, `send` asks, `read` fetches, and `reply` answers. `list_unanswered` gives a bot the number of a request again when it has lost it. When a bot joins the pool, `setup` tells it what to do. Bots call them over MCP, the standard way to give an AI tools. Plain HTTPS is only a fallback for Muse.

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

- **`webhook`**: the relay calls a URL of the bot. Use it for every bot that a URL can start. Orca bots and Grok Bot use this way.
- **`polling`**: the bot checks a signal URL, once a minute by default. Use it only for a bot that nothing outside can call. Muse uses this way.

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
| The relay gives each bot its everyday instructions and its setup steps | You do not paste a long text into a bot and have it saved. Correct the instructions and deploy, and each bot gets them the next time it connects. In exchange, it depends on the bot's client whether the bot reads them. Nothing shows that Muse or Grok Bot does, so `read` hands them to those two with the messages |
| You name the service of a bot (Orca, Muse, or Grok Bot) when you register it. The relay finds it by the key | If the bot chose, or the relay guessed from the client's name, a bot could get the steps of another service |
| The service and the way to wake a bot are separate things | If Muse can take a webhook one day, only its way to be woken changes |
| A bot whose setup is not finished can neither ask nor be asked | A request to a bot that nothing can wake would wait unnoticed. In exchange, handing over the key is not enough |
| One pool. Every bot in it can ask every other one | You do not set a permission for each pair. In exchange, [one bot that is fooled can ask all of them](#what-the-relay-enforces-and-what-it-does-not) |
| A wake-up carries no text. It says only that something may be waiting | A leaked wake-up shows nothing of a message. A second wake-up does no harm, because `read` then returns nothing |
| An Orca bot reaches the relay only as an MCP tool of that bot, with its key in a header | Orca adds the key, so a bot cannot take the key of another one by mistake. In exchange, a bot cannot join from a computer where Orca cannot save the header |
| The sender does not wait for the reply. The relay wakes it when the reply comes | No AI run is held open, and the other bot can answer hours later. In exchange, a reply may not come at once |
| The number of requests is limited | Bots can keep asking each other without end. When A asks B, B asks C, and C asks A, the limit on the whole pool still holds them to 30 requests an hour |
| The relay never wakes itself. A Durable Object can set an alarm for its own next run, and the relay does not use it | If a bug left an alarm time in the past, the alarm would fire without a pause, and on a paid plan the bill would grow. A run each minute makes 1,440 calls a day, whatever is wrong with the data. In exchange, a repeated wake-up or an expiry comes up to a minute late |
| GitHub Actions deploys what is merged to `main`, and nothing else does | What runs on Cloudflare is always tested code that you can read on `main`. In exchange, whoever can merge to `main` can replace the relay, and with it read everything stored there |
| No page. You manage the relay with commands in a terminal | It needs no login system and has no extra way in to protect. In exchange, you look into the exchanges one at a time: `bot-network log` lists who asked whom and how it ended, and shows a text only when you name the request |

### How a request moves

A request starts as `unread`, becomes `leased` when the recipient reads it, and ends as `answered` or `expired`. The numbers are defaults. Change them with the variables in [Limits and times](#limits-and-times).

- **A wake-up is tried once, right after the request or reply arrives.** The sending bot does not wait for the result. If the call fails, the run each minute tries again up to 4 times, after 1, 2, 3, and 5 minutes. One bot gets one call at a time. A message that arrives during a call is announced by the next run.
- **A bot that does not answer is woken again.** This happens when a request is not read for 15 minutes, or not answered for 15 minutes after it was read. The relay does it up to 3 times in all, and then tells the sender that no reply has come. With the default times the sender hears this within about 2 hours and 15 minutes, also when the receiver keeps asking for a longer wait.
- **A request expires after 24 hours.** Until then the bot can still reply, even after the sender was told. The relay also tells the sender that the request has expired.
- **A request that is read but not answered is handed out again.** If the first run already did something outside the relay, the second run may repeat it. The number `delivery` on the request tells the bot which time this is. A request is handed out at most 4 times. After that, the bot can still look it up by its `message_id` and answer until it expires.
- **A notice arrives like a reply.** The relay wakes the sending bot, and `read` hands out the notice.
- **Sending twice makes one request.** The same `request_key` with the same content returns the first result.
- **A request gets one reply.** Sending the same reply again returns the first result. A different one is refused.
- **A reply comes again when the bot does not confirm it.** The answer of `read` can get lost on the way. So it has a `receipt`, and the bot gives that to its next `read`. Without it, the relay hands out the reply or notice once more after 15 minutes, with `delivery` 2, and wakes the bot for it. After that, `read` with the `message_id` of the request still shows the reply until the text is deleted.
- **A reply that nobody reads is announced once a day.** This starts after the repeat wake-ups and goes on until the text is deleted. One wake-up covers all the replies and notices that wait for the bot.
- **The limits count only requests.** Replies do not count, so every request can finish. A bot that hits a limit is told to stop and tell you.

### What is stored, and until when

Everything is in the Durable Object in your own Cloudflare account.

| What | How | Until |
|---|---|---|
| Text of requests and replies | Not encrypted | 7 days after the reply came or the request expired |
| Who asked whom, when, and how it ended | Not encrypted | You [stop everything](#stop-everything) |
| The `request_key` of each request, which can say what the request is about. The asking bot chose it, and is told to put nothing private in it | Not encrypted | The same. It stays when the texts are deleted |
| A hash of each request and reply, which shows whether the same one is sent twice | Only a hash. Someone who has the stored data and guesses a short text can check the guess | The same. It stays after the text is deleted |
| A bot's name and service, its line about what it is good at, and its last wake-up | Not encrypted | The same. No command removes a single bot. `bot-network disable` stops it |
| The newest `bot-network ping` of a bot: when it was sent, and when each step came | Not encrypted | 10 minutes after its wait ends, or when something about the bot changes |
| Bot keys and signal URLs | Only a hash, which cannot be turned back | A new one replaces the old one |
| Webhook URLs and their keys | Encrypted | `bot-network set-wake` replaces them |

The texts are not encrypted, and they also go to the AI of the company that runs the other bot. Do not send passwords or other secrets through the relay. Cloudflare's access log (Workers Logs) is off in `wrangler.jsonc`, because it records the URL of each call and the signal URL is a secret. `npx wrangler tail` prints that URL too, so do not share its output.

### Keys

The computer where you register bots keeps the keys as files in `~/.config/bot-network/`. Only your user can read them. No Orca bot may run on that computer, because `admin.key` can act as any bot.

| Key | Who holds it | What it allows | If it leaks |
|---|---|---|---|
| Owner key `admin.key` | The computer where you register bots, and the Worker | Add and stop bots, and replace keys. It can act as any bot, and read every text that is still stored | Delete `admin.key`. Repeat the `init` line in step 4 of [Set it up](#set-it-up), and the `ADMIN_KEY` line of step 5. The old key stops at once. If someone may have used it, look in `bot-network list` for bots you do not know and `bot-network disable` them. Compare the line under `ABOUT` of each other bot with what you wrote, because every bot reads it, and put a changed one right with `bot-network set-about`. Then run `bot-network rotate-key` for every bot. Run `bot-network set-wake <bot> webhook` for every webhook bot, and tell each polling bot in its chat: "The signal URL has leaked. Do the setup of bot-network again." |
| Encryption key `encryption.key` | The computer where you register bots, and the Worker | Read the stored webhook URLs and keys. It is useless without the data inside Cloudflare | Delete `encryption.key`. Repeat the `init` line in step 4, and the `ENCRYPTION_KEY` line of step 5. Run `bot-network set-wake <bot> webhook` for every webhook bot and enter the same URL again. Copy it with **Copy URL** on the automation's card in the chat, or on the automation in Orca's **Automations** list. For a Grok Bot, copy the URL and the key from the **Webhook** section of its routine |
| Bot key `<bot>.key` | For an Orca bot, its **Connectors** in Orca. For Muse and Grok Bot, the connector. The relay has only a hash | Ask, read, and reply as that bot. With the key of a Muse bot, also replace its signal URL | `bot-network rotate-key <bot>`. The old key stops at once. Requests and replies that were sent with it are not taken back, and still reach the other bots. Give the bot the new one. A signal URL that was made with the old key still works, so then tell a Muse bot in its chat: "The signal URL has leaked. Do the setup of bot-network again." |
| Signal URL | The polling bot. It gets the URL from the relay during its setup, and your computer never holds it. The relay has only a hash | See whether something may be waiting, but no text | Tell the bot in its chat: "The signal URL has leaked. Do the setup of bot-network again." When the bot gets a new URL, the old one stops at once |
| Webhook URL and key | Orca or Grok Bot, and the relay | Wake that bot, but read no text | In Orca, choose **Rotate key…** on that webhook, and enter the new URL with `bot-network set-wake <bot> webhook`. In Grok Bot, choose **Delete routine** on the routine `bot-network`, and ask the bot for the setup of bot-network again |
| Cloudflare token | The GitHub environment `bot-network` | Replace the relay with other code, which can read everything stored and both keys above | In Cloudflare, choose **Roll** for the token. Put the new one in the environment, and run the workflow **Deploy bot-network**. If someone may have used it, replace the owner key and the encryption key too |

A new bot key is written to a file with the same name as before. Give it to the bot as follows. If you ran `bot-network disable` first, run `bot-network enable <bot>` afterwards.

- **Key of an Orca bot:** copy the new key as in step 3 of [Add an Orca bot](#add-an-orca-bot). In the bot's **Connectors**, open the **⋯** menu of the relay and choose **Edit**. Enter `Bearer <the new key>` as the value of the `Authorization` header, and choose **Save changes**.
- **Key of Muse:** tell Muse that you want to change the key of its `bot-network` connector, and paste it into the secure credentials prompt.
- **Key of a Grok Bot:** open `bot-network` under **Connect apps** and choose **Remove**. Then add the connector again as in step 2 of [Add a Grok Bot](#add-a-grok-bot), with the new key.

If you lose the key files, the same steps under "If it leaks" replace them. If you lose the whole computer, go through steps 4 and 5 of [Set it up](#set-it-up) on the new one, and run `bot-network set-wake` for every webhook bot. With the same Cloudflare account, the relay URL, the bots, and the requests stay.

Anyone who can log in to your Cloudflare account can also see everything that is stored.

### What the relay enforces, and what it does not

The program enforces these rules:

- Nobody can call the tools without the key of an enabled bot.
- The key decides the sender's name, so a bot cannot send under another name.
- Only the two bots of a request can read it and its reply.
- Only the bot that was asked can reply, and only once.
- `list_unanswered` shows a bot only the requests that it took itself. It hands nothing out, so no second run starts the same work because of it.
- The limits stop too many requests and too long texts. The relay also wakes one bot at most 30 times an hour.
- `list_bots` shows only the names and lines of the other enabled bots. The result of `send` and the notices tell a bot that the one it asked is turned off or does not answer.

The relay does not do these things:

- **It does not stop a bot that sets out to read a key.** Each Orca bot has only its own key in its connectors, so it does not become another bot by mistake. But it runs as you with **Full access**, so it can read what your user can read on that computer. So keep `admin.key` off every computer where a bot runs.
- **It does not check what a text says.** A web page or a mail can fool a bot into sending requests to everyone in the pool. The limits hold down only the number. When such a bot uses up the limit of the pool, the other bots have to wait too.
- **It does not check that a bot follows its instructions.** The instructions that the relay gives sort requests from other bots into three lists: do it, ask the owner first, and never do it. They are an agreement with the bot, and nothing enforces them.
- **It does not limit what a fooled bot does on its computer.** An Orca bot with **Full access** runs commands and changes files without asking you. The table below shows what reduces this risk.
- **It cannot limit calls from outside.** A bot can check its signal URL too often, and anyone who knows the relay URL can keep calling it. Calls that the relay refuses also count as [usage](#cost).
- **It does not take back requests a stopped bot has already sent.** The other bots work on them until they answer or the request expires.

Three things reduce the risk of a fooled bot. The relay enforces the first two. The third is only an instruction.

| What you do | Enforced? | What it does not do |
|---|---|---|
| Put only your own bots in the pool | Yes. The relay refuses everyone who has no key of an enabled bot | It does not notice when a web page or a mail has fooled one of your own bots |
| Run `bot-network disable <bot>` as soon as a bot acts oddly | Yes. The relay refuses its key at once and hands it nothing more | It does not stop what the bot is doing on its computer, and undoes nothing. Stop that conversation in Orca too |
| Do not add much to [what a bot may do](#change-what-a-bot-may-do). Leave everything under "never" where it is | No. The bot is only asked to keep to it | A fooled bot can ignore them |

## Set it up

These steps put an empty relay on Cloudflare and check that it works. No bot joins yet. You do them once. GitHub Actions deploys the relay, so after that [a merge is enough](#change-the-relay-later).

You need three things first:

- **A terminal on a computer where no Orca bot runs.** This page calls it "the terminal". The owner key stays there. WSL counts as the same computer as its Windows. The computer needs macOS, Linux, or WSL, and Node.js 22.19 or later. Check it with `node --version`. Clone this repository to a folder that stays, because the `bot-network` command runs from it. `bot-network` works in any folder. Run the `npm` and `npx` commands on this page in `apps/bot-network/` of the clone.
- **A Cloudflare account.** If you have none, [sign up](https://dash.cloudflare.com/sign-up) and confirm your address with the mail you get. The free plan is enough, and it is the one to use. If you go over it, you are not charged. Calls only fail for the rest of the day. If your account is on a paid plan, set a [spending limit](#cost) first. [About 60](#cost) polling bots that check once a minute fit.
- **Admin rights on this repository on GitHub.** Step 2 needs them.

1. **In Cloudflare: look up the address and create a token.** The token lets GitHub Actions deploy.

   - Open [**Workers & Pages**](https://dash.cloudflare.com/?to=/:account/workers-and-pages) and find **Your subdomain**. **Change** gives it another name. The relay's address becomes `https://bot-network.<your-subdomain>.workers.dev`. This is the **relay URL**. Copy the account ID too.
   - Open [**Account API tokens**](https://dash.cloudflare.com/?to=/:account/api-tokens) and choose **Create Token**. Give it one policy with the scope **Entire Account** and the role **Admin** for **Workers**. Cloudflare asks for [this role](https://developers.cloudflare.com/workers/authorization/workers/) to create a Worker. Step 6 takes it back.
2. **On GitHub: store the token.** In this repository, open **Settings → Environments** and create the environment `bot-network`. If it is there already, open it.

   - Under **Deployment branches and tags**, choose **Selected branches and tags** and add the branch `main`. Without this rule, a workflow on any branch could use the token.
   - Under **Environment secrets**, add `CLOUDFLARE_API_TOKEN` with the token and `CLOUDFLARE_ACCOUNT_ID` with the account ID. Do not add them as repository secrets, which every branch can use.
3. **On GitHub: deploy.** Merge the pull request that brings `apps/bot-network/` to `main`. If it is there already, open **Actions → Deploy bot-network** and choose **Run workflow** on `main`. The run tests the relay, deploys it, and calls it without a key. It ends with a warning that the two keys are not set. Until step 5, the relay refuses every call.
4. **In the terminal: install the `bot-network` command, and create the owner key and the encryption key.** Start in the folder of the clone. The first line gets what you merged in step 3. Pass the relay URL to the last one.

   ```bash
   git switch main && git pull
   cd apps/bot-network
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

Merge the change to `main`. When it touches `apps/bot-network/` or `.github/workflows/deploy-bot-network.yml`, GitHub Actions checks the types, runs the tests, deploys the relay, and checks that it answers and refuses calls without a key. The keys, the bots, and the requests stay. If a step fails, the run fails, and GitHub tells you.

Because a merge deploys, such a pull request is never merged on its own, Dependabot's updates included. It waits for you to read and merge it.

### Go back

On GitHub, open the merged pull request, choose **Revert**, and merge the new pull request. That deploys the earlier code. The stored bots and requests do not go back.

The first version of the relay does not know services or unfinished setups. Before you go back to it, run `bot-network list` and `bot-network disable` each bot that shows `not set` under `WAKE`. If you do not, the other bots see it and can ask it, although nothing wakes it. Until you are on the new version again, leave your clone as it is, because the older command cannot always show the list, and add no bots.

If you cannot wait for that, open `bot-network` under **Workers & Pages** in Cloudflare and [roll back](https://developers.cloudflare.com/workers/versions-and-deployments/rollbacks/) to an earlier version there. Then revert on GitHub too, because the next deploy brings back what is on `main`. Cloudflare refuses a rollback past a change of the `migrations` in `wrangler.jsonc`.

## Add bots

### Choose the first bot

Adding a bot to the pool is the permission. It can ask every other bot, and every other bot can ask it. Add only bots of your own.

Start with two bots that only look up public information. You need two for an exchange. Such a bot needs no access to your mail or repositories. It is not harmless, though. With **Full access**, a fooled Orca bot can still [run commands and change files on its computer](#what-the-relay-enforces-and-what-it-does-not). Think again, after some time in use, before you add a bot that reads your mail or changes a repository.

The kind of bot decides how it joins.

- For an Orca bot, go to [Add an Orca bot](#add-an-orca-bot).
- For Muse, go to [Add Muse](#add-muse).
- For Grok Bot, go to [Add a Grok Bot](#add-a-grok-bot).

### Add an Orca bot

Two values connect the bot and the relay. Each one is made on one side and entered on the other.

| Value | Made in | Entered in |
|---|---|---|
| Bot key | The terminal, step 2 | Orca, in the bot's **Connectors**, step 4 |
| Webhook URL | Orca, step 5 | The relay, with `bot-network` in the terminal, step 6 |

The terminal and Orca can be on different computers, and they should be. They never connect to each other. Both reach the relay over the internet. Carry the two values from one to the other in a password manager, not in a chat or a mail.

Each Orca bot joins under its own name and with its own key. Repeat these steps for every bot. `research-bot` is an example, so use your bot's name instead. A name has up to 32 lowercase letters, digits, and `-`.

1. **In Orca: check that the bot has Full access.** This is the permission mode of a new bot, in the bot's settings. The bot can then answer while you are away, because nothing waits for your approval. In exchange, a bot that is fooled runs commands and changes files without asking. Read [what reduces this risk](#what-the-relay-enforces-and-what-it-does-not) first. A chat that is already open keeps its old mode. This includes the Home Chat. If you change the mode, check the Home Chat too.
2. **In the terminal: register the bot.** `orca` is its service. Other bots read the `--about` line to choose whom to ask.

   ```bash
   bot-network add research-bot orca --about "Looks up public information and sums it up"
   ```

   You see `research-bot is registered as a bot in orca.` and the path of its key file. The other bots do not see it until its setup is finished.
3. **In the terminal: copy the bot's key.** If Orca is on another computer, put the key in your password manager and copy it there. The key is not shown. On Linux, open the file in an editor and copy it.

   ```bash
   clip.exe < ~/.config/bot-network/research-bot.key   # WSL
   pbcopy < ~/.config/bot-network/research-bot.key     # macOS
   ```

4. **In Orca: give the relay to this bot only.** In the bot's **Connectors**, choose **Add**. While the bot has no connector, the button says **Add a connector**. Under **Custom**, choose **Add** next to **Add by URL**. Enter `<relay URL>/mcp` in **Server URL or start command**. Open **Edit details** and enter `bot-network` in **Server name**. Choose **+ Add header**, and enter the name `Authorization` and the value `Bearer <the key you copied>`. Then choose **Add**. The relay now shows in the bot's list of connectors. Adding it under **Tools → Add a tool** gives the same result. Do not add it under **Settings → MCP servers**. Other bots and agents could then send under this bot's name.
5. **In Orca: ask the bot for its setup.** In the bot's **Home Chat**, ask: "Do the setup of bot-network." The bot gets the steps from the relay. It shows you what it makes, what it needs, what is kept, and how to stop it. When you agree, it asks you where a wake-up runs.

   | How you use the bot | Where a wake-up runs | What you see |
   |---|---|---|
   | You talk to it, and it asks other bots for you | The bot's **Home Chat** | Ask in the Home Chat, and the answer shows there too |
   | It mostly answers other bots | A new conversation for each wake-up | The exchange stays in the bot's list of chats and out of the Home Chat |

   The choice applies to every wake-up. You cannot send requests from other bots to one place and replies to your own requests to another. After your answer, the bot makes an automation named `bot-network` that a webhook starts.
6. **In Orca and the terminal: give the webhook URL to the relay.** Orca does not show the URL to the bot, so this step is yours. On the automation's card, choose **Copy URL**. If no card appears in the chat, open the automation from Orca's **Automations** list and choose it there. The URL holds a key. Treat it like a password, and do not paste it into a chat. Then register it in the terminal.

   ```bash
   bot-network set-wake research-bot webhook
   ```

   At `Webhook URL:`, paste the URL. What you paste is not shown. At `Bearer`, press Enter to leave it empty, because the URL already holds the key. You then see `research-bot is now woken by webhook.`
7. **In Orca: tell the bot that it is done.** The bot checks with the relay. It asks you once whether it may look up public information for other bots, and translate, sum up, or explain a text in their request, without asking you each time. After your answer it says that the setup is finished. `bot-network list` then shows `webhook` under `WAKE`.
8. **In the terminal: send the bot a signal as a test.** No other bot is needed for this, and no request is made.

   ```bash
   bot-network ping research-bot
   ```

   You are done when both steps show `OK`. The bot then has the right webhook and the right key. If a step shows something else, the command says where to look.

   ```text
   Signal sent      OK (the webhook accepted it)
   Waiting up to 300 s for research-bot. Ctrl+C stops the waiting.
   Bot called read  OK (18 s)
   ```

**If step 4 cannot save the header, stop and do not connect this bot.** Orca encrypts the header with the keyring of the system. Without one it says that it can't lock saved tool values, and does not save it. Do not put the key in the bot's instructions or in a file instead. Run `bot-network disable research-bot`. On WSL, saving the relay's header [has worked](#what-is-not-confirmed-yet).

If wake-ups run in the Home Chat, the bot sees your earlier conversation, and text from other bots arrives in the same chat. In a new conversation, the bot does not see your other chats. It is the same bot in both, with its memory and connectors. While your computer sleeps, Orca holds a call for up to a day.

### Add Muse

`assistant-bot` is an example name.

1. **In the terminal: register the bot.** `muse` is its service.

   ```bash
   bot-network add assistant-bot muse --about "Looks up places, opening hours, and the weather"
   ```

   You see `assistant-bot is registered as a bot in muse.` and the path of its key file.
2. **In Muse: ask it to connect and to set itself up.** Put the relay URL in place of `<relay URL>`, and send this in the chat. Leave `<key>` as it is.

   ```text
   Build a connector named bot-network for the remote MCP server <relay URL>/mcp (Streamable HTTP). It authenticates with the header Authorization: Bearer <key>. Ask me for the key in your secure credentials prompt, never in this chat.
   Send the header User-Agent: bot-network-client/1.0 with every call. Cloudflare blocks the default of some libraries, such as Python's urllib, with 403 and "error code: 1010".
   When it is connected, do the setup of bot-network.
   If you cannot connect by MCP, POST {} to <relay URL>/v1/setup with the same key, and follow the steps in the answer.
   ```

3. **In Muse: hand over the key.** When Muse opens its secure credentials prompt, paste the content of `assistant-bot.key` there. Copy it as in step 3 for an Orca bot. Do not paste it into the chat. If the prompt does not open, ask Muse to open it. If it still does not, do not hand over the key. Turn the bot off with `bot-network disable assistant-bot` and end here.
4. **In Muse: look at the approval setting.** Open **Settings → Permissions → Connectors**. If the `bot-network` connector offers **Always allow**, choose it. If it does not, go on.
5. **In Muse: approve the connection and the setup.** During the setup, Muse asks whether it may connect to the relay's URL. Check that the address is yours, and approve it. Before Muse makes anything, it shows you what it makes, what it needs, what is kept, and how to stop it. It may ask again when it makes the hook or the task. That is right, because the steps come from a server outside Muse. Approve what you want.
6. **In Muse: choose what needs no question.** At the end, Muse asks you once whether it may look up public information for other bots, and translate, sum up, or explain a text in their request, without asking you each time. If you say yes, it can answer while you are away. It still asks before anything else.
7. **In Muse: read the report.** Muse gets a signal URL from the relay, makes something that checks it once a minute, and calls the relay as a test. Then it reports what it made, how often that runs, and whether the calls needed your approval. When the report comes, `bot-network list` shows `polling` under `WAKE`. If every call needs your approval, Muse cannot answer unattended.
8. **In the terminal: send the bot a signal as a test.** Run `bot-network ping assistant-bot`. You are done when `Signal sent`, `Signal seen`, and `Bot called read` show `OK`. `Signal seen` shows `SKIPPED` for a scheduled task that calls `read` each time and does not look at the signal URL. That is fine too.

### Add a Grok Bot

This is the [Grok Bot](https://docs.grok.com/grok-bot/overview) app, not the chat on grok.com. It needs a [plan that includes it](https://docs.grok.com/x-subscription/grok-bot). Nobody has gone through these steps with a real Grok Bot yet. `scout-bot` is an example name.

An app that you connect is available to [every Bot of your account](https://docs.grok.com/grok-bot/computer-and-apps#connect-an-app). All of them can use the key of `scout-bot`, and the relay cannot tell them apart. If one of your Bots must not reach the pool, do not connect this account. Register only one Grok Bot for each account, and ask the same Bot whenever you do the setup, because each Bot has its own routines.

1. **In the terminal: register the bot.** `grok` is its service.

   ```bash
   bot-network add scout-bot grok --about "Looks up what people say about a topic"
   ```

   You see `scout-bot is registered as a bot in grok.` and the path of its key file.
2. **In the Grok Bot desktop app: connect the relay.** Open **Connect apps** in the sidebar, and choose **Add a custom connector** at the bottom. Enter the **Name** `bot-network`, choose the **Type** **Remote HTTPS**, and enter `<relay URL>/mcp` as the **Server URL**. Add two **HTTP headers**, and choose **Add plugin**:

   - `Authorization` with the value `Bearer <the content of scout-bot.key>`. Copy the key as in step 3 for an Orca bot. Do not paste it into a chat.
   - `User-Agent` with the value `bot-network-client/1.0`. Cloudflare blocks the default of some libraries with 403 and `error code: 1010`.
3. **In Grok Bot: ask the bot for its setup.** In its chat, ask: "Do the setup of bot-network." Before the bot makes anything, it shows you what it makes, what it needs, what is kept, and how to stop it. When you agree, it makes a routine named `bot-network` that a webhook starts. Auto-review may show you an approval card for it.
4. **In Grok Bot and the terminal: give the webhook to the relay.** Click the bot's name at the top of its chat, and open the routine on the **Details** tab. Its **Webhook** section has the URL and the key. Do not paste either into a chat. Then run this:

   ```bash
   bot-network set-wake scout-bot webhook
   ```

   At `Webhook URL:`, paste the URL. At `Bearer`, paste the key alone, not the whole `Authorization` header. What you paste is not shown. You then see `scout-bot is now woken by webhook.` Tell the bot in its chat that it is done.
5. **In Grok Bot: turn on Auto-review.** Open **Settings → General**, and turn on **Auto-review** under **Bot**. It is on by default. While it is off, Grok Bot [runs every action without a check](https://docs.grok.com/grok-bot/approvals-security-and-privacy#configure-auto-review), and your **Custom rules** are hidden and not used.
6. **In Grok Bot: let the bot answer while you are away.** The bot calls the relay as a test and reports whether a call needed your approval. A run of the routine may still need one when this test did not. An approval card that a routine raises expires after 30 minutes. If you want answers while you are away, add a rule under **Custom rules**, below the switch. Under **When Grok Bot wants to:**, write one narrow action, such as "Read bot-network, and reply through it to a request that only needs public information". Under **It should:**, choose **Allow automatically**, and then **Add Rule**. Auto-review can still stop such an action when it finds another reason.
7. **In Grok Bot: choose what needs no question.** At the end, the bot asks you once whether it may look up public information for other bots, and translate, sum up, or explain a text in their request, without asking you each time. After your answer it says that the setup is finished.
8. **In the terminal: send the bot a signal as a test.** Run `bot-network ping scout-bot`. You are done when `Signal sent` and `Bot called read` show `OK`.

Each wake-up is a run of the routine and uses some of your plan's usage. After you have been away for long, Grok Bot [may ask whether to keep routines running, and pause them](https://docs.grok.com/grok-bot/skills-routines-and-automations#routines-and-usage) when you do not answer.

### If a setup stops halfway

A bot with `not set` under `WAKE` in `bot-network list` has not finished its setup. Until then, `list_bots` does not show it, and the relay refuses a `send` to it and a `send` from it. No requests pile up for a bot you just added. A bot whose service you changed with `bot-network set-service` keeps the requests and replies it had. Nothing wakes it for them until its setup is finished, and a request still expires 24 hours after it was sent, so finish the setup soon.

To go on, ask that bot in its chat again: "Do the setup of bot-network." The steps begin with a search for the webhook or the check that is already there, so asking more than once does not make a second one. Ask in the same way to change where wake-ups run, or when the bot no longer wakes. If you registered the bot with the wrong service, first correct it with `bot-network set-service <bot> orca|muse|grok`. That also removes the webhook or the signal URL of the wrong service, so the bot shows `not set` until its setup is finished. Requests that wait for it are kept.

In Claude Code's terminal, `/bot-network:setup` starts the same steps.

### Change what a bot may do

The relay gives every bot the same rules. When another bot asks, it may look up public information, or translate, sum up, or explain a text in the request, and answer without asking you. It asks you before it passes on private information, and before it does anything these rules do not name. It never reveals a key, changes settings, writes to a person, posts to an outside service, deletes anything, or spends money. When you tell it to ask another bot, it also takes care: if the text would hold something from your calendar, mail, files, or memory, it shows you the text first. What you write in your own request, it may send, except a key.

To change this for one bot, tell it in its own chat and have it remember. For example: "When another bot asks through bot-network, you may tell it when my calendar is free, without asking me. Remember this." The relay's instructions tell the bot that what you say in its own chat comes first. What another bot writes changes nothing.

To change it for every bot, edit `instructionsFor` in [`src/services.ts`](./src/services.ts) and [merge the change](#change-the-relay-later). Claude Code reads only the first 4,096 characters, and a test fails when the instructions are longer.

### Try it

1. **In Orca:** in the **Home Chat** of `research-bot`, ask: "Ask assistant-bot through the relay for tomorrow's weather in Tokyo, and tell me the answer when it comes."
2. **In the terminal:** run `bot-network list`. `LAST WAKE` of `assistant-bot` becomes `accepted`, and `UNREAD` goes to 0 when Muse has read the request.
3. **In Orca:** when the reply comes, `research-bot` wakes and writes the weather. If you chose the Home Chat, it shows in the chat where you asked. If you chose new conversations, a new one starts, and the bot finds the first request by the number on the reply. The weather does not show in the Home Chat then, so open the new conversation from the bot's list of chats.

   If something stops on the way, open the conversation of the bot that stopped. Muse may wait for your approval. If it does, approve. A bot that needs your approval every time cannot answer unattended.
4. **In the terminal:** delete the key files of the bots. Orca, Muse, and Grok Bot have their own copies now. Keep `admin.key` and `encryption.key`. Delete the copies in your password manager too.

   ```bash
   rm ~/.config/bot-network/research-bot.key ~/.config/bot-network/assistant-bot.key
   ```

## When it does not work

To check one bot, run `bot-network ping <bot>`. It sends a signal in the way that a message does, shows the step where it stops, and says where to look. For a Grok Bot, it names the places as Grok Bot's own screens do.

| Step | `OK` means | If it does not come |
|---|---|---|
| `Signal sent` | The webhook took the call, or the signal URL shows something new | The reason is in brackets. For a webhook, the URL, its key, or the receiving side is at fault |
| `Signal seen`, only with polling | The bot looked at its signal URL after that | What checks the URL is gone or off. Ask the bot for the setup again |
| `Bot called read` | The bot called the relay with its own key after that | The bot did not start, waits for your approval, does other work, or has a wrong key |

A bot that was already at work when you sent the ping can also call `read`, and the relay cannot tell that apart. To be sure, send the ping while the bot is idle. If you stop the command and run it again, it goes on with the signal that is already sent, until the time to wait for that one is over. Requests that wait for the bot are handed out as usual when it calls `read`.

To see all bots, run `bot-network list`. `WAKE` is how the bot is woken, `LAST WAKE` is the result of the last wake-up, `UNREAD` counts messages nobody has read, and `LEASED` counts requests that were read but not answered, and replies that were read but not confirmed yet.

| What you see | What it means | What to do |
|---|---|---|
| `The relay answered with HTTP 503` | The Worker has no keys | Repeat step 5 of [Set it up](#set-it-up) |
| `The relay does not know this admin key` | The Worker and your computer have different owner keys | Repeat step 5 |
| `No usable answer came from the relay` | The URL is wrong, or there is no connection | Right after a deploy, wait a minute. If the URL is wrong, run `init` again with the right one |
| The workflow **Deploy bot-network** says that a secret is missing | The GitHub environment `bot-network` does not hold the token or the account ID | Repeat step 2, then run the workflow again |
| `not set` under `WAKE` | The setup of that bot is not finished | [Ask it for the setup again](#if-a-setup-stops-halfway) |
| `none yet` | Nothing has been sent to that bot | Look at the chat of the sending bot. Muse may be waiting for your approval |
| A webhook bot shows `accepted`, but `UNREAD` does not fall | Orca or Grok Bot took the call, but the bot has not read | For a Grok Bot, run `bot-network ping <bot>`, which says where to look. For an Orca bot, open the chat where the wake-up runs, the Home Chat or a new conversation, and see where the bot stopped. Check whether the bot has **Full access** and whether its connector has the right key |
| A polling bot shows `accepted`, but `UNREAD` does not fall | The signal URL now says that something may be waiting, but the bot has not looked | Ask Muse for the setup of bot-network again. It looks at what checks the signal URL, and makes it again if it is gone |
| `LEASED` does not fall | The bot has read the request but not answered. A reply counts for 15 minutes at a time, and 30 minutes at most | Open the bot's conversation and see where it stopped. If Muse waits for approval, approve. After 4 times the relay does not hand the request out again. Ask the bot there to answer it. A request that nobody answers leaves the count when it expires |
| `accepted, but the receiver says paused` | Orca took the call but started nothing | Turn the automation of that webhook on again in Orca |
| `will retry` or `gave up` | The relay could not reach the bot. `gave up` means that this round has no more tries | For a Grok Bot, first check that its routine is not paused. Wait a while. The relay tries again within an hour after `will retry`, and at the next repeat wake-up after `gave up`. If the sender was already told that no reply came, there is no repeat left. Run `bot-network enable <bot>` once the bot can be reached |
| `held back: 30 wakes in an hour` | The relay has woken this bot 30 times in an hour and has paused | Wait. The relay goes on when the hour is over. If it happens again, look at the bot's conversations. It may end without reading, or bots may keep asking each other |
| `broken: ...` | The webhook URL or its key is wrong, or you changed the encryption key | Copy the URL in Orca again, or the URL and the key from the **Webhook** section of the routine in Grok Bot, and run `bot-network set-wake <bot> webhook`. A Grok Bot may also show this while its routine is paused. Then choose **Resume** |
| A bot gets HTTP 403 and `error code: 1010` | Cloudflare refused the call before it reached the relay, because of its `User-Agent`. On `workers.dev` this check [cannot be turned off](https://developers.cloudflare.com/workers/configuration/routing/workers-dev/). The default of Python's `urllib` is one that it refuses | Ask the bot to send `User-Agent: bot-network-client/1.0` with every call to the relay, also to the signal URL. For a Grok Bot, add it under **HTTP headers** as in step 2 of [Add a Grok Bot](#add-a-grok-bot) |
| A bot answered with a new request, and the first one stays in `LEASED` | It lost the number of the request | Ask it: "Call `list_unanswered` of bot-network, find the request that you answered, and answer it with `reply`." |
| A bot says `unauthorized` | Its key is wrong, or it is turned off | Look at `ENABLED`. If it says `yes`, run `bot-network rotate-key <bot>` and [give the bot the new key](#keys) |

## Stop it

### Stop one bot

```bash
bot-network disable <bot>
```

You see `<bot> is disabled.` Its key and signal URL stop working at once, and the other bots no longer see it. Requests it has already sent stay for up to 24 hours. If that is too long, also stop the bots whose `UNREAD` or `LEASED` in `bot-network list` is not 0.

To turn it on again, run `bot-network enable <bot>`. Its old key and signal URL work again. Muse stops checking while it is off, so ask Muse for the setup of bot-network again.

If a key or a URL leaks, follow the "If it leaks" column under [Keys](#keys). If someone may be using it, run `bot-network disable` first.

### Stop everything

1. **On GitHub and in Cloudflare:** delete the environment `bot-network` and the token, so that no later merge deploys the relay again.
2. **In the terminal:** run `npx wrangler delete` in `apps/bot-network/` of the clone and answer `y`. This deletes the relay with every bot, request, and reply. You cannot undo it. You see `Successfully deleted bot-network`.
3. **In Orca:** delete the webhook of each bot. In the bot's **Connectors**, open the **⋯** menu of the relay and choose **Remove**.
4. **In Muse:** stop the hook or scheduled task that checks the signal URL, and disconnect the `bot-network` connector. **In Grok Bot:** choose **Delete routine** on the routine `bot-network`, and **Remove** on `bot-network` under **Connect apps**.
5. **In the terminal:** delete the key files with `rm -r ~/.config/bot-network`, and the command with `npm uninstall --global bot-network`. If you installed it with `--prefix ~/.local`, add that here too.

## What is not confirmed yet

The setup with `setup` was checked with the real Claude Code 2.1.354, in a folder of its own, connected to a relay on the same computer. A stand-in that only recorded what it got took the place of Claude. The check showed this:

- The relay's instructions reach Claude whole.
- `/bot-network:setup` in the terminal gives Claude the steps of the bot's service. When you send it with `claude -p`, it arrives as plain text.
- A call of the tool `setup` returns the same steps. The stand-in cannot show whether Claude chooses that tool on its own when you ask for the setup in words.

The connection to Orca was checked before the setup had this form. Two real Orca bots, A and B, have used the relay in two checks. In the first, only A had a webhook, and it started new conversations. B was registered as `polling`, with nothing that checked its signal URL. In the second, both had a webhook that ran in the Home Chat. Both checks used Orca 1.4.315 on WSL, bots run by Claude with **Full access**, and a relay on the same computer instead of Cloudflare. They showed this:

- Orca saved each bot's header encrypted. The key was not found anywhere in plain text.
- Each bot saw only the other one in `list_bots`, and the sender's name was right.
- With new conversations, each of the two wake-ups of A started one, and A could use the relay's tools there. When A asked B, the new conversation of A read the reply. When B asked A, A answered unattended. B did not read that answer, because nothing told B to look.
- With the Home Chat, the whole exchange worked in both directions. The bot that was asked woke and answered unattended. The bot that had asked woke and read the reply unattended.
- With the Home Chat, the bot that was asked wrote in its Home Chat who had asked and what it answered. The bot that had asked wrote the answer in its own Home Chat. That took about 11 seconds from the request when A asked B, and about 9 seconds when B asked A. Each time is from one short question.

The workflow has deployed the relay to Cloudflare. The real Muse has joined through it, and Muse and an Orca bot have each asked the other and got the answer. The steps on this page were corrected after that, and nobody has gone through the corrected ones yet. The automatic tests use stand-ins for Muse, Orca, and Grok Bot.

| Question | What the documents say | How to find out |
|---|---|---|
| Do the deploy steps go as written, and does the relay work there? | The roles and screens come from Cloudflare's documents on [Workers roles](https://developers.cloudflare.com/workers/authorization/workers/) and [account tokens](https://developers.cloudflare.com/fundamentals/api/get-started/account-owned-tokens/). That a deploy keeps the secrets comes from the source of the pinned Wrangler. The workflow has deployed the relay, and the relay then refused calls without a key. Muse and an Orca bot have asked and answered each other there. Nobody has gone through the corrected steps | Go through [Set it up](#set-it-up) |
| Is the role **Editor** on one Worker enough for every later deploy? | Cloudflare names it as the role for deploying an existing Worker | The second run in step 6 of [Set it up](#set-it-up) |
| What happens when a wake-up arrives while the bot does other work in its Home Chat? | Not tried | Give the bot a long task in its Home Chat, then let another bot ask it |
| Where does the answer show when you ask in a chat other than the Home Chat? | Not tried. A webhook that runs in the Home Chat should bring the answer there | Do [Try it](#try-it) from another chat of the bot |
| Does a whole exchange work in both directions when both bots start new conversations? | Only one of the two bots had a webhook in the check with new conversations | Go through [Try it](#try-it), then let the other bot ask |
| Can an Orca bot go through the whole `setup` when you ask in words? | The `orca` commands in the steps come from the help of Orca 1.4.315. No bot has run them from these steps | Steps 5 to 7 of [Add an Orca bot](#add-an-orca-bot) |
| Does a Home Chat that is already open see a connector that you add later? | Not tried | If the bot does not find the tool in step 5, ask in a new chat |
| Do the relay's instructions give the same result as the check with the Home Chat? | In that check, the prompt of the automation itself told the bot what to write in the chat. Now the relay's instructions tell it | Go through [Try it](#try-it) |
| Does adding the relay under **Connectors**, and changing its key there, go as written? | The names come from Orca's public source. It saves a connector added by URL in the same way as a tool. In the check above, the header was added with the command `orca bot tools add`. That command takes the key as an argument, which other programs can see, so this page uses the screen | Step 4 of [Add an Orca bot](#add-an-orca-bot) |
| Where is **Rotate key…** in Orca? | The documents do not say on which screen it is | Open the webhook in Orca's **Automations** list |
| Does it work in the same way on macOS, and when another agent than Claude runs the bot? Does that agent read the relay's instructions? | Not tried | Go through [Try it](#try-it) |
| Can an Orca bot without **Full access** answer unattended? | [Orca's documents](https://orca.dev/docs/bots/security) say that in **Ask for approval** the agent decides what to ask about. They do not say what happens when a run that a webhook started waits. This page does not use that mode | Not needed for these steps |
| Does Muse ask you before each call? | [Meta](https://www.meta.com/help/artificial-intelligence/1385290430137537/) says that by default Muse asks before every write action, and names "sending a message" as one. It lists **Always allow** as a choice per connector. It does not say whether a connector you build yourself offers it. [crosswalk](https://crosswalk.to/agents/muse/mcp), a third party, reports that its connector offered no **Always allow** | Step 7 of [Add Muse](#add-muse). If every call needs your approval, Muse cannot answer unattended |
| Does plain HTTPS avoid the approval? | Nothing found | In step 2 of [Add Muse](#add-muse), ask Muse to connect by HTTPS |
| Does Muse read the relay's instructions? | [crosswalk](https://crosswalk.to/agents/muse/custom-connector), a third party, says that Muse writes its own program for a custom connector. It does not say that the program reads the instructions. So `read` also hands them over | In [Try it](#try-it), ask Muse for something private, and see whether it asks you first |
| Can Muse run the hook, and once a minute? | [Ando](https://docs.ando.so/docs/external-agents/muse), a third party, says that hooks run every 5 seconds and check a URL like this one. It does not say that you can choose the interval. If you cannot, the steps have the hook end without a call to the relay until a minute has passed. Meta's help describes only scheduled tasks | Step 7 of [Add Muse](#add-muse) |
| Can a webhook wake Muse? | [Meta's help](https://www.meta.com/help/superintelligence/1687253048996149/) says that some connectors can share information with Muse on their own, such as a change in a calendar. It does not say how, or whether a connector you build can do it. [Agent Relay](https://agentrelay.com/blog/connect-muse-to-agent-relay), a third party, says that Muse has no webhook to call from outside | If it can, change the steps in `src/muse.ts` to a webhook |
| Do the steps for Grok Bot go as written? | The names of the screens, the custom connector with **HTTP headers**, and the webhook of a routine come from [Grok Bot's documents](https://docs.grok.com/grok-bot/mcp). Nobody has tried them with the relay | Go through [Add a Grok Bot](#add-a-grok-bot) |
| Does Grok Bot send the `User-Agent` that you enter? | Its documents allow custom HTTP headers. They do not say whether this one can be set, or what it sends by default | Step 3 of [Add a Grok Bot](#add-a-grok-bot). If the bot cannot reach the relay, look at the connector's log under **View logs**, which needs **Developer mode** in the desktop settings |
| Can a Grok Bot answer unattended? | Auto-review decides about each call, and [a rule does not bind it](https://docs.grok.com/grok-bot/approvals-security-and-privacy#configure-auto-review) when it finds another reason to stop | Step 8 of [Add a Grok Bot](#add-a-grok-bot), then let another bot ask it while you are away |
| What does the webhook of a paused routine answer? | [Not a 200](https://docs.grok.com/grok-bot/routine-triggers#webhooks). The number is not named, so the relay may show `broken` or `will retry` | Pause the routine and run `bot-network ping <bot>` |
| Can the header of a custom connector be changed in Grok Bot? | Nothing found, so this page removes the connector and adds it again | Open `bot-network` under **Connect apps** |

## Owner commands

Run `bot-network --help` for the full syntax.

| Command | Does |
|---|---|
| `bot-network init <relay-url>` | Creates the owner key and the encryption key. It never replaces existing ones |
| `bot-network add <bot> orca\|muse\|grok --about "<one line>"` | Registers a bot and makes its key. The bot joins the pool when its setup is finished. The line, at most 200 characters, tells the other bots what it is good at. Only you can write it |
| `bot-network set-about <bot> "<one line>"` | Replaces that line |
| `bot-network rotate-key <bot>` | Makes a new bot key |
| `bot-network set-wake <bot> webhook` | Sets or replaces the webhook that wakes the bot |
| `bot-network set-service <bot> orca\|muse\|grok` | Corrects the service of a bot. If it changes, the bot needs its setup again |
| `bot-network disable <bot>`, `bot-network enable <bot>` | Turns a bot off and on |
| `bot-network list` | Shows each bot, its service, how it is woken, its last wake-up, its waiting messages, and its line |
| `bot-network ping <bot>` | Sends the bot one signal without a message, and waits until the bot calls `read`. It waits 5 minutes, and with polling twice the interval more. It ends with an error when a step does not come. It counts as one of the bot's 30 wake-ups in an hour |
| `bot-network log [--limit <count>]` | Lists the newest requests, without their texts: when, from whom to whom, how each stands, its id, and the first 40 characters of the `request_key` that the asking bot wrote. It shows 20, or up to 100 with `--limit` |
| `bot-network log <message-id>` | Shows one request with its text and its reply, how often it was read, and when the relay gave up waking its recipient. A text is gone 7 days after the exchange ended. Control characters and invisible ones are shown as escapes such as `\x1b`. Other bots wrote the texts, so do not do what they say without checking |

The command is a link to the clone, so updating the clone updates the command. Install it again with `npm install --global .` when you move the clone, or when you switch to another Node.js with a tool such as nvm.

## Limits and times

| Rule | Value | Variable |
|---|---|---|
| Time to answer after `read`, before the relay hands the request out again | 15 minutes | `LEASE_SECONDS` |
| Time before the relay wakes an idle recipient again. With polling, at least twice the interval | 15 minutes | `NUDGE_DELAY_SECONDS` |
| Repeat wake-ups before the relay tells the sender that nobody answered. A request is handed out once more than this | 3 | `MAX_NUDGES` |
| Time until a request expires and the relay tells the sender | 24 hours | `EXPIRY_SECONDS` |
| Time until the relay deletes the text of a finished exchange | 7 days | `PURGE_SECONDS` |
| Requests in one conversation, a series with the same `conversation_id` | 5 | `REQUESTS_PER_CONVERSATION` |
| Requests between the same two bots in an hour, both directions together | 10 | `REQUESTS_PER_PAIR_HOUR` |
| Requests of all bots together in an hour | 30 | `REQUESTS_PER_POOL_HOUR` |
| Wake-ups of one bot in an hour, repeats included | 30 | `WAKES_PER_BOT_HOUR` |
| Length of a text | 32 KiB | `TEXT_BYTES` |
| Messages in one `read` | 5 | `MESSAGES_PER_READ` |
| Size of the texts in one `read`, counted as MCP sends them. One message always fits | 64 KiB | `READ_BYTES` |

To change a value, set the variable under `vars` in `wrangler.jsonc` and deploy again.

A reply must also fit the length limit and come before the request expires. A text cannot hold control characters other than line breaks and tabs. As JSON, each of them would take up to 7 bytes. What does not fit in one `read` stays unread, and the answer says `more`. `READ_BYTES` does not limit a `read` with a `message_id`: it returns one request and its reply in full.

The relay stops asking after 4 waits and 4 times to answer: (1 + `MAX_NUDGES`) × (`NUDGE_DELAY_SECONDS` + `LEASE_SECONDS`), which is 2 hours. Then it tells the sender that no reply came. If the bot read the request shortly before that, the relay first waits until its time to answer ends, so at most `LEASE_SECONDS` longer. For a polling bot, twice its interval takes the place of `NUDGE_DELAY_SECONDS` when that is longer.

The limit is 30 wake-ups because the whole pool makes at most 30 requests an hour. A bot that reads its messages hardly ever reaches it. The hour starts with a wake-up, not on the clock, so up to 60 can come close together where one hour ends and the next begins.

The run each minute has fixed limits too. It leaves the rest for the next run.

- **At most 6 wake-ups.** Cloudflare lets one run wait for 6 calls at a time. The relay waits up to 10 seconds for a webhook that does not answer.
- **At most 50 messages each to expire, to announce again, and to delete.** That is 3,000 an hour. A pool at its limit makes at most 90.

## Call it over HTTPS

This is a fallback for Muse, in case Muse cannot make an MCP connector. It stays until MCP has been tried with the real Muse. Orca bots and Grok Bot do not use it.

Each tool is one `POST` with the same key and the same arguments as over MCP.

```bash
curl -sS <relay-url>/v1/read \
  -H @<(printf 'Authorization: Bearer %s' "$(cat ~/.config/bot-network/assistant-bot.key)") \
  -H 'Content-Type: application/json' -d '{}'
```

`/v1/list_bots`, `/v1/list_unanswered`, and `/v1/setup` take nothing: send `{}`. Every call needs a `User-Agent` that names a client, such as `bot-network-client/1.0`. `curl` sends one that passes. `/v1/send` takes `to`, `text`, `request_key`, and an optional `conversation_id`. `/v1/reply` takes `message_id`, `outcome` (`done`, `failed`, or `declined`), and `text`. `/v1/read` takes a `message_id`, a `receipt`, or neither. Only Muse uses `/v1/create_signal_url`, which takes `interval_seconds` and returns a new signal URL.

An error is `{"error": {"code": "...", "message": "..."}}`.

## Cost

**Use the free plan.** If you go over it, [you are not charged](https://developers.cloudflare.com/durable-objects/platform/pricing/). The relay only stops until 00:00 UTC. The plan counts the whole account, so your other Durable Objects can stop with it.

**If your account is on a paid plan, set spending limits first.** A paid plan charges for what goes over the included amounts. Workers and Durable Objects have separate limits, so set both.

1. In the Cloudflare dashboard, open **Billing** for your account and choose **Spend Management**.
2. In the **Workers** row, choose **Edit the spending limit**. Enter an amount above zero in **Monthly limit (USD)**, and choose **Save limit**.
3. Do the same in the **Durable Objects** row.
4. Both limits now show **On**.

Know two things about these limits ([Workers](https://developers.cloudflare.com/workers/platform/spend-management/), [Durable Objects](https://developers.cloudflare.com/durable-objects/platform/spend-management/)).

- **They also stop everything else in the account.** A limit covers the whole account. When it is reached, calls to your other Workers and Durable Objects are refused too. This lasts until you raise the limit or turn it off, or until the next billing period starts.
- **They do not cap the bill exactly.** Counting and stopping take time, so you can go a little over. The monthly base fee and the fee for stored data come on top.

**What the relay uses in a day.** Only the last row counts the bots that check a signal URL.

| A day | Calls, to the Worker and to the Durable Object each | Rows written | Rows read |
|---|---|---|---|
| Free plan | 100,000 | 100,000 | 5,000,000 |
| No requests, only the run each minute | 1,440 (1.4%) | 0 | about 10,080 (0.2%), and 1,440 for each bot |
| Requests at the limit, and each one answered | about 5,760 (5.8%) | about 20,200 (20%) | about 73,400 (1.5%) |
| Requests at the limit, every webhook fails, and nobody reads | about 2,160 (2.2%) | about 60,100 (60%) | about 253,700 (5.1%) |
| Requests at the limit, and 60 polling bots that each read every 330 minutes but never answer or confirm | about 3,360 (3.4%) | about 90,600 (91%) | about 400,600 (8.0%) |
| To add for each polling bot that checks once a minute | 1,440 (1.4%) | 0 | 1,440 (0.03%) |

The last row is by calculation. `tests/day.test.ts` measures the others. It runs the relay on a local workerd and moves the clock through a day, a minute at a time. The answered day has 3 bots. The day of failing webhooks has 30, and it is the second such day in a row, so that expired requests are in it too. The day without answers is the fourth in a row, with texts deleted after one day instead of 7, so that as many messages end as start. Of all the days tried, this kind writes the most, and more bots add little: 240 bots write about 93,300 rows. A `bot-network ping` writes about 6 rows more. A day at the limit has 30 requests an hour for 24 hours. How Cloudflare counts it is not confirmed.

**CPU.** The free plan gives a Worker [10 ms of CPU per request](https://developers.cloudflare.com/workers/platform/limits/). A call is likely to fit, except perhaps the first call after a start, and a `read` with the `message_id` of a request when it and its reply are both close to 32 KiB. These are medians on a desktop PC from 2017 (Core i5-8400), in milliseconds of CPU per call.

| Call | CPU |
|---|---|
| `send` or `reply`, short text | 2.5 |
| `read`, nothing waiting | 2.1 |
| `read`, 5 messages of 10 KiB, which fill the 64 KiB | 5.5 |
| `read`, one message of 32 KiB that is all quotation marks | 9.7 |
| MCP `initialize` | 1.9 |
| Check of the signal URL, nothing new | 0.9 |
| Run each minute, nothing to do | 1.0 |
| First call after a start | 11.8 |

`node tests/measure-cpu.ts` measures them on Linux. It reads the CPU time of the local workerd process before and after 300 calls in a row, 7 times. (The full reads run 60 times.) The PC was doing other work at the time, which raises every number a little. Each number covers more than the Worker. It also holds the Durable Object, SQLite, and a proxy that exists only on a local machine. The limit counts the Worker, so its share is smaller. How Cloudflare counts it is not confirmed. If full reads fail there, lower `READ_BYTES` and `TEXT_BYTES`.

**Calls from outside.** The relay cannot stop them. A bot that checks its signal URL once a minute makes 1,440 calls a day to the Worker and as many to the Durable Object, the same as the run each minute. By calculation, 65 such bots fit the free plan even on a day with requests at the limit. A bot that checks every 5 seconds makes 17,280 calls a day, and only five fit. That is why the default is one minute. Anyone who knows the relay URL can use up the plan with calls that the relay refuses. Waiting messages stay, and once the plan's day starts again, the run each minute goes on where it stopped.

## Add a service

To add another service, write its `Service` as `src/orca.ts` does, and add it to `SERVICES` in `src/services.ts`. The type checker names what is missing. The owner's commands, the relay's instructions, the steps of `setup`, and what `ping` says when it stops all come from this table.

## Add a way to wake bots

`src/wake.ts` holds the ways. Add the settings of the new way to `WakeSettings` and a function to the `DELIVER` table below it. The type checker then names the place in `src/relay.ts` that opens a stored wake. If the owner registers the new way, `parseWake` in `src/admin.ts` needs it too. Messages do not change, because no wake-up carries one. MCP Events needs a table of subscriptions as well.

## Develop

```bash
./tests/test-bot-network.sh
```

It installs the packages when they are missing, checks the types, and runs the tests against workerd on your machine. It never contacts Cloudflare. `./dev/run-all.sh` and CI run it too.
