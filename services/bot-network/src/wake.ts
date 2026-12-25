import { readCapped } from "./body.ts";

/** How often a polling bot looks, unless it cannot. A bot uses up 1,440 calls a day of the free plan's 100,000 this way. */
export const POLLING_INTERVAL_SECONDS = 60;

const TIMEOUT_MS = 10_000;
const MAX_RETRY_AFTER_MS = 3_600_000;
const MINUTE_MS = 60_000;
// The cron trigger looks once a minute, so a shorter wait gains nothing. Together they end before the message's next nudge.
const RETRY_DELAYS_MS = [1 * MINUTE_MS, 2 * MINUTE_MS, 3 * MINUTE_MS, 5 * MINUTE_MS];
export const MAX_ATTEMPTS = RETRY_DELAYS_MS.length + 1;
const MAX_RECEIPT_BYTES = 1024;
// What Orca answers with 200 when it takes the call but starts no run.
const NO_RUN_STATUSES = ["ignored", "duplicate", "paused"];

type WakeSettings = {
  webhook: { url: string; bearer: string };
  polling: { intervalSeconds: number };
};
export type WakeMode = keyof WakeSettings;

/** How a bot learns that it has something to read. The wake never says what, from whom or how much. */
export type Wake<M extends WakeMode = WakeMode> = { [K in M]: { mode: K } & WakeSettings[K] }[M];

export type WakeResult =
  | { kind: "accepted"; note?: string }
  | { kind: "retry"; reason: string; afterMs?: number }
  | { kind: "broken"; reason: string };

export type Attempt = {
  /** Stays the same across the retries of one wake, so the receiver can drop repeats. */
  wakeId: string;
  now: number;
  changeSignal: () => void;
};

const DELIVER: { [M in WakeMode]: (wake: Wake<M>, attempt: Attempt) => Promise<WakeResult> } = {
  webhook: callWebhook,
  polling: async (_wake, { changeSignal }) => {
    changeSignal();
    return { kind: "accepted" };
  },
};

export function deliver<M extends WakeMode>(wake: Wake<M>, attempt: Attempt): Promise<WakeResult> {
  return DELIVER[wake.mode](wake, attempt);
}

// `reason` is shown to the owner, so it never holds the URL or anything the receiver sent.
async function callWebhook({ url, bearer }: Wake<"webhook">, { wakeId, now }: Attempt): Promise<WakeResult> {
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { Authorization: `Bearer ${bearer}`, "Content-Type": "application/json" },
      body: JSON.stringify({ event: "bot_network.new_messages", wake_id: wakeId }),
      // A followed redirect would carry the bearer to another address.
      redirect: "manual",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "TimeoutError";
    return { kind: "retry", reason: timedOut ? "timeout" : "network error" };
  }
  if (response.ok) return { kind: "accepted", ...(await noRunNote(response)) };
  await response.body?.cancel();
  const reason = `HTTP ${response.status}`;
  if (response.status === 408 || response.status === 429 || response.status >= 500) {
    return { kind: "retry", reason, ...retryAfter(response.headers.get("Retry-After"), now) };
  }
  return { kind: "broken", reason };
}

/** The note is one of the known words, so nothing else the receiver sent reaches the owner's screen. */
async function noRunNote(response: Response): Promise<{ note?: string }> {
  try {
    const receipt = JSON.parse((await readCapped(response.body, MAX_RECEIPT_BYTES)) ?? "null");
    const note = NO_RUN_STATUSES.find((status) => status === receipt?.status);
    return note === undefined ? {} : { note };
  } catch {
    return {};
  }
}

function retryAfter(header: string | null, now: number): { afterMs?: number } {
  if (header === null) return {};
  const ms = /^\d+$/.test(header) ? Number(header) * 1000 : Date.parse(header) - now;
  return Number.isNaN(ms) ? {} : { afterMs: Math.min(Math.max(ms, 0), MAX_RETRY_AFTER_MS) };
}

/** How long to wait after the given attempt, or null when it was the last. */
export function retryDelay(attempt: number): number | null {
  return RETRY_DELAYS_MS[attempt - 1] ?? null;
}

/** Rejects what the relay could not call safely. The message never repeats the URL. */
export function checkWebhookUrl(text: string): string | null {
  if (!URL.canParse(text)) return "The webhook URL is not a valid URL.";
  const url = new URL(text);
  const local = url.hostname === "127.0.0.1" || url.hostname === "localhost";
  if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) return "The webhook URL must start with https://.";
  if (url.username !== "" || url.password !== "") return "The webhook URL must not hold a user name or a password.";
  return null;
}
