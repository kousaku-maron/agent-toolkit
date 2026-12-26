import type { BotStatus } from "./admin.ts";
import { RelayError } from "./errors.ts";
import { hasUnread } from "./ledger.ts";
import { ADD_SERVICE, FILL_SERVICE, INDEXES, MOVE_MESSAGES, TABLES } from "./schema.ts";
import { randomToken } from "./secrets.ts";
import type { Bot, ServiceName } from "./services.ts";
import { MAX_ATTEMPTS, type Wake, type WakeMode } from "./wake.ts";

/** A wake as the database holds it, in JSON. The webhook's URL and bearer are sealed together. */
export type StoredWake = { mode: "webhook"; sealed: string } | Exclude<Wake, { mode: "webhook" }>;
export type PreparedWake = { stored: StoredWake; signalHash: string | null };

/** One attempt that a run has taken. `attempt` counts from 1. */
export type DueWake = { bot: string; wake: StoredWake; wakeId: string; attempt: number };

const HOUR_MS = 3_600_000;
// Far longer than the 10 s a call can take, so a claim never ends while its call still runs.
export const CLAIM_MS = 60_000;

/** Brings the database to what this version works with, whatever version stored it last. */
export function prepareDatabase(sql: SqlStorage): void {
  sql.exec(TABLES);
  if (!works(sql, "SELECT service FROM bots LIMIT 1")) sql.exec(ADD_SERVICE);
  sql.exec(FILL_SERVICE);
  if (!works(sql, "SELECT 1 FROM messages INDEXED BY unread WHERE state = 'unread' AND recipient = ''")) sql.exec(MOVE_MESSAGES);
  sql.exec(INDEXES);
}

/** Runs at every start, which can be once a minute, so it reads one row at most, and not the list of columns or indexes. */
function works(sql: SqlStorage, query: string): boolean {
  try {
    sql.exec(query).toArray();
    return true;
  } catch {
    return false;
  }
}

export function findBotByKey(sql: SqlStorage, keyHash: string): Bot | undefined {
  return sql
    .exec<Bot>("SELECT name, service, json_extract(wake, '$.mode') AS wake FROM bots WHERE key_hash = ? AND disabled = 0", keyHash)
    .toArray()[0];
}

export function findSignal(sql: SqlStorage, signalHash: string): { bot: string; version: string } | undefined {
  return sql
    .exec<{ bot: string; version: string }>("SELECT name AS bot, signal_version AS version FROM bots WHERE signal_hash = ? AND disabled = 0", signalHash)
    .toArray()[0];
}

/** The bot has no wake yet. Its setup brings one, and until then it neither asks nor is asked. */
export function addBot(sql: SqlStorage, now: number, { bot, service, about, keyHash }: { bot: string; service: ServiceName; about: string; keyHash: string }): void {
  const [existing] = sql.exec<{ key_hash: string }>("SELECT key_hash FROM bots WHERE name = ?", bot).toArray();
  if (existing === undefined) {
    sql.exec("INSERT INTO bots (name, service, about, key_hash, wake) VALUES (?, ?, ?, ?, 'null')", bot, service, about, keyHash);
  } else if (existing.key_hash === keyHash) {
    // The same key means the same command again: its first answer was lost on the way.
    setAbout(sql, bot, about);
    setService(sql, now, bot, service);
  } else {
    throw new RelayError(
      "bot_exists",
      `There is already a bot named ${bot}. Use bot-network rotate-key to change its key, bot-network set-service to change its service, or bot-network set-about to change what the other bots see about it.`,
    );
  }
}

export function setAbout(sql: SqlStorage, bot: string, about: string): void {
  checkBot(sql, bot);
  sql.exec("UPDATE bots SET about = ? WHERE name = ?", about, bot);
}

/** Another service cannot use the wake of the one before, so the setup of the bot starts anew. Its messages wait for that. */
export function setService(sql: SqlStorage, now: number, bot: string, service: ServiceName): void {
  checkBot(sql, bot);
  const changed = sql
    .exec(
      "UPDATE bots SET service = ?, wake = 'null', signal_hash = NULL, signal_version = NULL WHERE name = ? AND service <> ? RETURNING 1",
      service,
      bot,
      service,
    )
    .toArray();
  if (changed.length > 0) dropWake(sql, bot, now);
}

