import type { PingFailure } from "./admin.ts";

/** Where `bot-network ping` can stop: the signal fails, or the bot gets it and does not call `read`. */
export type PingStop = PingFailure | "unread";
/** Where the owner looks then. */
export type PingHelp = Record<PingStop, string>;

export const PING_HELP: PingHelp = {
  refused: "The webhook's URL or key is not right. Copy the URL again where the webhook was made, and enter it with bot-network set-wake.",
  unreachable: "The webhook gave no usable answer. Check that its service is up, wait a minute, and run the command again.",
  not_started: "The webhook works, but it started nothing. Check that its automation is turned on, and run the command again.",
  unread:
    "Open the chat where its wake-ups run and see where it stopped. It may wait for your approval or do other work, or its connector may have a wrong key.",
};
