import { DurableObject } from "cloudflare:workers";
import type { AdminCommand, AdminResult, NewWake } from "./admin.ts";
import { RelayError, UNAUTHORIZED, type Outcome } from "./errors.ts";
import { apply, contentOf, hasUnread, sweep, type Ledger } from "./ledger.ts";
import { readLimits, type Limits, type LimitVars } from "./limits.ts";
import {
  addBot,
  botsToWake,
  changeSignal,
  claimWake,
  findBotByKey,
  findSignal,
  listBots,
  recordWake,
  requestWake,
  rotateKey,
  setAbout,
  setDisabled,
  setWake,
  type DueWake,
  type PreparedWake,
  type StoredWake,
  type WakeRecord,
} from "./registry.ts";
import type { CallResult } from "./results.ts";
import { SCHEMA } from "./schema.ts";
import { importEncryptionKey, open, seal, sha256 } from "./secrets.ts";
import type { Call } from "./tools.ts";
import { deliver, retryDelay, type Wake, type WakeResult } from "./wake.ts";

export type Env = LimitVars & {
  RELAY: DurableObjectNamespace<Relay>;
  ADMIN_KEY?: string;
  ENCRYPTION_KEY?: string;
};

// Cloudflare lets one run wait for 6 calls at a time. A seventh would wait in line while its own timeout runs.
const WAKES_PER_TICK = 6;
// Of each kind: expired, due, and to delete. A pool at its limit makes at most 90 messages an hour, notices included, so 3000 an hour clears any backlog.
const MESSAGES_PER_TICK = 50;

/** The one object that owns all state. Everything it changes, it changes in synchronous transactions. */
export class Relay extends DurableObject<Env> {
  readonly #sql: SqlStorage;
  readonly #limits: Limits;
  #encryptionKey: Promise<CryptoKey> | undefined;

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
        if (command.op === "add") addBot(ledger.sql, ledger.now, command.bot, command.about, command.keyHash, wake);
        else setWake(ledger.sql, ledger.now, command.bot, wake);
        wakeIfUnread(ledger, command.bot);
        return { done: true };
      });
    }
    return this.#operate((ledger) => {
      const { sql } = ledger;
      switch (command.op) {
        case "set-about":
          setAbout(sql, command.bot, command.about);
          break;
        case "rotate-key":
          rotateKey(sql, command.bot, command.keyHash);
          break;
        case "enable":
        case "disable":
          setDisabled(sql, ledger.now, command.bot, command.op === "disable");
          wakeIfUnread(ledger, command.bot);
          break;
        case "list":
          return { bots: listBots(sql) };
      }
      return { done: true };
    });
  }

  /**
   * The cron trigger calls this once a minute. It is the only thing that moves the relay on without a call
   * from a bot or the owner, and nothing it does can make it run again sooner.
   */
  async tick(): Promise<void> {
    try {
      sweep(this.#ledger(), MESSAGES_PER_TICK);
    } finally {
      const wakes = this.#claim(botsToWake(this.#sql, this.now(), WAKES_PER_TICK));
      await Promise.all(wakes.map((wake) => this.#deliver(wake)));
    }
  }

  /** The wake of an operation gets one attempt behind the answer. The cron trigger makes the others. */
  #operate<T>(operation: (ledger: Ledger) => T): Outcome<T> {
    const woken: string[] = [];
    let outcome: Outcome<T>;
    try {
      outcome = { ok: true, value: this.ctx.storage.transactionSync(() => operation(this.#ledger(woken))) };
    } catch (error) {
      if (!(error instanceof RelayError)) throw error;
      return { ok: false, code: error.code, message: error.message };
    }
    for (const wake of this.#claim(woken)) this.ctx.waitUntil(this.#deliver(wake));
    return outcome;
  }

  #ledger(woken: string[] = []): Ledger {
    const now = this.now();
    return {
      sql: this.#sql,
      now,
      limits: this.#limits,
      transaction: (work) => this.ctx.storage.transactionSync(work),
      wake: (bot) => {
        if (requestWake(this.#sql, bot, now)) woken.push(bot);
      },
    };
  }

  /** Each bot has a transaction of its own, so one whose row is broken keeps no other bot asleep. */
  #claim(bots: string[]): DueWake[] {
    const now = this.now();
    return bots.flatMap((bot) => {
      try {
        return this.ctx.storage.transactionSync(() => claimWake(this.#sql, bot, now, this.#limits.wakesPerBotHour)) ?? [];
      } catch {
        console.error(`The wake of ${bot} cannot be claimed.`);
        return [];
      }
    });
  }

  /** Other calls run while a webhook is awaited, so the result is written only if the wake is still the same. */
  async #deliver(due: DueWake): Promise<void> {
    const result = await this.#attempt(due);
    recordWake(this.#sql, due, this.now(), toRecord(result, due.attempt, this.now()));
  }

  async #attempt(due: DueWake): Promise<WakeResult> {
    let wake: Wake;
    try {
      wake = await this.#openWake(due.bot, due.wake);
    } catch {
      return { kind: "broken", reason: "the stored webhook cannot be decrypted; run bot-network set-wake" };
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
  if (hasUnread(ledger.sql, bot, ledger.now)) ledger.wake(bot);
}

function toRecord(result: WakeResult, attempt: number, now: number): WakeRecord {
  if (result.kind === "accepted") {
    return { kind: "accepted", result: result.note === undefined ? "accepted" : `accepted, but the receiver says ${result.note}` };
  }
  if (result.kind === "broken") return { kind: "stopped", result: `broken: ${result.reason}` };
  const delay = retryDelay(attempt);
  if (delay === null) return { kind: "stopped", result: `gave up: ${result.reason}` };
  return { kind: "retry", result: `will retry: ${result.reason}`, dueAt: now + (result.afterMs ?? delay) };
}
