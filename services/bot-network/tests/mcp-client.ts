import type { TestContext } from "node:test";
import { Client, StreamableHTTPClientTransport } from "@modelcontextprotocol/client";

/** The official MCP client. `legacy` opens with initialize, `auto` probes with server/discover. */
export async function connect(t: TestContext, url: string, key: string, mode: "legacy" | "auto"): Promise<Client> {
  const client = new Client({ name: "bot-network-test", version: "0.0.0" }, { versionNegotiation: { mode } });
  const transport = new StreamableHTTPClientTransport(new URL("/mcp", url), {
    requestInit: { headers: { Authorization: `Bearer ${key}` } },
  });
  await client.connect(transport);
  t.after(() => client.close());
  return client;
}
