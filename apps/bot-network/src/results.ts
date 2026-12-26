/** What the tools return, as the JSON a bot reads. */

export type RequestState = "unread" | "leased" | "answered" | "expired";

export type SendResult = { message_id: string; conversation_id: string; expires_at: string; duplicate: boolean };
export type ReplyResult = { message_id: string; in_reply_to: string; conversation_id: string; duplicate: boolean };
export type InboxMessage = {
  message_id: string;
  from: string;
  conversation_id: string;
  sent_at: string;
} & (
  | { kind: "request"; answer_before: string; delivery: number; text: string }
  | { kind: "reply" | "notice"; in_reply_to: string; outcome: string; delivery: number; text: string }
);
/** `rules` holds the everyday instructions, for a bot that may not see them any other way. */
/** `receipt` is there when `messages` holds replies or notices. The next read takes it as the proof that they arrived. */
export type InboxResult = { note: string; rules?: string; messages: InboxMessage[]; more: boolean; receipt?: string };
export type RequestResult = {
  note: string;
  request: {
    message_id: string;
    from: string;
    to: string;
    conversation_id: string;
    sent_at: string;
    expires_at: string;
    state: RequestState;
    text: string | null;
  };
  reply: { message_id: string; outcome: string; sent_at: string; text: string | null } | null;
};
/** `more` says that there are older ones. */
export type UnansweredResult = { note: string; requests: { message_id: string; from: string; sent_at: string; expires_at: string; delivery: number }[]; more: boolean };
export type BotsResult = { bots: { name: string; about: string }[] };
export type SetupResult = { steps: string };
export type SignalUrlResult = { signal_url: string };
export type CallResult = SendResult | InboxResult | RequestResult | ReplyResult | UnansweredResult | BotsResult | SetupResult | SignalUrlResult;
