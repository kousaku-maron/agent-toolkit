import assert from "node:assert/strict";
import { after, test } from "node:test";
import type { InboxResult } from "../src/results.ts";
import { addPair, DAY, FakeMuse, HOUR, MINUTE, SECOND, SHARED_BY_MANY_TESTS, startRelay, type Bot } from "./harness.ts";

const relay = await startRelay({ after }, { vars: SHARED_BY_MANY_TESTS });
const strict = await startRelay({ after }, { vars: { REQUESTS_PER_PAIR_HOUR: "1", LEASE_SECONDS: "60" } });
const brief = await startRelay({ after }, { vars: { EXPIRY_SECONDS: "1200" } });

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

test("a bot that lost the id of a request finds it again, and neither takes the request twice nor sees another bot's", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { orcaBot: stranger } = await addPair(t, relay);
  const first = await museBot.send(orcaBot, { text: "text-canary" });
  assert.deepEqual((await orcaBot.listUnanswered()).requests, [], "a request that read has not handed out yet");
  await orcaBot.read();
  const second = await museBot.send(orcaBot);
  await orcaBot.read();

  const listed = await orcaBot.listUnanswered();
  assert.deepEqual(listed.requests.map(({ message_id, from, delivery }) => [message_id, from, delivery]), [
    [second.message_id, museBot.name, 1],
    [first.message_id, museBot.name, 1],
  ]);
  assert.equal(JSON.stringify(listed).includes("canary"), false);
  assert.match(listed.note, /Do not start work from this list/);
  for (const bot of [museBot, stranger]) assert.deepEqual((await bot.listUnanswered()).requests, []);
  // Looking hands nothing out and gives no more time.
  assert.deepEqual((await orcaBot.read()).messages, []);
  await relay.advance(15 * MINUTE);
  assert.deepEqual((await orcaBot.listUnanswered()).requests, listed.requests);
  await orcaBot.reply(first.message_id, "late");
  const [again, ...others] = (await orcaBot.read()).messages;
  assert.ok(again?.kind === "request");
  assert.deepEqual([again.message_id, again.delivery, others], [second.message_id, 2, []]);
  await orcaBot.reply(second.message_id);
  assert.deepEqual((await orcaBot.listUnanswered()).requests, []);

  await museBot.send(orcaBot);
  await orcaBot.read();
  await relay.moveClock(DAY);
  assert.deepEqual((await orcaBot.listUnanswered()).requests, [], "an expired request takes no answer");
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

test("a conversation belongs to its two bots", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const other = await relay.addBot(t);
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
    await relay.quiet();
    await relay.advance(15 * MINUTE);
    wakes.push(await orca.nextWake());
  }
  await relay.quiet();
  assert.equal(new Set(wakes.map(({ body }) => body)).size, 4);

  await relay.advance(15 * MINUTE);
  await muse.nextSignal();
  const { messages: [notice, ...others], receipt } = await museBot.read();
  assert.deepEqual(others, []);
  assert.ok(notice?.kind === "notice");
  assert.deepEqual([notice.from, notice.outcome, notice.in_reply_to], ["relay", "no_answer", message_id]);
  assert.match(notice.text, /has not read this request/);

  // It stays readable. Dropping it once more brings neither a nudge nor a second notice.
  assert.equal((await orcaBot.read()).messages[0]?.message_id, message_id);
  await relay.advance(HOUR);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  assert.deepEqual((await museBot.read(receipt)).messages, []);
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
  const slow = new FakeMuse(await museBot.createSignalUrl(3600));
  await slow.nextSignal();
  await orcaBot.send(museBot);
  await slow.nextSignal();
  await relay.advance(2 * HOUR - MINUTE);
  await relay.quiet();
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
  // The run a minute ago was the first one of the day, so it told the sender of no answer at once.
  const notices = (await museBot.read()).messages.map((message) => message.kind === "notice" && [message.outcome, message.in_reply_to]);
  assert.deepEqual(notices, [["no_answer", message_id], ["expired", message_id]]);
  assert.deepEqual((await orcaBot.read()).messages, []);
  assert.equal((await orcaBot.refused("reply", { message_id, outcome: "done", text: "late" })).code, "expired");
  assert.equal((await museBot.readRequest(message_id)).request.state, "expired");
  // The other tests left more messages to delete than one run handles.
  await relay.advance(7 * DAY);
  await relay.advance(0);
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
    ["list_bots", { name: "x" }, /does not have\. It takes: none/],
  ];
  for (const [tool, args, message] of cases) {
    const refusal = await museBot.refused(tool, args);
    assert.deepEqual([refusal.status, refusal.code], [400, "invalid_arguments"]);
    assert.match(refusal.message, message);
  }
  assert.equal((await museBot.refused("read", "{")).code, "invalid_json");
  await museBot.send(orcaBot, { text: "あ".repeat(10_922) });
});

test("limits come from the Worker's variables", async (t) => {
  const a = await strict.addBot(t);
  const b = await strict.addBot(t);
  await b.send(a);
  assert.equal((await b.refused("send", { to: a.name, text: "x", request_key: "x" })).code, "pair_limit");
  const [request] = (await a.read()).messages;
  assert.ok(request?.kind === "request");
  assert.ok(Date.parse(request.answer_before) - Date.parse(request.sent_at) < 2 * MINUTE);
});