export function rotateKey(sql: SqlStorage, bot: string, keyHash: string): void {
  checkBot(sql, bot);
  sql.exec("UPDATE bots SET key_hash = ? WHERE name = ?", keyHash, bot);
  endPing(sql, bot);
}

export function setWake(sql: SqlStorage, now: number, bot: string, wake: PreparedWake): void {
  checkBot(sql, bot);
  sql.exec(
    "UPDATE bots SET wake = ?, signal_hash = ?, signal_version = ? WHERE name = ?",
    JSON.stringify(wake.stored),
    wake.signalHash,
    wake.signalHash === null ? null : randomToken(),
    bot,
  );
  dropWake(sql, bot, now);
}

export function setDisabled(sql: SqlStorage, now: number, bot: string, disabled: boolean): void {
  checkBot(sql, bot);
  sql.exec("UPDATE bots SET disabled = ? WHERE name = ?", disabled ? 1 : 0, bot);
  dropWake(sql, bot, now);
}

function checkBot(sql: SqlStorage, bot: string): void {
  if (sql.exec("SELECT 1 FROM bots WHERE name = ?", bot).toArray().length === 0) {
    throw new RelayError("bot_not_found", `There is no bot named ${bot}. Add it first.`);
  }
}

export function listBots(sql: SqlStorage): BotStatus[] {
  type Row = {
    name: string;
    service: ServiceName;
    disabled: number;
    mode: WakeMode | null;
    last_wake_result: string | null;
    last_wake_at: number | null;
    last_accepted_at: number | null;
    unread: number;
    leased: number;
    about: string;
  };
  return sql
    .exec<Row>(
      `WITH lent AS (
         SELECT recipient FROM messages WHERE kind = 'request' AND purge_at IS NULL AND text IS NOT NULL AND state = 'leased'
         UNION ALL SELECT recipient FROM messages WHERE due_at IS NOT NULL AND kind <> 'request' AND state = 'leased'
       )
       SELECT name, service, disabled, json_extract(wake, '$.mode') AS mode, last_wake_result, last_wake_at, last_accepted_at,
         (SELECT COUNT(*) FROM messages WHERE state = 'unread' AND recipient = name) AS unread,
         (SELECT COUNT(*) FROM lent WHERE recipient = name) AS leased, about
       FROM bots ORDER BY name`,
    )
    .toArray()
    .map((row) => ({
      bot: row.name,
      service: row.service,
      enabled: row.disabled === 0,
      mode: row.mode,
      last_wake:
        row.last_wake_result === null || row.last_wake_at === null
          ? null
          : { result: row.last_wake_result, at: new Date(row.last_wake_at).toISOString() },
      last_accepted_at: row.last_accepted_at === null ? null : new Date(row.last_accepted_at).toISOString(),
      unread: row.unread,
      leased: row.leased,
      about: row.about,
    }));
}

/**
 * Records that `bot` must be woken, and returns whether it can be done now. A wake that waits for its next
 * attempt covers this one too. One whose call is under way does not: the bot may have looked before the new
 * message came. The new wake then waits for that call to end, so a bot never gets two calls at once.
 * A bot whose setup is not finished cannot be woken. The end of its setup asks for the wake.
 */
export function requestWake(sql: SqlStorage, bot: string, now: number): boolean {
  const [pending] = sql
    .exec<{ wake_state: string | null; wake_due_at: number | null }>("SELECT wake_state, wake_due_at FROM bots WHERE name = ? AND disabled = 0 AND wake <> 'null'", bot)
    .toArray();
  if (pending === undefined || pending.wake_state === "waiting") return false;
  const dueAt = Math.max(now, pending.wake_due_at ?? now);
  sql.exec("UPDATE bots SET wake_id = ?, wake_state = 'waiting', wake_due_at = ?, wake_attempts = 0 WHERE name = ?", randomToken(), dueAt, bot);
  return dueAt === now;
}

