import { RelayError } from "./errors.ts";
import { isServiceName, SERVICE_NAMES, type ServiceName } from "./services.ts";
import { checkWebhookUrl, type Wake, type WakeMode } from "./wake.ts";

/** A wake that the owner registers. A bot that polls gets its signal URL itself, from create_signal_url. */
export type NewWake = Wake<"webhook">;

export type AdminCommand =
  | { op: "add"; bot: string; service: ServiceName; about: string; keyHash: string }
  | { op: "set-service"; bot: string; service: ServiceName }
  | { op: "set-about"; bot: string; about: string }
  | { op: "rotate-key"; bot: string; keyHash: string }
  | { op: "set-wake"; bot: string; wake: NewWake }
  | { op: "enable" | "disable"; bot: string }
  | { op: "list" };

export type BotStatus = {
  bot: string;
  enabled: boolean;
  service: ServiceName;
  /** Null until the bot's setup is finished. */
  mode: WakeMode | null;
  last_wake: { result: string; at: string } | null;
  last_accepted_at: string | null;
  unread: number;
  leased: number;
  about: string;
};
export type AdminResult = { bots: BotStatus[] } | { done: true };

const BOT_NAME = /^[a-z0-9][a-z0-9-]{0,31}$/;
const SHA256_HEX = /^[0-9a-f]{64}$/;
const MAX_BEARER_LENGTH = 4096;
const MAX_ABOUT_LENGTH = 200;

export function parseAdminCommand(input: unknown): AdminCommand {
  const command = fields(input);
  switch (command.op) {
    case "add":
      return {
        op: "add",
        bot: newBotName(command.bot),
        service: serviceName(command.service),
        about: aboutLine(command.about),
        keyHash: hash(command.keyHash),
      };
    case "set-service":
      return { op: "set-service", bot: botName(command.bot), service: serviceName(command.service) };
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
  const { mode, url, bearer } = fields(input);
  if (mode !== "webhook") throw invalid("The owner registers only a webhook. A bot that polls gets its signal URL in its setup.");
  if (typeof url !== "string") throw invalid("The webhook needs a URL.");
  const problem = checkWebhookUrl(url);
  if (problem !== null) throw invalid(problem);
  // Anything else could not be sent as a header value.
  if (typeof bearer !== "string" || !/^[\x21-\x7e]+$/.test(bearer) || bearer.length > MAX_BEARER_LENGTH) {
    throw invalid("The webhook needs a bearer without spaces.");
  }
  return { mode: "webhook", url, bearer };
}

function serviceName(input: unknown): ServiceName {
  if (!isServiceName(input)) throw invalid(`The service must be one of: ${SERVICE_NAMES.join(", ")}.`);
  return input;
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
  if (typeof input !== "string" || !SHA256_HEX.test(input)) throw invalid("A key must be sent as its SHA-256 in hex.");
  return input;
}

function invalid(message: string): RelayError {
  return new RelayError("invalid_arguments", message);
}
