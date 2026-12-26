import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { addPair, DAY, FakeOrca, HOUR, MINUTE, randomToken, SECOND, SHARED_BY_MANY_TESTS, startRelay, until, type Bot } from "./harness.ts";

const relay = await startRelay({ after }, { vars: SHARED_BY_MANY_TESTS });
const busy = await startRelay({ after }, { vars: { REQUESTS_PER_POOL_HOUR: "1000", REQUESTS_PER_PAIR_HOUR: "1000" } });
const kept = await startRelay({ after }, { persist: true });
// On the real clock, without tests/worker.ts and without a cron run: what a send alone sets off.
const shipped = await startRelay({ after }, { bare: true });

const lastWake = async (bot: Bot) => (await relay.status(bot)).last_wake?.result;
const untilLastWake = (bot: Bot, result: string) => until(async () => (await lastWake(bot)) === result, `the wake result "${result}"`);

/** Answers the next wake, waits until the relay has written that down, and leaves the message unread. */
async function answerWake(orca: FakeOrca, bot: Bot, status: number, result: string): Promise<void> {
  (await orca.nextWake()).response.writeHead(status).end();
  await untilLastWake(bot, result);
}

test("a failed webhook is called again with the same wake id", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  const first = await orca.nextWake();
  first.response.writeHead(500).end();
  await untilLastWake(orcaBot, "will retry: HTTP 500");

  await relay.advance(59 * SECOND);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  await relay.advance(SECOND);
  const second = await orca.nextWake();
  assert.equal(second.body, first.body);
  second.response.writeHead(200).end();
  await untilLastWake(orcaBot, "accepted");
  assert.notEqual((await relay.status(orcaBot)).last_accepted_at, null);
});

test("after the fifth failure the relay waits for the next nudge", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  for (const delay of [1 * MINUTE, 2 * MINUTE, 3 * MINUTE, 5 * MINUTE]) {
    (await orca.nextWake()).response.writeHead(503).end();
    await untilLastWake(orcaBot, "will retry: HTTP 503");
    await relay.advance(delay);
  }
  const last = await orca.nextWake();
  last.response.writeHead(503).end();
  await untilLastWake(orcaBot, "gave up: HTTP 503");

  await relay.advance(4 * MINUTE);
  const nudge = await orca.nextWake();
  assert.notEqual(nudge.body, last.body);
  nudge.response.writeHead(200).end();
});

test("a 429 is retried when its Retry-After says", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  (await orca.nextWake()).response.writeHead(429, { "Retry-After": "120" }).end();
  await untilLastWake(orcaBot, "will retry: HTTP 429");
  await relay.advance(119 * SECOND);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  await relay.advance(SECOND);
  (await orca.nextWake()).response.writeHead(200).end();
  await untilLastWake(orcaBot, "accepted");
});

test("a refused bearer is reported and not retried", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  (await orca.nextWake()).response.writeHead(401).end("go away");
  await untilLastWake(orcaBot, "broken: HTTP 401");
  await relay.advance(10 * MINUTE);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  // The message itself waits.
  assert.equal((await orcaBot.read()).messages.length, 1);
});

test("a redirect is not followed, so the bearer goes nowhere else", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const elsewhere = await FakeOrca.start(t);
  for (const status of [302, 307]) {
    orca.manual = true;
    await museBot.send(orcaBot);
    (await orca.nextWake()).response.writeHead(status, { Location: `${elsewhere.origin}/stolen` }).end();
    await untilLastWake(orcaBot, `broken: HTTP ${status}`);
  }
  await relay.quiet();
  assert.deepEqual(elsewhere.wakes, []);
});

test("an unreachable webhook is a network error, without its address", async (t) => {
  const server = createServer().listen(0, "127.0.0.1");
  await once(server, "listening");
  const { port } = server.address() as AddressInfo;
  await new Promise((resolve) => server.close(resolve));
  const { orcaBot, museBot } = await addPair(t, relay);
  await relay.admin({ op: "set-wake", bot: orcaBot.name, wake: { mode: "webhook", url: `http://127.0.0.1:${port}/`, bearer: "x" } });
  await museBot.send(orcaBot);
  await untilLastWake(orcaBot, "will retry: network error");
});

