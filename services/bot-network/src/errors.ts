export const STATUS = {
  invalid_json: 400,
  invalid_arguments: 400,
  unauthorized: 401,
  not_found: 404,
  bot_not_found: 404,
  conversation_not_found: 404,
  message_not_found: 404,
  method_not_allowed: 405,
  already_replied: 409,
  bot_exists: 409,
  recipient_unavailable: 409,
  request_key_reused: 409,
  setup_unfinished: 409,
  wake_busy: 409,
  expired: 410,
  ping_ended: 410,
  body_too_large: 413,
  conversation_limit: 429,
  pair_limit: 429,
  pool_limit: 429,
  wake_limit: 429,
  internal: 500,
  not_configured: 503,
} as const;

export type ErrorCode = keyof typeof STATUS;

/** `message` tells the caller what to do next. It never repeats a value that could be a secret. */
export class RelayError extends Error {
  readonly code: ErrorCode;

  constructor(code: ErrorCode, message: string) {
    super(message);
    this.code = code;
  }
}

/** The same for a missing, an unknown and a disabled key. */
export const UNAUTHORIZED = "The key is missing or not valid. Send it as Authorization: Bearer <key>.";

export type ErrorBody = { error: { code: ErrorCode; message: string } };

export function errorBody({ code, message }: ErrorBody["error"]): ErrorBody {
  return { error: { code, message } };
}

/** What a Durable Object call returns: a thrown error loses its code on the way to the Worker. */
export type Outcome<T> = { ok: true; value: T } | { ok: false; code: ErrorCode; message: string };

export function unwrap<T>(outcome: Outcome<T>): T {
  if (!outcome.ok) throw new RelayError(outcome.code, outcome.message);
  return outcome.value;
}
