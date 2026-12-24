import { DurableObject } from "cloudflare:workers";
import type { AdminCommand, AdminResult, NewWake } from "./admin.ts";
import { RelayError, UNAUTHORIZED, type Outcome } from "./errors.ts";
import { apply, contentOf, hasUnread, nextTimer, sweep, type Ledger } from "./ledger.ts";
import { readLimits, type Limits, type LimitVars } from "./limits.ts";
import {
  addBot,
  allow,
  changeSignal,
  disallow,
  findBotByKey,
  findSignal,
  listBots,
  recordWake,
  requestWake,
  rotateKey,
  setDisabled,
  setWake,
  takeDueWakes,
  type DueWake,
  type PreparedWake,
  type StoredWake,
  type WakeRecord,
} from "./registry.ts";
import type { CallResult } from "./results.ts";
import { SCHEMA } from "./schema.ts";
import { importEncryptionKey, open, seal, sha256 } from "./secrets.ts";
import type { Call } from "./tools.ts";
import { deliver, type Wake, type WakeResult } from "./wake.ts";

export type Env = LimitVars & {
  RELAY: DurableObjectNamespace<Relay>;
  ADMIN_KEY?: string;
  ENCRYPTION_KEY?: string;
};

const SECOND = 1000;
const MINUTE = 60 * SECOND;
// After the last one the relay waits for the message's next nudge.
const RETRY_DELAYS_MS = [10 * SECOND, 30 * SECOND, 2 * MINUTE, 10 * MINUTE];

