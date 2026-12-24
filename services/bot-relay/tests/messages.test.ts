import assert from "node:assert/strict";
import { after, test } from "node:test";
import { addPair, DAY, FakeMuse, HOUR, MINUTE, polling, randomToken, startRelay } from "./harness.ts";

const relay = await startRelay({ after });

test("the same request_key sends once, and other content with it is refused", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const first = await museBot.send(orcaBot, { text: "one", key: "k" });
  const again = await museBot.send(orcaBot, { text: "one", key: "k" });
  assert.deepEqual(again, { ...first, duplicate: true });
  assert.equal(first.duplicate, false);

  for (const change of [{ text: "two" }, { text: "one", conversation_id: first.conversation_id }]) {
    const refusal = await museBot.refused("send", { to: orcaBot.name, request_key: "k", ...change });
    assert.equal(refusal.code, "request_key_reused");
  }
  assert.equal((await orcaBot.read()).messages.length, 1);
  // Another bot's keys are its own.
  assert.equal((await orcaBot.send(museBot, { text: "one", key: "k" })).duplicate, false);
});

test("a second wake for one message finds nothing and leases nothing", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  const [first, second] = await Promise.all([orcaBot.read(), orcaBot.read()]);
  assert.deepEqual([first.messages.length, second.messages.length].sort(), [0, 1]);
  assert.equal((await relay.status(orcaBot)).leased, 1);
  assert.equal((await museBot.readRequest(message_id)).request.state, "leased");
});

test("a request whose lease ends is handed out again as delivery 2, and a late reply still counts", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  const [first] = (await orcaBot.read()).messages;
  assert.ok(first?.kind === "request");
  assert.equal(Date.parse(first.answer_before) - Date.parse(first.sent_at) >= 15 * MINUTE, true);

  await relay.advance(14 * MINUTE);
  assert.deepEqual((await orcaBot.read()).messages, []);
  await relay.advance(MINUTE);
  const [second] = (await orcaBot.read()).messages;
  assert.ok(second?.kind === "request");
  assert.equal(second.message_id, message_id);
  assert.equal(second.delivery, 2);

  await relay.advance(15 * MINUTE);
  assert.equal((await museBot.readRequest(message_id)).request.state, "unread");
  await orcaBot.reply(message_id, "late");
  assert.deepEqual((await orcaBot.read()).messages, []);
  assert.equal((await museBot.readRequest(message_id)).reply?.text, "late");
});

test("a request takes one answer", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  const answer = await orcaBot.reply(message_id, "yes");
  assert.equal(answer.duplicate, false);
  assert.deepEqual(await orcaBot.reply(message_id, "yes"), { ...answer, duplicate: true });
  for (const change of [{ text: "no", outcome: "done" }, { text: "yes", outcome: "failed" }]) {
    assert.equal((await orcaBot.refused("reply", { message_id, ...change })).code, "already_replied");
  }
  const { messages } = await museBot.read();
  assert.deepEqual(messages.map(({ text }) => text), ["yes"]);
});

test("only the recipient answers, and only the two bots of a request see it", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const other = await relay.addBot(t);
  const { message_id } = await museBot.send(orcaBot);
  for (const [bot, tool, args] of [
    [museBot, "reply", { message_id, outcome: "done", text: "self" }],
    [other, "reply", { message_id, outcome: "done", text: "spoofed" }],
    [other, "read", { message_id }],
  ] as const) {
    assert.equal((await bot.refused(tool, args)).code, "message_not_found");
  }
});

test("a bot asks only the bots it is allowed to ask", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const other = await relay.addBot(t);
  const ask = (to: string) => museBot.refused("send", { to, text: "hello", request_key: "ask" });

  const known = await ask(other.name);
  const unknown = await ask("nobody");
  assert.equal(known.code, "recipient_not_allowed");
  assert.deepEqual(known, unknown);
  assert.match(known.message, new RegExp(`You may ask: ${orcaBot.name}\\.`));

  await relay.admin({ op: "disallow", from: museBot.name, to: orcaBot.name });
  assert.equal((await ask(orcaBot.name)).code, "recipient_not_allowed");
  // The permission is one way.
  await orcaBot.send(museBot);

  await relay.admin({ op: "disable", bot: museBot.name });
  assert.equal((await orcaBot.refused("send", { to: museBot.name, text: "hello", request_key: "off" })).code, "recipient_unavailable");
});

