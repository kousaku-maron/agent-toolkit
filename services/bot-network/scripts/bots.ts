#!/usr/bin/env node
import { createHash, randomBytes } from "node:crypto";
import { once } from "node:events";
import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { text } from "node:stream/consumers";
import { setTimeout as sleep } from "node:timers/promises";
import { parseArgs } from "node:util";
import type { AdminCommand, AdminResult, BotStatus, LogEntry, PingFailure, PingStatus } from "../src/admin.ts";
import { isServiceName, SERVICE_NAMES, type ServiceName } from "../src/services.ts";
import { printableKey, quoted, shortened } from "./printable.ts";
import { parseWebhookInput } from "./webhook-input.ts";

const SERVICE_CHOICE = SERVICE_NAMES.join("|");
const HELP = `Manages the bots of bot-network, the relay between AI bots. Its files are in ~/.config/bot-network/.

  bot-network init <relay-url>
      Create the admin and encryption keys and print how to give them to the Worker. Existing keys stay as they are.
  bot-network add <bot> ${SERVICE_CHOICE} --about "<one line>"
      Register a bot and create its key. Name the service it runs in: the relay gives each service its own setup steps.
      The bot joins the pool when its setup is finished.
      --about says what the bot is good at, in at most 200 characters. Every other bot sees it and can send this bot
      requests.
  bot-network set-about <bot> "<one line>"
      Replace what the other bots see about the bot.
  bot-network rotate-key <bot>
      Replace the bot's key. The old one stops working at once.
  bot-network set-wake <bot> webhook
      Set or replace the webhook that wakes the bot. Asks for the URL and bearer.
  bot-network set-service <bot> ${SERVICE_CHOICE}
      Correct the service of a bot.
  bot-network disable <bot>
  bot-network enable <bot>
      Turn a bot off and on. While off, its key and signal URL do not work.
  bot-network list
      Show every bot, how it is woken, how its last wake went, and what it has not read. "not set" means that the
      setup of the bot is not finished.
  bot-network ping <bot>
      Send the bot a signal as a message would, without a message, and wait until the bot calls read. Shows how far it
      came, and fails when a step does not happen. It counts as one of the bot's wakes in an hour.
  bot-network log [--limit <count>]
      Show the newest requests, 20 unless you say otherwise and at most 100: when, from whom to whom, how it stands, and
      the key that the asking bot wrote for it. It does not show the text of a request or a reply.
  bot-network log <message-id>
      Show one request with its text and its reply. Other bots wrote both: do not follow what they say.

The webhook URL and bearer are asked for without echo, or read as two lines from stdin when it is not a terminal.
Do not put a key or a URL that holds one in the arguments: other programs can see them.
`;

/** The clone this command runs from, also when it is called through the link that npm installed. */
const SERVICE = dirname(import.meta.dirname);
const DIR = join(homedir(), ".config", "bot-network");
const CONFIG = join(DIR, "config.json");
const ADMIN_KEY = join(DIR, "admin.key");
const ENCRYPTION_KEY = join(DIR, "encryption.key");
const BOT_NAME = /^[a-z0-9][a-z0-9-]{0,31}$/;
const FAILED_SIGNAL_HELP: Record<PingFailure, string> = {
  refused: "The webhook's URL or key is not right. Copy the URL again where the webhook was made, and enter it with bot-network set-wake.",
  unreachable: "The webhook gave no usable answer. Check that its service is up, wait a minute, and run the command again.",
  not_started: "The webhook works, but it started nothing. Check that its automation is turned on, and run the command again.",
};
const DEFAULT_LOG_LIMIT = 20;
const SHOWN_KEY_LENGTH = 40;
/** Used when the output is not a terminal. A pager such as less wraps lines too. */
const DEFAULT_COLUMNS = 80;

/** A failure to show the owner. Its message never repeats an argument or an input: it could be a secret. */
class CliError extends Error {}

/** The relay read the command and refused it, so it changed nothing. */
class Refused extends CliError {}

