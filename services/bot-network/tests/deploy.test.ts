import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { text } from "node:stream/consumers";
import { after, test } from "node:test";
import { ROOT, type Scope, startMiniflare, startRelay } from "./harness.ts";

const relay = await startRelay({ after }, { bare: true });
const relayWithoutKeys = startMiniflare({ adminKey: "", encryptionKey: "", bare: true });
after(() => relayWithoutKeys.dispose());

const TOKEN = "canary-token";
const ACCOUNT = "canary-account";
const HOST = "bot-network.canary-owner.workers.dev";
const SECRETS = { CLOUDFLARE_API_TOKEN: TOKEN, CLOUDFLARE_ACCOUNT_ID: ACCOUNT };

async function run(script: string, env: Record<string, string>, args: string[] = []) {
  const child = spawn(process.execPath, [script, ...args], { env: { PATH: process.env.PATH, HOME: process.env.HOME, TMPDIR: tmpdir(), ...env } });
  const [stdout, stderr, [code]] = await Promise.all([text(child.stdout), text(child.stderr), once(child, "close")]);
  return { code, log: stdout + stderr };
}

/** A checkout of main as the workflow has it, with a wrangler that records its call and prints what must stay hidden. */
function checkout(t: Scope) {
  const sandbox = mkdtempSync(join(tmpdir(), "bot-network-deploy-test-"));
  t.after(() => rmSync(sandbox, { recursive: true, force: true }));
  const [origin, clone] = [join(sandbox, "origin"), join(sandbox, "clone")];
  const git = (cwd: string, ...args: string[]) => {
    const identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"];
    const { status, stderr } = spawnSync("git", [...identity, ...args], { cwd, encoding: "utf8" });
    assert.equal(status, 0, stderr);
  };
  const push = (path: string, content: string) => {
    mkdirSync(dirname(join(origin, path)), { recursive: true });
    writeFileSync(join(origin, path), content);
    git(origin, "add", "-A");
    git(origin, "commit", "-qm", "change");
  };
  mkdirSync(origin);
  git(origin, "init", "-q", "-b", "main");
  cpSync(join(ROOT, "scripts"), join(origin, "services/bot-network/scripts"), { recursive: true });
  push("services/bot-network/src/index.ts", "// 1\n");
  git(sandbox, "clone", "-q", "--depth=1", `file://${origin}`, clone);

  const service = join(clone, "services/bot-network");
  const [wrangler, calls, output] = [join(service, "node_modules/.bin/wrangler"), join(sandbox, "calls"), join(sandbox, "output")];
  mkdirSync(dirname(wrangler), { recursive: true });
  writeFileSync(
    wrangler,
    `#!/bin/sh
echo "$* token=$CLOUDFLARE_API_TOKEN account=$CLOUDFLARE_ACCOUNT_ID" >> "${calls}"
echo "Deployed to https://${HOST} with $CLOUDFLARE_API_TOKEN"
echo "https://dash.cloudflare.com/$CLOUDFLARE_ACCOUNT_ID/workers" >&2
[ ! -f "${sandbox}/broken" ] || { echo "The token belongs to the account canary-person@example.com"; exit 1; }
printf '%s\\n' '{"type":"wrangler-session"}' '{"type":"deploy","targets":["schedule: * * * * *","https://${HOST}"]}' > "$WRANGLER_OUTPUT_FILE_PATH"
`,
  );
  chmodSync(wrangler, 0o755);
  const read = (path: string) => (existsSync(path) ? readFileSync(path, "utf8") : "");
  return {
    push,
    breakWrangler: () => writeFileSync(join(sandbox, "broken"), ""),
    loseOrigin: () => rmSync(origin, { recursive: true }),
    deploy: async (secrets: Record<string, string> = SECRETS) => {
      const result = await run(join(service, "scripts/deploy.ts"), { ...secrets, GITHUB_OUTPUT: output });
      return { ...result, calls: read(calls), output: read(output) };
    },
  };
}

/** GitHub takes an add-mask line out of the log. */
const shown = (log: string) => log.replaceAll(/^::add-mask::.*\n/gm, "");

test("deploy runs wrangler and hands on the address, and the public log shows no token, account or address", async (t) => {
  const { code, log, calls, output } = await checkout(t).deploy();
  assert.equal(code, 0, log);
  assert.equal(calls, `deploy --config wrangler.jsonc token=${TOKEN} account=${ACCOUNT}\n`);
  assert.equal(output, `url=https://${HOST}\n`);
  assert.ok(log.includes(`::add-mask::${HOST}\n`));
  assert.match(shown(log), /Deployed to https:/);
  assert.doesNotMatch(shown(log), /canary/);
});

