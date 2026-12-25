import { DurableObject } from "cloudflare:workers";
import type { AdminCommand, AdminResult, NewWake } from "./admin.ts";
import { RelayError, UNAUTHORIZED, type Outcome } from "./errors.ts";
import { apply, contentOf, hasUnread, sweep, type Ledger } from "./ledger.ts";
import { readLimits, type Limits, type LimitVars } from "./limits.ts";
import { describeRequest, listRequests } from "./log.ts";
import { forgetPings, pingStatus, recordLook, recordRead, recordSignal, startPing, waitingPing } from "./ping.ts";
import {
  addBot,
  botsToWake,
  claimPing,
  claimWake,
  findBotByKey,
  findSignal,
  listBots,
  prepareDatabase,
  recordWake,
  requestWake,
  rotateKey,
  setAbout,
  setDisabled,
  setService,
  setWake,
  type DueWake,
  type StoredWake,
  type WakeRecord,
} from "./registry.ts";
import type { CallResult } from "./results.ts";
import { importEncryptionKey, open, randomToken, seal, sha256 } from "./secrets.ts";
import { serviceOf, setupSteps, type Bot } from "./services.ts";
import type { Call } from "./tools.ts";
import { deliver, MAX_ATTEMPTS, retryDelay, type Wake, type WakeResult } from "./wake.ts";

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
    ctx.storage.transactionSync(() => prepareDatabase(this.#sql));
  }

  protected now(): number {
    return Date.now();
  }

  findBot(keyHash: string): Bot | null {
    return findBotByKey(this.#sql, keyHash) ?? null;
  }

  /** Reads one row and changes nothing, unless a ping waits for the look: a polling bot asks thousands of times a day. */
  signal(signalHash: string): string | null {
    const signal = findSignal(this.#sql, signalHash);
    if (signal === undefined) return null;
    recordLook(this.#sql, signal.bot, this.now());
    return signal.version;
  }

  /** `origin` is the address the bot called. */
  async call(keyHash: string, call: Call, origin: string): Promise<Outcome<CallResult>> {
    switch (call.tool) {
      case "setup":
        return this.#operateAs(keyHash, (_ledger, bot) => ({ steps: setupSteps(bot, origin) }));
      case "create_signal_url": {
        const token = randomToken();
        const wake = { stored: { mode: "polling", intervalSeconds: call.intervalSeconds }, signalHash: await sha256(token) } as const;
        return this.#operateAs(keyHash, (ledger, bot) => {
          if (!serviceOf(bot).tools.includes(call.tool)) throw new RelayError("not_found", "You have no such tool. Call setup to see how you are woken.");
          setWake(ledger.sql, ledger.now, bot.name, wake);
          wakeIfUnread(ledger, bot.name);
          return { signal_url: `${origin}/signal/${token}` };
        });
      }
      default: {
        const content = contentOf(call);
        // A read has no content and so waits for nothing here. One that began before a ping has ended before it, too.
        const contentHash = content === "" ? "" : await sha256(content);
        return this.#operateAs(keyHash, (ledger, bot) => {
          const result = apply(ledger, bot, call, contentHash);
          if (call.tool === "read") recordRead(ledger.sql, bot.name, ledger.now);
          return result;
        });
      }
    }
  }

  async admin(command: AdminCommand): Promise<Outcome<AdminResult>> {
    if (command.op === "ping") return this.#ping(command.bot);
    if (command.op === "set-wake") {
      const stored = await this.#sealWake(command.bot, command.wake);
      return this.#operate((ledger) => {
        setWake(ledger.sql, ledger.now, command.bot, { stored, signalHash: null });
        wakeIfUnread(ledger, command.bot);
        return { done: true };
      });
    }
    return this.#operate((ledger) => {
      const { sql } = ledger;
      switch (command.op) {
        case "add":
          addBot(sql, ledger.now, command);
          break;
        case "set-service":
          setService(sql, ledger.now, command.bot, command.service);
          break;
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
        case "log":
          return listRequests(sql, ledger.now, command.limit);
        case "log-request":
          return { request: describeRequest(sql, ledger.now, command.messageId) };
        case "ping-status":
          return { ping: pingStatus(sql, command.bot, command.pingId, ledger.now) };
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
      forgetPings(this.#sql, this.now());
      sweep(this.#ledger(), MESSAGES_PER_TICK);
    } finally {
      const wakes = this.#claim(botsToWake(this.#sql, this.now(), WAKES_PER_TICK));
      await Promise.all(wakes.map((wake) => this.#deliver(wake)));
    }
  }

  /** Sends the bot one signal in the way that a message does. While the bot still has to answer an earlier ping, that one goes on. */
  #ping(bot: string): Outcome<AdminResult> {
    const now = this.now();
    let due: DueWake | undefined;
    const outcome = this.#operate(({ sql }) => {
      const waiting = waitingPing(sql, bot, now);
      if (waiting !== null) return { ping: waiting };
      due = claimPing(sql, bot, now, this.#limits.wakesPerBotHour);
      startPing(sql, due, now);
      return { ping: pingStatus(sql, bot, due.wakeId, now) };
    });
    if (due !== undefined) this.ctx.waitUntil(this.#deliver(due));
    return outcome;
  }

  #operateAs<T>(keyHash: string, operation: (ledger: Ledger, bot: Bot) => T): Outcome<T> {
    const bot = findBotByKey(this.#sql, keyHash);
    if (bot === undefined) return { ok: false, code: "unauthorized", message: UNAUTHORIZED };
    return this.#operate((ledger) => operation(ledger, bot));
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
    const now = this.now();
    const isPing = recordSignal(this.#sql, due, result);
    // A ping that fails while the bot has nothing to read is not tried again.
    const attempt = isPing && !hasUnread(this.#sql, due.bot, now) ? MAX_ATTEMPTS : due.attempt;
    recordWake(this.#sql, due, now, toRecord(result, attempt, now));
  }

  async #attempt(due: DueWake): Promise<WakeResult> {
    let wake: Wake;
    try {
      wake = await this.#openWake(due.bot, due.wake);
    } catch {
      return { kind: "broken", reason: "the stored webhook cannot be decrypted; run bot-network set-wake" };
    }
    return deliver(wake, { wakeId: due.wakeId, now: this.now() });
  }

  #key(): Promise<CryptoKey> {
    return (this.#encryptionKey ??= importEncryptionKey(this.env.ENCRYPTION_KEY ?? ""));
  }

  async #sealWake(bot: string, { mode, url, bearer }: NewWake): Promise<StoredWake> {
    return { mode, sealed: await seal(await this.#key(), bot, JSON.stringify([url, bearer])) };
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
