import assert from "node:assert/strict";
import { after, describe, test } from "node:test";
import { addPair, FakeOrca, HOUR, MINUTE, randomToken, startRelay, type Bot, type Scope, type TestRelay } from "./harness.ts";

const MINUTES_PER_DAY = 1440;
const WAKES_PER_HOUR = 30;
const REQUESTS_PER_HOUR = 30;
// A bot's hour starts with a wake, so a day can touch 25 of them.
const MOST_WAKES_PER_DAY = 25 * WAKES_PER_HOUR;

/** The minutes in which a pool at its limit sends its next request. */
const asksAt = (minute: number) => minute % (HOUR / MINUTE / REQUESTS_PER_HOUR) === 0;

/**
 * Runs the relay for a day, a cron run each minute, and returns what that used. `callsAt` returns what the bots do
 * before the run of a minute, or undefined when they do nothing.
 */
async function runDay(relay: TestRelay, callsAt: (minute: number) => (() => Promise<void>) | undefined) {
  await relay.quiet();
  await relay.usage();
  let ran = 0;
  for (let minute = 0; minute < MINUTES_PER_DAY; minute += 1) {
    const calls = callsAt(minute);
    if (calls === undefined) continue;
    await relay.runMinutes(minute - ran);
    ran = minute;
    await calls();
  }
  await relay.runMinutes(MINUTES_PER_DAY - ran);
  return relay.usage();
}

async function addWebhookBot(t: Scope, relay: TestRelay, status = 200): Promise<{ bot: Bot; orca: FakeOrca }> {
  const orca = await FakeOrca.start(t);
  orca.status = status;
  return { orca, bot: await relay.addBot(t, orca.wake) };
}

const idle = await startRelay({ after }, { persist: true });
const damaged = await startRelay({ after }, { vars: { REQUESTS_PER_PAIR_HOUR: "1000", REQUESTS_PER_POOL_HOUR: "1000" } });
const troubled = await startRelay({ after });
const ignored = await startRelay({ after });
const hoarded = await startRelay({ after }, { vars: { PURGE_SECONDS: "86400" } });
const putOff = await startRelay({ after }, { vars: { PURGE_SECONDS: "86400" } });
const busy = await startRelay({ after });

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
    // One for each bot, and a few to see that the tables are there. None of them is a message.
    assert.ok(usage.rowsRead <= 15, `${usage.rowsRead} rows read`);
  }
});

test("a request that a run cannot handle stops no other, stays open, and is closed at its end with a notice", async (t) => {
  const asker = await damaged.addBot(t);
  // Its row is deleted below, so the end of the test must not disable it.
  const gone = await damaged.addBot({ after: () => {} });
  const { orca, bot } = await addWebhookBot(t, damaged);
  const { message_id: poison } = await asker.send(bot);
  const { message_id: answered } = await asker.send(bot);
  await gone.send(bot);
  for (let request = 0; request < 20; request += 1) await asker.send(bot);
  await damaged.quiet();
  await damaged.sql(`
    CREATE TRIGGER poison BEFORE UPDATE OF nudges ON messages WHEN NEW.id IN ('${poison}', '${answered}') BEGIN SELECT RAISE(ABORT, 'poison'); END;
    DELETE FROM bots WHERE name = '${gone.name}';
  `);
  orca.wakes.length = 0;
  await damaged.advance(15 * MINUTE);
  await damaged.quiet();
  assert.equal(orca.wakes.length, 1);
  assert.equal((await asker.readRequest(poison)).request.state, "unread");
  await bot.reply(answered);

  await damaged.usage();
  await damaged.advance(MINUTE);
  await damaged.quiet();
  assert.equal((await damaged.usage()).rowsWritten, 0, "it is not tried again every minute");
  // The request of the bot that is gone goes the usual way too.
  for (let quarter = 0; quarter < 8; quarter += 1) await damaged.advance(15 * MINUTE);
  assert.deepEqual(await outcomesFor(asker, poison), ["no_answer"]);

  // Closing it fails as well, for a while.
  await damaged.sql(`CREATE TRIGGER untold BEFORE INSERT ON messages WHEN NEW.in_reply_to = '${poison}' BEGIN SELECT RAISE(ABORT, 'untold'); END`);
  await damaged.advance(22 * HOUR);
  await damaged.quiet();
  assert.deepEqual(await outcomesFor(asker, poison), []);
  assert.equal((await bot.refused("reply", { message_id: poison, outcome: "done", text: "late" })).code, "expired");
  await damaged.usage();
  await damaged.advance(MINUTE);
  await damaged.quiet();
  assert.equal((await damaged.usage()).rowsWritten, 0, "it is not tried again every minute");
  await damaged.sql("DROP TRIGGER untold");
  await damaged.advance(15 * MINUTE);
  assert.deepEqual(await outcomesFor(asker, poison), ["expired"]);
  await damaged.sql("DROP TRIGGER poison");
});