test("a conversation belongs to its two bots", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const other = await relay.addBot(t, polling(randomToken()), [orcaBot]);
  const { conversation_id } = await museBot.send(orcaBot);
  const followUp = await orcaBot.send(museBot, { conversation: conversation_id });
  assert.equal(followUp.conversation_id, conversation_id);

  const args = { to: orcaBot.name, text: "hello", request_key: "x" };
  assert.equal((await other.refused("send", { ...args, conversation_id })).code, "conversation_not_found");
  assert.equal((await museBot.refused("send", { ...args, conversation_id: "conv_made-up" })).code, "conversation_not_found");
});

test("a conversation stops at 5 requests, and the last one can still be answered", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const first = await museBot.send(orcaBot, { key: "1" });
  const conversation = first.conversation_id;
  for (const key of ["2", "3"]) await museBot.send(orcaBot, { key, conversation });
  await orcaBot.send(museBot, { key: "4", conversation });
  const last = await museBot.send(orcaBot, { key: "5", conversation });

  const refusal = await orcaBot.refused("send", { to: museBot.name, text: "more", request_key: "6", conversation_id: conversation });
  assert.equal(refusal.code, "conversation_limit");
  assert.match(refusal.message, /report to your owner\. Do not open a new conversation/);
  await orcaBot.reply(last.message_id);
  assert.equal((await museBot.send(orcaBot, { key: "1" })).duplicate, true);
});

test("two bots stop at 10 requests an hour, counted in both directions", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  for (let i = 0; i < 6; i += 1) await museBot.send(orcaBot);
  for (let i = 0; i < 3; i += 1) await orcaBot.send(museBot);
  const last = await orcaBot.send(museBot);

  for (const [bot, to] of [[museBot, orcaBot.name], [orcaBot, museBot.name]] as const) {
    assert.equal((await bot.refused("send", { to, text: "more", request_key: "11" })).code, "pair_limit");
  }
  await museBot.reply(last.message_id);
  await relay.advance(HOUR);
  await museBot.send(orcaBot);
});

test("read hands out 5 messages at a time, oldest first", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const texts = ["1", "2", "3", "4", "5", "6"];
  for (const text of texts) await museBot.send(orcaBot, { text });
  const first = await orcaBot.read();
  assert.deepEqual(first.messages.map(({ text }) => text), texts.slice(0, 5));
  assert.equal(first.more, true);
  const second = await orcaBot.read();
  assert.deepEqual(second.messages.map(({ text }) => text), ["6"]);
  assert.equal(second.more, false);
});

test("a request nobody reads: 3 nudges, then one notice to its sender", async (t) => {
  const { orca, muse, orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  const wakes = [await orca.nextWake()];
  for (let nudge = 1; nudge <= 3; nudge += 1) {
    await relay.advance(15 * MINUTE);
    wakes.push(await orca.nextWake());
  }
  assert.equal(new Set(wakes.map(({ body }) => body)).size, 4);

  await relay.advance(15 * MINUTE);
  await muse.nextSignal();
  const [notice, ...others] = (await museBot.read()).messages;
  assert.deepEqual(others, []);
  assert.ok(notice?.kind === "notice");
  assert.deepEqual([notice.from, notice.outcome, notice.in_reply_to], ["relay", "no_answer", message_id]);
  assert.match(notice.text, /has not read this request/);

  // It stays readable. Dropping it once more brings neither a nudge nor a second notice.
  assert.equal((await orcaBot.read()).messages[0]?.message_id, message_id);
  await relay.advance(HOUR);
  await relay.quiet(t);
  assert.deepEqual(orca.wakes, []);
  assert.deepEqual((await museBot.read()).messages, []);
  assert.equal((await orcaBot.read()).messages[0]?.message_id, message_id);
});

test("a request that is read and never answered says so in its notice", async (t) => {
  const { museBot, orcaBot } = await addPair(t, relay);
  await museBot.send(orcaBot);
  for (let run = 0; run < 4; run += 1) {
    assert.equal((await orcaBot.read()).messages.length, 1);
    await relay.advance(15 * MINUTE);
  }
  const [notice] = (await museBot.read()).messages;
  assert.match(notice?.text ?? "", /has read this request 4 time\(s\) without answering it/);
});

test("a polling bot that looks once an hour is nudged after two hours", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const token = randomToken();
  await relay.admin({ op: "set-wake", bot: museBot.name, wake: polling(token, 3600) });
  const slow = new FakeMuse(`${relay.url}/signal/${token}`);
  await slow.nextSignal();
  await orcaBot.send(museBot);
  await slow.nextSignal();
  await relay.advance(2 * HOUR - MINUTE);
  await relay.quiet(t);
  assert.equal((await slow.look()).status, 304);
  await relay.advance(MINUTE);
  await slow.nextSignal();
});