test("a request answered while its webhook call hangs is not announced again", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  const { message_id } = await museBot.send(orcaBot);
  const hanging = await orca.nextWake();
  assert.equal((await orcaBot.read()).messages.length, 1);
  await orcaBot.reply(message_id);

  hanging.response.writeHead(500).end();
  await untilLastWake(orcaBot, "will retry: HTTP 500");
  await relay.advance(MINUTE);
  await untilLastWake(orcaBot, "not retried: already read");
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("a bot gets one call at a time, and messages that come during it share the next one", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot, { text: "first" });
  const hanging = await orca.nextWake();
  // The run this call started has already looked, so it will not see the second message.
  assert.equal((await orcaBot.read()).messages.length, 1);
  await museBot.send(orcaBot, { text: "second" });
  await museBot.send(orcaBot, { text: "third" });
  await relay.advance(0);
  assert.deepEqual(orca.wakes, []);
  hanging.response.writeHead(200).end();
  await relay.quiet();
  await relay.advance(0);

  const next = await orca.nextWake();
  assert.notEqual(next.body, hanging.body);
  next.response.writeHead(200).end();
  assert.deepEqual((await orcaBot.read()).messages.map(({ text }) => text), ["second", "third"]);
  await relay.advance(MINUTE);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("messages that come while a retry waits share its wake", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  const first = await orca.nextWake();
  first.response.writeHead(500).end();
  await untilLastWake(orcaBot, "will retry: HTTP 500");
  await museBot.send(orcaBot);
  await museBot.send(orcaBot);
  await relay.advance(MINUTE);
  const retry = await orca.nextWake();
  assert.equal(retry.body, first.body);
  retry.response.writeHead(200).end();
  await untilLastWake(orcaBot, "accepted");
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("a bot that is turned off is not woken, and is woken for what it missed when it is back", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  (await orca.nextWake()).response.writeHead(500).end();
  await untilLastWake(orcaBot, "will retry: HTTP 500");
  await relay.admin({ op: "disable", bot: orcaBot.name });
  await relay.advance(20 * MINUTE);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);

  await relay.admin({ op: "enable", bot: orcaBot.name });
  (await orca.nextWake()).response.writeHead(200).end();
});

test("a new webhook gets the wake for a lease that has just ended from the next cron run", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  await museBot.send(orcaBot);
  await orcaBot.read();
  await relay.quiet();
  await relay.moveClock(15 * MINUTE);
  orca.wakes.length = 0;
  await relay.admin({ op: "set-wake", bot: orcaBot.name, wake: orca.wake });
  await relay.advance(0);
  await orca.nextWake();
  assert.equal((await orcaBot.read()).messages.length, 1);
});

test("an expired request wakes nobody", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  await museBot.send(orcaBot);
  await orca.nextWake();
  await relay.moveClock(DAY);
  await relay.admin({ op: "enable", bot: orcaBot.name });
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("a new webhook gets the wake the old one did not take", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  (await orca.nextWake()).response.writeHead(401).end();
  await untilLastWake(orcaBot, "broken: HTTP 401");
  const replacement = await FakeOrca.start(t);
  await relay.admin({ op: "set-wake", bot: orcaBot.name, wake: replacement.wake });
  assert.equal((await replacement.nextWake()).headers.authorization, `Bearer ${replacement.bearer}`);
  assert.deepEqual(orca.wakes, []);
});

test("time alone changes nothing until the cron trigger runs", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  await museBot.send(orcaBot);
  await orca.nextWake();
  await relay.moveClock(15 * MINUTE);
  await relay.status(orcaBot);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  await relay.cron();
  assert.equal(orca.wakes.length, 1);
});

