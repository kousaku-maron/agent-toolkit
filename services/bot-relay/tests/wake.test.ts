import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { addPair, FakeOrca, MINUTE, SECOND, startRelay, until, type Bot } from "./harness.ts";

const relay = await startRelay({ after });

const lastWake = async (bot: Bot) => (await relay.status(bot)).last_wake?.result;
const untilLastWake = (bot: Bot, result: string) => until(async () => (await lastWake(bot)) === result, `the wake result "${result}"`);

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
