import assert from "node:assert/strict";
import { after, test } from "node:test";
import { addPair, FakeOrca, HOUR, MINUTE, polling, randomToken, startRelay, type Bot, type Scope, type TestRelay } from "./harness.ts";

const MINUTES_PER_DAY = 1440;
const WAKES_PER_HOUR = 30;
const REQUESTS_PER_HOUR = 30;
// A bot's hour starts with a wake, so a day can touch 25 of them.
const MOST_WAKES_PER_DAY = 25 * WAKES_PER_HOUR;

/** Runs the relay for a day, a cron run each minute, and returns what that used. */
async function runDay(relay: TestRelay, everyMinute: (minute: number) => Promise<void> = async () => {}) {
  await relay.quiet();
  await relay.usage();
  for (let minute = 0; minute < MINUTES_PER_DAY; minute += 1) {
    await everyMinute(minute);
    await relay.advance(MINUTE);
    await relay.quiet();
  }
  return relay.usage();
}

async function addWebhookBot(t: Scope, relay: TestRelay, status = 200): Promise<{ bot: Bot; orca: FakeOrca }> {
  const orca = await FakeOrca.start(t);
  orca.status = status;
  return { orca, bot: await relay.addBot(t, orca.wake) };
}

const idle = await startRelay({ after }, { persist: true });

test("a run with nothing to do writes no row and reads next to none, also when the object starts cold", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, idle);
  // Finished exchanges and a request that waits for its answer: rows that a run must not look at.
  for (let exchange = 0; exchange < 9; exchange += 1) {
    const { message_id } = await museBot.send(orcaBot);
    await orcaBot.read();
    if (exchange < 8) await orcaBot.reply(message_id);
  }
  await museBot.read();
  await orca.nextWake();
  await idle.quiet();

  await idle.usage();
  await idle.cron();
  const warm = await idle.usage();
  await idle.restart();
  await idle.cron();
  const cold = await idle.usage();
  t.diagnostic(`rows read by an idle run: ${warm.rowsRead} warm, ${cold.rowsRead} cold`);
  for (const usage of [warm, cold]) {
    assert.deepEqual(usage.invocations, { tick: 1 });
    assert.equal(usage.rowsWritten, 0);
    assert.ok(usage.rowsRead <= 10, `${usage.rowsRead} rows read`);
  }
});

const troubled = await startRelay({ after });

test("a day of broken webhooks, silent bots, a ring and timers stuck in the past stays within its bounds", async (t) => {
  const asker = await troubled.addBot(t, polling(randomToken()));
  const silent = await troubled.addBot(t, polling(randomToken()));
  const refusing = await addWebhookBot(t, troubled, 401);
  const failing = await addWebhookBot(t, troubled, 500);
  const stuckWake = await addWebhookBot(t, troubled, 500);
  const stuckReply = await addWebhookBot(t, troubled);
  const ring = await Promise.all([1, 2, 3].map(() => addWebhookBot(t, troubled)));
  let calls = 0;
  const counted = async <T>(call: Promise<T>): Promise<T> => {
    calls += 1;
    return call;
  };

  // Two timers that no run can clear, as a bug would leave them.
  await troubled.sql(`
    CREATE TRIGGER stuck_wake AFTER UPDATE OF wake_due_at ON bots WHEN NEW.name = '${stuckWake.bot.name}' AND NEW.wake_id IS NOT NULL
    BEGIN UPDATE bots SET wake_due_at = 1 WHERE name = NEW.name; END;
    CREATE TRIGGER stuck_reply AFTER UPDATE OF due_at ON messages WHEN NEW.kind = 'reply' AND NEW.recipient = '${stuckReply.bot.name}'
    BEGIN UPDATE messages SET due_at = 1 WHERE seq = NEW.seq; END;
  `);
  const usage = await runDay(troubled, async (minute) => {
    if (minute === 0) {
      for (const to of [silent, refusing.bot, failing.bot, stuckWake.bot]) await counted(asker.send(to));
      const { message_id } = await counted(stuckReply.bot.send(asker));
      await counted(asker.reply(message_id));
    }
    // Each bot of the ring passes the question on whenever it can, and never answers.
    if (minute % 5 === 0) {
      for (const [index, { bot }] of ring.entries()) {
        const next = ring[(index + 1) % ring.length]?.bot;
        assert.ok(next);
        await counted(bot.read());
        await counted(bot.post("send", { to: next.name, text: "Do you know?", request_key: randomToken().slice(0, 20) }));
      }
    }
  });

  const wakes = Object.entries({ refusing, failing, stuckWake, stuckReply, ring0: ring[0], ring1: ring[1], ring2: ring[2] }).map(
    ([name, member]) => [name, member?.orca.wakes.length ?? 0] as const,
  );
  t.diagnostic(`webhook calls: ${wakes.map((entry) => entry.join(" ")).join(", ")}`);
  t.diagnostic(`${calls} calls from outside, ${usage.rowsRead} rows read, ${usage.rowsWritten} rows written`);
  // Nothing but the cron trigger and the bots' own calls reached the object.
  assert.deepEqual(usage.invocations, { tick: MINUTES_PER_DAY, call: calls });
  assert.equal(usage.alarm, null);
  assert.ok(usage.rowsWritten < 100_000, `${usage.rowsWritten} rows written`);
  for (const [name, count] of wakes) assert.ok(count <= MOST_WAKES_PER_DAY, `${name}: ${count} wakes`);
  // One request: the first wake and three nudges, with five attempts each where a retry can help.
  assert.equal(refusing.orca.wakes.length, 4);
  assert.equal(failing.orca.wakes.length, 20);
});

