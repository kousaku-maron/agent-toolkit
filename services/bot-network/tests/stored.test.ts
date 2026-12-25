import assert from "node:assert/strict";
import { after, test } from "node:test";
import { addPair, Bot, randomToken, sha256, startRelay } from "./harness.ts";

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

test("bots that the first version stored keep their key, their wake and their messages, and get their service", async (t) => {
  const { orca, muse, orcaBot, museBot } = await addPair(t, relay);
  await relay.sql(`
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
  await relay.restart();
  assert.equal((await orcaBot.read()).messages[0]?.kind, "reply");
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
