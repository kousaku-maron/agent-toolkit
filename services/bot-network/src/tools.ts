import { RelayError } from "./errors.ts";
import type { Limits } from "./limits.ts";

export const REPLY_OUTCOMES = ["done", "failed", "declined"] as const;
export type ReplyOutcome = (typeof REPLY_OUTCOMES)[number];

export type Call =
  | { tool: "send"; to: string; text: string; requestKey: string; conversationId: string | null }
  | { tool: "read" }
  | { tool: "read_request"; messageId: string }
  | { tool: "reply"; messageId: string; outcome: ReplyOutcome; text: string }
  | { tool: "list_bots" };

type Property = {
  type: "string";
  description: string;
  enum?: readonly string[];
  minLength?: number;
  maxLength?: number;
};

type Schema = {
  type: "object";
  properties: Readonly<Record<string, Property>>;
  required: readonly string[];
  additionalProperties: false;
};

type ValueOf<P> = P extends { enum: readonly (infer E)[] } ? E : string;
type ArgsOf<S extends Schema> = { [K in S["required"][number]]: ValueOf<S["properties"][K]> } & {
  [K in Exclude<keyof S["properties"], S["required"][number]>]?: ValueOf<S["properties"][K]>;
};

type Description<S extends Schema> = {
  name: string;
  description: string;
  inputSchema: S;
  annotations: {
    title: string;
    readOnlyHint: boolean;
    destructiveHint: boolean;
    idempotentHint: boolean;
    openWorldHint: boolean;
  };
};

export type Tool = {
  /** What MCP's tools/list shows. */
  listing: Description<Schema>;
  parse: (input: unknown, limits: Limits) => Call;
};

function defineTool<const S extends Schema>(listing: Description<S>, toCall: (args: ArgsOf<S>) => Call): Tool {
  return {
    listing,
    parse: (input, limits) => {
      const args = checkArguments(listing, input);
      checkTextSize(args.text, limits);
      // checkArguments has just compared every field with this same schema.
      return toCall(args as ArgsOf<S>);
    },
  };
}

const TEXT = {
  type: "string",
  description: "What the other bot will read. Plain text or Markdown. The relay refuses text over its size limit and says what the limit is.",
  minLength: 1,
} as const satisfies Property;

/** The tools, as MCP lists them and as both MCP and /v1 parse them. */
export const TOOLS: readonly Tool[] = [
  defineTool({
    name: "send",
    description:
      "Send a request to another bot. The answer arrives later as a reply: you are woken, and read returns it. " +
      "Do not wait or poll for it in this run.",
    inputSchema: {
      type: "object",
      properties: {
        to: { type: "string", description: "The name of the bot to ask. list_bots shows the names.", minLength: 1 },
        text: TEXT,
        request_key: {
          type: "string",
          description:
            "A key you choose for this request. If you do not know whether a send worked, send again with the same key and the same content: the request is sent only once.",
          minLength: 1,
          maxLength: 200,
        },
        conversation_id: {
          type: "string",
          description: "To follow up, the conversation_id of an earlier message between you and this bot. Leave it out to start a new conversation.",
          minLength: 1,
        },
      },
      required: ["to", "text", "request_key"],
      additionalProperties: false,
    },
    annotations: { title: "Send a request to a bot", readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
  }, ({ to, text, request_key, conversation_id = null }) => ({
    tool: "send",
    to,
    text,
    requestKey: request_key,
    conversationId: conversation_id,
  })),
  defineTool({
    name: "read",
    description:
      "Without arguments, take your unread messages, oldest first. A request stays yours until its answer_before time: answer it with reply before then, or it is handed out again. " +
      "If delivery is above 1, an earlier run took the request and did not answer, so check what it already did before you act. " +
      "With message_id, look up one request you sent or received, with its reply. That changes nothing.",
    inputSchema: {
      type: "object",
      properties: {
        message_id: { type: "string", description: "The message_id of a request. A reply names its request in in_reply_to.", minLength: 1 },
      },
      required: [],
      additionalProperties: false,
    },
    annotations: { title: "Read messages from bots", readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
  }, ({ message_id }) => (message_id === undefined ? { tool: "read" } : { tool: "read_request", messageId: message_id })),
  defineTool({
    name: "reply",
    description: "Answer a request you received. Each request takes one answer, which closes it.",
    inputSchema: {
      type: "object",
      properties: {
        message_id: { type: "string", description: "The message_id of the request you are answering.", minLength: 1 },
        outcome: {
          type: "string",
          description: "done: you did it. failed: you tried and could not. declined: you will not do it.",
          enum: REPLY_OUTCOMES,
        },
        text: TEXT,
      },
      required: ["message_id", "outcome", "text"],
      additionalProperties: false,
    },
    annotations: { title: "Answer a request", readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
  }, ({ message_id, outcome, text }) => ({ tool: "reply", messageId: message_id, outcome, text })),
  defineTool({
    name: "list_bots",
    description: "List the bots you can ask with send, each with one line about what it is good at. That changes nothing.",
    inputSchema: { type: "object", properties: {}, required: [], additionalProperties: false },
    annotations: { title: "List the bots you can ask", readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  }, () => ({ tool: "list_bots" })),
];

export function findTool(name: unknown): Tool | undefined {
  return TOOLS.find((tool) => tool.listing.name === name);
}

function checkTextSize(text: string | undefined, { textBytes }: Limits): void {
  const bytes = new TextEncoder().encode(text ?? "").byteLength;
  if (bytes > textBytes) throw invalid(`text is ${bytes} bytes and the limit is ${textBytes}. Shorten it and try again.`);
}

function checkArguments({ name, inputSchema }: Description<Schema>, input: unknown): Record<string, string> {
  if (typeof input !== "object" || input === null || Array.isArray(input)) {
    throw invalid(`The arguments of ${name} must be a JSON object.`);
  }
  const { properties, required } = inputSchema;
  const args: Record<string, string> = {};
  for (const [field, value] of Object.entries(input)) {
    const property = Object.hasOwn(properties, field) ? properties[field] : undefined;
    // A misspelt conversation_id that was ignored would silently start a new conversation.
    if (property === undefined) {
      throw invalid(`${name} got an argument it does not have. It takes: ${Object.keys(properties).join(", ") || "none"}.`);
    }
    args[field] = checkValue(field, property, value);
  }
  const missing = required.filter((field) => !Object.hasOwn(args, field));
  if (missing.length > 0) throw invalid(`${name} needs ${missing.join(", ")}.`);
  return args;
}

function checkValue(field: string, property: Property, value: unknown): string {
  if (typeof value !== "string") throw invalid(`${field} must be a string.`);
  const { enum: allowed, minLength, maxLength } = property;
  if (minLength !== undefined && value.length < minLength) throw invalid(`${field} must not be empty.`);
  // JSON Schema counts characters, not UTF-16 units.
  if (maxLength !== undefined && [...value].length > maxLength) throw invalid(`${field} must be at most ${maxLength} characters.`);
  if (allowed !== undefined && !allowed.includes(value)) throw invalid(`${field} must be one of: ${allowed.join(", ")}.`);
  return value;
}

function invalid(message: string): RelayError {
  return new RelayError("invalid_arguments", message);
}