test("two runs at the same time, and a call among them, make one attempt", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  (await orca.nextWake()).response.writeHead(500).end();
  await untilLastWake(orcaBot, "will retry: HTTP 500");
  // The first of these holds the webhook call open while the others run.
  await relay.advance(MINUTE);
  await relay.advance(0);
  await relay.advance(30 * SECOND);
  await museBot.listBots();
  (await orca.nextWake()).response.writeHead(200).end();
  await untilLastWake(orcaBot, "accepted");
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("one run delivers six wakes, and the next one the rest", async (t) => {
  const pairs = await Promise.all(Array.from({ length: 8 }, () => addPair(t, relay)));
  for (const { orca, orcaBot, museBot } of pairs) {
    await museBot.send(orcaBot);
    await orca.nextWake();
  }
  await relay.quiet();
  const woken = () => pairs.filter(({ orca }) => orca.wakes.length > 0).length;
  await relay.advance(15 * MINUTE);
  await relay.quiet();
  assert.equal(woken(), 6);
  await relay.advance(0);
  await relay.quiet();
  assert.equal(woken(), 8);
});

test("a bot gets at most its limit of wakes in an hour, and then the one that was held back", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, busy);
  const wakes = async () => {
    await busy.quiet();
    return orca.wakes.splice(0).length;
  };
  for (let request = 0; request < 30; request += 1) {
    await museBot.send(orcaBot);
    assert.equal(await wakes(), 1);
    await orcaBot.read();
  }
  await museBot.send(orcaBot);
  assert.equal(await wakes(), 0);
  assert.equal((await busy.status(orcaBot)).last_wake?.result, "held back: 30 wakes in an hour");
  await busy.advance(59 * MINUTE);
  assert.equal(await wakes(), 0);
  await busy.advance(MINUTE);
  assert.equal(await wakes(), 1);
  assert.equal((await busy.status(orcaBot)).last_wake?.result, "accepted");
});

test("a reply whose receiver was down for hours is announced once a day until its text is deleted", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await orcaBot.send(museBot);
  orca.manual = true;
  await museBot.reply(message_id);
  for (let wake = 0; wake < 4; wake += 1) {
    await answerWake(orca, orcaBot, 401, "broken: HTTP 401");
    if (wake < 3) await relay.advance(15 * MINUTE);
  }
  await relay.advance(15 * MINUTE);
  await answerWake(orca, orcaBot, 200, "accepted");
  await relay.advance(DAY);
  await answerWake(orca, orcaBot, 200, "accepted");
  const { messages, receipt } = await orcaBot.read();
  assert.equal(messages.length, 1);
  await orcaBot.read(receipt);
  await relay.advance(DAY);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("a request that waits unread does not stop the daily wake for an older reply", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await orcaBot.send(museBot);
  await museBot.reply(message_id);
  await museBot.send(orcaBot);
  for (let nudge = 0; nudge < 4; nudge += 1) await relay.advance(15 * MINUTE);
  await relay.quiet();
  orca.wakes.length = 0;
  await relay.advance(23 * HOUR);
  await relay.quiet();
  assert.equal(orca.wakes.length, 0);
  await relay.advance(HOUR);
  await relay.quiet();
  assert.equal(orca.wakes.length, 1);
});

test("old replies whose read got lost come again after the lease, also when a newer one still waits unread", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  for (let exchange = 0; exchange < 6; exchange += 1) await museBot.reply((await orcaBot.send(museBot)).message_id, `answer ${exchange}`);
  for (let nudge = 0; nudge < 9; nudge += 1) await relay.advance(15 * MINUTE);
  assert.deepEqual((await orcaBot.read()).messages.length, 5);
  await relay.quiet();
  orca.wakes.length = 0;
  await relay.advance(15 * MINUTE);
  await orca.nextWake();
  assert.deepEqual((await orcaBot.read()).messages.map(({ text }) => text), [0, 1, 2, 3, 4].map((exchange) => `answer ${exchange}`));
});

