import type { LogDetail, LogEntry } from "./admin.ts";
import { RelayError } from "./errors.ts";
import { findReply, findRequest, isoTime, stateAt } from "./ledger.ts";
import type { RequestState } from "./results.ts";
import type { ReplyOutcome } from "./tools.ts";

/** The newest requests first. */
export function listRequests(sql: SqlStorage, now: number, limit: number): { requests: LogEntry[]; more: boolean } {
  type Row = {
    id: string;
    sender: string;
    recipient: string;
    request_key: string;
    state: RequestState;
    expires_at: number;
    created_at: number;
    outcome: ReplyOutcome | null;
  };
  const rows = sql
    .exec<Row>(
      `SELECT id, sender, recipient, request_key, state, expires_at, created_at,
         (SELECT answer.outcome FROM messages AS answer WHERE answer.kind = 'reply' AND answer.in_reply_to = messages.id) AS outcome
       FROM messages WHERE kind = 'request' AND created_at <= ? ORDER BY created_at DESC, seq DESC LIMIT ?`,
      now,
      limit + 1,
    )
    .toArray();
  const requests = rows.slice(0, limit).map((row) => ({
    message_id: row.id,
    from: row.sender,
    to: row.recipient,
    request_key: row.request_key,
    sent_at: isoTime(row.created_at),
    state: stateAt(row, now),
    outcome: row.outcome,
  }));
  return { requests, more: rows.length > limit };
}

/** One request with its texts. Looking changes nothing: the request stays unread for its recipient. */
export function describeRequest(sql: SqlStorage, now: number, messageId: string): LogDetail {
  const request = findRequest(sql, messageId);
  if (request === undefined) throw new RelayError("message_not_found", "There is no request with this id. bot-network log shows the ids.");
  const reply = findReply(sql, messageId);
  const [notice] = sql
    .exec<{ created_at: number }>("SELECT created_at FROM messages WHERE kind = 'notice' AND in_reply_to = ? AND outcome = 'no_answer'", messageId)
    .toArray();
  return {
    message_id: request.id,
    from: request.sender,
    to: request.recipient,
    request_key: request.request_key,
    sent_at: isoTime(request.created_at),
    state: stateAt(request, now),
    outcome: reply?.outcome ?? null,
    conversation_id: request.conversation_id,
    expires_at: isoTime(request.expires_at),
    deliveries: request.deliveries,
    no_answer_at: notice === undefined ? null : isoTime(notice.created_at),
    text: request.text,
    reply: reply === undefined ? null : { sent_at: isoTime(reply.created_at), text: reply.text },
  };
}