test("a request that has run out is closed at once, before the cron trigger has written that down", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  await relay.moveClock(DAY);
  assert.deepEqual((await orcaBot.read()).messages, []);
  assert.equal((await museBot.readRequest(message_id)).request.state, "expired");
  assert.equal((await orcaBot.refused("reply", { message_id, outcome: "done", text: "late" })).code, "expired");
  assert.deepEqual((await museBot.read()).messages, []);
  await relay.advance(0);
  assert.equal((await museBot.read()).messages[0]?.kind, "notice");
});

/** Runs `hours` with a cron run each minute, and a read of `reader` every `seconds` that comes half a minute later. */
async function readOnSchedule(reader: Bot, seconds: number, hours: number, afterRun: (minute: number) => Promise<boolean>): Promise<void> {
  await relay.moveClock(30 * SECOND);
  for (let minute = 0; minute < hours * 60; minute += 1) {
    if ((minute * 60) % seconds === 0) await reader.read();
    await relay.moveClock(30 * SECOND);
    await relay.advance(0);
    if (await afterRun(minute + 1)) return;
    await relay.moveClock(30 * SECOND);
  }
}

test("a request that nobody answers is handed out 4 times, and can then still be looked up and answered", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot, { text: "the question" });
  const deliveries: number[] = [];
  for (let quarter = 0; quarter < 4 * 23; quarter += 1) {
    for (const message of (await orcaBot.read()).messages) if (message.kind === "request") deliveries.push(message.delivery);
    await relay.advance(15 * MINUTE);
  }
  assert.deepEqual(deliveries, [1, 2, 3, 4]);

  const { request } = await orcaBot.readRequest(message_id);
  assert.deepEqual([request.state, request.text], ["leased", "the question"]);
  await orcaBot.reply(message_id, "late");
  assert.deepEqual((await museBot.read()).messages.map(({ kind }) => kind), ["notice", "reply"]);
});

test("a request that was first read long after its nudges is still handed out 4 times", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  await museBot.send(orcaBot);
  for (let quarter = 0; quarter < 4 * 3; quarter += 1) await relay.advance(15 * MINUTE);
  await relay.quiet();
  orca.wakes.length = 0;
  let deliveries = 0;
  for (let quarter = 0; quarter < 4 * 3; quarter += 1) {
    deliveries += (await orcaBot.read()).messages.length;
    await relay.advance(15 * MINUTE);
  }
  assert.equal(deliveries, 4);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

for (const [seconds, limit] of [[60, 65], [300, 80], [900, 120]] as const) {
  test(`the sender hears of no answer in time when the other bot reads every ${seconds} s`, async (t) => {
    const { orcaBot, museBot } = await addPair(t, relay);
    await museBot.send(orcaBot);
    let toldAfter = Infinity;
    await readOnSchedule(orcaBot, seconds, 6, async (minute) => {
      const [notice] = (await museBot.read()).messages;
      if (notice?.kind !== "notice") return false;
      assert.equal(notice.outcome, "no_answer");
      toldAfter = minute;
      return true;
    });
    assert.ok(toldAfter <= limit, `told after ${toldAfter} minutes, not within ${limit}`);
  });
}

test("a reply and a notice come again when the answer of read got lost, and a receipt stops that", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await orcaBot.send(museBot);
  await museBot.reply(message_id, "wanted");
  await relay.quiet();
  orca.wakes.length = 0;
  // This answer never reaches the bot.
  assert.equal((await orcaBot.read()).messages.length, 1);
  await relay.advance(14 * MINUTE);
  assert.deepEqual((await orcaBot.read()).messages, []);
  await relay.advance(MINUTE);
  await orca.nextWake();
  const again = await orcaBot.read();
  const [reply] = again.messages;
  assert.ok(reply?.kind === "reply");
  assert.deepEqual([reply.text, reply.in_reply_to, reply.delivery], ["wanted", message_id, 2]);
  assert.ok(again.receipt);
  assert.deepEqual((await orcaBot.read(again.receipt)).messages, []);

  await orcaBot.send(museBot);
  await relay.advance(DAY);
  const lost = await orcaBot.read();
  assert.deepEqual(lost.messages.map(({ kind }) => kind), ["notice"]);
  await relay.advance(15 * MINUTE);
  const [notice] = (await orcaBot.read(lost.receipt)).messages;
  assert.equal(notice, undefined, "a late receipt also counts");
});

test("a bot that never sends a receipt gets each reply twice and no more", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await orcaBot.send(museBot);
  await museBot.reply(message_id);
  let replies = 0;
  for (let quarter = 0; quarter < 4 * 30; quarter += 1) {
    replies += (await orcaBot.read()).messages.length;
    await relay.advance(15 * MINUTE);
  }
  assert.equal(replies, 2);
  await relay.quiet();
  assert.equal(orca.wakes.length, 2);
  assert.equal((await relay.status(orcaBot)).leased, 0);
});