test("a request expires after 24 hours: its sender is told and no answer is taken", async (t) => {
  const { muse, orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot, { key: "asked" });
  await relay.advance(DAY - MINUTE);
  const [request] = (await orcaBot.read()).messages;
  assert.ok(request?.kind === "request");
  assert.equal(request.answer_before, (await museBot.send(orcaBot, { key: "asked" })).expires_at);

  await relay.advance(MINUTE);
  await muse.nextSignal();
  const [notice] = (await museBot.read()).messages;
  assert.ok(notice?.kind === "notice");
  assert.deepEqual([notice.outcome, notice.in_reply_to], ["expired", message_id]);
  assert.deepEqual((await orcaBot.read()).messages, []);
  assert.equal((await orcaBot.refused("reply", { message_id, outcome: "done", text: "late" })).code, "expired");
  assert.equal((await museBot.readRequest(message_id)).request.state, "expired");
  await relay.advance(7 * DAY);
  assert.equal((await museBot.readRequest(message_id)).request.text, null);
});

test("text is deleted 7 days after an exchange ends, and a repeated call still gets its first result", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const sent = await museBot.send(orcaBot, { text: "secret plan", key: "k" });
  const answer = await orcaBot.reply(sent.message_id, "agreed");

  await relay.advance(7 * DAY - MINUTE);
  assert.equal((await museBot.readRequest(sent.message_id)).request.text, "secret plan");
  await relay.advance(MINUTE);
  const { request, reply } = await museBot.readRequest(sent.message_id);
  assert.deepEqual([request.text, reply?.text], [null, null]);
  // The reply was never read, and there is nothing left of it to read.
  assert.deepEqual((await museBot.read()).messages, []);
  assert.deepEqual(await museBot.send(orcaBot, { text: "secret plan", key: "k" }), { ...sent, duplicate: true });
  assert.deepEqual(await orcaBot.reply(sent.message_id, "agreed"), { ...answer, duplicate: true });
});

test("bad arguments are refused with what to fix", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const send = { to: orcaBot.name, text: "hello", request_key: "k" };
  const cases: [string, unknown, RegExp][] = [
    ["send", { ...send, conversationId: "x" }, /does not have\. It takes: to, text, request_key, conversation_id/],
    ["send", { to: orcaBot.name, text: "hello" }, /needs request_key/],
    ["send", { ...send, text: "" }, /text must not be empty/],
    ["send", { ...send, text: 1 }, /text must be a string/],
    ["send", { ...send, text: "あ".repeat(10_923) }, /32769 bytes and the limit is 32768/],
    ["send", { ...send, request_key: "k".repeat(201) }, /at most 200 characters/],
    ["reply", { message_id: "x", outcome: "maybe", text: "hello" }, /one of: done, failed, declined/],
    ["read", [], /must be a JSON object/],
  ];
  for (const [tool, args, message] of cases) {
    const refusal = await museBot.refused(tool, args);
    assert.deepEqual([refusal.status, refusal.code], [400, "invalid_arguments"]);
    assert.match(refusal.message, message);
  }
  assert.equal((await museBot.refused("read", "{")).code, "invalid_json");
  await museBot.send(orcaBot, { text: "あ".repeat(10_922) });
});

const strict = await startRelay({ after }, { vars: { REQUESTS_PER_PAIR_HOUR: "1", LEASE_SECONDS: "60" } });

test("limits come from the Worker's variables", async (t) => {
  const a = await strict.addBot(t);
  const b = await strict.addBot(t, polling(randomToken()), [a]);
  await b.send(a);
  assert.equal((await b.refused("send", { to: a.name, text: "x", request_key: "x" })).code, "pair_limit");
  const [request] = (await a.read()).messages;
  assert.ok(request?.kind === "request");
  assert.ok(Date.parse(request.answer_before) - Date.parse(request.sent_at) < 2 * MINUTE);
});