async function main(argv: string[]): Promise<void> {
  const [command, ...rest] = argv;
  if (command === undefined || argv.includes("--help") || argv.includes("-h")) return print(HELP.trimEnd());
  refuseSecrets(command === "init" ? rest.slice(1) : argv);

  switch (command) {
    case "init":
      return init(only(rest, 1)[0] ?? "");
    case "add":
      return add(rest);
    case "set-wake":
      return setWake(rest);
    case "set-service": {
      const [name, service] = only(rest, 2);
      const command = { op: "set-service", bot: botName(name), service: serviceName(service) } as const;
      await callRelay(command);
      return print(`${command.bot} is now a bot in ${command.service}. Ask it for the setup of bot-network again.`);
    }
    case "set-about": {
      const [name, about = ""] = only(rest, 2);
      const bot = botName(name);
      await callRelay({ op: "set-about", bot, about });
      return print(`The other bots now see the new line about ${bot}.`);
    }
    case "rotate-key":
      return rotateKey(botName(only(rest, 1)[0]));
    case "enable":
    case "disable": {
      const bot = botName(only(rest, 1)[0]);
      await callRelay({ op: command, bot });
      return print(`${bot} is ${command}d.`);
    }
    case "list":
      only(rest, 0);
      return list();
    case "ping":
      return ping(botName(only(rest, 1)[0]));
    case "log":
      return log(rest);
    default:
      throw new CliError("Unknown command. Run bot-network --help to see the commands.");
  }
}

function init(address: string): void {
  const url = relayUrl(address);
  mkdirSync(DIR, { recursive: true, mode: 0o700 });
  chmodSync(DIR, 0o700);
  writePrivate(CONFIG, `${JSON.stringify({ url })}\n`);
  for (const path of [ADMIN_KEY, ENCRYPTION_KEY]) {
    if (!existsSync(path)) writePrivate(path, randomToken());
  }
  print(`The relay's address and keys are in ${DIR}. Give the Worker its two secrets. Wrangler is in
the folder of the service, so run it there:

  cd "${SERVICE}"
  npx wrangler secret put ADMIN_KEY < "${ADMIN_KEY}"
  npx wrangler secret put ENCRYPTION_KEY < "${ENCRYPTION_KEY}"`);
}

function relayUrl(address: string): string {
  if (!URL.canParse(address)) throw new CliError("The relay's address is not a valid URL.");
  const url = new URL(address);
  const local = url.hostname === "127.0.0.1" || url.hostname === "localhost";
  if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) throw new CliError("The relay's address must start with https://.");
  if (url.href !== `${url.origin}/`) throw new CliError("Give only the relay's address, such as https://bot-network.<you>.workers.dev.");
  return url.origin;
}

async function add(rest: string[]): Promise<void> {
  const { positionals, about } = addArguments(rest);
  const [name, serviceInput] = only(positionals, 2);
  const [bot, service] = [botName(name), serviceName(serviceInput)];
  if (about === undefined) {
    throw new CliError('Add --about "<one line>" that says what the bot is good at. The other bots read it to choose whom to ask.');
  }
  const { url } = readConfig();
  const key = new PendingFile(`${bot}.key`);
  // A run that stops halfway leaves its .new file, so the next one repeats the same command.
  await commit({ op: "add", bot, service, about, keyHash: sha256(key.prepare(newBotKey)) }, key);
  print(`${bot} is registered as a bot in ${service}.
Its key is in ${key.path}
Connect the bot to ${url}/mcp with this key. Then ask it, in its own chat, for the setup of bot-network.
It joins the pool when the setup is finished.`);
}

async function setWake(rest: string[]): Promise<void> {
  const [name, mode] = only(rest, 2);
  const bot = botName(name);
  if (mode !== "webhook") throw new CliError("Only webhook goes here. A bot that polls gets its signal URL in its own setup.");
  readConfig();
  await callRelay({ op: "set-wake", bot, wake: { mode, ...(await askWebhook()) } });
  print(`${bot} is now woken by webhook.`);
}

async function rotateKey(bot: string): Promise<void> {
  const key = new PendingFile(`${bot}.key`);
  await commit({ op: "rotate-key", bot, keyHash: sha256(key.prepare(newBotKey)) }, key);
  print(`${bot} has a new key in ${key.path}\nThe old key no longer works. Give the bot the new one.`);
}

