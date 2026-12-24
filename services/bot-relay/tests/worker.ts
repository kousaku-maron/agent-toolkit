import worker, { Relay } from "../src/index.ts";
import type { Env } from "../src/relay.ts";

type TestEnv = Omit<Env, "RELAY"> & { RELAY: DurableObjectNamespace<TestRelay> };

/** The shipped relay with a clock the tests can move forward. */
export class TestRelay extends Relay {
  protected override now(): number {
    return Date.now() + (this.ctx.storage.kv.get<number>("clock-offset") ?? 0);
  }

  async advance(ms: number): Promise<void> {
    this.#moveClock(ms);
    await this.schedule();
  }

  /** What is left when the runtime has dropped an alarm that kept failing. */
  async loseAlarm(ms: number): Promise<void> {
    this.#moveClock(ms);
    await this.ctx.storage.deleteAlarm();
  }

  #moveClock(ms: number): void {
    this.ctx.storage.kv.put("clock-offset", this.now() - Date.now() + ms);
  }
}

export default {
  async fetch(request, env): Promise<Response> {
    const url = new URL(request.url);
    const relay = env.RELAY.get(env.RELAY.idFromName("relay"));
    const ms = Number(url.searchParams.get("ms"));
    if (url.pathname === "/test/advance") await relay.advance(ms);
    else if (url.pathname === "/test/lose-alarm") await relay.loseAlarm(ms);
    else return worker.fetch(request, env as unknown as Env);
    return new Response(null, { status: 204 });
  },
  scheduled: (controller, env) => worker.scheduled(controller, env as unknown as Env),
} satisfies ExportedHandler<TestEnv>;
