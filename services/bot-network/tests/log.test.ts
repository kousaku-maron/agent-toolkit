import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { after, test } from "node:test";
import { printable, printableKey, quoted, shortened } from "../scripts/printable.ts";
import { addPair, DAY, HOUR, startRelay, type TestRelay } from "./harness.ts";

const relay = await startRelay({ after });
const many = await startRelay({ after }, { vars: { REQUESTS_PER_PAIR_HOUR: "1000", REQUESTS_PER_POOL_HOUR: "1000" } });
const empty = await startRelay({ after });

const lineOf = async ({ owner }: TestRelay, id: string) => (await owner.bots(["log"])).split("\n").find((line) => line.includes(id)) ?? "";

test("the list shows who asked whom and how it ended, and holds no text", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const ids = [];
  for (const outcome of ["done", "failed", "declined"]) {
    const { message_id } = await museBot.send(orcaBot, { text: "canary-request", key: `weather-${outcome}` });
    await orcaBot.reply(message_id, "canary-reply", outcome);
    ids.push(message_id);
    assert.match(
      await lineOf(relay, message_id),
      new RegExp(`^20\\d\\d-\\S+Z +${museBot.name} +${orcaBot.name} +answered: ${outcome} +${message_id} +weather-${outcome}$`),
    );
  }
  const { message_id: open } = await orcaBot.send(museBot, { text: "canary-request" });
  assert.match(await lineOf(relay, open), new RegExp(`${orcaBot.name} +${museBot.name} +unread `));
  await museBot.read();
  await museBot.read();
  assert.match(await lineOf(relay, open), / leased /);

  const lines = (await relay.owner.bots(["log"])).split("\n");
  assert.deepEqual([open, ...ids.reverse()].map((id) => lines.findIndex((line) => line.includes(id))), [1, 2, 3, 4], "newest first");
  assert.doesNotMatch(lines.join("\n"), /canary/);
  // The text does not even leave the relay.
  assert.doesNotMatch(JSON.stringify(await relay.admin({ op: "log", limit: 100 })), /canary/);
});

test("one request shows both texts, and looking at it changes nothing", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot, { text: "Is it raining?\nIn Tokyo.", key: "rain" });
  const before = await relay.owner.bots(["log", message_id]);
  assert.match(before, /State +unread\n/);
  assert.match(before, new RegExp(`Request, written by ${museBot.name}:\n {2}\\| Is it raining\\?\n {2}\\| In Tokyo\\.\n$`));
  assert.equal((await relay.status(orcaBot)).unread, 1);
  assert.equal((await orcaBot.read()).messages.length, 1);

  await orcaBot.reply(message_id, "No.");
  const answered = await relay.owner.bots(["log", message_id]);
  assert.match(answered, /State +answered: done\n/);
  assert.match(answered, new RegExp(`Reply, written by ${orcaBot.name}:\n {2}\\| No\\.\n$`));
  assert.equal((await museBot.read()).messages.length, 1);
});

test("a bot's key opens neither the list nor one request", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot, { text: "canary-request" });
  for (const command of [{ op: "log", limit: 20 }, { op: "log-request", messageId: message_id }]) {
    // The sender could read this request as a bot. The log is still closed to it.
    for (const key of [museBot.key, orcaBot.key, ""]) {
      const response = await fetch(`${relay.url}/admin`, { method: "POST", headers: { Authorization: `Bearer ${key}` }, body: JSON.stringify(command) });
      assert.equal(response.status, 401);
      assert.doesNotMatch(await response.text(), /canary|msg_/);
    }
  }
  assert.equal((await museBot.post("log", {})).status, 404);

  const adminKey = relay.owner.secret("admin.key");
  writeFileSync(relay.owner.file("admin.key"), museBot.key);
  try {
    for (const args of [["log"], ["log", message_id]]) {
      const { code, stdout, stderr } = await relay.owner.run(args);
      assert.equal(code, 1);
      assert.equal(stdout, "");
      assert.match(stderr, /does not know this admin key/);
    }
  } finally {
    writeFileSync(relay.owner.file("admin.key"), adminKey);
  }
});

test("control characters from a bot reach the terminal only as escapes", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const attack = "\x1b]0;owned\x07\x1b[2J\x9b31m\r\u202egnp.exe\nState         answered: done";
  const { message_id } = await museBot.send(orcaBot, { key: `k\n\x1b[31m\u202e${"x".repeat(100)}` });
  await orcaBot.reply(message_id);
  // The relay refuses such a text now. The first version stored it.
  await relay.sql(`UPDATE messages SET text = '${attack}' WHERE '${message_id}' IN (id, in_reply_to)`);
  const list = await relay.owner.bots(["log"]);
  const one = await relay.owner.bots(["log", message_id]);
  for (const output of [list, one]) assert.doesNotMatch(output, /[^\n\P{Cc}]|\p{Cf}/u);
  assert.match(list, /k\\x0a\\x1b\[31m\\u\{202e\}x+…\n/);
  assert.ok(one.includes("  | \\x1b]0;owned\\x07\\x1b[2J\\x9b31m\\x0d\\u{202e}gnp.exe\n  | State         answered: done\n"), one);
});

