import { RelayError } from "./errors.ts";
import { checkWebhookUrl } from "./wake.ts";

/** A bot's wake as the owner sends it. The relay gets only hashes of keys and signal tokens. */
export type NewWake =
  | { mode: "webhook"; url: string; bearer: string }
  | { mode: "polling"; intervalSeconds: number; signalHash: string };

export type AdminCommand =
  | { op: "add"; bot: string; about: string; keyHash: string; wake: NewWake }
  | { op: "set-about"; bot: string; about: string }
  | { op: "rotate-key"; bot: string; keyHash: string }
  | { op: "set-wake"; bot: string; wake: NewWake }
  | { op: "enable" | "disable"; bot: string }
  | { op: "list" };

export type BotStatus = {
  bot: string;
  enabled: boolean;
  mode: NewWake["mode"];
  last_wake: { result: string; at: string } | null;
  last_accepted_at: string | null;
  unread: number;
  leased: number;
  about: string;
};
export type AdminResult = { bots: BotStatus[] } | { done: true };

const BOT_NAME = /^[a-z0-9][a-z0-9-]{0,31}$/;
const SHA256_HEX = /^[0-9a-f]{64}$/;
const MAX_INTERVAL_SECONDS = 86_400;
const MAX_BEARER_LENGTH = 4096;
const MAX_ABOUT_LENGTH = 200;

export function parseAdminCommand(input: unknown): AdminCommand {
  const command = fields(input);
  switch (command.op) {
    case "add":
      return {
        op: "add",
        bot: newBotName(command.bot),
        about: aboutLine(command.about),
        keyHash: hash(command.keyHash),
        wake: parseWake(command.wake),
      };
    case "set-about":
      return { op: "set-about", bot: botName(command.bot), about: aboutLine(command.about) };
    case "rotate-key":
      return { op: "rotate-key", bot: botName(command.bot), keyHash: hash(command.keyHash) };
    case "set-wake":
      return { op: "set-wake", bot: botName(command.bot), wake: parseWake(command.wake) };
    case "enable":
    case "disable":
      return { op: command.op, bot: botName(command.bot) };
    case "list":
      return { op: "list" };
    default:
      throw invalid("The command is not one the relay knows.");
  }
}

function parseWake(input: unknown): NewWake {
  const wake = fields(input);
  switch (wake.mode) {
    case "webhook": {
      const { url, bearer } = wake;
      if (typeof url !== "string") throw invalid("The webhook needs a URL.");
      const problem = checkWebhookUrl(url);
      if (problem !== null) throw invalid(problem);
      // Anything else could not be sent as a header value.
      if (typeof bearer !== "string" || !/^[\x21-\x7e]+$/.test(bearer) || bearer.length > MAX_BEARER_LENGTH) {
        throw invalid("The webhook needs a bearer without spaces.");
      }
      return { mode: "webhook", url, bearer };
    }
    case "polling": {
      const { intervalSeconds, signalHash } = wake;
      if (typeof intervalSeconds !== "number" || !Number.isInteger(intervalSeconds) || intervalSeconds < 1 || intervalSeconds > MAX_INTERVAL_SECONDS) {
        throw invalid(`The polling interval must be 1 to ${MAX_INTERVAL_SECONDS} seconds.`);
      }
      return { mode: "polling", intervalSeconds, signalHash: hash(signalHash) };
    }
    default:
      throw invalid("The wake mode must be webhook or polling.");
  }
}

function fields(input: unknown): Record<string, unknown> {
  if (typeof input !== "object" || input === null || Array.isArray(input)) throw invalid("The command must be a JSON object.");
  return { ...input };
}

function botName(input: unknown): string {
  if (typeof input !== "string" || !BOT_NAME.test(input)) {
    throw invalid("A bot name has 1 to 32 characters from a-z, 0-9 and -, and does not start with -.");
  }
  return input;
}

function newBotName(input: unknown): string {
  const name = botName(input);
  if (name === "relay") throw invalid("The name relay is taken: it is the sender of notices.");
  return name;
}

function aboutLine(input: unknown): string {
  const line = typeof input === "string" ? input.trim() : "";
  if (line === "" || [...line].length > MAX_ABOUT_LENGTH || /[\p{Cc}\u2028\u2029]/u.test(line)) {
    throw invalid(`A bot needs one line about what it is good at: 1 to ${MAX_ABOUT_LENGTH} characters, without line breaks.`);
  }
  return line;
}

function hash(input: unknown): string {
  if (typeof input !== "string" || !SHA256_HEX.test(input)) throw invalid("A key or signal token must be sent as its SHA-256 in hex.");
  return input;
}

function invalid(message: string): RelayError {
  return new RelayError("invalid_arguments", message);
}
