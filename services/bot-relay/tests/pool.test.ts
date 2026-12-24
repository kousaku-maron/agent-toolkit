import assert from "node:assert/strict";
import { after, test } from "node:test";
import { addPair, FakeOrca, MINUTE, polling, randomToken, sha256, startRelay, type Bot, type Failure } from "./harness.ts";
import { connect } from "./mcp-client.ts";

const relay = await startRelay({ after });

const sees = async (bot: Bot, other: Bot) => (await bot.listBots()).bots.some(({ name }) => name === other.name);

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
    [museBot.name, 400, "invalid_arguments", /cannot ask itself\. list_bots shows/],
    ["canary", 404, "bot_not_found", /no bot with this name\. list_bots shows/],
    [orcaBot.name, 409, "recipient_unavailable", /turned off\. Do not retry.* list_bots shows/],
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
  assert.equal(await sees(museBot, orcaBot), true);
  await relay.admin({ op: "disable", bot: orcaBot.name });

  for (const [tool, args] of [["send", { to: museBot.name, text: "hello", request_key: "k" }], ["read", {}], ["list_bots", {}]] as const) {
    assert.equal((await orcaBot.refused(tool, args)).status, 401, tool);
  }
  assert.equal(await sees(museBot, orcaBot), false);
  const ask = { to: orcaBot.name, text: "hello", request_key: "off" };
  assert.equal((await museBot.refused("send", ask)).code, "recipient_unavailable");
  await relay.advance(15 * MINUTE);
  await relay.quiet(t);
  assert.deepEqual(orca.wakes, []);

  await relay.admin({ op: "enable", bot: orcaBot.name });
  assert.equal(await sees(museBot, orcaBot), true);
  await orca.nextWake();
  await museBot.send(orcaBot, { text: "hello", key: "off" });
  assert.equal((await orcaBot.read()).messages.length, 2);
  await orcaBot.send(museBot);
});

test("list_bots gives the name and the line of every other bot that is on, over /v1 and over MCP", async (t) => {
  const own = await startRelay(t);
  const orca = await FakeOrca.start(t);
  await own.owner.bots(["add", "writer", "polling", "--about", "writes the weekly report"]);
  await own.owner.bots(["add", "orca", "webhook", "--about", "knows the pull requests"], `${orca.origin}${orca.path}/${orca.bearer}\n`);
  await own.owner.bots(["add", "off", "polling", "--about", "is turned off below"]);
  await own.owner.bots(["add", "muse", "polling", "--about", "knows the calendar"]);
  await own.owner.bots(["disable", "off"]);

  const [muse, knowsPulls, writer] = [
    { name: "muse", about: "knows the calendar" },
    { name: "orca", about: "knows the pull requests" },
    { name: "writer", about: "writes the weekly report" },
  ];
  assert.deepEqual(await own.bot("muse").listBots(), { bots: [knowsPulls, writer] });
  assert.deepEqual(await own.bot("orca").listBots(), { bots: [muse, writer] });
  const client = await connect(t, own.url, own.bot("writer").key, "auto");
  const { content: [content], isError } = await client.callTool({ name: "list_bots", arguments: {} });
  assert.notEqual(isError, true);
  assert.equal(content?.type, "text");
  assert.deepEqual(JSON.parse(content.text), { bots: [muse, knowsPulls] });
});

test("only the owner writes the line about a bot, and it is one line of 1 to 200 characters", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const adminKey = relay.owner.secret("admin.key");
  const post = async (command: object, key = adminKey) => {
    const response = await fetch(`${relay.url}/admin`, { method: "POST", headers: { Authorization: `Bearer ${key}` }, body: JSON.stringify(command) });
    return [response.status, ((await response.json()) as Partial<Failure>).error?.code];
  };
  const shown = async () => (await museBot.listBots()).bots;
  const setAbout = { op: "set-about", bot: orcaBot.name };
  const add = { op: "add", bot: "never-added", keyHash: sha256(randomToken()), wake: polling(randomToken()) };

  await relay.admin({ op: "set-about", bot: orcaBot.name, about: "  knows the pull requests " });
  assert.deepEqual(await shown(), [{ name: orcaBot.name, about: "knows the pull requests" }]);
  for (const about of [undefined, 1, "", "  ", "a".repeat(201), "one\ntwo", "one\rtwo", "one\u2028two", "red \u001b[31m"]) {
    for (const command of [setAbout, add]) assert.deepEqual(await post({ ...command, about }), [400, "invalid_arguments"], JSON.stringify(about));
  }
  assert.deepEqual(await post({ ...setAbout, about: "mine" }, orcaBot.key), [401, "unauthorized"]);
  assert.deepEqual(await post({ ...setAbout, bot: "nobody", about: "x" }), [404, "bot_not_found"]);
  assert.deepEqual(await shown(), [{ name: orcaBot.name, about: "knows the pull requests" }]);

  // Each of these is one character and two UTF-16 units.
  const longest = "𠮷".repeat(200);
  assert.deepEqual(await post({ ...setAbout, about: longest }), [200, undefined]);
  assert.deepEqual(await shown(), [{ name: orcaBot.name, about: longest }]);
});

test("adding a bot again with the same key stores the new line about it", async (t) => {
  const { museBot } = await addPair(t, relay);
  const again = await relay.addBot(t);
  await relay.admin({ op: "add", bot: again.name, about: "says something new", keyHash: sha256(again.key), wake: polling(randomToken()) });
  assert.equal((await museBot.listBots()).bots.find(({ name }) => name === again.name)?.about, "says something new");
});