/** The notices about a request that its sender now gets. */
async function outcomesFor(asker: Bot, request: string): Promise<string[]> {
  const outcomes: string[] = [];
  let receipt: string | undefined;
  for (;;) {
    const inbox = await asker.read(receipt);
    if (inbox.messages.length === 0) return outcomes;
    for (const message of inbox.messages) if (message.kind === "notice" && message.in_reply_to === request) outcomes.push(message.outcome);
    ({ receipt } = inbox);
  }
}

test("a broken bot, or a text that cannot be deleted, keeps no other bot asleep", async (t) => {
  const asker = await damaged.addBot(t);
  const broken = await addWebhookBot(t, damaged, 500);
  const healthy = await addWebhookBot(t, damaged, 500);
  const { message_id: kept } = await asker.send(broken.bot);
  await damaged.quiet();
  await damaged.sql(`
    CREATE TRIGGER broken_bot BEFORE UPDATE OF wake_attempts ON bots WHEN NEW.name = '${broken.bot.name}' BEGIN SELECT RAISE(ABORT, 'broken'); END;
    UPDATE messages SET purge_at = 1 WHERE id = '${kept}';
    CREATE TRIGGER kept BEFORE UPDATE OF text ON messages WHEN NEW.id = '${kept}' BEGIN SELECT RAISE(ABORT, 'kept'); END;
  `);
  await asker.send(healthy.bot);
  await damaged.quiet();
  healthy.orca.wakes.length = 0;
  healthy.orca.status = 200;
  // The run reports the text it could not delete.
  await damaged.advance(MINUTE);
  await assert.rejects(damaged.quiet(), /kept/);
  await healthy.orca.nextWake();
  await damaged.sql("DROP TRIGGER kept; DROP TRIGGER broken_bot;");
});

test("a wake count from the future does not hold a bot back", async (t) => {
  const asker = await damaged.addBot(t);
  const { orca, bot } = await addWebhookBot(t, damaged);
  await damaged.sql(`UPDATE bots SET wake_hour_start = 9e15, wake_hour_count = 30 WHERE name = '${bot.name}'`);
  await asker.send(bot);
  await damaged.quiet();
  assert.equal(orca.wakes.length, 1);
});

test("a read costs the same however many messages wait", async (t) => {
  const asker = await damaged.addBot(t);
  const reader = await damaged.addBot(t);
  const costOfRead = async (waiting: number) => {
    for (let request = 0; request < waiting; request += 1) await asker.send(reader);
    await damaged.usage();
    await reader.read();
    return (await damaged.usage()).rowsRead;
  };
  const few = await costOfRead(10);
  const many = await costOfRead(100);
  t.diagnostic(`rows read by a read: ${few} with 10 waiting, ${many} with about 100`);
  // The second one also steps over the five messages that the first one lent out.
  assert.ok(many <= few + 10, `${many} rows read, ${few} with fewer waiting`);
});

