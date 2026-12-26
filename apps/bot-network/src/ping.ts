import type { PingFailure, PingStatus } from "./admin.ts";
import { RelayError } from "./errors.ts";
import { CLAIM_MS, type DueWake } from "./registry.ts";
import type { WakeMode, WakeResult } from "./wake.ts";

const MINUTE_MS = 60_000;
/** A run of a bot starts within seconds. The rest is for a bot that first ends other work. */
const WAIT_MS = 5 * MINUTE_MS;
/** How long the end of a ping stays known to a command that still asks about it. */
const KEPT_MS = 10 * MINUTE_MS;

type Signal = PingStatus["signal"];
type PingRow = {
  bot: string;
  id: string;
  mode: WakeMode;
  started_at: number;
  ends_at: number;
  signal: string | null;
  looked_at: number | null;
  read_at: number | null;
};

/** Notes that the owner waits for the bot to answer this wake. It takes the place of the bot's earlier ping. */
export function startPing(sql: SqlStorage, { bot, wakeId, wake }: DueWake, now: number): void {
  // A bot that has just looked at its signal URL looks again after one interval, and may be late.
  const waitMs = WAIT_MS + (wake.mode === "polling" ? 2000 * wake.intervalSeconds : 0);
  sql.exec("INSERT OR REPLACE INTO pings (bot, id, mode, started_at, ends_at) VALUES (?, ?, ?, ?, ?)", bot, wakeId, wake.mode, now, now + waitMs);
}

/** The ping that still waits for the bot. Another signal would only start the bot twice. */
export function waitingPing(sql: SqlStorage, bot: string, now: number): PingStatus | null {
  const ping = findPing(sql, bot);
  if (ping === undefined || ping.read_at !== null || now >= ping.ends_at) return null;
  const status = toStatus(ping, now);
  return status.signal.state === "failed" ? null : status;
}

export function pingStatus(sql: SqlStorage, bot: string, id: string, now: number): PingStatus {
  const ping = findPing(sql, bot);
  if (ping?.id !== id) throw new RelayError("ping_ended", "This ping has ended, because the bot was changed or another ping took its place. Run the command again.");
  return toStatus(ping, now);
}

/** Returns whether the wake is that of a ping. */
export function recordSignal(sql: SqlStorage, { bot, wakeId }: DueWake, result: WakeResult): boolean {
  const signal = JSON.stringify(toSignal(result));
  return sql.exec("UPDATE pings SET signal = ? WHERE bot = ? AND id = ? AND signal IS NULL RETURNING 1", signal, bot, wakeId).toArray().length > 0;
}

/** The bot got the new state of its signal URL. */
export function recordLook(sql: SqlStorage, bot: string, now: number): void {
  sql.exec("UPDATE pings SET looked_at = ? WHERE bot = ? AND signal IS NOT NULL AND looked_at IS NULL", now, bot);
}

export function recordRead(sql: SqlStorage, bot: string, now: number): void {
  sql.exec("UPDATE pings SET read_at = ? WHERE bot = ? AND read_at IS NULL", now, bot);
}

export function forgetPings(sql: SqlStorage, now: number): void {
  sql.exec("DELETE FROM pings WHERE ends_at <= ?", now - KEPT_MS);
}

function findPing(sql: SqlStorage, bot: string): PingRow | undefined {
  return sql.exec<PingRow>("SELECT * FROM pings WHERE bot = ?", bot).toArray()[0];
}

function toStatus(ping: PingRow, now: number): PingStatus {
  const after = (time: number | null) => (time === null ? null : seconds(time - ping.started_at));
  return {
    ping_id: ping.id,
    mode: ping.mode,
    signal: signalOf(ping, now),
    looked_after_seconds: after(ping.looked_at),
    read_after_seconds: after(ping.read_at),
    waited_seconds: seconds(now - ping.started_at),
    wait_seconds: seconds(ping.ends_at - ping.started_at),
  };
}

function signalOf({ signal, started_at }: PingRow, now: number): Signal {
  if (signal !== null) return JSON.parse(signal);
  if (now < started_at + CLAIM_MS) return { state: "calling" };
  return { state: "failed", cause: "unreachable", reason: "the relay stopped during the call" };
}

const CAUSES = { broken: "refused", retry: "unreachable" } as const satisfies Record<string, PingFailure>;

function toSignal(result: WakeResult): Signal {
  if (result.kind !== "accepted") return { state: "failed", cause: CAUSES[result.kind], reason: result.reason };
  if (result.note !== undefined) return { state: "failed", cause: "not_started", reason: `the receiver says ${result.note}` };
  return { state: "accepted" };
}

function seconds(ms: number): number {
  return Math.floor(ms / 1000);
}
