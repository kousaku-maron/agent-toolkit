import assert from "node:assert/strict";
import { after, test } from "node:test";
import { addPair, MINUTE, startRelay } from "./harness.ts";

const relay = await startRelay({ after });

test("three bots that were only added ask each other in every direction", async (t) => {
  const bots = [await relay.addBot(t), await relay.addBot(t), await relay.addBot(t)];
  for (const from of bots) {
    for (const to of bots) if (to !== from) await from.send(to);
  }
  for (const bot of bots) {
    const senders = (await bot.read()).messages.map(({ from }) => from);
    assert.deepEqual(senders, bots.filter((other) => other !== bot).map(({ name }) => name));
  }
});

test("a request to itself, to an unknown bot or to one that is turned off is refused with what to do", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  await relay.admin({ op: "disable", bot: orcaBot.name });
  for (const [to, status, code, message] of [
    [museBot.name, 400, "invalid_arguments", /cannot ask itself/],
    ["canary", 404, "bot_not_found", /no bot with this name/],
    [orcaBot.name, 409, "recipient_unavailable", /turned off\. Do not retry/],
  ] as const) {
    const refusal = await museBot.refused("send", { to, text: "hello", request_key: "k" });
    assert.deepEqual([refusal.status, refusal.code], [status, code]);
    assert.match(refusal.message, message);
    assert.doesNotMatch(refusal.message, /canary/);
  }
});

test("a bot that is turned off neither calls the relay nor is asked or woken, until it is on again", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  await museBot.send(orcaBot);
  await orca.nextWake();
  await relay.admin({ op: "disable", bot: orcaBot.name });

  for (const [tool, args] of [["send", { to: museBot.name, text: "hello", request_key: "k" }], ["read", {}]] as const) {
    assert.equal((await orcaBot.refused(tool, args)).status, 401, tool);
  }
  const ask = { to: orcaBot.name, text: "hello", request_key: "off" };
  assert.equal((await museBot.refused("send", ask)).code, "recipient_unavailable");
  await relay.advance(15 * MINUTE);
  await relay.quiet(t);
  assert.deepEqual(orca.wakes, []);

  await relay.admin({ op: "enable", bot: orcaBot.name });
  await orca.nextWake();
  await museBot.send(orcaBot, { text: "hello", key: "off" });
  assert.equal((await orcaBot.read()).messages.length, 2);
  await orcaBot.send(museBot);
});
