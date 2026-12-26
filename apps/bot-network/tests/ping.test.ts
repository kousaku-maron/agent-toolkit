import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { join } from "node:path";
import { after, test } from "node:test";
import type { AdminResult, PingStatus } from "../src/admin.ts";
import { addPair, FakeOrca, HOUR, MINUTE, randomToken, ROOT, SECOND, sha256, SHARED_BY_MANY_TESTS, startRelay, until, type Bot, type Failure, type Scope, type TestRelay } from "./harness.ts";

const relay = await startRelay({ after }, { vars: SHARED_BY_MANY_TESTS });
const strict = await startRelay({ after }, { vars: { WAKES_PER_BOT_HOUR: "1" } });
const kept = await startRelay({ after }, { persist: true });

const ping = ({ owner }: TestRelay, bot: Bot) => owner.run(["ping", bot.name]);

const pingOf = (result: AdminResult): PingStatus => {
  assert.ok("ping" in result);
  return result.ping;
};
const start = async ({ admin }: TestRelay, bot: Bot) => pingOf(await admin({ op: "ping", bot: bot.name }));
const statusOf = async ({ admin }: TestRelay, bot: Bot, { ping_id }: PingStatus) => pingOf(await admin({ op: "ping-status", bot: bot.name, pingId: ping_id }));

/** Sends a command to the relay that it refuses. */
async function refused({ url }: TestRelay, command: object, key: string): Promise<string> {
  const response = await fetch(`${url}/admin`, { method: "POST", headers: { Authorization: `Bearer ${key}` }, body: JSON.stringify(command) });
  assert.equal(response.ok, false);
  return ((await response.json()) as Failure).error.code;
}

/** The webhook of a routine, which answers each call as the test says. */
async function startRoutine(t: Scope) {
  const receiver = await FakeOrca.start(t);
  receiver.manual = true;
  return {
    wake: receiver.wake,
    answer: async (status: number, body = "") => void (await receiver.nextWake()).response.writeHead(status).end(body),
  };
}

test("a webhook bot gets one signal without a message, and its read ends the ping", async (t) => {
  const { orca, orcaBot } = await addPair(t, relay);
  const run = ping(relay, orcaBot);
  const wake = await orca.nextWake();
  assert.deepEqual(Object.keys(JSON.parse(wake.body)), ["event", "wake_id"]);
  assert.equal(wake.headers.authorization, `Bearer ${orca.bearer}`);
  assert.deepEqual((await orcaBot.read()).messages, []);

  const { code, stdout, stderr } = await run;
  assert.equal(code, 0, stderr);
  assert.match(stdout, /^Signal sent {6}OK \(the webhook accepted it\)\nWaiting up to 300 s for .*\nBot called read {2}OK \(\d+ s\)\n$/);
  assert.equal((await relay.status(orcaBot)).last_wake?.result, "accepted");
  await relay.advance(HOUR);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  for (const secret of [orca.path, orca.bearer, orcaBot.key, relay.owner.secret("admin.key")]) assert.equal((stdout + stderr).includes(secret), false);
});

test("a polling bot sees the signal at its next look, and then reads", async (t) => {
  const { muse, museBot } = await addPair(t, relay);
  assert.equal((await muse.look()).status, 304);
  const run = ping(relay, museBot);
  await muse.nextSignal();
  assert.equal((await muse.look()).status, 304);
  await museBot.read();
  const { code, stdout, stderr } = await run;
  assert.equal(code, 0, stderr);
  assert.match(stdout, /^Signal sent {6}OK .*\nWaiting up to 310 s .*\nSignal seen {6}OK \(\d+ s\)\nBot called read {2}OK \(\d+ s\)\n$/);
  assert.equal(stdout.includes(muse.url), false);
});

test("a polling bot that reads on its schedule, without its signal URL, passes too", async (t) => {
  const { museBot } = await addPair(t, relay);
  const run = ping(relay, museBot);
  await until(async () => (await relay.status(museBot)).last_wake !== null);
  await museBot.read();
  const { code, stdout } = await run;
  assert.equal(code, 0);
  assert.match(stdout, /Signal seen {6}SKIPPED .*\nBot called read {2}OK/);
});