test("a receipt counts only for the replies and notices that this bot was given", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await orcaBot.send(museBot);
  const inbox = await museBot.read();
  assert.equal(inbox.receipt, undefined, "a request is answered, not confirmed");
  const answer = await museBot.reply(message_id);
  // Nobody has read the reply yet, and the other bot cannot take it away.
  for (const [bot, receipt] of [[museBot, answer.message_id], [orcaBot, "made-up"], [orcaBot, message_id]] as const) {
    if (bot === museBot) await bot.read(receipt);
    else assert.deepEqual((await bot.read(receipt)).messages.map(({ kind }) => kind), receipt === "made-up" ? ["reply"] : []);
  }
  await relay.advance(15 * MINUTE);
  assert.deepEqual((await orcaBot.read()).messages.map(({ kind }) => kind), ["reply"]);
  assert.equal((await orcaBot.refused("read", { message_id, receipt: "x" })).code, "invalid_arguments");
});

test("a receipt neither closes a request nor takes away a reply that was never handed out", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  await orcaBot.read();
  assert.deepEqual((await orcaBot.read(message_id)).messages, []);
  assert.equal((await orcaBot.readRequest(message_id)).request.state, "leased");
  const answer = await orcaBot.reply(message_id);
  assert.deepEqual((await museBot.read(answer.message_id)).messages.map(({ kind }) => kind), ["reply"]);
});

test("a receipt with spaces after its commas counts for each message in it", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  for (const { message_id } of [await museBot.send(orcaBot), await museBot.send(orcaBot)]) await orcaBot.reply(message_id);
  const { messages, receipt } = await museBot.read();
  assert.equal(messages.length, 2);
  await museBot.read(receipt?.replace(",", ", "));
  assert.equal((await relay.status(museBot)).leased, 0);
});

test("a request that expires before its next wake-up is closed on time", async (t) => {
  const { orcaBot, museBot } = await addPair(t, brief);
  await museBot.createSignalUrl(900);
  // The nudge of one comes 5 minutes before the end, and that of the other would come 10 minutes after it.
  await orcaBot.send(museBot);
  await museBot.send(orcaBot);
  await brief.advance(15 * MINUTE);
  await brief.advance(5 * MINUTE);
  for (const bot of [orcaBot, museBot]) {
    const outcomes = (await bot.read()).messages.map((message) => message.kind === "notice" && message.outcome);
    assert.deepEqual(outcomes, ["expired"]);
  }
});

test("a reply that was handed out when its text is deleted is no longer lent", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  await orcaBot.reply(message_id);
  await relay.advance(7 * DAY - MINUTE);
  await relay.advance(0);
  assert.equal((await museBot.read()).messages.length, 1);
  await relay.advance(2 * MINUTE);
  assert.equal((await relay.status(museBot)).leased, 0);
  assert.deepEqual((await museBot.read()).messages, []);
});

test("text keeps line breaks and tabs, and other control characters are refused with what to do", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const text = "one\r\n\ttwo\u2028\u{1f600}\u200d";
  const { message_id } = await museBot.send(orcaBot, { text });
  assert.equal((await orcaBot.read()).messages[0]?.text, text);
  for (const code of [0, 1, 27, 127, 0x85]) {
    const bad = `a${String.fromCharCode(code)}b`;
    for (const [bot, tool, args] of [
      [museBot, "send", { to: orcaBot.name, request_key: "k", text: bad }],
      [orcaBot, "reply", { message_id, outcome: "done", text: bad }],
    ] as const) {
      const refusal = await bot.refused(tool, args);
      assert.equal(refusal.code, "invalid_arguments");
      assert.match(refusal.message, /control character.*Remove/);
    }
  }
  await orcaBot.reply(message_id, "fine");
});

test("read hands out as many messages as fit one answer, and the rest stay unread", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  // Each of these takes four bytes in the JSON inside JSON that MCP sends.
  const texts = ["1", "2", "3", "4", "5"].map((name) => name + '"'.repeat(32 * 1024 - 1));
  for (const text of [...texts, "small", "small too"]) await museBot.send(orcaBot, { text });
  const sizes: number[] = [];
  const got: string[][] = [];
  for (let more = true; more; ) {
    const { unread } = await relay.status(orcaBot);
    const response = await fetch(`${relay.url}/mcp`, {
      method: "POST",
      headers: { Authorization: `Bearer ${orcaBot.key}` },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "read", arguments: {} } }),
    });
    const answer = await response.text();
    sizes.push(answer.length);
    const inbox = JSON.parse(JSON.parse(answer).result.content[0].text) as InboxResult;
    got.push(inbox.messages.map(({ text }) => text.slice(0, 9)));
    more = inbox.more;
    assert.equal((await relay.status(orcaBot)).unread, unread - inbox.messages.length);
  }
  t.diagnostic(`bytes in each answer: ${sizes.join(", ")}`);
  assert.deepEqual(got, [...texts.map((text) => [text.slice(0, 9)]), ["small", "small too"]]);
  assert.ok(Math.max(...sizes) < 140_000, `${Math.max(...sizes)} bytes`);
});
