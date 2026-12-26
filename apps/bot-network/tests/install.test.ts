import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, realpathSync, statSync } from "node:fs";
import { join } from "node:path";
import { after, test } from "node:test";
import { Owner, ROOT, startRelay } from "./harness.ts";

const relay = await startRelay({ after });

// The two npm commands of the README, with npm's global folder in the test's own HOME.
test("npm installs bot-network from the clone, it runs from any folder, and npm removes it", async () => {
  const { home } = relay.owner;
  const prefix = join(home, "npm-global");
  const command = join(prefix, "bin/bot-network");
  const npm = (...args: string[]) => {
    const env = { PATH: process.env.PATH, HOME: home, npm_config_prefix: prefix, npm_config_offline: "true", npm_config_update_notifier: "false" };
    const { status, stdout, stderr } = spawnSync("npm", args, { cwd: ROOT, encoding: "utf8", env });
    assert.equal(status, 0, `npm ${args.join(" ")} failed:\n${stdout}${stderr}`);
  };

  // npm sets this bit itself, which would show as a change in the clone.
  assert.equal(statSync(join(ROOT, "scripts/bots.ts")).mode & 0o111, 0o111);
  npm("install", "--global", ".");
  npm("install", "--global", ".");
  assert.equal(realpathSync(command), realpathSync(join(ROOT, "scripts/bots.ts")));

  // It runs in its HOME, outside the clone.
  const owner = new Owner(home, [command]);
  assert.match(await owner.bots(["--help"]), /^ {2}bot-network init <relay-url>$/m);
  assert.ok((await owner.bots(["init", relay.url])).includes(`cd "${realpathSync(ROOT)}"\n`));
  assert.match(await owner.bots(["add", "installed", "muse", "--about", "helps with tests"]), /installed is registered/);
  assert.match(await owner.bots(["list"]), /^installed +muse +yes +not set/m);

  npm("uninstall", "--global", "bot-network");
  assert.deepEqual([readdirSync(join(prefix, "bin")), readdirSync(join(prefix, "lib/node_modules"))], [[], []]);
  assert.ok(existsSync(join(ROOT, "scripts/bots.ts")), "npm removed the clone's own file");
});
