import worker, { Relay } from "../src/index.ts";
import type { Env } from "../src/relay.ts";

type TestEnv = Omit<Env, "RELAY"> & { RELAY: DurableObjectNamespace<TestRelay> };

/** The shipped relay with a clock the tests can move forward. */
export class TestRelay extends Relay {
  protected override now(): number {
    return Date.now() + (this.ctx.storage.kv.get<number>("clock-offset") ?? 0);
  }

  async advance(ms: number): Promise<void> {
    this.ctx.storage.kv.put("clock-offset", this.now() - Date.now() + ms);
    await this.schedule();
  }
}

export default {
  async fetch(request, env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname !== "/test/advance") return worker.fetch(request, env as unknown as Env);
    await env.RELAY.get(env.RELAY.idFromName("relay")).advance(Number(url.searchParams.get("ms")));
    return new Response(null, { status: 204 });
  },
} satisfies ExportedHandler<TestEnv>;
