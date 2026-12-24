import type { BotStatus, NewWake } from "./admin.ts";
import { RelayError } from "./errors.ts";
import { hasUnread } from "./ledger.ts";
import { randomToken } from "./secrets.ts";
import type { Wake } from "./wake.ts";

/** A wake as the database holds it. The webhook's URL and bearer are sealed together. */
export type StoredWake = { mode: "webhook"; sealed: string } | Wake<"polling">;
export type PreparedWake = { stored: StoredWake; signalHash: string | null };

export type DueWake = { bot: string; wake: StoredWake; wakeId: string; attempts: number };

export function findBotByKey(sql: SqlStorage, keyHash: string): string | undefined {
  return sql.exec<{ name: string }>("SELECT name FROM bots WHERE key_hash = ? AND disabled = 0", keyHash).toArray()[0]?.name;
}

export function findSignal(sql: SqlStorage, signalHash: string): string | undefined {
  return sql
    .exec<{ signal_version: string }>("SELECT signal_version FROM bots WHERE signal_hash = ? AND disabled = 0", signalHash)
    .toArray()[0]?.signal_version;
}

export function addBot(sql: SqlStorage, bot: string, keyHash: string, wake: PreparedWake, mayAsk: string[]): void {
  const [existing] = sql.exec<{ key_hash: string }>("SELECT key_hash FROM bots WHERE name = ?", bot).toArray();
  if (existing === undefined) {
    sql.exec(
      "INSERT INTO bots (name, key_hash, wake, signal_hash, signal_version) VALUES (?, ?, ?, ?, ?)",
      bot,
      keyHash,
      ...wakeColumns(wake),
    );
  } else if (existing.key_hash === keyHash) {
    // The same key means the same command again: its first answer was lost on the way.
    setWake(sql, bot, wake);
  } else {
    throw new RelayError("bot_exists", `There is already a bot named ${bot}. Use rotate-key to change its key, or set-wake to change how it is woken.`);
  }
  for (const other of mayAsk) allow(sql, bot, other);
}

export function rotateKey(sql: SqlStorage, bot: string, keyHash: string): void {
  checkBot(sql, bot);
  sql.exec("UPDATE bots SET key_hash = ? WHERE name = ?", keyHash, bot);
}

export function setWake(sql: SqlStorage, bot: string, wake: PreparedWake): void {
  checkBot(sql, bot);
  sql.exec("UPDATE bots SET wake = ?, signal_hash = ?, signal_version = ? WHERE name = ?", ...wakeColumns(wake), bot);
  clearWake(sql, bot);
}

function wakeColumns({ stored, signalHash }: PreparedWake): [string, string | null, string | null] {
  return [JSON.stringify(stored), signalHash, signalHash === null ? null : randomToken()];
}

export function setDisabled(sql: SqlStorage, bot: string, disabled: boolean): void {
  checkBot(sql, bot);
  sql.exec("UPDATE bots SET disabled = ? WHERE name = ?", disabled ? 1 : 0, bot);
  clearWake(sql, bot);
}

export function allow(sql: SqlStorage, sender: string, recipient: string): void {
  if (sender === recipient) throw new RelayError("invalid_arguments", "A bot cannot ask itself.");
  checkBot(sql, sender);
  checkBot(sql, recipient);
  sql.exec("INSERT INTO allowed (sender, recipient) VALUES (?, ?) ON CONFLICT DO NOTHING", sender, recipient);
}

export function disallow(sql: SqlStorage, sender: string, recipient: string): void {
  checkBot(sql, sender);
  checkBot(sql, recipient);
  sql.exec("DELETE FROM allowed WHERE sender = ? AND recipient = ?", sender, recipient);
}

function checkBot(sql: SqlStorage, bot: string): void {
  if (sql.exec("SELECT 1 FROM bots WHERE name = ?", bot).toArray().length === 0) {
    throw new RelayError("bot_not_found", `There is no bot named ${bot}. Add it first.`);
  }
}

