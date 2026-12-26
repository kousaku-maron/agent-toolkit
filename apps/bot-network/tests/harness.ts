import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer, type IncomingHttpHeaders, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { stripTypeScriptTypes } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { text } from "node:stream/consumers";
import { fileURLToPath } from "node:url";
import { Miniflare } from "miniflare";
import type { AdminCommand, AdminResult, BotStatus, NewWake } from "../src/admin.ts";
import type { BotsResult, InboxResult, ReplyResult, RequestResult, SendResult, SetupResult, SignalUrlResult, UnansweredResult } from "../src/results.ts";
import type { ServiceName } from "../src/services.ts";

export const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));

export const SECOND = 1000;
export const MINUTE = 60 * SECOND;
export const HOUR = 60 * MINUTE;
export const DAY = 24 * HOUR;

/** Builds what `wrangler deploy` would upload, without a login, telemetry or a file in the real HOME. */
export function buildBundle(): string {
  const sandbox = mkdtempSync(join(tmpdir(), "bot-network-build-"));
  try {
    const { status, stdout, stderr } = spawnSync(
      process.execPath,
      [join(ROOT, "node_modules/wrangler/bin/wrangler.js"), "deploy", "--dry-run", "--outdir", join(sandbox, "out")],
      {
        cwd: ROOT,
        encoding: "utf8",
        env: {
          PATH: process.env.PATH,
          HOME: sandbox,
          WRANGLER_SEND_METRICS: "false",
          WRANGLER_NO_SKILLS_UPDATE_PROMPTS: "true",
          WRANGLER_HIDE_BANNER: "true",
        },
      },
    );
    if (status !== 0) throw new Error(`wrangler deploy --dry-run failed:\n${stdout}${stderr}`);
    return readFileSync(join(sandbox, "out/index.js"), "utf8");
  } finally {
    rmSync(sandbox, { recursive: true, force: true });
  }
}

let bundle: string | undefined;

export type RelayOptions = { adminKey: string; encryptionKey: string; vars?: Record<string, string>; persistTo?: string; port?: number; bare?: boolean };

/** Runs the shipped bundle. Unless `bare`, tests/worker.ts wraps it with a clock the tests can move. */
export function startMiniflare({ adminKey, encryptionKey, vars = {}, persistTo, port, bare = false }: RelayOptions): Miniflare {
  bundle ??= process.env.BOT_NETWORK_BUNDLE === undefined ? buildBundle() : readFileSync(process.env.BOT_NETWORK_BUNDLE, "utf8");
  const shipped = { "src/index.ts": { type: "esm" as const, contents: bundle } };
  const wrapper = {
    "tests/worker.ts": { type: "esm" as const, contents: stripTypeScriptTypes(readFileSync(join(ROOT, "tests/worker.ts"), "utf8")) },
  };
  const className = bare ? "Relay" : "TestRelay";
  const secret = (value: string) => ({ type: "text" as const, value });
  return new Miniflare({
    telemetry: { enabled: false },
    unsafeTriggerHandlers: true,
    ...(port === undefined ? {} : { port }),
    ...(persistTo === undefined ? {} : { resourcePersistencePath: persistTo }),
    workers: [
      {
        config: {
          name: "bot-network",
          compatibilityDate: "2026-12-17",
          manifest: {
            mainModule: bare ? "src/index.ts" : "tests/worker.ts",
            modules: bare ? shipped : { ...shipped, ...wrapper },
          },
          exports: { [className]: { type: "durable-object", storage: "sqlite" } },
          env: {
            RELAY: { type: "durable-object", worker: "bot-network", exportName: className },
            ADMIN_KEY: secret(adminKey),
            ENCRYPTION_KEY: secret(encryptionKey),
            ...Object.fromEntries(Object.entries(vars).map(([name, value]) => [name, secret(value)])),
          },
        },
      },
    ],
  });
}

export type Run = { code: number | null; stdout: string; stderr: string };

/** The owner's machine: the bot-network command with a HOME of its own, run from that HOME. */
export class Owner {
  readonly home: string;
  readonly #command: string[];
  readonly output: string[] = [];

  constructor(home: string, command = [process.execPath, join(ROOT, "scripts/bots.ts")]) {
    this.home = home;
    this.#command = command;
  }