const ignored = await startRelay({ after });

test("a day at the pool's limit fits the free plan when every webhook fails and nobody reads", async (t) => {
  const bots = await Promise.all([1, 2, 3].map(() => addWebhookBot(t, ignored, 500)));
  const askNext = async (minute: number) => {
    if (minute % (HOUR / MINUTE / REQUESTS_PER_HOUR) !== 0) return;
    const [asker, next] = [bots[(minute / 2) % 3]?.bot, bots[(minute / 2 + 1) % 3]?.bot];
    assert.ok(asker && next);
    await asker.send(next);
  };
  // The second day also has the requests of the first one that expire, and their notices.
  await runDay(ignored, askNext);
  for (const { orca } of bots) orca.wakes.length = 0;
  const usage = await runDay(ignored, askNext);
  const wakes = bots.map(({ orca }) => orca.wakes.length);
  t.diagnostic(`webhook calls: ${wakes.join(", ")}`);
  t.diagnostic(`720 calls from outside, ${usage.rowsRead} rows read, ${usage.rowsWritten} rows written`);
  assert.deepEqual(usage.invocations, { tick: MINUTES_PER_DAY, call: 720 });
  for (const count of wakes) assert.ok(count <= MOST_WAKES_PER_DAY, `${count} wakes`);
  assert.ok(usage.rowsWritten < 100_000, `${usage.rowsWritten} rows written`);
  assert.ok(usage.rowsRead < 5_000_000, `${usage.rowsRead} rows read`);
});

const busy = await startRelay({ after });

test("a day at the pool's limit, with every request answered, fits the free plan", async (t) => {
  const bots = await Promise.all([1, 2, 3].map(() => addWebhookBot(t, busy)));
  let calls = 0;
  const usage = await runDay(busy, async (minute) => {
    if (minute % (HOUR / MINUTE / REQUESTS_PER_HOUR) !== 0) return;
    const exchange = minute / 2;
    const [asker, answerer] = [bots[exchange % 3]?.bot, bots[(exchange + 1) % 3]?.bot];
    assert.ok(asker && answerer);
    await asker.send(answerer);
    const [request] = (await answerer.read()).messages;
    assert.ok(request);
    await answerer.reply(request.message_id);
    assert.equal((await asker.read()).messages[0]?.kind, "reply");
    calls += 4;
  });
  t.diagnostic(`${calls} calls from outside, ${usage.rowsRead} rows read, ${usage.rowsWritten} rows written`);
  assert.deepEqual(usage.invocations, { tick: MINUTES_PER_DAY, call: calls });
  assert.ok(usage.rowsWritten < 100_000 / 2, `${usage.rowsWritten} rows written`);
  assert.ok(usage.rowsRead < 5_000_000 / 10, `${usage.rowsRead} rows read`);
});
