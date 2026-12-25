---
name: bot-network-delivery
description: bot-network の中継が、依頼を黙って消さないか、1つの依頼に返事を2つ付けないか、期限切れと返事を両方成立させないかを TLA+ のモデルと TLC で確かめる。services/bot-network/src/ の ledger.ts、registry.ts、relay.ts、wake.ts で、送信・受け取り・返事・期限・起こし直しを変えたときに使う。
---

# bot-network delivery

`BotNetworkDelivery.tla` models two bots, their requests, the replies and notices, the wake of each bot, and a small clock. Each action names the function in `services/bot-network/src/` that it copies.

## Run

```bash
.agents/skills/bot-network-delivery/check.sh                # every config
.agents/skills/bot-network-delivery/check.sh Base LostRead  # some configs
```

`check.sh` works as the one in `harvest-status-writes` does: it prints the shortest path of each broken rule and compares every verdict with `expected.tsv`. TLC gets one worker, 1 GB, and `nice`.

## Rules

| Rule | In one sentence |
|---|---|
| `OneRequest` | A `send` that is repeated with its `request_key` makes no second request |
| `OneReply` | A request gets at most one reply |
| `NotBoth` | No request has both a reply and an `expired` notice |
| `NoLateAnswer` | No reply is taken after `expires_at`, also before cron has written the expiry down |
| `ClosedIsTold` | The relay closes a request only together with a reply or an `expired` notice |
| `HandedAtMost` | A request is handed out at most once more than there are nudges, and a reply or a notice at most twice |
| `ToldInTime` | The sender of an open request has a `no_answer` notice by `nudgeUntil` in `onDue`, or at the end of a lease that began before it |
| `RequestEnds` | Every request ends as `answered` or `expired` |
| `SenderLearns` | The sender's bot receives the reply or the `expired` notice through `read` without arguments |

The last two assume that the clock, cron, webhooks, and a started run go on. No bot ever has to answer, and faults never have to happen.

## Configs and bounds

Unless the table says otherwise, a config has a lease, a nudge delay, and a day of 1 step, 1 nudge, a retry after an exception of 1 step, an expiry and a purge of 3 steps, 2 attempts for a wake, and 2 calls of `send` for each key. At most one webhook call fails or is cut off, or one run dies before it reads.

| Config | What it changes |
|---|---|
| `Base` | One request. Cron, webhooks, and runs finish before the clock moves |
| `Longer` | `Base` with 2 nudges, an expiry of 5 steps, and 2 faults |
| `LateCron` | One request where the clock does not wait for them, with 1 call of `send`, 1 attempt for a wake, and no fault; the clock stops at 4. With one fault, TLC did not finish in a minute. `SenderLearns` is not checked |
| `TwoCrossed` | Two requests, one in each direction, sent at time 0, with 1 attempt for a wake; the clock stops at 4. `RequestEnds` and `SenderLearns` are not checked |
| `LostRead` | One answer of `read` never reaches the bot, after the relay has written its marks |
| `LostTwice` | Two answers of `read` never reach the bot |
| `SweepThrows` | The sweep of one message throws |
| `Told` | An expiry of 6 steps, so that a request outlives its nudges. Bots also read when nothing woke them, and a receiver asks for waits of up to 3 steps, twice. `SenderLearns` is not checked, because such a wait is as long as the purge here |
| `NoKeyCheck`, `NoReplyCheck`, `NoExpiryCheck`, `StoredExpiryCheck`, `SilentExpiry` | `Base` with one rule of the code removed, to prove that the model notices |
| `ReadHandsOutEnded`, `NoCap`, `NudgesGoOn` | `Told` with one rule removed |
| `NoReceipt`, `ThrowCloses` | `LostRead` and `SweepThrows` with one rule removed |

The largest, `TwoCrossed`, has 3,538,677 states and takes about 6 minutes. All configs together take about 20 minutes on a busy machine.

## What the current code breaks

- `LostTwice` breaks `SenderLearns`: a reply or a notice is handed out twice at most, so one that is lost both times does not come again by itself. `read` with the `message_id` still shows a reply until its text is deleted. The limit keeps a bot that never gives a receipt from getting the same reply all week.

## Left out

The limits on requests and on wakes in an hour, 5 messages and 64 KiB for each `read`, 50 messages for each sweep, bots that the owner disables or changes, the owner's `ping` (`claimPing`, a wake that starts at any time, also when nothing waits), polling intervals, conversations, and a clock that goes back. More than one lent reply for the same bot is outside the model too, so the order in which `onDue` picks the one that wakes the bot each day is checked by a test only. A rule that holds under a config holds only within its bounds.