test("a signal that fails says why, and nothing tries it again", async (t) => {
  for (const [status, body, reason, help] of [
    [404, "", "HTTP 404", /set-wake/],
    [503, "", "HTTP 503", /wait a minute/],
    [200, '{"status":"paused"}', "the receiver says paused", /automation is turned on/],
  ] as const) {
    const { orca, orcaBot } = await addPair(t, relay);
    orca.manual = true;
    const run = ping(relay, orcaBot);
    (await orca.nextWake()).response.writeHead(status).end(body);
    const { code, stdout, stderr } = await run;
    assert.equal(code, 1);
    assert.equal(stdout, `Signal sent      FAILED (${reason})\n`);
    assert.match(stderr, help);
    assert.ok((await relay.status(orcaBot)).last_wake?.result.includes(reason.replace("the receiver says ", "")));
    await relay.advance(10 * MINUTE);
    await relay.quiet();
    assert.deepEqual(orca.wakes, []);
  }
});

test("a ping of a Grok Bot ends with its read, and one that stops names the places to look in Grok Bot", async (t) => {
  const routine = await startRoutine(t);
  const bot = await relay.addBot(t, routine.wake, "grok");
  const good = ping(relay, bot);
  await routine.answer(200);
  await bot.read();
  const { code, stdout, stderr } = await good;
  assert.equal(code, 0, stderr);
  assert.match(stdout, /^Signal sent {6}OK \(the webhook accepted it\)\n.*\nBot called read {2}OK/);

  for (const [status, body, reason, help] of [
    [401, "", "HTTP 401", /started no run\..* open the routine bot-network on the Details tab\..* choose Resume\..* its Webhook section again, .*set-wake/],
    [429, "", "HTTP 429", /no usable answer\..* over its limit of runs in an hour/],
    [200, '{"status":"ignored"}', "the receiver says ignored", /When to run shows a webhook without a filter/],
  ] as const) {
    const run = ping(relay, bot);
    await routine.answer(status, body);
    const failed = await run;
    assert.equal(failed.code, 1);
    assert.equal(failed.stdout, `Signal sent      FAILED (${reason})\n`);
    assert.match(failed.stderr, help);
    assert.doesNotMatch(failed.stderr, /automation/);
  }

  const silent = ping(relay, bot);
  await routine.answer(200);
  await relay.quiet();
  await relay.moveClock(301 * SECOND);
  const noRead = await silent;
  assert.equal(noRead.code, 1);
  assert.match(noRead.stderr, /has not called read\. Open its chat in Grok Bot and look for an approval card\..*Expired/);
});

test("a bot that does not come fails the ping at the step where it stopped", async (t) => {
  const { orca, muse, orcaBot, museBot } = await addPair(t, relay);
  const webhook = ping(relay, orcaBot);
  await orca.nextWake();
  await relay.quiet();
  await relay.moveClock(301 * SECOND);
  const noRead = await webhook;
  assert.equal(noRead.code, 1);
  assert.match(noRead.stdout, /Signal sent {6}OK .*\n.*\nBot called read {2}NO \(300 s\)\n$/);
  assert.match(noRead.stderr, /got the signal but has not called read\. Open the chat/);

  const unseen = ping(relay, museBot);
  await until(async () => (await relay.status(museBot)).last_wake !== null);
  await relay.moveClock(311 * SECOND);
  const noLook = await unseen;
  assert.equal(noLook.code, 1);
  assert.match(noLook.stdout, /Signal seen {6}NO \(310 s\)\n$/);
  assert.match(noLook.stderr, /Do the setup of bot-network/);

  await muse.nextSignal();
  const seen = ping(relay, museBot);
  await muse.nextSignal();
  await relay.moveClock(311 * SECOND);
  const looked = await seen;
  assert.equal(looked.code, 1);
  assert.match(looked.stdout, /Signal seen {6}OK .*\nBot called read {2}NO \(310 s\)\n$/);
});