// Each has a relay of its own and is mostly one short call after another, so together they take little longer than the longest.
describe("days", { concurrency: true }, () => {
  test("a day of broken webhooks, silent bots, a ring and timers stuck in the past stays within its bounds", async (t) => {
    const asker = await troubled.addBot(t);
    const silent = await troubled.addBot(t);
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
    const usage = await runDay(troubled, (minute) => {
      if (minute % 5 !== 0) return undefined;
      return async () => {
        if (minute === 0) {
          for (const to of [silent, refusing.bot, failing.bot, stuckWake.bot]) await counted(asker.send(to));
          const { message_id } = await counted(stuckReply.bot.send(asker));
          await counted(asker.reply(message_id));
        }
        // Each bot of the ring passes the question on whenever it can, and never answers.
        for (const [index, { bot }] of ring.entries()) {
          const next = ring[(index + 1) % ring.length]?.bot;
          assert.ok(next);
          await counted(bot.read());
          await counted(bot.post("send", { to: next.name, text: "Do you know?", request_key: randomToken().slice(0, 20) }));
        }
      };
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

  test("a day at the pool's limit fits the free plan when every webhook fails and nobody reads", async (t) => {
    const bots = await Promise.all(Array.from({ length: 30 }, () => addWebhookBot(t, ignored, 500)));
    const askNext = (minute: number) => {
      if (!asksAt(minute)) return undefined;
      const [asker, next] = [bots[(minute / 2) % 30]?.bot, bots[(minute / 2 + 1) % 30]?.bot];
      assert.ok(asker && next);
      return async () => void (await asker.send(next));
    };
    // The second day also has the requests of the first one that expire, and their notices.
    await runDay(ignored, askNext);
    for (const { orca } of bots) orca.wakes.length = 0;
    const usage = await runDay(ignored, askNext);
    const wakes = bots.map(({ orca }) => orca.wakes.length);
    t.diagnostic(`webhook calls: ${wakes.reduce((sum, count) => sum + count, 0)}, at most ${Math.max(...wakes)} to one bot`);
    t.diagnostic(`720 calls from outside, ${usage.rowsRead} rows read, ${usage.rowsWritten} rows written`);
    assert.deepEqual(usage.invocations, { tick: MINUTES_PER_DAY, call: 720 });
    for (const count of wakes) assert.ok(count <= MOST_WAKES_PER_DAY, `${count} wakes`);
    assert.ok(usage.rowsWritten < 100_000, `${usage.rowsWritten} rows written`);
    assert.ok(usage.rowsRead < 5_000_000, `${usage.rowsRead} rows read`);
  });

  const putOffForAnHour = async (t: Scope) => {
    const { bot, orca } = await addWebhookBot(t, putOff, 503);
    orca.headers = { "Retry-After": "3600" };
    return bot;
  };
  for (const { name, relay, count, addBot, readEvery } of [
    // Each bot uses up all nudges and then all deliveries, which writes the most rows of all the days tried. More bots add little.
    { name: "60 polling bots read every 330 minutes but never answer or confirm", relay: hoarded, count: 60, addBot: (t: Scope) => hoarded.addBot(t), readEvery: 330 },
    { name: "every webhook asks to wait an hour and nobody reads", relay: putOff, count: 30, addBot: putOffForAnHour, readEvery: Infinity },
  ]) {
    test(`a day at the pool's limit fits the free plan when ${name}`, async (t) => {
      const bots = await Promise.all(Array.from({ length: count }, () => addBot(t)));
      let calls = 0;
      const askAndRead = (minute: number) => {
        const readers = bots.filter((_, index) => (minute + index + 1) % readEvery === 0);
        if (!asksAt(minute) && readers.length === 0) return undefined;
        return async () => {
          if (asksAt(minute)) {
            const [asker, next] = [bots[(minute / 2) % count], bots[(minute / 2 + 1) % count]];
            assert.ok(asker && next);
            await asker.send(next);
            calls += 1;
          }
          for (const bot of readers) for (let more = true; more; calls += 1) ({ more } = await bot.read());
        };
      };
      // Texts are deleted after a day here, so the fourth day is like every later one: as many messages end as start.
      for (let day = 1; day < 4; day += 1) await runDay(relay, askAndRead);
      calls = 0;
      const usage = await runDay(relay, askAndRead);
      t.diagnostic(`${calls} calls from outside, ${usage.rowsRead} rows read, ${usage.rowsWritten} rows written`);
      assert.deepEqual(usage.invocations, { tick: MINUTES_PER_DAY, call: calls });
      assert.ok(usage.rowsWritten < 100_000, `${usage.rowsWritten} rows written`);
      assert.ok(usage.rowsRead < 5_000_000, `${usage.rowsRead} rows read`);
    });
  }

  test("a day at the pool's limit, with every request answered, fits the free plan", async (t) => {
    const bots = await Promise.all([1, 2, 3].map(() => addWebhookBot(t, busy)));
    let calls = 0;
    const usage = await runDay(busy, (minute) => {
      if (!asksAt(minute)) return undefined;
      const exchange = minute / 2;
      const [asker, answerer] = [bots[exchange % 3]?.bot, bots[(exchange + 1) % 3]?.bot];
      assert.ok(asker && answerer);
      return async () => {
        await asker.send(answerer);
        const [request] = (await answerer.read()).messages;
        assert.ok(request);
        await answerer.reply(request.message_id);
        assert.deepEqual((await answerer.read()).messages, []);
        const { messages, receipt } = await asker.read();
        assert.deepEqual(messages.map(({ kind }) => kind), ["reply"]);
        assert.deepEqual((await asker.read(receipt)).messages, []);
        calls += 6;
      };
    });
    t.diagnostic(`${calls} calls from outside, ${usage.rowsRead} rows read, ${usage.rowsWritten} rows written`);
    assert.deepEqual(usage.invocations, { tick: MINUTES_PER_DAY, call: calls });
    assert.ok(usage.rowsWritten < 100_000 / 2, `${usage.rowsWritten} rows written`);
    assert.ok(usage.rowsRead < 5_000_000 / 10, `${usage.rowsRead} rows read`);
  });
});