/** The one object that owns all state. Everything it changes, it changes in synchronous transactions. */
export class Relay extends DurableObject<Env> {
  readonly #sql: SqlStorage;
  readonly #limits: Limits;
  #encryptionKey: Promise<CryptoKey> | undefined;
  readonly #inFlight = new Set<string>();

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    this.#sql = ctx.storage.sql;
    this.#limits = readLimits(env);
    this.#sql.exec(SCHEMA);
  }

  protected now(): number {
    return Date.now();
  }

  isBotKey(keyHash: string): boolean {
    return findBotByKey(this.#sql, keyHash) !== undefined;
  }

  /** Reads one row and changes nothing: a polling bot asks thousands of times a day. */
  signal(signalHash: string): string | null {
    return findSignal(this.#sql, signalHash) ?? null;
  }

  async call(keyHash: string, call: Call): Promise<Outcome<CallResult>> {
    const contentHash = await sha256(contentOf(call));
    const bot = findBotByKey(this.#sql, keyHash);
    if (bot === undefined) return { ok: false, code: "unauthorized", message: UNAUTHORIZED };
    return this.#operate((ledger) => apply(ledger, bot, call, contentHash));
  }

  async admin(command: AdminCommand): Promise<Outcome<AdminResult>> {
    if ("wake" in command) {
      const wake = await this.#prepareWake(command.bot, command.wake);
      return this.#operate((ledger) => {
        if (command.op === "add") addBot(ledger.sql, command.bot, command.keyHash, wake, command.mayAsk);
        else setWake(ledger.sql, command.bot, wake);
        wakeIfUnread(ledger, command.bot);
        return { done: true };
      });
    }
    return this.#operate((ledger) => {
      const { sql } = ledger;
      switch (command.op) {
        case "rotate-key":
          rotateKey(sql, command.bot, command.keyHash);
          break;
        case "allow":
          allow(sql, command.from, command.to);
          break;
        case "disallow":
          disallow(sql, command.from, command.to);
          break;
        case "enable":
        case "disable":
          setDisabled(sql, command.bot, command.op === "disable");
          wakeIfUnread(ledger, command.bot);
          break;
        case "list":
          return { bots: listBots(sql) };
      }
      return { done: true };
    });
  }

  override async alarm(): Promise<void> {
    this.#sweep();
    await Promise.all(takeDueWakes(this.#sql, this.now()).map((wake) => this.#deliver(wake)));
    await this.schedule();
  }

  /** Sets the alarm for the next timer. A send makes its wake due now, so the alarm delivers it at once. */
  async schedule(): Promise<void> {
    const current = await this.ctx.storage.getAlarm();
    // Nothing may run between reading the timers and setting the alarm, or an older time could win.
    const next = nextTimer(this.#sql);
    if (next === null) return;
    const at = Date.now() + Math.max(0, next - this.now());
    if (current === null || at !== current) await this.ctx.storage.setAlarm(at);
  }

  async #operate<T>(operation: (ledger: Ledger) => T): Promise<Outcome<T>> {
    this.#sweep();
    let outcome: Outcome<T>;
    try {
      outcome = { ok: true, value: this.ctx.storage.transactionSync(() => operation(this.#ledger())) };
    } catch (error) {
      if (!(error instanceof RelayError)) throw error;
      outcome = { ok: false, code: error.code, message: error.message };
    }
    await this.schedule();
    return outcome;
  }

  /** In a transaction of its own, so an operation that fails does not undo it. */
  #sweep(): void {
    const next = nextTimer(this.#sql);
    if (next === null || next > this.now()) return;
    this.ctx.storage.transactionSync(() => sweep(this.#ledger()));
  }

  #ledger(): Ledger {
    const now = this.now();
    return {
      sql: this.#sql,
      now,
      limits: this.#limits,
      wake: (bot) => requestWake(this.#sql, bot, now, this.#inFlight),
    };
  }

  /** Other calls run while a webhook is awaited, so the result is written only if the wake is still the same. */
  async #deliver(due: DueWake): Promise<void> {
    this.#inFlight.add(due.wakeId);
    try {
      const result = await this.#attempt(due);
      recordWake(this.#sql, due, this.now(), toRecord(result, due.attempts, this.now()));
    } finally {
      this.#inFlight.delete(due.wakeId);
    }
  }

  async #attempt(due: DueWake): Promise<WakeResult> {
    let wake: Wake;
    try {
      wake = await this.#openWake(due.bot, due.wake);
    } catch {
      return { kind: "broken", reason: "the stored webhook cannot be decrypted; run set-wake" };
    }
    return deliver(wake, { wakeId: due.wakeId, now: this.now(), changeSignal: () => changeSignal(this.#sql, due) });
  }

  #key(): Promise<CryptoKey> {
    return (this.#encryptionKey ??= importEncryptionKey(this.env.ENCRYPTION_KEY ?? ""));
  }

  async #prepareWake(bot: string, wake: NewWake): Promise<PreparedWake> {
    if (wake.mode === "polling") {
      return { stored: { mode: "polling", intervalSeconds: wake.intervalSeconds }, signalHash: wake.signalHash };
    }
    const target = JSON.stringify([wake.url, wake.bearer]);
    return { stored: { mode: "webhook", sealed: await seal(await this.#key(), bot, target) }, signalHash: null };
  }

  async #openWake(bot: string, stored: StoredWake): Promise<Wake> {
    if (stored.mode === "polling") return stored;
    const [url, bearer] = JSON.parse(await open(await this.#key(), bot, stored.sealed));
    return { mode: "webhook", url, bearer };
  }
}

function wakeIfUnread(ledger: Ledger, bot: string): void {
  if (hasUnread(ledger.sql, bot)) ledger.wake(bot);
}

function toRecord(result: WakeResult, attempts: number, now: number): WakeRecord {
  if (result.kind === "accepted") {
    return { kind: "accepted", result: result.note === undefined ? "accepted" : `accepted, but the receiver says ${result.note}` };
  }
  if (result.kind === "broken") return { kind: "stopped", result: `broken: ${result.reason}` };
  const delay = RETRY_DELAYS_MS[attempts];
  if (delay === undefined) return { kind: "stopped", result: `gave up: ${result.reason}` };
  return { kind: "retry", result: `will retry: ${result.reason}`, dueAt: now + (result.afterMs ?? delay) };
}