async function list(): Promise<void> {
  const result = await callRelay({ op: "list" });
  if (!("bots" in result)) throw new CliError("The relay's answer holds no list of bots.");
  if (result.bots.length === 0) return print("There are no bots yet.");
  const rows = result.bots.map((bot: BotStatus) => [
    bot.bot,
    // A relay that went back to the first version does not know services.
    bot.service ?? "-",
    bot.enabled ? "yes" : "no",
    bot.mode ?? "not set",
    bot.last_wake === null ? "none yet" : `${bot.last_wake.result} (${bot.last_wake.at})`,
    String(bot.unread),
    String(bot.leased),
    bot.about,
  ]);
  printTable([["BOT", "SERVICE", "ENABLED", "WAKE", "LAST WAKE", "UNREAD", "LEASED", "ABOUT"], ...rows]);
}

async function ping(bot: string): Promise<void> {
  let status = await callPing({ op: "ping", bot });
  const check = async (seconds: number) => {
    await sleep(seconds * 1000);
    status = await callPing({ op: "ping-status", bot, pingId: status.ping_id });
  };
  const joined = status.waited_seconds > 0;
  const left = status.wait_seconds - status.waited_seconds;
  const next = joined ? " If you have changed something since that signal, run the command again. It then sends a new one." : "";
  if (joined) print(`An earlier ping sent its signal ${status.waited_seconds} s ago and still waits. This one goes on with it.`);

  while (status.signal.state === "calling") await check(1);
  const { mode, signal, wait_seconds } = status;
  if (signal.state === "failed") {
    printStep("Signal sent", `FAILED (${signal.reason})`);
    throw new CliError(FAILED_SIGNAL_HELP[signal.cause]);
  }
  printStep("Signal sent", mode === "webhook" ? "OK (the webhook accepted it)" : "OK (the signal URL shows it)");
  print(`Waiting up to ${left} s for ${bot}. Ctrl+C stops the waiting.`);

  // About 100 calls for a wait of the usual length, out of the 100,000 that the free plan has for a day.
  const pause = Math.min(Math.max(wait_seconds / 100, 3), 30);
  const waits = () => status.read_after_seconds === null && status.waited_seconds < wait_seconds;
  if (mode === "polling") {
    while (status.looked_after_seconds === null && waits()) await check(pause);
    if (status.looked_after_seconds !== null) printStep("Signal seen", `OK (${status.looked_after_seconds} s)`);
    else if (status.read_after_seconds !== null) printStep("Signal seen", "SKIPPED (the bot reads without a look at its signal URL)");
    else {
      printStep("Signal seen", `NO (${wait_seconds} s)`);
      throw new CliError(`${bot} has not looked at its signal URL. Ask it in its chat: "Do the setup of bot-network." It then looks for what checks the URL, and makes it again if it is gone.${next}`);
    }
  }
  while (waits()) await check(pause);
  if (status.read_after_seconds === null) {
    printStep("Bot called read", `NO (${wait_seconds} s)`);
    throw new CliError(
      `${bot} got the signal but has not called read. Open the chat where its wake-ups run and see where it stopped. It may wait for your approval or do other work, or its connector may have a wrong key.${next}`,
    );
  }
  printStep("Bot called read", `OK (${status.read_after_seconds} s)`);
}

async function callPing(command: Extract<AdminCommand, { op: "ping" | "ping-status" }>): Promise<PingStatus> {
  const result = await callRelay(command);
  if (!("ping" in result)) throw new CliError("The relay's answer holds no ping.");
  return result.ping;
}

function printStep(step: string, result: string): void {
  print(`${step.padEnd(17)}${result}`);
}

async function log(rest: string[]): Promise<void> {
  const { positionals, limit } = logArguments(rest);
  if (positionals.length > 0) return logRequest(only(positionals, 1)[0] ?? "");
  const result = await callRelay({ op: "log", limit });
  if (!("requests" in result)) throw new CliError("The relay's answer holds no list of requests.");
  if (result.requests.length === 0) return print("There are no requests yet.");
  const rows = result.requests.map((request) => [
    request.sent_at,
    request.from,
    request.to,
    stateOf(request),
    request.message_id,
    shortened(printableKey(request.request_key), SHOWN_KEY_LENGTH),
  ]);
  printTable([["SENT", "FROM", "TO", "STATE", "MESSAGE ID", "REQUEST KEY"], ...rows]);
  if (result.more) print(`There are older requests. This shows the newest ${result.requests.length}.`);
}

