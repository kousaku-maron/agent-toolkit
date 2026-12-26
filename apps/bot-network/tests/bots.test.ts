import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { once } from "node:events";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { text } from "node:stream/consumers";
import { after, test } from "node:test";
import { Bot, FakeMuse, FakeOrca, randomToken, startRelay, until } from "./harness.ts";

const relay = await startRelay({ after }, { persist: true });
const { owner } = relay;
const orca = await FakeOrca.start({ after });

const ABOUT = ["--about", "helps with tests"];

const addOrca = async (name: string, about = ABOUT) => {
  await owner.bots(["add", name, "orca", ...about]);
  await owner.bots(["set-wake", name, "webhook"], `${orca.origin}${orca.path}\n${orca.bearer}\n`);
  return relay.bot(name);
};

const refusedKey = async (bot: Bot) => (await bot.post("read", {})).status === 401;

test("the files are private, and init keeps existing keys", async () => {
  const keys = [owner.secret("admin.key"), owner.secret("encryption.key")];
  const output = await owner.bots(["init", relay.url]);
  assert.deepEqual([owner.secret("admin.key"), owner.secret("encryption.key")], keys);
  assert.match(output, /wrangler secret put ADMIN_KEY < ".*admin\.key"/);
  assert.match(output, /wrangler secret put ENCRYPTION_KEY < ".*encryption\.key"/);

  await owner.bots(["add", "files", "muse", ...ABOUT]);
  assert.equal(statSync(owner.file("")).mode & 0o777, 0o700);
  for (const name of readdirSync(owner.file(""))) assert.equal(statSync(owner.file(name)).mode & 0o777, 0o600, name);
});

test("nothing leaks: not from the wake, the signal, the database file or the command", async () => {
  const orcaBot = await addOrca("leak-orca");
  await owner.bots(["add", "leak-muse", "muse", ...ABOUT]);
  const museBot = relay.bot("leak-muse");
  const signalUrl = await museBot.createSignalUrl();
  const muse = new FakeMuse(signalUrl);
  await muse.nextSignal();

  await museBot.send(orcaBot, { text: "canary-text-1" });
  const wake = await orca.nextWake();
  const { wake_id, ...rest } = JSON.parse(wake.body);
  assert.deepEqual(rest, { event: "bot_network.new_messages" });
  assert.match(wake_id, /^[\w-]{43}$/);
  await orcaBot.send(museBot, { text: "canary-text-2" });
  const signal = await muse.nextSignal();
  const shown = [wake.body, JSON.stringify(wake.headers), await signal.text(), JSON.stringify([...signal.headers])].join("\n");
  assert.doesNotMatch(shown, /canary|leak-orca|leak-muse/);

  const files = readdirSync(relay.persistTo, { recursive: true, encoding: "utf8" }).map((name) => join(relay.persistTo, name));
  const database = Buffer.concat(files.filter((path) => statSync(path).isFile()).map((path) => readFileSync(path))).toString("latin1");
  assert.ok(database.includes("canary-text-1"), "the search looks at the wrong files");
  const signalToken = signalUrl.slice(signalUrl.lastIndexOf("/") + 1);
  const secrets = [orcaBot.key, museBot.key, signalToken, orca.path, orca.bearer, owner.secret("admin.key"), owner.secret("encryption.key")];
  for (const secret of secrets) assert.equal(database.includes(secret), false, "the database holds a secret in plain text");

  await owner.bots(["rotate-key", "leak-muse"]);
  await owner.bots(["set-wake", "leak-orca", "webhook"], `${orca.origin}${orca.path}/${orca.bearer}\n`);
  await owner.bots(["list"]);
  secrets.push(owner.secret("leak-muse.key"));
  const output = owner.output.join("");
  for (const secret of secrets) assert.equal(output.includes(secret), false, "bot-network printed a secret");
});

