import { errorBody, RelayError, type Outcome } from "./errors.ts";
import type { CallResult } from "./results.ts";
import type { Limits } from "./limits.ts";
import { instructionsFor, setupSteps, toolsOf, type Bot } from "./services.ts";
import { findTool, type Call } from "./tools.ts";

const MODERN_VERSION = "2026-07-28";
const LEGACY_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26"] as const;
const SUPPORTED_VERSIONS = [MODERN_VERSION, ...LEGACY_VERSIONS];

const META_VERSION = "io.modelcontextprotocol/protocolVersion";
const META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities";
const META_SERVER_INFO = "io.modelcontextprotocol/serverInfo";

const PARSE_ERROR = -32700;
const INVALID_REQUEST = -32600;
const METHOD_NOT_FOUND = -32601;
const INVALID_PARAMS = -32602;
const HEADER_MISMATCH = -32020;
const UNSUPPORTED_VERSION = -32022;

const LIST_TTL_MS = 3_600_000;
const SERVER_INFO = { name: "bot-network", version: "0.1.0" };
const CAPABILITIES = { tools: {}, prompts: {} };
const SETUP_PROMPT = {
  name: "setup",
  title: "Set up bot-network",
  description: "Set this bot up in bot-network, or finish or repair a setup.",
};

type Id = string | number;
export type McpAnswer = { status: number; body: object | null };

/** Who asks, as the key says, and the address they called. */
export type Caller = { bot: Bot; origin: string };

/** What to do with one POST: answer the caller, or run one tool call and wrap what it gives. */
export type McpPlan =
  | { kind: "answer"; answer: (caller: Caller) => McpAnswer }
  | { kind: "call"; call: Call; wrap: (outcome: Outcome<CallResult>) => McpAnswer };

/** How the two protocol eras differ once a request has passed its checks. */
type Era = {
  finish: (result: object) => object;
  unknownMethodStatus: number;
  methods: Readonly<Record<string, (caller: Caller, params: Record<string, unknown>) => object>>;
};

const MODERN: Era = {
  finish: (result) => ({ resultType: "complete", ...result, _meta: { [META_SERVER_INFO]: SERVER_INFO } }),
  unknownMethodStatus: 404,
  methods: {
    "server/discover": ({ bot }) => ({
      supportedVersions: SUPPORTED_VERSIONS,
      capabilities: CAPABILITIES,
      instructions: instructionsFor(bot),
      ...cacheable(),
    }),
    "tools/list": (caller) => ({ ...listTools(caller), ...cacheable() }),
    "prompts/list": () => ({ ...listPrompts(), ...cacheable() }),
  },
};

const LEGACY: Era = {
  finish: (result) => result,
  // Before 2026-07-28 a client takes a 404 as a lost session, so the error travels in a 200.
  unknownMethodStatus: 200,
  methods: {
    initialize: ({ bot }, { protocolVersion }) => ({
      protocolVersion: LEGACY_VERSIONS.find((version) => version === protocolVersion) ?? LEGACY_VERSIONS[0],
      capabilities: CAPABILITIES,
      serverInfo: SERVER_INFO,
      instructions: instructionsFor(bot),
    }),
    ping: () => ({}),
    "tools/list": listTools,
    "prompts/list": listPrompts,
  },
};

export function planMcp(headers: Headers, body: string, limits: Limits): McpPlan {
  let message: unknown;
  try {
    message = JSON.parse(body);
  } catch {
    return failure(400, null, PARSE_ERROR, "The body is not valid JSON.");
  }
  if (!isObject(message) || message.jsonrpc !== "2.0" || typeof message.method !== "string") {
    return failure(400, null, INVALID_REQUEST, "The body must be one JSON-RPC 2.0 request or notification. Batches are not supported.");
  }

  const { id, method } = message;
  if (id === undefined) return { kind: "answer", answer: () => ({ status: 202, body: null }) };
  if (typeof id !== "string" && !Number.isInteger(id)) {
    return failure(400, null, INVALID_REQUEST, "The id must be a string or a whole number.");
  }
  const request = { id: id as Id, method, params: isObject(message.params) ? message.params : {} };

  const meta = isObject(request.params._meta) ? request.params._meta : {};
  const modern = META_VERSION in meta || headers.get("MCP-Protocol-Version") === MODERN_VERSION;
  const problem = modern ? checkModern(headers, request, meta) : checkLegacy(headers, request);
  return problem ?? planRequest(modern ? MODERN : LEGACY, request, limits);
}

type Request = { id: Id; method: string; params: Record<string, unknown> };

