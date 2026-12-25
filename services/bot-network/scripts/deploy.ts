// Deploys the relay from .github/workflows/deploy-bot-network.yml, the one step that gets the Cloudflare token.
// It writes the relay's address as the step output `url`, or nothing when main has a newer version.
import { spawnSync } from "node:child_process";
import { appendFileSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

const SERVICE = dirname(import.meta.dirname);
const { CLOUDFLARE_API_TOKEN: token = "", CLOUDFLARE_ACCOUNT_ID: account = "", GITHUB_OUTPUT, ...rest } = process.env;

function main(): void | null {
  const missing = Object.entries({ CLOUDFLARE_API_TOKEN: token, CLOUDFLARE_ACCOUNT_ID: account }).filter(([, value]) => value === "");
  if (missing.length > 0) {
    return fail(
      `The GitHub environment bot-network has no secret ${missing.map(([name]) => name).join(" and no secret ")}. Add it as "Set it up" in services/bot-network/README.md says, then start this workflow again on main.`,
    );
  }
  if (!isNewest()) {
    return print(
      "::notice::main has a newer version of services/bot-network/, so this commit is not deployed. The run of the newer commit deploys it. If that run was cancelled, start this workflow on main.",
    );
  }
  const url = deploy();
  if (url === null) return;
  // The address is no secret, but the log is public, and calls to the relay use up the free plan.
  print(`::add-mask::${new URL(url).hostname}`);
  if (GITHUB_OUTPUT !== undefined) appendFileSync(GITHUB_OUTPUT, `url=${url}\n`);
}

/** Only one run deploys at a time, so whatever main gains after this check is deployed later. */
function isNewest(): boolean {
  git("fetch", "--quiet", "--depth=1", "origin", "main");
  return git("diff", "--name-only", "HEAD", "FETCH_HEAD", "--", ".") === "";
}

function git(...args: string[]): string {
  const { status, stdout, stderr } = spawnSync("git", args, { cwd: SERVICE, encoding: "utf8", env: rest });
  if (status !== 0) throw new Error(`git ${args[0]} failed: ${stderr}`);
  return stdout;
}

function deploy(): string | null {
  const sandbox = mkdtempSync(join(tmpdir(), "bot-network-deploy-"));
  try {
    const results = join(sandbox, "results.ndjson");
    // Without --config, Wrangler prefers a wrangler.json in a parent folder.
    const { status, stdout, stderr } = spawnSync(join(SERVICE, "node_modules/.bin/wrangler"), ["deploy", "--config", "wrangler.jsonc"], {
      cwd: SERVICE,
      encoding: "utf8",
      env: {
        ...rest,
        CLOUDFLARE_API_TOKEN: token,
        CLOUDFLARE_ACCOUNT_ID: account,
        WRANGLER_OUTPUT_FILE_PATH: results,
        WRANGLER_SEND_METRICS: "false",
        WRANGLER_NO_SKILLS_UPDATE_PROMPTS: "true",
      },
    });
    // When Cloudflare refuses the token, Wrangler writes the account's name to stdout. The name often holds an email address.
    print(withoutAddresses(status === 0 ? stdout + stderr : stderr));
    if (status !== 0) return fail("Wrangler could not deploy the relay. Its message is above.");
    const url = deployedUrl(readFileSync(results, "utf8"));
    return url ?? fail("Wrangler deployed the relay but named no workers.dev address, so nothing checked that it answers.");
  } finally {
    rmSync(sandbox, { recursive: true, force: true });
  }
}

/** Wrangler writes one JSON object a line. The one of a deploy lists the addresses and the cron trigger as targets. */
function deployedUrl(results: string): string | null {
  for (const line of results.split("\n").filter(Boolean)) {
    const entry = JSON.parse(line) as { type?: string; targets?: string[] };
    const url = entry.type === "deploy" ? entry.targets?.find((target) => /^https:\/\/[^/]+\.workers\.dev$/.test(target)) : undefined;
    if (url !== undefined) return url;
  }
  return null;
}

function withoutAddresses(text: string): string {
  return text.replaceAll(token, "<token>").replaceAll(account, "<account ID>").replaceAll(/[\w.-]+\.workers\.dev/g, "<address>.workers.dev");
}

function fail(message: string): null {
  print(`::error::${message}`);
  process.exitCode = 1;
  return null;
}

function print(line: string): void {
  process.stdout.write(`${line}\n`);
}

main();
