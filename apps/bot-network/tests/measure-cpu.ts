/**
 * Prints the CPU time one call costs, read from the local workerd process. Linux only.
 *
 *   npm run measure-cpu
 *
 * It counts everything workerd does for a call: HTTP, the Worker, the Durable Object, SQLite and the
 * wake a send sets off. So each number is an upper limit for the Worker's share and for the object's.
 * Miniflare's own proxy Worker is in it too. Passing on a response body costs it about 0.7 ms, which is
 * why the 404, which has a body, costs more than the signal's 304, which has none.
 */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { cpus, loadavg } from "node:os";
import type { Miniflare } from "miniflare";
import type { AdminCommand } from "../src/admin.ts";
import type { SignalUrlResult } from "../src/results.ts";
import { randomToken, sha256, startMiniflare } from "./harness.ts";

const ROUNDS = 7;
const CALLS = 300;
const COLD_STARTS = 7;
const TICKS_PER_SECOND = Number(execFileSync("getconf", ["CLK_TCK"], { encoding: "utf8" }));
/** The two ways to fill one answer of read up to READ_BYTES: with the most messages, and with the one text that grows the most as JSON. */
const FULL_READS = [
  { name: "5 x 10 KiB", messages: 5, text: "The quick brown fox says \"hi\".\n".repeat(400).slice(0, 10 * 1024) },
  { name: "32 KiB of quotes", messages: 1, text: "\"".repeat(32 * 1024) },
];
const READS = CALLS / 5;
const VERSION = "2026-07-28";

function workerdPid(): number {
  const children = readdirSync("/proc/self/task").flatMap((task) => readFileSync(`/proc/self/task/${task}/children`, "utf8").split(" "));
  const found = children.filter((pid) => pid !== "" && readFileSync(`/proc/${pid}/comm`, "utf8").startsWith("workerd"));
  assert.equal(found.length, 1, "expected one workerd process");
  return Number(found[0]);
}

/** User and system time of the whole process, in steps of 10 ms. */
function cpuMs(pid: number): number {
  const fields = readFileSync(`/proc/${pid}/stat`, "utf8").split(") ")[1]?.split(" ") ?? [];
  return ((Number(fields[11]) + Number(fields[12])) * 1000) / TICKS_PER_SECOND;
}

/** The same from the scheduler's nanosecond counters, for a single call. A thread that ended is missing. */
function fineCpuMs(pid: number): number {
  const threads = readdirSync(`/proc/${pid}/task`);
  return threads.reduce((sum, thread) => sum + Number(readFileSync(`/proc/${pid}/task/${thread}/schedstat`, "utf8").split(" ")[0]), 0) / 1e6;
}

type Bot = { name: string; key: string; signalUrl: string };

async function start(): Promise<{ miniflare: Miniflare; url: string; pid: number; adminKey: string }> {
  const adminKey = randomToken();
  const vars = { REQUESTS_PER_PAIR_HOUR: "1000000", REQUESTS_PER_POOL_HOUR: "1000000", WAKES_PER_BOT_HOUR: "1000000" };
  const miniflare = startMiniflare({ adminKey, encryptionKey: randomToken(), vars, bare: true });
  const url = (await miniflare.ready).origin;
  return { miniflare, url, pid: workerdPid(), adminKey };
}