test("a bot that cannot be woken gets no signal, and the owner reads what to do", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, strict);
  await strict.owner.bots(["add", "unset", "orca", "--about", "helps with tests"]);
  await strict.admin({ op: "disable", bot: museBot.name });
  await strict.admin({ op: "ping", bot: orcaBot.name });
  await orca.nextWake();
  await orcaBot.read();
  for (const [name, message] of [
    ["unset", /setup of unset is not finished, so no signal was sent\. Ask the bot/],
    [museBot.name, /turned off, so no signal was sent\. Run bot-network enable/],
    ["nobody", /no bot named nobody/],
    [orcaBot.name, /woken bot-\w+ 1 times in an hour, so no signal was sent\. Try again after 20\d\d-/],
  ] as const) {
    const { code, stdout, stderr } = await strict.owner.run(["ping", name]);
    assert.equal(code, 1);
    assert.equal(stdout, "");
    assert.match(stderr, message);
  }
  await strict.quiet();
  assert.deepEqual(orca.wakes, []);

  await strict.moveClock(HOUR);
  await strict.admin({ op: "ping", bot: orcaBot.name });
  await orca.nextWake();
});

test("a ping counts for the hour, so it holds back the wake of a message as any other does", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, strict);
  await strict.admin({ op: "ping", bot: orcaBot.name });
  await orca.nextWake();
  await strict.quiet();
  await orcaBot.read();
  await museBot.send(orcaBot);
  await strict.quiet();
  assert.match((await strict.status(orcaBot)).last_wake?.result ?? "", /^held back/);
  // The refused ping leaves the wake of the message in its place.
  assert.equal(await refused(strict, { op: "ping", bot: orcaBot.name }, strict.owner.secret("admin.key")), "wake_limit");
  await strict.advance(HOUR);
  await orca.nextWake();
  assert.equal((await orcaBot.read()).messages.length, 1);
});

test("a request that waits is handed out once, whether the ping reaches the bot or not", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  const { message_id } = await museBot.send(orcaBot);
  (await orca.nextWake()).response.writeHead(500).end();
  await until(async () => (await relay.status(orcaBot)).last_wake?.result === "will retry: HTTP 500");

  const failed = await start(relay, orcaBot);
  (await orca.nextWake()).response.writeHead(502).end();
  await until(async () => (await statusOf(relay, orcaBot, failed)).signal.state === "failed");
  // The request is still there, so its wake goes on.
  assert.equal((await relay.status(orcaBot)).last_wake?.result, "will retry: HTTP 502");
  await relay.advance(MINUTE);
  (await orca.nextWake()).response.writeHead(500).end();
  await until(async () => (await relay.status(orcaBot)).last_wake?.result === "will retry: HTTP 500");

  const reached = await start(relay, orcaBot);
  (await orca.nextWake()).response.writeHead(200).end();
  assert.deepEqual((await orcaBot.read()).messages.map((message) => message.message_id), [message_id]);
  assert.deepEqual((await orcaBot.read()).messages, []);
  assert.notEqual((await statusOf(relay, orcaBot, reached)).read_after_seconds, null);
  await orcaBot.reply(message_id);
  await relay.advance(10 * MINUTE);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
  assert.equal((await museBot.read()).messages.length, 1);
});

test("a request that comes during the call of a ping gets a wake of its own", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await start(relay, orcaBot);
  const first = await orca.nextWake();
  await museBot.send(orcaBot);
  assert.deepEqual(orca.wakes, []);
  first.response.writeHead(200).end();
  await relay.quiet();
  await relay.advance(0);
  const second = await orca.nextWake();
  assert.notEqual(second.body, first.body);
  second.response.writeHead(200).end();
});

test("while the relay calls the bot for a message, a ping makes no second call", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  orca.manual = true;
  await museBot.send(orcaBot);
  const wake = await orca.nextWake();
  assert.equal(await refused(relay, { op: "ping", bot: orcaBot.name }, relay.owner.secret("admin.key")), "wake_busy");
  wake.response.writeHead(200).end();
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);
});

