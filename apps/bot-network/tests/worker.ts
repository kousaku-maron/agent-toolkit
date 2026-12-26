import worker, { Relay } from "../src/index.ts";
import type { Env } from "../src/relay.ts";

type TestEnv = Omit<Env, "RELAY"> & { RELAY: DurableObjectNamespace<TestRelay> };

/** Everything the relay leaves running behind an answer, and every row it reads or writes. */
function watch(ctx: DurableObjectState) {
  const background: Promise<unknown>[] = [];
  const cursors: SqlStorageCursor<Record<string, SqlStorageValue>>[] = [];
  const waitUntil = ctx.waitUntil.bind(ctx);
  ctx.waitUntil = (promise) => {
    background.push(promise);
    waitUntil(promise);
  };
  const { sql } = ctx.storage;
  const exec = sql.exec.bind(sql);
  sql.exec = ((query: string, ...bindings: unknown[]) => {
    const cursor = exec(query, ...bindings);
    cursors.push(cursor);
    return cursor;
  }) as typeof sql.exec;
  return { background, cursors, exec };
}

/** The shipped relay with a clock the tests can move forward and a count of what it uses. */
export class TestRelay extends Relay {
  readonly #watched: ReturnType<typeof watch>;
  #invocations: Record<string, number> = {};

  constructor(ctx: DurableObjectState, env: Env) {
    const watched = watch(ctx);
    super(ctx, env);
    this.#watched = watched;
  }

  protected override now(): number {
    return Date.now() + (this.ctx.storage.kv.get<number>("clock-offset") ?? 0);
  }

  override findBot(...args: Parameters<Relay["findBot"]>) {
    this.#count("findBot");
    return super.findBot(...args);
  }

  override signal(...args: Parameters<Relay["signal"]>) {
    this.#count("signal");
    return super.signal(...args);
  }

  override call(...args: Parameters<Relay["call"]>) {
    this.#count("call");
    return super.call(...args);
  }

  override admin(...args: Parameters<Relay["admin"]>) {
    this.#count("admin");
    return super.admin(...args);
  }

  override tick() {
    this.#count("tick");
    return super.tick();
  }

  moveClock(ms: number): void {
    this.ctx.storage.kv.put("clock-offset", this.now() - Date.now() + ms);
  }

  /** What has run out is applied before this returns. The webhook calls go on behind it. */
  advance(ms: number): void {
    this.moveClock(ms);
    this.ctx.waitUntil(this.tick());
  }

  /** One run of the cron job a minute, each after the one before and its webhook calls have ended. */
  async runMinutes(minutes: number): Promise<void> {
    for (let minute = 0; minute < minutes; minute += 1) {
      this.advance(60_000);
      await this.quiet();
    }
  }

  async quiet(): Promise<void> {
    while (this.#watched.background.length > 0) await Promise.all(this.#watched.background.splice(0));
  }

  runSql(statement: string): void {
    this.#watched.exec(statement).toArray();
  }

  async usage() {
    const cursors = this.#watched.cursors.splice(0);
    const invocations = this.#invocations;
    this.#invocations = {};
    return {
      invocations,
      rowsRead: cursors.reduce((sum, { rowsRead }) => sum + rowsRead, 0),
      rowsWritten: cursors.reduce((sum, { rowsWritten }) => sum + rowsWritten, 0),
      alarm: await this.ctx.storage.getAlarm(),
    };
  }

  #count(method: string): void {
    this.#invocations[method] = (this.#invocations[method] ?? 0) + 1;
  }
}

export default {
  async fetch(request, env): Promise<Response> {
    const url = new URL(request.url);
    const relay = env.RELAY.get(env.RELAY.idFromName("relay"));
    const ms = Number(url.searchParams.get("ms"));
    switch (url.pathname) {
      case "/test/advance":
        await relay.advance(ms);
        break;
      case "/test/run-minutes":
        await relay.runMinutes(Number(url.searchParams.get("minutes")));
        break;
      case "/test/move-clock":
        await relay.moveClock(ms);
        break;
      case "/test/quiet":
        await relay.quiet();
        break;
      case "/test/sql":
        await relay.runSql(await request.text());
        break;
      case "/test/usage":
        return Response.json(await relay.usage());
      default:
        return worker.fetch(request, env as unknown as Env);
    }
    return new Response(null, { status: 204 });
  },
  scheduled: (controller, env) => worker.scheduled(controller, env as unknown as Env),
} satisfies ExportedHandler<TestEnv>;