test("deploy without a secret fails and names what is missing", async (t) => {
  const main = checkout(t);
  for (const [secrets, message] of [
    [{}, /has no secret CLOUDFLARE_API_TOKEN and no secret CLOUDFLARE_ACCOUNT_ID\. .*README/],
    [{ ...SECRETS, CLOUDFLARE_API_TOKEN: "" }, /has no secret CLOUDFLARE_API_TOKEN\. /],
  ] as const) {
    const { code, log, calls } = await main.deploy(secrets);
    assert.equal(code, 1);
    assert.match(log, message);
    assert.equal(calls, "");
  }
});

test("a commit that main has moved past is not deployed, unless the relay is the same", async (t) => {
  const main = checkout(t);
  main.push("README.md", "another part of the repository\n");
  assert.equal((await main.deploy()).output, `url=https://${HOST}\n`);

  const old = checkout(t);
  old.push("services/bot-network/src/index.ts", "// 2\n");
  const { code, log, calls, output } = await old.deploy();
  assert.equal(code, 0, log);
  assert.match(log, /::notice::main has a newer version/);
  assert.deepEqual([calls, output], ["", ""]);
});

test("deploy fails when wrangler fails, and does nothing when it cannot see main", async (t) => {
  const broken = checkout(t);
  broken.breakWrangler();
  const failed = await broken.deploy();
  assert.equal(failed.code, 1);
  assert.match(failed.log, /dash\.cloudflare\.com\/<account ID>\/workers[^]*::error::Wrangler could not deploy/);
  assert.doesNotMatch(failed.log, /canary/);
  assert.equal(failed.output, "");

  const blind = checkout(t);
  blind.loseOrigin();
  const stopped = await blind.deploy();
  assert.notEqual(stopped.code, 0);
  assert.deepEqual([stopped.calls, stopped.output], ["", ""]);
});

const check = (url: string, seconds = 1) => run(join(ROOT, "scripts/check-deployed.ts"), { RELAY_URL: url }, [String(seconds)]);

test("the check after a deploy passes on a relay that refuses calls without a key", async () => {
  const { code, log } = await check(relay.url);
  assert.equal(code, 0, log);
  assert.equal(log, "The relay answers and refuses calls without a key.\n");
});

test("before the owner sets the two keys, the relay refuses every call, and the check says why", async () => {
  const url = (await relayWithoutKeys.ready).origin;
  for (const [method, path] of [["POST", "/mcp"], ["POST", "/v1/list_bots"], ["POST", "/v1/send"], ["POST", "/admin"], ["GET", "/signal/x"], ["GET", "/"]] as const) {
    // The empty and the missing key are the two that could match a secret that is not set.
    for (const headers of [{}, { Authorization: "Bearer " }, { Authorization: "Bearer undefined" }] as Record<string, string>[]) {
      const response = await fetch(url + path, { method, headers, ...(method === "POST" ? { body: "{}" } : {}) });
      assert.equal(response.status, 503, `${method} ${path}`);
    }
  }
  const { code, log } = await check(url);
  assert.equal(code, 0, log);
  assert.match(log, /^::warning::.*ADMIN_KEY and ENCRYPTION_KEY are not set/);
});

test("the check fails on an open relay at once, and on anything else after it has tried for a while", async (t) => {
  let status = 200;
  let calls = 0;
  const server = createServer((_, response) => {
    calls += 1;
    response.writeHead(status, { "Content-Type": "application/json" }).end("{}");
  }).listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => void server.close());
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;

  const open = await check(url, 60);
  assert.equal(open.code, 1);
  assert.match(open.log, /::error::.*\/admin: open/);
  assert.equal(calls, 3);

  status = 401;
  const other = await check(url);
  assert.equal(other.code, 1);
  assert.match(other.log, /::error::.*\/mcp: no answer of the relay/);
  assert.ok(calls > 6, "it tried only once");
});

test("the workflow runs for main only, never for a pull request, and one step gets the Cloudflare token", () => {
  const workflow = readFileSync(join(ROOT, "../../.github/workflows/deploy-bot-network.yml"), "utf8").replaceAll(/^\s*#.*\n/gm, "");
  const events = /^on:\n((?: .*\n)+)/m.exec(workflow)?.[1] ?? "";
  assert.deepEqual([...events.matchAll(/^ {2}(\w+):/gm)].map(([, event]) => event), ["push", "workflow_dispatch"]);
  assert.match(events, /branches: \[main\]/);
  const jobs = workflow.slice(workflow.indexOf("\njobs:\n")).split(/^ {2}(?=\w+:\n)/m).slice(1);
  assert.equal(jobs.length, 2);
  for (const job of jobs) assert.match(job, /^ {4}if: github\.ref == 'refs\/heads\/main'$/m);
  const steps = workflow.split(/^ {6}- /m).filter((step) => step.includes("secrets."));
  assert.equal(steps.length, 1);
  assert.match(steps[0] ?? "", /^name: Deploy\n[^]*run: node scripts\/deploy\.ts\n/);
  assert.match(workflow, /^ {2}cancel-in-progress: false\n {2}queue: max$/m);
});
