import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { addPair, DAY, FakeOrca, MINUTE, randomToken, SECOND, SHARED_BY_MANY_TESTS, startRelay, until, type Bot } from "./harness.ts";

const relay = await startRelay({ after }, { vars: SHARED_BY_MANY_TESTS });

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

  await relay.advance(9 * SECOND);
  await relay.quiet(t);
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
  for (const delay of [10 * SECOND, 30 * SECOND, 2 * MINUTE, 10 * MINUTE]) {
    (await orca.nextWake()).response.writeHead(503).end();
    await untilLastWake(orcaBot, "will retry: HTTP 503");
    await relay.advance(delay);
  }
  const last = await orca.nextWake();
  last.response.writeHead(503).end();
  await untilLastWake(orcaBot, "gave up: HTTP 503");

  await relay.advance(3 * MINUTE);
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
  await relay.quiet(t);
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
  await relay.quiet(t);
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
  await relay.quiet(t);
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
  await relay.advance(10 * SECOND);
  await untilLastWake(orcaBot, "not retried: already read");
  await relay.quiet(t);
  assert.deepEqual(orca.wakes, []);
});

test("a message that comes while a webhook call hangs gets a wake of its own", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot, { text: "first" });
  const hanging = await orca.nextWake();
  // The run this call started has already looked, so it will not see the second message.
  assert.equal((await orcaBot.read()).messages.length, 1);
  await museBot.send(orcaBot, { text: "second" });
  hanging.response.writeHead(200).end();

  const next = await orca.nextWake();
  assert.notEqual(next.body, hanging.body);
  next.response.writeHead(200).end();
  assert.equal((await orcaBot.read()).messages[0]?.text, "second");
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
  await relay.advance(10 * SECOND);
  const retry = await orca.nextWake();
  assert.equal(retry.body, first.body);
  retry.response.writeHead(200).end();
  await untilLastWake(orcaBot, "accepted");
  await relay.quiet(t);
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
  await relay.quiet(t);
  assert.deepEqual(orca.wakes, []);

  await relay.admin({ op: "enable", bot: orcaBot.name });
  (await orca.nextWake()).response.writeHead(200).end();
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

test("a dropped alarm is set again by the cron trigger", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  await answerWake(orca, orcaBot, 200, "accepted");
  await relay.loseAlarm(15 * MINUTE);
  assert.deepEqual(orca.wakes, []);
  await relay.cron();
  (await orca.nextWake()).response.writeHead(200).end();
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
  assert.equal((await orcaBot.read()).messages.length, 1);
  await relay.advance(DAY);
  await relay.quiet(t);
  assert.deepEqual(orca.wakes, []);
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
  await relay.quiet(t);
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

const kept = await startRelay({ after }, { persist: true });

test("a restart keeps a waiting retry, and a changed encryption key is reported", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, kept);
  const lastResult = async () => (await kept.status(orcaBot)).last_wake?.result;
  orca.manual = true;
  await museBot.send(orcaBot);
  const first = await orca.nextWake();
  first.response.writeHead(500).end();
  await until(async () => (await lastResult()) === "will retry: HTTP 500");

  await kept.restart();
  await kept.advance(10 * SECOND);
  const second = await orca.nextWake();
  assert.equal(second.body, first.body);
  second.response.writeHead(200).end();
  await until(async () => (await lastResult()) === "accepted");

  await kept.restart({ encryptionKey: randomToken() });
  await kept.advance(15 * MINUTE);
  await until(async () => /^broken: .*cannot be decrypted; run set-wake/.test((await lastResult()) ?? ""));
  assert.deepEqual(orca.wakes, []);
});

// On the real clock and without tests/worker.ts, whose advance() sets the alarm itself and would hide a relay that does not.
const shipped = await startRelay({ after }, { bare: true });

test("a webhook that never answers is given up after 10 s and called again 10 s later", async (t) => {
  const { orca, museBot, orcaBot } = await addPair(t, shipped);
  orca.manual = true;
  await museBot.send(orcaBot);
  const first = await orca.nextWake();
  const start = Date.now();
  // Asking for the status in between would set the alarm too.
  const second = await orca.nextWake();
  assert.ok(Date.now() - start > 15 * SECOND);
  assert.equal(second.body, first.body);
  assert.equal((await shipped.status(orcaBot)).last_wake?.result, "will retry: timeout");
});