  file(name: string): string {
    return join(this.home, ".config/bot-network", name);
  }

  secret(name: string): string {
    return readFileSync(this.file(name), "utf8");
  }

  run(args: string[], input = ""): Promise<Run> {
    return this.#run([...this.#command, ...args], input);
  }

  /** Types each line of `input` at a prompt. `stdout` is what the terminal showed. */
  runInTerminal(args: string[], input: string): Promise<Run> {
    return this.#run(["python3", join(ROOT, "tests/type-in-terminal.py"), ...this.#command, ...args], input);
  }

  async #run([command = "", ...args]: string[], input: string): Promise<Run> {
    const child = spawn(command, args, { cwd: this.home, env: { PATH: process.env.PATH, HOME: this.home } });
    child.stdin.end(input);
    const [stdout, stderr, [code]] = await Promise.all([text(child.stdout), text(child.stderr), once(child, "close")]);
    this.output.push(stdout, stderr);
    return { code, stdout, stderr };
  }

  async bots(args: string[], input = ""): Promise<string> {
    const { code, stdout, stderr } = await this.run(args, input);
    assert.equal(code, 0, `bot-network ${args.join(" ")} failed: ${stderr}`);
    return stdout;
  }
}

/** fetch asks for gzip by default, and Miniflare then starts a compressor for each answer, however short. */
const UNCOMPRESSED = { "Accept-Encoding": "identity" };

/** For a relay that many tests share: within one hour of its clock they send more than the pool limit lets through. */
export const SHARED_BY_MANY_TESTS = { REQUESTS_PER_POOL_HOUR: "1000" };

/** A test, or a whole file when given node:test's own `after`. */
export type Scope = { after: (cleanup: () => void | Promise<void>) => void };

export type Usage = { invocations: Record<string, number>; rowsRead: number; rowsWritten: number; alarm: number | null };

export type TestRelay = Awaited<ReturnType<typeof startRelay>>;

/**
 * A file starts all its relays before its first test. node:test runs `after` as soon as no known test is
 * left, which can be while the next relay still starts.
 */
