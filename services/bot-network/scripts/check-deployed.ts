// Checks, from .github/workflows/deploy-bot-network.yml, that the relay at $RELAY_URL answers and refuses every kind
// of call without a key. It needs no secret. A new address can take minutes to work, so it tries for a while.
//
//   RELAY_URL=https://... node scripts/check-deployed.ts [seconds to try]
import { setTimeout as sleep } from "node:timers/promises";

const CALLS = [
  ["/mcp", { jsonrpc: "2.0", id: 1, method: "tools/list" }],
  ["/v1/list_bots", {}],
  ["/admin", { op: "list" }],
] as const;

type Answer = "refused" | "without its keys" | "open" | "no answer of the relay";

async function main(relay: string, seconds: number): Promise<void> {
  const end = Date.now() + seconds * 1000;
  for (;;) {
    const answers = await Promise.all(CALLS.map(([path, body]) => call(relay + path, body)));
    if (answers.every((answer) => answer === "refused")) {
      return print("The relay answers and refuses calls without a key.");
    }
    if (answers.every((answer) => answer === "without its keys")) {
      return print(
        '::warning::The relay answers, but it refuses every call because ADMIN_KEY and ENCRYPTION_KEY are not set. After the first deploy this is expected. Set them as "Set it up" in services/bot-network/README.md says.',
      );
    }
    if (answers.includes("open") || Date.now() >= end) {
      const seen = CALLS.map(([path], i) => `${path}: ${answers[i]}`).join(", ");
      print(`::error::The deployed relay did not pass the check without a key (${seen}). "Go back" in services/bot-network/README.md says how to undo the deploy.`);
      process.exitCode = 1;
      return;
    }
    await sleep(Math.min(5000, Math.max(0, end - Date.now())));
  }
}

async function call(url: string, body: object): Promise<Answer> {
  let response: Response;
  let answer: { error?: { code?: string; message?: string } } | null;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream" },
      body: JSON.stringify(body),
      redirect: "manual",
      signal: AbortSignal.timeout(10_000),
    });
    if (response.ok) return "open";
    answer = (await response.json()) as typeof answer;
  } catch {
    return "no answer of the relay";
  }
  if (response.status === 401 && answer?.error?.code === "unauthorized") return "refused";
  // The same code stands for a limit that is not valid, which is a broken deploy.
  if (response.status === 503 && answer?.error?.code === "not_configured" && answer.error.message?.includes("ADMIN_KEY")) return "without its keys";
  return "no answer of the relay";
}

function print(line: string): void {
  process.stdout.write(`${line}\n`);
}

await main((process.env.RELAY_URL ?? "").replace(/\/$/, ""), Number(process.argv[2] ?? 300));