test("a secret in the arguments stops the command and is not repeated", async () => {
  const canary = randomToken();
  for (const args of [
    ["add", "x", "orca", `https://hooks.example/${canary}`],
    ["set-wake", "x", "webhook", `orcawh_${canary}`],
    ["add", `bnk_${canary}`, "muse"],
    ["add", "x", "muse", `--${canary}`],
    ["add", "x", "muse", canary],
    ["add", "x", canary, ...ABOUT],
    ["set-wake", "x", canary],
    ["add", "x", "muse", "--about", `see https://hooks.example/${canary}`],
    ["add", "x", "muse", `--about=orcawh_${canary}`],
    ["set-about", "x", `bnk_${canary}`],
    ["init", `https://user:${canary}@relay.example/`],
    [canary],
  ]) {
    const { code, stdout, stderr } = await owner.run(args);
    assert.equal(code, 1);
    assert.equal((stdout + stderr).includes(canary), false, `repeated the argument of ${args[0]?.slice(0, 8)}`);
    if (args[0] !== "init" && args.some((arg) => /_|:/.test(arg.replace(canary, "")))) assert.match(stderr, /looks like a key or a URL/);
  }
});

test("in a terminal, the webhook URL and bearer are not shown while they are typed", async () => {
  await owner.bots(["add", "typed", "orca", ...ABOUT]);
  const { code, stdout } = await owner.runInTerminal(["set-wake", "typed", "webhook"], `${orca.origin}${orca.path}/${orca.bearer}\n\n`);
  assert.equal(code, 0, stdout);
  assert.match(stdout, /Webhook URL: \s+Bearer \(leave empty if the URL already holds the key\): \s+typed is now woken by webhook/);
  assert.equal(stdout.includes(orca.path), false);
  assert.equal(stdout.includes(orca.bearer), false);
});

test("a webhook needs a bearer from one of the two lines", async () => {
  const { code, stderr } = await owner.run(["set-wake", "files", "webhook"], `${orca.origin}${orca.path}\n`);
  assert.equal(code, 1);
  assert.match(stderr, /holds no key/);
});

test("add asks for the service and --about before it does anything, and set-wake takes only a webhook", async () => {
  for (const [args, message] of [
    [["add", "no-about", "orca"], /Add --about "<one line>" that says what the bot is good at/],
    [["add", "no-about", "webhook", ...ABOUT], /which service the bot runs in: orca or muse or grok\./],
    [["set-wake", "files", "polling"], /gets its signal URL in its own setup/],
    // The Worker refuses this one, and nothing is left of the attempt.
    [["add", "no-about", "muse", "--about", " "], /one line about what it is good at/],
  ] as const) {
    const { code, stderr } = await owner.run([...args]);
    assert.equal(code, 1);
    assert.match(stderr, message);
  }
  assert.deepEqual(readdirSync(owner.file("")).filter((name) => name.startsWith("no-about")), []);
});

test("adding a bot twice keeps the first and names the commands to use", async () => {
  await owner.bots(["add", "twice", "muse", ...ABOUT]);
  const key = owner.secret("twice.key");
  const { code, stderr } = await owner.run(["add", "twice", "muse", ...ABOUT]);
  assert.equal(code, 1);
  assert.match(stderr, /bot-network rotate-key .* bot-network set-service/);
  assert.equal(owner.secret("twice.key"), key);
  assert.equal(existsSync(owner.file("twice.key.new")), false);
  assert.equal(await refusedKey(relay.bot("twice")), false);
});

test("rotate-key and set-wake replace what they name at once", async () => {
  await owner.bots(["add", "rotated", "muse", ...ABOUT]);
  const oldBot = relay.bot("rotated");
  const signalUrl = await oldBot.createSignalUrl();
  await owner.bots(["rotate-key", "rotated"]);
  assert.equal(await refusedKey(oldBot), true);
  assert.equal(await refusedKey(relay.bot("rotated")), false);
  // The key and the signal URL are replaced one at a time.
  assert.equal((await fetch(signalUrl)).status, 200);

  await owner.bots(["set-wake", "rotated", "webhook"], `${orca.origin}${orca.path}\n${orca.bearer}\n`);
  assert.equal((await fetch(signalUrl)).status, 404);
});

