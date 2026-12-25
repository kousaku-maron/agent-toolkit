import assert from "node:assert/strict";
import { after, test } from "node:test";
import { addPair, Bot, randomToken, sha256, startMiniflare, startRelay, type Failure } from "./harness.ts";

const relay = await startRelay({ after });

test("a wrong, a disabled and a rotated key are refused alike, on every way in", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const wrong = new Bot(relay.url, "wrong", `bnk_${randomToken()}`);
  await relay.admin({ op: "disable", bot: orcaBot.name });
  const old = new Bot(relay.url, museBot.name, museBot.key);
  const next = new Bot(relay.url, museBot.name, `bnk_${randomToken()}`);
  await relay.admin({ op: "rotate-key", bot: museBot.name, keyHash: sha256(next.key) });

  const answers = new Set<string>();
  for (const { key } of [wrong, orcaBot, old]) {
    for (const [path, body] of [
      ["/v1/read", {}],
      ["/v1/read", { unknown: 1 }],
      ["/mcp", { jsonrpc: "2.0", id: 1, method: "tools/list" }],
      ["/mcp", { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "read", arguments: {} } }],
    ] as const) {
      const response = await fetch(relay.url + path, {
        method: "POST",
        headers: { Authorization: `Bearer ${key}` },
        body: JSON.stringify(body),
      });
      assert.equal(response.status, 401);
      assert.equal(response.headers.get("WWW-Authenticate"), "Bearer");
      answers.add(await response.text());
    }
  }
  assert.equal(answers.size, 1, "the answers tell the keys apart");
  assert.deepEqual((await next.read()).messages, []);
});

test("the signal answers 304 until something new comes, and then says only that", async (t) => {
  const { muse, orcaBot, museBot } = await addPair(t, relay);
  assert.equal((await muse.look()).status, 304);
  for (const tag of [`W/${muse.etag}`, `"other", ${muse.etag}`, "*"]) {
    assert.equal((await fetch(muse.url, { headers: { "If-None-Match": tag } })).status, 304, tag);
  }
  const before = muse.etag;
  await orcaBot.send(museBot);
  const changed = await muse.nextSignal();
  assert.notEqual(muse.etag, before);
  assert.deepEqual(await changed.json(), { v: muse.etag?.slice(1, -1) });
});

test("an unknown signal URL and that of a disabled bot are both 404", async (t) => {
  const bot = await relay.addBot(t);
  const signalUrl = await bot.createSignalUrl();
  assert.equal((await fetch(signalUrl)).status, 200);
  await relay.admin({ op: "disable", bot: bot.name });
  const disabled = await fetch(signalUrl);
  const unknown = await fetch(`${relay.url}/signal/${randomToken()}`);
  assert.deepEqual([disabled.status, unknown.status], [404, 404]);
  assert.equal(await disabled.text(), await unknown.text());
});

test("a body over 256 KiB is refused, with or without a Content-Length", async (t) => {
  const { orcaBot, museBot } = await addPair(t, relay);
  const large = "x".repeat(256 * 1024);
  const chunked = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < 5; i += 1) controller.enqueue(new TextEncoder().encode(large.slice(0, 64 * 1024)));
      controller.close();
    },
  });
  for (const body of [`"${large}"`, chunked]) {
    const response = await fetch(`${relay.url}/v1/send`, {
      method: "POST",
      headers: { Authorization: `Bearer ${museBot.key}` },
      body,
      duplex: "half",
    });
    assert.equal(response.status, 413);
    assert.equal(((await response.json()) as Failure).error.code, "body_too_large");
  }
  assert.equal((await museBot.refused("send", { to: orcaBot.name, text: "x".repeat(200 * 1024), request_key: "k" })).code, "invalid_arguments");
});

test("only the documented addresses exist, and nothing may be cached", async (t) => {
  const { museBot } = await addPair(t, relay);
  const headers = { Authorization: `Bearer ${museBot.key}` };
  for (const [method, path, status] of [
    ["GET", "/", 404],
    ["GET", "/v1/read", 404],
    ["POST", "/v1/unknown", 404],
    ["POST", "/v1/read/more", 404],
    ["GET", "/admin", 404],
    ["GET", "/mcp", 405],
    ["DELETE", "/mcp", 405],
    ["POST", "/v1/read", 200],
  ] as const) {
    const response = await fetch(relay.url + path, { method, headers, ...(method === "POST" ? { body: "{}" } : {}) });
    assert.equal(response.status, status, `${method} ${path}`);
    assert.equal(response.headers.get("Cache-Control"), "no-store", `${method} ${path}`);
  }
});

test("a bot key does not open /admin", async (t) => {
  const { museBot } = await addPair(t, relay);
  for (const authorization of [`Bearer ${museBot.key}`, "Bearer", "Basic x"]) {
    const response = await fetch(`${relay.url}/admin`, { method: "POST", headers: { Authorization: authorization }, body: '{"op":"list"}' });
    assert.equal(response.status, 401);
  }
});

test("/admin refuses what it cannot store safely, without repeating it", async () => {
  const add = { op: "add", bot: "x", service: "orca", about: "x", keyHash: "0".repeat(64) };
  const webhook = (url: string) => ({ op: "set-wake", bot: "x", wake: { mode: "webhook", url, bearer: "canary-bearer" } });
  for (const command of [
    webhook("http://hooks.example/canary"),
    webhook("https://user:canary@hooks.example/"),
    webhook("canary"),
    { op: "set-wake", bot: "x", wake: { mode: "polling", intervalSeconds: 5, signalHash: "canary" } },
    { ...add, bot: "relay" },
    { ...add, bot: "Canary" },
    { ...add, service: "canary" },
    { ...add, service: "toString" },
    { ...add, service: undefined },
    { op: "set-service", bot: "x", service: "canary" },
    { op: "rotate-key", bot: "x", keyHash: "bnk_canary" },
    { op: "set-about", bot: "x", about: "canary\ncanary" },
    { op: "canary" },
  ]) {
    const response = await fetch(`${relay.url}/admin`, {
      method: "POST",
      headers: { Authorization: `Bearer ${relay.owner.secret("admin.key")}` },
      body: JSON.stringify(command),
    });
    const body = await response.text();
    assert.equal(response.status, 400, body);
    assert.doesNotMatch(body, /canary/i);
  }
});

test("a relay without its secrets, or with a limit that is no number, says what to set", async () => {
  const key = randomToken();
  for (const [options, message] of [
    [{ adminKey: "", encryptionKey: key }, /ADMIN_KEY and ENCRYPTION_KEY/],
    [{ adminKey: key, encryptionKey: "short" }, /ADMIN_KEY and ENCRYPTION_KEY/],
    [{ adminKey: key, encryptionKey: key, vars: { MAX_NUDGES: "many" } }, /MAX_NUDGES must be a whole number/],
  ] as const) {
    const miniflare = startMiniflare(options);
    try {
      const response = await fetch(new URL("/v1/read", await miniflare.ready), { method: "POST" });
      const { error } = (await response.json()) as Failure;
      assert.deepEqual([response.status, error.code], [503, "not_configured"]);
      assert.match(error.message, message);
    } finally {
      await miniflare.dispose();
    }
  }
});