test("only a read that began after the ping counts", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  await orcaBot.read();
  const started = await start(relay, orcaBot);
  await orca.nextWake();
  assert.equal((await statusOf(relay, orcaBot, started)).read_after_seconds, null);
  // Neither another bot's read, nor another call of this bot.
  await museBot.read();
  await orcaBot.listBots();
  assert.equal((await statusOf(relay, orcaBot, started)).read_after_seconds, null);
  await orcaBot.read();
  assert.notEqual((await statusOf(relay, orcaBot, started)).read_after_seconds, null);
});

test("a second ping goes on with the signal of the first, also after Ctrl+C, until the bot has read", async (t) => {
  const { orca, orcaBot } = await addPair(t, relay);
  const stopped = spawn(process.execPath, [join(ROOT, "scripts/bots.ts"), "ping", orcaBot.name], {
    env: { PATH: process.env.PATH, HOME: relay.owner.home },
    stdio: "ignore",
  });
  await orca.nextWake();
  await relay.quiet();
  stopped.kill("SIGINT");
  assert.deepEqual(await once(stopped, "exit"), [null, "SIGINT"]);

  await relay.moveClock(20 * SECOND);
  await relay.usage();
  const again = ping(relay, orcaBot);
  await until(async () => (await relay.usage()).invocations.admin !== undefined, "the second ping");
  const third = await start(relay, orcaBot);
  await orcaBot.read();
  const { code, stdout } = await again;
  assert.equal(code, 0);
  assert.match(stdout, /^An earlier ping sent its signal 2\d s ago/);
  assert.notEqual((await statusOf(relay, orcaBot, third)).read_after_seconds, null);
  await relay.quiet();
  assert.deepEqual(orca.wakes, []);

  assert.notEqual((await start(relay, orcaBot)).ping_id, third.ping_id);
  await orca.nextWake();
});

test("a ping that nobody waits for any more is forgotten", async (t) => {
  const { orca, orcaBot } = await addPair(t, relay);
  const { ping_id } = await start(relay, orcaBot);
  await orca.nextWake();
  const ask = { op: "ping-status", bot: orcaBot.name, pingId: ping_id };
  await relay.advance(14 * MINUTE);
  await statusOf(relay, orcaBot, { ping_id } as PingStatus);
  await relay.advance(MINUTE);
  await relay.quiet();
  assert.equal(await refused(relay, ask, relay.owner.secret("admin.key")), "ping_ended");
});

test("a change of the bot ends the ping, and a refused change does not", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const run = ping(relay, orcaBot);
  await orca.nextWake();
  const started = await start(relay, orcaBot);
  const ownerKey = relay.owner.secret("admin.key");
  const newKey = sha256(randomToken());
  assert.equal(await refused(relay, { op: "add", bot: orcaBot.name, service: "orca", about: "about", keyHash: newKey }, ownerKey), "bot_exists");
  assert.equal((await statusOf(relay, orcaBot, started)).ping_id, started.ping_id);
  await relay.admin({ op: "rotate-key", bot: orcaBot.name, keyHash: newKey });
  const { code, stderr } = await run;
  assert.equal(code, 1);
  assert.match(stderr, /This ping has ended.* Run the command again/);

  const polling = await start(relay, museBot);
  await museBot.createSignalUrl();
  assert.equal(await refused(relay, { op: "ping-status", bot: museBot.name, pingId: polling.ping_id }, ownerKey), "ping_ended");
});

test("a ping goes on after the relay stopped, and the next one sends no other signal", async (t) => {
  const { orca, muse, orcaBot, museBot } = await addPair(t, kept);
  const [webhook, polling] = [await start(kept, orcaBot), await start(kept, museBot)];
  await orca.nextWake();
  await kept.quiet();
  await kept.restart();
  assert.equal((await start(kept, orcaBot)).ping_id, webhook.ping_id);
  assert.equal((await start(kept, museBot)).ping_id, polling.ping_id);
  await kept.quiet();
  assert.deepEqual(orca.wakes, []);
  await muse.nextSignal();
  await orcaBot.read();
  await kept.restart();
  assert.notEqual((await statusOf(kept, orcaBot, webhook)).read_after_seconds, null);
  const { looked_after_seconds, read_after_seconds } = await statusOf(kept, museBot, polling);
  assert.notEqual(looked_after_seconds, null);
  assert.equal(read_after_seconds, null);
});