export async function startRelay(scope: Scope, options: { vars?: Record<string, string>; persist?: boolean; bare?: boolean } = {}) {
  const sandbox = mkdtempSync(join(tmpdir(), "bot-network-test-"));
  const home = join(sandbox, "home");
  mkdirSync(home);
  const owner = new Owner(home);
  // The Worker needs the keys before it has an address, and init needs the address.
  await owner.bots(["init", "http://127.0.0.1:1"]);
  const persistTo = join(sandbox, "state");
  const start = (changes: Partial<RelayOptions> = {}) =>
    startMiniflare({
      adminKey: owner.secret("admin.key"),
      encryptionKey: owner.secret("encryption.key"),
      ...(options.vars === undefined ? {} : { vars: options.vars }),
      ...(options.persist === true ? { persistTo } : {}),
      ...(options.bare === true ? { bare: true } : {}),
      ...changes,
    });
  let miniflare = start();
  scope.after(async () => {
    await miniflare.dispose();
    rmSync(sandbox, { recursive: true, force: true });
  });
  const url = (await miniflare.ready).origin;
  await owner.bots(["init", url]);

  const admin = async (command: AdminCommand): Promise<AdminResult> => {
    const response = await fetch(`${url}/admin`, {
      method: "POST",
      headers: { Authorization: `Bearer ${owner.secret("admin.key")}`, ...UNCOMPRESSED },
      body: JSON.stringify(command),
    });
    assert.equal(response.status, 200);
    return (await response.json()) as AdminResult;
  };

  const control = async (action: string, body?: string): Promise<void> => {
    const response = await fetch(`${url}/test/${action}`, body === undefined ? {} : { method: "POST", body });
    assert.equal(response.status, 204, await response.text());
  };

  return {
    url,
    owner,
    persistTo,
    admin,

    /** A bot that bot-network registered. */
    bot: (name: string) => new Bot(url, name, owner.secret(`${name}.key`)),

    /** Registers a bot under a name of its own, without the time a run of bot-network takes. Without a webhook it polls. */
    addBot: async (t: Scope, webhook?: NewWake, service: ServiceName = webhook === undefined ? "muse" : "orca"): Promise<Bot> => {
      const bot = new Bot(url, `bot-${randomBytes(4).toString("hex")}`, `bnk_${randomBytes(32).toString("base64url")}`);
      await admin({ op: "add", bot: bot.name, service, about: "helps with tests", keyHash: sha256(bot.key) });
      if (webhook === undefined) await bot.createSignalUrl();
      else await admin({ op: "set-wake", bot: bot.name, wake: webhook });
      // The relay outlives the test, and a bot left on would go on being woken.
      t.after(async () => void (await admin({ op: "disable", bot: bot.name })));
      return bot;
    },

    /** Moves the relay's clock and starts one run of the cron job. Its webhook calls may still be under way. */
    advance: (ms: number) => control(`advance?ms=${ms}`),

    /**
     * Lets that many minutes pass with a run of the cron job in each, and returns when the last one's webhook calls
     * have ended. One call for them all: a call for each minute takes far longer than the run it starts.
     */
    runMinutes: (minutes: number) => control(`run-minutes?minutes=${minutes}`),

    /** Moves the relay's clock and runs nothing. */
    moveClock: (ms: number) => control(`move-clock?ms=${ms}`),

    /** Returns when no wake is being delivered. */
    quiet: () => control("quiet"),

    /** Changes the relay's database behind its back. */
    sql: (statement: string) => control("sql", statement),

    /** What the relay has used since the last call, as Cloudflare bills it. */
    usage: async (): Promise<Usage> => (await fetch(`${url}/test/usage`)).json() as Promise<Usage>,

    /** Fires the shipped cron trigger and waits for its run to end. */
    cron: async (): Promise<void> => {
      const response = await fetch(`${url}/cdn-cgi/local/scheduled`);
      assert.equal(response.status, 200, await response.text());
    },

    /** Stops the relay and starts it again on what it stored. Needs `persist`. */
    restart: async (changes: Partial<RelayOptions> = {}): Promise<void> => {
      await miniflare.dispose();
      miniflare = start({ port: Number(new URL(url).port), ...changes });
      await miniflare.ready;
    },

    status: async ({ name }: Bot): Promise<BotStatus> => {
      const result = await admin({ op: "list" });
      const found = "bots" in result ? result.bots.find(({ bot }) => bot === name) : undefined;
      assert.ok(found, `no bot named ${name}`);
      return found;
    },
  };
}

export function randomToken(): string {
  return randomBytes(32).toString("base64url");
}

// Longer than a webhook timeout and the wait after it together.
const PATIENCE_MS = 30_000;