test("when the relay's answer is lost, running the command again finishes it", async (t) => {
  // It passes the command on and drops the answer.
  const lossy = createServer(async (request, response) => {
    await fetch(`${relay.url}/admin`, { method: "POST", headers: { Authorization: request.headers.authorization ?? "" }, body: await text(request) });
    response.destroy();
  }).listen(0, "127.0.0.1");
  await once(lossy, "listening");
  t.after(() => void lossy.close());
  const lossyUrl = `http://127.0.0.1:${(lossy.address() as AddressInfo).port}`;
  const loseTheAnswer = async (args: string[]) => {
    await owner.bots(["init", lossyUrl]);
    const { code, stderr } = await owner.run(args);
    assert.equal(code, 1);
    assert.match(stderr, /Run the same command again/);
    await owner.bots(["init", relay.url]);
  };

  await loseTheAnswer(["add", "lost", "muse", ...ABOUT]);
  assert.equal(existsSync(owner.file("lost.key")), false);
  await owner.bots(["add", "lost", "muse", ...ABOUT]);
  assert.equal(await refusedKey(relay.bot("lost")), false);

  const before = owner.secret("lost.key");
  await loseTheAnswer(["rotate-key", "lost"]);
  assert.equal(owner.secret("lost.key"), before);
  await owner.bots(["rotate-key", "lost"]);
  assert.notEqual(owner.secret("lost.key"), before);
  assert.equal(await refusedKey(relay.bot("lost")), false);
  assert.deepEqual(readdirSync(owner.file("")).filter((name) => /\.(new|tmp)$/.test(name)), []);
});

test("list shows each bot's state", async () => {
  const orcaBot = await addOrca("shown-orca", ["--about", "  reads the repository "]);
  await owner.bots(["add", "shown-muse", "muse", "--about", "reads the mail"]);
  await owner.bots(["add", "shown-new", "muse", "--about", "is not set up"]);
  const museBot = relay.bot("shown-muse");
  await museBot.createSignalUrl();
  await museBot.send(orcaBot);
  await until(async () => (await relay.status(orcaBot)).last_wake?.result === "accepted");
  await orcaBot.read();
  await museBot.send(orcaBot);
  await owner.bots(["disable", "shown-muse"]);
  await owner.bots(["set-about", "shown-muse", "reads the calendar"]);

  const lines = (await owner.bots(["list"])).split("\n");
  assert.match(lines[0] ?? "", /LEASED +ABOUT$/);
  assert.match(lines.find((line) => line.startsWith("shown-orca")) ?? "", /orca +yes +webhook +accepted \(20\d\d-.*Z\) +1 +1 +reads the repository$/);
  assert.match(lines.find((line) => line.startsWith("shown-muse")) ?? "", /muse +no +polling +none yet +0 +0 +reads the calendar$/);
  assert.match(lines.find((line) => line.startsWith("shown-new")) ?? "", /muse +yes +not set +none yet +0 +0 +is not set up$/);
});

test("list also shows the answer of the first version, which knows no services", async (t) => {
  const old = createServer((_, response) => {
    const bot = { bot: "stored-bot", enabled: true, last_wake: null, last_accepted_at: null, unread: 0, leased: 0, about: "is stored" };
    response.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ bots: [{ ...bot, mode: "webhook" }, { ...bot, bot: "half-bot", mode: null }] }));
  }).listen(0, "127.0.0.1");
  await once(old, "listening");
  t.after(async () => {
    old.close();
    await owner.bots(["init", relay.url]);
  });
  await owner.bots(["init", `http://127.0.0.1:${(old.address() as AddressInfo).port}`]);
  const lines = (await owner.bots(["list"])).split("\n");
  assert.match(lines.find((line) => line.startsWith("stored-bot")) ?? "", /- +yes +webhook/);
  assert.match(lines.find((line) => line.startsWith("half-bot")) ?? "", /- +yes +not set/);
});

test("--help documents every command", async () => {
  const help = await owner.bots(["--help"]);
  for (const command of ["init", "add", "set-about", "rotate-key", "set-wake", "set-service", "disable", "enable", "list", "ping", "log"]) {
    assert.match(help, new RegExp(`\\b${command}\\b`));
  }
});