test("a ping whose call the relay did not end says so, and the next one sends a signal", async (t) => {
  const { orca, orcaBot } = await addPair(t, kept);
  orca.manual = true;
  const lost = await start(kept, orcaBot);
  const call = await orca.nextWake();
  await kept.restart();
  call.response.destroy();
  assert.equal((await statusOf(kept, orcaBot, lost)).signal.state, "calling");
  await kept.advance(MINUTE);
  await kept.quiet();
  assert.deepEqual((await statusOf(kept, orcaBot, lost)).signal, { state: "failed", cause: "unreachable", reason: "the relay stopped during the call" });
  assert.deepEqual(orca.wakes, []);
  assert.notEqual((await start(kept, orcaBot)).ping_id, lost.ping_id);
  (await orca.nextWake()).response.writeHead(200).end();
});

test("a command that joins a ping waits for the rest of it, and says how to send a new signal", async (t) => {
  const { orca, orcaBot } = await addPair(t, relay);
  await start(relay, orcaBot);
  await orca.nextWake();
  await relay.quiet();
  await relay.moveClock(290 * SECOND);
  await relay.usage();
  const run = ping(relay, orcaBot);
  await until(async () => (await relay.usage()).invocations.admin !== undefined, "the joined ping");
  await relay.moveClock(20 * SECOND);
  const { code, stdout, stderr } = await run;
  assert.equal(code, 1);
  assert.match(stdout, /Waiting up to (10|[5-9]) s for/);
  assert.match(stderr, /run the command again\. It then sends a new one/);
  await start(relay, orcaBot);
  await orca.nextWake();
});

test("a bot can neither send a ping nor ask about one", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const { ping_id } = await start(relay, museBot);
  for (const key of [orcaBot.key, museBot.key, randomToken()]) {
    assert.equal(await refused(relay, { op: "ping", bot: orcaBot.name }, key), "unauthorized");
    assert.equal(await refused(relay, { op: "ping-status", bot: museBot.name, pingId: ping_id }, key), "unauthorized");
  }
  assert.equal((await museBot.refused("ping", {})).status, 404);
  assert.deepEqual(orca.wakes, []);
});

test("waiting for a ping reads one row, and so does a look or a read of its bot", async (t) => {
  const { orca, orcaBot, museBot, muse } = await addPair(t, relay);
  const cost = async (work: () => Promise<unknown>) => {
    await relay.quiet();
    await relay.usage();
    await work();
    await relay.quiet();
    const { rowsRead, rowsWritten, alarm } = await relay.usage();
    assert.equal(alarm, null);
    return { rowsRead, rowsWritten };
  };
  const [lookBefore, readBefore] = [await cost(() => muse.look()), await cost(() => orcaBot.read())];
  const started = await start(relay, orcaBot);
  await orca.nextWake();
  await start(relay, museBot);
  assert.deepEqual(await cost(() => statusOf(relay, orcaBot, started)), { rowsRead: 1, rowsWritten: 0 });
  // The first look and the first read each write down when they came.
  await muse.look();
  await orcaBot.read();
  const [look, read] = [await cost(() => muse.look()), await cost(() => orcaBot.read())];
  assert.deepEqual(look, { rowsRead: lookBefore.rowsRead + 1, rowsWritten: 0 });
  assert.deepEqual(read, { rowsRead: readBefore.rowsRead + 1, rowsWritten: readBefore.rowsWritten });
  const whole = await cost(() => start(relay, orcaBot));
  t.diagnostic(`rows of one ping: ${whole.rowsRead} read, ${whole.rowsWritten} written`);
  assert.ok(whole.rowsWritten <= 10, `${whole.rowsWritten} rows written`);
});
