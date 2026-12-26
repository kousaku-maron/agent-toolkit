import assert from "node:assert/strict";
import { after, test } from "node:test";
import { addPair, Bot, MINUTE, randomToken, sha256, startRelay } from "./harness.ts";

const relay = await startRelay({ after }, { persist: true });

// The table of bots as pull request #206 deployed it. Do not change it: relays hold bots that were stored in it.
const FIRST_BOTS = `
CREATE TABLE bots (
  name TEXT PRIMARY KEY,
  about TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  disabled INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1)),
  wake TEXT NOT NULL CHECK (json_valid(wake)),
  signal_hash TEXT UNIQUE,
  signal_version TEXT,
  wake_id TEXT,
  wake_state TEXT CHECK (wake_state IN ('waiting', 'calling')),
  wake_due_at INTEGER,
  wake_attempts INTEGER NOT NULL DEFAULT 0,
  wake_hour_start INTEGER NOT NULL DEFAULT 0,
  wake_hour_count INTEGER NOT NULL DEFAULT 0,
  last_wake_result TEXT,
  last_wake_at INTEGER,
  last_accepted_at INTEGER,
  CHECK ((signal_hash IS NULL) = (signal_version IS NULL)),
  CHECK ((wake_id IS NULL) = (wake_due_at IS NULL)),
  CHECK ((wake_id IS NULL) = (wake_state IS NULL))
);`;

// The table of messages and its indexes from the same version. Do not change them either.
const FIRST_MESSAGES = `
CREATE TABLE messages (
  seq INTEGER PRIMARY KEY,
  id TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('request', 'reply', 'notice')),
  conversation_id TEXT NOT NULL,
  sender TEXT NOT NULL,
  recipient TEXT NOT NULL,
  in_reply_to TEXT,
  request_key TEXT,
  content_hash TEXT,
  outcome TEXT CHECK (outcome IN ('done', 'failed', 'declined', 'no_answer', 'expired')),
  state TEXT NOT NULL CHECK (state IN ('unread', 'leased', 'answered', 'read', 'expired')),
  due_at INTEGER,
  nudges INTEGER NOT NULL DEFAULT 0,
  deliveries INTEGER NOT NULL DEFAULT 0,
  expires_at INTEGER,
  purge_at INTEGER,
  created_at INTEGER NOT NULL,
  -- The last column: SQLite walks through a long text to reach whatever comes after it.
  text TEXT,
  CHECK ((kind = 'request') = (request_key IS NOT NULL)),
  CHECK ((kind = 'request') = (expires_at IS NOT NULL)),
  CHECK ((kind = 'request') = (in_reply_to IS NULL)),
  CHECK ((kind = 'request') = (outcome IS NULL)),
  CHECK (CASE kind WHEN 'request' THEN state <> 'read' ELSE state NOT IN ('leased', 'answered') END),
  CHECK (due_at IS NULL OR state IN ('unread', 'leased'))
);

CREATE UNIQUE INDEX request_once ON messages (sender, request_key) WHERE kind = 'request';
CREATE UNIQUE INDEX reply_once ON messages (in_reply_to) WHERE kind = 'reply';
CREATE UNIQUE INDEX notice_once ON messages (in_reply_to, outcome) WHERE kind = 'notice';
CREATE INDEX conversation_requests ON messages (conversation_id) WHERE kind = 'request';
CREATE INDEX pair_requests ON messages (sender, recipient, created_at) WHERE kind = 'request';
CREATE INDEX pool_requests ON messages (created_at) WHERE kind = 'request';
CREATE INDEX inbox ON messages (recipient) WHERE state IN ('unread', 'leased');
CREATE INDEX due ON messages (due_at) WHERE due_at IS NOT NULL;
CREATE INDEX expiring ON messages (expires_at) WHERE kind = 'request' AND state IN ('unread', 'leased');
CREATE INDEX purging ON messages (purge_at) WHERE purge_at IS NOT NULL;
`;