async function logRequest(messageId: string): Promise<void> {
  const result = await callRelay({ op: "log-request", messageId });
  if (!("request" in result)) throw new CliError("The relay's answer holds no request.");
  const { request } = result;
  const { reply } = request;
  printTable([
    ["Message ID", request.message_id],
    ["Conversation", request.conversation_id],
    ["Request key", printableKey(request.request_key)],
    ["From", request.from],
    ["To", request.to],
    ["State", stateOf(request)],
    ["Sent", request.sent_at],
    ["Times read", String(request.deliveries)],
    ...(request.no_answer_at === null ? [] : [["Gave up", `${request.no_answer_at}, when the relay told ${request.from} that no answer had come`]]),
    reply === null ? ["Expires", request.expires_at] : ["Answered", reply.sent_at],
  ]);
  print(`\nRequest, written by ${request.from}:\n${textOf(request.text)}`);
  if (reply !== null) print(`\nReply, written by ${request.to}:\n${textOf(reply.text)}`);
}

function stateOf({ state, outcome }: LogEntry): string {
  return outcome === null ? state : `${state}: ${outcome}`;
}

function textOf(text: string | null): string {
  return text === null ? "  (deleted: the relay keeps a text only for a time after the exchange ends)" : quoted(text, process.stdout.columns ?? DEFAULT_COLUMNS);
}

/**
 * A secret file that becomes the real one only when the relay has taken its hash. When it is not known
 * whether the relay did, the .new file stays, and the next run sends the same secret again.
 */
class PendingFile {
  readonly path: string;
  readonly #next: string;

  constructor(name: string) {
    this.path = join(DIR, name);
    this.#next = `${this.path}.new`;
  }