export function listBots(sql: SqlStorage): BotStatus[] {
  type Row = {
    name: string;
    disabled: number;
    mode: NewWake["mode"];
    last_wake_result: string | null;
    last_wake_at: number | null;
    last_accepted_at: number | null;
    unread: number;
    leased: number;
  };
  return sql
    .exec<Row>(
      `SELECT name, disabled, json_extract(wake, '$.mode') AS mode, last_wake_result, last_wake_at, last_accepted_at,
         (SELECT COUNT(*) FROM messages WHERE state = 'unread' AND recipient = name) AS unread,
         (SELECT COUNT(*) FROM messages WHERE state = 'leased' AND recipient = name) AS leased
       FROM bots ORDER BY name`,
    )
    .toArray()
    .map((row) => ({
      bot: row.name,
      enabled: row.disabled === 0,
      mode: row.mode,
      last_wake:
        row.last_wake_result === null || row.last_wake_at === null
          ? null
          : { result: row.last_wake_result, at: new Date(row.last_wake_at).toISOString() },
      last_accepted_at: row.last_accepted_at === null ? null : new Date(row.last_accepted_at).toISOString(),
      unread: row.unread,
      leased: row.leased,
      may_ask: sql
        .exec<{ recipient: string }>("SELECT recipient FROM allowed WHERE sender = ? ORDER BY recipient", row.name)
        .toArray()
        .map(({ recipient }) => recipient),
    }));
}

/**
 * Records that `bot` must be woken. A wake that waits for its next attempt covers this one too. One
 * whose call is under way does not: the bot may have looked before the new message came.
 */
export function requestWake(sql: SqlStorage, bot: string, now: number, inFlight: ReadonlySet<string>): void {
  const [pending] = sql.exec<{ wake_id: string | null }>("SELECT wake_id FROM bots WHERE name = ? AND disabled = 0", bot).toArray();
  if (pending === undefined) return;
  if (pending.wake_id !== null && !inFlight.has(pending.wake_id)) return;
  sql.exec("UPDATE bots SET wake_id = ?, wake_due_at = ?, wake_attempts = 0 WHERE name = ?", randomToken(), now, bot);
}

/** The wakes to deliver now. A bot that has read everything in the meantime is left alone. */
export function takeDueWakes(sql: SqlStorage, now: number): DueWake[] {
  return sql
    .exec<{ name: string; wake: string; wake_id: string; wake_attempts: number }>(
      "SELECT name, wake, wake_id, wake_attempts FROM bots WHERE wake_id IS NOT NULL AND wake_due_at <= ?",
      now,
    )
    .toArray()
    .flatMap((row) => {
      if (!hasUnread(sql, row.name)) {
        clearWake(sql, row.name);
        if (row.wake_attempts > 0) sql.exec("UPDATE bots SET last_wake_result = 'not retried: already read', last_wake_at = ? WHERE name = ?", now, row.name);
        return [];
      }
      return [{ bot: row.name, wake: JSON.parse(row.wake), wakeId: row.wake_id, attempts: row.wake_attempts }];
    });
}

export function clearWake(sql: SqlStorage, bot: string): void {
  sql.exec("UPDATE bots SET wake_id = NULL, wake_due_at = NULL, wake_attempts = 0 WHERE name = ?", bot);
}

export type WakeRecord =
  | { kind: "accepted" }
  | { kind: "retry"; result: string; dueAt: number }
  | { kind: "stopped"; result: string };

/** Writes an attempt's result, unless another wake has taken its place since. */
export function recordWake(sql: SqlStorage, { bot, wakeId }: DueWake, now: number, record: WakeRecord): void {
  const current = sql.exec("SELECT 1 FROM bots WHERE name = ? AND wake_id = ?", bot, wakeId).toArray().length > 0;
  if (!current) return;
  const result = record.kind === "accepted" ? "accepted" : record.result;
  sql.exec("UPDATE bots SET last_wake_result = ?, last_wake_at = ? WHERE name = ?", result, now, bot);
  if (record.kind === "accepted") sql.exec("UPDATE bots SET last_accepted_at = ? WHERE name = ?", now, bot);
  if (record.kind === "retry") {
    sql.exec("UPDATE bots SET wake_due_at = ?, wake_attempts = wake_attempts + 1 WHERE name = ?", record.dueAt, bot);
  } else {
    clearWake(sql, bot);
  }
}

export function changeSignal(sql: SqlStorage, { bot, wakeId }: DueWake): void {
  sql.exec("UPDATE bots SET signal_version = ? WHERE name = ? AND wake_id = ?", randomToken(), bot, wakeId);
}
