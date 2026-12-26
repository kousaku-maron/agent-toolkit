const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

type LimitVar =
  | "LEASE_SECONDS"
  | "NUDGE_DELAY_SECONDS"
  | "MAX_NUDGES"
  | "EXPIRY_SECONDS"
  | "PURGE_SECONDS"
  | "REQUESTS_PER_CONVERSATION"
  | "REQUESTS_PER_PAIR_HOUR"
  | "REQUESTS_PER_POOL_HOUR"
  | "WAKES_PER_BOT_HOUR"
  | "TEXT_BYTES"
  | "MESSAGES_PER_READ"
  | "READ_BYTES";

export type LimitVars = { readonly [K in LimitVar]?: string | number };

export type Limits = Readonly<ReturnType<typeof readLimits>>;

export function readLimits(vars: LimitVars) {
  const read = (name: LimitVar, fallback: number): number => {
    const value = Number(vars[name] ?? fallback);
    if (!Number.isSafeInteger(value) || value < 1) throw new Error(`${name} must be a whole number of 1 or more.`);
    return value;
  };
  return {
    leaseMs: read("LEASE_SECONDS", 15 * MINUTE) * 1000,
    nudgeDelayMs: read("NUDGE_DELAY_SECONDS", 15 * MINUTE) * 1000,
    maxNudges: read("MAX_NUDGES", 3),
    expiryMs: read("EXPIRY_SECONDS", DAY) * 1000,
    purgeMs: read("PURGE_SECONDS", 7 * DAY) * 1000,
    requestsPerConversation: read("REQUESTS_PER_CONVERSATION", 5),
    requestsPerPairHour: read("REQUESTS_PER_PAIR_HOUR", 10),
    requestsPerPoolHour: read("REQUESTS_PER_POOL_HOUR", 30),
    wakesPerBotHour: read("WAKES_PER_BOT_HOUR", 30),
    textBytes: read("TEXT_BYTES", 32 * 1024),
    messagesPerRead: read("MESSAGES_PER_READ", 5),
    readBytes: read("READ_BYTES", 64 * 1024),
  };
}