/** The bots whose wake is due, the longest waiting first. */
export function botsToWake(sql: SqlStorage, now: number, limit: number): string[] {
  return sql
    .exec<{ name: string }>("SELECT name FROM bots WHERE wake_due_at IS NOT NULL AND wake_due_at <= ? ORDER BY wake_due_at LIMIT ?", now, limit)
    .toArray()
    .map(({ name }) => name);
}

/**
 * Takes the bot's due wake for one attempt. The attempt is counted and the wake moved out of reach before
 * the call starts, so no other run can take it. If the relay stops during the call, the wake is due again
 * after CLAIM_MS, and a wake that stops the relay every time still runs out of attempts.
 */
export function claimWake(sql: SqlStorage, bot: string, now: number, wakesPerHour: number): DueWake | null {
  const [row] = sql
    .exec<{ wake: string; disabled: number; wake_id: string; wake_attempts: number; wake_hour_start: number; wake_hour_count: number }>(
      "SELECT wake, disabled, wake_id, wake_attempts, wake_hour_start, wake_hour_count FROM bots WHERE name = ? AND wake_due_at <= ?",
      bot,
      now,
    )
    .toArray();
  if (row === undefined) return null;
  if (row.disabled === 1 || row.wake === "null" || !hasUnread(sql, bot, now)) {
    if (row.wake_attempts > 0) endWake(sql, bot, now, "not retried: already read");
    else clearWake(sql, bot);
    return null;
  }
  if (row.wake_attempts >= MAX_ATTEMPTS) {
    endWake(sql, bot, now, "gave up: the relay stopped during the call");
    return null;
  }
  const sameHour = row.wake_hour_start <= now && now < row.wake_hour_start + HOUR_MS;
  if (sameHour && row.wake_hour_count >= wakesPerHour) {
    postponeWake(sql, bot, now, `held back: ${wakesPerHour} wakes in an hour`, row.wake_hour_start + HOUR_MS);
    return null;
  }
  const attempt = row.wake_attempts + 1;
  sql.exec(
    "UPDATE bots SET wake_state = 'calling', wake_due_at = ?, wake_attempts = ?, wake_hour_start = ?, wake_hour_count = ? WHERE name = ?",
    now + CLAIM_MS,
    attempt,
    sameHour ? row.wake_hour_start : now,
    sameHour ? row.wake_hour_count + 1 : 1,
    bot,
  );
  return { bot, wake: JSON.parse(row.wake), wakeId: row.wake_id, attempt };
}

/**
 * Takes an attempt that the owner asks for, also when the bot has nothing to read. It takes the place of a wake that
 * waits for its next attempt, and counts for the hour like any other. A bot still never gets two calls at once.
 */
export function claimPing(sql: SqlStorage, bot: string, now: number, wakesPerHour: number): DueWake {
  checkBot(sql, bot);
  const row = sql
    .exec<{
      wake: string;
      disabled: number;
      wake_state: string | null;
      wake_due_at: number | null;
      wake_attempts: number;
      wake_hour_start: number;
      wake_hour_count: number;
    }>("SELECT wake, disabled, wake_state, wake_due_at, wake_attempts, wake_hour_start, wake_hour_count FROM bots WHERE name = ?", bot)
    .one();
  if (row.disabled === 1) {
    throw new RelayError("recipient_unavailable", `${bot} is turned off, so no signal was sent. Run bot-network enable ${bot} first.`);
  }
  if (row.wake === "null") {
    throw new RelayError(
      "setup_unfinished",
      `The setup of ${bot} is not finished, so no signal was sent. Ask the bot in its chat: "Do the setup of bot-network."`,
    );
  }
  const sameHour = row.wake_hour_start <= now && now < row.wake_hour_start + HOUR_MS;
  if (sameHour && row.wake_hour_count >= wakesPerHour) {
    const end = new Date(row.wake_hour_start + HOUR_MS).toISOString();
    throw new RelayError("wake_limit", `The relay has woken ${bot} ${wakesPerHour} times in an hour, so no signal was sent. Try again after ${end}.`);
  }
  // A wake without attempts can hold its place until the call before it ends, as in dropWake.
  const heldUntil = row.wake_state === "calling" || row.wake_attempts === 0 ? (row.wake_due_at ?? 0) : 0;
  if (heldUntil > now && heldUntil <= now + CLAIM_MS) {
    throw new RelayError("wake_busy", `The relay is calling ${bot} right now, so no other signal was sent. Try again in a minute.`);
  }
  const wakeId = randomToken();
  sql.exec(
    "UPDATE bots SET wake_id = ?, wake_state = 'calling', wake_due_at = ?, wake_attempts = 1, wake_hour_start = ?, wake_hour_count = ? WHERE name = ?",
    wakeId,
    now + CLAIM_MS,
    sameHour ? row.wake_hour_start : now,
    sameHour ? row.wake_hour_count + 1 : 1,
    bot,
  );
  return { bot, wake: JSON.parse(row.wake), wakeId, attempt: 1 };
}

