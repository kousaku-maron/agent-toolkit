import { parseAdminCommand } from "./admin.ts";
import { readCapped } from "./body.ts";
import { errorBody, RelayError, STATUS, UNAUTHORIZED, unwrap } from "./errors.ts";
import { readLimits, type Limits } from "./limits.ts";
import { planMcp } from "./mcp.ts";
import type { Env, Relay } from "./relay.ts";
import { ENCRYPTION_KEY_PATTERN, sameSecret, sha256 } from "./secrets.ts";
import { findTool } from "./tools.ts";

export { Relay } from "./relay.ts";

const MAX_BODY_BYTES = 256 * 1024;

export default {
  // Nothing here logs: a URL, a header or a body can hold a secret.
  async fetch(request, env): Promise<Response> {
    let response: Response;
    try {
      response = await route(request, env);
    } catch (error) {
      response = errorResponse(
        error instanceof RelayError ? error : new RelayError("internal", "The relay failed. Try again; use the same request_key for a send."),
      );
    }
    response.headers.set("Cache-Control", "no-store");
    return response;
  },

  /** Once a minute. A run that fails is not repeated: the next one finds the same work. */
  async scheduled(controller, env): Promise<void> {
    controller.noRetry();
    await relayOf(env).tick();
  },
} satisfies ExportedHandler<Env>;

async function route(request: Request, env: Env): Promise<Response> {
  const limits = checkConfiguration(env);
  const relay = relayOf(env);
  const { pathname } = new URL(request.url);
  const [, area, name, ...rest] = pathname.split("/");

  if (pathname === "/mcp") {
    if (request.method !== "POST") return methodNotAllowed();
    return answerMcp(request, relay, limits);
  }
  if (area === "v1" && name !== undefined && rest.length === 0 && request.method === "POST") {
    return answerTool(request, relay, limits, name);
  }
  if (area === "signal" && name !== undefined && rest.length === 0 && request.method === "GET") {
    return answerSignal(request, relay, name);
  }
  if (pathname === "/admin" && request.method === "POST") {
    return answerAdmin(request, relay, env.ADMIN_KEY ?? "");
  }
  throw notFound();
}

type RelayStub = DurableObjectStub<Relay>;

function relayOf(env: Env): RelayStub {
  return env.RELAY.get(env.RELAY.idFromName("relay"));
}

function checkConfiguration(env: Env): Limits {
  if (!env.ADMIN_KEY || !ENCRYPTION_KEY_PATTERN.test(env.ENCRYPTION_KEY ?? "")) {
    throw new RelayError("not_configured", "The owner must set the secrets ADMIN_KEY and ENCRYPTION_KEY. bot-network init prints how.");
  }
  try {
    return readLimits(env);
  } catch (error) {
    throw new RelayError("not_configured", error instanceof Error ? error.message : "A limit is not valid.");
  }
}

// The Origin header is not checked. Every request needs a bearer key that a web page does not have, and
// without CORS headers a page could not read an answer, so a rebinding attack has nothing to use.
async function answerMcp(request: Request, relay: RelayStub, limits: Limits): Promise<Response> {
  const keyHash = await sha256(bearer(request));
  const plan = planMcp(request.headers, await readBody(request), limits);
  if (plan.kind === "answer") {
    const bot = await relay.findBot(keyHash);
    if (bot === null) throw unauthorized();
    return mcpResponse(plan.answer({ bot, origin: new URL(request.url).origin }));
  }
  const outcome = await relay.call(keyHash, plan.call, new URL(request.url).origin);
  if (!outcome.ok && outcome.code === "unauthorized") throw unauthorized();
  return mcpResponse(plan.wrap(outcome));
}

function mcpResponse({ status, body }: { status: number; body: object | null }): Response {
  return body === null ? new Response(null, { status }) : Response.json(body, { status });
}

async function answerTool(request: Request, relay: RelayStub, limits: Limits, name: string): Promise<Response> {
  const tool = findTool(name);
  if (tool === undefined) throw notFound();
  const keyHash = await sha256(bearer(request));
  const body = await readBody(request);
  let call;
  try {
    call = tool.parse(parseJson(body), limits);
  } catch (error) {
    throw (await relay.findBot(keyHash)) === null ? unauthorized() : error;
  }
  return Response.json(unwrap(await relay.call(keyHash, call, new URL(request.url).origin)));
}

async function answerSignal(request: Request, relay: RelayStub, token: string): Promise<Response> {
  const version = await relay.signal(await sha256(token));
  if (version === null) throw notFound();
  const etag = `"${version}"`;
  const known = (request.headers.get("If-None-Match") ?? "").split(",").map((tag) => tag.trim().replace(/^W\//, ""));
  const headers = { ETag: etag };
  if (known.includes(etag) || known.includes("*")) return new Response(null, { status: 304, headers });
  return Response.json({ v: version }, { headers });
}

async function answerAdmin(request: Request, relay: RelayStub, adminKey: string): Promise<Response> {
  if (!(await sameSecret(bearer(request), adminKey))) throw unauthorized();
  const command = parseAdminCommand(parseJson(await readBody(request)));
  return Response.json(unwrap(await relay.admin(command)));
}

function bearer(request: Request): string {
  const key = /^Bearer +(\S+)$/i.exec(request.headers.get("Authorization") ?? "")?.[1];
  if (key === undefined) throw unauthorized();
  return key;
}

async function readBody(request: Request): Promise<string> {
  const body = await readCapped(request.body, MAX_BODY_BYTES);
  if (body === null) throw new RelayError("body_too_large", `The body is over ${MAX_BODY_BYTES} bytes. Send less.`);
  return body;
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    throw new RelayError("invalid_json", "The body is not valid JSON.");
  }
}

function errorResponse(error: RelayError): Response {
  const response = Response.json(errorBody(error), { status: STATUS[error.code] });
  if (error.code === "unauthorized") response.headers.set("WWW-Authenticate", "Bearer");
  return response;
}

function methodNotAllowed(): Response {
  const response = errorResponse(new RelayError("method_not_allowed", "Use POST. This server opens no stream and keeps no session."));
  response.headers.set("Allow", "POST");
  return response;
}

function unauthorized(): RelayError {
  return new RelayError("unauthorized", UNAUTHORIZED);
}

function notFound(): RelayError {
  return new RelayError("not_found", "There is nothing at this address.");
}