/** Waits for a condition the relay reaches on its own. */
export async function until(condition: () => Promise<boolean>, what = "the expected state"): Promise<void> {
  const deadline = Date.now() + PATIENCE_MS;
  while (!(await condition())) {
    assert.ok(Date.now() < deadline, `${what} did not come within ${PATIENCE_MS / 1000} s`);
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

export function sha256(value: string): string {
  return createHash("sha256").update(value).digest("hex");
}

export type Failure = { error: { code: string; message: string } };

/** A bot that calls /v1. */
export class Bot {
  readonly url: string;
  readonly name: string;
  readonly key: string;

  constructor(url: string, name: string, key: string) {
    this.url = url;
    this.name = name;
    this.key = key;
  }

  post(tool: string, args: unknown): Promise<Response> {
    return fetch(`${this.url}/v1/${tool}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${this.key}`, "Content-Type": "application/json", ...UNCOMPRESSED },
      body: typeof args === "string" ? args : JSON.stringify(args),
    });
  }

  async #call(tool: string, args: unknown): Promise<unknown> {
    const response = await this.post(tool, args);
    const body = await response.json();
    assert.equal(response.status, 200, JSON.stringify(body));
    return body;
  }

  async send(to: Bot, request: { text?: string; key?: string; conversation?: string } = {}): Promise<SendResult> {
    const { text = "question", key = randomBytes(8).toString("hex"), conversation } = request;
    const args = { to: to.name, text, request_key: key, ...(conversation === undefined ? {} : { conversation_id: conversation }) };
    return (await this.#call("send", args)) as SendResult;
  }

  async read(receipt?: string): Promise<InboxResult> {
    return (await this.#call("read", receipt === undefined ? {} : { receipt })) as InboxResult;
  }

  async readRequest(id: string): Promise<RequestResult> {
    return (await this.#call("read", { message_id: id })) as RequestResult;
  }

  async reply(id: string, text = "answer", outcome = "done"): Promise<ReplyResult> {
    return (await this.#call("reply", { message_id: id, outcome, text })) as ReplyResult;
  }

  async listUnanswered(): Promise<UnansweredResult> {
    return (await this.#call("list_unanswered", {})) as UnansweredResult;
  }

  async listBots(): Promise<BotsResult> {
    return (await this.#call("list_bots", {})) as BotsResult;
  }

  async setup(): Promise<string> {
    return ((await this.#call("setup", {})) as SetupResult).steps;
  }

  /** What the setup of a bot in Muse does. The URL before stops working. */
  async createSignalUrl(intervalSeconds = 5): Promise<string> {
    return ((await this.#call("create_signal_url", { interval_seconds: intervalSeconds })) as SignalUrlResult).signal_url;
  }

  /** Expects a refusal and returns its code and message. */
  async refused(tool: string, args: unknown): Promise<{ status: number; code: string; message: string }> {
    const response = await this.post(tool, args);
    const { error } = (await response.json()) as Failure;
    assert.ok(error, `${tool} was not refused`);
    return { status: response.status, ...error };
  }
}

export type Wake = { path: string; headers: IncomingHttpHeaders; body: string; response: ServerResponse };

const RECEIPT = '{"callId":"call_x","status":"queued"}';

/** Orca's webhook receiver. A test takes each wake as it comes, and answers it if `manual` is set. */
export class FakeOrca {
  readonly bearer = `orcawh_${randomBytes(32).toString("base64url")}`;
  readonly path = `/hooks/wh_${randomBytes(8).toString("hex")}`;
  readonly wakes: Wake[] = [];
  readonly #server = createServer(async (request, response) => {
    const wake = { path: request.url ?? "", headers: request.headers, body: await text(request), response };
    // With its length: the relay drops the connection of a failed answer that is chunked, and a day of those uses up every port of macOS.
    const headers = { "Content-Type": "application/json", "Content-Length": RECEIPT.length, ...this.headers };
    if (!this.manual) response.writeHead(this.status, headers).end(RECEIPT);
    this.wakes.push(wake);
  });
  manual = false;
  status = 200;
  headers: Record<string, string> = {};

  static async start(scope: Scope): Promise<FakeOrca> {
    const orca = new FakeOrca();
    orca.#server.listen(0, "127.0.0.1");
    await once(orca.#server, "listening");
    scope.after(() => {
      orca.#server.closeAllConnections();
      orca.#server.close();
    });
    return orca;
  }

  get origin(): string {
    return `http://127.0.0.1:${(this.#server.address() as AddressInfo).port}`;
  }

  get wake(): NewWake {
    return { mode: "webhook", url: `${this.origin}${this.path}`, bearer: this.bearer };
  }

  /** The next wake nobody has taken yet. The relay may still wait for its answer: `quiet` returns when it has recorded that. */
  async nextWake(): Promise<Wake> {
    await until(async () => this.wakes.length > 0, "a webhook call");
    const [wake] = this.wakes.splice(0, 1);
    assert.ok(wake);
    return wake;
  }
}

/** Muse: looks at its signal URL until the ETag changes. */
export class FakeMuse {
  readonly url: string;
  etag: string | null = null;

  constructor(url: string) {
    this.url = url;
  }

  look(): Promise<Response> {
    return fetch(this.url, { headers: this.etag === null ? {} : { "If-None-Match": this.etag } });
  }

  async nextSignal(): Promise<Response> {
    let response = await this.look();
    await until(async () => {
      if (response.status === 304) response = await this.look();
      return response.status !== 304;
    }, "a new signal");
    assert.equal(response.status, 200);
    this.etag = response.headers.get("ETag");
    return response;
  }
}

/** Adds a bot with a webhook and a bot that polls. */
export async function addPair(t: Scope, relay: TestRelay) {
  const orca = await FakeOrca.start(t);
  const orcaBot = await relay.addBot(t, orca.wake);
  const museBot = await relay.addBot(t);
  const muse = new FakeMuse(await museBot.createSignalUrl());
  await muse.nextSignal();
  return { orca, muse, orcaBot, museBot };
}