test("two replies that wait for days share one wake a day, and the older one still comes when only the newer one is confirmed", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const [first, second] = [await orcaBot.send(museBot), await orcaBot.send(museBot)];
  await museBot.reply(first.message_id, "older");
  await museBot.reply(second.message_id, "newer");
  for (let nudge = 0; nudge < 4; nudge += 1) await relay.advance(15 * MINUTE);
  await relay.quiet();
  for (let day = 0; day < 2; day += 1) {
    orca.wakes.length = 0;
    await relay.advance(DAY);
    await relay.quiet();
    assert.equal(orca.wakes.length, 1);
  }
  const { messages, receipt } = await orcaBot.read();
  assert.deepEqual(messages.map(({ text }) => text), ["older", "newer"]);
  await orcaBot.read(receipt?.split(",")[1]);
  orca.wakes.length = 0;
  await relay.advance(15 * MINUTE);
  await relay.quiet();
  assert.equal(orca.wakes.length, 1);
  assert.deepEqual((await orcaBot.read()).messages.map(({ text }) => text), ["older"]);
});

test("a notice that nobody reads is announced again", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  await orcaBot.send(museBot);
  orca.manual = true;
  await relay.advance(DAY);
  await answerWake(orca, orcaBot, 200, "accepted");
  await relay.advance(15 * MINUTE);
  await answerWake(orca, orcaBot, 200, "accepted");
});

test("a wait of an hour that the receiver asks for uses up no nudge, and a longer one is cut to an hour", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  (await orca.nextWake()).response.writeHead(429, { "Retry-After": "86400" }).end();
  await untilLastWake(orcaBot, "will retry: HTTP 429");
  for (let quarter = 0; quarter < 3; quarter += 1) await relay.advance(15 * MINUTE);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  await relay.advance(15 * MINUTE);
  await answerWake(orca, orcaBot, 200, "accepted");
  // Three nudges are left, so the sender hears nothing yet.
  for (let nudge = 0; nudge < 3; nudge += 1) {
    await relay.advance(15 * MINUTE);
    await answerWake(orca, orcaBot, 200, "accepted");
  }
  assert.deepEqual((await museBot.read()).messages, []);
});

test("a receiver that keeps asking for an hour delays the notice to the sender by an hour at most", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  let toldAfter = 0;
  for (let quarter = 1; toldAfter === 0 && quarter <= 4 * 24; quarter += 1) {
    await relay.advance(15 * MINUTE);
    await until(async () => (await relay.status(orcaBot)).last_wake !== null || orca.wakes.length > 0);
    for (const { response } of orca.wakes.splice(0)) response.writeHead(503, { "Retry-After": "3600" }).end();
    await relay.quiet();
    if ((await museBot.read()).messages[0]?.kind === "notice") toldAfter = quarter * 15;
  }
  assert.ok(toldAfter > 60 && toldAfter <= 120, `told after ${toldAfter} minutes`);
});

test("a call that the receiver took without starting a run says so, and nothing else the receiver sent", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  const receive = async (body: string, result: string) => {
    await museBot.send(orcaBot);
    (await orca.nextWake()).response.writeHead(200).end(body);
    await untilLastWake(orcaBot, result);
    await orcaBot.read();
  };
  for (const body of ['{"status":"queued"}', '{"status":"something private"}', `{"status":"paused","padding":"${"x".repeat(2000)}"}`, "not JSON"]) {
    // In between, so that no result is mistaken for the one before it.
    await receive('{"callId":"call_x","status":"paused"}', "accepted, but the receiver says paused");
    await receive(body, "accepted");
  }
});

test("a message that comes during a call that a restart cuts off is announced by the cron trigger", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, kept);
  orca.manual = true;
  await museBot.send(orcaBot);
  await orca.nextWake();
  await orcaBot.read();
  await museBot.send(orcaBot);
  await kept.restart();
  await kept.advance(MINUTE);
  (await orca.nextWake()).response.writeHead(200).end();
});