test("bots that the first version stored keep their key, their wake and their messages, and get their service", async (t) => {
  const { orca, muse, orcaBot, museBot } = await addPair(t, relay);
  await relay.sql(`
    DROP TABLE pings;
    DROP INDEX bots_without_service;
    ALTER TABLE bots RENAME TO current;
    ALTER TABLE current DROP COLUMN service;
    ${FIRST_BOTS}
    INSERT INTO bots SELECT * FROM current;
    DROP TABLE current;
    CREATE INDEX due_wakes ON bots (wake_due_at) WHERE wake_due_at IS NOT NULL;`);

  // The second start finds what the first one has changed.
  for (const start of ["first", "second"]) {
    await relay.restart();
    assert.deepEqual([(await relay.status(orcaBot)).service, (await relay.status(museBot)).service], ["orca", "muse"], start);
  }
  assert.equal((await muse.look()).status, 304);
  await orcaBot.send(museBot);
  await muse.nextSignal();
  const [request] = (await museBot.read()).messages;
  assert.ok(request);
  await museBot.reply(request.message_id);
  assert.equal((await orca.nextWake()).headers.authorization, `Bearer ${orca.bearer}`);
  // A restart before the relay has recorded the call leaves the bot busy for a minute, and the ping below refused.
  await relay.quiet();
  await relay.restart();
  assert.equal((await orcaBot.read()).messages[0]?.kind, "reply");
  await relay.admin({ op: "ping", bot: orcaBot.name });
  await orca.nextWake();
});

test("a bot that the first version adds while the relay is back on it gets its service at the next start", async () => {
  const added = { webhook: new Bot(relay.url, "added-orca", `bnk_${randomToken()}`), polling: new Bot(relay.url, "added-muse", `bnk_${randomToken()}`) };
  const corrected = new Bot(relay.url, "corrected", `bnk_${randomToken()}`);
  await relay.admin({ op: "add", bot: corrected.name, service: "orca", about: "about", keyHash: sha256(corrected.key) });
  for (const [mode, bot] of Object.entries(added)) {
    await relay.sql(`INSERT INTO bots (name, about, key_hash, wake) VALUES ('${bot.name}', 'about', '${sha256(bot.key)}', '{"mode":"${mode}"}')`);
  }
  await relay.restart();
  assert.deepEqual([(await relay.status(added.webhook)).service, (await relay.status(added.polling)).service], ["orca", "muse"]);
  assert.equal((await relay.status(corrected)).service, "orca");
});

test("messages that the first version stored go on where they were", async (t) => {
  const { orca, orcaBot, museBot } = await addPair(t, relay);
  const ask = async (text: string) => (await orcaBot.send(museBot, { text })).message_id;
  const [taken, waiting] = [await ask("answered, and the answer was read"), await ask("answered")];
  await museBot.read();
  await museBot.reply(taken, "read");
  await orcaBot.read((await orcaBot.read()).receipt);
  await museBot.reply(waiting, "not read");
  const lent = await ask("lent");
  await museBot.read();
  const unread = await ask("unread");
  await relay.quiet();
  orca.status = 500;
  await museBot.send(orcaBot, { text: "its wake waits" });
  await relay.quiet();
  orca.wakes.length = 0;
  await relay.sql(`
    ALTER TABLE messages RENAME TO current;
    DROP INDEX request_once; DROP INDEX reply_once; DROP INDEX notice_once; DROP INDEX conversation_requests; DROP INDEX pair_requests;
    DROP INDEX pool_requests; DROP INDEX due; DROP INDEX open_requests; DROP INDEX purging;
    ${FIRST_MESSAGES}
    -- That version had no lent replies.
    UPDATE current SET state = 'read', due_at = NULL WHERE kind <> 'request' AND state = 'leased';
    INSERT INTO messages SELECT * FROM current;
    DROP TABLE current;`);
  await relay.restart();

  orca.status = 200;
  await relay.advance(MINUTE);
  await orca.nextWake();
  const inbox = await orcaBot.read();
  assert.deepEqual(inbox.messages.map(({ text }) => text), ["not read", "its wake waits"]);
  assert.equal((await orcaBot.readRequest(taken)).reply?.text, "read");
  assert.deepEqual((await museBot.read()).messages.map(({ message_id }) => message_id), [unread]);
  await museBot.reply(lent);
  // The first version's table did not let a reply be lent, so this shows that the new one took its place.
  await relay.advance(15 * MINUTE);
  assert.deepEqual((await orcaBot.read(inbox.receipt)).messages.map(({ kind }) => kind), ["request", "reply"]);
});