async function mcp(url: string, key: string, method: string, params: Record<string, unknown>): Promise<unknown> {
  const response = await fetch(`${url}/mcp`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${key}`,
      "MCP-Protocol-Version": VERSION,
      "Mcp-Method": method,
      ...(typeof params.name === "string" ? { "Mcp-Name": params.name } : {}),
    },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: 1,
      method,
      params: { ...params, _meta: { "io.modelcontextprotocol/protocolVersion": VERSION, "io.modelcontextprotocol/clientCapabilities": {} } },
    }),
  });
  const { result } = (await response.json()) as { result?: { isError?: boolean; content: { text: string }[] } };
  assert.ok(response.status === 200 && result !== undefined && result.isError !== true);
  return method === "tools/call" ? JSON.parse(result.content[0]?.text ?? "") : result;
}

function callTool<T>(url: string, bot: Bot, name: string, args: Record<string, unknown>): Promise<T> {
  return mcp(url, bot.key, "tools/call", { name, arguments: args }) as Promise<T>;
}

function summary(values: number[]): string {
  const sorted = values.toSorted((a, b) => a - b);
  const at = (index: number) => (sorted[index] ?? NaN).toFixed(2).padStart(6);
  return `median ${at(Math.floor(sorted.length / 2))}  range ${at(0)} to ${at(sorted.length - 1)}`;
}

async function measureWarm(): Promise<void> {
  const { miniflare, url, pid, adminKey } = await start();
  const results = new Map<string, number[]>();
  const pause = () => new Promise((resolve) => setTimeout(resolve, 200));

  const measure = async (name: string, calls: number, call: (index: number) => Promise<unknown>) => {
    await pause();
    const before = cpuMs(pid);
    for (let index = 0; index < calls; index += 1) await call(index);
    // The wake of the last send runs behind its answer.
    await pause();
    results.set(name, [...(results.get(name) ?? []), (cpuMs(pid) - before) / calls]);
  };

  const admin = async (command: AdminCommand) => {
    const response = await fetch(`${url}/admin`, { method: "POST", headers: { Authorization: `Bearer ${adminKey}` }, body: JSON.stringify(command) });
    assert.equal(response.status, 200);
  };
  const addBot = async (name: string): Promise<Bot> => {
    const key = `bnk_${randomToken()}`;
    await admin({ op: "add", bot: name, service: "muse", about: "helps to measure", keyHash: sha256(key) });
    const response = await fetch(`${url}/v1/create_signal_url`, {
      method: "POST",
      headers: { Authorization: `Bearer ${key}` },
      body: JSON.stringify({ interval_seconds: 5 }),
    });
    const { signal_url: signalUrl } = (await response.json()) as SignalUrlResult;
    return { name, key, signalUrl };
  };
  const idle = await addBot("idle");
  const reader = await addBot("reader");
  const answerer = await addBot("answerer");
  const sender = await addBot("sender");
  const { signalUrl } = idle;
  const etag = (await fetch(signalUrl)).headers.get("ETag") ?? "";

  for (let round = 0; round < ROUNDS; round += 1) {
    const expectStatus = async (status: number, target: string, init: RequestInit = {}) => {
      const response = await fetch(target, init);
      await response.arrayBuffer();
      assert.equal(response.status, status);
    };
    await measure("404 (baseline)", CALLS, () => expectStatus(404, `${url}/nothing`));
    await measure("cron run, idle", CALLS, () => expectStatus(200, `${url}/cdn-cgi/local/scheduled`));
    await measure("signal, 304", CALLS, () => expectStatus(304, signalUrl, { headers: { "If-None-Match": etag } }));
    await measure("initialize", CALLS, () =>
      expectStatus(200, `${url}/mcp`, {
        method: "POST",
        headers: { Authorization: `Bearer ${idle.key}` },
        body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-11-25", capabilities: {} } }),
      }),
    );
    await measure("read, empty", CALLS, async () => {
      assert.equal((await callTool<{ messages: unknown[] }>(url, idle, "read", {})).messages.length, 0);
    });
    for (const { name, messages, text } of FULL_READS) {
      for (let index = 0; index < READS * messages; index += 1) {
        await callTool(url, sender, "send", { to: "reader", text, request_key: `large-${round}-${messages}-${index}` });
      }
      await measure(`read, ${name}`, READS, async () => {
        const read = await callTool<{ messages: { text: string }[] }>(url, reader, "read", {});
        assert.deepEqual(read.messages.map(({ text }) => text.length), Array(messages).fill(text.length));
      });
    }
    const requests: string[] = [];
    await measure("send, short", CALLS, async (index) => {
      const sent = await callTool<{ message_id: string }>(url, sender, "send", { to: "answerer", text: "Are you there?", request_key: `short-${round}-${index}` });
      requests.push(sent.message_id);
    });
    await measure("reply, short", CALLS, (index) =>
      callTool(url, answerer, "reply", { message_id: requests[index], outcome: "done", text: "Yes." }),
    );
  }
  await miniflare.dispose();

  console.log(`\nCPU ms per call, ${ROUNDS} rounds of ${CALLS} sequential calls (full reads: ${READS}), no failed call`);
  for (const [name, values] of results) console.log(`  ${name.padEnd(22)} ${summary(values)}`);
}

async function measureCold(): Promise<void> {
  const first: number[] = [];
  const next: number[] = [];
  for (let run = 0; run < COLD_STARTS; run += 1) {
    const { miniflare, url, pid } = await start();
    // The key is unknown, so this is a 401, but it loads the Worker, creates the object and its tables, and looks the key up.
    const call = async () => {
      const response = await fetch(`${url}/v1/read`, { method: "POST", headers: { Authorization: "Bearer unknown" }, body: "{}" });
      await response.arrayBuffer();
      assert.equal(response.status, 401);
    };
    const before = fineCpuMs(pid);
    await call();
    const afterFirst = fineCpuMs(pid);
    for (let index = 0; index < 10; index += 1) await call();
    first.push(afterFirst - before);
    next.push((fineCpuMs(pid) - afterFirst) / 10);
    await miniflare.dispose();
  }
  console.log(`\nCPU ms from a cold process, ${COLD_STARTS} starts`);
  console.log(`  first request      ${summary(first)}`);
  console.log(`  each of the next 10 ${summary(next).trimStart()}`);
}

console.log(`${cpus()[0]?.model}, ${cpus().length} CPUs, load ${loadavg().map((load) => load.toFixed(1)).join(" ")}, Node ${process.versions.node}`);
await measureCold();
await measureWarm();
console.log(`\nload afterwards ${loadavg().map((load) => load.toFixed(1)).join(" ")}`);