/**
 * Drops the bot's wake after the owner changed the bot. A call that may still be under way cannot be taken
 * back, so a wake without attempts holds its place until that call ends, as in requestWake.
 */
function dropWake(sql: SqlStorage, bot: string, now: number): void {
  const held = sql
    .exec(
      `UPDATE bots SET wake_id = ?, wake_state = 'waiting', wake_attempts = 0
       WHERE name = ? AND (wake_state = 'calling' OR wake_attempts = 0) AND wake_due_at > ? AND wake_due_at <= ? RETURNING 1`,
      randomToken(),
      bot,
      now,
      now + CLAIM_MS,
    )
    .toArray();
  if (held.length === 0) clearWake(sql, bot);
  endPing(sql, bot);
}

/** After a change of the bot, an earlier ping says nothing about it. */
function endPing(sql: SqlStorage, bot: string): void {
  sql.exec("DELETE FROM pings WHERE bot = ?", bot);
}

function clearWake(sql: SqlStorage, bot: string): void {
  sql.exec("UPDATE bots SET wake_id = NULL, wake_state = NULL, wake_due_at = NULL, wake_attempts = 0 WHERE name = ?", bot);
}

function endWake(sql: SqlStorage, bot: string, now: number, result: string): void {
  sql.exec(
    `UPDATE bots SET last_wake_result = ?, last_wake_at = ?, wake_id = NULL, wake_state = NULL, wake_due_at = NULL, wake_attempts = 0
     WHERE name = ?`,
    result,
    now,
    bot,
  );
}

function postponeWake(sql: SqlStorage, bot: string, now: number, result: string, dueAt: number): void {
  sql.exec("UPDATE bots SET last_wake_result = ?, last_wake_at = ?, wake_state = 'waiting', wake_due_at = ? WHERE name = ?", result, now, dueAt, bot);
}

export type WakeRecord =
  | { kind: "accepted"; result: string }
  | { kind: "retry"; result: string; dueAt: number }
  | { kind: "stopped"; result: string };

/**
 * Writes an attempt's result, unless another wake has taken its place since. That one waited for this call to end.
 * An accepted wake is the most frequent result, so one UPDATE writes all of it, with the new signal of a polling bot.
 */
export function recordWake(sql: SqlStorage, { bot, wakeId }: DueWake, now: number, record: WakeRecord): void {
  const current = sql.exec("SELECT 1 FROM bots WHERE name = ? AND wake_id = ?", bot, wakeId).toArray().length > 0;
  if (!current) {
    sql.exec("UPDATE bots SET wake_due_at = ? WHERE name = ? AND wake_state = 'waiting' AND wake_attempts = 0 AND wake_due_at > ?", now, bot, now);
  } else if (record.kind === "retry") {
    postponeWake(sql, bot, now, record.result, record.dueAt);
  } else if (record.kind === "accepted") {
    sql.exec(
      `UPDATE bots SET last_wake_result = ?, last_wake_at = ?, last_accepted_at = ?, signal_version = iif(signal_version IS NULL, NULL, ?),
         wake_id = NULL, wake_state = NULL, wake_due_at = NULL, wake_attempts = 0
       WHERE name = ?`,
      record.result,
      now,
      now,
      randomToken(),
      bot,
    );
  } else {
    endWake(sql, bot, now, record.result);
  }
}