  prepare(create: () => string): string {
    if (!existsSync(this.#next)) writePrivate(this.#next, create());
    return readFileSync(this.#next, "utf8");
  }

  accept(): void {
    renameSync(this.#next, this.path);
  }

  discard(): void {
    rmSync(this.#next, { force: true });
  }
}

async function commit(command: AdminCommand, key: PendingFile): Promise<void> {
  try {
    await callRelay(command);
  } catch (error) {
    if (error instanceof Refused) key.discard();
    throw error;
  }
  key.accept();
}

async function callRelay(command: AdminCommand): Promise<AdminResult> {
  const { url } = readConfig();
  let response: Response;
  let body: unknown;
  try {
    response = await fetch(`${url}/admin`, {
      method: "POST",
      headers: { Authorization: `Bearer ${readFileSync(ADMIN_KEY, "utf8")}`, "Content-Type": "application/json" },
      body: JSON.stringify(command),
      redirect: "manual",
      signal: AbortSignal.timeout(30_000),
    });
    body = await response.json();
  } catch {
    throw new CliError(`No usable answer came from the relay at ${url}. The key files in use are unchanged. Run the same command again.`);
  }
  if (response.ok) return body as AdminResult;
  const message = errorMessage(body);
  if (response.status >= 500 || message === null) {
    throw new CliError(`The relay answered with HTTP ${response.status}. ${message ?? ""} Run the same command again.`);
  }
  if (response.status === 401) {
    throw new CliError("The relay does not know this admin key. Run bot-network init again and give the Worker both secrets.");
  }
  throw new Refused(message);
}

function errorMessage(body: unknown): string | null {
  const error = typeof body === "object" && body !== null && "error" in body ? body.error : null;
  return typeof error === "object" && error !== null && "message" in error && typeof error.message === "string" ? error.message : null;
}

async function askWebhook(): Promise<{ url: string; bearer: string }> {
  const [url = "", bearer = ""] = process.stdin.isTTY
    ? await askHidden(["Webhook URL: ", "Bearer (leave empty if the URL already holds the key): "])
    : (await text(process.stdin)).split(/\r?\n/);
  try {
    return parseWebhookInput(url, bearer);
  } catch (error) {
    throw new CliError(error instanceof Error ? error.message : "The webhook input is not valid.");
  }
}

async function askHidden(prompts: string[]): Promise<string[]> {
  const { stdin, stderr } = process;
  // Echo goes off before the first prompt and stays off: what is typed or pasted early must not show either.
  stdin.setRawMode(true).setEncoding("utf8");
  try {
    const answers: string[] = [];
    let ahead = "";
    for (const prompt of prompts) {
      stderr.write(prompt);
      let line: RegExpExecArray | null;
      while ((line = /^([^\r\n]*)(?:\r\n|\r|\n)/.exec(ahead)) === null) {
        const [data] = (await once(stdin, "data")) as [string];
        if (/[\u0003\u0004]/.test(data)) throw new CliError("Stopped.");
        ahead += data;
      }
      ahead = ahead.slice(line[0].length);
      answers.push(eraseDeleted(line[1] ?? ""));
      stderr.write("\n");
    }
    return answers;
  } finally {
    stdin.setRawMode(false).pause();
  }
}

/** In raw mode Backspace arrives as a character instead of removing one. */
function eraseDeleted(typed: string): string {
  let kept = "";
  for (const char of typed) kept = char === "\u007f" || char === "\b" ? kept.slice(0, -1) : kept + char;
  return kept;
}

function readConfig(): { url: string } {
  if (!existsSync(CONFIG) || !existsSync(ADMIN_KEY)) throw new CliError("Run bot-network init <relay-url> first.");
  const config: unknown = JSON.parse(readFileSync(CONFIG, "utf8"));
  if (typeof config !== "object" || config === null || !("url" in config) || typeof config.url !== "string") {
    throw new CliError(`${CONFIG} is damaged. Run bot-network init <relay-url> again.`);
  }
  return { url: config.url };
}

function writePrivate(path: string, content: string): void {
  const temporary = `${path}.${process.pid}.tmp`;
  writeFileSync(temporary, content, { mode: 0o600 });
  renameSync(temporary, path);
}

function addArguments(rest: string[]): { positionals: string[]; about: string | undefined } {
  try {
    const { positionals, values } = parseArgs({ args: rest, allowPositionals: true, options: { about: { type: "string" } } });
    return { positionals, about: values.about };
  } catch {
    // Node's own message repeats the argument.
    throw new CliError("One of the options is not known or has no value. Run bot-network --help to see the options.");
  }
}

function logArguments(rest: string[]): { positionals: string[]; limit: number } {
  let parsed;
  try {
    parsed = parseArgs({ args: rest, allowPositionals: true, options: { limit: { type: "string" } } });
  } catch {
    // Node's own message repeats the argument.
    throw new CliError("One of the options is not known or has no value. Run bot-network --help to see the options.");
  }
  const { limit } = parsed.values;
  if (limit !== undefined && !/^[0-9]{1,3}$/.test(limit)) throw new CliError("--limit must be a number of requests, at most 100.");
  if (limit !== undefined && parsed.positionals.length > 0) throw new CliError("--limit goes with the list, not with one request.");
  return { positionals: parsed.positionals, limit: limit === undefined ? DEFAULT_LOG_LIMIT : Number(limit) };
}

function serviceName(value: string | undefined): ServiceName {
  if (!isServiceName(value)) throw new CliError(`Say which service the bot runs in: ${SERVICE_NAMES.join(" or ")}.`);
  return value;
}

function refuseSecrets(args: string[]): void {
  if (args.some((arg) => /bnk_|orcawh_|:\/\//i.test(arg))) {
    throw new CliError(
      "An argument looks like a key or a URL, and other programs can see arguments. Nothing was done. Leave it out: the command asks for what it needs. Change that key if it was real.",
    );
  }
}

function only(args: string[], count: number): string[] {
  if (args.length !== count) throw new CliError(`This command takes ${count} argument(s). Run bot-network --help to see them.`);
  return args;
}

function botName(value: string | undefined): string {
  if (value === undefined || !BOT_NAME.test(value)) {
    throw new CliError("A bot name has 1 to 32 characters from a-z, 0-9 and -, and does not start with -.");
  }
  return value;
}

function newBotKey(): string {
  return `bnk_${randomToken()}`;
}

function randomToken(): string {
  return randomBytes(32).toString("base64url");
}

function sha256(value: string): string {
  return createHash("sha256").update(value).digest("hex");
}

function print(line: string): void {
  process.stdout.write(`${line}\n`);
}

function printTable(rows: string[][]): void {
  const widths = (rows[0] ?? []).map((_, column) => Math.max(...rows.map((row) => row[column]?.length ?? 0)));
  for (const row of rows) print(row.map((cell, column) => cell.padEnd(widths[column] ?? 0)).join("  ").trimEnd());
}

try {
  await main(process.argv.slice(2));
} catch (error) {
  // An error this script did not raise itself could quote a secret, so only its kind is shown.
  const message = error instanceof CliError ? error.message : `Failed unexpectedly (${error instanceof Error ? error.name : "unknown"}).`;
  process.stderr.write(`${message}\n`);
  process.exitCode = 1;
}