test("no owner command gives a bot a second call while the first one is open", async (t) => {
  for (const change of ["enable", "set-wake", "disable and enable"] as const) {
    const { orca, orcaBot, museBot } = await addPair(t, relay);
    orca.manual = true;
    await museBot.send(orcaBot);
    const first = await orca.nextWake();
    if (change === "set-wake") await relay.admin({ op: "set-wake", bot: orcaBot.name, wake: orca.wake });
    if (change === "disable and enable") await relay.admin({ op: "disable", bot: orcaBot.name });
    if (change !== "set-wake") await relay.admin({ op: "enable", bot: orcaBot.name });
    await museBot.send(orcaBot);
    await relay.advance(0);
    assert.deepEqual(orca.wakes, [], change);
    first.response.writeHead(200).end();
    await relay.quiet();
    await relay.advance(0);
    (await orca.nextWake()).response.writeHead(200).end();
    await relay.quiet();
    await relay.advance(MINUTE);
    await relay.quiet();
    assert.deepEqual(orca.wakes, [], change);
  }
});

test("a bot disabled during a call gets no further one", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  const first = await orca.nextWake();
  await relay.admin({ op: "disable", bot: orcaBot.name });
  first.response.writeHead(503).end();
  await relay.quiet();
  for (let minute = 0; minute < 5; minute += 1) await relay.advance(MINUTE);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("a wake whose call was cut off by a restart is delivered by the cron trigger", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, kept);
  orca.manual = true;
  await museBot.send(orcaBot);
  const cutOff = await orca.nextWake();
  await kept.restart();
  await kept.advance(59 * SECOND);
  await kept.quiet();
  assert.deepEqual(orca.wakes, []);
  await kept.advance(SECOND);
  const second = await orca.nextWake();
  assert.equal(second.body, cutOff.body);
  second.response.writeHead(200).end();
  await until(async () => (await kept.status(orcaBot)).last_wake?.result === "accepted");
});

test("a wake that is cut off every time runs out of attempts", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, kept);
  orca.manual = true;
  await museBot.send(orcaBot);
  for (let attempt = 1; attempt <= 5; attempt += 1) {
    await orca.nextWake();
    await kept.restart();
    await kept.advance(MINUTE);
  }
  await kept.quiet();
  assert.deepEqual(orca.wakes, []);
  assert.equal((await kept.status(orcaBot)).last_wake?.result, "gave up: the relay stopped during the call");
  // The message is not lost: its next nudge starts a new wake.
  await kept.advance(10 * MINUTE);
  (await orca.nextWake()).response.writeHead(200).end();
});

test("a restart keeps a waiting retry, and a changed encryption key is reported", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, kept);
  const lastResult = async () => (await kept.status(orcaBot)).last_wake?.result;
  orca.manual = true;
  await museBot.send(orcaBot);
  const first = await orca.nextWake();
  first.response.writeHead(500).end();
  await until(async () => (await lastResult()) === "will retry: HTTP 500");

  await kept.restart();
  await kept.advance(MINUTE);
  const second = await orca.nextWake();
  assert.equal(second.body, first.body);
  second.response.writeHead(200).end();
  await until(async () => (await lastResult()) === "accepted");

  await kept.restart({ encryptionKey: randomToken() });
  await kept.advance(15 * MINUTE);
  await until(async () => /^broken: .*cannot be decrypted; run bot-network set-wake/.test((await lastResult()) ?? ""));
  assert.deepEqual(orca.wakes, []);
});

test("a sender does not wait for a webhook that never answers, and the call ends after 10 s", async (t) => {
  const { orca, museBot, orcaBot } = await addPair(t, shipped);
  orca.manual = true;
  const start = Date.now();
  await museBot.send(orcaBot);
  assert.ok(Date.now() - start < 5 * SECOND);
  await orca.nextWake();
  const lastResult = async () => (await shipped.status(orcaBot)).last_wake?.result;
  assert.equal(await lastResult(), undefined);
  await until(async () => (await lastResult()) === "will retry: timeout");
  assert.ok(Date.now() - start > 9 * SECOND);
  // A retry is due only after a minute, and nothing but the cron trigger makes it.
  assert.equal(orca.wakes.length, 0);
});