function planRequest(era: Era, { id, method, params }: Request, limits: Limits): McpPlan {
  if (method === "tools/call") return planToolCall(era, id, params, limits);
  if (method === "prompts/get") {
    if (params.name !== SETUP_PROMPT.name) return failure(200, id, INVALID_PARAMS, `Unknown prompt. The only prompt is ${SETUP_PROMPT.name}.`);
    return { kind: "answer", answer: (caller) => success(era, id, getSetupPrompt(caller)) };
  }
  const run = Object.hasOwn(era.methods, method) ? era.methods[method] : undefined;
  if (run === undefined) return failure(era.unknownMethodStatus, id, METHOD_NOT_FOUND, "Method not found.");
  return { kind: "answer", answer: (caller) => success(era, id, run(caller, params)) };
}

function planToolCall(era: Era, id: Id, params: Record<string, unknown>, limits: Limits): McpPlan {
  const tool = findTool(params.name);
  if (tool === undefined) {
    return failure(200, id, INVALID_PARAMS, "Unknown tool. tools/list shows your tools.");
  }
  const wrap = (outcome: Outcome<CallResult>) =>
    success(era, id, {
      content: [{ type: "text", text: JSON.stringify(outcome.ok ? outcome.value : errorBody(outcome)) }],
      isError: !outcome.ok,
    });
  try {
    return { kind: "call", call: tool.parse(params.arguments ?? {}, limits), wrap };
  } catch (error) {
    if (!(error instanceof RelayError)) throw error;
    // A model can correct bad arguments only when it sees them as a tool result.
    const refusal = wrap({ ok: false, code: error.code, message: error.message });
    return { kind: "answer", answer: () => refusal };
  }
}

function checkModern(headers: Headers, { id, method, params }: Request, meta: Record<string, unknown>): McpPlan | null {
  const version = meta[META_VERSION];
  if (typeof version !== "string") return failure(400, id, INVALID_PARAMS, `params._meta must hold ${META_VERSION}.`);
  const mismatch =
    checkHeader("MCP-Protocol-Version", headers.get("MCP-Protocol-Version"), version) ??
    checkHeader("Mcp-Method", headers.get("Mcp-Method"), method) ??
    (method === "tools/call" || method === "prompts/get" ? checkHeader("Mcp-Name", decodeHeader(headers.get("Mcp-Name")), params.name) : null);
  if (mismatch !== null) return failure(400, id, HEADER_MISMATCH, mismatch);
  if (version !== MODERN_VERSION) return unsupportedVersion(id, version);
  if (!isObject(meta[META_CAPABILITIES])) return failure(400, id, INVALID_PARAMS, `params._meta must hold ${META_CAPABILITIES}.`);
  return null;
}

function checkLegacy(headers: Headers, { id }: Request): McpPlan | null {
  // 2025-03-26 has no such header.
  const version = headers.get("MCP-Protocol-Version");
  if (version === null || LEGACY_VERSIONS.some((known) => known === version)) return null;
  return unsupportedVersion(id, version);
}

function checkHeader(name: string, header: string | null, expected: unknown): string | null {
  if (header === null) return `Header mismatch: the ${name} header is missing or malformed.`;
  return header === expected ? null : `Header mismatch: the ${name} header does not match the body.`;
}

/** A name that is not plain ASCII travels as `=?base64?...?=`. */
function decodeHeader(value: string | null): string | null {
  const encoded = /^=\?base64\?(.*)\?=$/.exec(value ?? "")?.[1];
  if (encoded === undefined) return value;
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0)));
  } catch {
    return null;
  }
}

function listTools({ bot }: Caller) {
  return { tools: toolsOf(bot).map(({ listing }) => listing) };
}

function listPrompts() {
  return { prompts: [SETUP_PROMPT] };
}

function getSetupPrompt({ bot, origin }: Caller) {
  return { description: SETUP_PROMPT.description, messages: [{ role: "user", content: { type: "text", text: setupSteps(bot, origin) } }] };
}

function cacheable() {
  return { ttlMs: LIST_TTL_MS, cacheScope: "private" };
}

function success(era: Era, id: Id, result: object): McpAnswer {
  return { status: 200, body: { jsonrpc: "2.0", id, result: era.finish(result) } };
}

function unsupportedVersion(id: Id, requested: string): McpPlan {
  return failure(400, id, UNSUPPORTED_VERSION, "Unsupported protocol version.", { supported: SUPPORTED_VERSIONS, requested });
}

function failure(status: number, id: Id | null, code: number, message: string, data?: object): McpPlan {
  const error = data === undefined ? { code, message } : { code, message, data };
  return { kind: "answer", answer: () => ({ status, body: { jsonrpc: "2.0", ...(id === null ? {} : { id }), error } }) };
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
