/** The index holds only the bots that FILL_SERVICE looks for, so that a start does not read the others. */
export const ADD_SERVICE = `
ALTER TABLE bots ADD COLUMN service TEXT;
CREATE INDEX bots_without_service ON bots (name) WHERE service IS NULL;
`;

/**
 * The first version stores no service, also when the relay goes back to it for a while. It registers each bot in Orca
 * with a webhook and each bot in Muse with polling, so the wake tells the service.
 */
export const FILL_SERVICE = `
UPDATE bots SET service = CASE json_extract(wake, '$.mode') WHEN 'webhook' THEN 'orca' ELSE 'muse' END WHERE service IS NULL;
`;

/**
 * The bots as the first version stored them. prepareDatabase in src/registry.ts adds the service of a bot, so that a
 * new database and an old one become the same.
 */
const BOTS = `
CREATE TABLE IF NOT EXISTS bots (
  name TEXT PRIMARY KEY,
  about TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  disabled INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1)),
  -- JSON. null until the setup of the bot is finished.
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
);
`;

/** What `messages` looks like. The versions before did not let a reply or a notice be `leased`. */
const MESSAGES = `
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
  CHECK (CASE kind WHEN 'request' THEN state <> 'read' ELSE state <> 'answered' END),
  CHECK (due_at IS NULL OR state IN ('unread', 'leased'))
);
`;

/** The newest ping of each bot, until it is old. A stopped relay forgets what it holds in memory, and an idle one stops within seconds. */
const PINGS = `
CREATE TABLE IF NOT EXISTS pings (
  bot TEXT PRIMARY KEY,
  -- The wake_id of its signal.
  id TEXT NOT NULL,
  mode TEXT NOT NULL,
  started_at INTEGER NOT NULL,
  ends_at INTEGER NOT NULL,
  -- JSON. NULL while the signal is on its way.
  signal TEXT CHECK (json_valid(signal)),
  looked_at INTEGER,
  read_at INTEGER
) WITHOUT ROWID;
`;

export const TABLES = `${BOTS}${MESSAGES.replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS")}${PINGS}`;

/** SQLite cannot change a CHECK, so the messages move to a new table once. Dropping the old one drops its indexes. */
export const MOVE_MESSAGES = `
ALTER TABLE messages RENAME TO first_messages;
${MESSAGES}
INSERT INTO messages SELECT * FROM first_messages;
DROP TABLE first_messages;
`;

/**
 * Every query on `messages` must use one of these indexes: the free plan reads 5M rows a day.
 * SQLite uses a partial index only when the query repeats the index's WHERE terms word for word.
 * The versions before have no index `unread`, so prepareDatabase in src/registry.ts takes a database without it for one of theirs.
 */
export const INDEXES = `
-- A pool has few bots, so a run reads them all. An index on wake_due_at would double what each wake writes.
DROP INDEX IF EXISTS due_wakes;
-- An earlier version makes all three again when the relay goes back to it for a while.
DROP INDEX IF EXISTS inbox;
DROP INDEX IF EXISTS expiring;
CREATE UNIQUE INDEX IF NOT EXISTS request_once ON messages (sender, request_key) WHERE kind = 'request';
CREATE UNIQUE INDEX IF NOT EXISTS reply_once ON messages (in_reply_to) WHERE kind = 'reply';
CREATE UNIQUE INDEX IF NOT EXISTS notice_once ON messages (in_reply_to, outcome) WHERE kind = 'notice';
CREATE INDEX IF NOT EXISTS conversation_requests ON messages (conversation_id) WHERE kind = 'request';
CREATE INDEX IF NOT EXISTS pair_requests ON messages (sender, recipient, created_at) WHERE kind = 'request';
CREATE INDEX IF NOT EXISTS pool_requests ON messages (created_at) WHERE kind = 'request';
CREATE INDEX IF NOT EXISTS unread ON messages (recipient) WHERE state = 'unread';
CREATE INDEX IF NOT EXISTS due ON messages (due_at) WHERE due_at IS NOT NULL;
-- An open request has a text and no purge_at yet. With the state here instead, each read and each lease that ends would write this index again.
CREATE INDEX IF NOT EXISTS open_requests ON messages (expires_at) WHERE kind = 'request' AND purge_at IS NULL AND text IS NOT NULL;
CREATE INDEX IF NOT EXISTS purging ON messages (purge_at) WHERE purge_at IS NOT NULL;
`;