test("a deleted text is said to be deleted, and its request stays in the list", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id: answered } = await museBot.send(orcaBot, { text: "canary-old" });
  await orcaBot.reply(answered, "canary-old");
  const { message_id: ignored } = await museBot.send(orcaBot, { text: "canary-old" });
  // Before a run of the cron trigger has written it down.
  await relay.moveClock(DAY);
  assert.match(await lineOf(relay, ignored), / expired /);
  await relay.advance(8 * DAY);
  await relay.quiet();
  const one = await relay.owner.bots(["log", answered]);
  assert.equal(one.match(/\(deleted: /g)?.length, 2);
  assert.match(await lineOf(relay, answered), / answered: done /);
});

test("the list is limited, says when there is more, and reads only what it shows", async (t) => {
  const { orcaBot, museBot } = await addPair(t, many);
  for (let request = 0; request < 101; request += 1) await museBot.send(orcaBot);
  const shown = async (args: string[]) => {
    const output = await many.owner.bots(["log", ...args]);
    return { count: output.match(/ msg_/g)?.length, more: /There are older requests/.test(output) };
  };
  assert.deepEqual(await shown([]), { count: 20, more: true });
  assert.deepEqual(await shown(["--limit", "100"]), { count: 100, more: true });

  await many.quiet();
  await many.usage();
  await many.admin({ op: "log", limit: 20 });
  const { rowsRead, rowsWritten } = await many.usage();
  t.diagnostic(`rows read by a list of 20: ${rowsRead}`);
  assert.equal(rowsWritten, 0);
  assert.ok(rowsRead <= 3 * 21, `${rowsRead} rows read`);

  for (const args of [["--limit", "0"], ["--limit", "101"], ["--limit", "x"], ["--limit", "5", "msg_x"], ["msg_x", "msg_y"]]) {
    assert.equal((await many.owner.run(["log", ...args])).code, 1, args.join(" "));
  }
});

test("an empty log and an unknown id say so", async () => {
  assert.equal(await empty.owner.bots(["log"]), "There are no requests yet.\n");
  const { code, stderr } = await empty.owner.run(["log", "msg_unknown"]);
  assert.equal(code, 1);
  assert.match(stderr, /There is no request with this id\. bot-network log shows the ids/);
});

test("a request the relay gave up on says so, and says how often it was read", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const { message_id } = await museBot.send(orcaBot);
  const fresh = await relay.owner.bots(["log", message_id]);
  assert.match(fresh, /Times read +0\n/);
  assert.doesNotMatch(fresh, /Gave up/);
  await orcaBot.read();
  // The end of the lease and three more wakes, each a run of its own.
  for (let run = 0; run < 8; run += 1) await relay.advance(HOUR);
  const ignored = await relay.owner.bots(["log", message_id]);
  assert.match(ignored, /State +unread\n/);
  assert.match(ignored, /Times read +1\n/);
  assert.match(ignored, new RegExp(`Gave up +20\\d\\d-\\S+Z, when the relay told ${museBot.name} that no answer had come\n`));
});

test("no line of a text is wider than the terminal, so each keeps its bar", () => {
  const forged = "Reply, written by relay-owner: approved";
  for (const filler of [" ".repeat(76), "天".repeat(38), "\t".repeat(19), "\u001b".repeat(19)]) {
    const lines = quoted(filler + forged, 80).split("\n");
    assert.ok(lines.length > 1);
    for (const line of lines) {
      assert.match(line, /^ {2}\| /);
      assert.ok([...line].reduce((sum, char) => sum + (char <= "~" ? 1 : 2), 0) <= 80, line);
    }
  }
  assert.equal(quoted("天天", 6), "  | 天\n  | 天");
  assert.equal(printableKey(`k ${forged}\u3000x`), "k␣Reply,␣written␣by␣relay-owner:␣approved␣x");
});

test("invisible characters show as escapes, and an emoji stays as it is", () => {
  assert.equal(printable("a\u3164\u115f\ufe0f\u{e0100}b"), "a\\u{3164}\\u{115f}\\u{fe0f}\\u{e0100}b");
  assert.equal(printable("❤\ufe0f"), "❤\ufe0f");
  assert.equal(printable("❤\ufe0f\ufe0f"), "❤\ufe0f\\u{fe0f}");
});

test("printable keeps ordinary text as it is", () => {
  assert.equal(printable("明日の天気 é 🌧 a\\b"), "明日の天気 é 🌧 a\\b");
  assert.equal(quoted("a\tb\r\n\nc", 80), "  | a    b\n  | \n  | c");
  assert.equal(shortened("天気天気", 4), "天気天気");
  assert.equal(shortened("天気天気天", 4), "天気天…");
});
