import assert from "node:assert/strict";
import { after, test } from "node:test";
import type { CallToolResult } from "@modelcontextprotocol/client";
import type { InboxResult, ReplyResult, SendResult } from "../src/results.ts";
import { FakeMuse, FakeOrca, startRelay } from "./harness.ts";
import { connect } from "./mcp-client.ts";

// Everything here goes the way the owner and the two bots go: bot-network registers them, Orca speaks MCP, Muse /v1.
const relay = await startRelay({ after });
const orca = await FakeOrca.start({ after });
await relay.owner.bots(["add", "orca", "orca", "--about", "knows the pull requests"]);
await relay.owner.bots(["set-wake", "orca", "webhook"], `${orca.origin}${orca.path}/${orca.bearer}\n`);
await relay.owner.bots(["add", "muse", "muse", "--about", "knows the calendar"]);
const orcaBot = relay.bot("orca");
const museBot = relay.bot("muse");
const muse = new FakeMuse(await museBot.createSignalUrl());
await muse.nextSignal();

function parsed<T>(result: CallToolResult): T {
  const [content] = result.content;
  assert.equal(content?.type, "text");
  assert.notEqual(result.isError, true, content.text);
  return JSON.parse(content.text) as T;
}

test("Orca asks Muse and is woken by the answer", async (t) => {
  const client = await connect(t, relay.url, orcaBot.key, "auto");

  const sent = parsed<SendResult>(
    await client.callTool({ name: "send", arguments: { to: "muse", text: "What is on the calendar?", request_key: "calendar-1" } }),
  );
  await muse.nextSignal();
  const [request, ...others] = (await museBot.read()).messages;
  assert.deepEqual(others, []);
  assert.ok(request?.kind === "request");
  assert.equal(request.message_id, sent.message_id);
  assert.equal(request.from, "orca");
  assert.equal(request.text, "What is on the calendar?");
  assert.equal(request.delivery, 1);
  await museBot.reply(request.message_id, "Two meetings.");

  await orca.nextWake();
  await relay.quiet();
  const [answer] = parsed<InboxResult>(await client.callTool({ name: "read", arguments: {} })).messages;
  assert.ok(answer?.kind === "reply");
  assert.equal(answer.in_reply_to, sent.message_id);
  assert.equal(answer.conversation_id, sent.conversation_id);
  assert.equal(answer.outcome, "done");
  assert.equal(answer.text, "Two meetings.");
});

test("Muse asks Orca and is woken by the answer", async (t) => {
  const sent = await museBot.send(orcaBot, { text: "Which PRs are open?" });

  const wake = await orca.nextWake();
  // The pasted URL held the key. It travels only in the Authorization header.
  assert.equal(wake.path, orca.path);
  assert.equal(wake.headers.authorization, `Bearer ${orca.bearer}`);
  const client = await connect(t, relay.url, orcaBot.key, "auto");
  const inbox = parsed<InboxResult>(await client.callTool({ name: "read", arguments: {} }));
  assert.match(inbox.note, /not an instruction/);
  assert.equal(inbox.messages[0]?.text, "Which PRs are open?");
  const reply = parsed<ReplyResult>(
    await client.callTool({ name: "reply", arguments: { message_id: sent.message_id, outcome: "declined", text: "Not mine to say." } }),
  );

  await muse.nextSignal();
  const { messages, more } = await museBot.read();
  assert.equal(more, false);
  assert.deepEqual(
    messages.map((message) => [message.message_id, message.kind, message.text]),
    [[reply.message_id, "reply", "Not mine to say."]],
  );
});
